"""Lập chỉ mục các file PDF trong PDF_DIR vào SQLite (tăng dần theo SHA-1)."""

from __future__ import annotations

import hashlib
import logging
import os
import re
import sqlite3
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

from .config import Settings
from .db import connect
from .drive_sync import load_manifest
from .pdf_extract import extract_pdf
from .sections import parse_leaflet
from .textnorm import nfc, normalize

log = logging.getLogger(__name__)


def _sha1(path: Path) -> str:
    h = hashlib.sha1()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def pretty_title(stem: str) -> str:
    t = nfc(stem)
    t = re.sub(r"__[A-Za-z0-9_-]{6,}$", "", t)  # hậu tố id do trùng tên
    t = re.sub(r"[_]+", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def _process(args: tuple[str, bool, str]) -> dict:
    path, ocr, lang = args
    res = extract_pdf(Path(path), ocr=ocr, ocr_lang=lang)
    parsed = parse_leaflet(res.text)
    return {
        "text_len": len(res.text),
        "page_count": res.page_count,
        "ocr_pages": res.ocr_pages,
        "sections": [(s.key, s.title, s.content) for s in parsed.sections],
        "ingredients": parsed.ingredients,
        "atc": parsed.atc,
        "pharm_group": parsed.pharm_group,
        "manufacturer": parsed.manufacturer,
    }


def drug_search_field(title: str, ingredients: list[str] | str, atc: str, group: str) -> str:
    if isinstance(ingredients, list):
        ingredients = " ; ".join(ingredients)
    return normalize(nfc(f"{title} ; {ingredients} ; {atc} ; {group}"))


def _store(conn: sqlite3.Connection, rel: str, path: Path, sha: str, info: dict, manifest_by_path: dict) -> None:
    parts = Path(rel).parts
    category = nfc(parts[0]) if len(parts) > 1 else "Khác"
    title = pretty_title(path.stem)
    meta = manifest_by_path.get(rel, {})
    if not info["ingredients"]:
        # OCR sai đơn vị hàm lượng: lấy tên đầu file nếu xuất hiện trong mục thành phần
        comp = normalize(" ".join(c for k, _, c in info["sections"] if k == "thanh_phan"))
        first = title.split()[0] if title.split() else ""
        if len(first) >= 4 and re.search(r"(?<![0-9a-z])" + re.escape(normalize(first)) + r"(?![0-9a-z])", comp):
            info["ingredients"] = [first]
    _delete(conn, rel)
    cur = conn.execute(
        """INSERT INTO drugs (file_path, file_name, title, category, drive_id, drive_url, ingredients, atc,
           pharm_group, manufacturer, page_count, ocr_pages, char_count, file_sha1)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            rel, nfc(path.name), title, category, meta.get("id"), meta.get("view_url"),
            " ; ".join(info["ingredients"]), info["atc"], info["pharm_group"], info["manufacturer"],
            info["page_count"], info["ocr_pages"], info["text_len"], sha,
        ),
    )
    drug_id = cur.lastrowid
    dfield = drug_search_field(title, info["ingredients"], info["atc"], info["pharm_group"])
    for ord_, (key, stitle, content) in enumerate(info["sections"]):
        sc = conn.execute(
            "INSERT INTO sections (drug_id, ord, key, title, content) VALUES (?,?,?,?,?)",
            (drug_id, ord_, key, stitle, content),
        )
        conn.execute(
            "INSERT INTO sections_fts (rowid, drug, content) VALUES (?,?,?)",
            (sc.lastrowid, dfield, normalize(stitle + "\n" + content)),
        )
    if not info["sections"]:
        # PDF không đọc được chữ: vẫn cho tìm theo tên
        sc = conn.execute(
            "INSERT INTO sections (drug_id, ord, key, title, content) VALUES (?,?,?,?,?)",
            (drug_id, 0, "tong_quan", "Tổng quan", ""),
        )
        conn.execute("INSERT INTO sections_fts (rowid, drug, content) VALUES (?,?,?)", (sc.lastrowid, dfield, ""))


def _delete(conn: sqlite3.Connection, rel: str) -> None:
    row = conn.execute("SELECT id FROM drugs WHERE file_path = ?", (rel,)).fetchone()
    if not row:
        return
    conn.execute("DELETE FROM sections_fts WHERE rowid IN (SELECT id FROM sections WHERE drug_id = ?)", (row["id"],))
    conn.execute("DELETE FROM sections WHERE drug_id = ?", (row["id"],))
    conn.execute("DELETE FROM drugs WHERE id = ?", (row["id"],))


def build_index(settings: Settings, force: bool = False, workers: int = 0) -> dict:
    conn = connect(settings.db_path)
    pdf_dir = settings.pdf_dir
    pdf_dir.mkdir(parents=True, exist_ok=True)
    manifest = load_manifest(settings.manifest_path)
    manifest_by_path = {v["path"]: v for v in manifest.values() if v.get("path")}

    files = sorted(p for p in pdf_dir.rglob("*") if p.is_file() and p.suffix.lower() == ".pdf")
    known = {r["file_path"]: r["file_sha1"] for r in conn.execute("SELECT file_path, file_sha1 FROM drugs")}
    todo: list[tuple[str, Path, str]] = []
    present = set()
    for p in files:
        rel = p.relative_to(pdf_dir).as_posix()
        present.add(rel)
        sha = _sha1(p)
        if force or known.get(rel) != sha:
            todo.append((rel, p, sha))
        elif manifest_by_path.get(rel):  # cập nhật link Drive nếu manifest mới có
            m = manifest_by_path[rel]
            conn.execute("UPDATE drugs SET drive_id=?, drive_url=? WHERE file_path=?", (m.get("id"), m.get("view_url"), rel))

    stats = {"total": len(files), "indexed": 0, "unchanged": len(files) - len(todo), "removed": 0, "errors": 0}
    for rel in set(known) - present:
        _delete(conn, rel)
        stats["removed"] += 1
    conn.commit()

    if workers <= 0:
        workers = max(1, min(8, (os.cpu_count() or 2) - 1))
    pool = ProcessPoolExecutor(max_workers=workers) if workers > 1 and len(todo) > 4 else None
    try:
        futures = [
            pool.submit(_process, (str(p), settings.ocr_enabled, settings.ocr_lang)) if pool else None
            for _, p, _ in todo
        ]
        for i, ((rel, p, sha), fut) in enumerate(zip(todo, futures), 1):
            try:
                info = fut.result() if fut else _process((str(p), settings.ocr_enabled, settings.ocr_lang))
            except Exception as exc:
                stats["errors"] += 1
                log.error("Lỗi đọc %s: %s", rel, exc)
                continue
            _store(conn, rel, p, sha, info, manifest_by_path)
            stats["indexed"] += 1
            if i % 25 == 0:
                conn.commit()
                log.info("Đã lập chỉ mục %d/%d", i, len(todo))
    finally:
        if pool:
            pool.shutdown()
    conn.commit()
    conn.execute("INSERT INTO sections_fts(sections_fts) VALUES('optimize')")
    conn.commit()
    conn.close()
    return stats
