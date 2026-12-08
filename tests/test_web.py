import importlib

import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def client(settings, engine, monkeypatch_module):
    for k, v in {"DATA_DIR": str(settings.data_dir), "APP_USERNAME": "", "APP_PASSWORD": ""}.items():
        monkeypatch_module.setenv(k, v)
    import app.main as m

    importlib.reload(m)
    return TestClient(m.app)


@pytest.fixture(scope="module")
def monkeypatch_module():
    mp = pytest.MonkeyPatch()
    yield mp
    mp.undo()


def test_pages(client):
    assert client.get("/").status_code == 200
    r = client.get("/api/search", params={"q": "doxazosin"})
    did = r.json()["results"][0]["id"]
    page = client.get(f"/thuoc/{did}", params={"q": "sildenafil"})
    assert page.status_code == 200 and "<mark>sildenafil</mark>" in page.text
    assert client.get(f"/pdf/{did}").headers["content-type"] == "application/pdf"
    assert client.get("/tuong-tac").status_code == 200
    assert client.get(f"/so-sanh?ids={did}").status_code == 200
    assert client.get("/api/stats").json()["drugs"] == 5


def test_interactions_api(client):
    r = client.post("/api/interactions", json={"items": ["doxazosin dwp 4mg", "sildenafil"]})
    assert r.status_code == 200 and r.json()["pairs"][0]["findings"]
    assert client.post("/api/interactions", json={"items": ["x"]}).status_code == 400


def test_basic_auth(settings, engine, monkeypatch):
    monkeypatch.setenv("DATA_DIR", str(settings.data_dir))
    monkeypatch.setenv("APP_USERNAME", "ds")
    monkeypatch.setenv("APP_PASSWORD", "secret")
    import app.main as m

    importlib.reload(m)
    c = TestClient(m.app)
    assert c.get("/").status_code == 401
    assert c.get("/", auth=("ds", "secret")).status_code == 200
    assert c.get("/healthz").status_code == 200
