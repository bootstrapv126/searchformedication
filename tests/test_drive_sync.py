"""Kiểm thử đồng bộ Drive bằng phản hồi giả lập (không cần mạng)."""

import json

import pytest

from app import drive_sync
from app.config import Settings

PDF = b"%PDF-1.4 fake"

FOLDER_HTML = {
    "ROOT": """<div class="flip-entries">
      <div class="flip-entry" id="entry-F1" tabindex="0"><a href="https://drive.google.com/drive/folders/F1" target="_blank">
        <div class="flip-entry-info"><div class="flip-entry-title">HDSD THUỐC TÂY Y</div></div></a></div>
      <div class="flip-entry" id="entry-P0"><a href="https://drive.google.com/file/d/P0/view?usp=drive_web">
        <div class="flip-entry-title">Ghi chú.pdf</div></a></div></div>""",
    "F1": """<div class="flip-entry" id="entry-P1"><a href="https://drive.google.com/file/d/P1/view?usp=drive_web">
        <div class="flip-entry-info"><div class="flip-entry-title">Doxazosin DWP 4mg.pdf</div></div></a></div>
      <div class="flip-entry" id="entry-X"><a href="https://drive.google.com/file/d/X/view"><div class="flip-entry-title">anh.jpg</div></a></div>""",
}


class FakeResp:
    def __init__(self, text="", content=b"", status=200, js=None):
        self.text, self.content, self.status_code, self._js = text, content, status, js

    def raise_for_status(self):
        pass

    def json(self):
        return self._js

    def iter_content(self, n):
        yield self.content


class FakeSession:
    def __init__(self, api=False):
        self.api = api
        self.calls = []

    def get(self, url, params=None, **kw):
        self.calls.append((url, params))
        if "embeddedfolderview" in url:
            return FakeResp(text=FOLDER_HTML[params["id"]])
        if url.endswith("/files"):
            q = params["q"]
            if "'ROOT'" in q:
                files = [{"id": "F1", "name": "HDSD THUỐC TÂY Y", "mimeType": drive_sync.FOLDER_MIME}]
            else:
                files = [{"id": "P1", "name": "Doxazosin DWP 4mg.pdf", "mimeType": "application/pdf",
                          "modifiedTime": "2024-12-17T01:35:43Z", "md5Checksum": "abc"},
                         {"id": "S1", "name": "Lối tắt", "mimeType": drive_sync.SHORTCUT_MIME,
                          "shortcutDetails": {"targetId": "P2", "targetMimeType": "application/pdf"}}]
            return FakeResp(js={"files": files})
        return FakeResp(content=PDF)


@pytest.fixture
def st(tmp_path):
    return Settings(tmp_path, tmp_path / "pdfs", tmp_path / "db.sqlite", "ROOT", "", False, "vie", "", "")


def test_public_mode(st, monkeypatch):
    fake = FakeSession()
    monkeypatch.setattr(drive_sync.requests, "Session", lambda: fake)
    stats = drive_sync.sync(st)
    assert stats["downloaded"] == 2
    assert (st.pdf_dir / "HDSD THUỐC TÂY Y" / "Doxazosin DWP 4mg.pdf").read_bytes() == PDF
    man = json.loads(st.manifest_path.read_text())
    assert man["P1"]["view_url"] == "https://drive.google.com/file/d/P1/view"


def test_api_mode_incremental(st, monkeypatch):
    st.google_api_key = "KEY"
    fake = FakeSession(api=True)
    monkeypatch.setattr(drive_sync.requests, "Session", lambda: fake)
    assert drive_sync.sync(st)["downloaded"] == 2  # gồm cả file qua lối tắt
    again = drive_sync.sync(st)
    assert again["downloaded"] == 0 and again["skipped"] == 2


def test_rejects_non_pdf(st, monkeypatch):
    class HtmlSession(FakeSession):
        def get(self, url, params=None, **kw):
            if "usercontent" in url:
                return FakeResp(content=b"<html>login</html>")
            return super().get(url, params, **kw)

    monkeypatch.setattr(drive_sync.requests, "Session", lambda: HtmlSession())
    stats = drive_sync.sync(st)
    assert stats["failed"] == 2 and not list(st.pdf_dir.rglob("*.pdf"))
