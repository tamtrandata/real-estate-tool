"""Đổi (tỉnh, tên xã/phường) của tin rao sang mã đơn vị hành chính cấp xã.

Danh mục lấy từ dịch vụ danh mục hành chính của Cục Thống kê (danhmuchanhchinh.nso.gov.vn),
theo mã của Quyết định 19/2025/QĐ-TTg, chụp ngày 17/12/2026. Địa giới đổi thì phải đổi cả
tệp và VERSION, để mã của hai bản danh mục không bị so với nhau.
"""
from __future__ import annotations

import csv
import unicodedata
from functools import lru_cache

from .config import DATA_DIR
from .normalize import _key, normalize_province

VERSION = "QĐ 19/2025/QĐ-TTg, danh mục Cục Thống kê ngày 17/12/2026"
CSV_PATH = DATA_DIR / "wards_nso.csv"


def _exact(name: str) -> str:
    return " ".join(unicodedata.normalize("NFC", name).lower().split())


@lru_cache(maxsize=1)
def _index():
    exact: dict[tuple[str, str], str] = {}
    loose: dict[tuple[str, str], set[str]] = {}
    with open(CSV_PATH, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            province = normalize_province(row["ten_tinh"])
            exact[province, _exact(row["ten_xa"])] = row["ma_xa"]
            loose.setdefault((province, _key(row["ten_xa"])), set()).add(row["ma_xa"])
    return exact, loose


@lru_cache(maxsize=8192)
def ward_code(province: str | None, ward: str | None) -> str | None:
    if not province or not ward:
        return None
    exact, loose = _index()
    code = exact.get((province, _exact(ward)))
    if code:
        return code
    # Tin rao viết dấu không thống nhất (Hoà/Hòa). Bỏ dấu chỉ an toàn khi trong tỉnh
    # đó chỉ có một xã/phường ra cùng chuỗi: «Xã Tân An» và «Xã Tân Ân» là hai nơi.
    candidates = loose.get((province, _key(ward)), set())
    return next(iter(candidates)) if len(candidates) == 1 else None
