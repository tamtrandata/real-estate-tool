"""Trang Streamlit: nhập ngân sách, xem xếp hạng khu vực, từng tin và bản đồ."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd
import pydeck as pdk
import streamlit as st

from nhafinder import db
from nhafinder.config import DB_PATH, TYPE_LABEL
from nhafinder.normalize import LEGAL_LABEL, PROVINCES_34
from nhafinder.score import compute
from nhafinder.update import run_update
from nhafinder.view import filter_listings, rank_cells, rank_listings

st.set_page_config(page_title="Tìm nơi mua theo ngân sách", layout="wide")


@st.cache_data(show_spinner="Đang chấm điểm ...")
def load_scored(db_stamp: float):
    if not DB_PATH.exists():
        return None
    con = db.connect(DB_PATH, read_only=True)
    try:
        listings = con.execute("SELECT * FROM listings").df()
        poi = con.execute("SELECT * FROM poi").df()
        pop = con.execute("SELECT * FROM population").df()
        last = con.execute("SELECT max(run_at) FROM update_log").fetchone()[0]
        bands = con.execute("SELECT band_lo, band_hi FROM update_log WHERE band_lo IS NOT NULL").fetchall()
    finally:
        con.close()
    if listings.empty:
        return None
    return compute(listings, poi, pop), last, bands


def db_stamp() -> float:
    return DB_PATH.stat().st_mtime if DB_PATH.exists() else 0.0


def listing_view(df: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({
        "Điểm": df["score"].round(1),
        "Thanh khoản": df["liquidity"].round(1),
        "Cho thuê": df["rental"].round(1),
        "Độ tin cậy": df["confidence"],
        "Giá (VND)": df["price"],
        "Diện tích (m²)": df["size"],
        "Giá/m² so với trung vị khu": df["vs_median"].map(lambda v: f"{v:+.0%}"),
        "Sổ": df["legal"].map(LEGAL_LABEL),
        "Loại": df["ptype"].map(TYPE_LABEL),
        "Tỉnh": df["province"], "Xã/phường": df["ward"],
        "Tin gốc": df["url"],
        "Vì sao": df["why"],
    })


LISTING_COLUMNS = {"Tin gốc": st.column_config.LinkColumn("Tin gốc", display_text="Mở tin"),
                   "Giá (VND)": st.column_config.NumberColumn(format="%d")}


def fmt_money(v: float) -> str:
    return f"{v / 1e9:.2f} tỷ" if v >= 1e9 else f"{v / 1e6:,.0f} triệu"


with st.sidebar:
    st.header("Ngân sách")
    budget = st.number_input("Ngân sách (VND)", min_value=100_000_000, max_value=100_000_000_000,
                             value=1_000_000_000, step=50_000_000, key="budget")
    tol = st.slider("Chênh lệch cho phép (±%)", 0, 40, 20, key="tol") / 100
    st.caption(f"Khoảng giá: {fmt_money(budget * (1 - tol))} – {fmt_money(budget * (1 + tol))}")
    ptypes = st.multiselect("Loại hình", list(TYPE_LABEL), format_func=TYPE_LABEL.get,
                            default=list(TYPE_LABEL), key="ptypes")
    provinces = st.multiselect("Tỉnh/thành (34 đơn vị mới; trống = cả nước)", PROVINCES_34, key="provinces")
    st.subheader("Cách chỗ tôi tối đa")
    c1, c2 = st.columns(2)
    olat = c1.text_input("Vĩ độ", "", key="olat", placeholder="10.78")
    olon = c2.text_input("Kinh độ", "", key="olon", placeholder="106.70")
    max_km = st.number_input("Tối đa (km)", min_value=1, max_value=2000, value=50, key="max_km")
    st.subheader("Tỷ lệ điểm")
    liq_pct = st.slider("Thanh khoản tương lai (%) — phần còn lại là cho thuê", 0, 100, 50, key="liq")
    st.caption(f"Thanh khoản {liq_pct}% · Cho thuê {100 - liq_pct}%")
    st.divider()
    if st.session_state.pop("updating", False):
        st.warning("Lượt cập nhật trước bị dừng giữa chừng (có thể do bạn đổi bộ lọc). Dữ liệu cũ vẫn giữ; hãy bấm cập nhật lại.")
    if st.button("Cập nhật dữ liệu tin rao",
                 help="Đọc Chợ Tốt, mỗi lần đọc cách nhau 3 giây; có thể mất ~20 phút. Đừng đổi bộ lọc khi đang cập nhật."):
        # Đổi bộ lọc giữa chừng làm Streamlit dừng lượt chạy bằng BaseException; cờ này còn lại để lượt sau báo.
        st.session_state["updating"] = True
        box = st.empty()
        lines: list[str] = []

        def log(msg: str) -> None:
            lines.append(msg)
            box.code("\n".join(lines[-12:]))

        con = db.connect(DB_PATH)
        try:
            run_update(con, int(budget), tol, log=log)
        except Exception as exc:  # dữ liệu đã ghi trước đó vẫn còn
            st.error(f"Cập nhật dừng giữa chừng: {exc}")
        finally:
            con.close()
        st.session_state["updating"] = False
        st.cache_data.clear()

st.title("Tìm nơi tiềm năng mua đất, nhà, chung cư theo ngân sách")
st.caption("Gợi ý nơi nên đi xem, không phải lời khuyên đầu tư. Giá là giá rao, chưa tính thuế phí và mặc cả.")

loaded = load_scored(db_stamp())
if loaded is None:
    st.info("Chưa có dữ liệu. Bấm “Cập nhật dữ liệu tin rao” ở thanh bên hoặc chạy `python -m nhafinder update`.")
    st.stop()
scored, last_update, bands = loaded

origin = None
if olat.strip() and olon.strip():
    try:
        origin = (float(olat), float(olon))
    except ValueError:
        st.sidebar.error("Vĩ độ/kinh độ phải là số.")

inband = filter_listings(scored.listings, int(budget), tol, ptypes, provinces,
                         origin, max_km if origin else None)
lo_band, hi_band = budget * (1 - tol), budget * (1 + tol)
if not any(lo <= lo_band and hi_band <= hi for lo, hi in bands):
    st.warning(f"Khoảng giá {fmt_money(lo_band)} – {fmt_money(hi_band)} chưa được cập nhật nên danh sách có thể thiếu. "
               "Bấm “Cập nhật dữ liệu tin rao” ở thanh bên.")
share = liq_pct / 100
ranked = rank_listings(inband, share)
cells = rank_cells(scored, inband, share)

m1, m2, m3 = st.columns(3)
m1.metric("Tin trong khoảng giá", f"{len(inband):,}")
m2.metric("Khu vực", f"{len(cells):,}")
m3.metric("Lần cập nhật gần nhất", last_update.strftime("%d/%m %H:%M") if last_update else "chưa có")

tab_areas, tab_list, tab_map = st.tabs(["Xếp hạng khu vực", "Từng tin", "Bản đồ"])

with tab_areas:
    if cells.empty:
        st.warning("Không có khu vực nào trong bộ lọc.")
    else:
        view = pd.DataFrame({
            "Điểm": cells["score"].round(1),
            "Thanh khoản": cells["liquidity"].round(1),
            "Cho thuê": cells["rental"].round(1).astype(str) + cells["rent_estimate"].map({True: " (ước lượng)", False: ""}),
            "Độ tin cậy": cells["confidence"],
            "Tỉnh": cells["province"], "Xã/phường": cells["ward"],
            "Loại": cells["ptype"].map(TYPE_LABEL), "Diện tích": cells["bucket"],
            "Số tin": cells["n_in_band"], "Vì sao": cells["why"],
        })
        st.dataframe(view, hide_index=True, width="stretch")
        labels = [f"{r.ward}, {r.province} · {TYPE_LABEL[r.ptype]} · {r.bucket}" for r in cells.itertuples()]
        pick = st.selectbox("Xem tin trong khu", labels, key="cell_pick")
        r = cells.iloc[labels.index(pick)]
        sub = ranked[(ranked["province"] == r["province"]) & (ranked["ward"] == r["ward"])
                     & (ranked["ptype"] == r["ptype"]) & (ranked["bucket"] == r["bucket"])]
        st.write(f"**{len(sub)} tin** trong khu này, xếp theo điểm.")
        st.dataframe(listing_view(sub), hide_index=True, width="stretch", column_config=LISTING_COLUMNS)

with tab_list:
    if ranked.empty:
        st.warning("Không có tin nào trong bộ lọc.")
    else:
        st.dataframe(listing_view(ranked), hide_index=True, width="stretch", column_config=LISTING_COLUMNS)

with tab_map:
    if ranked.empty:
        st.warning("Không có tin nào để vẽ.")
    else:
        pts = ranked.head(3000).copy()
        pts["red"] = (255 * (1 - pts["score"] / 100)).astype(int)
        pts["green"] = (255 * pts["score"] / 100).astype(int)
        pts["tip"] = (pts["ward"] + ", " + pts["province"] + " — điểm " + pts["score"].round(0).astype(int).astype(str)
                      + " — " + (pts["price"] / 1e6).round(0).astype(int).astype(str) + " triệu")
        layer = pdk.Layer("ScatterplotLayer", data=pts[["lon", "lat", "red", "green", "tip"]],
                          get_position="[lon, lat]", get_fill_color="[red, green, 60, 190]",
                          get_radius=300, radius_min_pixels=4, pickable=True)
        view_state = pdk.ViewState(latitude=float(pts["lat"].mean()), longitude=float(pts["lon"].mean()),
                                   zoom=5 if len(pts["province"].unique()) > 3 else 9)
        st.pydeck_chart(pdk.Deck(layers=[layer], initial_view_state=view_state, tooltip={"text": "{tip}"}))
        st.caption("Xanh = điểm cao, đỏ = điểm thấp.")
