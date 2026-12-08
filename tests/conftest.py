from pathlib import Path

import pymupdf
import pytest

from tests.fixtures import LEAFLETS


def make_pdf(path: Path, text: str, two_columns: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    doc = pymupdf.open()
    page = doc.new_page()
    html = "".join(f"<p>{line}</p>" for line in text.strip().splitlines())
    if two_columns:
        lines = text.strip().splitlines()
        half = len(lines) // 2
        left = "".join(f"<p>{x}</p>" for x in lines[:half])
        right = "".join(f"<p>{x}</p>" for x in lines[half:])
        r = page.rect
        page.insert_htmlbox(pymupdf.Rect(36, 36, r.width / 2 - 10, r.height - 36), left)
        page.insert_htmlbox(pymupdf.Rect(r.width / 2 + 10, 36, r.width - 36, r.height - 36), right)
    else:
        page.insert_htmlbox(page.rect + (36, 36, -36, -36), html)
    doc.save(path)


@pytest.fixture(scope="session")
def env(tmp_path_factory):
    root = tmp_path_factory.mktemp("data")
    pdf_dir = root / "pdfs"
    for rel, text in LEAFLETS.items():
        make_pdf(pdf_dir / rel, text, two_columns="Doxazosin" in rel)
    return root


@pytest.fixture(scope="session")
def settings(env, monkeypatch_session=None):
    from app.config import Settings

    return Settings(
        data_dir=env, pdf_dir=env / "pdfs", db_path=env / "thuoc.db", drive_folder_id="x",
        google_api_key="", ocr_enabled=False, ocr_lang="vie", app_username="", app_password="",
        ai_db_path=env / "ai_history.db",
    )


@pytest.fixture(scope="session")
def engine(settings):
    from app.indexer import build_index
    from app.search import SearchEngine

    stats = build_index(settings, workers=1)
    assert stats["indexed"] == len(LEAFLETS)
    return SearchEngine(settings.db_path)
