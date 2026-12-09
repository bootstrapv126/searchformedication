"""Gợi ý kháng sinh theo vi khuẩn và vị trí nhiễm khuẩn, dựa trên kháng sinh đồ tích luỹ
của bệnh viện (số chủng nhạy / số chủng phân lập).

Nguyên tắc:

- Tỷ lệ nhạy (%S) = số chủng nhạy / số chủng của các nhóm có dữ liệu cho kháng sinh đó.
  Khi bảng gốc không ghi số chủng được làm KSĐ, đây là **ước tính tối thiểu** (chủng không
  được thử bị tính như không nhạy) — thận trọng, phù hợp cho điều trị kinh nghiệm.
- Ngưỡng điều trị kinh nghiệm: ≥80% (≥90% với nhiễm khuẩn nặng/sốc nhiễm khuẩn).
- Ưu tiên phổ hẹp theo phân loại AWaRe của WHO: Tiếp cận → Theo dõi → Dự trữ.
- Loại bỏ kháng sinh vi khuẩn đề kháng tự nhiên (EUCAST Expected Resistant Phenotypes) và kháng
  sinh không phù hợp vị trí (VD: nitrofurantoin chỉ dùng cho NK tiết niệu dưới, tigecyclin không
  dùng cho NK huyết, daptomycin không dùng cho viêm phổi).
- Tự phát hiện cột số liệu nghi ngờ (VD: ertapenem nhạy nhiều hơn hẳn meropenem).
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from .textnorm import normalize

BUNDLED_DIR = Path(__file__).parent / "antibiogram_data"

# ---------------------------------------------------------------------------
# Kháng sinh
# ---------------------------------------------------------------------------
# aware: A = Tiếp cận (Access), W = Theo dõi (Watch), R = Dự trữ (Reserve), "" = chưa phân loại
ABX: dict[str, dict] = {
    "Penicillin G": {"vi": "Penicilin G", "cls": "Penicilin", "aware": "A"},
    "Oxacillin": {"vi": "Oxacilin", "cls": "Penicilin kháng tụ cầu", "aware": "A"},
    "Ampicillin": {"vi": "Ampicilin", "cls": "Aminopenicilin", "aware": "A"},
    "Amoxicillin-Clavulanate": {"vi": "Amoxicilin + acid clavulanic", "cls": "Penicilin + ức chế β-lactamase", "aware": "A"},
    "Ampicillin-Sulbactam": {"vi": "Ampicilin + sulbactam", "cls": "Penicilin + ức chế β-lactamase", "aware": "A"},
    "Piperacillin-Tazobactam": {"vi": "Piperacilin + tazobactam", "cls": "Penicilin + ức chế β-lactamase", "aware": "W"},
    "Ticarcillin-Clavulante": {"vi": "Ticarcilin + acid clavulanic", "cls": "Penicilin + ức chế β-lactamase", "aware": "W"},
    "Cefazolin": {"vi": "Cefazolin", "cls": "Cephalosporin thế hệ 1", "aware": "A"},
    "Cephalexin": {"vi": "Cefalexin", "cls": "Cephalosporin thế hệ 1", "aware": "A"},
    "Cefuroxime": {"vi": "Cefuroxim", "cls": "Cephalosporin thế hệ 2", "aware": "W"},
    "Cefoxitin": {"vi": "Cefoxitin", "cls": "Cephamycin", "aware": "W"},
    "Ceftriaxone": {"vi": "Ceftriaxon", "cls": "Cephalosporin thế hệ 3", "aware": "W"},
    "Ceftazidime": {"vi": "Ceftazidim", "cls": "Cephalosporin thế hệ 3", "aware": "W"},
    "Cefepime": {"vi": "Cefepim", "cls": "Cephalosporin thế hệ 4", "aware": "W"},
    "Ceftazidime-Avibactam": {"vi": "Ceftazidim + avibactam", "cls": "Cephalosporin + ức chế β-lactamase", "aware": "R"},
    "Ceftazidime-sulbactam": {"vi": "Ceftazidim + sulbactam", "cls": "Cephalosporin + ức chế β-lactamase", "aware": ""},
    "Aztreonam": {"vi": "Aztreonam", "cls": "Monobactam", "aware": "R"},
    "Ertapenem": {"vi": "Ertapenem", "cls": "Carbapenem", "aware": "W"},
    "Imipenem": {"vi": "Imipenem", "cls": "Carbapenem", "aware": "W"},
    "Meropenem": {"vi": "Meropenem", "cls": "Carbapenem", "aware": "W"},
    "Amikacin": {"vi": "Amikacin", "cls": "Aminoglycosid", "aware": "A"},
    "Gentamicin": {"vi": "Gentamicin", "cls": "Aminoglycosid", "aware": "A"},
    "Tobramycin": {"vi": "Tobramycin", "cls": "Aminoglycosid", "aware": "W"},
    "Gentamicin-Syn": {"vi": "Gentamicin (test hiệp đồng mức cao)", "cls": "Aminoglycosid", "aware": "A"},
    "Ciprofloxacin": {"vi": "Ciprofloxacin", "cls": "Fluoroquinolon", "aware": "W"},
    "Levofloxacin": {"vi": "Levofloxacin", "cls": "Fluoroquinolon", "aware": "W"},
    "Moxifloxacin": {"vi": "Moxifloxacin", "cls": "Fluoroquinolon", "aware": "W"},
    "Norfloxacin": {"vi": "Norfloxacin", "cls": "Fluoroquinolon", "aware": "W"},
    "Trimethoprim-Sulfamethoxazole": {"vi": "Cotrimoxazol (sulfamethoxazol + trimethoprim)", "cls": "Sulfonamid", "aware": "A"},
    "Trimethoprim": {"vi": "Trimethoprim", "cls": "Sulfonamid", "aware": "A"},
    "Tetracycline": {"vi": "Tetracyclin", "cls": "Tetracyclin", "aware": "A"},
    "Doxycycline": {"vi": "Doxycyclin", "cls": "Tetracyclin", "aware": "A"},
    "Minocycline": {"vi": "Minocyclin", "cls": "Tetracyclin", "aware": "R",
                    "note": "Minocyclin đường tiêm thuộc nhóm Dự trữ (WHO AWaRe)."},
    "Tigecycline": {"vi": "Tigecyclin", "cls": "Glycylcyclin", "aware": "R"},
    "Colistin": {"vi": "Colistin", "cls": "Polymyxin", "aware": "R",
                 "note": "Độc thận; nồng độ ở phổi thấp khi dùng đường tĩnh mạch đơn độc."},
    "Vancomycin": {"vi": "Vancomycin", "cls": "Glycopeptid", "aware": "W"},
    "Teicoplanin": {"vi": "Teicoplanin", "cls": "Glycopeptid", "aware": "W"},
    "Linezolid": {"vi": "Linezolid", "cls": "Oxazolidinon", "aware": "R"},
    "Daptomycin": {"vi": "Daptomycin", "cls": "Lipopeptid", "aware": "R"},
    "Quinupristin-dalfopristin": {"vi": "Quinupristin + dalfopristin", "cls": "Streptogramin", "aware": "R"},
    "Clindamycin": {"vi": "Clindamycin", "cls": "Lincosamid", "aware": "A"},
    "Erythromycin": {"vi": "Erythromycin", "cls": "Macrolid", "aware": "W"},
    "Azithomycin": {"vi": "Azithromycin", "cls": "Macrolid", "aware": "W"},
    "Azithromycin": {"vi": "Azithromycin", "cls": "Macrolid", "aware": "W"},
    "Clarithromycin": {"vi": "Clarithromycin", "cls": "Macrolid", "aware": "W"},
    "Rifampin": {"vi": "Rifampicin", "cls": "Rifamycin", "aware": "W"},
    "Fusidic Acid": {"vi": "Acid fusidic", "cls": "Acid fusidic", "aware": "W"},
    "Cloramphenicol": {"vi": "Cloramphenicol", "cls": "Phenicol", "aware": "A"},
    "Nitrofurantoin": {"vi": "Nitrofurantoin", "cls": "Nitrofuran", "aware": "A"},
    "Fosfomycin w/G6P": {"vi": "Fosfomycin (uống)", "cls": "Fosfomycin", "aware": "W"},
}
AWARE_LABEL = {"A": "Tiếp cận", "W": "Theo dõi", "R": "Dự trữ", "": "Chưa phân loại"}
AWARE_RANK = {"A": 0, "W": 1, "": 1, "R": 2}

# Giới hạn theo vị trí / cách dùng
URINARY_ONLY = {"Nitrofurantoin": "chỉ dùng cho nhiễm khuẩn tiết niệu dưới (nồng độ máu/mô thấp)",
                "Fosfomycin w/G6P": "fosfomycin uống chỉ dùng cho viêm bàng quang",
                "Norfloxacin": "chỉ đạt nồng độ điều trị ở đường tiết niệu"}
NOT_URINARY = {"Moxifloxacin": "nồng độ trong nước tiểu thấp",
               "Tigecycline": "nồng độ trong nước tiểu thấp",
               "Clindamycin": "không dùng cho nhiễm khuẩn tiết niệu",
               "Erythromycin": "không dùng cho nhiễm khuẩn tiết niệu",
               "Azithomycin": "không dùng cho nhiễm khuẩn tiết niệu",
               "Clarithromycin": "không dùng cho nhiễm khuẩn tiết niệu"}
NOT_BLOOD = {"Tigecycline": "nồng độ huyết thanh thấp; FDA cảnh báo tăng tử vong chung"}
NOT_LUNG = {"Daptomycin": "bị surfactant phổi bất hoạt — không dùng cho viêm phổi"}
NOT_MONO = {"Rifampin": "không dùng đơn độc (kháng thuốc xuất hiện nhanh)",
            "Fusidic Acid": "không nên dùng đơn độc",
            "Gentamicin-Syn": "chỉ là test hiệp đồng mức cao với β-lactam/glycopeptid ở Enterococcus"}
AMINOGLYCOSIDES = {"Amikacin", "Gentamicin", "Tobramycin"}

# ---------------------------------------------------------------------------
# Vi khuẩn
# ---------------------------------------------------------------------------
GN_COMMON = {"Penicillin G", "Oxacillin", "Clindamycin", "Daptomycin", "Fusidic Acid", "Linezolid", "Vancomycin",
             "Teicoplanin", "Quinupristin-dalfopristin", "Erythromycin", "Clarithromycin", "Azithomycin",
             "Azithromycin"}
ENTERO_COMMON = GN_COMMON | {"Rifampin"}
GP_COMMON = {"Aztreonam", "Colistin"}
ENTEROCOCCUS_COMMON = GP_COMMON | {
    "Cefazolin", "Cephalexin", "Cefuroxime", "Cefoxitin", "Ceftriaxone", "Ceftazidime", "Cefepime",
    "Ceftazidime-Avibactam", "Ceftazidime-sulbactam", "Amikacin", "Gentamicin", "Tobramycin", "Clindamycin",
    "Trimethoprim-Sulfamethoxazole", "Trimethoprim", "Fusidic Acid", "Erythromycin", "Oxacillin"}
AMPC_BASE = {"Ampicillin", "Amoxicillin-Clavulanate", "Cefazolin", "Cephalexin", "Cefoxitin"}

NOTE_AMPC = ("Vi khuẩn mang AmpC cảm ứng mức cao: với nhiễm khuẩn nặng tránh ceftriaxon/ceftazidim dù KSĐ nhạy "
             "(nguy cơ chọn lọc chủng kháng trong điều trị); ưu tiên cefepim nếu nhạy.")
NOTE_ESBL = ("Kháng cephalosporin thế hệ 3 thường do ESBL: với nhiễm khuẩn nặng do chủng ESBL, carbapenem được "
             "ưu tiên hơn piperacilin-tazobactam.")

ORGANISMS: list[dict] = [
    {"key": "acinetobacter baumannii", "match": r"acinetobacter", "name": "Acinetobacter baumannii",
     "group": "nonfermenter", "gram": "-",
     "intrinsic": GN_COMMON | {"Ampicillin", "Amoxicillin-Clavulanate", "Cefazolin", "Cephalexin", "Cefoxitin",
                               "Aztreonam", "Ertapenem", "Trimethoprim", "Fosfomycin w/G6P", "Cloramphenicol"},
     "notes": ["Với A. baumannii kháng carbapenem (CRAB): thường phối hợp — sulbactam liều cao "
               "(ampicilin-sulbactam), colistin, minocyclin, tigecyclin (không dùng cho NK huyết) tuỳ KSĐ; "
               "hội chẩn chuyên khoa truyền nhiễm/dược lâm sàng."]},
    {"key": "pseudomonas aeruginosa", "match": r"pseudomonas", "name": "Pseudomonas aeruginosa",
     "group": "nonfermenter", "gram": "-",
     "intrinsic": GN_COMMON | {"Rifampin", "Ampicillin", "Amoxicillin-Clavulanate", "Ampicillin-Sulbactam",
                               "Cefazolin", "Cephalexin", "Cefuroxime", "Cefoxitin", "Ceftriaxone", "Ertapenem",
                               "Tetracycline", "Doxycycline", "Minocycline", "Tigecycline", "Trimethoprim",
                               "Trimethoprim-Sulfamethoxazole", "Cloramphenicol"},
     "notes": ["Chỉ chọn thuốc có hoạt tính trên trực khuẩn mủ xanh: piperacilin-tazobactam, ceftazidim, cefepim, "
               "aztreonam, imipenem/meropenem (không phải ertapenem), aminoglycosid, ciprofloxacin/levofloxacin, "
               "colistin, ceftazidim-avibactam."]},
    {"key": "stenotrophomonas maltophilia", "match": r"stenotroph", "name": "Stenotrophomonas maltophilia",
     "group": "nonfermenter", "gram": "-",
     "intrinsic": GN_COMMON | {"Ampicillin", "Amoxicillin-Clavulanate", "Piperacillin-Tazobactam", "Cefazolin",
                               "Cephalexin", "Ceftriaxone", "Aztreonam", "Ertapenem", "Imipenem", "Meropenem",
                               "Amikacin", "Gentamicin", "Tobramycin", "Tetracycline", "Fosfomycin w/G6P"},
     "notes": ["Cotrimoxazol là lựa chọn chính; minocyclin hoặc levofloxacin là thay thế tuỳ KSĐ. "
               "Đề kháng tự nhiên với carbapenem và aminoglycosid."]},
    {"key": "burkholderia cepacia", "match": r"burkholderia", "name": "Burkholderia cepacia complex",
     "group": "nonfermenter", "gram": "-",
     "intrinsic": GN_COMMON | {"Ampicillin", "Amoxicillin-Clavulanate", "Cefazolin", "Cephalexin", "Ertapenem",
                               "Amikacin", "Gentamicin", "Tobramycin", "Colistin", "Fosfomycin w/G6P"},
     "notes": ["Thường dùng cotrimoxazol, ceftazidim hoặc meropenem tuỳ KSĐ; đề kháng tự nhiên với aminoglycosid "
               "và colistin."]},
    {"key": "escherichia coli", "match": r"escherichia|e\.? ?coli", "name": "Escherichia coli",
     "group": "entero", "gram": "-", "esbl": True, "intrinsic": ENTERO_COMMON, "notes": []},
    {"key": "klebsiella pneumoniae", "match": r"klebsiella pneumon", "name": "Klebsiella pneumoniae",
     "group": "entero", "gram": "-", "esbl": True, "intrinsic": ENTERO_COMMON | {"Ampicillin"}, "notes": []},
    {"key": "klebsiella oxytoca", "match": r"klebsiella oxytoca", "name": "Klebsiella oxytoca",
     "group": "entero", "gram": "-", "esbl": True, "intrinsic": ENTERO_COMMON | {"Ampicillin"}, "notes": []},
    {"key": "klebsiella aerogenes", "match": r"aerogenes", "name": "Klebsiella (Enterobacter) aerogenes",
     "group": "entero", "gram": "-", "intrinsic": ENTERO_COMMON | AMPC_BASE, "notes": [NOTE_AMPC]},
    {"key": "enterobacter cloacae", "match": r"enterobacter", "name": "Enterobacter cloacae complex",
     "group": "entero", "gram": "-", "intrinsic": ENTERO_COMMON | AMPC_BASE, "notes": [NOTE_AMPC]},
    {"key": "proteus mirabilis", "match": r"proteus", "name": "Proteus mirabilis",
     "group": "entero", "gram": "-", "esbl": True,
     "intrinsic": ENTERO_COMMON | {"Colistin", "Nitrofurantoin", "Tetracycline", "Doxycycline", "Minocycline",
                                   "Tigecycline"}, "notes": []},
    {"key": "morganella morganii", "match": r"morganella", "name": "Morganella morganii",
     "group": "entero", "gram": "-",
     "intrinsic": ENTERO_COMMON | {"Ampicillin", "Amoxicillin-Clavulanate", "Cefazolin", "Cephalexin", "Cefuroxime",
                                   "Colistin", "Nitrofurantoin", "Tetracycline", "Doxycycline", "Minocycline",
                                   "Tigecycline"}, "notes": []},
    {"key": "serratia", "match": r"serratia", "name": "Serratia spp.",
     "group": "entero", "gram": "-",
     "intrinsic": ENTERO_COMMON | {"Ampicillin", "Amoxicillin-Clavulanate", "Cefazolin", "Cephalexin", "Cefoxitin",
                                   "Cefuroxime", "Colistin", "Nitrofurantoin"}, "notes": []},
    {"key": "staphylococcus aureus", "match": r"staphylococ\w* aureus", "name": "Staphylococcus aureus",
     "group": "staph", "gram": "+", "intrinsic": GP_COMMON,
     "notes": ["Nhạy cảm β-lactam suy từ oxacilin/cefoxitin: chủng nhạy oxacilin (MSSA) → oxacilin/cloxacilin "
               "hoặc cefazolin tốt hơn vancomycin; MRSA → vancomycin, linezolid (không ưu tiên cho NK huyết), "
               "daptomycin (không dùng cho viêm phổi)."]},
    {"key": "staphylococcus coagulase negative", "match": r"staphylococ", "name": "Tụ cầu coagulase âm tính",
     "group": "staph", "gram": "+", "intrinsic": GP_COMMON,
     "notes": ["Phân lập từ máu thường là nhiễm bẩn: chỉ điều trị khi ≥2 mẫu cấy dương tính hoặc có catheter/"
               "dụng cụ nhân tạo và biểu hiện lâm sàng."]},
    {"key": "enterococcus faecalis", "match": r"enterococcus faecalis", "name": "Enterococcus faecalis",
     "group": "enterococcus", "gram": "+",
     "intrinsic": ENTEROCOCCUS_COMMON | {"Quinupristin-dalfopristin"},
     "notes": ["Ampicilin là lựa chọn hàng đầu nếu nhạy. Đề kháng tự nhiên với cephalosporin; aminoglycosid chỉ "
               "dùng phối hợp khi test hiệp đồng mức cao (Gentamicin-Syn) âm tính với kháng thuốc."]},
    {"key": "enterococcus faecium", "match": r"enterococcus", "name": "Enterococcus faecium",
     "group": "enterococcus", "gram": "+", "intrinsic": ENTEROCOCCUS_COMMON,
     "notes": ["E. faecium thường kháng ampicilin → vancomycin; nếu kháng vancomycin (VRE): linezolid hoặc "
               "daptomycin liều cao."]},
    {"key": "streptococcus agalactiae", "match": r"streptococ", "name": "Streptococcus agalactiae (GBS)",
     "group": "strep", "gram": "+",
     "intrinsic": GP_COMMON | {"Amikacin", "Gentamicin", "Tobramycin", "Fusidic Acid"},
     "notes": ["Penicilin G/ampicilin là lựa chọn hàng đầu."]},
]


def organism_info(raw: str) -> dict:
    n = normalize(raw)
    for o in ORGANISMS:
        if re.search(o["match"], n):
            return o
    return {"key": n, "match": "", "name": raw.strip(), "group": "other", "gram": "?", "intrinsic": set(),
            "notes": []}


SITES = {
    "da-mo mem": ("skin", "Da – mô mềm"), "ho hap": ("lung", "Hô hấp"), "mau": ("blood", "Máu"),
    "nuoc tieu": ("urine", "Nước tiểu"), "tiet nieu": ("urine", "Tiết niệu"), "o bung": ("abdomen", "Ổ bụng"),
    "(blank)": ("unknown", "Không rõ vị trí"),
}


def site_info(raw: str | None) -> tuple[str, str]:
    n = normalize(raw or "(blank)").strip()
    if n in SITES:
        return SITES[n]
    for k, v in SITES.items():
        if k in n:
            return v
    return ("other", (raw or "Không rõ").strip().capitalize())


# Kiểm tra số liệu nghi ngờ: (nhóm vi khuẩn dùng để so, kháng sinh, kháng sinh đối chiếu, giải thích,
# phạm vi đánh dấu). Phạm vi "*" = cả cột (lỗi mã hoá cột ảnh hưởng mọi vi khuẩn).
CONSISTENCY = [
    ({"entero"}, "Ertapenem", "Meropenem",
     "Ertapenem không thể nhạy nhiều hơn hẳn meropenem trên trực khuẩn đường ruột", "*"),
    ({"entero", "nonfermenter"}, "Levofloxacin", "Ciprofloxacin",
     "Levofloxacin và ciprofloxacin thường đề kháng chéo trên vi khuẩn Gram âm", "*"),
    ({"staph"}, "Ampicillin", "Penicillin G",
     "Với tụ cầu, ampicilin bị penicilinase phá huỷ như penicilin G — tỷ lệ nhạy phải tương đương", "group"),
]


@dataclass
class Row:
    area: str
    site_raw: str
    site: str
    site_label: str
    org_raw: str
    org: dict
    n: int
    s: dict
    t: dict


class Antibiogram:
    def __init__(self, data: dict, name: str):
        self.name = name
        self.source = data.get("source", "")
        self.antibiotics = data["antibiotics"]
        self.import_checks = data.get("checks", [])
        self.rows = []
        for r in data["rows"]:
            site, label = site_info(r.get("site"))
            self.rows.append(Row(area=r.get("area") or "", site_raw=r.get("site") or "", site=site, site_label=label,
                                 org_raw=r["organism"], org=organism_info(r["organism"]), n=int(r.get("n") or 0),
                                 s=r.get("s", {}), t=r.get("t") or {}))
        self.suspect = self._detect_suspect(data.get("suspect", {}))

    # -- dữ liệu nghi ngờ -----------------------------------------------------------
    def _detect_suspect(self, manual: dict) -> dict[tuple[str, str], str]:
        """{(nhóm vi khuẩn, kháng sinh): lý do}. Nhóm "*" = mọi vi khuẩn."""
        out: dict[tuple[str, str], str] = {("*", k): v for k, v in manual.items()}
        for groups, drug, ref, why, scope in CONSISTENCY:
            sd = sr = 0
            for r in self.rows:
                if r.org["group"] in groups and drug in r.s and ref in r.s and drug not in r.org["intrinsic"]:
                    sd += r.s[drug]
                    sr += r.s[ref]
            if sd > 1.3 * sr + 5:
                msg = (f"{why}: tổng {sd} chủng nhạy {drug} so với {sr} chủng nhạy {ref}. "
                       f"Có thể cột này ghi số chủng được làm KSĐ thay vì số chủng nhạy.")
                for g in (["*"] if scope == "*" else groups):
                    out[(g, drug)] = msg
        # vi khuẩn đề kháng tự nhiên nhưng bảng ghi có chủng nhạy
        for r in self.rows:
            for a, v in r.s.items():
                if v > 0 and a in r.org["intrinsic"] and (r.org["group"], a) not in out and ("*", a) not in out:
                    out[(r.org["key"], a)] = (f"{r.org['name']} đề kháng tự nhiên với {a} nhưng bảng ghi có chủng "
                                              f"nhạy — cần rà soát với khoa Vi sinh.")
        return out

    def suspect_reason(self, org: dict, drug: str) -> str | None:
        return (self.suspect.get(("*", drug)) or self.suspect.get((org["group"], drug))
                or self.suspect.get((org["key"], drug)))

    # -- lựa chọn ----------------------------------------------------------------
    def options(self) -> dict:
        areas, sites, orgs = {}, {}, {}
        for r in self.rows:
            areas[r.area] = areas.get(r.area, 0) + r.n
            sites.setdefault(r.site, {"key": r.site, "label": r.site_label, "n": 0})["n"] += r.n
            orgs.setdefault(r.org["key"], {"key": r.org["key"], "name": r.org["name"], "n": 0})["n"] += r.n
        return {
            "dataset": self.name, "source": self.source,
            "areas": [{"key": k, "n": v} for k, v in areas.items()],
            "sites": sorted(sites.values(), key=lambda x: -x["n"]),
            "organisms": sorted(orgs.values(), key=lambda x: -x["n"]),
            "antibiotics": [{"key": a, "vi": ABX.get(a, {}).get("vi", a)} for a in self.antibiotics],
            "total": sum(r.n for r in self.rows),
            "suspect": [{"scope": k[0], "drug": k[1], "reason": v} for k, v in self.suspect.items()],
            "import_checks": self.import_checks,
        }

    def _rows(self, area: str = "", site: str = "", org_key: str = "") -> list[Row]:
        return [r for r in self.rows if (not area or r.area == area) and (not site or r.site == site)
                and (not org_key or r.org["key"] == org_key)]

    @staticmethod
    def _agg(rows: list[Row]) -> dict[str, dict]:
        """Cộng dồn theo kháng sinh: số nhạy và mẫu số (chỉ các nhóm có dữ liệu)."""
        out: dict[str, dict] = {}
        for r in rows:
            for a, v in r.s.items():
                d = out.setdefault(a, {"s": 0, "den": 0, "exact": True})
                d["s"] += v
                if a in r.t:
                    d["den"] += r.t[a]
                else:
                    d["den"] += r.n
                    d["exact"] = False
        for d in out.values():
            d["pct"] = round(100 * d["s"] / d["den"], 1) if d["den"] else None
        return out

    # -- gợi ý theo vi khuẩn -------------------------------------------------------
    def for_organism(self, org_key: str, area: str = "", site: str = "", severe: bool = False) -> dict:
        rows = self._rows(area, site, org_key)
        scope_note = None
        if sum(r.n for r in rows) < 10:
            # quá ít chủng: mở rộng phạm vi để có số liệu tham khảo
            for a2, s2, note in [("", site, "mọi khu vực"), (area, "", "mọi vị trí"), ("", "", "toàn viện")]:
                wider = self._rows(a2, s2, org_key)
                if sum(r.n for r in wider) >= 10 and (a2, s2) != (area, site):
                    scope_note = (f"Chỉ có {sum(r.n for r in rows)} chủng trong phạm vi đã chọn — tỷ lệ nhạy dưới "
                                  f"đây lấy theo {note} ({sum(r.n for r in wider)} chủng).")
                    rows = wider
                    break
        if not rows:
            return {"organism": None, "n": 0, "groups": {}, "message": "Không có dữ liệu cho lựa chọn này."}
        org = rows[0].org
        n = sum(r.n for r in rows)
        agg = self._agg(rows)
        overall = self._agg(self._rows(org_key=org_key))
        target = 90 if severe else 80
        site_key = site or (rows[0].site if len({r.site for r in rows}) == 1 else "")

        items = []
        for a, d in agg.items():
            meta = ABX.get(a, {"vi": a, "cls": "", "aware": ""})
            it = {"key": a, "vi": meta["vi"], "cls": meta["cls"], "aware": meta["aware"],
                  "aware_label": AWARE_LABEL[meta["aware"]], "s": d["s"], "den": d["den"], "pct": d["pct"],
                  "exact": d["exact"], "overall_pct": overall.get(a, {}).get("pct"), "flags": [], "reasons": []}
            if a in org["intrinsic"]:
                it["status"] = "intrinsic"
                it["reasons"].append(f"{org['name']} đề kháng tự nhiên")
            elif (why := self.suspect_reason(org, a)):
                it["status"] = "suspect"
                it["reasons"].append(why)
            elif (why := _site_block(a, site_key, org)):
                it["status"] = "site"
                it["reasons"].append(why)
            elif a == "Gentamicin-Syn":
                it["status"] = "test"
                it["reasons"].append(NOT_MONO[a])
            elif d["pct"] is None:
                it["status"] = "nodata"
            elif d["pct"] >= target:
                it["status"] = "good"
            elif d["pct"] >= 60:
                it["status"] = "maybe"
            else:
                it["status"] = "poor"
            if a in NOT_MONO and a != "Gentamicin-Syn":
                it["flags"].append(NOT_MONO[a])
            if a in AMINOGLYCOSIDES and site_key != "urine" and it["status"] in ("good", "maybe"):
                it["flags"].append("Ngoài NK tiết niệu, aminoglycosid thường dùng phối hợp")
            if a in ("Ceftriaxone", "Ceftazidime") and NOTE_AMPC in org["notes"] and it["status"] in ("good", "maybe"):
                it["flags"].append("AmpC: tránh dùng cho NK nặng dù nhạy")
            if a == "Tigecycline" and it["status"] in ("good", "maybe"):
                it["flags"].append("FDA cảnh báo tăng tử vong chung — chỉ dùng khi không còn lựa chọn")
            if meta.get("note") and it["status"] in ("good", "maybe"):
                it["flags"].append(meta["note"])
            if d["den"] < 10:
                it["flags"].append(f"Rất ít dữ liệu ({d['den']} chủng)")
            elif d["den"] < 30:
                it["flags"].append(f"Ít dữ liệu ({d['den']} chủng)")
            items.append(it)

        def rank(it):
            return (AWARE_RANK.get(it["aware"], 1), -(it["pct"] or 0))

        groups = {k: sorted([i for i in items if i["status"] == k], key=rank if k == "good" else
                            (lambda i: -(i["pct"] or 0)))
                  for k in ("good", "maybe", "poor", "site", "suspect", "intrinsic", "test", "nodata")}
        first = next((i for i in groups["good"] if i["den"] >= 10 and not any("AmpC" in f for f in i["flags"])
                      and i["key"] != "Tigecycline"), None)

        return {
            "organism": {"key": org["key"], "name": org["name"], "gram": org["gram"], "group": org["group"],
                         "raw": sorted({r.org_raw for r in rows})},
            "n": n, "target": target, "scope_note": scope_note, "groups": groups,
            "first_choice": first["key"] if first else None,
            "only_reserve": bool(groups["good"]) and all(i["aware"] == "R" for i in groups["good"]),
            "markers": _markers(org, agg),
            "notes": list(org["notes"]),
            "by_area": self._split(org_key, site, "area"),
            "by_site": self._split(org_key, area, "site"),
        }

    def _split(self, org_key: str, fixed: str, by: str) -> list[dict]:
        """Số chủng theo khu vực hoặc vị trí (để người dùng thấy dữ liệu nằm ở đâu)."""
        out: dict[str, dict] = {}
        for r in self.rows:
            if r.org["key"] != org_key:
                continue
            if by == "area" and fixed and r.site != fixed:
                continue
            if by == "site" and fixed and r.area != fixed:
                continue
            k, label = (r.area, r.area) if by == "area" else (r.site, r.site_label)
            out.setdefault(k, {"key": k, "label": label, "n": 0})["n"] += r.n
        return sorted(out.values(), key=lambda x: -x["n"])

    # -- kinh nghiệm theo vị trí (chưa có kết quả cấy) -----------------------------------
    def empiric(self, area: str = "", site: str = "", severe: bool = False) -> dict:
        rows = self._rows(area, site)
        n = sum(r.n for r in rows)
        if not n:
            return {"n": 0, "organisms": [], "coverage": [], "combos": [], "matrix": None}
        target = 90 if severe else 80
        site_key = site
        per_org: dict[str, dict] = {}
        for r in rows:
            o = per_org.setdefault(r.org["key"], {"org": r.org, "rows": []})
            o["rows"].append(r)
        org_stats = []
        for key, o in per_org.items():
            agg = self._agg(o["rows"])
            org_stats.append({"key": key, "org": o["org"], "n": sum(r.n for r in o["rows"]), "agg": agg})
        org_stats.sort(key=lambda x: -x["n"])

        def active_s(st, a):
            """Số chủng nhạy được tính (0 nếu đề kháng tự nhiên / số liệu nghi ngờ)."""
            if a in st["org"]["intrinsic"] or self.suspect_reason(st["org"], a):
                return 0
            d = st["agg"].get(a)
            if not d or not d["den"]:
                return 0
            return d["s"] * st["n"] / d["den"] if d["exact"] else d["s"]

        usable = [a for a in self.antibiotics if not _site_block(a, site_key, None) and a != "Gentamicin-Syn"]
        coverage = []
        for a in usable:
            cov = sum(active_s(st, a) for st in org_stats)
            tested = sum(st["n"] for st in org_stats if a in st["agg"])
            if not tested:
                continue
            meta = ABX.get(a, {"vi": a, "aware": ""})
            suspect = bool(self.suspect.get(("*", a)))
            flags = [NOT_MONO[a]] if a in NOT_MONO else []
            skipped = [st["org"]["name"] for st in org_stats if a in st["agg"] and not suspect
                       and a not in st["org"]["intrinsic"] and self.suspect_reason(st["org"], a)]
            if skipped:
                flags.append("Không tính số liệu nghi ngờ ở: " + ", ".join(skipped))
            coverage.append({"key": a, "vi": meta["vi"], "aware": meta["aware"],
                             "aware_label": AWARE_LABEL[meta["aware"]], "pct": round(100 * cov / n, 1),
                             "s": round(cov), "suspect": suspect, "flags": flags})
        coverage.sort(key=lambda c: (-c["pct"], AWARE_RANK.get(c["aware"], 1)))

        # Phối hợp 2 thuốc: độ bao phủ tối thiểu = Σ max(S_a, S_b) theo từng vi khuẩn
        top = [c["key"] for c in coverage if not c["suspect"]][:18]
        best_single = {c["key"]: c["pct"] for c in coverage}
        combos = []
        for i, a in enumerate(top):
            for b in top[i + 1:]:
                if ABX.get(a, {}).get("cls") and ABX.get(a, {}).get("cls") == ABX.get(b, {}).get("cls"):
                    continue
                cov = sum(max(active_s(st, a), active_s(st, b)) for st in org_stats)
                pct = round(100 * cov / n, 1)
                if pct >= max(best_single[a], best_single[b]) + 5:
                    combos.append({"keys": [a, b], "vi": [ABX.get(a, {}).get("vi", a), ABX.get(b, {}).get("vi", b)],
                                   "pct": pct, "reserve": sum(ABX.get(x, {}).get("aware") == "R" for x in (a, b))})
        combos.sort(key=lambda c: (-c["pct"], c["reserve"]))

        # Bảng KSĐ thu gọn: vi khuẩn × kháng sinh
        cols = [a for a in self.antibiotics if any(a in st["agg"] for st in org_stats)]
        matrix = {"cols": [{"key": a, "vi": ABX.get(a, {}).get("vi", a)} for a in cols], "rows": []}
        for st in org_stats:
            cells = []
            for a in cols:
                d = st["agg"].get(a)
                if a in st["org"]["intrinsic"]:
                    cells.append({"v": None, "k": "intrinsic"})
                elif not d:
                    cells.append({"v": None, "k": "none"})
                else:
                    cells.append({"v": d["pct"], "k": "suspect" if self.suspect_reason(st["org"], a) else "ok",
                                  "s": d["s"], "den": d["den"]})
            matrix["rows"].append({"key": st["key"], "name": st["org"]["name"], "n": st["n"], "cells": cells})

        ok = [c for c in coverage if not c["suspect"] and c["pct"] >= target and c["key"] not in NOT_MONO]
        ok.sort(key=lambda c: (AWARE_RANK.get(c["aware"], 1), -c["pct"]))
        return {
            "n": n, "target": target, "best_single": ok[0]["key"] if ok else None,
            "organisms": [{"key": st["key"], "name": st["org"]["name"], "gram": st["org"]["gram"], "n": st["n"],
                           "pct": round(100 * st["n"] / n, 1)} for st in org_stats],
            "coverage": coverage, "combos": combos[:6], "matrix": matrix,
            "gram_split": {g: round(100 * sum(st["n"] for st in org_stats if st["org"]["gram"] == g) / n, 1)
                           for g in ("-", "+")},
        }

    # -- tra ngược theo kháng sinh ----------------------------------------------------
    def for_drug(self, drug: str, area: str = "") -> dict:
        out = []
        by_org: dict[str, list[Row]] = {}
        for r in self._rows(area):
            if drug in r.s:
                by_org.setdefault(r.org["key"], []).append(r)
        for key, rows in by_org.items():
            org = rows[0].org
            d = self._agg(rows)[drug]
            sites = []
            by_site: dict[str, list[Row]] = {}
            for r in rows:
                by_site.setdefault(r.site, []).append(r)
            for sk, srows in by_site.items():
                sd = self._agg(srows)[drug]
                sites.append({"site": sk, "label": srows[0].site_label, "pct": sd["pct"], "den": sd["den"],
                              "blocked": _site_block(drug, sk, org)})
            out.append({"key": key, "name": org["name"], "pct": d["pct"], "s": d["s"], "den": d["den"],
                        "intrinsic": drug in org["intrinsic"], "suspect": self.suspect_reason(org, drug),
                        "sites": sorted(sites, key=lambda x: -x["den"])})
        out.sort(key=lambda x: (x["intrinsic"] or bool(x["suspect"]), -(x["pct"] or 0)))
        meta = ABX.get(drug, {"vi": drug, "cls": "", "aware": ""})
        return {"drug": drug, "vi": meta["vi"], "cls": meta["cls"], "aware_label": AWARE_LABEL[meta["aware"]],
                "organisms": out}


def _site_block(drug: str, site: str, org: dict | None) -> str | None:
    if drug in URINARY_ONLY and site and site != "urine":
        return URINARY_ONLY[drug]
    if drug in NOT_URINARY and site == "urine":
        return NOT_URINARY[drug]
    if drug in NOT_BLOOD and site == "blood":
        return NOT_BLOOD[drug]
    if drug in NOT_LUNG and site == "lung":
        return NOT_LUNG[drug]
    return None


def _markers(org: dict, agg: dict) -> list[dict]:
    """Chỉ dấu đề kháng quan trọng: MRSA, ESBL (gợi ý), kháng carbapenem."""
    out = []

    def r_pct(a):
        d = agg.get(a)
        return None if not d or d["pct"] is None else round(100 - d["pct"], 1)

    if org["key"] == "staphylococcus aureus" and r_pct("Oxacillin") is not None:
        out.append({"label": "MRSA (kháng oxacilin)", "pct": r_pct("Oxacillin")})
    if org.get("esbl") and r_pct("Ceftriaxone") is not None:
        out.append({"label": "Kháng cephalosporin thế hệ 3 (gợi ý ESBL)", "pct": r_pct("Ceftriaxone"),
                    "note": NOTE_ESBL})
    if org["group"] in ("entero", "nonfermenter") and org["key"] != "stenotrophomonas maltophilia":
        carb = [r_pct(a) for a in ("Meropenem", "Imipenem") if r_pct(a) is not None]
        if carb:
            out.append({"label": "Kháng carbapenem", "pct": min(carb)})
    if org["group"] == "enterococcus":
        if r_pct("Vancomycin") is not None:
            out.append({"label": "Kháng vancomycin (VRE)", "pct": r_pct("Vancomycin")})
        if r_pct("Ampicillin") is not None:
            out.append({"label": "Kháng ampicilin", "pct": r_pct("Ampicillin")})
    return out


# ---------------------------------------------------------------------------
# Kho dữ liệu
# ---------------------------------------------------------------------------
class AntibiogramStore:
    """Nạp các bộ KSĐ: kèm theo ứng dụng (app/antibiogram_data) + do người dùng nhập (data/antibiogram)."""

    def __init__(self, user_dir: Path):
        self.user_dir = Path(user_dir)
        self._cache: dict[str, tuple[float, Antibiogram]] = {}

    def files(self) -> dict[str, Path]:
        out = {}
        for d in (BUNDLED_DIR, self.user_dir):
            if d.exists():
                for p in sorted(d.glob("*.json")):
                    out[p.stem] = p
        return out

    def names(self) -> list[str]:
        return sorted(self.files(), reverse=True)

    def get(self, name: str | None = None) -> Antibiogram | None:
        files = self.files()
        if not files:
            return None
        name = name if name in files else self.names()[0]
        p = files[name]
        mtime = p.stat().st_mtime
        hit = self._cache.get(name)
        if hit and hit[0] == mtime:
            return hit[1]
        ab = Antibiogram(json.loads(p.read_text(encoding="utf-8")), name)
        self._cache[name] = (mtime, ab)
        return ab

    def save(self, name: str, data: dict) -> Path:
        if not re.fullmatch(r"[\w.\-]{1,60}", name):
            raise ValueError("Tên bộ dữ liệu chỉ gồm chữ, số, dấu chấm, gạch ngang (VD: 2025-2026)")
        self.user_dir.mkdir(parents=True, exist_ok=True)
        p = self.user_dir / f"{name}.json"
        p.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        return p
