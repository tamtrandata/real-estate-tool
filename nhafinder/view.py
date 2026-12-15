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
    n = listings_in_band.groupby(key).agg(n_in_band=("price", "size")).reset_index()
    out = scored.cells.merge(n, on=key)
    out["score"] = weighted(out, liquidity_share)
    return out.sort_values("score", ascending=False)


# --- Chọn trên một màn hình: các hàm thuần để trang và kiểm thử dùng chung ---

STYLE_DEFAULT = {"kieu": "ve_tinh", "nen": "sang"}  # mặc định chốt khi duyệt kế hoạch
STYLE_VALUES = {"kieu": ("duong_xa", "ve_tinh"), "nen": ("sang", "toi")}
STYLE_LABEL = {"duong_xa": "Đường xá", "ve_tinh": "Vệ tinh", "sang": "☀ Sáng", "toi": "☾ Tối"}

ESRI = "https://server.arcgisonline.com/ArcGIS/rest/services/%s/MapServer/tile/{z}/{y}/{x}"
# Dòng ghi nguồn lấy từ copyrightText của chính từng dịch vụ ô của Esri.
ATTR_IMAGERY = "Tiles © Esri — Source: Esri, Vantor, Earthstar Geographics, and the GIS User Community"
ATTR_STREET = ("Tiles © Esri — Sources: Esri, HERE, Garmin, USGS, Intermap, INCREMENT P, NRCan, Esri Japan, METI, "
               "Esri China (Hong Kong), Esri Korea, Esri (Thailand), NGCC, © OpenStreetMap contributors, and the GIS User Community")
ATTR_DARK = "Tiles © Esri — Esri, HERE, Garmin, © OpenStreetMap contributors, and the GIS user community"


def parse_style(params) -> dict:
    """Đọc kiểu bản đồ từ query params; giá trị lạ hoặc thiếu thì dùng mặc định."""
    out = dict(STYLE_DEFAULT)
    for k, allowed in STYLE_VALUES.items():
        if params.get(k) in allowed:
            out[k] = params.get(k)
    return out


def basemap(kieu: str, nen: str) -> dict:
    """Lớp nền Leaflet: `tiles` là lớp gốc, `labels` là lớp tên địa danh phủ lên.
    Vệ tinh không có bản sáng/tối nên bỏ qua `nen`. Nền đường xá dùng ảnh ô của Esri vì ảnh ô CARTO
    (rastertiles/*, dark_all) nay trả ảnh chữ «API KEY REQUIRED»; `native_zoom` là mức phóng cuối có ảnh thật."""
    if kieu == "ve_tinh":
        return {"tiles": ESRI % "World_Imagery", "labels": ESRI % "Reference/World_Boundaries_and_Places",
                "attr": ATTR_IMAGERY + "; labels: Esri, HERE, Garmin, © OpenStreetMap contributors", "native_zoom": 19}
    if nen == "toi":
        return {"tiles": ESRI % "Canvas/World_Dark_Gray_Base", "labels": ESRI % "Canvas/World_Dark_Gray_Reference",
                "attr": ATTR_DARK, "native_zoom": 16}
    return {"tiles": ESRI % "World_Street_Map", "labels": None, "attr": ATTR_STREET, "native_zoom": 19}


def narrow(ranked: pd.DataFrame, ward: tuple[str, str] | None, cell: tuple[str, str] | None) -> pd.DataFrame:
    """Tin của xã/phường (tỉnh, xã) đã chọn, thu hẹp thêm theo (loại, nhóm diện tích) nếu có."""
    out = ranked
    if ward is not None:
        out = out[(out["province"] == ward[0]) & (out["ward"] == ward[1])]
        if cell is not None:
            out = out[(out["ptype"] == cell[0]) & (out["bucket"] == cell[1])]
    return out


def nearest_listing(pts: pd.DataFrame, lat: float, lon: float, max_km: float = 1.0):
    """Tin gần điểm nhấn nhất (cùng tọa độ thì tin điểm cao nhất vì `pts` đã xếp theo điểm); None nếu xa quá max_km."""
    if pts.empty:
        return None
    d = haversine_km(lat, lon, pts["lat"].to_numpy(), pts["lon"].to_numpy())
    i = int(np.argmin(d))  # argmin lấy dòng đầu khi bằng nhau
    return pts.iloc[i] if d[i] <= max_km else None


def score_color(score: float) -> str:
    """Xanh = điểm cao, đỏ = điểm thấp (cùng màu cũ của bản đồ)."""
    s = min(max(float(score), 0.0), 100.0)
    return "#%02x%02x3c" % (int(255 * (1 - s / 100)), int(255 * s / 100))
