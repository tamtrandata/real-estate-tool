"""Chấm điểm 0-100: 50% thanh khoản tương lai + 50% cho thuê (trọng số chỉnh được).

Đơn vị chấm là xã/phường × loại hình × nhóm diện tích. Mỗi chỉ số được đổi sang phân vị
(0-100) trong cùng loại hình, nên điểm so sánh được giữa các khu của cả nước.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date

import numpy as np
import pandas as pd

from .config import (
    ADJ_CHEAP_FULL_AT, ADJ_CHEAP_MAX, ADJ_NO_TITLE, DEMAND_RADIUS_KM, INFRA_HORIZON_YEAR,
    INFRA_RADIUS_KM, LIQUIDITY_PARTS, MIN_LISTINGS_PER_SIDE, RENT_PARTS,
)

BUCKET_EDGES = {"apartment": [50, 80, 120], "house": [40, 60, 100], "land": [100, 200, 500]}
LEVELS = {  # mức địa lý từ nhỏ đến lớn
    "ward": ["province", "ward"],
    "district": ["province", "old_district"],
    "province": ["province"],
}
LEVEL_LABEL = {"ward": "xã/phường", "district": "quận/huyện cũ", "province": "tỉnh"}
LEVEL_CONFIDENCE = {"ward": "cao", "district": "vừa", "province": "thấp"}
# Mẫu càng mỏng thì điểm trụ càng bị kéo về 50, để ô chỉ có 1-2 tin không nhảy lên đầu bảng.
CONFIDENCE_SHRINK = {"cao": 1.0, "vừa": 0.9, "thấp": 0.75, "rất thấp": 0.5}


def shrink(score: pd.Series, confidence: pd.Series) -> pd.Series:
    return 50 + (score - 50) * confidence.map(CONFIDENCE_SHRINK)
SALE_PPM2_RANGE = (1e6, 1e9)   # VND/m²: ngoài khoảng này coi là nhập sai
RENT_PPM2_RANGE = (2e4, 2e6)   # VND/m²/tháng


def area_bucket(ptype: str, size: float) -> str:
    edges = BUCKET_EDGES[ptype]
    lo = 0
    for e in edges:
        if size < e:
            return f"{lo}–{e} m²" if lo else f"<{e} m²"
        lo = e
    return f">{edges[-1]} m²"


def pctile(s: pd.Series, higher_better: bool = True) -> pd.Series:
    """Phân vị 0-100 trong nhóm; một phần tử duy nhất hoặc thiếu dữ liệu → 50."""
    valid = s.dropna()
    out = pd.Series(50.0, index=s.index)
    if len(valid) > 1:
        r = (valid.rank(method="average") - 1) / (len(valid) - 1) * 100
        out.loc[valid.index] = r if higher_better else 100 - r
    return out


def _xy(lat, lon):
    return np.column_stack([np.asarray(lon) * 111.32 * np.cos(np.radians(16.0)),
                            np.asarray(lat) * 110.57])


RENT_FRESH_DAYS = 30  # tin thuê không bị đánh dấu "đã gỡ" nên chỉ tính tin thấy trong 30 ngày gần nhất


def prepare(listings: pd.DataFrame, today: date) -> pd.DataFrame:
    df = listings.copy()
    df["ppm2"] = df["price"] / df["size"]
    sale = df["kind"] == "sale"
    lo, hi = SALE_PPM2_RANGE
    rlo, rhi = RENT_PPM2_RANGE
    ok = (sale & df["ppm2"].between(lo, hi)) | (~sale & df["ppm2"].between(rlo, rhi))
    fresh = pd.to_datetime(df["last_seen"]) >= pd.Timestamp(today) - pd.Timedelta(days=RENT_FRESH_DAYS)
    df = df[ok & (sale | fresh)].copy()
    df["bucket"] = [area_bucket(p, s) for p, s in zip(df["ptype"], df["size"])]
    # Tới lần cuối thấy tin (không tới hôm nay): số ngày rao không già thêm khi không cập nhật.
    df["dom"] = (pd.to_datetime(df["last_seen"]) - pd.to_datetime(df["orig_list_time"])).dt.total_seconds() / 86400
    df["cut"] = (df["original_price"].notna() & (df["original_price"] > df["price"])).astype(float)
    return df


def cheap_adjustment(vs_median):
    """Cộng tới +10 khi giá/m² rẻ hơn trung vị khu; tỷ lệ thuận, đủ 10 khi rẻ từ 30%."""
    return np.clip(-np.asarray(vs_median, dtype=float) / ADJ_CHEAP_FULL_AT, 0, 1) * ADJ_CHEAP_MAX


def _pool_stats(df: pd.DataFrame, level: str) -> pd.DataFrame:
    keys = LEVELS[level] + ["ptype", "bucket"]
    d = df.dropna(subset=LEVELS[level])
    sale = d[d["kind"] == "sale"].groupby(keys).agg(
        n_sale=("ppm2", "size"), sale_ppm2=("ppm2", "median"),
        dom=("dom", "median"), cut_rate=("cut", "mean"))
    rent = d[d["kind"] == "rent"].groupby(keys).agg(n_rent=("ppm2", "size"), rent_ppm2=("ppm2", "median"))
    st = sale.join(rent, how="left")
    st["n_rent"] = st["n_rent"].fillna(0).astype(int)
    return st.reset_index()


def geo_features(wards: pd.DataFrame, poi: pd.DataFrame, pop: pd.DataFrame, today: date) -> pd.DataFrame:
    """Hạ tầng mới trong 5 km, dân số và nơi tạo nhu cầu thuê trong 3 km quanh tâm mỗi phường."""
    from scipy.spatial import cKDTree

    out = wards[["province", "ward"]].copy()
    pts = _xy(wards["lat"], wards["lon"])
    infra = np.full(len(wards), np.nan)
    drivers = np.full(len(wards), np.nan)
    popsum = np.full(len(wards), np.nan)
    if len(poi):
        new = poi[((poi["origin"] == "manual") & (poi["year_done"] <= INFRA_HORIZON_YEAR))
                  | (poi["status"] == "construction")]
        # Dự án càng xa năm xong càng ít giá trị: hệ số 1/(1 + 0,25 × số năm còn lại); OSM đang xây: 0,7.
        years_left = (new["year_done"].fillna(today.year) - today.year).clip(lower=0).to_numpy(dtype=float)
        weight_new = np.where(new["origin"] == "manual", 1 / (1 + 0.25 * years_left), 0.7)
        infra = np.zeros(len(wards))
        if len(new):
            tree = cKDTree(_xy(new["lat"], new["lon"]))
            for i, idx in enumerate(tree.query_ball_point(pts, INFRA_RADIUS_KM)):
                if idx:
                    d = np.linalg.norm(tree.data[idx] - pts[i], axis=1)
                    infra[i] = float((weight_new[idx] / (1 + d / 2.0)).sum())
        drivers = np.zeros(len(wards))
        weights = {"industrial": 2.0, "university": 2.0, "hospital": 1.0, "station": 1.0}
        for kind, w in weights.items():
            sub = poi[poi["kind"] == kind]
            if len(sub):
                tree = cKDTree(_xy(sub["lat"], sub["lon"]))
                counts = np.array([len(i) for i in tree.query_ball_point(pts, DEMAND_RADIUS_KM)])
                drivers += w * np.minimum(counts, 5)
    if len(pop):
        tree = cKDTree(_xy(pop["lat"], pop["lon"]))
        pv = pop["pop"].to_numpy()
        popsum = np.array([pv[i].sum() if i else 0.0
                           for i in tree.query_ball_point(pts, DEMAND_RADIUS_KM)])
    out["infra_raw"], out["drivers"], out["pop"] = infra, drivers, popsum
    return out


@dataclass
class Scored:
    cells: pd.DataFrame
    listings: pd.DataFrame


def compute(listings: pd.DataFrame, poi: pd.DataFrame, pop: pd.DataFrame, today: date | None = None) -> Scored:
    today = today or date.today()
    df = prepare(listings, today)
    sale = df[(df["kind"] == "sale") & df["active"]]
    cells = sale.groupby(["province", "ward", "ptype", "bucket"]).agg(
        old_district=("old_district", "first")).reset_index()

    # Chọn mức địa lý nhỏ nhất đủ MIN tin bán và tin thuê (đất chỉ cần tin bán).
    for level in LEVELS:
        st = _pool_stats(df, level)
        keys = LEVELS[level] + ["ptype", "bucket"]
        st = st.rename(columns={c: f"{level}__{c}" for c in st.columns if c not in keys})
        cells = cells.merge(st, on=keys, how="left")
    need_rent = np.where(cells["ptype"] == "land", 0, MIN_LISTINGS_PER_SIDE)
    ok = {lv: ((cells[f"{lv}__n_sale"] >= MIN_LISTINGS_PER_SIDE)
               & (cells[f"{lv}__n_rent"].fillna(0) >= need_rent)).to_numpy() for lv in LEVELS}
    order = list(LEVELS)
    cells["enough"] = np.any([ok[lv] for lv in order], axis=0)
    # Không mức nào đủ: dùng tỉnh và báo mẫu mỏng.
    cells["level"] = np.select([ok[lv] for lv in order], order, default="province")
    for m in ["n_sale", "n_rent", "sale_ppm2", "rent_ppm2", "dom", "cut_rate"]:
        cells[m] = np.select([cells["level"] == lv for lv in order],
                             [cells[f"{lv}__{m}"] for lv in order], default=np.nan)
    cells = cells.drop(columns=[c for c in cells.columns if "__" in c])
    cells["yield_gross"] = cells["rent_ppm2"] * 12 / cells["sale_ppm2"]

    wards = df.groupby(["province", "ward"]).agg(lat=("lat", "mean"), lon=("lon", "mean")).reset_index()
    cells = cells.merge(geo_features(wards, poi, pop, today), on=["province", "ward"], how="left")
    rent_count = (df[df["kind"] == "rent"].groupby(["province", "ward", "ptype"]).size()
                  .rename("ward_rent_count").reset_index())
    cells = cells.merge(rent_count, on=["province", "ward", "ptype"], how="left")
    cells["ward_rent_count"] = cells["ward_rent_count"].fillna(0)

    g = cells.groupby("ptype", group_keys=False)
    cells["p_speed"] = g["dom"].apply(lambda s: pctile(s, False))
    cells["p_cuts"] = g["cut_rate"].apply(lambda s: pctile(s, False))
    cells["p_infra"] = g["infra_raw"].apply(pctile)
    cells["p_yield"] = g["yield_gross"].apply(pctile)
    p_pop = g["pop"].apply(pctile)
    p_drv = g["drivers"].apply(pctile)
    p_rc = g["ward_rent_count"].apply(pctile)
    cells["p_demand"] = 0.4 * p_pop + 0.4 * p_drv + 0.2 * p_rc

    lp = LIQUIDITY_PARTS
    cells["liquidity"] = (lp["speed"] * cells["p_speed"] + lp["cuts"] * cells["p_cuts"]
                          + lp["infra"] * cells["p_infra"]) / sum(lp.values())
    rp = RENT_PARTS
    rent_score = (rp["yield"] * cells["p_yield"] + rp["demand"] * cells["p_demand"]) / sum(rp.values())
    # Đất: không có lợi suất thật → phần cho thuê chỉ theo nhu cầu thuê, ghi 'ước lượng'.
    cells["rent_estimate"] = cells["ptype"] == "land"
    cells["rental"] = np.where(cells["rent_estimate"], cells["p_demand"], rent_score)
    cells["confidence"] = [LEVEL_CONFIDENCE[lv] if ok else "rất thấp"
                           for lv, ok in zip(cells["level"], cells["enough"])]
    cells["liquidity"] = shrink(cells["liquidity"], cells["confidence"])
    cells["rental"] = shrink(cells["rental"], cells["confidence"])
    cells["why"] = cells.apply(_why, axis=1)

    L = sale.merge(
        cells[["province", "ward", "ptype", "bucket", "liquidity", "rental", "confidence",
               "sale_ppm2", "level", "why", "rent_estimate"]],
        on=["province", "ward", "ptype", "bucket"], how="left")
    L["vs_median"] = L["ppm2"] / L["sale_ppm2"] - 1
    L["adj_cheap"] = cheap_adjustment(L["vs_median"])
    L["adj_legal"] = np.where(L["legal"] == "no", ADJ_NO_TITLE, 0.0)
    return Scored(cells=cells, listings=L)


def _why(r) -> str:
    parts = []
    comp = {
        "speed": (r["p_speed"], f"bán nhanh (tin rao trung vị {r['dom']:.0f} ngày)",
                  f"bán chậm (tin rao trung vị {r['dom']:.0f} ngày)"),
        "cuts": (r["p_cuts"], f"ít hạ giá ({r['cut_rate']:.0%} tin)", f"hạ giá nhiều ({r['cut_rate']:.0%} tin)"),
        "infra": (r["p_infra"], "có hạ tầng mới gần", "ít hạ tầng mới gần"),
    }
    if not r["rent_estimate"]:
        y = r["yield_gross"]
        ytxt = f"{y:.1%}/năm" if pd.notna(y) else "chưa rõ"
        comp["yield"] = (r["p_yield"], f"lợi suất thuê gộp cao ({ytxt})", f"lợi suất thuê gộp thấp ({ytxt})")
    comp["demand"] = (r["p_demand"], "nhu cầu thuê mạnh", "nhu cầu thuê yếu")
    ranked = sorted(comp.values(), key=lambda t: t[0], reverse=True)
    strong = [hi for p, hi, _ in ranked[:2] if p >= 50]
    weak = [lo for p, _, lo in ranked[-1:] if p < 50]
    if strong:
        parts.append("Mạnh: " + ", ".join(strong))
    if weak:
        parts.append("Yếu: " + ", ".join(weak))
    if not parts:
        parts.append("Mức trung bình ở mọi chỉ số")
    note = ""
    if not r["enough"] or r["level"] != "ward":
        note = (f" Số liệu lấy ở cấp {LEVEL_LABEL[r['level']]} "
                f"({int(r['n_sale'])} tin bán, {int(r['n_rent'])} tin thuê)"
                + ("; mẫu mỏng." if not r["enough"] else "."))
    if r["rent_estimate"]:
        note += " Cho thuê là ước lượng (chỉ theo nhu cầu)."
    return ". ".join(parts) + "." + note


def weighted(df: pd.DataFrame, liquidity_share: float) -> pd.Series:
    """Điểm tổng theo tỷ lệ thanh khoản/cho thuê; gọi lại mỗi lần kéo thanh trượt."""
    return liquidity_share * df["liquidity"] + (1 - liquidity_share) * df["rental"]


def listing_score(L: pd.DataFrame, liquidity_share: float) -> pd.Series:
    return (weighted(L, liquidity_share) + L["adj_cheap"] + L["adj_legal"]).clip(0, 100)
