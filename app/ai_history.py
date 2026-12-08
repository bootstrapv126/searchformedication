"""Lưu và truy xuất lại các lần tra cứu bằng AI.

Dùng một file SQLite riêng (mặc định ``data/ai_history.db``) để việc lập chỉ
mục lại tờ HDSD không bao giờ đụng đến lịch sử hỏi đáp.

Mỗi bản ghi giữ: câu hỏi, câu trả lời (Markdown, có số trích dẫn [n]),
danh sách nguồn web đã trích, các tờ HDSD nội bộ đã dùng làm ngữ cảnh,
ảnh chụp hồ sơ bệnh nhân (nếu có), model, số token, số lần tìm web…
Bảng FTS5 trên bản bỏ dấu cho phép tìm lại "lieu amoxicilin tre em".
"""

from __future__ import annotations

import csv
import io
import json
import sqlite3
from contextlib import closing
from pathlib import Path

from .textnorm import normalize, tokens

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS ai_queries (
    id INTEGER PRIMARY KEY,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    question TEXT NOT NULL,
    answer TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'ok',          -- ok | refusal | truncated | error
    error TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    sources TEXT NOT NULL DEFAULT '[]',         -- [{n, url, title, domain, page_age, cited, quotes}]
    local_refs TEXT NOT NULL DEFAULT '[]',      -- [{id, title, sections}]
    drug_titles TEXT NOT NULL DEFAULT '',       -- tên thuốc liên quan, phân tách bằng "; "
    patient TEXT NOT NULL DEFAULT '',           -- JSON ảnh chụp chỉ số bệnh nhân (không định danh)
    searches TEXT NOT NULL DEFAULT '[]',        -- các truy vấn web / URL đã đọc
    usage TEXT NOT NULL DEFAULT '{}',
    duration_ms INTEGER NOT NULL DEFAULT 0,
    starred INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_ai_created ON ai_queries(created_at);
CREATE VIRTUAL TABLE IF NOT EXISTS ai_fts USING fts5(
    question, answer, drugs,
    tokenize = "unicode61 remove_diacritics 0"
);
"""

JSON_FIELDS = ("sources", "local_refs", "searches", "usage")


def _fts_query(q: str, op: str) -> str:
    toks = tokens(normalize(q))
    return f" {op} ".join(f'"{t}"*' for t in toks)


class AIHistory:
    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self._ready = False

    def _conn(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        if not self._ready:
            conn.executescript(SCHEMA)
            self._ready = True
        return conn

    # -- ghi ----------------------------------------------------------------
    def save(self, rec: dict) -> int:
        cols = ["question", "answer", "status", "error", "model", "sources", "local_refs",
                "drug_titles", "patient", "searches", "usage", "duration_ms"]
        vals = []
        for c in cols:
            v = rec.get(c)
            if c in JSON_FIELDS:
                v = json.dumps(v if v is not None else ([] if c != "usage" else {}), ensure_ascii=False)
            elif c == "patient":
                v = json.dumps(v, ensure_ascii=False) if v else ""
            elif c == "duration_ms":
                v = int(v or 0)
            else:
                v = v or ""
            vals.append(v)
        with closing(self._conn()) as conn, conn:
            cur = conn.execute(
                f"INSERT INTO ai_queries ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", vals)
            qid = cur.lastrowid
            self._index(conn, qid, rec.get("question", ""), rec.get("answer", ""), rec.get("drug_titles", ""),
                        rec.get("note", ""))
        return qid

    @staticmethod
    def _index(conn, qid: int, question: str, answer: str, drugs: str, note: str = "") -> None:
        conn.execute("DELETE FROM ai_fts WHERE rowid = ?", (qid,))
        conn.execute("INSERT INTO ai_fts(rowid, question, answer, drugs) VALUES (?, ?, ?, ?)",
                     (qid, normalize(question + " " + note), normalize(answer), normalize(drugs)))

    def update(self, qid: int, starred: bool | None = None, note: str | None = None) -> dict | None:
        with closing(self._conn()) as conn, conn:
            if starred is not None:
                conn.execute("UPDATE ai_queries SET starred = ? WHERE id = ?", (int(starred), qid))
            if note is not None:
                conn.execute("UPDATE ai_queries SET note = ? WHERE id = ?", (note.strip(), qid))
                r = conn.execute("SELECT question, answer, drug_titles, note FROM ai_queries WHERE id = ?",
                                 (qid,)).fetchone()
                if r:
                    self._index(conn, qid, r["question"], r["answer"], r["drug_titles"], r["note"])
        return self.get(qid)

    def delete(self, qid: int) -> bool:
        with closing(self._conn()) as conn, conn:
            conn.execute("DELETE FROM ai_fts WHERE rowid = ?", (qid,))
            return conn.execute("DELETE FROM ai_queries WHERE id = ?", (qid,)).rowcount > 0

    # -- đọc ----------------------------------------------------------------
    @staticmethod
    def _row(r: sqlite3.Row, full: bool = True) -> dict:
        d = dict(r)
        for c in JSON_FIELDS:
            if c in d:
                try:
                    d[c] = json.loads(d[c] or ("{}" if c == "usage" else "[]"))
                except json.JSONDecodeError:
                    d[c] = {} if c == "usage" else []
        if "patient" in d:
            d["patient"] = json.loads(d["patient"]) if d["patient"] else None
        d["starred"] = bool(d.get("starred"))
        if not full:
            ans = d.pop("answer", "")
            d["excerpt"] = _excerpt(ans)
            d["source_count"] = sum(1 for s in d.pop("sources", []) if s.get("cited"))
            for c in ("local_refs", "searches", "usage", "patient"):
                d.pop(c, None)
        return d

    def get(self, qid: int) -> dict | None:
        with closing(self._conn()) as conn:
            r = conn.execute("SELECT * FROM ai_queries WHERE id = ?", (qid,)).fetchone()
        return self._row(r) if r else None

    def list(self, q: str = "", limit: int = 20, offset: int = 0, starred: bool = False,
             drug: str = "", status: str = "") -> dict:
        """Danh sách (mới nhất trước) hoặc tìm toàn văn khi có ``q``/``drug``."""
        where, args = [], []
        if starred:
            where.append("a.starred = 1")
        if status:
            where.append("a.status = ?")
            args.append(status)
        join, order = "", "a.starred DESC, a.created_at DESC, a.id DESC"
        match = []
        if q.strip() and tokens(normalize(q)):
            match.append(("{question answer}", q))
        if drug.strip() and tokens(normalize(drug)):
            match.append(("drugs", drug))
        with closing(self._conn()) as conn:
            for op in ("AND", "OR"):
                w, a = list(where), list(args)
                if match:
                    expr = " AND ".join(f"{col} : ({_fts_query(text, op)})" for col, text in match)
                    join = "JOIN ai_fts f ON f.rowid = a.id"
                    w.append("ai_fts MATCH ?")
                    a.append(expr)
                    order = "a.starred DESC, bm25(ai_fts, 6.0, 1.0, 3.0), a.created_at DESC"
                sql_where = ("WHERE " + " AND ".join(w)) if w else ""
                total = conn.execute(f"SELECT count(*) FROM ai_queries a {join} {sql_where}", a).fetchone()[0]
                if total or not match or op == "OR":
                    break
            rows = conn.execute(
                f"SELECT a.id, a.created_at, a.question, a.answer, a.status, a.model, a.sources, "
                f"a.drug_titles, a.starred, a.note FROM ai_queries a {join} {sql_where} "
                f"ORDER BY {order} LIMIT ? OFFSET ?", [*a, limit, offset]).fetchall()
        return {"total": total, "offset": offset, "limit": limit, "mode": "any" if match and op == "OR" else "all",
                "items": [self._row(r, full=False) for r in rows]}

    def count(self) -> int:
        with closing(self._conn()) as conn:
            return conn.execute("SELECT count(*) FROM ai_queries").fetchone()[0]

    # -- xuất ---------------------------------------------------------------
    def export_all(self) -> list[dict]:
        with closing(self._conn()) as conn:
            rows = conn.execute("SELECT * FROM ai_queries ORDER BY id").fetchall()
        return [self._row(r) for r in rows]

    def export_csv(self) -> str:
        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["id", "thoi_gian", "cau_hoi", "tra_loi", "nguon", "thuoc_lien_quan", "model", "trang_thai",
                    "ghi_chu", "danh_dau"])
        for d in self.export_all():
            srcs = " | ".join(f"[{s.get('n')}] {s.get('title') or ''} {s.get('url')}"
                              for s in d["sources"] if s.get("cited"))
            w.writerow([d["id"], d["created_at"], d["question"], d["answer"], srcs, d["drug_titles"],
                        d["model"], d["status"], d["note"], int(d["starred"])])
        return "﻿" + buf.getvalue()  # BOM để Excel đọc đúng tiếng Việt


def _excerpt(md: str, n: int = 240) -> str:
    import re
    text = re.sub(r"\[(\d+)\]", "", md)
    text = re.sub(r"\*\*|__|[#`>]", "", text)
    text = re.sub(r"\|", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text[:n] + ("…" if len(text) > n else "")
