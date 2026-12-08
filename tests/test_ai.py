"""Tra cứu AI: dùng client giả lập, không gọi API thật."""

import importlib
import json
from types import SimpleNamespace as NS

import anthropic
import httpx2
import pytest
from fastapi.testclient import TestClient

from app.ai_history import AIHistory
from app.ai_lookup import TRUSTED_DOMAINS, AILookup, AskRequest


# ---------------------------------------------------------------- client giả
def ev(type_, **kw):
    return NS(type=type_, **kw)


def search_turn(query="amoxicillin breastfeeding", answer_parts=None, stop="end_turn"):
    """Một lượt: tìm web -> kết quả -> trả lời có trích dẫn."""
    tool = NS(type="server_tool_use", id="srv1", name="web_search", input={"query": query})
    results = NS(type="web_search_tool_result", tool_use_id="srv1", content=[
        NS(type="web_search_result", url="https://www.ncbi.nlm.nih.gov/books/NBK501922/",
           title="Amoxicillin - LactMed", page_age="2024-03-01"),
        NS(type="web_search_result", url="https://www.drugs.com/breastfeeding/amoxicillin.html",
           title="Amoxicillin use while Breastfeeding", page_age=None),
    ])
    answer_parts = answer_parts or [
        ("**Tóm tắt**\n- Amoxicilin tương thích với cho con bú", [NS(
            type="web_search_result_location", url="https://www.ncbi.nlm.nih.gov/books/NBK501922/",
            title="Amoxicillin - LactMed", cited_text="Amoxicillin is acceptable in nursing mothers.",
            encrypted_index="x")]),
        ("\n- Theo dõi tiêu chảy ở trẻ bú mẹ.\n", []),
    ]
    texts = [NS(type="text", text=t, citations=c or None) for t, c in answer_parts]
    events = [
        ev("content_block_start", index=0, content_block=NS(type="server_tool_use", name="web_search", id="srv1")),
        ev("content_block_stop", index=0, content_block=tool),
        ev("content_block_stop", index=1, content_block=results),
        *[ev("text", text=t.text, snapshot="") for t in texts],
    ]
    msg = NS(content=[tool, results, *texts], stop_reason=stop, model="claude-opus-5-5",
             usage=NS(input_tokens=1200, output_tokens=300, cache_read_input_tokens=0,
                      cache_creation_input_tokens=0,
                      server_tool_use=NS(web_search_requests=1, web_fetch_requests=0)))
    return events, msg


class FakeStream:
    def __init__(self, events, msg):
        self.events, self.msg = events, msg

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __iter__(self):
        return iter(self.events)

    def get_final_message(self):
        return self.msg


class FakeClient:
    def __init__(self, turns):
        self.turns = list(turns)   # mỗi phần tử: (events, msg) hoặc Exception
        self.calls = []
        self.beta = NS(messages=NS(stream=self._stream))

    def _stream(self, **kw):
        self.calls.append(json.loads(json.dumps(kw, default=lambda o: o.__dict__)))
        t = self.turns.pop(0)
        if isinstance(t, Exception):
            raise t
        return FakeStream(*t)


def bad_request(msg):
    req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    return anthropic.BadRequestError(msg, response=httpx2.Response(400, request=req), body=None)


@pytest.fixture
def lookup(settings, engine, tmp_path):
    hist = AIHistory(tmp_path / "ai.db")

    def make(turns):
        fake = FakeClient(turns)
        lk = AILookup(settings, hist, engine, client_factory=lambda: fake)
        return lk, fake

    return make, hist


def amox_id(engine):
    return engine.search("amoxicilin")["results"][0]["id"]


# ---------------------------------------------------------------- kiểm thử
def test_ask_streams_cites_and_saves(lookup, engine):
    make, hist = lookup
    lk, fake = make([search_turn()])
    out = list(lk.ask(AskRequest(question="Amoxicilin có dùng được khi cho con bú không?",
                                 drug_ids=[amox_id(engine)], patient_summary="Tuổi: 30 năm")))
    kinds = [e["type"] for e in out]
    assert kinds[0] == "local" and "search" in kinds and "results" in kinds and "text" in kinds
    assert kinds[-1] == "done"

    # yêu cầu gửi đi: model, thinking thích ứng, chỉ nguồn uy tín, ngữ cảnh nội bộ
    call = fake.calls[0]
    assert call["model"] == "claude-opus-5-5"
    assert call["thinking"] == {"type": "adaptive"}
    assert call["fallbacks"] == "default" and "server-side-fallback-2026-07-01" in call["betas"]
    tools = {t["name"]: t for t in call["tools"]}
    assert tools["web_search"]["type"] == "web_search_20260318"
    assert tools["web_search"]["allowed_domains"] == TRUSTED_DOMAINS
    assert tools["web_fetch"]["allowed_domains"] == TRUSTED_DOMAINS
    prompt = call["messages"][0]["content"]
    assert "<to_hdsd_noi_bo>" in prompt and "Amoxicilin" in prompt and "<benh_nhan>" in prompt
    assert "ngày" not in call["system"].lower() or "2026" not in call["system"]  # system ổn định

    rec = out[-1]["record"]
    assert rec["status"] == "ok" and rec["id"]
    assert "cho con bú[1]" in rec["answer"]
    cited = [s for s in rec["sources"] if s["cited"]]
    assert cited[0]["n"] == 1 and cited[0]["domain"] == "ncbi.nlm.nih.gov"
    assert cited[0]["quotes"] == ["Amoxicillin is acceptable in nursing mothers."]
    assert any(not s["cited"] and s["domain"] == "drugs.com" for s in rec["sources"])
    assert rec["searches"] == [{"kind": "search", "query": "amoxicillin breastfeeding"}]
    assert rec["usage"]["web_search_requests"] == 1
    assert rec["local_refs"][0]["title"].startswith("Amoxicilin")

    # truy xuất lại: không dấu, theo tên thuốc
    found = hist.list(q="amoxicilin cho con bu")
    assert found["total"] == 1 and found["items"][0]["source_count"] == 1
    assert hist.list(drug="amoxicilin")["total"] == 1
    assert hist.list(q="vancomycin")["total"] == 0


def test_pause_turn_is_resumed(lookup):
    make, _ = lookup
    first = search_turn(answer_parts=[("Đang tra cứu thêm. ", [])], stop="pause_turn")
    second = search_turn(query="amoxicillin dose renal", answer_parts=[("Liều 500 mg mỗi 12 giờ.", [])])
    lk, fake = make([first, second])
    out = list(lk.ask(AskRequest(question="Liều amoxicilin suy thận", use_local=False)))
    assert len(fake.calls) == 2
    resumed = fake.calls[1]["messages"]
    assert resumed[-1]["role"] == "assistant" and len(resumed) == 2
    rec = out[-1]["record"]
    assert rec["answer"] == "Đang tra cứu thêm. Liều 500 mg mỗi 12 giờ."
    assert len(rec["searches"]) == 2 and rec["usage"]["input_tokens"] == 2400


def test_rejected_domain_is_dropped_and_retried(lookup):
    make, _ = lookup
    lk, fake = make([bad_request("tools.0.allowed_domains.2: domain not accessible"), search_turn()])
    out = list(lk.ask(AskRequest(question="Amoxicilin cho con bú", use_local=False)))
    assert out[-1]["type"] == "done"
    assert TRUSTED_DOMAINS[2] not in fake.calls[1]["tools"][0]["allowed_domains"]
    assert any(e["type"] == "status" and TRUSTED_DOMAINS[2] in e["text"] for e in out)


def test_refusal_saved_with_status(lookup):
    make, hist = lookup
    events, msg = search_turn(answer_parts=[("", [])])
    msg.stop_reason = "refusal"
    msg.content = []
    lk, _ = make([(events[:0], msg)])
    out = list(lk.ask(AskRequest(question="câu hỏi bị từ chối", use_local=False)))
    rec = out[-1]["record"]
    assert rec["status"] == "refusal" and rec["error"]


def test_auth_error_not_saved(lookup):
    make, hist = lookup
    req = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    err = anthropic.AuthenticationError("bad key", response=httpx2.Response(401, request=req), body=None)
    lk, _ = make([err])
    out = list(lk.ask(AskRequest(question="bất kỳ", use_local=False)))
    assert out[-1]["type"] == "error" and "ant auth login" in out[-1]["message"]
    assert hist.count() == 0


# ---------------------------------------------------------------- web
@pytest.fixture(scope="module")
def web(settings, engine):
    mp = pytest.MonkeyPatch()
    for k, v in {"DATA_DIR": str(settings.data_dir), "APP_USERNAME": "", "APP_PASSWORD": "",
                 "AI_DB_PATH": str(settings.data_dir / "ai_web.db")}.items():
        mp.setenv(k, v)
    import app.main as m

    importlib.reload(m)
    yield m, TestClient(m.app)
    mp.undo()


def sse_events(text):
    return [json.loads(line[5:]) for line in text.splitlines() if line.startswith("data:")]


def test_web_ask_history_flow(web, engine):
    m, client = web
    fake = FakeClient([search_turn()])
    m.ai._client = fake
    did = amox_id(engine)
    assert client.get(f"/hoi-ai?drugs={did}").status_code == 200
    r = client.post("/api/ai/ask", json={
        "question": "Amoxicilin cho con bú?", "drug_ids": [did],
        "patient": {"age": 30, "sex": "F", "weight": 55, "breastfeeding": True}})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    evs = sse_events(r.text)
    rec = evs[-1]["record"]
    assert evs[-1]["type"] == "done" and rec["patient"]["summary"]
    assert "Đang cho con bú" in fake.calls[0]["messages"][0]["content"]

    lst = client.get("/api/ai/history", params={"q": "amoxicilin"}).json()
    assert lst["total"] == 1 and lst["items"][0]["id"] == rec["id"]
    page = client.get(f"/lich-su-ai/{rec['id']}")
    assert page.status_code == 200 and "Amoxicilin cho con bú?" in page.text
    assert client.get("/lich-su-ai").status_code == 200

    r = client.patch(f"/api/ai/history/{rec['id']}", json={"starred": True, "note": "đã kiểm chứng với BNF"})
    assert r.json()["starred"] and r.json()["note"]
    assert client.get("/api/ai/history", params={"q": "kiem chung bnf"}).json()["total"] == 1
    assert client.get("/api/ai/history", params={"starred": "true"}).json()["total"] == 1

    csv_text = client.get("/api/ai/export?format=csv").text
    assert "Amoxicilin cho con bú?" in csv_text and "ncbi.nlm.nih.gov" in csv_text
    assert client.get("/api/ai/export").json()[0]["id"] == rec["id"]

    assert client.post("/api/ai/ask", json={"question": "x"}).status_code == 422
    assert client.delete(f"/api/ai/history/{rec['id']}").json()["ok"]
    assert client.get(f"/api/ai/history/{rec['id']}").status_code == 404


def test_local_context_only_mentioned_drugs(lookup, engine):
    from app.ai_lookup import mentioned_drugs

    titles = [d["title"] for d in mentioned_drugs(engine, "amoxicillin có dùng cho mẹ cho con bú không, liều thế nào?")]
    assert titles and all(t.startswith(("Amoxicilin", "Midatan")) for t in titles)
    assert mentioned_drugs(engine, "liều vancomycin suy thận") == []
    make, _ = lookup
    lk, _ = make([])
    ctx, refs = lk.local_context(AskRequest(question="Sildenafil dùng chung doxazosin được không?"))
    assert {r["title"].split()[0] for r in refs} == {"Sildenafil", "Doxazosin"}
    assert "Paracetamol" not in ctx
