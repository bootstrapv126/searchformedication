"""Bộ máy tìm kiếm: FTS5 + BM25, không dấu, biến thể chính tả, sửa lỗi gõ,
từ đồng nghĩa, nhận diện ý định theo mục, và kiểm tra tương tác thuốc."""

from __future__ import annotations

import html
import re
import sqlite3
import threading
from dataclasses import dataclass, field
from pathlib import Path

from rapidfuzz import fuzz, process

from .db import connect
from .sections import QUERY_SECTION_ALIASES, SECTION_LABELS, SECTION_ORDER
from .textnorm import nfc, normalize, spelling_variants, tokens

# Nhóm từ đồng nghĩa (đã bỏ dấu). Mỗi nhóm được mở rộng thành phép OR.
SYNONYM_GROUPS: list[list[str]] = [
    ["paracetamol", "acetaminophen"],
    ["vitamin c", "acid ascorbic", "ascorbic acid"],
    ["vitamin b1", "thiamin"],
    ["vitamin b6", "pyridoxin"],
    ["vitamin b12", "cyanocobalamin", "mecobalamin"],
    ["tang huyet ap", "cao huyet ap", "huyet ap cao"],
    ["ha huyet ap", "tut huyet ap", "huyet ap thap"],
    ["dai thao duong", "tieu duong"],
    ["ha duong huyet", "ha glucose huyet"],
    ["tre em", "tre nho", "nhi khoa"],
    ["nguoi cao tuoi", "nguoi gia", "nguoi lon tuoi"],
    ["qua man", "di ung"],
    ["khang sinh", "khang khuan"],
    ["chong dong", "khang dong"],
    ["nsaid", "nsaids", "chong viem khong steroid", "khang viem khong steroid"],
    ["ppi", "uc che bom proton"],
    ["corticoid", "corticosteroid", "glucocorticoid"],
    ["kali", "potassium"],
    ["natri", "sodium"],
    ["magnesi", "magnesium", "magie"],
    ["calci", "calcium", "canxi"],
    ["suy than", "suy chuc nang than"],
    ["suy gan", "suy chuc nang gan"],
    ["mat ngu", "kho ngu"],
    ["dau dau", "nhuc dau"],
]
_SYN_INDEX: list[tuple[tuple[str, ...], int]] = sorted(
    ((tuple(p.split()), gi) for gi, g in enumerate(SYNONYM_GROUPS) for p in g),
    key=lambda t: -len(t[0]),
)

_SECTION_ALIAS_LIST: list[tuple[tuple[str, ...], str]] = sorted(
    ((tuple(a.split()), k) for k, al in QUERY_SECTION_ALIASES.items() for a in al),
    key=lambda t: -len(t[0]),
)

# Từ đứng đầu tên file không phải tên thuốc
_GENERIC_TITLE_WORDS = {"thuoc", "vien", "hdsd", "huong", "dan", "to", "sir", "siro", "kem", "gel", "dung", "dich"}

SEVERE = ["chong chi dinh", "khong duoc", "khong dung", "khong nen", "tranh dung", "tranh phoi hop", "nguy hiem",
          "tu vong", "nghiem trong", "doc tinh", "keo dai khoang qt", "xoan dinh"]
MODERATE = ["than trong", "theo doi", "dieu chinh lieu", "giam lieu", "tang nong do", "giam nong do",
            "tang tac dung", "giam tac dung", "lam tang", "lam giam", "tang nguy co", "can nhac"]


@dataclass
class Unit:
    """Một khái niệm trong câu hỏi; khớp nếu bất kỳ cách viết nào khớp."""
    alts: list[tuple[str, ...]]
    prefix: bool = False
    label: str = ""


@dataclass
class QueryPlan:
    raw: str
    units: list[Unit] = field(default_factory=list)
    section: str | None = None
    section_auto: bool = False
    corrections: dict[str, str] = field(default_factory=dict)

    def fts(self, op: str = "AND") -> str:
        parts = []
        for u in self.units:
            alts = []
            for a in u.alts:
                q = '"' + " ".join(a) + '"'
                if u.prefix and len(a) == 1:
                    q += "*"
                alts.append(q)
            parts.append("(" + " OR ".join(alts) + ")" if len(alts) > 1 else alts[0])
        return f" {op} ".join(parts)

    def highlight_regex(self) -> re.Pattern | None:
        pats = []
        for u in self.units:
            for a in u.alts:
                body = r"[^0-9a-z]+".join(re.escape(t) for t in a)
                tail = r"[0-9a-z]*" if u.prefix else ""
                pats.append(body + tail)
        if not pats:
            return None
        pats.sort(key=len, reverse=True)
        return re.compile(r"(?<![0-9a-z])(?:" + "|".join(pats) + r")(?![0-9a-z])")


def _find_seq(toks: list[str], seq: tuple[str, ...]) -> int:
    n = len(seq)
    for i in range(len(toks) - n + 1):
        if tuple(toks[i:i + n]) == seq:
            return i
    return -1


# ---------------------------------------------------------------------------
# Tô sáng & trích đoạn
# ---------------------------------------------------------------------------

def highlight_html(text: str, rx: re.Pattern | None) -> str:
    """Tô sáng trên văn bản gốc dựa vào vị trí khớp trên bản bỏ dấu (cùng độ dài)."""
    if not rx:
        return html.escape(text)
    norm = normalize(text)
    out, last = [], 0
    for m in rx.finditer(norm):
        out.append(html.escape(text[last:m.start()]))
        out.append("<mark>" + html.escape(text[m.start():m.end()]) + "</mark>")
        last = m.end()
    out.append(html.escape(text[last:]))
    return "".join(out)


def make_snippet(text: str, rx: re.Pattern | None, width: int = 260, max_windows: int = 2) -> tuple[str, int]:
    """Trả về (đoạn trích HTML, số lần khớp)."""
    text = re.sub(r"\s+", " ", text).strip()
    norm = normalize(text)
    matches = list(rx.finditer(norm)) if rx else []
    if not matches:
        cut = text[:width]
        return html.escape(cut) + ("…" if len(text) > width else ""), 0
    windows: list[list[int]] = []
    for m in matches:
        if len(windows) >= max_windows:
            break
        s = max(0, m.start() - width // 3)
        e = min(len(text), s + width)
        if windows and s <= windows[-1][1]:
            windows[-1][1] = max(windows[-1][1], e)
            continue
        windows.append([s, e])
    parts = []
    for s, e in windows:
        # Căn theo ranh giới từ
        if s > 0:
            sp = text.find(" ", s)
            s = sp + 1 if 0 <= sp < s + 20 else s
        if e < len(text):
            sp = text.rfind(" ", e - 20, e)
            e = sp if sp > 0 else e
        frag = highlight_html(text[s:e], rx)
        parts.append(("…" if s > 0 else "") + frag + ("…" if e < len(text) else ""))
    return " ".join(parts), len(matches)


# ---------------------------------------------------------------------------

class SearchEngine:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self._local = threading.local()
        self._lock = threading.Lock()
        self._loaded_mtime: float | None = None
        self.drugs: list[dict] = []
        self.drug_by_id: dict[int, dict] = {}
        self.vocab: set[str] = set()
        self.vocab_list: list[str] = []
        self.categories: list[str] = []

    # -- kết nối & bộ nhớ đệm ------------------------------------------------
    @property
    def conn(self) -> sqlite3.Connection:
        c = getattr(self._local, "conn", None)
        if c is None:
            c = connect(self.db_path)
            self._local.conn = c
        return c

    def _db_mtime(self) -> float:
        mt = 0.0
        for suffix in ("", "-wal"):
            p = Path(str(self.db_path) + suffix)
            if p.exists():
                mt = max(mt, p.stat().st_mtime)
        return mt

    def refresh(self, force: bool = False) -> None:
        mt = self._db_mtime()
        if not force and self._loaded_mtime == mt:
            return
        with self._lock:
            if not force and self._loaded_mtime == mt:
                return
            rows = self.conn.execute(
                "SELECT id, title, category, ingredients, atc, pharm_group, drive_url FROM drugs ORDER BY title"
            ).fetchall()
            drugs = []
            for r in rows:
                d = dict(r)
                d["ingredient_list"] = [i.strip() for i in d["ingredients"].split(";") if i.strip()]
                d["norm_title"] = normalize(nfc(d["title"]))
                d["norm_ings"] = [normalize(i) for i in d["ingredient_list"]]
                d["norm_field"] = " ; ".join([d["norm_title"], *d["norm_ings"], normalize(d["atc"])])
                drugs.append(d)
            self.drugs = drugs
            self.drug_by_id = {d["id"]: d for d in drugs}
            self.categories = sorted({d["category"] for d in drugs})
            self.vocab_list = [r[0] for r in self.conn.execute("SELECT term FROM fts_vocab")]
            self.vocab = set(self.vocab_list)
            self._loaded_mtime = mt

    # -- phân tích câu hỏi --------------------------------------------------
    def plan(self, q: str, section: str | None = None, smart: bool = True) -> QueryPlan:
        self.refresh()
        q = nfc(q or "")
        plan = QueryPlan(raw=q, section=section or None)
        typing = not q.endswith(" ")
        # Cụm trong ngoặc kép -> cụm chính xác
        quoted = re.findall(r'"([^"]+)"', q)
        rest = re.sub(r'"[^"]*"', " ", q)
        for ph in quoted:
            t = tuple(tokens(ph))
            if t:
                plan.units.append(Unit([t], label=ph))
        toks = tokens(rest)

        if smart and not plan.section and toks:
            for seq, key in _SECTION_ALIAS_LIST:
                i = _find_seq(toks, seq)
                if i >= 0 and len(toks) > len(seq):
                    plan.section, plan.section_auto = key, True
                    toks = toks[:i] + toks[i + len(seq):]
                    break

        # Từ đồng nghĩa
        syn_units: list[tuple[int, Unit]] = []
        if smart:
            changed = True
            while changed:
                changed = False
                for seq, gi in _SYN_INDEX:
                    i = _find_seq(toks, seq)
                    if i >= 0:
                        alts = [tuple(p.split()) for p in SYNONYM_GROUPS[gi]]
                        syn_units.append((i, Unit(alts, label=" ".join(seq))))
                        toks = toks[:i] + ["\x00"] * len(seq) + toks[i + len(seq):]
                        changed = True
                        break

        units: list[tuple[int, Unit]] = list(syn_units)
        n_real = sum(1 for t in toks if t != "\x00")
        seen_real = 0
        for i, t in enumerate(toks):
            if t == "\x00":
                continue
            seen_real += 1
            is_last = seen_real == n_real and i == len(toks) - 1
            prefix = typing and is_last and len(t) >= 2 and not t.isdigit()
            alts = {t}
            if smart:
                alts |= {v for v in spelling_variants(t) if v in self.vocab}
            if smart and len(t) >= 4 and not t.isdigit() and self.vocab and not (alts & self.vocab):
                has_prefix = prefix and any(v.startswith(t) for v in self.vocab_list)
                if not has_prefix:
                    best = process.extract(t, self.vocab_list, scorer=fuzz.ratio, score_cutoff=80, limit=2)
                    if best:
                        plan.corrections[t] = best[0][0]
                        alts |= {b[0] for b in best}
                        prefix = False
            units.append((i, Unit([(a,) for a in sorted(alts, key=lambda a: (a != t, a))], prefix=prefix, label=t)))
        units.sort(key=lambda x: x[0])
        plan.units.extend(u for _, u in units)
        return plan

    # -- tìm kiếm -----------------------------------------------------------
    def search(self, q: str, section: str | None = None, category: str | None = None,
               limit: int = 20, offset: int = 0, smart: bool = True) -> dict:
        self.refresh()
        plan = self.plan(q, section, smart)
        if not plan.units:
            return self._browse(plan, category, limit, offset)

        rx = plan.highlight_regex()
        rows = self._run(plan.fts("AND"), plan.section, category)
        mode = "all"
        if not rows and len(plan.units) > 1:
            rows = self._run(plan.fts("OR"), plan.section, category)
            mode = "any"

        by_drug: dict[int, list[sqlite3.Row]] = {}
        for r in rows:
            by_drug.setdefault(r["drug_id"], []).append(r)

        scored = []
        for did, secs in by_drug.items():
            d = self.drug_by_id.get(did)
            if not d:
                continue
            best = -min(s["score"] for s in secs)
            bonus = 0.0
            if rx:
                name_hits = len({m.group(0) for m in rx.finditer(d["norm_field"])})
                if name_hits:
                    bonus += 8.0 * min(name_hits, len(plan.units))
                    if rx.search(d["norm_title"]):
                        bonus += 6.0
            scored.append((best + bonus + 0.15 * min(len(secs), 10), did, secs))
        scored.sort(key=lambda t: -t[0])

        total = len(scored)
        page = scored[offset:offset + limit]
        sids = [s["sid"] for _, _, secs in page for s in secs[:6]]
        contents = {}
        if sids:
            qmarks = ",".join("?" * len(sids))
            for r in self.conn.execute(f"SELECT id, content FROM sections WHERE id IN ({qmarks})", sids):
                contents[r["id"]] = r["content"]

        results = []
        for score, did, secs in page:
            d = self.drug_by_id[did]
            hits = []
            for s in secs[:6]:
                snip, n = make_snippet(contents.get(s["sid"], ""), rx)
                hits.append({"section": s["key"], "label": SECTION_LABELS.get(s["key"], s["key"]),
                             "snippet": snip, "count": n, "score": -s["score"]})
            with_hits = [h for h in hits if h["count"]]
            shown = (with_hits or hits)[:3]
            if not with_hits and not plan.section:
                prev = self._preview(did)
                if prev:
                    shown = [prev]
            results.append({
                "id": did, "title": d["title"], "category": d["category"],
                "ingredients": d["ingredient_list"], "atc": d["atc"], "drive_url": d["drive_url"],
                "title_html": highlight_html(d["title"], rx),
                "score": round(score, 3), "hits": shown,
                "match_count": sum(h["count"] for h in hits),
            })
        return {
            "query": plan.raw, "mode": mode, "total": total, "offset": offset, "limit": limit,
            "section": plan.section, "section_label": SECTION_LABELS.get(plan.section or "", None),
            "section_auto": plan.section_auto, "corrections": plan.corrections,
            "terms": [u.label for u in plan.units], "results": results,
        }

    def _run(self, fts: str, section: str | None, category: str | None) -> list[sqlite3.Row]:
        sql = ["SELECT s.id AS sid, s.drug_id, s.key, bm25(sections_fts, 4.0, 1.0) AS score",
               "FROM sections_fts JOIN sections s ON s.id = sections_fts.rowid",
               "JOIN drugs d ON d.id = s.drug_id WHERE sections_fts MATCH ?"]
        args: list = [fts]
        if section:
            sql.append("AND s.key = ?")
            args.append(section)
        if category:
            sql.append("AND d.category = ?")
            args.append(category)
        sql.append("ORDER BY score LIMIT 5000")
        try:
            return self.conn.execute(" ".join(sql), args).fetchall()
        except sqlite3.OperationalError:
            return []

    def _preview(self, drug_id: int) -> dict | None:
        r = self.conn.execute(
            "SELECT key, content FROM sections WHERE drug_id = ? AND key IN ('chi_dinh','thanh_phan','tong_quan') "
            "AND length(content) > 0 ORDER BY CASE key WHEN 'chi_dinh' THEN 0 WHEN 'thanh_phan' THEN 1 ELSE 2 END LIMIT 1",
            (drug_id,),
        ).fetchone()
        if not r:
            return None
        snip, _ = make_snippet(r["content"], None, 220)
        return {"section": r["key"], "label": SECTION_LABELS.get(r["key"], r["key"]), "snippet": snip, "count": 0}

    def _browse(self, plan: QueryPlan, category: str | None, limit: int, offset: int) -> dict:
        drugs = [d for d in self.drugs if not category or d["category"] == category]
        page = drugs[offset:offset + limit]
        return {
            "query": plan.raw, "mode": "browse", "total": len(drugs), "offset": offset, "limit": limit,
            "section": plan.section, "section_label": None, "section_auto": False, "corrections": {}, "terms": [],
            "results": [{
                "id": d["id"], "title": d["title"], "title_html": html.escape(d["title"]), "category": d["category"],
                "ingredients": d["ingredient_list"], "atc": d["atc"], "drive_url": d["drive_url"],
                "score": 0, "hits": [p] if (p := self._preview(d["id"])) else [], "match_count": 0,
            } for d in page],
        }

    # -- gợi ý tên thuốc ------------------------------------------------------
    def suggest(self, q: str, limit: int = 8) -> list[dict]:
        self.refresh()
        nq = " ".join(tokens(q))
        if not nq:
            return []
        out: list[tuple[float, dict]] = []
        for d in self.drugs:
            fields = [d["norm_title"], *d["norm_ings"]]
            score = 0.0
            for i, f in enumerate(fields):
                if f.startswith(nq):
                    score = max(score, 300 - i)
                elif re.search(r"(?<![0-9a-z])" + re.escape(nq), f):
                    score = max(score, 200 - i)
            if score:
                out.append((score, d))
        if len(out) < limit and len(nq) >= 3:
            have = {d["id"] for _, d in out}
            choices = {d["id"]: d["norm_field"] for d in self.drugs if d["id"] not in have}
            for _, sc, did in process.extract(nq, choices, scorer=fuzz.partial_ratio, score_cutoff=75, limit=limit):
                out.append((sc, self.drug_by_id[did]))
        out.sort(key=lambda t: (-t[0], t[1]["title"]))
        return [{"id": d["id"], "title": d["title"], "category": d["category"],
                 "ingredients": d["ingredient_list"]} for _, d in out[:limit]]

    # -- chi tiết thuốc --------------------------------------------------------
    def drug(self, drug_id: int) -> dict | None:
        self.refresh()
        r = self.conn.execute("SELECT * FROM drugs WHERE id = ?", (drug_id,)).fetchone()
        if not r:
            return None
        d = dict(r)
        d["ingredient_list"] = [i.strip() for i in d["ingredients"].split(";") if i.strip()]
        d["sections"] = [dict(s) | {"label": SECTION_LABELS.get(s["key"], s["key"])} for s in self.conn.execute(
            "SELECT key, title, content FROM sections WHERE drug_id = ? ORDER BY ord", (drug_id,))]
        return d

    def related(self, drug_id: int, limit: int = 12) -> list[dict]:
        """Thuốc cùng hoạt chất hoặc cùng mã ATC."""
        self.refresh()
        d = self.drug_by_id.get(drug_id)
        if not d:
            return []
        ings = set(d["norm_ings"])
        out = []
        for o in self.drugs:
            if o["id"] == drug_id:
                continue
            shared = ings & set(o["norm_ings"])
            same_atc = bool(d["atc"]) and o["atc"] == d["atc"]
            if shared or same_atc:
                out.append({"id": o["id"], "title": o["title"], "category": o["category"],
                            "reason": "Cùng hoạt chất" if shared else f"Cùng mã ATC {d['atc']}",
                            "same_set": set(o["norm_ings"]) == ings})
        out.sort(key=lambda x: (not x["same_set"], x["title"]))
        return out[:limit]

    def compare(self, ids: list[int]) -> dict:
        drugs = [d for d in (self.drug(i) for i in ids) if d]
        keys = [k for k in SECTION_ORDER if any(s["key"] == k for d in drugs for s in d["sections"])]
        rows = []
        for k in keys:
            rows.append({"key": k, "label": SECTION_LABELS[k],
                         "cells": ["\n\n".join(s["content"] for s in d["sections"] if s["key"] == k) for d in drugs]})
        return {"drugs": drugs, "rows": rows}

    # -- kiểm tra tương tác -------------------------------------------------
    def _item_terms(self, item: str) -> dict:
        item = item.strip()
        m = re.fullmatch(r"id:(\d+)", item)
        d = self.drug_by_id.get(int(m.group(1))) if m else None
        if not d and not m:
            nq = " ".join(tokens(item))
            exact = [x for x in self.drugs if x["norm_title"] == nq]
            d = exact[0] if exact else None
        if d:
            terms = set()
            for ing in d["norm_ings"]:
                core = re.sub(r"\(.*", "", ing).strip()
                if len(core) >= 3:
                    terms.add(core)
            first = tokens(d["title"])[:1]
            if first and len(first[0]) >= 4 and first[0] not in _GENERIC_TITLE_WORDS and not first[0].isdigit():
                terms.add(first[0])
            return {"label": d["title"], "drug_id": d["id"], "terms": sorted(terms) or [d["norm_title"]],
                    "ingredients": d["ingredient_list"]}
        return {"label": item, "drug_id": None, "terms": [" ".join(tokens(item))], "ingredients": [item]}

    def _terms_regex(self, terms: list[str]) -> re.Pattern | None:
        pats = set()
        for t in terms:
            toks_ = t.split()
            if not toks_:
                continue
            if len(toks_) == 1:
                for v in spelling_variants(toks_[0]):
                    pats.add(re.escape(v))
            else:
                pats.add(r"[^0-9a-z]+".join(re.escape(x) for x in toks_))
        if not pats:
            return None
        return re.compile(r"(?<![0-9a-z])(?:" + "|".join(sorted(pats, key=len, reverse=True)) + r")(?![0-9a-z])")

    def interactions(self, items: list[str]) -> dict:
        self.refresh()
        resolved = [self._item_terms(i) for i in items if i.strip()]
        sections_cache: dict[int, list[sqlite3.Row]] = {}

        def secs(did: int):
            if did not in sections_cache:
                sections_cache[did] = self.conn.execute(
                    "SELECT key, content FROM sections WHERE drug_id = ? AND key IN "
                    "('tuong_tac','chong_chi_dinh','than_trong','thai_ky','tong_quan') ORDER BY ord", (did,)
                ).fetchall()
            return sections_cache[did]

        pairs = []
        for i in range(len(resolved)):
            for j in range(i + 1, len(resolved)):
                a, b = resolved[i], resolved[j]
                findings = []
                for src, other in ((a, b), (b, a)):
                    if not src["drug_id"]:
                        continue
                    rx = self._terms_regex(other["terms"])
                    if not rx:
                        continue
                    for s in secs(src["drug_id"]):
                        for sent in _sentences(s["content"]):
                            if rx.search(normalize(sent)):
                                findings.append({
                                    "source": src["label"], "source_id": src["drug_id"], "section": s["key"],
                                    "label": SECTION_LABELS.get(s["key"], s["key"]),
                                    "excerpt": highlight_html(sent, rx), "severity": _severity(sent, s["key"]),
                                })
                dup = sorted(set(t for t in a["terms"] if t in b["terms"]))
                rank = {"cao": 0, "trung_binh": 1, "thong_tin": 2}
                findings.sort(key=lambda f: rank[f["severity"]])
                level = findings[0]["severity"] if findings else ("trung_binh" if dup else "none")
                pairs.append({"a": a, "b": b, "findings": findings[:20], "duplicate": dup, "level": level,
                              "checked": bool(a["drug_id"] or b["drug_id"])})
        order = {"cao": 0, "trung_binh": 1, "thong_tin": 2, "none": 3}
        pairs.sort(key=lambda p: order[p["level"]])
        return {"items": resolved, "pairs": pairs}


def _sentences(text: str) -> list[str]:
    text = re.sub(r"\s+", " ", text)
    parts = re.split(r"(?<=[.;!?])\s+(?=[A-ZÀ-ỸĐ0-9\-•+])", text)
    out = []
    for p in parts:
        p = p.strip()
        if len(p) > 600:  # câu quá dài do mất dấu chấm khi OCR: cắt nhỏ
            out.extend(p[k:k + 400] for k in range(0, len(p), 400))
        elif p:
            out.append(p)
    return out


def _severity(sentence: str, section_key: str) -> str:
    n = normalize(sentence)
    if section_key == "chong_chi_dinh" or any(k in n for k in SEVERE):
        return "cao"
    if any(k in n for k in MODERATE) or section_key == "tuong_tac":
        return "trung_binh"
    return "thong_tin"
