from app.textnorm import fold, normalize, spelling_variants, tokens


def test_normalize_keeps_length_and_strips_marks():
    s = "Chống chỉ định: Đường huyết ỨỚỮ"
    n = normalize(s)
    assert len(n) == len(s)
    assert n == "chong chi dinh: duong huyet uou"
    assert fold("Đ") == "D"


def test_tokens():
    assert tokens("Hạ huyết áp tư-thế 4mg") == ["ha", "huyet", "ap", "tu", "the", "4mg"]


def test_spelling_variants():
    assert "amoxicilin" in spelling_variants("amoxicillin")
    assert "cefalexin" in spelling_variants("cephalexin")
    assert "cefuroxim" in spelling_variants("cefuroxime")
