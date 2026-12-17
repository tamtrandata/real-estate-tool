"""Nguồn ý định: phần 2 của phương án TIND-19 đã duyệt (hồ sơ khu): hai kỳ 90 ngày với 20 tin
phân biệt mỗi kỳ; bán lại cần ba đợt quét đầy đủ cùng phạm vi trải 8 tuần và 20 tin theo dõi;
thiếu thì từ chối; tin mất không phải giao dịch; không lấy số cấp tỉnh bù cho xã/phường.

Lịch sử quét được dựng bằng cách phát lại một tin thật (đổi mã, xã/phường, giá, diện tích, tọa độ)
qua `run_update` ở các ngày khác nhau, rồi đọc kết quả qua API của web.
"""
import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from conftest import FIX
from nhafinder import db, profile, web
from nhafinder.publication import writer
from nhafinder.update import run_update

TODAY = date(2026, 12, 17)
PREVIOUS = TODAY - timedelta(days=120)
BAND = {"lo": 800_000_000, "hi": 1_200_000_000}
SEG_WARD, CONTROL_WARD = "Xã Củ Chi", "Xã Tân An Hội"
TEMPLATE = json.loads((FIX / "sale_house.json").read_text())["ads"][0]


def ads(n, ward=SEG_WARD, start=1, price=950_000_000, province="TP Hồ Chí Minh"):
    """`n` tin nhà 60–100 m² khác mã, khác giá và khác vị trí; trung vị giá/m² tỷ lệ với `price`."""
    offset = {SEG_WARD: 0, CONTROL_WARD: 100_000}.get(ward, 200_000)
    return [{**TEMPLATE, "list_id": offset + start + i, "ward_name_v3": ward, "region_name_v3": province,
             "price": price, "size": 61 + i % 39, "original_price": None,
             "latitude": 10.97 + (start + i) * 0.001, "longitude": 106.49 + offset * 1e-7}
            for i in range(n)]


class Replay:
    def __init__(self, sale_houses, complete=True):
        self.sale_houses, self.complete = sale_houses, complete

    def pages(self, params, max_pages=None):
        self.last_complete = self.complete
        if params["cg"] == 1020 and params["st"] == "s" and self.sale_houses:
            yield self.sale_houses


@pytest.fixture
def path(tmp_path, monkeypatch):
    path = tmp_path / "history.duckdb"
    monkeypatch.setattr(web, "DB_PATH", path)
    monkeypatch.setattr(web, "today", lambda: TODAY)
    return path


def scan(path, day, listings, complete=True):
    with writer(path) as con:
        run_update(con, 1_000_000_000, client=Replay(listings, complete), today=day, log=lambda _: None)


def read(ward=SEG_WARD, province="TP Hồ Chí Minh"):
    response = TestClient(web.app, base_url="http://localhost:8501").get("/api/profiles", params=BAND)
    assert response.status_code == 200
    key = json.dumps([province, ward, "house", "60–100 m²"], ensure_ascii=False, separators=(",", ":"))
    return response.json()["profiles"][key]


def two_periods(path, seg_before, seg_after, ctrl_before=20, ctrl_after=20, seg_price=1_045_000_000):
    scan(path, PREVIOUS, ads(seg_before) + ads(ctrl_before, CONTROL_WARD))
    scan(path, TODAY, ads(seg_after, price=seg_price) + ads(ctrl_after, CONTROL_WARD))


# --- Tăng giá ---

@pytest.mark.parametrize(("before", "after"), [(19, 20), (20, 19)])
def test_nineteen_listings_in_either_period_refuses_a_price_trend(path, before, after):
    two_periods(path, before, after)
    price = read()["price"]
    assert price["status"] == "insufficient" and price["facts"] == []
    assert any("khu này có 19/20" in reason for reason in price["reasons"])


@pytest.mark.parametrize(("before", "after"), [(19, 20), (20, 19)])
def test_nineteen_control_listings_in_either_period_refuses_a_price_trend(path, before, after):
    two_periods(path, 20, 20, ctrl_before=before, ctrl_after=after)
    price = read()["price"]
    assert price["status"] == "insufficient"
    assert any("nhóm đối chứng có 19/20" in reason for reason in price["reasons"])


def test_twenty_listings_each_period_compares_with_the_control_group(path):
    two_periods(path, 20, 20)
    price = read()["price"]
    assert price["status"] == "above" and price["confidence"] == "Thấp"
    assert "Chênh với đối chứng" in price["facts"][-1]


@pytest.mark.parametrize("seg_price", [969_000_000, 900_000_000])
def test_a_rise_under_three_points_or_a_fall_is_not_a_signal(path, seg_price):
    two_periods(path, 20, 20, seg_price=seg_price)
    assert read()["price"]["status"] == "not_above"


def test_falling_less_than_the_control_is_not_a_rising_price(path):
    scan(path, PREVIOUS, ads(20) + ads(20, CONTROL_WARD))
    scan(path, TODAY, ads(20, price=930_000_000) + ads(20, CONTROL_WARD, price=850_000_000))
    assert read()["price"]["status"] == "not_above"


def test_one_listing_seen_in_many_scans_counts_once_per_period(path):
    listings = ads(19) + ads(20, CONTROL_WARD)
    scan(path, PREVIOUS - timedelta(days=7), listings)
    scan(path, PREVIOUS, listings)
    scan(path, TODAY, ads(20) + ads(20, CONTROL_WARD))
    assert any("khu này có 19/20" in reason for reason in read()["price"]["reasons"])


def test_province_wide_volume_does_not_fill_in_for_a_thin_ward(path):
    others = ads(150, CONTROL_WARD)
    scan(path, PREVIOUS, ads(5) + others)
    scan(path, TODAY, ads(5, price=1_150_000_000) + others)
    result = read()
    assert result["price"]["status"] == "insufficient" and result["price"]["facts"] == []
    assert any("khu này có 5/20" in reason for reason in result["price"]["reasons"])
    assert result["horizons"]["5"]["tier"] == "insufficient"


def test_control_listings_from_another_province_are_not_comparable(path):
    other = ads(20, "Phường Ba Đình", province="Hà Nội")
    scan(path, PREVIOUS, ads(20) + other)
    scan(path, TODAY, ads(20, price=1_045_000_000) + other)
    assert any("nhóm đối chứng có 0/20" in reason for reason in read()["price"]["reasons"])


def test_a_ward_name_without_an_official_code_is_not_profiled(path):
    unknown = "Xã Không Có Trong Danh Mục"
    scan(path, PREVIOUS, ads(20, unknown) + ads(20, CONTROL_WARD))
    scan(path, TODAY, ads(20, unknown, price=1_045_000_000) + ads(20, CONTROL_WARD))
    result = read(unknown)
    assert result["price"]["status"] == result["resale"]["status"] == "insufficient"
    assert "mã trong danh mục" in result["price"]["reasons"][0]


def test_suspected_duplicates_that_decide_the_trend_refuse_it(path):
    # 20 mã giá cao ở kỳ sau thật ra là một căn đăng 20 lần: bỏ trùng thì không còn đủ mẫu.
    clones = [{**ad, "size": 70, "latitude": 10.97, "longitude": 106.49} for ad in ads(20, price=1_045_000_000)]
    scan(path, PREVIOUS, ads(20) + ads(20, CONTROL_WARD))
    scan(path, TODAY, clones + ads(20, CONTROL_WARD))
    price = read()["price"]
    assert price["status"] == "insufficient"
    assert "19 tin nghi đăng trùng" in price["reasons"][0]


def test_suspected_duplicates_that_change_nothing_are_disclosed(path):
    twin = {**ads(1, price=1_045_000_000)[0], "list_id": 999}
    scan(path, PREVIOUS, ads(20) + ads(20, CONTROL_WARD))
    scan(path, TODAY, ads(21, price=1_045_000_000) + [twin] + ads(20, CONTROL_WARD))
    price = read()["price"]
    assert price["status"] == "above"
    assert "1 tin nghi đăng trùng; bỏ chúng ra thử thì kết luận không đổi." in price["facts"]


def test_incomplete_scans_do_not_form_a_period(path):
    scan(path, PREVIOUS, ads(20) + ads(20, CONTROL_WARD), complete=False)
    scan(path, TODAY, ads(20, price=1_045_000_000) + ads(20, CONTROL_WARD))
    price = read()["price"]
    assert price["status"] == "insufficient"
    assert any(r.startswith("Kỳ trước") and "chưa có đợt quét đầy đủ" in r for r in price["reasons"])


def test_scans_of_another_price_band_are_not_mixed_in(path):
    with writer(path) as con:
        run_update(con, 1_000_000_000, tolerance=0.10, client=Replay(ads(20) + ads(20, CONTROL_WARD)),
                   today=PREVIOUS, log=lambda _: None)
    scan(path, TODAY, ads(20, price=1_045_000_000) + ads(20, CONTROL_WARD))
    assert read()["price"]["status"] == "insufficient"


@pytest.mark.parametrize(("age", "status"), [(45, "above"), (46, "insufficient")])
def test_a_series_older_than_45_days_no_longer_speaks_for_today(path, monkeypatch, age, status):
    two_periods(path, 20, 20)
    monkeypatch.setattr(web, "today", lambda: TODAY + timedelta(days=age))
    assert read()["price"]["status"] == status


# --- Bán lại ---

def cut(listings, k, price=900_000_000):
    return [{**ad, "price": price} if i < k else ad for i, ad in enumerate(listings)]


def resale_history(path, seg_later, ctrl_later, span=56, scans=3, n=20, n_ctrl=20):
    first = TODAY - timedelta(days=span)
    scan(path, first, ads(n) + ads(n_ctrl, CONTROL_WARD))
    if scans == 3:
        scan(path, first + timedelta(days=span // 2), ads(n) + ads(n_ctrl, CONTROL_WARD))
    scan(path, TODAY, seg_later + ctrl_later)


def test_two_complete_scans_refuse_a_resale_signal(path):
    resale_history(path, ads(20), cut(ads(20, CONTROL_WARD), 10), scans=2)
    resale = read()["resale"]
    assert resale["status"] == "insufficient"
    assert "Mới có 2/3 đợt quét đầy đủ cùng loại và khoảng giá." in resale["reasons"]


def test_two_scans_on_the_same_day_are_one_scan(path):
    resale_history(path, ads(20), cut(ads(20, CONTROL_WARD), 10), scans=2)
    scan(path, TODAY, ads(20) + cut(ads(20, CONTROL_WARD), 10))
    assert "Mới có 2/3 đợt quét đầy đủ cùng loại và khoảng giá." in read()["resale"]["reasons"]


def test_three_scans_within_55_days_refuse_a_resale_signal(path):
    resale_history(path, ads(20), cut(ads(20, CONTROL_WARD), 10), span=55)
    resale = read()["resale"]
    assert resale["status"] == "insufficient"
    assert "Các đợt quét mới trải 55/56 ngày (cần ít nhất 8 tuần)." in resale["reasons"]


def test_nineteen_tracked_listings_refuse_a_resale_signal(path):
    resale_history(path, ads(19), cut(ads(20, CONTROL_WARD), 10), n=19)
    resale = read()["resale"]
    assert resale["status"] == "insufficient"
    assert any("có 19/20 tin phân biệt" in reason for reason in resale["reasons"])


def test_fewer_price_cuts_than_the_control_is_a_favorable_listing_signal(path):
    resale_history(path, ads(20), cut(ads(20, CONTROL_WARD), 2))
    resale = read()["resale"]
    assert resale["status"] == "favorable"
    assert resale["facts"][1].startswith("Khu này: theo 20 tin; 0% từng giảm giá rao; 0% không còn thấy")
    assert resale["facts"][2].startswith("Đối chứng: theo 20 tin; 10% từng giảm giá rao; 0% không còn thấy")


def test_more_price_cuts_than_the_control_is_unfavorable(path):
    resale_history(path, cut(ads(20), 2), ads(20, CONTROL_WARD))
    assert read()["resale"]["status"] == "unfavorable"


def test_listings_sitting_longer_than_the_control_is_unfavorable(path):
    resale_history(path, ads(20), ads(18, CONTROL_WARD))
    assert read()["resale"]["status"] == "unfavorable"


def test_listings_disappearing_is_never_favorable_on_its_own(path):
    resale_history(path, ads(1), ads(20, CONTROL_WARD))
    resale = read()["resale"]
    assert resale["status"] == "no_clear"
    assert "95% không còn thấy (không biết là đã bán, hết hạn hay ẩn)" in resale["facts"][1]


def test_listing_repriced_outside_the_band_is_not_counted_as_missing(path):
    resale_history(path, cut(ads(20), 2, price=1_500_000_000), ads(20, CONTROL_WARD))
    resale = read()["resale"]
    assert "0% không còn thấy" in resale["facts"][1]
    assert "2 tin vẫn rao nhưng đổi giá ra ngoài khoảng quét" in resale["facts"][1]


def test_listing_found_outside_the_band_by_a_wider_scan_is_not_counted_as_missing(path):
    resale_history(path, ads(19), ads(20, CONTROL_WARD))
    with writer(path) as con:
        run_update(con, 1_500_000_000, client=Replay(ads(1, start=20, price=1_500_000_000)),
                   today=TODAY - timedelta(days=1), log=lambda _: None)
    assert "1 tin vẫn rao nhưng đổi giá ra ngoài khoảng quét" in read()["resale"]["facts"][1]


def test_listing_returned_without_a_ward_is_still_seen(path):
    later = ads(20)
    later[0] = {**later[0], "ward_name_v3": None}
    resale_history(path, later, ads(20, CONTROL_WARD))
    assert "0% không còn thấy" in read()["resale"]["facts"][1]


def test_suspected_relisting_that_decides_the_signal_refuses_it(path):
    # Theo mã, khu và đối chứng cùng mất 1/20 tin nên ít giảm giá hơn là tín hiệu thuận.
    # Tin mất của khu có mã mới ở đúng chỗ cũ: nếu nó chỉ là đăng lại thì tín hiệu không còn.
    seg = ads(20)
    seg[0] = {**seg[0], "list_id": 5001}
    ctrl = cut(ads(20, CONTROL_WARD), 2)
    ctrl[19] = {**ctrl[19], "list_id": 105_001, "latitude": 11.97}
    resale_history(path, seg, ctrl)
    resale = read()["resale"]
    assert resale["status"] == "insufficient" and resale["facts"] == []
    assert resale["reasons"] == ["Một số tin không còn thấy có vẻ đã đăng lại dưới mã khác, đủ để đảo kết luận."]


def test_suspected_duplicates_in_the_tracked_group_refuse_the_signal(path):
    first = ads(20)
    first[1] = {**first[1], "size": first[0]["size"], "latitude": first[0]["latitude"]}
    start = TODAY - timedelta(days=56)
    scan(path, start, first + ads(20, CONTROL_WARD))
    scan(path, start + timedelta(days=28), first + ads(20, CONTROL_WARD))
    scan(path, TODAY, first + cut(ads(20, CONTROL_WARD), 2))
    resale = read()["resale"]
    assert resale["reasons"] == ["Một số tin theo dõi nghi là đăng trùng dưới mã khác, đủ để đảo kết luận."]


def test_failed_scan_leaves_no_scan_behind(path):
    resale_history(path, ads(20), ads(20, CONTROL_WARD), scans=2)

    class Broken(Replay):
        def pages(self, params, max_pages=None):
            yield from super().pages(params, max_pages)
            self.last_error = "Nguồn trả trang rỗng trước khi hết kết quả."

    with pytest.raises(RuntimeError, match="trang rỗng"):
        with writer(path) as con:
            run_update(con, 1_000_000_000, client=Broken(ads(20)), today=TODAY - timedelta(days=10), log=lambda _: None)
    assert "Mới có 2/3 đợt quét đầy đủ cùng loại và khoảng giá." in read()["resale"]["reasons"]


# --- Hạ tầng và mốc ---

METRO = profile.official_projects()[0]
NEAR_HOA_HUNG = (10.7821, 106.6737)


@pytest.mark.parametrize(("years", "delay", "counted"), [(2, 0, False), (5, 0, True), (2, 2, False), (5, 2, False)])
def test_metro_2_counts_only_in_the_five_year_on_time_scenario(years, delay, counted):
    assert profile.scenario(METRO, TODAY, years, delay)[0] is counted


@pytest.mark.parametrize("change", [{"status": "proposed"}, {"milestone": None}])
def test_a_proposal_or_a_missing_milestone_is_not_a_benefit(change):
    assert profile.scenario({**METRO, **change}, TODAY, 5)[0] is False


def test_a_passed_milestone_without_confirmed_operation_is_not_a_benefit():
    after = date(2031, 6, 1)
    assert profile.scenario(METRO, after, 5)[0] is False
    assert profile.scenario({**METRO, "status": "operating"}, after, 5)[0] is True


def test_several_stations_of_one_line_give_one_access_row():
    infra = profile.infrastructure(NEAR_HOA_HUNG, [METRO], TODAY)
    assert [(p["id"], p["station"]) for p in infra["projects"]] == [("hcm-metro-2-ben-thanh-tham-luong", "Hòa Hưng")]


def test_a_station_beyond_one_kilometre_is_not_access():
    infra = profile.infrastructure((10.97, 106.49), [METRO], TODAY)
    assert infra["projects"][0]["within"] is False
    assert infra["projects"][0]["horizons"]["5"]["counted"] is False


# --- Ghép kết luận ---

@pytest.mark.parametrize(("price", "resale", "access", "expected"), [
    ("above", "favorable", True, ("basis", "both")),
    ("above", "favorable", False, ("signal", "weak_growth")),
    ("above", "no_clear", True, ("basis", "weak_resale")),
    ("above", "insufficient", True, ("basis", "weak_resale")),
    ("above", "insufficient", False, ("signal", "insufficient")),
    ("above", "unfavorable", False, ("signal", "no_edge")),
    ("not_above", "favorable", True, ("not_above", "weak_growth")),
    ("not_above", "no_clear", True, ("not_above", "no_edge")),
    ("insufficient", "insufficient", True, ("insufficient", "insufficient")),
    ("insufficient", "no_clear", True, ("insufficient", "insufficient")),
])
def test_infrastructure_never_fills_in_for_missing_price_or_resale_evidence(price, resale, access, expected):
    assert profile.verdict(price, resale, access) == expected


def test_editing_the_official_file_takes_effect_without_a_restart(tmp_path, monkeypatch):
    path = tmp_path / "infra_official.json"
    monkeypatch.setattr(profile, "INFRA_PATH", path)
    path.write_text(json.dumps({"projects": [METRO]}), encoding="utf-8")
    assert profile.official_projects()[0]["milestone"] == METRO["milestone"]
    path.write_text(json.dumps({"projects": [{**METRO, "milestone": "2034-12-31"}]}), encoding="utf-8")
    assert profile.official_projects()[0]["milestone"] == "2034-12-31"


@pytest.mark.parametrize(("tier", "growth", "resale", "label"), [
    ("weak_resale", "basis", "insufficient", "Tăng giá có cơ sở, thiếu dữ liệu bán lại"),
    ("weak_resale", "basis", "no_clear", "Yếu vế bán lại"),
    ("weak_growth", "insufficient", "favorable", "Bán lại thuận, thiếu dữ liệu giá"),
    ("weak_growth", "not_above", "favorable", "Yếu vế tăng giá"),
    ("weak_growth", "signal", "favorable", "Yếu vế tăng giá"),
])
def test_a_side_is_called_weak_only_when_it_was_measured(tier, growth, resale, label):
    assert profile.tier_label(tier, growth, resale) == label


def test_profiles_cover_only_groups_with_a_listing_in_the_asked_band(path):
    two_periods(path, 20, 20)
    response = TestClient(web.app, base_url="http://localhost:8501").get(
        "/api/profiles", params={"lo": 1_000_000_000, "hi": 1_200_000_000})
    assert [json.loads(k)[1] for k in response.json()["profiles"]] == [SEG_WARD]


def test_changing_the_horizon_changes_the_reading_and_not_the_observations(path):
    def at_station(listings):
        return [{**ad, "latitude": NEAR_HOA_HUNG[0], "longitude": NEAR_HOA_HUNG[1] + i * 0.0002}
                for i, ad in enumerate(listings)]
    scan(path, PREVIOUS, at_station(ads(20)) + ads(20, CONTROL_WARD))
    scan(path, TODAY, at_station(ads(20, price=1_045_000_000)) + ads(20, CONTROL_WARD))
    result = read()
    assert result["horizons"]["2"]["growth"] == "signal"
    assert result["horizons"]["5"]["growth"] == "basis"
    assert result["horizons"]["5"]["tier"] == "weak_resale"
    assert result["price"]["status"] == "above"
    assert set(result["horizons"]["2"]) == set(result["horizons"]["5"])
    assert "price" not in result["horizons"]["2"] and "resale" not in result["horizons"]["2"]


def test_control_for_a_ward_near_a_station_excludes_other_wards_near_stations(path):
    def at(listings, lat, lon):
        return [{**ad, "latitude": lat, "longitude": lon + i * 0.0002} for i, ad in enumerate(listings)]
    control = at(ads(20, CONTROL_WARD), 10.7938, 106.6534)
    scan(path, PREVIOUS, at(ads(20), *NEAR_HOA_HUNG) + control)
    scan(path, TODAY, at(ads(20, price=1_045_000_000), *NEAR_HOA_HUNG) + control)
    assert any("nhóm đối chứng có 0/20" in reason for reason in read()["price"]["reasons"])


def test_a_database_from_before_scans_were_recorded_still_serves_profiles(path):
    con = db.connect(path)
    from nhafinder.normalize import normalize_chotot
    db.upsert_listings(con, [normalize_chotot(ad, "sale") for ad in ads(3)], TODAY)
    con.execute("DROP TABLE scans")
    con.execute("DROP TABLE scan_listings")
    con.close()
    result = read()
    assert result["price"]["reasons"] == ["Chưa có đợt quét đầy đủ nào được lưu cho loại và khoảng giá này (0/2 kỳ 90 ngày có đợt quét)."]
    assert result["resale"]["reasons"] == ["Mới có 0/3 đợt quét đầy đủ cùng loại và khoảng giá."]


def test_rent_is_reported_beside_the_verdict(path):
    two_periods(path, 20, 20)
    rent = json.loads((FIX / "rent_house.json").read_text())["ads"][0]
    from nhafinder.normalize import normalize_chotot
    with writer(path) as con:
        db.upsert_listings(con, [normalize_chotot({**rent, "ward_name_v3": SEG_WARD, "region_name_v3": "TP Hồ Chí Minh",
                                                   "size": 70, "price": 7_000_000}, "rent")], TODAY)
    result = read()
    assert result["rent"] == ("1 tin thuê cùng xã/phường, loại và diện tích trong 30 ngày qua; "
                              "trung vị giá rao thuê 100 nghìn/m²/tháng.")
    assert result["horizons"]["5"]["tier"] == "insufficient"
