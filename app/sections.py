"""Tách tờ hướng dẫn sử dụng (HDSD) thuốc thành các mục chuẩn.

Tờ HDSD tại Việt Nam thường theo mẫu của Thông tư 01/2018/TT-BYT với các mục
đánh số như "1. THÀNH PHẦN", "3. CHỈ ĐỊNH", "5. CHỐNG CHỈ ĐỊNH"… Thuốc đông y
dùng các tên khác ("CÔNG DỤNG", "KIÊNG KỴ"…). Bộ tách mục làm việc trên văn
bản đã bỏ dấu (độ dài giữ nguyên) nên chịu được lỗi OCR về dấu.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .textnorm import fold, normalize

# key -> (nhãn hiển thị, các tiêu đề nhận diện — viết có dấu cho dễ đọc)
SECTION_DEFS: dict[str, tuple[str, list[str]]] = {
    "thanh_phan": ("Thành phần", [
        "THÀNH PHẦN CÔNG THỨC", "THÀNH PHẦN", "CÔNG THỨC", "HOẠT CHẤT", "MỖI VIÊN CHỨA",
    ]),
    "mo_ta": ("Mô tả / Dạng bào chế", [
        "MÔ TẢ SẢN PHẨM", "DẠNG BÀO CHẾ", "MÔ TẢ",
    ]),
    "chi_dinh": ("Chỉ định / Công dụng", [
        "CHỈ ĐỊNH", "CÔNG DỤNG", "CÔNG NĂNG", "CHỦ TRỊ", "TÁC DỤNG CỦA THUỐC",
    ]),
    "lieu_dung": ("Liều dùng & cách dùng", [
        "LIỀU LƯỢNG", "LIỀU DÙNG", "CÁCH DÙNG", "CÁCH SỬ DỤNG",
    ]),
    "chong_chi_dinh": ("Chống chỉ định", [
        "CHỐNG CHỈ ĐỊNH", "KIÊNG KỴ", "KIÊNG KỊ",
    ]),
    "than_trong": ("Cảnh báo & thận trọng", [
        "CẢNH BÁO", "THẬN TRỌNG", "LƯU Ý KHI DÙNG", "CHÚ Ý ĐỀ PHÒNG", "CHÚ Ý",
    ]),
    "thai_ky": ("Phụ nữ có thai & cho con bú", [
        "PHỤ NỮ CÓ THAI", "PHỤ NỮ MANG THAI", "THỜI KỲ MANG THAI", "CHO CON BÚ",
        "THỜI KỲ CHO CON BÚ",
    ]),
    "lai_xe": ("Lái xe & vận hành máy móc", [
        "KHẢ NĂNG LÁI XE", "LÁI XE VÀ VẬN HÀNH", "VẬN HÀNH MÁY MÓC", "LÁI XE",
    ]),
    "tuong_tac": ("Tương tác thuốc", [
        "TƯƠNG TÁC", "TƯƠNG KỴ",
    ]),
    "tac_dung_phu": ("Tác dụng không mong muốn (ADR)", [
        "TÁC DỤNG KHÔNG MONG MUỐN", "TÁC DỤNG PHỤ", "PHẢN ỨNG CÓ HẠI",
    ]),
    "qua_lieu": ("Quá liều & xử trí", [
        "QUÁ LIỀU",
    ]),
    "duoc_luc": ("Dược lực học", [
        "DƯỢC LỰC HỌC", "DƯỢC LÝ",
    ]),
    "duoc_dong": ("Dược động học", [
        "DƯỢC ĐỘNG HỌC",
    ]),
    "bao_quan": ("Bảo quản, hạn dùng, đóng gói", [
        "QUY CÁCH ĐÓNG GÓI", "QUI CÁCH ĐÓNG GÓI", "ĐIỀU KIỆN BẢO QUẢN", "BẢO QUẢN",
        "HẠN DÙNG", "TIÊU CHUẨN CHẤT LƯỢNG", "QUY CÁCH", "QUI CÁCH",
    ]),
    "nha_san_xuat": ("Nhà sản xuất", [
        "NHÀ SẢN XUẤT", "CƠ SỞ SẢN XUẤT", "SẢN XUẤT TẠI", "CÔNG TY SẢN XUẤT",
    ]),
}

OVERVIEW_KEY = "tong_quan"
OVERVIEW_LABEL = "Tổng quan"

SECTION_LABELS: dict[str, str] = {OVERVIEW_KEY: OVERVIEW_LABEL}
SECTION_LABELS.update({k: v[0] for k, v in SECTION_DEFS.items()})
SECTION_ORDER: list[str] = [OVERVIEW_KEY, *SECTION_DEFS.keys()]

# Từ khoá trong câu hỏi -> mục (dùng cho "tìm kiếm thông minh")
QUERY_SECTION_ALIASES: dict[str, list[str]] = {
    "chong_chi_dinh": ["chong chi dinh", "ccd", "kieng ky", "kieng ki", "khong duoc dung"],
    "chi_dinh": ["chi dinh", "cong dung", "dieu tri benh gi", "tri benh gi", "dung de lam gi"],
    "lieu_dung": ["lieu dung", "cach dung", "lieu luong", "lieu toi da", "lieu", "cach uong"],
    "tuong_tac": ["tuong tac thuoc", "tuong tac", "tuong ky", "dung chung", "phoi hop"],
    "tac_dung_phu": ["tac dung khong mong muon", "tac dung phu", "adr", "phan ung co hai"],
    "than_trong": ["canh bao", "than trong", "luu y"],
    "thai_ky": ["phu nu co thai", "co thai", "mang thai", "cho con bu", "thai ky", "ba bau"],
    "lai_xe": ["lai xe", "van hanh may moc"],
    "qua_lieu": ["qua lieu", "ngo doc", "xu tri qua lieu"],
    "duoc_luc": ["duoc luc hoc", "co che tac dung", "co che"],
    "duoc_dong": ["duoc dong hoc", "thoi gian ban thai", "ban thai", "sinh kha dung"],
    "bao_quan": ["bao quan", "han dung", "quy cach", "dong goi"],
    "thanh_phan": ["thanh phan", "hoat chat", "ham luong", "ta duoc"],
    "nha_san_xuat": ["nha san xuat", "san xuat"],
}


@dataclass
class Section:
    key: str
    title: str
    content: str


@dataclass
class ParsedLeaflet:
    sections: list[Section] = field(default_factory=list)
    ingredients: list[str] = field(default_factory=list)
    atc: str = ""
    pharm_group: str = ""
    manufacturer: str = ""

    def get(self, key: str) -> str:
        return "\n\n".join(s.content for s in self.sections if s.key == key)


# ---------------------------------------------------------------------------
# Nhận diện tiêu đề mục
# ---------------------------------------------------------------------------

def _build_alias_index() -> list[tuple[str, str]]:
    pairs = []
    for key, (_label, aliases) in SECTION_DEFS.items():
        for a in aliases:
            pairs.append((fold(a), key))
    pairs.sort(key=lambda p: -len(p[0]))  # dài trước để "CHONG CHI DINH" thắng "CHI DINH"
    return pairs


_ALIASES = _build_alias_index()
_ALIAS_TO_KEY = {a: k for a, k in _ALIASES}

# Tiêu đề VIẾT HOA (có thể có số thứ tự), có thể nằm giữa dòng do PDF 2 cột
_UPPER_RE = re.compile(
    r"(?<![A-Za-z])(" + "|".join(re.escape(a).replace(r"\ ", r"\s+") for a, _ in _ALIASES) + r")(?![a-z])"
)
# Tiêu đề viết thường ở đầu dòng, kết thúc bằng dấu ":" (VD "Chống chỉ định:")
_LINE_RE = re.compile(
    r"(?im)^[ \-•*+]*(?:\d{1,2}(?:\.\d{1,2})*\s*[.)/]?\s*)?("
    + "|".join(re.escape(a).replace(r"\ ", r"\s+") for a, _ in _ALIASES)
    + r")\b[^\n:]{0,60}:"
)

_HEADING_CHARS = re.compile(r"[A-Z0-9 .,;:&/()\-–—+]")


def _alias_key(matched: str) -> str | None:
    return _ALIAS_TO_KEY.get(re.sub(r"\s+", " ", matched.upper()))


def _find_headings(text: str) -> list[tuple[int, int, str]]:
    """Trả về danh sách (start, end, key) của các tiêu đề trong văn bản."""
    folded = fold(text)
    found: list[tuple[int, int, str]] = []

    for m in _UPPER_RE.finditer(folded):
        key = _alias_key(m.group(1))
        if not key:
            continue
        start, end = m.start(1), m.end(1)
        # Mở rộng sang trái tới đầu cụm chữ hoa / số thứ tự trên cùng dòng
        while start > 0 and folded[start - 1] != "\n" and _HEADING_CHARS.match(folded[start - 1]):
            start -= 1
        # Mở rộng sang phải tới hết cụm chữ hoa
        while end < len(folded) and folded[end] != "\n" and _HEADING_CHARS.match(folded[end]):
            end += 1
            if folded[end - 1] == ":":
                break
        # Không nuốt chữ hoa đầu câu nội dung (VD "CHỈ ĐỊNH Điều trị" -> lùi về trước "Đ")
        while end > m.end(1) and end < len(folded) and folded[end - 1].isalpha() and folded[end].islower():
            end -= 1
        heading = folded[start:end]
        # Bỏ ký tự rác đầu cụm, giữ từ số thứ tự hoặc chữ hoa đầu tiên
        lead = re.search(r"[A-Z0-9]", heading)
        if lead:
            start += lead.start()
        # Cụm chữ hoa quá dài thường là đoạn văn viết hoa chứ không phải tiêu đề
        letters = re.sub(r"[^A-Za-z]", "", folded[start:end])
        if len(letters) > 70:
            continue
        # Tránh từ viết hoa đơn lẻ giữa câu: cần số thứ tự, đầu dòng, hoặc ":" phía sau
        before = folded[max(0, start - 2):start]
        has_num = bool(re.match(r"\d", folded[start:end]))
        at_line_start = start == 0 or "\n" in before or before.strip() in {"", ".", "-", "•"}
        followed_colon = folded[end - 1:end + 1].find(":") >= 0
        if not (has_num or at_line_start or followed_colon):
            continue
        found.append((start, end, key))

    for m in _LINE_RE.finditer(folded):
        key = _alias_key(m.group(1))
        if not key:
            continue
        found.append((m.start(), m.end(), key))

    # Gộp, bỏ chồng lấn (ưu tiên cái bắt đầu sớm hơn / dài hơn)
    found.sort(key=lambda t: (t[0], -(t[1] - t[0])))
    result: list[tuple[int, int, str]] = []
    last_end = -1
    for s, e, k in found:
        if s < last_end:
            continue
        result.append((s, e, k))
        last_end = e
    return result


def split_sections(text: str) -> list[Section]:
    heads = _find_headings(text)
    sections: list[Section] = []

    def add(key: str, title: str, body: str):
        body = body.strip(" \n:-–")
        title = title.strip(" \n:-–")
        if not body and (not title or key == OVERVIEW_KEY):
            return
        if sections and sections[-1].key == key:
            prev = sections[-1]
            joined = (prev.content + ("\n" if prev.content else "") + (title + ": " if title else "") + body).strip()
            sections[-1] = Section(key, prev.title, joined)
        else:
            sections.append(Section(key, title or SECTION_LABELS[key], body))

    first = heads[0][0] if heads else len(text)
    add(OVERVIEW_KEY, OVERVIEW_LABEL, text[:first])
    for i, (s, e, key) in enumerate(heads):
        nxt = heads[i + 1][0] if i + 1 < len(heads) else len(text)
        add(key, text[s:e], text[e:nxt])
    return sections


# ---------------------------------------------------------------------------
# Trích xuất thông tin có cấu trúc
# ---------------------------------------------------------------------------

_ATC_RE = re.compile(r"\b([A-Z]\d{2}[A-Z]{2}\d{2})\b")
_UNIT_RE = re.compile(r"\d\s*(mg|g|mcg|µg|μg|ui|iu|ml|%|dvqt|đvqt|gam)\b", re.I)
_SKIP_ING = re.compile(
    r"^(ta duoc|moi |hoat chat|thanh phan|cong thuc|vua du|duoi dang|chua|1 vien|mot vien|"
    r"cho 1|dang bao che|vien nen|vien nang|goi|lo|ong|hop)", re.I
)
_ING_RE = re.compile(r"^[\-•+*·\s]*([A-Za-zÀ-ỹĐđ][A-Za-zÀ-ỹĐđ0-9\s\-,'’]{1,60}?)\s*(?:\(|\.{2,}|…|:|\d)")


def extract_ingredients(composition: str) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    # Hàm lượng bị đẩy xuống dòng sau ("…kali clavulanat)\n125 mg") -> nối lại
    composition = re.sub(r"\n(?=\d+(?:[.,]\d+)?\s*(?:mg|g|mcg|µg|μg|ui|iu|ml|%)\b)", " ", composition, flags=re.I)
    pieces = re.split(r"[\n;]+", composition)
    for line in pieces:
        line = line.strip()
        if not line or not _UNIT_RE.search(normalize(line)):
            continue
        m = _ING_RE.match(line)
        if not m:
            continue
        name = re.sub(r"\s+", " ", m.group(1)).strip(" ,-")
        norm = normalize(name)
        if len(norm) < 3 or _SKIP_ING.match(norm):
            continue
        if norm not in seen:
            seen.add(norm)
            out.append(name)
        if len(out) >= 15:
            break
    return out


def parse_leaflet(text: str) -> ParsedLeaflet:
    secs = split_sections(text)
    p = ParsedLeaflet(sections=secs)
    p.ingredients = extract_ingredients(p.get("thanh_phan") or text[:1500])
    m = _ATC_RE.search(fold(text))
    if m:
        p.atc = m.group(1)
    folded = fold(text)
    gm = re.search(r"(?i)nhom (?:duoc ly|tac dung duoc ly|thuoc)\s*:\s*([^\n]{3,120})", folded)
    if gm:
        p.pharm_group = text[gm.start(1):gm.end(1)].strip(" .")
    maker = p.get("nha_san_xuat")
    if maker:
        p.manufacturer = maker.strip().split("\n")[0][:200]
    return p
