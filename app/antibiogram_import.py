"""Nhập kháng sinh đồ tích luỹ từ PDF (bảng Pivot xuất từ Excel) hoặc CSV.

Bố cục PDF được hỗ trợ (như file "số liệu kháng sinh đồ 2024-2025"):

- Hàng tiêu đề: "Row Labels", "Sum of Số chủng phân lập", rồi tên kháng sinh xoay dọc,
  dạng ``[Ampicillin]``. Bảng có thể bị chia sang nhiều trang theo chiều ngang.
- Cột nhãn: khu vực (ICU / non-ICU, in đậm) → vị trí lấy mẫu (in đậm) → vi khuẩn
  (chữ thường, có thể xuống dòng "Staphylococc / us aureus").
- Mỗi ô là **số chủng nhạy cảm**; ô trống nghĩa là không có dữ liệu.

Kết quả là một dict JSON::

    {"name", "source", "antibiotics": [...],
     "rows": [{"area", "site", "organism", "n", "s": {kháng sinh: số chủng nhạy},
               "t": {kháng sinh: số chủng được làm KSĐ} (tuỳ chọn)}],
     "checks": [...]}   # cảnh báo khi tổng nhóm không khớp
"""

from __future__ import annotations

import csv
import io
import re
from pathlib import Path

AREA_LABELS = {"icu": "ICU", "non-icu": "non-ICU", "grand total": None}
TOTAL_HEADER = re.compile(r"^sum of|s[ốo]\s*ch[ủu]ng|ph[âa]n l[ậa]p", re.I)


def _clean_abx(name: str) -> str:
    return re.sub(r"\s+", " ", name.strip().strip("[]")).strip()


def parse_pdf(path: Path) -> dict:
    import pymupdf

    rows: dict[tuple, dict] = {}
    order: list[tuple] = []
    totals: dict[tuple, int] = {}
    antibiotics: list[str] = []
    area = site = None

    with pymupdf.open(path) as doc:
        for page in doc:
            d = page.get_text("dict")
            cols: list[tuple[float, str]] = []      # (mép phải tiêu đề, tên cột)
            labels = []                              # (y0, y1, text, bold)
            header_bottom = 0.0
            for b in d["blocks"]:
                for line in b.get("lines", []):
                    text = "".join(s["text"] for s in line["spans"])
                    if not text.strip():
                        continue
                    x0, y0, x1, y1 = line["bbox"]
                    if abs(line["dir"][1]) > 0.9:    # chữ xoay dọc = tiêu đề cột
                        name = "n" if TOTAL_HEADER.search(text) else _clean_abx(text)
                        cols.append((x1, name))
                        header_bottom = max(header_bottom, y1)
                    elif x0 < 90 and text.strip() != "Row Labels" and not re.fullmatch(r"[\d\s]+", text):
                        bold = bool(line["spans"][0]["flags"] & 16) or "Bold" in line["spans"][0]["font"]
                        labels.append((y0, y1, text, bold))
            if not cols:
                continue
            cols.sort()
            for _, name in cols:
                if name != "n" and name not in antibiotics:
                    antibiotics.append(name)

            # số liệu: từ đơn chỉ gồm chữ số, nằm bên phải cột nhãn
            nums = []
            for w in page.get_text("words"):
                x0, y0, x1, y1, t = w[:5]
                if x0 >= 86 and y0 > header_bottom and re.fullmatch(r"\d+", t):
                    nums.append(((y0 + y1) / 2, x1, int(t)))

            # gom nhãn thành các dòng logic
            labels.sort()
            logical = []   # [kind, text, [(y0,y1)...]]
            for y0, y1, text, bold in labels:
                t = text.strip()
                if bold:
                    kind = "area" if t.lower() in AREA_LABELS else "site"
                    logical.append([kind, t, [(y0, y1)]])
                elif logical and logical[-1][0] == "org" and t[:1].islower():
                    # phần tên bị xuống dòng: "Staphylococc" + "us aureus", "Acinetobacter " + "baumanii"
                    logical[-1][1] += text
                    logical[-1][2].append((y0, y1))
                else:
                    logical.append(["org", text.lstrip(), [(y0, y1)]])

            # gán số liệu cho dòng có toạ độ y gần nhất
            line_index = []
            for i, (_, _, spans) in enumerate(logical):
                for y0, y1 in spans:
                    line_index.append(((y0 + y1) / 2, i))
            # số căn phải lệch một khoảng cố định so với mép phải tiêu đề xoay: ước lượng theo trang
            edges = [c[0] for c in cols]
            spacing = min((b - a for a, b in zip(edges, edges[1:]) if b - a > 1), default=20.0)

            def err(off):
                return sum(min(abs(x1 - e - off) for e in edges) for _, x1, _ in nums)

            offset = min((o / 2 for o in range(-20, 21)), key=err) if nums else 0.0
            values: dict[int, dict[str, int]] = {}
            for yc, x1, v in nums:
                cand = min(line_index, key=lambda t: abs(t[0] - yc), default=None)
                if cand is None or abs(cand[0] - yc) > 5:
                    continue
                col = min(cols, key=lambda c: abs(x1 - c[0] - offset))
                if abs(x1 - col[0] - offset) > spacing / 2:
                    continue
                values.setdefault(cand[1], {})[col[1]] = v

            for i, (kind, text, _) in enumerate(logical):
                text = re.sub(r"\s+", " ", text).strip()
                vals = values.get(i, {})
                if kind == "area":
                    area = AREA_LABELS.get(text.lower(), text)
                    if area is None:
                        break
                    site = None
                    if "n" in vals:
                        totals[(area,)] = vals["n"]
                    continue
                if kind == "site":
                    site = text
                    if "n" in vals:
                        totals[(area, site)] = vals["n"]
                    continue
                key = (area, site, text)
                if key not in rows:
                    rows[key] = {"area": area, "site": site, "organism": text, "n": 0, "s": {}}
                    order.append(key)
                r = rows[key]
                if "n" in vals:
                    r["n"] = vals["n"]
                r["s"].update({k: v for k, v in vals.items() if k != "n"})

    data = {"source": Path(path).name, "antibiotics": antibiotics, "rows": [rows[k] for k in order]}
    data["checks"] = _check_totals(data["rows"], totals)
    return data


def _check_totals(rows: list[dict], totals: dict) -> list[str]:
    msgs = []
    sums: dict[tuple, int] = {}
    for r in rows:
        sums[(r["area"],)] = sums.get((r["area"],), 0) + r["n"]
        sums[(r["area"], r["site"])] = sums.get((r["area"], r["site"]), 0) + r["n"]
    for k, v in totals.items():
        if sums.get(k, 0) != v:
            msgs.append(f"Tổng số chủng của {' / '.join(x or '?' for x in k)} là {v} nhưng cộng các dòng được "
                        f"{sums.get(k, 0)}")
    for r in rows:
        if not r["n"]:
            msgs.append(f"Không đọc được số chủng của {r['organism']} ({r['area']}, {r['site']})")
        bad = [a for a, v in r["s"].items() if v > r["n"]]
        if bad:
            msgs.append(f"{r['organism']} ({r['area']}, {r['site']}): số nhạy > số chủng ở {', '.join(bad)}")
    return msgs


def parse_csv(text: str, name: str = "csv") -> dict:
    """CSV: cột area, site, organism, n rồi mỗi kháng sinh một cột (số chủng nhạy).

    Có thể thêm cột ``<kháng sinh>|tested`` (số chủng được làm kháng sinh đồ) để tính
    tỷ lệ chính xác hơn. Ô trống = không có dữ liệu.
    """
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    fields = [f for f in (reader.fieldnames or []) if f]
    need = {"area", "site", "organism", "n"}
    lower = {f.lower().strip(): f for f in fields}
    if not need <= set(lower):
        raise ValueError("CSV cần các cột: area, site, organism, n")
    abx_cols = [f for f in fields if f.lower().strip() not in need]
    antibiotics = []
    for f in abx_cols:
        a = _clean_abx(f.split("|")[0])
        if a not in antibiotics:
            antibiotics.append(a)
    rows = []
    for rec in reader:
        org = (rec.get(lower["organism"]) or "").strip()
        if not org:
            continue
        r = {"area": (rec.get(lower["area"]) or "").strip() or None,
             "site": (rec.get(lower["site"]) or "").strip() or None,
             "organism": org, "n": int(float(rec.get(lower["n"]) or 0)), "s": {}}
        for f in abx_cols:
            v = (rec.get(f) or "").strip()
            if not v:
                continue
            a = _clean_abx(f.split("|")[0])
            if "|" in f and f.split("|")[1].strip().lower().startswith("test"):
                r.setdefault("t", {})[a] = int(float(v))
            else:
                r["s"][a] = int(float(v))
        rows.append(r)
    return {"source": name, "antibiotics": antibiotics, "rows": rows, "checks": _check_totals(rows, {})}


def to_csv(data: dict) -> str:
    buf = io.StringIO()
    abx = data["antibiotics"]
    has_t = any(r.get("t") for r in data["rows"])
    head = ["area", "site", "organism", "n", *abx]
    if has_t:
        head += [f"{a}|tested" for a in abx]
    w = csv.writer(buf)
    w.writerow(head)
    for r in data["rows"]:
        row = [r["area"] or "", r["site"] or "", r["organism"], r["n"], *[r["s"].get(a, "") for a in abx]]
        if has_t:
            row += [r.get("t", {}).get(a, "") for a in abx]
        w.writerow(row)
    return "﻿" + buf.getvalue()
