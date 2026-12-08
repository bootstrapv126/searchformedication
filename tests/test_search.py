def titles(res):
    return [r["title"] for r in res["results"]]


def test_index_metadata(engine):
    engine.refresh()
    assert len(engine.drugs) == 6
    assert engine.categories == ["HDSD THUỐC TÂY Y", "HƯỚNG DẪN SỬ DỤNG THUỐC ĐÔNG Y"]
    d = next(x for x in engine.drugs if x["title"].startswith("Midatan"))
    assert d["ingredient_list"] == ["Amoxicilin", "Acid clavulanic"]
    doxa = next(x for x in engine.drugs if x["title"].startswith("Doxazosin"))
    assert doxa["atc"] == "C02CA04"


def test_two_column_pdf_sections(engine):
    doxa = next(x for x in engine.drugs if x["title"].startswith("Doxazosin"))
    keys = [s["key"] for s in engine.drug(doxa["id"])["sections"]]
    for k in ("thanh_phan", "chi_dinh", "lieu_dung", "chong_chi_dinh", "tuong_tac", "duoc_luc"):
        assert k in keys


def test_name_search_ranks_drug_first(engine):
    res = engine.search("doxazosin ")
    assert titles(res)[0].startswith("Doxazosin")
    assert "Sildenafil 50mg" in titles(res)  # được nhắc trong mục tương tác


def test_accent_insensitive(engine):
    a = engine.search("hạ huyết áp ")
    b = engine.search("ha huyet ap ")
    assert titles(a) == titles(b) and a["total"] >= 2


def test_section_intent_detection(engine):
    res = engine.search("amoxicilin chống chỉ định ")
    assert res["section"] == "chong_chi_dinh" and res["section_auto"]
    assert all(h["section"] == "chong_chi_dinh" for r in res["results"] for h in r["hits"])
    assert "penicilin" in res["results"][0]["hits"][0]["snippet"]


def test_spelling_variant_and_typo(engine):
    res = engine.search("amoxicillin ")  # chính tả quốc tế -> "amoxicilin" trong tờ HDSD
    assert {"Midatan 500+125", "Amoxicilin 500mg"} <= set(titles(res))
    res = engine.search("amoxcilin ")  # gõ sai
    assert res["corrections"].get("amoxcilin") == "amoxicilin"
    assert res["total"] >= 2


def test_prefix_as_you_type(engine):
    assert titles(engine.search("sildena"))[0] == "Sildenafil 50mg"


def test_synonym(engine):
    res = engine.search("cao huyet ap ")
    assert "Doxazosin DWP 4mg" in titles(res)


def test_highlight_preserves_accents(engine):
    res = engine.search("tuong tac sildenafil ")
    snip = next(r for r in res["results"] if r["title"].startswith("Doxazosin"))["hits"][0]["snippet"]
    assert "<mark>sildenafil</mark>" in snip


def test_or_fallback(engine):
    res = engine.search("doxazosin xyzabc ")
    assert res["mode"] == "any" and res["total"] >= 1


def test_category_filter_and_browse(engine):
    res = engine.search("", category="HƯỚNG DẪN SỬ DỤNG THUỐC ĐÔNG Y")
    assert res["mode"] == "browse" and titles(res) == ["Hoạt huyết dưỡng não"]


def test_suggest(engine):
    s = engine.suggest("amox")
    assert {x["title"] for x in s} >= {"Amoxicilin 500mg", "Midatan 500+125"}
    assert engine.suggest("doxazozin")[0]["title"].startswith("Doxazosin")


def test_interactions(engine):
    ids = {d["title"]: d["id"] for d in engine.drugs}
    res = engine.interactions([f"id:{ids['Doxazosin DWP 4mg']}", f"id:{ids['Sildenafil 50mg']}", "nitroglycerin"])
    pair = next(p for p in res["pairs"] if {p["a"]["label"], p["b"]["label"]} == {"Doxazosin DWP 4mg", "Sildenafil 50mg"})
    assert {f["source"] for f in pair["findings"]} == {"Doxazosin DWP 4mg", "Sildenafil 50mg"}
    nitro = next(p for p in res["pairs"] if "nitroglycerin" in (p["a"]["label"], p["b"]["label"])
                 and "Sildenafil 50mg" in (p["a"]["label"], p["b"]["label"]))
    assert nitro["level"] == "cao"


def test_duplicate_ingredient(engine):
    ids = {d["title"]: d["id"] for d in engine.drugs}
    res = engine.interactions([f"id:{ids['Midatan 500+125']}", f"id:{ids['Amoxicilin 500mg']}"])
    assert res["pairs"][0]["duplicate"] == ["amoxicilin"]


def test_related(engine):
    ids = {d["title"]: d["id"] for d in engine.drugs}
    rel = engine.related(ids["Amoxicilin 500mg"])
    assert [r["title"] for r in rel] == ["Midatan 500+125"]


def test_incremental_reindex(settings, engine):
    from app.indexer import build_index

    stats = build_index(settings, workers=1)
    assert stats["indexed"] == 0 and stats["unchanged"] == 6
