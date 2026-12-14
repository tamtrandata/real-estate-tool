"""Nguồn ý định: kế hoạch đã duyệt (xong khi 3, 8): trọng số 20/10/20 + 30/20, phân vị,
ngưỡng 10 tin bán và 10 tin thuê, điều chỉnh từng tin +10 / -15."""
import pandas as pd
import pytest

from nhafinder import score
from conftest import TODAY

EMPTY_POI = pd.DataFrame(columns=["kind", "name", "lat", "lon", "status", "year_done", "origin"])
EMPTY_POP = pd.DataFrame(columns=["lat", "lon", "pop"])


@pytest.fixture
def scored(real_df):
    return score.compute(real_df, EMPTY_POI, EMPTY_POP, TODAY)


@pytest.mark.parametrize("ptype,size,label", [
    ("apartment", 49.9, "<50 m²"), ("apartment", 50, "50–80 m²"), ("apartment", 119, "80–120 m²"),
    ("house", 40, "40–60 m²"), ("land", 800, ">500 m²"),
])
def test_area_buckets(ptype, size, label):
    assert score.area_bucket(ptype, size) == label


def test_percentile_orients_higher_and_lower_better():
    s = pd.Series([10.0, 20.0, 30.0])
    assert score.pctile(s).tolist() == [0, 50, 100]
    assert score.pctile(s, higher_better=False).tolist() == [100, 50, 0]
    assert score.pctile(pd.Series([5.0, None])).tolist() == [50, 50]  # thiếu dữ liệu → trung tính


def test_small_apartment_pool_matches_hand_worked_medians(scored):
    # 17 tin bán chung cư <50 m² và 71 tin thuê <50 m² trong mẫu thật; trung vị tính tay từ JSON gốc.
    c = scored.cells[(scored.cells.ptype == "apartment") & (scored.cells.bucket == "<50 m²")].iloc[0]
    assert (c.n_sale, c.n_rent) == (17, 71)
    assert c.sale_ppm2 == pytest.approx(27_906_976.74, rel=1e-6)
    assert c.rent_ppm2 == pytest.approx(184_000)
    assert c.yield_gross == pytest.approx(184_000 * 12 / 27_906_976.74, rel=1e-6)  # ≈ 7,91%/năm


def test_thin_wards_fall_back_to_larger_area_and_say_so(scored):
    c = scored.cells
    assert (c.level != "ward").all()                 # không phường nào đủ 10 tin bán + 10 tin thuê
    assert (c.confidence != "cao").all()
    row = c[(c.ptype == "apartment") & (c.bucket == "<50 m²")].iloc[0]
    assert "Số liệu lấy ở cấp" in row.why


def test_land_rental_pillar_is_demand_only_and_labelled_estimate(real_df):
    land = real_df[real_df.kind == "sale"].iloc[:12].copy()
    land["ptype"], land["bucket"] = "land", "x"
    land["size"] = 150.0
    s = score.compute(land, EMPTY_POI, EMPTY_POP, TODAY)
    assert s.cells.rent_estimate.all()
    assert (s.cells.rental == s.cells.p_demand).all()
    assert "ước lượng" in s.cells.why.iloc[0]


def test_pillars_are_zero_to_hundred(scored):
    for col in ("liquidity", "rental"):
        assert scored.cells[col].between(0, 100).all()


def test_weight_slider_endpoints_pick_each_pillar(scored):
    c = scored.cells
    assert score.weighted(c, 1.0).equals(c.liquidity)
    assert score.weighted(c, 0.0).equals(c.rental)
    assert score.weighted(c, 0.5).iloc[0] == pytest.approx((c.liquidity.iloc[0] + c.rental.iloc[0]) / 2)


def test_listing_adjustments_cheap_bonus_and_missing_title_penalty(scored):
    L = scored.listings.copy()
    base = score.weighted(L, 0.5)
    # rẻ hơn trung vị 15% → +5; rẻ từ 30% trở lên → +10 (tối đa); đắt hơn → 0
    assert L.adj_cheap.max() == pytest.approx(10.0)
    cheap15 = L[(L.vs_median > -0.1501) & (L.vs_median < -0.1499)]
    assert (cheap15.adj_cheap.round(3) == 5.0).all()
    assert (L[L.vs_median >= 0].adj_cheap == 0).all()
    # chắc chắn không sổ -15, còn lại không trừ
    assert (L[L.legal == "no"].adj_legal == -15).all() and len(L[L.legal == "no"]) > 0
    assert (L[L.legal != "no"].adj_legal == 0).all()
    total = score.listing_score(L, 0.5)
    assert total.between(0, 100).all()
    one = L[L.legal == "no"].index[0]
    assert total[one] == pytest.approx(max(0, min(100, base[one] + L.adj_cheap[one] - 15)))


def test_each_row_has_why_and_confidence(scored):
    assert scored.listings.why.str.len().gt(10).all()
    assert scored.listings.confidence.isin({"cao", "vừa", "thấp", "rất thấp"}).all()


def test_thin_samples_are_pulled_toward_fifty():
    conf = pd.Series(["cao", "vừa", "thấp", "rất thấp"])
    assert score.shrink(pd.Series([80.0] * 4), conf).tolist() == [80.0, 77.0, 72.5, 65.0]
    assert score.shrink(pd.Series([20.0, 20.0]), pd.Series(["cao", "rất thấp"])).tolist() == [20.0, 35.0]
