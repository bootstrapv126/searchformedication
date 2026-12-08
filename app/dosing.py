"""Cá thể hoá liều theo bệnh nhân dựa trên nội dung tờ HDSD.

Gồm 2 phần tách bạch:

1. **Chỉ số bệnh nhân** (tính chính xác theo công thức chuẩn): nhóm tuổi, BMI,
   diện tích da (BSA – Mosteller), cân nặng lý tưởng (IBW – Devine) và hiệu chỉnh
   (AdjBW), độ thanh thải creatinin Cockcroft-Gault, eGFR CKD-EPI 2021, eGFR
   Schwartz cạnh giường (trẻ em), điểm Child-Pugh.

2. **Đọc tờ HDSD**: tách mục Liều dùng / Thận trọng / Chống chỉ định / Thai kỳ
   thành từng câu, nhận diện điều kiện áp dụng (tuổi, cân nặng, ClCr, mức độ
   suy thận/suy gan, Child-Pugh, có thai, cho con bú) — có kế thừa ngữ cảnh từ
   dòng tiêu đề như "Trẻ em:" hay "Suy thận:" — rồi đối chiếu với bệnh nhân.
   Liều theo mg/kg hoặc mg/m² được nhân với cân nặng/BSA, chia liều và chặn bởi
   liều tối đa ghi trong cùng đoạn.

Mọi con số đều kèm câu gốc và giả định để người dùng thẩm định — đây là công cụ
hỗ trợ, không thay thế quyết định lâm sàng.
"""

from __future__ import annotations

import html
import math
import re
from dataclasses import dataclass, field

from .textnorm import normalize

# ---------------------------------------------------------------------------
# Bệnh nhân & chỉ số dẫn xuất
# ---------------------------------------------------------------------------

RENAL_STAGES = [  # (ngưỡng dưới, mã, nhãn)
    (90, "binh_thuong", "Chức năng thận bình thường"),
    (60, "nhe", "Suy thận nhẹ"),
    (30, "trung_binh", "Suy thận trung bình"),
    (15, "nang", "Suy thận nặng"),
    (0, "cuoi", "Suy thận giai đoạn cuối"),
]
CHILD_PUGH_LABEL = {"A": "Child-Pugh A (suy gan nhẹ)", "B": "Child-Pugh B (suy gan trung bình)",
                    "C": "Child-Pugh C (suy gan nặng)", "none": "Chức năng gan bình thường"}


@dataclass
class Patient:
    age: float | None = None
    age_unit: str = "nam"          # "nam" | "thang"
    sex: str | None = None         # "M" | "F"
    weight: float | None = None    # kg
    height: float | None = None    # cm
    scr: float | None = None       # creatinin huyết thanh
    scr_unit: str = "umol"         # "umol" (µmol/L) | "mgdl"
    gfr: float | None = None       # eGFR/ClCr nhập trực tiếp (mL/phút)
    hepatic: str = "unknown"       # "unknown" | "none" | "A" | "B" | "C"
    bilirubin: float | None = None
    bili_unit: str = "umol"
    albumin: float | None = None   # g/L
    inr: float | None = None
    ascites: str | None = None     # "none" | "mild" | "severe"
    enceph: str | None = None      # "none" | "mild" | "severe"
    pregnant: bool = False
    breastfeeding: bool = False


@dataclass
class Derived:
    age_years: float | None = None
    age_group: str | None = None
    weight: float | None = None
    height: float | None = None
    bmi: float | None = None
    bsa: float | None = None
    ibw: float | None = None
    adjbw: float | None = None
    scr_mgdl: float | None = None
    crcl_cg: float | None = None
    crcl_cg_adj: float | None = None
    egfr_ckdepi: float | None = None
    egfr_schwartz: float | None = None
    renal: float | None = None          # giá trị dùng để đối chiếu với tờ HDSD
    renal_source: str = ""
    renal_stage: str | None = None
    renal_label: str | None = None
    child_pugh: str | None = None       # A/B/C/none/None(chưa rõ)
    child_pugh_score: int | None = None
    hepatic_label: str | None = None
    pregnant: bool | None = None
    breastfeeding: bool | None = None
    notes: list[str] = field(default_factory=list)


def _r(x: float | None, nd: int = 1) -> float | None:
    return None if x is None else round(x, nd)


def age_group(age: float) -> str:
    if age < 28 / 365:
        return "Trẻ sơ sinh"
    if age < 1:
        return "Nhũ nhi"
    if age < 12:
        return "Trẻ em"
    if age < 18:
        return "Thiếu niên"
    if age < 65:
        return "Người lớn"
    return "Người cao tuổi"


def renal_stage(v: float) -> tuple[str, str]:
    for lo, code, label in RENAL_STAGES:
        if v >= lo:
            return code, label
    return RENAL_STAGES[-1][1:]


def child_pugh_score(p: Patient) -> int | None:
    if None in (p.bilirubin, p.albumin, p.inr) or not p.ascites or not p.enceph:
        return None
    bili = p.bilirubin / 17.1 if p.bili_unit == "umol" else p.bilirubin  # -> mg/dL
    s = 1 if bili < 2 else 2 if bili <= 3 else 3
    s += 1 if p.albumin > 35 else 2 if p.albumin >= 28 else 3
    s += 1 if p.inr < 1.7 else 2 if p.inr <= 2.3 else 3
    s += {"none": 1, "mild": 2, "severe": 3}[p.ascites]
    s += {"none": 1, "mild": 2, "severe": 3}[p.enceph]
    return s


def derive(p: Patient) -> Derived:
    d = Derived(weight=p.weight, height=p.height)
    if p.age is not None:
        d.age_years = p.age / 12 if p.age_unit == "thang" else p.age
        d.age_group = age_group(d.age_years)
    w, h = p.weight, p.height
    if w and h:
        d.bmi = _r(w / (h / 100) ** 2)
        d.bsa = _r(math.sqrt(w * h / 3600), 2)
        if p.sex in ("M", "F") and h >= 152.4 and (d.age_years is None or d.age_years >= 18):
            d.ibw = _r((50 if p.sex == "M" else 45.5) + 0.9 * (h - 152.4))
            if w > 1.2 * d.ibw:
                d.adjbw = _r(d.ibw + 0.4 * (w - d.ibw))

    if p.scr:
        d.scr_mgdl = p.scr / 88.4 if p.scr_unit == "umol" else p.scr
        scr = d.scr_mgdl
        adult = d.age_years is not None and d.age_years >= 18
        if adult and w and p.sex in ("M", "F"):
            f = 0.85 if p.sex == "F" else 1.0
            d.crcl_cg = _r((140 - d.age_years) * w / (72 * scr) * f)
            if d.adjbw:
                d.crcl_cg_adj = _r((140 - d.age_years) * d.adjbw / (72 * scr) * f)
        if adult and p.sex in ("M", "F"):
            k, a = (0.7, -0.241) if p.sex == "F" else (0.9, -0.302)
            e = 142 * min(scr / k, 1) ** a * max(scr / k, 1) ** -1.200 * 0.9938 ** d.age_years
            d.egfr_ckdepi = _r(e * (1.012 if p.sex == "F" else 1))
        if d.age_years is not None and d.age_years < 18 and h:
            d.egfr_schwartz = _r(0.413 * h / scr)
        d.scr_mgdl = _r(d.scr_mgdl, 2)

    if p.gfr is not None:
        d.renal, d.renal_source = p.gfr, "nhập trực tiếp"
    elif d.crcl_cg is not None:
        if d.crcl_cg_adj is not None:
            d.renal, d.renal_source = d.crcl_cg_adj, "Cockcroft-Gault (cân nặng hiệu chỉnh do BMI cao)"
            d.notes.append(f"Béo phì: ClCr theo cân nặng thực = {fmt(d.crcl_cg)} mL/phút, theo AdjBW = "
                           f"{fmt(d.crcl_cg_adj)} mL/phút (dùng giá trị AdjBW để đối chiếu).")
        else:
            d.renal, d.renal_source = d.crcl_cg, "Cockcroft-Gault"
    elif d.egfr_schwartz is not None:
        d.renal, d.renal_source = d.egfr_schwartz, "Schwartz cạnh giường (trẻ em)"
    elif d.egfr_ckdepi is not None:
        d.renal, d.renal_source = d.egfr_ckdepi, "CKD-EPI 2021"
    elif p.scr:
        need = []
        if d.age_years is None:
            need.append("tuổi")
        if not p.sex:
            need.append("giới")
        if not w:
            need.append("cân nặng")
        if d.age_years is not None and d.age_years < 18 and not h:
            need.append("chiều cao (công thức Schwartz)")
        d.notes.append("Chưa tính được chức năng thận — cần thêm: " + ", ".join(need or ["dữ liệu"]) + ".")
    if d.renal is not None:
        d.renal = _r(d.renal)
        d.renal_stage, d.renal_label = renal_stage(d.renal)

    score = child_pugh_score(p)
    if score is not None:
        d.child_pugh_score = score
        d.child_pugh = "A" if score <= 6 else "B" if score <= 9 else "C"
    elif p.hepatic in ("none", "A", "B", "C"):
        d.child_pugh = p.hepatic
    if d.child_pugh:
        d.hepatic_label = CHILD_PUGH_LABEL[d.child_pugh] + (f" — {score} điểm" if score else "")

    if p.sex == "M":
        d.pregnant = d.breastfeeding = False
    else:
        d.pregnant, d.breastfeeding = bool(p.pregnant), bool(p.breastfeeding)
    if d.age_years is not None and d.age_years < 18 and w is None:
        d.notes.append("Trẻ em: cần cân nặng để tính liều theo mg/kg.")
    return d


# ---------------------------------------------------------------------------
# Định dạng số
# ---------------------------------------------------------------------------

def fmt(x: float | None) -> str:
    if x is None:
        return "?"
    ax = abs(x)
    nd = 0 if ax >= 100 else 1 if ax >= 10 else 2 if ax >= 0.1 else 3
    s = f"{x:.{nd}f}"
    if "." in s:
        s = s.rstrip("0").rstrip(".")
    return s.replace(".", ",")


def fmt_range(lo: float, hi: float) -> str:
    return fmt(lo) if math.isclose(lo, hi, rel_tol=1e-9) else f"{fmt(lo)}–{fmt(hi)}"


def parse_num(s: str) -> float:
    s = s.strip()
    if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", s):  # 1.500 -> 1500 (phân cách hàng nghìn kiểu Việt)
        return float(s.replace(".", ""))
    return float(s.replace(",", "."))


# ---------------------------------------------------------------------------
# Điều kiện áp dụng trong câu
# ---------------------------------------------------------------------------

NUM = r"\d+(?:[.,]\d+)*"
DASH = r"\s*(?:-|–|—|~|den|toi)\s*"
LT = r"(?:duoi|<|nho hon|it hon|chua den)"
LE = r"(?:≤|<=|toi da)"
GE = r"(?:tren|>|>=|≥|lon hon|tu)"


@dataclass
class Cond:
    kind: str                      # age | weight | renal | hepatic | pregnancy | lactation
    label: str
    lo: float | None = None        # khoảng [lo, hi) với số; tuổi theo năm
    hi: float | None = None
    classes: frozenset = frozenset()
    span: tuple[int, int] = (0, 0)
    inherited: bool = False

    def test(self, d: Derived) -> bool | None:
        if self.kind in ("age", "weight", "renal"):
            v = {"age": d.age_years, "weight": d.weight, "renal": d.renal}[self.kind]
            if v is None:
                return None
            return (self.lo is None or v >= self.lo) and (self.hi is None or v < self.hi)
        if self.kind == "hepatic":
            if d.child_pugh is None:
                return None
            return d.child_pugh in self.classes
        if self.kind == "pregnancy":
            return d.pregnant
        if self.kind == "lactation":
            return d.breastfeeding
        return None


def _num_bounds(op: str, x: float) -> tuple[float | None, float | None]:
    op = op.strip()
    if re.fullmatch(LT, op):
        return None, x
    if re.fullmatch(LE, op):
        return None, x + 1e-9
    return x, None  # trên / từ / ≥ / > : coi là bao gồm ngưỡng


def _age_unit(unit: str, text: str, start: int) -> float | None:
    """Hệ số đổi sang năm; trả None nếu "tháng/tuần" là thời gian điều trị chứ không phải tuổi."""
    if unit.startswith("tuoi"):
        return 1.0
    ctx = text[max(0, start - 30):start]
    is_age = "tuoi" in unit or re.search(r"\b(tre|be|nhu nhi|so sinh|em)\b", ctx)
    if not is_age:
        return None
    return 1 / 12 if unit.startswith("thang") else 7 / 365


_AGE_UNIT = r"(tuoi|thang tuoi|thang|tuan tuoi)"
_RX_AGE_RANGE = re.compile(rf"(?:tu\s*)?({NUM}){DASH}({NUM})\s*{_AGE_UNIT}")
_RX_AGE_OP = re.compile(rf"({LT}|{LE}|{GE})\s*({NUM})\s*{_AGE_UNIT}")
_RX_AGE_UP = re.compile(rf"({NUM})\s*{_AGE_UNIT}\s*(tro len|tro xuong)")
_RX_WT_RANGE = re.compile(rf"(?:tu\s*)?({NUM}){DASH}({NUM})\s*kg\b(?!\s*/)")
_RX_WT_OP = re.compile(rf"({LT}|{LE}|{GE})\s*({NUM})\s*kg\b(?!\s*/)")
_RX_WT_UP = re.compile(rf"({NUM})\s*kg\s*(tro len|tro xuong)")
_RX_RENAL_MARK = re.compile(
    r"(clcr|cl\s?cr|crcl|cl creatinin|do thanh thai(?: creatinin)?|thanh thai creatinin|muc loc cau than|"
    r"egfr|gfr|loc cau than)")
_ML = r"\s*ml\s*/\s*(?:phut|ph|min)"
_RX_RENAL_RANGE = re.compile(rf"({NUM}){DASH}({NUM})(?:{_ML})?")
_RX_RENAL_OP = re.compile(rf"({LT}|{LE}|{GE})\s*({NUM})(?:{_ML})?")
_RENAL_SEV = {"nhe": (60, 90), "trung binh": (30, 60), "vua": (30, 60), "nang": (0, 30), "giai doan cuoi": (0, 15)}
_RX_RENAL_KW = re.compile(
    r"suy (?:giam )?(?:chuc nang )?than((?:\s*(?:muc do|do|,|-|–|den|va|hoac|tu)?\s*"
    r"(?:nhe|trung binh|vua phai|vua|nang|giai doan cuoi))*)")
_RX_DIALYSIS = re.compile(r"loc mau|chay than nhan tao|tham phan")
_RX_HEP = re.compile(r"suy gan|suy (?:giam )?chuc nang gan|benh gan|xo gan|child[\s-]*pugh")
_HEP_SEV = {"nhe": "A", "trung binh": "B", "vua": "B", "nang": "C"}
_RX_PREG = re.compile(r"co thai|mang thai|thai ky|thai phu|ba bau")
_RX_LACT = re.compile(r"cho con bu|dang cho bu|nuoi con bang sua me")
_RX_ELDER = re.compile(r"nguoi cao tuoi|nguoi gia|nguoi lon tuoi|nguoi tren 65")
_RX_NEO = re.compile(r"tre so sinh|so sinh")
_RX_INFANT = re.compile(r"nhu nhi")
_RX_ADULT = re.compile(r"nguoi lon")
_RX_CHILD = re.compile(r"tre em|tre nho|o tre|cho tre|tre duoi|tre tren|tre tu|\btre\b(?= \d)")


def find_conditions(t: str) -> list[Cond]:
    """t: văn bản đã normalize (chữ thường, không dấu, cùng độ dài với bản gốc)."""
    out: list[Cond] = []
    used: list[tuple[int, int]] = []

    def free(s, e):
        return all(e <= a or s >= b for a, b in used)

    def add(c: Cond):
        out.append(c)
        used.append(c.span)

    # --- tuổi ---
    for m in _RX_AGE_RANGE.finditer(t):
        f = _age_unit(m.group(3), t, m.start())
        if f and free(*m.span()):
            a, b = parse_num(m.group(1)), parse_num(m.group(2))
            add(Cond("age", f"{fmt(a)}–{fmt(b)} {_unit_vi(m.group(3))}", a * f, (b + 1) * f if f == 1 else b * f + 1e-9,
                     span=m.span()))
    for m in _RX_AGE_UP.finditer(t):
        f = _age_unit(m.group(2), t, m.start())
        if f and free(*m.span()):
            x = parse_num(m.group(1))
            up = m.group(3) == "tro len"
            add(Cond("age", f"{'≥' if up else '≤'} {fmt(x)} {_unit_vi(m.group(2))}",
                     x * f if up else None, None if up else x * f + (1 if f == 1 else 1e-9), span=m.span()))
    for m in _RX_AGE_OP.finditer(t):
        f = _age_unit(m.group(3), t, m.start())
        if f and free(*m.span()):
            x = parse_num(m.group(2))
            lo, hi = _num_bounds(m.group(1), x * f)
            add(Cond("age", f"{_op_vi(m.group(1))} {fmt(x)} {_unit_vi(m.group(3))}", lo, hi, span=m.span()))
    has_num_age = any(c.kind == "age" for c in out)
    for m in _RX_ELDER.finditer(t):
        if free(*m.span()):
            add(Cond("age", "Người cao tuổi (≥ 65)", 65, None, span=m.span()))
    for m in _RX_NEO.finditer(t):
        if free(*m.span()):
            add(Cond("age", "Trẻ sơ sinh (< 28 ngày)", None, 28 / 365, span=m.span()))
    for m in _RX_INFANT.finditer(t):
        if free(*m.span()):
            add(Cond("age", "Nhũ nhi (< 1 tuổi)", None, 1, span=m.span()))
    if not has_num_age:
        for m in _RX_ADULT.finditer(t):
            if free(*m.span()):
                add(Cond("age", "Người lớn (≥ 18)", 18, None, span=m.span()))
        for m in _RX_CHILD.finditer(t):
            if free(*m.span()):
                add(Cond("age", "Trẻ em (< 18)", None, 18, span=m.span()))

    # --- cân nặng ---
    for rx in (_RX_WT_RANGE, _RX_WT_UP, _RX_WT_OP):
        for m in rx.finditer(t):
            if not free(*m.span()):
                continue
            if rx is _RX_WT_RANGE:
                a, b = parse_num(m.group(1)), parse_num(m.group(2))
                add(Cond("weight", f"{fmt(a)}–{fmt(b)} kg", a, b + 1e-9, span=m.span()))
            elif rx is _RX_WT_UP:
                x = parse_num(m.group(1))
                up = m.group(2) == "tro len"
                add(Cond("weight", f"{'≥' if up else '≤'} {fmt(x)} kg", x if up else None,
                         None if up else x + 1e-9, span=m.span()))
            else:
                x = parse_num(m.group(2))
                lo, hi = _num_bounds(m.group(1), x)
                add(Cond("weight", f"{_op_vi(m.group(1))} {fmt(x)} kg", lo, hi, span=m.span()))

    # --- thận ---
    marks = [m.end() for m in _RX_RENAL_MARK.finditer(t)]

    def renal_ctx(m) -> bool:
        return bool(re.search(_ML, m.group(0))) or any(0 <= m.start() - e <= 25 for e in marks)

    renal_num = []
    for m in _RX_RENAL_RANGE.finditer(t):
        if renal_ctx(m) and free(*m.span()):
            a, b = parse_num(m.group(1)), parse_num(m.group(2))
            c = Cond("renal", f"ClCr {fmt(a)}–{fmt(b)} mL/phút", a, b + 1e-9, span=m.span())
            add(c)
            renal_num.append(c)
    for m in _RX_RENAL_OP.finditer(t):
        if renal_ctx(m) and free(*m.span()):
            x = parse_num(m.group(2))
            lo, hi = _num_bounds(m.group(1), x)
            c = Cond("renal", f"ClCr {_op_vi(m.group(1))} {fmt(x)} mL/phút", lo, hi, span=m.span())
            add(c)
            renal_num.append(c)
    if not renal_num:
        for m in _RX_RENAL_KW.finditer(t):
            sev = [s for s in _RENAL_SEV if re.search(rf"\b{s}\b", m.group(1) or "")]
            if sev:
                lo = min(_RENAL_SEV[s][0] for s in sev)
                hi = max(_RENAL_SEV[s][1] for s in sev)
                label = "Suy thận " + " → ".join(dict.fromkeys(_sev_vi(s) for s in sev))
            else:
                lo, hi, label = 0, 60, "Suy thận (ClCr < 60)"
            add(Cond("renal", label, lo, hi, span=m.span()))
        for m in _RX_DIALYSIS.finditer(t):
            if free(*m.span()):
                add(Cond("renal", "Lọc máu / suy thận giai đoạn cuối", 0, 15, span=m.span()))

    # --- gan ---
    for m in _RX_HEP.finditer(t):
        if not free(*m.span()):
            continue
        tail_end = len(t)
        stop = re.search(r"[.;:()]", t[m.end():])
        if stop:
            tail_end = m.end() + stop.start()
        tail = t[m.end():min(tail_end, m.end() + 45)]
        classes = set()
        for w, c in _HEP_SEV.items():
            if re.search(rf"\b{w}\b", tail):
                classes.add(c)
        if "child" in m.group(0) or re.search(r"child", tail):
            for letter in re.findall(r"\b([abc])\b", tail):
                classes.add(letter.upper())
        if re.search(r"\bden\b", tail) and len(classes) == 2 and classes == {"A", "C"}:
            classes.add("B")
        label = ("Suy gan Child-Pugh " + "/".join(sorted(classes))) if classes else "Suy gan (mọi mức độ)"
        add(Cond("hepatic", label,
                 classes=frozenset(classes or {"A", "B", "C"}), span=(m.start(), m.end() + len(tail.rstrip()))))

    # --- thai kỳ / cho con bú ---
    for m in _RX_PREG.finditer(t):
        if free(*m.span()):
            add(Cond("pregnancy", "Có thai", span=m.span()))
    for m in _RX_LACT.finditer(t):
        if free(*m.span()):
            add(Cond("lactation", "Cho con bú", span=m.span()))
    return out


def _unit_vi(u: str) -> str:
    return {"tuoi": "tuổi", "thang tuoi": "tháng", "thang": "tháng", "tuan tuoi": "tuần"}.get(u, u)


def _op_vi(op: str) -> str:
    op = op.strip()
    if re.fullmatch(LT, op):
        return "<"
    if re.fullmatch(LE, op):
        return "≤"
    return "≥"


def _sev_vi(s: str) -> str:
    return {"nhe": "nhẹ", "trung binh": "trung bình", "vua": "trung bình", "nang": "nặng",
            "giai doan cuoi": "giai đoạn cuối"}[s]


def evaluate(conds: list[Cond], d: Derived) -> tuple[str, list[dict]]:
    """Trả về (trạng thái, danh sách huy hiệu điều kiện).

    trạng thái: applies (mọi điều kiện đúng) | maybe (thiếu dữ liệu) | no | general (không điều kiện)
    Các điều kiện cùng loại được hiểu là HOẶC ("người lớn và trẻ em trên 12 tuổi").
    """
    if not conds:
        return "general", []
    by_kind: dict[str, list[Cond]] = {}
    for c in conds:
        by_kind.setdefault(c.kind, []).append(c)
    results = []
    badges = []
    for kind, cs in by_kind.items():
        vals = [c.test(d) for c in cs]
        r = True if any(v is True for v in vals) else (False if all(v is False for v in vals) else None)
        results.append(r)
        for c, v in zip(cs, vals):
            if not any(b["label"] == c.label for b in badges):
                badges.append({"kind": kind, "label": c.label, "ok": v, "inherited": c.inherited})
    if any(r is False for r in results):
        return "no", badges
    if any(r is None for r in results):
        return "maybe", badges
    return "applies", badges


# ---------------------------------------------------------------------------
# Liều theo cân nặng / diện tích da
# ---------------------------------------------------------------------------

_UNIT = r"(mg|mcg|µg|μg|microgam|gam|g|ui|iu|dvqt|ml|mmol)"
_TO_MG = {"mg": 1, "g": 1000, "gam": 1000, "mcg": 0.001, "µg": 0.001, "μg": 0.001, "microgam": 0.001}
_BASIS = r"(?:\s*(?:/|moi|mot|trong)\s*(ngay|24\s*gio|lan|lieu))?"
_RX_PERKG = re.compile(rf"({NUM})(?:{DASH}({NUM}))?\s*{_UNIT}\s*/\s*kg(?:\s*(?:the trong|can nang))?{_BASIS}")
_RX_PERM2 = re.compile(rf"({NUM})(?:{DASH}({NUM}))?\s*{_UNIT}\s*/\s*m\s*(?:2|²){_BASIS}")
_RX_ABS = re.compile(rf"({NUM})(?:{DASH}({NUM}))?\s*{_UNIT}\b(?!\s*/\s*(?:kg|m\s*2|m²|ml\b)){_BASIS}")
_RX_MAX = re.compile(r"(toi da|khong qua|khong vuot qua|khong duoc qua|max(?:imum)?)\s*(?:la\s*|:\s*)?")
_RX_DIV = re.compile(rf"chia\s*(?:lam\s*)?({NUM})(?:{DASH}({NUM}))?\s*(?:lan|lieu)")
_RX_TIMES = re.compile(rf"({NUM})(?:{DASH}({NUM}))?\s*lan\s*(?:/|moi|mot|trong)\s*(?:ngay|24\s*gio)")
_RX_EVERY = re.compile(rf"(?:moi|cach|sau moi|sau)\s*({NUM})(?:{DASH}({NUM}))?\s*gio")


def _unit_out(u: str) -> str:
    return {"gam": "g", "microgam": "mcg", "μg": "mcg", "µg": "mcg", "ui": "UI", "iu": "UI", "dvqt": "UI",
            "ml": "mL", "mmol": "mmol"}.get(u, u)


def _basis(b: str | None) -> str | None:
    if not b:
        return None
    return "day" if b.startswith(("ngay", "24")) else "dose"


@dataclass
class Max:
    value: float
    unit: str
    basis: str | None
    per_kg: bool = False
    span: tuple[int, int] = (0, 0)
    text: str = ""


def find_maxes(t: str) -> list[Max]:
    out = []
    for m in _RX_MAX.finditer(t):
        rest = t[m.end():m.end() + 40]
        if _RX_PERM2.match(rest):  # tối đa theo m² hiếm gặp: bỏ qua
            continue
        mk = _RX_PERKG.match(rest)
        ma = None if mk else _RX_ABS.match(rest)
        mm = mk or ma
        if not mm:
            continue
        v = parse_num(mm.group(2) or mm.group(1))
        out.append(Max(v, mm.group(3), _basis(mm.group(4)), per_kg=bool(mk),
                       span=(m.start(), m.end() + mm.end()), text=rest[:mm.end()]))
    return out


def compute_doses(t: str, d: Derived, maxes: list[Max]) -> tuple[list[dict], list[tuple[int, int]]]:
    """Tính liều cụ thể cho các biểu thức mg/kg, mg/m² trong câu đã normalize."""
    out, spans = [], []
    max_spans = [mx.span for mx in maxes]
    for rx, per in ((_RX_PERKG, "kg"), (_RX_PERM2, "m2")):
        for m in rx.finditer(t):
            if any(a <= m.start() < b for a, b in max_spans):
                continue
            spans.append(m.span())
            lo = parse_num(m.group(1))
            hi = parse_num(m.group(2)) if m.group(2) else lo
            unit = m.group(3)
            uo = _unit_out(unit)
            basis = _basis(m.group(4))
            factor = d.weight if per == "kg" else d.bsa
            per_vi = "kg" if per == "kg" else "m²"
            expr = f"{fmt_range(lo, hi)} {uo}/{per_vi}" + ({"day": "/ngày", "dose": "/lần"}.get(basis, ""))
            calc = {"expr": expr, "lines": [], "warnings": []}
            if not factor:
                calc["warnings"].append("Cần nhập cân nặng." if per == "kg" else "Cần nhập cân nặng và chiều cao (BSA).")
                out.append(calc)
                continue
            after = t[m.end():m.end() + 60]
            div = _RX_DIV.search(after)
            times = _RX_TIMES.search(after)
            every = _RX_EVERY.search(after)
            if basis is None:
                if div:
                    basis = "day"
                elif times or every:
                    basis = "dose"
            a, b = lo * factor, hi * factor
            fac_txt = f"{fmt(factor)} kg" if per == "kg" else f"BSA {fmt(factor)} m²"
            calc["formula"] = f"{fmt_range(lo, hi)} {uo}/{per_vi} × {fac_txt}"
            to_mg = _TO_MG.get(unit)

            def cap(val_lo, val_hi, basis_needed):
                capped = None
                for mx in maxes:
                    if (mx.basis or "day") != basis_needed:
                        continue
                    limit = mx.value * (d.weight or 0) if mx.per_kg else mx.value
                    if mx.per_kg and not d.weight:
                        continue
                    lf, uf = _TO_MG.get(mx.unit), to_mg
                    if lf and uf:
                        limit = limit * lf / uf
                    elif mx.unit != unit:
                        continue
                    if val_hi > limit:
                        capped = limit
                        val_hi = limit
                        val_lo = min(val_lo, limit)
                return val_lo, val_hi, capped

            if basis == "day":
                a, b, capped = cap(a, b, "day")
                calc["daily"] = f"{fmt_range(a, b)} {uo}/ngày"
                if capped is not None:
                    calc["warnings"].append(f"Đã giới hạn theo liều tối đa {fmt(capped)} {uo}/ngày.")
                if div:
                    n1 = parse_num(div.group(1))
                    n2 = parse_num(div.group(2)) if div.group(2) else n1
                    calc["per_dose"] = f"{fmt_range(a / n2, b / n1)} {uo}/lần (chia {fmt_range(n1, n2)} lần)"
                elif every:
                    h1 = parse_num(every.group(1))
                    h2 = parse_num(every.group(2)) if every.group(2) else h1
                    calc["per_dose"] = f"{fmt_range(a * h1 / 24, b * h2 / 24)} {uo}/lần (mỗi {fmt_range(h1, h2)} giờ)"
            elif basis == "dose":
                a, b, capped = cap(a, b, "dose")
                calc["per_dose"] = f"{fmt_range(a, b)} {uo}/lần"
                if capped is not None:
                    calc["warnings"].append(f"Đã giới hạn theo liều tối đa {fmt(capped)} {uo}/lần.")
                f_lo = f_hi = None
                if times:
                    f_lo = parse_num(times.group(1))
                    f_hi = parse_num(times.group(2)) if times.group(2) else f_lo
                elif every:
                    h1 = parse_num(every.group(1))
                    h2 = parse_num(every.group(2)) if every.group(2) else h1
                    f_lo, f_hi = 24 / h2, 24 / h1
                if f_lo:
                    dl, dh = a * f_lo, b * f_hi
                    dl2, dh2, capd = cap(dl, dh, "day")
                    freq = f"{fmt_range(f_lo, f_hi)} lần/ngày"
                    calc["daily"] = f"{fmt_range(dl2, dh2)} {uo}/ngày ({freq})"
                    if capd is not None:
                        calc["warnings"].append(
                            f"Tổng liều/ngày có thể vượt mức tối đa {fmt(capd)} {uo}/ngày — không vượt quá mức này.")
                elif any((mx.basis or "day") == "day" for mx in maxes):
                    mx = next(mx for mx in maxes if (mx.basis or "day") == "day")
                    lim = mx.value * (d.weight or 0) if mx.per_kg else mx.value
                    calc["lines"].append(f"Tổng liều/ngày không vượt quá {fmt(lim)} {_unit_out(mx.unit)}.")
            else:
                calc["amount"] = f"{fmt_range(a, b)} {uo}"
                calc["warnings"].append("Tờ HDSD không ghi rõ liều này tính cho mỗi lần hay mỗi ngày — xem nguyên văn.")
            if to_mg and to_mg >= 1 and b * to_mg >= 1000 and unit == "mg":
                calc["lines"].append(f"≈ {fmt_range(a / 1000, b / 1000)} g")
            if per == "kg" and d.adjbw and d.bmi and d.bmi >= 30:
                calc["warnings"].append(
                    f"BMI {fmt(d.bmi)}: với một số thuốc nên tính theo cân nặng lý tưởng ({fmt(d.ibw)} kg) "
                    f"hoặc hiệu chỉnh ({fmt(d.adjbw)} kg).")
            out.append(calc)
    return out, spans


# ---------------------------------------------------------------------------
# Tách đoạn & đối chiếu
# ---------------------------------------------------------------------------

_RX_LABEL = re.compile(r"^([^:]{2,90}?):\s+(\S.*)$", re.S)
_RX_SENT = re.compile(r"(?<=[.;!?])\s+(?=[A-ZÀ-ỸĐ\-•+(])")


def _split_label(s: str) -> tuple[str, str]:
    m = _RX_LABEL.match(s)
    if m and not re.search(r"\d\s*(mg|g|ml|vien|goi|ong)\b", normalize(m.group(1))):
        return m.group(1), m.group(2)
    return "", s


def _mark(text: str, spans: list[tuple[int, int, str]]) -> str:
    spans = sorted((s for s in spans if s[0] < s[1]), key=lambda x: x[0])
    out, last = [], 0
    for s, e, cls in spans:
        if s < last:
            continue
        out.append(html.escape(text[last:s]))
        out.append(f'<mark class="{cls}">{html.escape(text[s:e])}</mark>')
        last = e
    out.append(html.escape(text[last:]))
    return "".join(out)


@dataclass
class Segment:
    section: str
    label: str
    text: str
    conds: list[Cond]
    label_conds: list[Cond]
    own_conds: list[Cond]
    line_id: int


def _is_context_header(line: str) -> bool:
    return (len(line) < 60 and not re.search(r"\d", line) and not re.search(r"[.;!?]", line)
            and not re.search(r"\b(khong|nen|can|dung|giam|tang|uong|theo doi)\b", normalize(line)))


def segments(section_key: str, content: str) -> list[Segment]:
    out: list[Segment] = []
    context: list[Cond] = []
    for li, raw in enumerate(content.split("\n")):
        stripped = re.sub(r"\s+", " ", raw).strip()
        line = stripped.lstrip("-•+*·– ").strip()
        bullet = line != stripped
        if not line:
            context = []
            continue
        label, rest = _split_label(line)
        lconds = find_conditions(normalize(label)) if label else []
        if context and not bullet:
            # Dòng thường có điều kiện khác loại với ngữ cảnh -> sang chủ đề mới
            kinds = {c.kind for c in (lconds or find_conditions(normalize(line)))}
            if kinds and not kinds & {c.kind for c in context}:
                context = []
        if not label and line.endswith(":"):
            hconds = find_conditions(normalize(line[:-1]))
            context = [Cond(**{**c.__dict__, "inherited": True}) for c in hconds]
            continue
        if not label and section_key == "lieu_dung" and _is_context_header(line):
            # dòng tiêu đề ngữ cảnh, VD "Bệnh nhân suy thận" (không phải một câu hoàn chỉnh)
            own = find_conditions(normalize(line))
            if own:
                context = [Cond(**{**c.__dict__, "inherited": True}) for c in own]
                continue
        sents = [s for s in _RX_SENT.split(rest) if s.strip()] or [rest]
        for s in sents:
            slabel, sbody = _split_label(s)
            sl_conds = find_conditions(normalize(slabel)) if slabel else []
            body_conds = find_conditions(normalize(sbody))
            own_kinds = {c.kind for c in lconds + sl_conds + body_conds}
            inherited = [c for c in context if c.kind not in own_kinds]
            line_level = [Cond(**{**c.__dict__, "inherited": True}) for c in lconds
                          if c.kind not in {x.kind for x in sl_conds + body_conds}]
            out.append(Segment(
                section=section_key,
                label=label,
                text=s.strip(),
                conds=inherited + line_level + sl_conds + body_conds,
                label_conds=lconds,
                own_conds=sl_conds + body_conds,
                line_id=li,
            ))
    return out


STATUS_RANK = {"applies": 0, "general": 1, "maybe": 2, "no": 3}
ALERT_SECTIONS = {"chong_chi_dinh": "Chống chỉ định", "than_trong": "Thận trọng", "thai_ky": "Thai kỳ / cho con bú"}


def personalize(drug: dict, p: Patient, d: Derived | None = None) -> dict:
    """Đối chiếu một tờ HDSD với bệnh nhân."""
    d = d or derive(p)
    secs = drug["sections"]
    dose_text = "\n".join(s["content"] for s in secs if s["key"] == "lieu_dung")
    dosing, alerts = [], []
    kinds_seen: set[str] = set()

    # --- Liều dùng ---
    segs = segments("lieu_dung", dose_text)
    line_max: dict[int, list[Max]] = {}
    for sg in segs:
        if not sg.own_conds:
            line_max.setdefault(sg.line_id, []).extend(find_maxes(normalize(sg.text)))
    for sg in segs:
        status, badges = evaluate(sg.conds, d)
        kinds_seen |= {c.kind for c in sg.conds}
        nt = normalize(sg.text)
        own_max = find_maxes(nt)
        maxes = own_max + [m for m in line_max.get(sg.line_id, []) if m not in own_max]
        calcs, dose_spans = ([], []) if status == "no" else compute_doses(nt, d, maxes)
        spans = [(*c.span, "cond " + _cls(c.test(d))) for c in sg.own_conds]
        spans += [(a, b, "dose") for a, b in dose_spans] + [(*m.span, "max") for m in own_max]
        lab_html = _mark(sg.label, [(*c.span, "cond " + _cls(c.test(d))) for c in sg.label_conds]) if sg.label else ""
        dosing.append({
            "status": status, "badges": badges, "label_html": lab_html, "html": _mark(sg.text, spans),
            "calcs": calcs, "specific": any(c.kind in ("renal", "hepatic", "age", "weight") for c in sg.conds),
            "kinds": sorted({c.kind for c in sg.conds}),
        })

    # --- Cảnh báo theo bệnh nhân (chống chỉ định, thận trọng, thai kỳ) ---
    for s in secs:
        if s["key"] not in ALERT_SECTIONS:
            continue
        for sg in segments(s["key"], s["content"]):
            if not sg.conds:
                continue
            kinds_seen |= {c.kind for c in sg.conds if s["key"] != "thai_ky"}
            status, badges = evaluate(sg.conds, d)
            if status not in ("applies", "maybe"):
                continue
            if status == "maybe" and not any(b["ok"] for b in badges) and s["key"] != "chong_chi_dinh":
                continue
            level = ("cao" if s["key"] == "chong_chi_dinh" else "trung_binh") if status == "applies" else "kiem_tra"
            spans = [(*c.span, "cond " + _cls(c.test(d))) for c in sg.own_conds]
            lab_html = _mark(sg.label, [(*c.span, "cond " + _cls(c.test(d))) for c in sg.label_conds]) if sg.label else ""
            alerts.append({"section": s["key"], "section_label": ALERT_SECTIONS[s["key"]], "level": level,
                           "status": status, "badges": badges, "label_html": lab_html, "html": _mark(sg.text, spans)})

    order = {"cao": 0, "trung_binh": 1, "kiem_tra": 2}
    alerts.sort(key=lambda a: order[a["level"]])
    dosing.sort(key=lambda x: (STATUS_RANK[x["status"]], not x["specific"]))

    # --- Nhận xét tổng hợp ---
    summary = []
    if d.renal is not None and d.renal < 60 and "renal" not in kinds_seen:
        summary.append({"level": "kiem_tra", "text": f"{d.renal_label} (ClCr {fmt(d.renal)} mL/phút) nhưng tờ HDSD "
                        "không nêu hướng dẫn chỉnh liều theo chức năng thận — cần tra cứu thêm (VD: Dược thư Quốc gia)."})
    if d.child_pugh in ("A", "B", "C") and "hepatic" not in kinds_seen:
        summary.append({"level": "kiem_tra", "text": f"{d.hepatic_label}: tờ HDSD không đề cập chỉnh liều cho "
                        "bệnh nhân suy gan — cần tra cứu thêm."})
    if d.age_years is not None and d.age_years < 18:
        ped = any(x["status"] in ("applies",) and "age" in x["kinds"] for x in dosing)
        if not ped:
            summary.append({"level": "kiem_tra", "text": "Không tìm thấy liều dành riêng cho lứa tuổi của bệnh nhân "
                            "trong tờ HDSD — kiểm tra lại độ an toàn ở trẻ em."})
    if not dose_text.strip():
        summary.append({"level": "kiem_tra", "text": "Không tách được mục Liều dùng từ tờ HDSD này — xem PDF gốc."})
    adj = [x for x in dosing if x["status"] == "applies" and set(x["kinds"]) & {"renal", "hepatic"}]
    if adj:
        summary.insert(0, {"level": "trung_binh",
                           "text": f"Có {len(adj)} hướng dẫn chỉnh liều theo chức năng thận/gan áp dụng cho bệnh nhân."})
    if any(a["level"] == "cao" for a in alerts):
        summary.insert(0, {"level": "cao", "text": "Có CHỐNG CHỈ ĐỊNH phù hợp với tình trạng bệnh nhân."})
    return {"drug_id": drug["id"], "title": drug["title"], "summary": summary, "alerts": alerts, "dosing": dosing}


def _cls(v: bool | None) -> str:
    return "ok" if v is True else "no" if v is False else "unk"


def derived_dict(d: Derived) -> dict:
    out = dict(d.__dict__)
    out["display"] = {
        "age_years": fmt(d.age_years) if d.age_years is not None else None,
        "renal": fmt(d.renal) if d.renal is not None else None,
    }
    return out
