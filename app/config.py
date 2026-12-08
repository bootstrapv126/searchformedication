"""Cấu hình đọc từ biến môi trường (hoặc file .env)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load_dotenv(path: Path) -> None:
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_load_dotenv(ROOT / ".env")


def _bool(name: str, default: bool) -> bool:
    v = os.environ.get(name)
    if v is None:
        return default
    return v.strip().lower() in {"1", "true", "yes", "on"}


def _int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass
class Settings:
    data_dir: Path
    pdf_dir: Path
    db_path: Path
    drive_folder_id: str
    google_api_key: str
    ocr_enabled: bool
    ocr_lang: str
    app_username: str
    app_password: str
    ai_db_path: Path = Path()
    ai_model: str = "claude-opus-5-5"
    ai_effort: str = "high"
    ai_max_searches: int = 6
    ai_max_fetches: int = 4
    ai_domains: list[str] = field(default_factory=list)

    @property
    def manifest_path(self) -> Path:
        return self.data_dir / "manifest.json"


def get_settings() -> Settings:
    data_dir = Path(os.environ.get("DATA_DIR", ROOT / "data")).resolve()
    return Settings(
        data_dir=data_dir,
        pdf_dir=Path(os.environ.get("PDF_DIR", data_dir / "pdfs")).resolve(),
        db_path=Path(os.environ.get("DB_PATH", data_dir / "thuoc.db")).resolve(),
        drive_folder_id=os.environ.get("DRIVE_FOLDER_ID", "1UmIBF9tyBQx0Aajwu-2SrWI8H0_rEEyH"),
        google_api_key=os.environ.get("GOOGLE_API_KEY", ""),
        ocr_enabled=_bool("OCR_ENABLED", True),
        ocr_lang=os.environ.get("OCR_LANG", "vie+eng"),
        app_username=os.environ.get("APP_USERNAME", ""),
        app_password=os.environ.get("APP_PASSWORD", ""),
        ai_db_path=Path(os.environ.get("AI_DB_PATH", data_dir / "ai_history.db")).resolve(),
        ai_model=os.environ.get("AI_MODEL", "claude-opus-5-5"),
        ai_effort=os.environ.get("AI_EFFORT", "high"),
        ai_max_searches=_int("AI_MAX_SEARCHES", 6),
        ai_max_fetches=_int("AI_MAX_FETCHES", 4),
        ai_domains=[d.strip() for d in os.environ.get("AI_ALLOWED_DOMAINS", "").split(",") if d.strip()],
    )
