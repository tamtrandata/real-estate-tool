from __future__ import annotations

import argparse
import subprocess
import sys

from . import db
from .config import ROOT
from .update import run_update


def main(argv=None) -> None:
    p = argparse.ArgumentParser(prog="nhafinder")
    sub = p.add_subparsers(dest="cmd", required=True)
    u = sub.add_parser("update", help="Đọc tin rao mới (chỉ chạy khi bạn gọi)")
    u.add_argument("--budget", type=int, default=1_000_000_000, help="Ngân sách VND")
    u.add_argument("--tolerance", type=float, default=0.20)
    u.add_argument("--rent-pages", type=int, default=3, help="Số trang tin thuê (50 tin/trang) mỗi vùng và loại")
    g = sub.add_parser("update-geo", help="Nạp OpenStreetMap, dự án hạ tầng, mật độ dân WorldPop")
    g.add_argument("--refresh", action="store_true", help="Tải lại tệp OSM/WorldPop")
    sub.add_parser("app", help="Mở trang Streamlit")
    args = p.parse_args(argv)

    if args.cmd == "update":
        con = db.connect()
        run_update(con, args.budget, args.tolerance, args.rent_pages)
    elif args.cmd == "update-geo":
        from .geo import update_geo
        update_geo(db.connect(), refresh=args.refresh)
    elif args.cmd == "app":
        sys.exit(subprocess.call([sys.executable, "-m", "streamlit", "run", str(ROOT / "nhafinder" / "app.py"),
                                "--server.address=localhost"]))
