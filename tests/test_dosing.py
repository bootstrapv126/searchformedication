import pytest

from app.dosing import Patient, derive, find_conditions, fmt, parse_num, personalize, segments
from app.textnorm import normalize


# ---------------------------------------------------------------- công thức
def test_cockcroft_gault_and_ckd_epi():
    d = derive(Patient(age=70, sex="F", weight=60, scr=1.2, scr_unit="mgdl"))
    # (140-70)*60/(72*1.2)*0.85 = 41.3
    assert d.crcl_cg == pytest.approx(41.3, abs=0.1)
    assert d.renal == d.crcl_cg and d.renal_stage == "trung_binh"
    # CKD-EPI 2021, nữ 70 tuổi, Scr 1.2 mg/dL: 142 × (1.2/0.7)^-1.2 × 0.9938^70 × 1.012 = 48.7
    assert d.egfr_ckdepi == pytest.approx(48.7, abs=0.1)


def test_umol_conversion_and_direct_gfr_priority():
    d = derive(Patient(age=50, sex="M", weight=80, scr=88.4))  # = 1 mg/dL
    assert d.scr_mgdl == 1.0 and d.crcl_cg == pytest.approx(100, abs=0.1)
    d = derive(Patient(age=50, sex="M", weight=80, scr=88.4, gfr=25))
    assert d.renal == 25 and d.renal_stage == "nang" and d.renal_source == "nhập trực tiếp"


def test_obese_uses_adjusted_weight():
    d = derive(Patient(age=40, sex="M", weight=120, height=175, scr=1.0, scr_unit="mgdl"))
    assert d.ibw == pytest.approx(70.3, abs=0.1) and d.adjbw == pytest.approx(90.2, abs=0.1)
    assert d.renal == d.crcl_cg_adj < d.crcl_cg


def test_pediatric_schwartz_bsa_age_months():
    d = derive(Patient(age=18, age_unit="thang", weight=11, height=80, scr=30))
    assert d.age_group == "Trẻ em" and d.age_years == 1.5
    assert d.egfr_schwartz == pytest.approx(0.413 * 80 / (30 / 88.4), abs=0.1)
    assert d.bsa == pytest.approx(0.49, abs=0.01)
    assert d.crcl_cg is None  # Cockcroft-Gault không dùng cho trẻ em


def test_child_pugh():
    d = derive(Patient(bilirubin=40, albumin=30, inr=1.8, ascites="mild", enceph="none"))
    assert d.child_pugh_score == 2 + 2 + 2 + 2 + 1 and d.child_pugh == "B"
    assert derive(Patient(hepatic="C")).child_pugh == "C"


def test_number_parsing():
    assert parse_num("1,5") == 1.5 and parse_num("1.500") == 1500 and parse_num("0.25") == 0.25
    assert fmt(1500) == "1500" and fmt(2.5) == "2,5"


# ---------------------------------------------------------- nhận diện điều kiện
def labels(text):
    return [(c.kind, c.label) for c in find_conditions(normalize(text))]


def test_conditions():
    assert labels("Trẻ em từ 6 đến 12 tuổi") == [("age", "6–12 tuổi")]
    assert labels("Người lớn và trẻ em trên 40 kg") == [("age", "Người lớn (≥ 18)"), ("age", "Trẻ em (< 18)"),
                                                         ("weight", "≥ 40 kg")]
    assert labels("ClCr 10-30 ml/phút") == [("renal", "ClCr 10–30 mL/phút")]
    assert labels("Suy thận nặng") == [("renal", "Suy thận nặng")]
    assert labels("Suy gan nhẹ đến trung bình") == [("hepatic", "Suy gan Child-Pugh A/B")]
    assert labels("Phụ nữ có thai và cho con bú") == [("pregnancy", "Có thai"), ("lactation", "Cho con bú")]


def test_duration_is_not_age():
    assert labels("Dùng trong 3-6 tháng") == []
    assert labels("Uống 2-3 lần/ngày trong 5-7 ngày") == []


def test_mg_per_kg_is_not_weight_condition():
    assert labels("20-40 mg/kg/ngày") == []


def test_context_inheritance():
    segs = segments("lieu_dung", "Trẻ em:\n- dưới 40 kg: 20 mg/kg/ngày.\nSuy gan nặng: không dùng.")
    assert [c.kind for c in segs[0].conds] == ["age", "weight"]
    assert [c.kind for c in segs[1].conds] == ["hepatic"]  # ngữ cảnh "Trẻ em" không lan sang chủ đề mới


# ---------------------------------------------------------- đối chiếu bệnh nhân
LEAF = {"id": 1, "title": "Thuốc thử", "sections": [
    {"key": "lieu_dung", "content": (
        "Người lớn và trẻ em trên 40 kg: 1 viên x 2 lần/ngày.\n"
        "Trẻ em dưới 40 kg: 20-40 mg/kg/ngày, chia 3 lần, tối đa 1,5 g/ngày.\n"
        "Suy thận: ClCr 10-30 ml/phút: 1 viên mỗi 12 giờ. ClCr dưới 10 ml/phút: 1 viên mỗi 24 giờ.\n"
        "Trẻ từ 1 tháng đến 12 tuổi: 10-15 mg/kg/lần, cách 4-6 giờ, tối đa 60 mg/kg/ngày.")},
    {"key": "chong_chi_dinh", "content": "Suy gan nặng. Trẻ em dưới 3 tháng tuổi. Phụ nữ có thai."},
]}


def applies(r):
    return [x for x in r["dosing"] if x["status"] == "applies"]


def test_child_weight_based_with_division():
    r = personalize(LEAF, Patient(age=6, sex="M", weight=18))
    calc = next(c for x in applies(r) for c in x["calcs"] if c["expr"] == "20–40 mg/kg/ngày")
    assert calc["daily"] == "360–720 mg/ngày"
    assert calc["per_dose"] == "120–240 mg/lần (chia 3 lần)"


def test_max_daily_cap():
    r = personalize(LEAF, Patient(age=10, sex="F", weight=39))
    calc = next(c for x in applies(r) for c in x["calcs"] if c["expr"] == "20–40 mg/kg/ngày")
    assert calc["daily"] == "780–1500 mg/ngày"  # 40×39 = 1560 > 1500
    assert any("tối đa 1500" in w for w in calc["warnings"])


def test_per_dose_with_interval_and_per_kg_max():
    r = personalize(LEAF, Patient(age=4, sex="M", weight=16))
    calc = next(c for x in applies(r) for c in x["calcs"] if c["expr"] == "10–15 mg/kg/lần")
    assert calc["per_dose"] == "160–240 mg/lần"
    assert calc["daily"].startswith("640–960 mg/ngày")  # chặn ở 60 mg/kg × 16


def test_renal_adjustment_selected():
    r = personalize(LEAF, Patient(age=75, sex="M", weight=60, gfr=20))
    txt = [x["html"] for x in applies(r)]
    assert any("mỗi 12 giờ" in t for t in txt) and not any("mỗi 24 giờ" in t for t in txt)
    assert any("chức năng thận" in s["text"] for s in r["summary"])


def test_contraindication_alerts():
    r = personalize(LEAF, Patient(age=30, sex="F", weight=55, hepatic="C", pregnant=True))
    high = [a for a in r["alerts"] if a["level"] == "cao"]
    assert {b["label"] for a in high for b in a["badges"]} >= {"Suy gan Child-Pugh C", "Có thai"}
    assert r["summary"][0]["level"] == "cao"
    r = personalize(LEAF, Patient(age=30, sex="M", weight=70, hepatic="none"))
    assert not [a for a in r["alerts"] if a["level"] == "cao"]


def test_missing_data_reported():
    r = personalize(LEAF, Patient(age=5))
    calcs = [c for x in r["dosing"] for c in x["calcs"]]
    assert calcs and all("Cần nhập cân nặng." in c["warnings"] for c in calcs)
    assert any(x["status"] == "maybe" for x in r["dosing"])


def test_no_renal_guidance_flagged():
    leaf = {"id": 2, "title": "X", "sections": [{"key": "lieu_dung", "content": "Người lớn: 1 viên/ngày."}]}
    r = personalize(leaf, Patient(age=60, sex="M", weight=70, gfr=25, hepatic="B"))
    texts = " ".join(s["text"] for s in r["summary"])
    assert "không nêu hướng dẫn chỉnh liều theo chức năng thận" in texts and "suy gan" in texts


def test_dose_api_on_index(engine, settings, monkeypatch):
    import importlib

    from fastapi.testclient import TestClient

    monkeypatch.setenv("DATA_DIR", str(settings.data_dir))
    monkeypatch.setenv("APP_USERNAME", "")
    import app.main as m

    importlib.reload(m)
    c = TestClient(m.app)
    engine.refresh()
    ids = {d["title"]: d["id"] for d in engine.drugs}
    r = c.post("/api/dose", json={"patient": {"age": 6, "sex": "M", "weight": 18},
                                   "drug_ids": [ids["Midatan 500+125"], ids["Paracetamol 250mg"]]})
    assert r.status_code == 200
    res = r.json()["results"]
    mid = next(x for x in res if x["title"].startswith("Midatan"))
    assert any(c_["daily"] == "360–720 mg/ngày" for x in mid["dosing"] for c_ in x["calcs"] if "daily" in c_)
    par = next(x for x in res if x["title"].startswith("Paracetamol"))
    assert any(c_["per_dose"] == "180–270 mg/lần" for x in par["dosing"] for c_ in x["calcs"] if "per_dose" in c_)
    assert c.post("/api/dose", json={"patient": {"age": -1}}).status_code == 422
    assert c.get("/tinh-lieu").status_code == 200


def test_short_contraindication_line_is_not_header():
    """Hồi quy: "Suy gan nặng. Quá mẫn…" từng bị hiểu là tiêu đề và bỏ sót chống chỉ định."""
    leaf = {"id": 3, "title": "P", "sections": [
        {"key": "chong_chi_dinh", "content": "Suy gan nặng. Quá mẫn với paracetamol."},
        {"key": "lieu_dung", "content": "Suy gan nặng\nKhông dùng"}]}
    r = personalize(leaf, Patient(age=60, sex="F", weight=50, hepatic="C"))
    assert [a["level"] for a in r["alerts"]] == ["cao"]
    assert [b["label"] for x in r["dosing"] for b in x["badges"]] == ["Suy gan Child-Pugh C"]


def test_paracetamol_fixture_contraindication(engine):
    engine.refresh()
    did = next(d["id"] for d in engine.drugs if d["title"] == "Paracetamol 250mg")
    r = personalize(engine.drug(did), Patient(age=78, sex="F", weight=52, scr=190, hepatic="C"))
    assert any(a["level"] == "cao" and "Suy gan" in a["html"] for a in r["alerts"])
