"""Gợi ý kháng sinh theo kháng sinh đồ."""

import importlib
import json

import pymupdf
import pytest
from fastapi.testclient import TestClient

from app.antibiogram import BUNDLED_DIR, Antibiogram, organism_info, site_info
from app.antibiogram_import import parse_csv, parse_pdf, to_csv


@pytest.fixture(scope="module")
def ab():
    return Antibiogram(json.loads((BUNDLED_DIR / "2024-2025.json").read_text(encoding="utf-8")), "2024-2025")


# ---------------------------------------------------------------- nhập dữ liệu
def make_pivot_pdf(path, cols, rows):
    """PDF giống bảng pivot Excel: tiêu đề xoay dọc, nhãn đậm cho khu vực/vị trí, tên vi khuẩn xuống dòng."""
    doc = pymupdf.open()
    page = doc.new_page(width=842, height=595)
    page.insert_text((30, 120), "Row Labels", fontname="tibo", fontsize=8)
    xs = [100 + 20 * i for i in range(len(cols) + 1)]
    for x, name in zip(xs, ["Sum of Số chủng phân lập", *[f"[{c}]" for c in cols]]):
        page.insert_text((x, 160), name, fontname="tiro", fontsize=8, rotate=90)
    y = 180
    for kind, label, values in rows:
        lines = [label] if kind != "org" else [label[:12], label[12:]]
        for i, part in enumerate(lines):
            page.insert_text((30 if kind != "org" else 34, y), part,
                             fontname="tibo" if kind != "org" else "tiro", fontsize=8)
            if i == len(lines) - 1:
                for x, v in zip(xs, values):
                    if v is not None:
                        w = pymupdf.get_text_length(str(v), fontname="tiro", fontsize=8)
                        page.insert_text((x + 11 - w, y), str(v), fontname="tiro", fontsize=8)
            y += 11
        y += 4
    doc.save(path)


def test_parse_pivot_pdf(tmp_path):
    cols = ["Amikacin", "Meropenem", "Colistin"]
    rows = [
        ("area", "ICU", [10]),
        ("site", "ho hap", [10]),
        ("org", "Acinetobacter baumanii", [6, 1, 0, None]),
        ("org", "Klebsiella pneumoniae", [4, 3, 2, None]),
        ("area", "non-ICU", [3]),
        ("site", "mau", [3]),
        ("org", "Escherichia coli", [3, 3, 3, None]),
    ]
    pdf = tmp_path / "ksd.pdf"
    make_pivot_pdf(pdf, cols, rows)
    d = parse_pdf(pdf)
    assert d["antibiotics"] == cols
    assert d["checks"] == []
    got = {(r["area"], r["site"], r["organism"]): (r["n"], r["s"]) for r in d["rows"]}
    assert got[("ICU", "ho hap", "Acinetobacter baumanii")] == (6, {"Amikacin": 1, "Meropenem": 0})
    assert got[("ICU", "ho hap", "Klebsiella pneumoniae")] == (4, {"Amikacin": 3, "Meropenem": 2})
    assert got[("non-ICU", "mau", "Escherichia coli")] == (3, {"Amikacin": 3, "Meropenem": 3})


def test_csv_roundtrip(ab):
    data = json.loads((BUNDLED_DIR / "2024-2025.json").read_text(encoding="utf-8"))
    back = parse_csv(to_csv(data))
    assert back["rows"] == data["rows"] and back["antibiotics"] == data["antibiotics"]
    with pytest.raises(ValueError):
        parse_csv("a,b\n1,2\n")
    # CSV có cột số chủng được làm KSĐ → tỷ lệ chính xác
    d = parse_csv("area,site,organism,n,Meropenem,Meropenem|tested\nICU,máu,E. coli,10,4,5\n")
    r = Antibiogram(d, "x").for_organism("escherichia coli")
    mero = next(i for g in r["groups"].values() for i in g if i["key"] == "Meropenem")
    assert mero["pct"] == 80.0 and mero["exact"]


def test_bundled_dataset_integrity(ab):
    assert sum(r.n for r in ab.rows) == 1182
    assert ab.import_checks == []
    assert {r.site for r in ab.rows} >= {"lung", "blood", "urine", "skin", "abdomen"}


# ---------------------------------------------------------------- tri thức nền
def test_name_normalisation():
    assert organism_info("Acinetobacter baumanii")["name"] == "Acinetobacter baumannii"
    assert organism_info("Enterobacter cloaceae")["key"] == "enterobacter cloacae"
    assert organism_info("Klebsiella aerogenes")["key"] == "klebsiella aerogenes"
    assert organism_info("Staphylococcus hominis")["group"] == "staph"
    assert organism_info("Staphylococcus aureus")["key"] == "staphylococcus aureus"
    assert site_info("Nước tiểu")[0] == site_info("tiết niệu")[0] == "urine"
    assert site_info("da-mô mềm")[0] == "skin"


def test_suspect_columns_detected(ab):
    # cột ertapenem/levofloxacin có vẻ ghi số chủng được thử thay vì số chủng nhạy
    assert ("*", "Ertapenem") in ab.suspect
    assert ("*", "Levofloxacin") in ab.suspect
    r = ab.for_organism("klebsiella pneumoniae", "non-ICU", "lung")
    assert "Ertapenem" in {i["key"] for i in r["groups"]["suspect"]}
    assert "Ertapenem" not in {i["key"] for i in r["groups"]["good"]}


# ---------------------------------------------------------------- gợi ý
def test_ecoli_urine_prefers_access(ab):
    r = ab.for_organism("escherichia coli", "non-ICU", "urine")
    good = r["groups"]["good"]
    assert r["first_choice"] == "Amikacin"            # nhóm Tiếp cận, >90% nhạy
    assert good[0]["aware"] == "A"
    assert [i["aware"] for i in good] == sorted([i["aware"] for i in good], key="AWR".index)
    labels = {m["label"]: m["pct"] for m in r["markers"]}
    assert 50 < labels["Kháng cephalosporin thế hệ 3 (gợi ý ESBL)"] < 65
    # tigecyclin bị loại ở vị trí tiết niệu
    assert "Tigecycline" in {i["key"] for i in r["groups"]["site"]}


def test_crab_icu_lung_has_no_first_choice(ab):
    r = ab.for_organism("acinetobacter baumannii", "ICU", "lung", severe=True)
    assert r["target"] == 90 and r["first_choice"] is None and not r["groups"]["good"]
    assert {m["label"]: m["pct"] for m in r["markers"]}["Kháng carbapenem"] > 90
    assert r["groups"]["poor"][0]["key"] == "Minocycline"
    intrinsic = {i["key"] for i in r["groups"]["intrinsic"]}
    assert {"Ampicillin", "Aztreonam"} <= intrinsic


def test_site_rules(ab):
    lung = ab.for_organism("staphylococcus aureus", "", "lung")
    assert "Daptomycin" in {i["key"] for i in lung["groups"]["site"]}
    blood = ab.for_organism("klebsiella pneumoniae", "", "blood")
    assert "Tigecycline" in {i["key"] for i in blood["groups"]["site"]}
    lung2 = ab.for_organism("escherichia coli", "non-ICU", "lung")
    assert "Nitrofurantoin" in {i["key"] for i in lung2["groups"]["site"]}


def test_mrsa_marker_and_ampc_flag(ab):
    sa = ab.for_organism("staphylococcus aureus", "non-ICU", "skin")
    assert {m["label"]: m["pct"] for m in sa["markers"]}["MRSA (kháng oxacilin)"] > 70
    assert "Ampicillin" in {i["key"] for i in sa["groups"]["suspect"]}
    ec = ab.for_organism("enterobacter cloacae", "non-ICU", "lung")
    flagged = [i for g in ("good", "maybe") for i in ec["groups"][g] if i["key"] in ("Ceftriaxone", "Ceftazidime")]
    assert all(any("AmpC" in f for f in i["flags"]) for i in flagged)


def test_small_scope_widens(ab):
    r = ab.for_organism("escherichia coli", "ICU", "abdomen")   # chỉ 3 chủng
    assert r["scope_note"] and r["n"] >= 10


def test_empiric_coverage_and_combos(ab):
    e = ab.empiric("ICU", "lung", severe=True)
    assert e["n"] == 165 and e["organisms"][0]["name"] == "Acinetobacter baumannii"
    cov = {c["key"]: c["pct"] for c in e["coverage"]}
    assert "Nitrofurantoin" not in cov                    # không phù hợp vị trí
    assert e["combos"] and all(c["pct"] > max(cov[c["keys"][0]], cov[c["keys"][1]]) for c in e["combos"])
    assert len(e["matrix"]["rows"]) == len(e["organisms"])


def test_by_drug(ab):
    r = ab.for_drug("Meropenem")
    assert r["vi"] == "Meropenem" and r["organisms"]
    pm = next(o for o in ab.for_drug("Colistin")["organisms"] if o["key"] == "proteus mirabilis")
    assert pm["intrinsic"]


# ---------------------------------------------------------------- web
@pytest.fixture(scope="module")
def client(settings, engine):
    mp = pytest.MonkeyPatch()
    for k, v in {"DATA_DIR": str(settings.data_dir), "APP_USERNAME": "", "APP_PASSWORD": ""}.items():
        mp.setenv(k, v)
    import app.main as m

    importlib.reload(m)
    yield TestClient(m.app)
    mp.undo()


def test_web(client):
    assert "Gợi ý kháng sinh" in client.get("/khang-sinh").text
    o = client.get("/api/ksd/options").json()
    assert o["total"] == 1182 and "2024-2025" in o["datasets"]
    r = client.get("/api/ksd/organism", params={"org": "escherichia coli", "area": "non-ICU", "site": "urine"}).json()
    assert r["first_choice"] == "Amikacin"
    e = client.get("/api/ksd/empiric", params={"site": "blood"}).json()
    assert e["n"] > 0 and e["coverage"]
    assert client.get("/api/ksd/drug", params={"drug": "Vancomycin"}).json()["organisms"]
    assert client.get("/api/ksd/drug", params={"drug": "Khongco"}).status_code == 404
    csv_text = client.get("/api/ksd/export.csv").text
    assert csv_text.lstrip("﻿").startswith("area,site,organism,n,Ampicillin")


def test_cli_accepts_site_label(capsys, tmp_path, monkeypatch):
    import pytest
    from app import cli

    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    by_key = cli.main(["ksd", "E. coli", "--area", "non-ICU", "--site", "urine"]), capsys.readouterr().out
    by_label = cli.main(["ksd", "E. coli", "--area", "non-icu", "--site", "Nước tiểu"]), capsys.readouterr().out
    assert by_key == by_label
    assert "Tigecyclin" not in by_key[1].split("Đạt ngưỡng")[1].splitlines()[0]
    with pytest.raises(SystemExit):
        cli.main(["ksd", "--site", "khong-co"])
