"""Nguồn ý định: Xong khi 2 (nhập 1 tỷ → mọi tin trong 0,8–1,2 tỷ, lọc loại/tỉnh), xong khi 5
(đổi tỷ lệ thì thứ hạng đổi), lọc khoảng cách từ một điểm."""
import pandas as pd
import pytest

from nhafinder import score, view
from conftest import TODAY
from test_score import EMPTY_POI, EMPTY_POP

BEN_THANH = (10.7721, 106.6980)


@pytest.fixture
def scored(real_df):
    return score.compute(real_df, EMPTY_POI, EMPTY_POP, TODAY)


def test_one_billion_shows_only_listings_in_band_and_filters_by_type(scored):
    out = view.filter_listings(scored.listings, 1_000_000_000)
    assert len(out) > 0 and out.price.between(800_000_000, 1_200_000_000).all()
    only_apt = view.filter_listings(scored.listings, 1_000_000_000, ptypes=["apartment"])
    assert set(only_apt.ptype) == {"apartment"} and 0 < len(only_apt) < len(out)
    assert view.filter_listings(scored.listings, 1_000_000_000, provinces=["Hà Nội"]).empty


def test_narrower_band_excludes_listings(scored):
    wide = view.filter_listings(scored.listings, 1_000_000_000)
    tight = view.filter_listings(scored.listings, 1_000_000_000, tolerance=0.05)
    assert tight.price.between(950_000_000, 1_050_000_000).all() and len(tight) < len(wide)


def test_haversine_ho_chi_minh_to_hanoi():
    assert view.haversine_km(*BEN_THANH, 21.0285, 105.8542) == pytest.approx(1138, abs=8)


def test_distance_filter_keeps_only_listings_within_radius(scored):
    out = view.filter_listings(scored.listings, 1_000_000_000, origin=BEN_THANH, max_km=15)
    assert len(out) > 0 and (out.km <= 15).all()
    assert len(out) < len(view.filter_listings(scored.listings, 1_000_000_000))


def test_moving_the_slider_reorders_listings_and_areas(scored):
    inband = view.filter_listings(scored.listings, 1_000_000_000)
    by_liq = view.rank_listings(inband, 1.0).listing_id.tolist()
    by_rent = view.rank_listings(inband, 0.0).listing_id.tolist()
    assert by_liq != by_rent
    a = view.rank_cells(scored, inband, 1.0)[["ward", "ptype", "bucket"]].values.tolist()
    b = view.rank_cells(scored, inband, 0.0)[["ward", "ptype", "bucket"]].values.tolist()
    assert a != b


# Nguồn ý định: TIND-9 (một màn hình; nút đường xá/vệ tinh và sáng/tối; nhấn chấm chọn cả xã/phường).

def test_style_defaults_and_ignores_unknown_values():
    assert view.parse_style({}) == {"kieu": "ve_tinh", "nen": "sang"}
    assert view.parse_style({"kieu": "duong_xa", "nen": "toi"}) == {"kieu": "duong_xa", "nen": "toi"}
    assert view.parse_style({"kieu": "hai_quan", "nen": "xam"}) == {"kieu": "ve_tinh", "nen": "sang"}


def test_basemap_differs_by_style_and_satellite_ignores_light_dark():
    road_light, road_dark = view.basemap("duong_xa", "sang"), view.basemap("duong_xa", "toi")
    assert road_light["tiles"] != road_dark["tiles"] and "Dark" in road_dark["tiles"]
    sat = view.basemap("ve_tinh", "toi")
    assert sat == view.basemap("ve_tinh", "sang") and "World_Imagery" in sat["tiles"] and sat["labels"]
    # Mỗi nền ghi nguồn của chính dịch vụ: nguồn ảnh vệ tinh không được gán cho nền đường xá.
    assert "Earthstar" in sat["attr"] and "Earthstar" not in road_light["attr"] + road_dark["attr"]
    assert "OpenStreetMap" in road_light["attr"] and "OpenStreetMap" in road_dark["attr"]


def test_narrow_keeps_only_the_chosen_ward_and_cell(scored):
    ranked = view.rank_listings(view.filter_listings(scored.listings, 1_000_000_000), 0.5)
    cells_per_ward = ranked.groupby(["province", "ward"]).apply(lambda g: len(g[["ptype", "bucket"]].drop_duplicates()))
    ward = cells_per_ward[cells_per_ward > 1].index[0]  # xã/phường có nhiều ô, để thu hẹp theo ô thấy được
    first = ranked[(ranked["province"] == ward[0]) & (ranked["ward"] == ward[1])].iloc[0]
    in_ward = view.narrow(ranked, ward, None)
    assert (in_ward["ward"] == ward[1]).all()
    in_cell = view.narrow(ranked, ward, (first["ptype"], first["bucket"]))
    assert 1 <= len(in_cell) < len(in_ward)
    assert (in_cell["ptype"] == first["ptype"]).all() and (in_cell["bucket"] == first["bucket"]).all()
    assert len(view.narrow(ranked, None, None)) == len(ranked)


def test_nearest_listing_finds_the_clicked_dot_and_ignores_far_clicks(scored):
    ranked = view.rank_listings(view.filter_listings(scored.listings, 1_000_000_000), 0.5)
    target = ranked.iloc[5]
    hit = view.nearest_listing(ranked, target["lat"], target["lon"])
    assert hit["lat"] == target["lat"] and hit["lon"] == target["lon"]
    assert view.nearest_listing(ranked, 21.0285, 105.8542) is None  # Hà Nội, xa mọi tin mẫu ở TP.HCM


def test_score_color_runs_red_to_green():
    assert view.score_color(0) == "#ff003c" and view.score_color(100) == "#00ff3c"
