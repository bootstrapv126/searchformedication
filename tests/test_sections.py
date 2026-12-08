from app.sections import extract_ingredients, parse_leaflet, split_sections


def test_inline_heading_two_column_jumble():
    text = "Nằm ngửa. Lọc máu không hiệu quả. 12.ĐẶC TÍNH DƯỢC LỰC HỌC:\nMã ATC: C02CA04"
    keys = [s.key for s in split_sections(text)]
    assert keys == ["tong_quan", "duoc_luc"]


def test_chong_chi_dinh_not_confused_with_chi_dinh():
    p = parse_leaflet("3. CHỈ ĐỊNH\nTăng huyết áp.\n5. CHỐNG CHỈ ĐỊNH:\nQuá mẫn.")
    assert p.get("chi_dinh") == "Tăng huyết áp."
    assert p.get("chong_chi_dinh") == "Quá mẫn."


def test_lowercase_heading_with_colon_and_dong_y():
    p = parse_leaflet("Công dụng: Bổ huyết.\nKiêng kỵ: Phụ nữ có thai.\nCách dùng: 2 viên/lần.")
    assert "Bổ huyết" in p.get("chi_dinh")
    assert "Phụ nữ có thai" in p.get("chong_chi_dinh")
    assert "2 viên" in p.get("lieu_dung")


def test_uppercase_word_mid_sentence_is_not_heading():
    p = parse_leaflet("CHỈ ĐỊNH\nDùng khi bác sĩ cho phép, xem mục LIỀU DÙNG bên dưới.")
    assert [s.key for s in p.sections] == ["chi_dinh"]


def test_extract_ingredients():
    comp = ("Amoxicilin (dưới dạng amoxicilin trihydrat) 500 mg; Acid clavulanic (dưới dạng kali clavulanat) 125 mg\n"
            "Tá dược vừa đủ 1 viên\nĐinh lăng ........ 150 mg")
    assert extract_ingredients(comp) == ["Amoxicilin", "Acid clavulanic", "Đinh lăng"]


def test_metadata():
    p = parse_leaflet("12. DƯỢC LỰC HỌC:\nMã ATC: C02CA04\nNhóm dược lý: Thuốc chẹn alpha.\n16. NHÀ SẢN XUẤT:\nCÔNG TY X")
    assert p.atc == "C02CA04"
    assert p.pharm_group == "Thuốc chẹn alpha"
    assert p.manufacturer == "CÔNG TY X"
