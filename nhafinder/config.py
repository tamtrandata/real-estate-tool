"""Hằng số dùng chung. Các trọng số do kế hoạch đã duyệt quy định."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
DB_PATH = Path(os.environ.get("NHAFINDER_DB", DATA_DIR / "nhafinder.duckdb"))
CACHE_DIR = Path(os.environ.get("NHAFINDER_CACHE", DATA_DIR / "cache"))
INFRA_CSV = DATA_DIR / "infra_projects.csv"

# Khai báo đúng tên công cụ khi đọc API công khai; không giả làm trình duyệt.
USER_AGENT = "nha-finder-personal/0.1 (personal local research tool; not for redistribution)"
# Mỗi lần đọc cách nhau ít nhất 3 giây (quyết định trong kế hoạch đã duyệt).
MIN_REQUEST_INTERVAL_S = 3.0

BUDGET_TOLERANCE = 0.20
MIN_LISTINGS_PER_SIDE = 10  # tối thiểu tin bán và tin thuê cho một ô chấm điểm

# Trọng số điểm (tổng 100 mỗi trụ sau khi chuẩn hóa về 0-100).
LIQUIDITY_PARTS = {"speed": 20, "cuts": 10, "infra": 20}
RENT_PARTS = {"yield": 30, "demand": 20}
DEFAULT_LIQUIDITY_SHARE = 0.5

ADJ_CHEAP_MAX = 10.0      # cộng tối đa khi giá/m² rẻ hơn trung vị khu
ADJ_CHEAP_FULL_AT = 0.30  # rẻ hơn 30% so với trung vị thì được cộng đủ
ADJ_NO_TITLE = -15.0      # trừ khi chắc chắn không có sổ

INFRA_RADIUS_KM = 5.0
INFRA_HORIZON_YEAR = 2030
DEMAND_RADIUS_KM = 3.0

CATEGORY_TYPE = {1010: "apartment", 1020: "house", 1040: "land"}
TYPE_LABEL = {"apartment": "Chung cư", "house": "Nhà", "land": "Đất"}
