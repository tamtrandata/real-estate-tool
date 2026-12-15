"""Nguồn ý định: Xong khi 2, 3, 4, 5 qua trang Streamlit thật (AppTest), dữ liệu mẫu thật; và yêu cầu một màn hình
của TIND-9: không tab, nhấn bản đồ/dòng khu/dòng tin thì các phần khác đổi theo, nút kiểu bản đồ."""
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
    """Bảng «Từng tin»: có đủ cột trong dữ liệu dù trang chỉ hiện vài cột (column_order)."""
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


def test_missing_database_shows_how_to_update(tmp_path, monkeypatch):
    path = tmp_path / "never-created.duckdb"
    monkeypatch.setattr(config, "DB_PATH", path)
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception and "Chưa có dữ liệu" in at.info[0].value


def test_page_has_no_tabs_and_both_tables_share_the_screen(app):
    assert len(app.tabs) == 0
    assert len(app.dataframe) == 2  # khu vực + từng tin, cùng một màn hình
    assert {"Giá/m² so với trung vị khu", "Sổ", "Tin gốc"} <= set(listing_table(app).columns)


def select_rows(at, table, rows):
    at.session_state[at.session_state["_keys"][table]] = {"selection": {"rows": rows, "columns": [], "cells": []}}
    at.run()
    assert not at.exception


def click_dot(at, listing_id):
    """Nhấn đúng tọa độ của tin, như streamlit-folium báo khi nhấn một chấm."""
    con = db.connect(config.DB_PATH, read_only=True)
    lat, lon = con.execute("SELECT lat, lon FROM listings WHERE listing_id = ?", [listing_id]).fetchone()
    con.close()
    at.session_state[at.session_state["_map_key"]] = {"last_object_clicked": {"lat": lat, "lng": lon}}
    at.run()
    assert not at.exception


def detail_text(at):
    return " ".join(m.value for m in at.markdown)


def test_clicking_a_dot_selects_its_ward_and_updates_both_tables_and_detail(app):
    full = listing_table(app)
    target = app.session_state["_list_ids"][3]
    assert app.session_state["sel"]["ward"] is None
    row = full.iloc[3]
    click_dot(app, target)
    sel = app.session_state["sel"]
    assert sel["ward"] == (row["Tỉnh"], row["Xã/phường"]) and sel["lid"] == target
    ward_list = listing_table(app)
    assert 0 < len(ward_list) < len(full)
    assert (ward_list["Xã/phường"] == row["Xã/phường"]).all()
    assert (area_table(app)["Xã/phường"] == row["Xã/phường"]).all()
    assert row["Xã/phường"] in detail_text(app)


def test_clicking_an_area_row_narrows_by_type_and_size_and_shows_best_listing(app):
    select_rows(app, "area", [0])
    cell = area_table(app).iloc[0]
    sel = app.session_state["sel"]
    assert sel["cell"] is not None and sel["ward"][1] == cell["Xã/phường"]
    lst = listing_table(app)
    assert len(lst) == cell["Số tin"]
    assert set(lst["Loại"]) == {cell["Loại"]}
    best = lst["Điểm"].max()  # tin điểm cao nhất của khu, đọc từ bảng đang hiện chứ không từ trạng thái của trang
    assert f"Điểm **{best:.1f}**" in detail_text(app)


def test_clicking_the_same_dot_again_after_clear_selects_it_again(app):
    target = app.session_state["_list_ids"][3]
    click_dot(app, target)
    first = app.session_state["sel"]
    assert first["ward"] is not None
    next(b for b in app.button if b.key == "clear_btn").click().run()
    assert app.session_state["sel"]["ward"] is None
    click_dot(app, target)
    assert app.session_state["sel"] == first


def test_blank_click_after_repeating_the_same_dot_returns_to_whole_region(app):
    target = app.session_state["_list_ids"][3]
    click_dot(app, target)
    click_dot(app, target)  # nhấn lại chấm đang chọn: lựa chọn không đổi nên khung bản đồ giữ sự kiện này
    key = app.session_state["_map_key"]
    app.session_state[key] = {**app.session_state[key], "last_clicked": {"lat": 10.7721, "lng": 106.698}}
    app.run()
    assert not app.exception and app.session_state["sel"]["ward"] is None
    assert app.text_input(key="olat").value == "10.77210"


def test_clicking_an_area_row_after_a_dot_keeps_the_ward_filtered_table(app):
    click_dot(app, app.session_state["_list_ids"][3])
    ward = app.session_state["sel"]["ward"]
    key_before = app.session_state["_keys"]["area"]
    n = len(area_table(app))
    select_rows(app, "area", [0])
    assert app.session_state["_keys"]["area"] == key_before
    assert len(area_table(app)) == n and (area_table(app)["Xã/phường"] == ward[1]).all()
    assert app.session_state["sel"]["cell"] is not None


def test_deselecting_an_area_row_chosen_from_whole_region_returns_to_whole_region(app):
    total = len(listing_table(app))
    select_rows(app, "area", [0])
    assert len(listing_table(app)) < total
    table = app.session_state["_keys"]["area"]
    select_rows(app, "area", [])
    assert app.session_state["_keys"]["area"] == table  # không dựng lại bảng, để giữ chỗ cuộn
    assert app.session_state["sel"] == {"ward": None, "cell": None, "lid": None, "via": None}
    assert len(listing_table(app)) == total


def test_empty_result_after_blank_click_offers_a_way_back(app):
    app.session_state[app.session_state["_map_key"]] = {"last_clicked": {"lat": 21.0285, "lng": 105.8542}}
    app.run()  # Hà Nội: không có tin mẫu trong 50 km
    assert not app.exception and any("Không có tin nào" in w.value for w in app.warning)
    assert [c.key for c in app.get("segmented_control")] == ["kieu", "nen"]  # nút kiểu nền không bị gỡ khi trang dừng
    next(b for b in app.button if b.label == "Bỏ chỗ tôi").click().run()
    assert app.text_input(key="olat").value == "" and len(listing_table(app)) > 0


def test_clicking_a_listing_row_keeps_the_area_table_and_shows_that_listing(app):
    areas_before = len(area_table(app))
    select_rows(app, "list", [2])
    sel = app.session_state["sel"]
    row = listing_table(app).iloc[2]
    assert sel["lid"] == app.session_state["_list_ids"][2] and sel["ward"] is None
    assert len(area_table(app)) == areas_before
    assert row["Vì sao"] in detail_text(app)


def test_clear_button_returns_to_whole_region(app):
    total = len(listing_table(app))
    select_rows(app, "area", [0])
    assert len(listing_table(app)) < total
    next(b for b in app.button if b.key == "clear_btn").click().run()
    assert app.session_state["sel"] == {"ward": None, "cell": None, "lid": None, "via": None}
    assert len(listing_table(app)) == total


def test_clicking_blank_map_sets_my_location_and_clears_selection(app):
    select_rows(app, "area", [0])
    app.session_state[app.session_state["_map_key"]] = {"last_clicked": {"lat": 10.7721, "lng": 106.698}}
    app.run()
    assert not app.exception
    assert app.text_input(key="olat").value == "10.77210" and app.text_input(key="olon").value == "106.69800"
    assert app.session_state["sel"]["ward"] is None


def test_map_style_defaults_and_follows_query_params(app):
    assert app.query_params["kieu"] == "ve_tinh" and app.query_params["nen"] == "sang"
    assert app.session_state["kieu"] == "ve_tinh" and app.session_state["nen"] == "sang"


def test_map_style_is_read_from_the_address_on_reload(app):
    fresh = AppTest.from_file(APP, default_timeout=60)
    fresh.query_params["kieu"] = "duong_xa"
    fresh.query_params["nen"] = "toi"
    fresh.run()
    assert not fresh.exception
    assert fresh.session_state["kieu"] == "duong_xa" and fresh.session_state["nen"] == "toi"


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
