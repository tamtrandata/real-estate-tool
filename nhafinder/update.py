"""Lệnh cập nhật dữ liệu: chỉ chạy khi người dùng gọi (dòng lệnh hoặc nút trong trang)."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Callable

from . import db
from .chotot import ChototClient
from .config import BUDGET_TOLERANCE, CATEGORY_TYPE, TYPE_LABEL
from .normalize import normalize_chotot
from .score import RENT_FRESH_DAYS

SALE_CATEGORIES = [1010, 1020, 1040]
RENT_CATEGORIES = [1010, 1020]  # đất ít khi cho thuê; phần thuê của đất dùng tín hiệu nhu cầu


def budget_band(budget: int, tolerance: float = BUDGET_TOLERANCE) -> tuple[int, int]:
    return round(budget * (1 - tolerance)), round(budget * (1 + tolerance))


def run_update(con, budget: int, tolerance: float = BUDGET_TOLERANCE, rent_pages: int = 3, min_region_sales: int = 3,
               client: ChototClient | None = None, today: date | None = None,
               log: Callable[[str], None] = print) -> list[tuple]:
    """Đọc tin bán và tin thuê, rồi in số tin theo tỉnh và loại.

    Khi gọi qua bộ công bố, lượt lỗi không thay đổi dữ liệu đã công bố.
    """
    client = client or ChototClient()
    today = today or date.today()
    lo, hi = budget_band(budget, tolerance)
    regions: dict[int, str] = {}
    region_sales: dict[int, int] = {}
    complete_sales = True

    for cg in SALE_CATEGORIES:
        rows, seen = [], []
        log(f"Đọc tin bán {TYPE_LABEL[CATEGORY_TYPE[cg]]} giá {lo:,}–{hi:,} ...")
        for ads in client.pages({"cg": cg, "st": "s", "price": f"{lo}-{hi}"}):
            for raw in ads:
                row = normalize_chotot(raw, "sale")
                if row:
                    seen.append(row)
                elif raw.get("list_id"):
                    seen.append({"listing_id": int(raw["list_id"]), "price": raw.get("price")})
                if row and lo <= row["price"] <= hi:
                    rows.append(row)
                    if raw.get("region_v2"):
                        regions[raw["region_v2"]] = row["province"]
                        region_sales[raw["region_v2"]] = region_sales.get(raw["region_v2"], 0) + 1
        if getattr(client, 'last_error', None):
            raise RuntimeError(client.last_error)
        db.upsert_listings(con, rows, today)
        # Lượt không trả tin nào không chứng minh đã đọc hết, giống quy tắc đánh dấu tin không thấy.
        db.record_scan(con, today, CATEGORY_TYPE[cg], lo, hi, bool(client.last_complete and rows), seen)
        if client.last_complete and rows:
            gone = db.mark_gone(con, "chotot", CATEGORY_TYPE[cg], lo, hi, today)
            log(f"  {len(rows)} tin; {gone} tin không thấy trong lượt quét")
        elif client.last_complete:
            log('  0 tin')
        else:
            complete_sales = False
            log(f"  {len(rows)} tin (chưa đọc hết, phạm vi có thể thiếu)")

    # Vùng nhỏ hơn ngưỡng bị bỏ để giữ số lần đọc hợp lý; ô của chúng lấy tin thuê của tỉnh.
    for region_id, province in sorted(regions.items()):
        if region_sales[region_id] < min_region_sales:
            continue
        for cg in RENT_CATEGORIES:
            rows = []
            for ads in client.pages({"cg": cg, "st": "u", "region_v2": region_id}, max_pages=rent_pages):
                rows += [r for r in (normalize_chotot(a, "rent") for a in ads) if r]
            if getattr(client, 'last_error', None):
                raise RuntimeError(client.last_error)
            db.upsert_listings(con, rows, today)
            log(f"Tin thuê {province} / {TYPE_LABEL[CATEGORY_TYPE[cg]]}: {len(rows)}")

    con.execute("INSERT INTO update_log VALUES (now(), ?, ?, ?)",
                [f"budget={budget};complete_sales={int(complete_sales)}", lo if complete_sales else None,
                 hi if complete_sales else None])
    summary = db.counts_by_province_type(con, today - timedelta(days=RENT_FRESH_DAYS))
    log("Số tin đang rao theo tỉnh, loại, hình thức:")
    for province, ptype, kind, n in summary:
        log(f"  {province:<18} {TYPE_LABEL[ptype]:<9} {'bán' if kind == 'sale' else 'thuê':<5} {n}")
    return summary
