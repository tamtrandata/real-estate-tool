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
