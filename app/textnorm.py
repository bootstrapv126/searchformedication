"""Chuẩn hoá văn bản tiếng Việt cho tìm kiếm.

Điểm quan trọng: ``fold`` và ``normalize`` giữ nguyên độ dài chuỗi (ánh xạ
1 ký tự -> 1 ký tự) nên vị trí tìm thấy trên bản chuẩn hoá có thể dùng
trực tiếp để tô sáng trên văn bản gốc có dấu.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache

_SPECIAL = {"đ": "d", "Đ": "D", "ð": "d", "Ð": "D"}


@lru_cache(maxsize=4096)
def _fold_char(ch: str) -> str:
    if ch in _SPECIAL:
        return _SPECIAL[ch]
    if ord(ch) < 128:
        return ch
    base = unicodedata.normalize("NFD", ch)[0]
    # Ký tự không phải chữ cái Latin (µ, °, …) giữ nguyên nếu bỏ dấu ra rỗng
    return base if base else ch


def nfc(text: str) -> str:
    """Đưa văn bản về dạng dựng sẵn NFC (PDF đôi khi chứa dấu tổ hợp rời)."""
    return unicodedata.normalize("NFC", text or "")


def fold(text: str) -> str:
    """Bỏ dấu tiếng Việt, giữ hoa/thường, giữ nguyên độ dài (text phải là NFC)."""
    return "".join(_fold_char(c) for c in text)


def normalize(text: str) -> str:
    """Bỏ dấu + chữ thường, giữ nguyên độ dài."""
    return fold(text).lower()


_TOKEN_RE = re.compile(r"[0-9a-z]+")


def tokens(text: str) -> list[str]:
    """Tách từ trên văn bản đã/không chuẩn hoá."""
    return _TOKEN_RE.findall(normalize(nfc(text)))


_LIGATURES = {"ﬀ": "ff", "ﬁ": "fi", "ﬂ": "fl", "ﬃ": "ffi", "ﬄ": "ffl",
              "ﬅ": "st", "ﬆ": "st"}
_LOWER_START = re.compile(r"^[a-zà-ỹđµ(%]")


def _is_upper_line(line: str) -> bool:
    letters = [c for c in line if c.isalpha()]
    return len(letters) >= 3 and sum(c.isupper() for c in letters) / len(letters) > 0.8


def reflow(text: str) -> str:
    """Nối các dòng bị ngắt do xuống dòng tự động trong PDF.

    - dòng sau bắt đầu bằng chữ thường/đơn vị -> cùng câu ("4\nmg", "Tăng huyết\náp")
    - hai dòng VIẾT HOA liên tiếp, dòng trước chưa kết thúc -> cùng tiêu đề
    """
    out: list[str] = []
    for line in text.split("\n"):
        if out and out[-1] and line:
            prev = out[-1].rstrip()
            if _LOWER_START.match(line) and not prev.endswith(":"):
                out[-1] = prev + " " + line.lstrip()
                continue
            if (prev[-1:] not in {".", ":", ";", "!", "?"} and _is_upper_line(prev) and _is_upper_line(line)
                    and len(prev) < 80 and len(line) < 60 and not re.match(r"\d", line)):
                out[-1] = prev + " " + line.lstrip()
                continue
        out.append(line)
    return "\n".join(out)


def clean_text(text: str) -> str:
    """Làm sạch văn bản trích từ PDF."""
    for k, v in _LIGATURES.items():
        text = text.replace(k, v)
    text = nfc(text)
    text = text.replace("­", "")  # soft hyphen
    text = text.replace("\r", "\n").replace("\t", " ").replace("\xa0", " ")
    text = re.sub(r"[  -​]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return reflow(text).strip()


# ---------------------------------------------------------------------------
# Biến thể chính tả tên hoạt chất (INN Anh/Pháp/Việt hoá)
# ---------------------------------------------------------------------------

def spelling_variants(tok: str) -> set[str]:
    """Sinh các biến thể chính tả thường gặp của tên thuốc.

    VD: amoxicillin -> amoxicilin, cephalexin -> cefalexin,
    cefuroxime -> cefuroxim, methyl -> metyl. Danh sách được lọc lại bằng
    từ điển chỉ mục nên sinh dư cũng không sao.
    """
    out = {tok}
    if len(tok) < 4 or tok.isdigit():
        return out
    rules = [
        (r"ph", "f"), (r"f", "ph"),
        (r"th", "t"),
        (r"y", "i"),
        (r"([a-z])\1", r"\1"),
        (r"ae", "e"), (r"oe", "e"),
        (r"qu", "k"),
    ]
    frontier = {tok}
    for _ in range(2):
        nxt = set()
        for t in frontier:
            for pat, rep in rules:
                v = re.sub(pat, rep, t)
                if v != t:
                    nxt.add(v)
            if len(t) > 5:
                if t.endswith("e"):
                    nxt.add(t[:-1])
                else:
                    nxt.add(t + "e")
        out |= nxt
        frontier = nxt
    return out
