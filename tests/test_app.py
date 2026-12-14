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
    con.execute("INSERT INTO update_log VALUES (now(), 'test', 800000000, 1200000000)")
    con.close()
    monkeypatch.setattr(config, "DB_PATH", path)
    at = AppTest.from_file(APP, default_timeout=60)
    at.run()
    assert not at.exception
    return at


def listing_table(at):
    """Bảng «Từng tin» (bảng cuối); bảng trước đó là tin trong khu đang chọn."""
    tables = [df.value for df in at.dataframe if "Giá (VND)" in df.value.columns and "Vì sao" in df.value.columns]
    return tables[-1]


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


def test_missing_database_shows_how_to_update(tmp_path, monkeypatch):
    path = tmp_path / "never-created.duckdb"
    monkeypatch.setattr(config, "DB_PATH", path)
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception and "Chưa có dữ liệu" in at.info[0].value


def test_drilldown_table_has_every_listing_field(app):
    ward_table = [df.value for df in app.dataframe if "Tin gốc" in df.value.columns]
    assert len(ward_table) == 2  # bảng trong khu + bảng "Từng tin"
    for t in ward_table:
        assert {"Diện tích (m²)", "Giá/m² so với trung vị khu", "Sổ", "Tin gốc"} <= set(t.columns)


def band_warnings(at):
    return [w for w in at.warning if "chưa được cập nhật" in w.value]


def test_budget_outside_scanned_band_warns_and_scanned_band_does_not(app):
    assert not band_warnings(app)
    app.number_input(key="budget").set_value(2_000_000_000).run()
    assert band_warnings(app)


def test_update_button_streams_log_and_reloads_table(app, monkeypatch):
    new_url = "https://www.chotot.com/999000111.htm"
    assert new_url not in listing_table(app)["Tin gốc"].tolist()

    def fake_update(con, budget, tol, log):
        log("Đọc tin bán ...")
        row = {**load_fixture("sale_house.json", "sale")[0], "listing_id": 999000111,
               "url": new_url, "price": 1_000_000_000}
        db.upsert_listings(con, [row], TODAY)
        log("xong")
    monkeypatch.setattr("nhafinder.update.run_update", fake_update)
    app.sidebar.button[0].click().run()
    assert not app.exception
    assert "xong" in app.sidebar.code[0].value
    assert new_url in listing_table(app)["Tin gốc"].tolist()


def test_aborted_update_is_reported_on_next_run(app):
    app.session_state["updating"] = True  # cờ còn lại khi Streamlit dừng lượt cập nhật giữa chừng
    app.run()
    assert any("bị dừng giữa chừng" in w.value for w in app.sidebar.warning)
    app.run()
    assert not any("bị dừng giữa chừng" in w.value for w in app.sidebar.warning)


def test_update_failure_is_shown_and_old_data_kept(app, monkeypatch):
    def failing(con, budget, tol, log):
        raise RuntimeError("Chợ Tốt không trả dữ liệu: HTTP 500")
    monkeypatch.setattr("nhafinder.update.run_update", failing)
    app.sidebar.button[0].click().run()
    assert any("HTTP 500" in e.value for e in app.sidebar.error)
    assert len(listing_table(app)) > 0
