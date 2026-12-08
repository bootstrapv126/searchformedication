"""Dòng lệnh: python -m app.cli {sync|index|update|serve|search|stats}"""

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
    return 0


if __name__ == "__main__":
    sys.exit(main())
