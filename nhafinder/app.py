"""Trang Streamlit: nhập ngân sách, xem xếp hạng khu vực, từng tin và bản đồ."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import folium
import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

from nhafinder import db
from nhafinder.config import DB_PATH, TYPE_LABEL
from nhafinder.normalize import LEGAL_LABEL, PROVINCES_34
from nhafinder.score import compute
from nhafinder.update import run_update
from nhafinder.view import (STYLE_LABEL, STYLE_VALUES, basemap, filter_listings, narrow, nearest_listing,
                            parse_style, rank_cells, rank_listings, score_color)

st.set_page_config(page_title="Tìm nơi mua theo ngân sách", layout="wide")
st.markdown("<style>.block-container{padding-top:2.6rem;padding-bottom:0.3rem}</style>", unsafe_allow_html=True)

ss = st.session_state
# via: nguồn đã chọn xã/phường. "map" (nhấn chấm) thì bảng khu chỉ còn khu của xã đó; "area" (nhấn dòng
# khu từ «cả vùng») thì bảng khu giữ nguyên, bỏ nhấn dòng đó trả về cả vùng.
NOTHING = {"ward": None, "cell": None, "lid": None, "via": None}

# Khóa bản đồ đổi mỗi lần lựa chọn đổi: streamlit-folium dựng khung mới khi bản đồ đổi và trả lại đúng tọa độ
# lần nhấn cũ, nên nhấn lại cùng một chấm sẽ bị coi là sự kiện cũ nếu giữ khóa.
ss.setdefault("_v_map", 0)


def new_map_key() -> None:
    ss["_v_map"] += 1
    ss["_map_key"] = f"map|{ss['_v_map']}"  # cũng khi trang dừng trước khi vẽ bản đồ (kết quả rỗng)


# Nhấn chỗ trống trên bản đồ đặt «chỗ tôi». Phải làm trước khi ô nhập vĩ độ/kinh độ được vẽ,
# vì Streamlit không cho gán giá trị ô nhập sau khi nó đã vẽ trong lượt chạy.
read_key = ss.get("_map_key", "map|0")  # sự kiện «đã thấy» gắn với khóa, nên không bị xử lý lại khi khóa đã đổi trong lượt này
map_event = ss.get(read_key) or {}
blank_click = map_event.get("last_clicked")
if blank_click and (read_key, blank_click["lat"], blank_click["lng"]) != ss.get("_seen_blank"):
    ss["_seen_blank"] = (read_key, blank_click["lat"], blank_click["lng"])
    ss["olat"], ss["olon"] = f"{blank_click['lat']:.5f}", f"{blank_click['lng']:.5f}"
    ss["sel"] = dict(NOTHING)
    new_map_key()
    ss["_v_area"] = ss.get("_v_area", 0) + 1
    ss["_v_list"] = ss.get("_v_list", 0) + 1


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

st.markdown("##### Tìm nơi tiềm năng mua đất, nhà, chung cư theo ngân sách")

# Hai nút kiểu nền vẽ trước mọi st.stop(): Streamlit gỡ widget không được vẽ, rồi vẽ lại mà không hiện giá trị mã đang dùng.
style = parse_style(st.query_params)
ss.setdefault("kieu", style["kieu"])
ss.setdefault("nen", style["nen"])
c_kieu, c_nen, c_now, c_clear = st.columns([3, 2.6, 5, 1.9], vertical_alignment="bottom")
kieu = c_kieu.segmented_control("Kiểu bản đồ", STYLE_VALUES["kieu"], format_func=STYLE_LABEL.get,
                                key="kieu", selection_mode="single", required=True,
                                label_visibility="collapsed")
nen = c_nen.segmented_control("Nền", STYLE_VALUES["nen"], format_func=STYLE_LABEL.get, key="nen",
                              selection_mode="single", required=True,
                              label_visibility="collapsed", disabled=kieu == "ve_tinh")
st.query_params["kieu"], st.query_params["nen"] = kieu, nen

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


ARE_COLS = ["Điểm", "Xã/phường", "Loại", "Diện tích", "Số tin"]
LIST_COLS = ["Điểm", "Giá (VND)", "Diện tích (m²)", "Loại", "Xã/phường"]


def area_view(cells: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame({
        "Điểm": cells["score"].round(1),
        "Thanh khoản": cells["liquidity"].round(1),
        "Cho thuê": cells["rental"].round(1).astype(str) + cells["rent_estimate"].map({True: " (ước lượng)", False: ""}),
        "Độ tin cậy": cells["confidence"],
        "Tỉnh": cells["province"], "Xã/phường": cells["ward"],
        "Loại": cells["ptype"].map(TYPE_LABEL), "Diện tích": cells["bucket"],
        "Số tin": cells["n_in_band"], "Vì sao": cells["why"],
    })


def rows_of(key: str):
    state = ss.get(key)
    return list(state["selection"]["rows"]) if state else None


def detail_box(r) -> None:
    st.markdown(f"**{r['ward']}, {r['province']}** · {TYPE_LABEL[r['ptype']]} · {r['size']:.0f} m² · {fmt_money(r['price'])}")
    st.markdown(f"Điểm **{r['score']:.1f}** (thanh khoản {r['liquidity']:.1f} · cho thuê {r['rental']:.1f}) · "
                f"độ tin cậy {r['confidence']} · sổ {LEGAL_LABEL.get(r['legal'], r['legal'])} · "
                f"giá/m² {r['vs_median']:+.0%} so với trung vị khu")
    st.write(r["why"])
    st.link_button("Mở tin gốc", r["url"])


if ranked.empty or cells.empty:
    st.warning("Không có tin nào trong bộ lọc.")
    if origin:
        st.button("Bỏ chỗ tôi", on_click=lambda: ss.update(olat="", olon=""))
    st.stop()

# --- Trạng thái chọn: xã/phường, ô (loại, diện tích) và tin; mọi nguồn nhấn đều ghi vào đây ---
fsig = str((int(budget), tol, tuple(ptypes), tuple(provinces), origin, max_km if origin else None, liq_pct))
if ss.get("_fsig") != fsig:  # đổi bộ lọc thì lựa chọn cũ có thể không còn tồn tại
    new_map_key()
    ss.update(_fsig=fsig, sel=dict(NOTHING), _v_area=ss.get("_v_area", 0) + 1, _v_list=ss.get("_v_list", 0) + 1)
sel = ss.setdefault("sel", dict(NOTHING))
ss.setdefault("_v_area", 0)
ss.setdefault("_v_list", 0)
pts = ranked.head(3000)

obj = map_event.get("last_object_clicked")
if obj and (read_key, obj["lat"], obj["lng"]) != ss.get("_seen_dot"):
    ss["_seen_dot"] = (read_key, obj["lat"], obj["lng"])
    hit = nearest_listing(pts, obj["lat"], obj["lng"])
    if hit is not None:
        sel = {"ward": (hit["province"], hit["ward"]), "cell": None, "lid": int(hit["listing_id"]), "via": "map"}
        ss["_v_area"] += 1
        ss["_v_list"] += 1

keys = ss.get("_keys")
if keys:
    seen = ss.get("_seen_rows", {})
    a_rows = rows_of(keys["area"])
    l_rows = rows_of(keys["list"])
    if a_rows is not None and a_rows != seen.get(keys["area"]):
        if a_rows:
            p_, w_, t_, b_ = ss["_area_ids"][a_rows[0]]
            top = narrow(ranked, (p_, w_), (t_, b_))
            sel = {"ward": (p_, w_), "cell": (t_, b_), "lid": int(top["listing_id"].iloc[0]) if len(top) else None,
                   "via": sel["via"] or "area"}
        elif sel["via"] == "area":
            sel = dict(NOTHING)
        else:
            sel = {**sel, "cell": None}
        ss["_v_list"] += 1
    elif l_rows is not None and l_rows != seen.get(keys["list"]):
        sel = {**sel, "lid": ss["_list_ids"][l_rows[0]] if l_rows else None}

if ss.pop("_clear", False):
    sel = dict(NOTHING)
    ss["_v_area"] += 1
    ss["_v_list"] += 1
# Lựa chọn trỏ tới thứ không còn trong dữ liệu thì bỏ.
if sel["ward"] is not None and narrow(ranked, sel["ward"], sel["cell"]).empty:
    sel = dict(NOTHING)
if sel["lid"] is not None and sel["lid"] not in set(ranked["listing_id"]):
    sel = {**sel, "lid": None}
if sel != ss["sel"]:
    new_map_key()
ss["sel"] = sel

# --- Đầu trang: trạng thái đang xem ---
where = "cả vùng"
if sel["ward"]:
    where = f"{sel['ward'][1]}, {sel['ward'][0]}"
    if sel["cell"]:
        where += f" · {TYPE_LABEL[sel['cell'][0]]} · {sel['cell'][1]}"
c_now.markdown(f"Đang xem: **{where}**  \n"
               f"<small>{len(inband):,} tin · {len(cells):,} khu vực · cập nhật "
               f"{last_update.strftime('%d/%m %H:%M') if last_update else 'chưa có'}</small>", unsafe_allow_html=True)
c_clear.button("✕ Bỏ chọn", key="clear_btn", disabled=sel == NOTHING, on_click=lambda: ss.update(_clear=True))

# --- Bản đồ ---
in_all = narrow(ranked, sel["ward"], sel["cell"])  # khung bay tới tính trên mọi tin của lựa chọn, không chỉ chấm đã vẽ
in_sel = narrow(pts, sel["ward"], sel["cell"])
chosen_ids = set(in_sel["listing_id"])
base = basemap(kieu, nen)
fmap = folium.Map(tiles=None, prefer_canvas=True, zoom_control=True, control_scale=True)
# Dòng ghi nguồn đầy đủ nhưng một dòng, cắt bằng «…», rê chuột thì hiện đủ (như esri-leaflet); nếu không nó xuống hai dòng và che đáy bản đồ.
fmap.get_root().header.add_child(folium.Element(
    "<style>.leaflet-control-attribution{box-sizing:border-box;max-width:calc(100vw - 20px);white-space:nowrap;overflow:hidden;"
    "text-overflow:ellipsis}.leaflet-control-attribution:hover{white-space:normal}</style>"))
for url, name in ((base["tiles"], "nền"), (base["labels"], "tên")):
    if url:
        folium.TileLayer(tiles=url, attr=base["attr"], max_zoom=19, max_native_zoom=base["native_zoom"],
                         name=name).add_to(fmap)
dimmed = sel["ward"] is not None
for r in pts.itertuples():
    on = r.listing_id in chosen_ids or not dimmed
    here = r.listing_id == sel["lid"]
    folium.CircleMarker(
        (r.lat, r.lon), radius=9 if here else 5, weight=3 if here else (1 if on else 0),
        color="#2563eb" if here else "#ffffff", fill=True,
        fill_color=score_color(r.score) if on else "#8a8a8a", fill_opacity=0.9 if on else 0.25,
        bubblingMouseEvents=False,
        tooltip=f"{r.ward}, {r.province} — điểm {r.score:.0f} — {r.price / 1e6:.0f} triệu",
    ).add_to(fmap)
if origin:
    folium.Marker(origin, tooltip="Chỗ tôi", icon=folium.Icon(color="blue", icon="home")).add_to(fmap)
shown = in_all if dimmed else pts
fmap.fit_bounds([[shown["lat"].min(), shown["lon"].min()], [shown["lat"].max(), shown["lon"].max()]],
                padding=(30, 30), max_zoom=15)
map_key = f"map|{ss['_v_map']}"
st_folium(fmap, key=map_key, height=300, use_container_width=True,
          returned_objects=["last_clicked", "last_object_clicked"])
st.caption("Xanh = điểm cao, đỏ = điểm thấp · nhấn chấm: chọn xã/phường · nhấn chỗ trống: đặt «chỗ tôi»")

# --- Hai bảng và ô chi tiết ---
col_area, col_list, col_detail = st.columns([5, 5, 4])
area_cells = cells if sel["via"] != "map" else cells[
    (cells["province"] == sel["ward"][0]) & (cells["ward"] == sel["ward"][1])]
area_cells = area_cells.reset_index(drop=True)
ids = [tuple(x) for x in area_cells[["province", "ward", "ptype", "bucket"]].itertuples(index=False)]
default_area = [ids.index(sel["ward"] + sel["cell"])] if sel["cell"] and sel["ward"] + sel["cell"] in ids else []
akey = f"area|{ss['_v_area']}"
with col_area:
    st.caption("Xếp hạng khu vực")
    st.dataframe(area_view(area_cells), hide_index=True, width="stretch", height=270, key=akey,
                 column_order=ARE_COLS, on_select="rerun", selection_mode="single-row",
                 selection_default={"selection": {"rows": default_area, "columns": []}})

lst = in_all.reset_index(drop=True)
lids = [int(x) for x in lst["listing_id"]]
default_list = [lids.index(sel["lid"])] if sel["lid"] in lids else []
lkey = f"list|{ss['_v_list']}"
with col_list:
    st.caption(f"Từng tin · {len(lst):,}")
    st.dataframe(listing_view(lst), hide_index=True, width="stretch", height=270, key=lkey,
                 column_config=LISTING_COLUMNS, column_order=LIST_COLS, on_select="rerun", selection_mode="single-row",
                 selection_default={"selection": {"rows": default_list, "columns": []}})

with col_detail:
    st.caption("Chi tiết")
    with st.container(height=270, border=False):
        if sel["lid"] is None:
            st.info("Nhấn một chấm trên bản đồ, một dòng khu vực hoặc một dòng tin để xem lý do điểm.")
        else:
            detail_box(ranked[ranked["listing_id"] == sel["lid"]].iloc[0])

ss["_keys"] = {"area": akey, "list": lkey}
ss["_area_ids"], ss["_list_ids"] = ids, lids
ss["_seen_rows"] = {akey: default_area, lkey: default_list}
