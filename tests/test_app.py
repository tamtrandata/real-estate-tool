"""Nguồn ý định: Xong khi 2, 3, 4, 5 qua trang Streamlit thật (AppTest), dữ liệu mẫu thật."""
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from nhafinder import config, db
from conftest import TODAY, load_fixture

APP = str(Path(config.ROOT) / "nhafinder" / "app.py")


@pytest.fixture
def app(tmp_path, monkeypatch):
    path = tmp_path / "t.duckdb"
    con = db.connect(path)
    for name, kind in [("sale_house.json", "sale"), ("sale_apt.json", "sale"),
                       ("rent_house.json", "rent"), ("rent_apt.json", "rent")]:
        db.upsert_listings(con, load_fixture(name, kind), TODAY)
    con.close()
    monkeypatch.setattr(config, "DB_PATH", path)
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    assert not at.exception
    return at


def frames(at):
    return {tuple(df.value.columns)[:2]: df.value for df in at.dataframe}


def listing_table(at):
    return next(df.value for df in at.dataframe if "Giá (VND)" in df.value.columns and "Vì sao" in df.value.columns)


def area_table(at):
    return next(df.value for df in at.dataframe if "Xã/phường" in df.value.columns and "Số tin" in df.value.columns)


def test_one_billion_lists_only_band_prices_with_all_columns(app):
    t = listing_table(app)
    assert len(t) > 0
    assert t["Giá (VND)"].between(800_000_000, 1_200_000_000).all()
    for col in ("Điểm", "Thanh khoản", "Cho thuê", "Vì sao", "Độ tin cậy", "Diện tích (m²)",
                "Giá/m² so với trung vị khu", "Sổ", "Tin gốc"):
        assert col in t.columns
    assert t["Tin gốc"].str.startswith("https://www.chotot.com/").all()
    a = area_table(app)
    assert {"Điểm", "Thanh khoản", "Cho thuê", "Vì sao", "Độ tin cậy"} <= set(a.columns)


def test_type_filter_narrows_listings(app):
    app.multiselect(key="ptypes").set_value(["apartment"]).run()
    assert set(listing_table(app)["Loại"]) == {"Chung cư"}


def test_slider_changes_area_order_immediately(app):
    app.slider(key="liq").set_value(100).run()
    first = area_table(app)[["Xã/phường", "Loại", "Diện tích"]].values.tolist()
    app.slider(key="liq").set_value(0).run()
    second = area_table(app)[["Xã/phường", "Loại", "Diện tích"]].values.tolist()
    assert first != second


def test_origin_and_radius_filter(app):
    before = len(listing_table(app))
    app.text_input(key="olat").set_value("10.7721")
    app.text_input(key="olon").set_value("106.6980").run()
    app.number_input(key="max_km").set_value(10).run()
    after = len(listing_table(app))
    assert 0 < after < before


def test_empty_database_shows_how_to_update(tmp_path, monkeypatch):
    path = tmp_path / "empty.duckdb"
    db.connect(path).close()
    monkeypatch.setattr(config, "DB_PATH", path)
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception and "Chưa có dữ liệu" in at.info[0].value
