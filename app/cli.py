"""Dòng lệnh: python -m app.cli {sync|index|update|serve|search|stats|ksd-import|ksd}"""

from __future__ import annotations

import argparse
import json
import logging
import sys

from .config import get_settings


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m app.cli", description="Tra cứu thuốc chuyên sâu")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sync", help="Tải/cập nhật PDF từ Google Drive")
    s.add_argument("--force", action="store_true", help="Tải lại toàn bộ")
    i = sub.add_parser("index", help="Lập chỉ mục các PDF trong PDF_DIR")
    i.add_argument("--force", action="store_true", help="Lập chỉ mục lại toàn bộ")
    i.add_argument("--workers", type=int, default=0, help="Số tiến trình song song (0 = tự động)")
    sub.add_parser("update", help="sync + index")
    v = sub.add_parser("serve", help="Chạy web")
    v.add_argument("--host", default="0.0.0.0")
    v.add_argument("--port", type=int, default=8000)
    v.add_argument("--reload", action="store_true")
    q = sub.add_parser("search", help="Tìm thử trên terminal")
    q.add_argument("query", nargs="+")
    q.add_argument("--section")
    sub.add_parser("stats", help="Thống kê chỉ mục")
    k = sub.add_parser("ksd-import", help="Nhập kháng sinh đồ tích luỹ từ PDF (bảng pivot) hoặc CSV")
    k.add_argument("file")
    k.add_argument("--name", required=True, help="Tên bộ dữ liệu, VD: 2025-2026")
    k.add_argument("--title", default="")
    g = sub.add_parser("ksd", help="Gợi ý kháng sinh trên terminal")
    g.add_argument("organism", nargs="*", help="Tên vi khuẩn (bỏ trống = điều trị kinh nghiệm theo vị trí)")
    g.add_argument("--area", default="", help="ICU | non-ICU")
    g.add_argument("--site", default="", help="urine | lung | skin | blood | abdomen (hoặc tên tiếng Việt: \"Nước tiểu\")")
    g.add_argument("--severe", action="store_true")
    g.add_argument("--dataset")
    args = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    st = get_settings()

    if args.cmd in ("sync", "update"):
        from .drive_sync import sync

        print(json.dumps(sync(st, force=getattr(args, "force", False)), ensure_ascii=False))
    if args.cmd in ("index", "update"):
        from .indexer import build_index

        print(json.dumps(build_index(st, force=getattr(args, "force", False), workers=getattr(args, "workers", 0)),
                         ensure_ascii=False))
    if args.cmd == "serve":
        import uvicorn

        uvicorn.run("app.main:app", host=args.host, port=args.port, reload=args.reload)
    if args.cmd == "search":
        import re

        from .search import SearchEngine

        res = SearchEngine(st.db_path).search(" ".join(args.query) + " ", section=args.section, limit=10)
        print(f"{res['total']} kết quả · mục: {res['section_label']} · sửa: {res['corrections']}")
        for r in res["results"]:
            print(f"\n■ {r['title']}  [{r['category']}]  score={r['score']}")
            for h in r["hits"]:
                print(f"   - {h['label']}: " + re.sub(r"</?mark>", "**", h["snippet"])[:300])
    if args.cmd == "stats":
        from .search import SearchEngine

        e = SearchEngine(st.db_path)
        e.refresh()
        print(json.dumps({"drugs": len(e.drugs), "categories": e.categories, "terms": len(e.vocab)}, ensure_ascii=False))
    if args.cmd == "ksd-import":
        from pathlib import Path

        from .antibiogram import AntibiogramStore
        from .antibiogram_import import parse_csv, parse_pdf

        path = Path(args.file)
        data = parse_pdf(path) if path.suffix.lower() == ".pdf" else parse_csv(
            path.read_text(encoding="utf-8-sig"), path.name)
        data["title"] = args.title or f"Kháng sinh đồ {args.name}"
        out = AntibiogramStore(st.data_dir / "antibiogram").save(args.name, data)
        print(f"Đã lưu {len(data['rows'])} dòng, {len(data['antibiotics'])} kháng sinh, "
              f"{sum(r['n'] for r in data['rows'])} chủng → {out}")
        for c in data["checks"]:
            print("  ! " + c)
    if args.cmd == "ksd":
        from .antibiogram import AntibiogramStore, organism_info

        from .textnorm import normalize

        ab = AntibiogramStore(st.data_dir / "antibiogram").get(args.dataset)
        opts = ab.options()

        def pick(value, items, what):
            if not value:
                return ""
            want = normalize(value).strip()
            for it in items:
                if want in (normalize(it["key"]).strip(), normalize(it.get("label", it["key"])).strip()):
                    return it["key"]
            names = ", ".join(f"{it['key']} ({it.get('label', it['key'])})" for it in items)
            raise SystemExit(f"Không có {what} '{value}'. Chọn một trong: {names}")

        args.area = pick(args.area, opts["areas"], "khu vực")
        args.site = pick(args.site, opts["sites"], "vị trí")
        if args.organism:
            r = ab.for_organism(organism_info(" ".join(args.organism))["key"], args.area, args.site, args.severe)
            print(f"{(r['organism'] or {}).get('name')} · {r['n']} chủng · ngưỡng {r.get('target')}% · "
                  f"đầu tay: {r.get('first_choice')}")
            if r.get("scope_note"):
                print("  (" + r["scope_note"] + ")")
            for m in r.get("markers", []):
                print(f"  {m['label']}: {m['pct']}%")
            for k, label in [("good", "Đạt ngưỡng"), ("maybe", "Cân nhắc"), ("poor", "Không khuyến cáo")]:
                print(f"{label}: " + ", ".join(f"{i['vi']} {i['pct']}%" for i in r["groups"].get(k, [])))
        else:
            r = ab.empiric(args.area, args.site, args.severe)
            print(f"{r['n']} chủng · " + ", ".join(f"{o['name']} {o['pct']}%" for o in r["organisms"][:6]))
            print("Bao phủ: " + ", ".join(f"{c['vi']} {c['pct']}%" for c in r["coverage"][:10]))
            print("Phối hợp: " + ", ".join(f"{' + '.join(c['vi'])} ≥{c['pct']}%" for c in r["combos"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
