"""Lọc và xếp hạng kết quả đã chấm điểm; phần thuần để trang Streamlit gọi và kiểm thử được."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .config import BUDGET_TOLERANCE
from .score import Scored, listing_score, weighted


def haversine_km(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371.0088 * np.arcsin(np.sqrt(a))


def filter_listings(L: pd.DataFrame, budget: int, tolerance: float = BUDGET_TOLERANCE,
                    ptypes=None, provinces=None, origin: tuple[float, float] | None = None,
                    max_km: float | None = None) -> pd.DataFrame:
    lo, hi = budget * (1 - tolerance), budget * (1 + tolerance)
    out = L[L["price"].between(lo, hi)]
    if ptypes:
        out = out[out["ptype"].isin(ptypes)]
    if provinces:
        out = out[out["province"].isin(provinces)]
    if origin is not None and max_km is not None:
        d = haversine_km(origin[0], origin[1], out["lat"], out["lon"])
        out = out[d <= max_km].assign(km=d[d <= max_km])
    return out


def rank_listings(L: pd.DataFrame, liquidity_share: float) -> pd.DataFrame:
    out = L.copy()
    out["score"] = listing_score(out, liquidity_share)
    return out.sort_values("score", ascending=False)


def rank_cells(scored: Scored, listings_in_band: pd.DataFrame, liquidity_share: float) -> pd.DataFrame:
    """Chỉ giữ ô có ít nhất một tin trong khoảng giá đang lọc."""
    key = ["province", "ward", "ptype", "bucket"]
    n = listings_in_band.groupby(key).agg(n_in_band=("price", "size"),
                                          median_price=("price", "median")).reset_index()
    out = scored.cells.merge(n, on=key)
    out["score"] = weighted(out, liquidity_share)
    return out.sort_values("score", ascending=False)
