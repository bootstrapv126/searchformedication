"""Lược đồ SQLite + FTS5.

- ``drugs``: mỗi file PDF là một thuốc.
- ``sections``: các mục của tờ HDSD (văn bản gốc có dấu).
- ``sections_fts``: chỉ mục toàn văn trên bản đã bỏ dấu (cột ``drug`` chứa
  tên thuốc + hoạt chất để có thể tìm kết hợp "doxazosin sildenafil").
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS drugs (
    id INTEGER PRIMARY KEY,
    file_path TEXT UNIQUE NOT NULL,
    file_name TEXT NOT NULL,
    title TEXT NOT NULL,
    category TEXT NOT NULL DEFAULT '',
    drive_id TEXT,
    drive_url TEXT,
    ingredients TEXT NOT NULL DEFAULT '',
    atc TEXT NOT NULL DEFAULT '',
    pharm_group TEXT NOT NULL DEFAULT '',
    manufacturer TEXT NOT NULL DEFAULT '',
    page_count INTEGER NOT NULL DEFAULT 0,
    ocr_pages INTEGER NOT NULL DEFAULT 0,
    char_count INTEGER NOT NULL DEFAULT 0,
    file_sha1 TEXT NOT NULL,
    indexed_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS sections (
    id INTEGER PRIMARY KEY,
    drug_id INTEGER NOT NULL REFERENCES drugs(id) ON DELETE CASCADE,
    ord INTEGER NOT NULL,
    key TEXT NOT NULL,
    title TEXT NOT NULL,
    content TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sections_drug ON sections(drug_id);
CREATE INDEX IF NOT EXISTS idx_sections_key ON sections(key);
CREATE VIRTUAL TABLE IF NOT EXISTS sections_fts USING fts5(
    drug, content,
    tokenize = "unicode61 remove_diacritics 0"
);
CREATE VIRTUAL TABLE IF NOT EXISTS fts_vocab USING fts5vocab(sections_fts, 'row');
"""


def connect(db_path: Path) -> sqlite3.Connection:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)
    return conn
