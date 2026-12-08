"""Đồng bộ PDF từ thư mục Google Drive được chia sẻ công khai.

Hai chế độ:

1. **Có API key** (khuyến nghị, ổn định): đặt ``GOOGLE_API_KEY`` — dùng Drive
   API v3, liệt kê đệ quy, chỉ tải lại file đã thay đổi (theo modifiedTime/md5).
2. **Không có API key**: đọc trang ``embeddedfolderview`` công khai của Drive và
   tải qua ``drive.usercontent.google.com``. Không cần cấu hình nhưng phụ thuộc
   giao diện HTML của Google, có thể ngừng hoạt động khi Google thay đổi.

File được lưu tại ``PDF_DIR/<thư mục con cấp 1>/<tên file>``; thư mục con cấp 1
(VD "HDSD THUỐC TÂY Y", "HƯỚNG DẪN SỬ DỤNG THUỐC ĐÔNG Y") trở thành "nhóm".
Thông tin Drive (id, link) ghi vào ``manifest.json`` để trang web dẫn về bản gốc.
"""

from __future__ import annotations

import html
import json
import logging
import re
import time
from dataclasses import asdict, dataclass
from html.parser import HTMLParser
from pathlib import Path

import requests

from .config import Settings

log = logging.getLogger(__name__)

API = "https://www.googleapis.com/drive/v3/files"
FOLDER_MIME = "application/vnd.google-apps.folder"
SHORTCUT_MIME = "application/vnd.google-apps.shortcut"
UA = {"User-Agent": "Mozilla/5.0 (compatible; drug-lookup-sync/1.0)"}


@dataclass
class RemoteFile:
    id: str
    name: str
    rel_dir: str  # đường dẫn thư mục tương đối, VD "HDSD THUỐC TÂY Y/Kháng sinh"
    modified: str = ""
    md5: str = ""

    @property
    def view_url(self) -> str:
        return f"https://drive.google.com/file/d/{self.id}/view"


def _safe(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", name).strip().strip(".")
    return name or "untitled"


def _request(session: requests.Session, url: str, **kw) -> requests.Response:
    for attempt in range(5):
        try:
            r = session.get(url, timeout=60, **kw)
            if r.status_code in (429, 500, 502, 503, 504):
                raise requests.HTTPError(f"HTTP {r.status_code}")
            r.raise_for_status()
            return r
        except (requests.ConnectionError, requests.Timeout, requests.HTTPError) as exc:
            if attempt == 4:
                raise
            wait = 2 ** attempt
            log.warning("Lỗi %s, thử lại sau %ss: %s", url[:80], wait, exc)
            time.sleep(wait)
    raise RuntimeError("unreachable")


# ---------------------------------------------------------------------------
# Chế độ 1: Drive API v3 + API key
# ---------------------------------------------------------------------------

def _api_list(session: requests.Session, folder_id: str, key: str) -> list[dict]:
    items, token = [], None
    while True:
        params = {
            "q": f"'{folder_id}' in parents and trashed = false",
            "fields": "nextPageToken, files(id, name, mimeType, modifiedTime, md5Checksum, "
            "shortcutDetails(targetId, targetMimeType))",
            "pageSize": 1000,
            "key": key,
            "supportsAllDrives": "true",
            "includeItemsFromAllDrives": "true",
        }
        if token:
            params["pageToken"] = token
        data = _request(session, API, params=params).json()
        items.extend(data.get("files", []))
        token = data.get("nextPageToken")
        if not token:
            return items


def list_via_api(session: requests.Session, root_id: str, key: str) -> list[RemoteFile]:
    out: list[RemoteFile] = []
    stack = [(root_id, "")]
    seen = set()
    while stack:
        fid, rel = stack.pop()
        if fid in seen:
            continue
        seen.add(fid)
        for it in _api_list(session, fid, key):
            mime, iid = it["mimeType"], it["id"]
            if mime == SHORTCUT_MIME:
                sd = it.get("shortcutDetails") or {}
                mime, iid = sd.get("targetMimeType", ""), sd.get("targetId", iid)
            if mime == FOLDER_MIME:
                stack.append((iid, f"{rel}/{it['name']}".strip("/")))
            elif mime == "application/pdf" or it["name"].lower().endswith(".pdf"):
                out.append(RemoteFile(iid, it["name"], rel, it.get("modifiedTime", ""), it.get("md5Checksum", "")))
    return out


def download_via_api(session: requests.Session, f: RemoteFile, key: str, dest: Path) -> None:
    r = _request(session, f"{API}/{f.id}", params={"alt": "media", "key": key, "supportsAllDrives": "true"}, stream=True)
    _write_pdf(r, dest)


# ---------------------------------------------------------------------------
# Chế độ 2: không API key (trang embeddedfolderview công khai)
# ---------------------------------------------------------------------------

class _FolderViewParser(HTMLParser):
    """Đọc các mục trong https://drive.google.com/embeddedfolderview?id=..."""

    def __init__(self):
        super().__init__()
        self.entries: list[dict] = []
        self._cur: dict | None = None
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        cls = a.get("class", "") or ""
        if tag == "div" and "flip-entry" in cls.split() and (a.get("id") or "").startswith("entry-"):
            self._cur = {"id": a["id"][len("entry-"):], "href": "", "title": ""}
            self.entries.append(self._cur)
        elif tag == "a" and self._cur is not None and not self._cur["href"]:
            self._cur["href"] = a.get("href", "")
        elif tag == "div" and "flip-entry-title" in cls.split():
            self._in_title = True

    def handle_endtag(self, tag):
        if tag == "div" and self._in_title:
            self._in_title = False

    def handle_data(self, data):
        if self._in_title and self._cur is not None:
            self._cur["title"] += data


def list_public(session: requests.Session, root_id: str) -> list[RemoteFile]:
    out: list[RemoteFile] = []
    stack = [(root_id, "")]
    seen = set()
    while stack:
        fid, rel = stack.pop()
        if fid in seen:
            continue
        seen.add(fid)
        r = _request(session, "https://drive.google.com/embeddedfolderview", params={"id": fid}, headers=UA)
        p = _FolderViewParser()
        p.feed(r.text)
        if not p.entries and "flip-entry" not in r.text:
            log.warning("Không đọc được thư mục %s (có thể chưa chia sẻ công khai).", fid)
        for e in p.entries:
            title = html.unescape(e["title"]).strip()
            if "/folders/" in e["href"]:
                stack.append((e["id"], f"{rel}/{title}".strip("/")))
            elif title.lower().endswith(".pdf"):
                out.append(RemoteFile(e["id"], title, rel))
    return out


def download_public(session: requests.Session, f: RemoteFile, dest: Path) -> None:
    r = _request(
        session,
        "https://drive.usercontent.google.com/download",
        params={"id": f.id, "export": "download", "confirm": "t"},
        headers=UA,
        stream=True,
    )
    _write_pdf(r, dest)


# ---------------------------------------------------------------------------

def _write_pdf(r: requests.Response, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    first = True
    with open(tmp, "wb") as fh:
        for chunk in r.iter_content(1 << 16):
            if first:
                if not chunk.lstrip().startswith(b"%PDF"):
                    fh.close()
                    tmp.unlink(missing_ok=True)
                    raise ValueError("Nội dung tải về không phải PDF (file chưa chia sẻ công khai?)")
                first = False
            fh.write(chunk)
    tmp.replace(dest)


def load_manifest(path: Path) -> dict:
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    return {}


def sync(settings: Settings, force: bool = False) -> dict:
    """Tải mới/cập nhật các PDF. Trả về thống kê."""
    session = requests.Session()
    key = settings.google_api_key
    if key:
        log.info("Liệt kê thư mục Drive qua API…")
        remote = list_via_api(session, settings.drive_folder_id, key)
    else:
        log.info("Không có GOOGLE_API_KEY — dùng chế độ thư mục công khai…")
        remote = list_public(session, settings.drive_folder_id)
    log.info("Tìm thấy %d file PDF trên Drive", len(remote))
    if not remote:
        raise RuntimeError(
            "Không tìm thấy PDF nào. Kiểm tra thư mục đã chia sẻ 'Bất kỳ ai có đường liên kết' "
            "hoặc đặt GOOGLE_API_KEY."
        )

    manifest = load_manifest(settings.manifest_path)
    stats = {"remote": len(remote), "downloaded": 0, "skipped": 0, "failed": 0, "removed": 0}
    used_paths: set[str] = set()
    new_manifest: dict = {}

    for i, f in enumerate(sorted(remote, key=lambda x: (x.rel_dir, x.name)), 1):
        rel_dir = "/".join(_safe(p) for p in f.rel_dir.split("/") if p)
        name = _safe(f.name)
        rel = f"{rel_dir}/{name}".strip("/")
        if rel.lower() in used_paths:  # trùng tên trong cùng thư mục
            stem = Path(name).stem
            rel = f"{rel_dir}/{stem}__{f.id[:8]}.pdf".strip("/")
        used_paths.add(rel.lower())
        dest = settings.pdf_dir / rel
        old = manifest.get(f.id)
        unchanged = (
            old and old.get("path") == rel and dest.exists()
            and (not f.modified or old.get("modified") == f.modified)
            and (not f.md5 or old.get("md5") == f.md5)
        )
        entry = {**asdict(f), "path": rel, "view_url": f.view_url}
        if unchanged and not force:
            stats["skipped"] += 1
            new_manifest[f.id] = entry
            continue
        try:
            log.info("[%d/%d] Tải %s", i, len(remote), rel)
            if key:
                download_via_api(session, f, key, dest)
            else:
                download_public(session, f, dest)
            stats["downloaded"] += 1
            new_manifest[f.id] = entry
        except Exception as exc:
            stats["failed"] += 1
            log.error("Lỗi tải %s: %s", rel, exc)
            if old and dest.exists():
                new_manifest[f.id] = old

    # Xoá file đã bị gỡ khỏi Drive
    for fid, old in manifest.items():
        if fid not in new_manifest:
            p = settings.pdf_dir / old.get("path", "")
            if old.get("path") and p.exists():
                p.unlink()
                stats["removed"] += 1

    settings.manifest_path.parent.mkdir(parents=True, exist_ok=True)
    settings.manifest_path.write_text(json.dumps(new_manifest, ensure_ascii=False, indent=1), encoding="utf-8")
    return stats
