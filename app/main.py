"""Web app FastAPI."""

from __future__ import annotations

import base64
import secrets
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, Field

from .dosing import Patient, derive, derived_dict, personalize

from . import __version__
from .ai_history import AIHistory
from .antibiogram import ABX, AWARE_LABEL, AntibiogramStore
from .ai_lookup import STATUS_LABELS, AILookup, AskRequest, domain_groups, patient_summary, sse
from .config import get_settings
from .search import SearchEngine, highlight_html
from .sections import SECTION_LABELS, SECTION_ORDER

settings = get_settings()
engine = SearchEngine(settings.db_path)
ai_history = AIHistory(settings.ai_db_path)
ai = AILookup(settings, ai_history, engine)
ksd = AntibiogramStore(settings.data_dir / "antibiogram")
HERE = Path(__file__).parent

app = FastAPI(title="Tra cứu thuốc chuyên sâu", version=__version__)
app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
templates = Jinja2Templates(directory=HERE / "templates")

FILTER_SECTIONS = [k for k in SECTION_ORDER if k not in ("tong_quan", "mo_ta", "nha_san_xuat")]


@app.middleware("http")
async def basic_auth(request: Request, call_next):
    """Bảo vệ bằng mật khẩu nếu đặt APP_USERNAME/APP_PASSWORD."""
    if settings.app_username and settings.app_password and request.url.path != "/healthz":
        header = request.headers.get("authorization", "")
        ok = False
        if header.lower().startswith("basic "):
            try:
                user, _, pwd = base64.b64decode(header[6:]).decode("utf-8").partition(":")
                ok = secrets.compare_digest(user, settings.app_username) and secrets.compare_digest(
                    pwd, settings.app_password)
            except Exception:
                ok = False
        if not ok:
            return Response("Cần đăng nhập", status_code=401,
                            headers={"WWW-Authenticate": 'Basic realm="Tra cuu thuoc", charset="UTF-8"'})
    return await call_next(request)


def _ctx(request: Request, **kw) -> dict:
    engine.refresh()
    return {
        "request": request, "categories": engine.categories, "drug_count": len(engine.drugs),
        "sections": [(k, SECTION_LABELS[k]) for k in FILTER_SECTIONS], "version": __version__, **kw,
    }


# ---------------------------------------------------------------------------
# Trang HTML
# ---------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    return templates.TemplateResponse(request, "index.html", _ctx(request))


@app.get("/thuoc/{drug_id}", response_class=HTMLResponse)
def drug_page(request: Request, drug_id: int, q: str = ""):
    d = engine.drug(drug_id)
    if not d:
        raise HTTPException(404, "Không tìm thấy thuốc")
    rx = engine.plan(q).highlight_regex() if q.strip() else None
    for s in d["sections"]:
        s["html"] = highlight_html(s["content"], rx)
        s["hits"] = s["html"].count("<mark>")
    return templates.TemplateResponse(request, "drug.html", _ctx(
        request, d=d, q=q, related=engine.related(drug_id), has_pdf=(settings.pdf_dir / d["file_path"]).exists()))


@app.get("/tuong-tac", response_class=HTMLResponse)
def interactions_page(request: Request):
    return templates.TemplateResponse(request, "interactions.html", _ctx(request))


@app.get("/so-sanh", response_class=HTMLResponse)
def compare_page(request: Request, ids: str = ""):
    id_list = [int(x) for x in ids.split(",") if x.strip().isdigit()][:4]
    return templates.TemplateResponse(request, "compare.html", _ctx(request, cmp=engine.compare(id_list), ids=id_list))


@app.get("/tinh-lieu", response_class=HTMLResponse)
def dose_page(request: Request):
    return templates.TemplateResponse(request, "dose.html", _ctx(request))


@app.get("/hoi-ai", response_class=HTMLResponse)
def ai_page(request: Request, q: str = "", drugs: str = ""):
    picked = []
    for x in drugs.split(","):
        if x.strip().isdigit() and (d := engine.drug(int(x))):
            picked.append({"id": d["id"], "title": d["title"]})
    return templates.TemplateResponse(request, "ai.html", _ctx(
        request, q=q, picked=picked[:5], groups=domain_groups(ai.domains), model=settings.ai_model))


@app.get("/lich-su-ai", response_class=HTMLResponse)
def ai_history_page(request: Request, q: str = ""):
    return templates.TemplateResponse(request, "ai_history.html", _ctx(request, q=q, total=ai_history.count()))


@app.get("/lich-su-ai/{qid}", response_class=HTMLResponse)
def ai_record_page(request: Request, qid: int):
    rec = ai_history.get(qid)
    if not rec:
        raise HTTPException(404, "Không tìm thấy bản ghi")
    return templates.TemplateResponse(request, "ai_record.html", _ctx(
        request, rec=rec, status_label=STATUS_LABELS.get(rec["status"], rec["status"])))


@app.get("/khang-sinh", response_class=HTMLResponse)
def abx_page(request: Request):
    ab = ksd.get()
    return templates.TemplateResponse(request, "antibiogram.html", _ctx(
        request, datasets=ksd.names(), has_data=ab is not None, aware=AWARE_LABEL))


@app.get("/pdf/{drug_id}")
def pdf(drug_id: int):
    d = engine.drug(drug_id)
    if not d:
        raise HTTPException(404)
    path = (settings.pdf_dir / d["file_path"]).resolve()
    if not path.is_relative_to(settings.pdf_dir) or not path.exists():
        raise HTTPException(404, "Không có file PDF trên máy chủ")
    return FileResponse(path, media_type="application/pdf", content_disposition_type="inline",
                        filename=d["file_name"])


# ---------------------------------------------------------------------------
# API JSON
# ---------------------------------------------------------------------------

@app.get("/api/search")
def api_search(q: str = "", section: str | None = None, category: str | None = None,
               limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0), smart: bool = True):
    if section and section not in SECTION_LABELS:
        raise HTTPException(400, "Mục không hợp lệ")
    return engine.search(q, section=section, category=category or None, limit=limit, offset=offset, smart=smart)


@app.get("/api/suggest")
def api_suggest(q: str = "", limit: int = Query(8, ge=1, le=20)):
    return engine.suggest(q, limit)


@app.get("/api/drugs/{drug_id}")
def api_drug(drug_id: int):
    d = engine.drug(drug_id)
    if not d:
        raise HTTPException(404)
    return d


class InteractionRequest(BaseModel):
    items: list[str]


@app.post("/api/interactions")
def api_interactions(body: InteractionRequest):
    items = [i for i in body.items if i.strip()][:10]
    if len(items) < 2:
        raise HTTPException(400, "Cần ít nhất 2 thuốc")
    return engine.interactions(items)


class PatientIn(BaseModel):
    age: float | None = Field(None, ge=0, le=130)
    age_unit: str = Field("nam", pattern="^(nam|thang)$")
    sex: str | None = Field(None, pattern="^(M|F)$")
    weight: float | None = Field(None, gt=0, le=400)
    height: float | None = Field(None, ge=30, le=250)
    scr: float | None = Field(None, gt=0, le=3000)
    scr_unit: str = Field("umol", pattern="^(umol|mgdl)$")
    gfr: float | None = Field(None, ge=0, le=250)
    hepatic: str = Field("unknown", pattern="^(unknown|none|A|B|C)$")
    bilirubin: float | None = Field(None, ge=0, le=1500)
    bili_unit: str = Field("umol", pattern="^(umol|mgdl)$")
    albumin: float | None = Field(None, ge=5, le=70)
    inr: float | None = Field(None, ge=0.5, le=15)
    ascites: str | None = Field(None, pattern="^(none|mild|severe)$")
    enceph: str | None = Field(None, pattern="^(none|mild|severe)$")
    pregnant: bool = False
    breastfeeding: bool = False


class DoseRequest(BaseModel):
    patient: PatientIn
    drug_ids: list[int] = []


@app.post("/api/dose")
def api_dose(body: DoseRequest):
    """Chỉ số bệnh nhân + đối chiếu liều/chống chỉ định trong tờ HDSD của các thuốc đã chọn."""
    p = Patient(**body.patient.model_dump())
    d = derive(p)
    results = []
    for did in body.drug_ids[:20]:
        drug = engine.drug(did)
        if drug:
            results.append(personalize(drug, p, d))
    return {"derived": derived_dict(d), "results": results}


# ---------------------------------------------------------------------------
# Tra cứu AI + lịch sử
# ---------------------------------------------------------------------------

class AskIn(BaseModel):
    question: str = Field(..., min_length=3, max_length=4000)
    drug_ids: list[int] = Field(default_factory=list, max_length=5)
    patient: PatientIn | None = None
    use_local: bool = True


@app.post("/api/ai/ask")
def api_ai_ask(body: AskIn):
    """Hỏi AI, trả về luồng Server-Sent Events; kết quả cuối được lưu vào lịch sử."""
    summary, snapshot = "", None
    if body.patient is not None:
        raw = body.patient.model_dump()
        dd = derived_dict(derive(Patient(**raw)))
        summary = patient_summary(dd, raw)
        if summary:
            snapshot = {"summary": summary, "input": {k: v for k, v in raw.items() if v not in (None, False, "")}}
    req = AskRequest(question=body.question, drug_ids=body.drug_ids, patient_summary=summary,
                     patient_snapshot=snapshot, use_local=body.use_local)

    def gen():
        for ev in ai.ask(req):
            yield sse(ev)

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/api/ai/config")
def api_ai_config():
    return {"model": settings.ai_model, "effort": settings.ai_effort, "domains": ai.domains,
            "max_searches": settings.ai_max_searches, "max_fetches": settings.ai_max_fetches}


@app.get("/api/ai/history")
def api_ai_history(q: str = "", drug: str = "", starred: bool = False, status: str = "",
                   limit: int = Query(20, ge=1, le=100), offset: int = Query(0, ge=0)):
    return ai_history.list(q=q, drug=drug, starred=starred, status=status, limit=limit, offset=offset)


@app.get("/api/ai/history/{qid}")
def api_ai_record(qid: int):
    rec = ai_history.get(qid)
    if not rec:
        raise HTTPException(404)
    return rec


class RecordPatch(BaseModel):
    starred: bool | None = None
    note: str | None = Field(None, max_length=4000)


@app.patch("/api/ai/history/{qid}")
def api_ai_record_patch(qid: int, body: RecordPatch):
    rec = ai_history.update(qid, starred=body.starred, note=body.note)
    if not rec:
        raise HTTPException(404)
    return rec


@app.delete("/api/ai/history/{qid}")
def api_ai_record_delete(qid: int):
    if not ai_history.delete(qid):
        raise HTTPException(404)
    return {"ok": True}


@app.get("/api/ai/export")
def api_ai_export(format: str = Query("json", pattern="^(json|csv)$")):
    if format == "csv":
        return Response(ai_history.export_csv(), media_type="text/csv; charset=utf-8",
                        headers={"Content-Disposition": 'attachment; filename="lich_su_ai.csv"'})
    return JSONResponse(ai_history.export_all(),
                        headers={"Content-Disposition": 'attachment; filename="lich_su_ai.json"'})


# ---------------------------------------------------------------------------
# Kháng sinh đồ & gợi ý kháng sinh
# ---------------------------------------------------------------------------

def _ksd(dataset: str | None):
    ab = ksd.get(dataset)
    if ab is None:
        raise HTTPException(404, "Chưa có dữ liệu kháng sinh đồ (dùng: python -m app.cli ksd-import <file>)")
    return ab


@app.get("/api/ksd/options")
def api_ksd_options(dataset: str | None = None):
    return _ksd(dataset).options() | {"datasets": ksd.names()}


@app.get("/api/ksd/organism")
def api_ksd_organism(org: str, area: str = "", site: str = "", severe: bool = False, dataset: str | None = None):
    return _ksd(dataset).for_organism(org, area, site, severe)


@app.get("/api/ksd/empiric")
def api_ksd_empiric(area: str = "", site: str = "", severe: bool = False, dataset: str | None = None):
    return _ksd(dataset).empiric(area, site, severe)


@app.get("/api/ksd/drug")
def api_ksd_drug(drug: str, area: str = "", dataset: str | None = None):
    if drug not in ABX and drug not in _ksd(dataset).antibiotics:
        raise HTTPException(404, "Không có kháng sinh này trong dữ liệu")
    return _ksd(dataset).for_drug(drug, area)


@app.get("/api/ksd/export.csv")
def api_ksd_export(dataset: str | None = None):
    import json as _json

    from .antibiogram_import import to_csv

    ab = _ksd(dataset)
    data = _json.loads(ksd.files()[ab.name].read_text(encoding="utf-8"))
    return Response(to_csv(data), media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="khang_sinh_do_{ab.name}.csv"'})


@app.get("/api/stats")
def api_stats():
    engine.refresh()
    c = engine.conn
    return {
        "drugs": len(engine.drugs),
        "categories": {cat: sum(1 for d in engine.drugs if d["category"] == cat) for cat in engine.categories},
        "sections": c.execute("SELECT count(*) FROM sections").fetchone()[0],
        "no_text": c.execute("SELECT count(*) FROM drugs WHERE char_count < 50").fetchone()[0],
        "terms": len(engine.vocab),
    }


@app.get("/healthz")
def healthz():
    return JSONResponse({"ok": True})
