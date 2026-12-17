from __future__ import annotations

import argparse
import subprocess
import sys

from .publication import writer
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
    d = sub.add_parser("update-projects", help="Tìm dự án hạ tầng mới của một tỉnh bằng DeepSeek (tốn tiền API)")
    d.add_argument("--province", required=True, help='Tên một trong 34 tỉnh/thành, ví dụ "Đồng Nai"')
    d.add_argument("--cap", type=float, default=0.50, help="Trần chi tiêu của lượt, USD")
    sub.add_parser("app", help="Mở trang web cục bộ")
    args = p.parse_args(argv)

    if args.cmd == "update":
        from .config import DB_PATH
        with writer(DB_PATH) as con:
            run_update(con, args.budget, args.tolerance, args.rent_pages)
    elif args.cmd == "update-geo":
        from .config import DB_PATH
        from .geo import update_geo
        with writer(DB_PATH) as con:
            update_geo(con, refresh=args.refresh)
    elif args.cmd == "update-projects":
        from .config import DB_PATH
        from .projects.deepseek import ApiError, CapReached
        from .projects.run import update_province
        try:
            with writer(DB_PATH) as con:
                update_province(con, args.province, args.cap)
        except (ApiError, CapReached, ValueError) as exc:
            sys.exit(f"{exc} Dữ liệu trước vẫn được giữ.")
    elif args.cmd == "app":
        sys.exit(subprocess.call([sys.executable, "-m", "uvicorn", "nhafinder.web:app",
                                  "--host", "127.0.0.1", "--port", "8501"]))
