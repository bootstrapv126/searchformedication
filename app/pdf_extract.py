"""Trích xuất văn bản từ PDF (PyMuPDF), hỗ trợ bố cục 2 cột và OCR tuỳ chọn."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import pymupdf

from .textnorm import clean_text

log = logging.getLogger(__name__)


@dataclass
class ExtractResult:
    text: str
    page_count: int
    ocr_pages: int = 0


def _page_text(page: "pymupdf.Page") -> str:
    """Đọc văn bản theo khối, sắp xếp theo cột để tránh trộn 2 cột vào nhau."""
    blocks = [b for b in page.get_text("blocks") if b[6] == 0 and b[4].strip()]
    if not blocks:
        return ""
    width = page.rect.width
    mid = page.rect.x0 + width / 2
    narrow = [b for b in blocks if (b[2] - b[0]) < width * 0.55]
    two_col = len(narrow) >= max(3, int(len(blocks) * 0.6)) and any(b[0] >= mid - 5 for b in narrow)
    if two_col:
        def key(b):
            full = (b[2] - b[0]) >= width * 0.55
            col = 0 if (full or b[0] < mid - 5) else 1
            return (col, round(b[1], 1), b[0])
        blocks.sort(key=key)
    else:
        blocks.sort(key=lambda b: (round(b[1], 1), b[0]))
    return "\n".join(b[4].strip() for b in blocks)


def _ocr_available() -> bool:
    try:
        import pytesseract  # noqa: F401
        from PIL import Image  # noqa: F401
    except ImportError:
        return False
    try:
        import pytesseract

        pytesseract.get_tesseract_version()
        return True
    except Exception:  # pragma: no cover - phụ thuộc máy
        return False


def _ocr_page(page: "pymupdf.Page", lang: str) -> str:
    import io

    import pytesseract
    from PIL import Image

    pix = page.get_pixmap(dpi=300)
    img = Image.open(io.BytesIO(pix.tobytes("png")))
    return pytesseract.image_to_string(img, lang=lang)


def extract_pdf(path: Path, ocr: bool = True, ocr_lang: str = "vie+eng") -> ExtractResult:
    """Đọc toàn bộ văn bản PDF. Trang scan (không có lớp chữ) sẽ được OCR nếu bật."""
    ocr_ok = ocr and _ocr_available()
    parts: list[str] = []
    ocr_pages = 0
    with pymupdf.open(path) as doc:
        n = doc.page_count
        for page in doc:
            txt = _page_text(page)
            if len(txt.strip()) < 40 and ocr_ok:
                try:
                    txt = _ocr_page(page, ocr_lang)
                    ocr_pages += 1
                except Exception as exc:  # pragma: no cover
                    log.warning("OCR lỗi ở %s trang %s: %s", path.name, page.number + 1, exc)
            parts.append(txt)
    text = clean_text("\n\n".join(parts))
    if not text and not ocr_ok:
        log.warning("%s không có lớp chữ — cài Tesseract (vie) để OCR.", path.name)
    return ExtractResult(text=text, page_count=n, ocr_pages=ocr_pages)
