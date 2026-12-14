"""Nguồn ý định: quyết định không lưu thông tin người đăng; địa chỉ theo 34 tỉnh mới."""
import json

import pytest

from nhafinder import db
from nhafinder.normalize import PROVINCES_34, legal_status, normalize_chotot, normalize_province
from conftest import FIX


def test_there_are_34_provinces():
    assert len(set(PROVINCES_34)) == 34


@pytest.mark.parametrize("raw,expected", [
    ("TP Hồ Chí Minh", "TP Hồ Chí Minh"),
    ("Thành phố Hà Nội", "Hà Nội"),
    ("Tỉnh Đồng Nai", "Đồng Nai"),
    ("TP Cần Thơ", "Cần Thơ"),
    ("Thừa Thiên Huế", "Huế"),
    ("Bình Dương", None),  # đã sáp nhập vào TP.HCM: không còn là đơn vị cấp tỉnh
    (None, None),
])
def test_province_normalization(raw, expected):
    assert normalize_province(raw) == expected


def test_seller_fields_never_reach_the_row():
    real = json.loads((FIX / "sale_house.json").read_text())["ads"][0]
    raw = {**real, "account_name": "Người đăng thử", "account_oid": "abc123", "account_id": 42,
           "phone": "0900000000", "full_name": "Người đăng thử", "body": "Gọi 0900000000",
           "subject": "Bán nhà", "seller_info": {"name": "x"}}
    row = normalize_chotot(raw, "sale")
    assert set(row) == set(db.LISTING_COLUMNS)
    assert "0900000000" not in json.dumps(row, default=str)
    assert "Người đăng thử" not in json.dumps(row, ensure_ascii=False, default=str)


def test_real_ad_maps_to_new_admin_units_and_link():
    ad = json.loads((FIX / "sale_house.json").read_text())["ads"][0]
    row = normalize_chotot(ad, "sale")
    assert row["province"] == "TP Hồ Chí Minh"
    assert row["ward"] == "Xã Tân Nhựt"          # đơn vị mới, không phải "Xã Tân Kiên" (cũ)
    assert row["ptype"] == "house" and row["price"] == 930_000_000
    assert row["original_price"] == 960_000_000   # tin đã hạ 30 triệu
    assert row["url"] == "https://www.chotot.com/136141378.htm"


def test_ad_without_ward_or_price_is_dropped():
    ad = json.loads((FIX / "sale_house.json").read_text())["ads"][0]
    assert normalize_chotot({**ad, "ward_name_v3": None}, "sale") is None
    assert normalize_chotot({**ad, "price": None}, "sale") is None


@pytest.mark.parametrize("ptype,code,expected", [
    ("apartment", 6, "yes"),      # "Sổ hồng riêng"
    ("apartment", 5, "no"),       # "Hợp đồng mua bán"
    ("apartment", 2, "pending"),  # "Đang chờ sổ"
    ("house", 1, "yes"),          # "Đã có sổ"
    ("house", 4, "no"),           # "Không có sổ"
    ("house", 6, "no"),           # "Giấy tờ viết tay"
    ("land", 1, "yes"),
    ("land", 5, "no"),            # "Sổ chung / công chứng vi bằng"
    ("land", 6, "no"),            # "Giấy tờ viết tay"
    ("house", None, "unknown"),
])
def test_legal_codes_follow_chotot_labels(ptype, code, expected):
    assert legal_status(ptype, code) == expected


def test_old_district_includes_old_province_so_same_named_districts_stay_apart():
    ad = json.loads((FIX / "sale_house.json").read_text())["ads"][0]
    a = normalize_chotot({**ad, "area_name": "Huyện Châu Thành", "region_name": "Tỉnh Tiền Giang"}, "sale")
    b = normalize_chotot({**ad, "area_name": "Huyện Châu Thành", "region_name": "Tỉnh Bến Tre"}, "sale")
    assert a["old_district"] != b["old_district"]


def test_real_listings_carry_old_province_so_merged_province_districts_stay_apart():
    # Tin thật (2026-12-14): region_name là tỉnh CŨ, region_name_v3 là tỉnh mới.
    ads = json.loads((FIX / "sale_land_mekong.json").read_text())["ads"]
    rows = [normalize_chotot(a, "sale") for a in ads]
    rows = [r for r in rows if r]
    tay_ninh = {r["old_district"].rsplit(", ", 1)[1] for r in rows if r["province"] == "Tây Ninh"}
    assert tay_ninh == {"Long An", "Tây Ninh"}  # hai tỉnh cũ gộp thành Tây Ninh mới
    chau_thanh = next(r for r in rows if r["listing_id"] == 135844927)
    assert chau_thanh["province"] == "Cần Thơ"
    assert chau_thanh["old_district"] == "Huyện Châu Thành, Hậu Giang"
