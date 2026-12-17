"""TIND-24 (phương án đã duyệt): luật kiểm trên máy và luật tính dự án vào hồ sơ khu."""
from datetime import date
from pathlib import Path

import pytest

from nhafinder.projects import evidence, osm, store

PAGE = evidence.normalize_text(
    (Path(__file__).parent / "fixtures/projects/tphcm-chinhphu-metro-2026-10-03.txt").read_text(encoding="utf-8"))
# Câu thật của tphcm.chinhphu.vn ngày 3/10/2026, có bốn mốc mà chỉ một là mốc khai thác của dự án.
FOUR_DATES = ("Theo kế hoạch, máy đào hầm TBM đầu tiên dự kiến bắt đầu đào vào tháng 10/2027. Các nhà ga dự kiến hoàn thành "
              "kết cấu chính vào tháng 3/2029; dự án hoàn tất lắp đặt đường ray vào cuối năm 2029, nghiệm thu, bàn giao và "
              "đưa vào khai thác cuối năm 2030.")
BUILDING = "Song song với việc chuẩn bị các dự án mới, TPHCM đang đẩy nhanh thi công tuyến metro số 2 Bến Thành - Tham Lương."
PLANNED = ("Theo kế hoạch, 3 dự án được tập trung hoàn thiện thủ tục để trình phê duyệt trong tháng 12/2026 và khởi công "
           "cuối năm.")


@pytest.mark.parametrize("url, tier", [
    ("https://tphcm.chinhphu.vn/chuan-bi-khoi-cong.htm", "A"),
    ("https://baochinhphu.vn/bai.htm", "A"),
    ("https://dongnai.gov.vn/vi/news/tin", "A"),
    ("http://sxd.hanoi.gov.vn/tin", "A"),
    ("https://vnexpress.net/bai.html", "B"),
    ("https://e.vnexpress.net/bai.html", "B"),
    ("https://baodautu.vn/bai.html", "B"),
    ("https://batdongsan.com.vn/tin", "C"),
    ("https://gov.vn.tin-nha-dat.com/bai", "C"),
    ("https://fakechinhphu.vn/bai", "C"),
    ("https://vnexpress.net@moigioi.vn/bai", "C"),
    ("ftp://dongnai.gov.vn/bai", "C"),
])
def test_source_tier_follows_the_domain(url, tier):
    assert evidence.source_tier(url) == tier


@pytest.mark.parametrize("phrase, day", [
    ("quý 3/2027", date(2027, 9, 30)),
    ("quý III năm 2027", date(2027, 9, 30)),
    ("cuối quý II/2027", date(2027, 6, 30)),
    ("cuối năm 2030", date(2030, 12, 31)),
    ("năm 2028", date(2028, 12, 31)),
    ("2028-2029", date(2029, 12, 31)),
    ("tháng 2/2028", date(2028, 2, 29)),
    ("tháng 6 năm 2027", date(2027, 6, 30)),
    ("30/4/2028", date(2028, 4, 30)),
    ("ngày 2 tháng 9 năm 2027", date(2027, 9, 2)),
    ("đầu năm 2029", date(2029, 3, 31)),
    ("6 tháng đầu năm 2027", date(2027, 6, 30)),
    ("cuối năm nay", None),
    ("31/2/2027", None),
])
def test_milestone_phrase_becomes_the_last_day_it_can_mean(phrase, day):
    assert evidence.parse_milestone(phrase) == day


@pytest.mark.parametrize("phrase, day", [
    ("cuối năm 2030", date(2030, 12, 31)),
    ("tháng 10/2027", None),   # bắt đầu đào hầm
    ("tháng 3/2029", None),    # xong kết cấu nhà ga
    ("cuối năm 2029", None),   # xong lắp ray
])
def test_only_the_operating_date_of_a_real_official_sentence_is_a_milestone(phrase, day):
    assert evidence.check_milestone(phrase, FOUR_DATES, PAGE)[0] == day


def test_a_groundbreaking_date_is_not_a_milestone():
    quote = "Tuyến dài 11,3 km, gồm 10 ga ngầm, 1 ga trên cao và 1 depot, tổng mức đầu tư khoảng 55.179 tỷ đồng, khởi công ngày 15/1/2026."
    assert evidence.check_milestone("15/1/2026", quote, PAGE) == (None, "mốc trong câu là mốc khởi công hoặc thủ tục")


def test_a_quote_the_model_rewrote_is_dropped():
    rewritten = FOUR_DATES.replace("cuối năm 2030", "cuối năm 2028")
    assert evidence.check_milestone("cuối năm 2028", rewritten, PAGE) == (None, "câu trích không có trong trang")


def test_a_year_that_is_not_in_the_quote_is_dropped():
    assert evidence.check_milestone("cuối năm 2027", FOUR_DATES, PAGE) == (None, "cụm mốc không nằm trong câu trích")


def test_quotes_match_across_unicode_forms_and_line_breaks():
    import unicodedata
    broken = unicodedata.normalize("NFD", BUILDING).replace(" ", "\n ", 3)
    assert evidence.quote_in_page(broken, PAGE)


@pytest.mark.parametrize("value, quote, accepted", [
    ("construction", BUILDING, "construction"),
    ("construction", PLANNED, None),
    ("operating", FOUR_DATES, None),
    ("operating", "Metro số 1 Bến Thành - Suối Tiên, trung bình mỗi ngày phục vụ khoảng 70.000 hành khách", None),
    ("proposed", PLANNED, "proposed"),
    ("finished", BUILDING, None),
])
def test_a_counted_status_needs_words_that_say_so(value, quote, accepted):
    assert evidence.check_status(value, quote, PAGE) == accepted


def test_extraction_keeps_verified_fields_and_drops_the_rest():
    raw = {"projects": [
        {"name": {"value": "Metro số 2 Bến Thành - Tham Lương", "quote": BUILDING}, "type": "metro",
         "status": {"value": "construction", "quote": BUILDING},
         "milestone": {"value": "cuối năm 2029", "quote": FOUR_DATES},
         "access_points": [
             {"name": "Bà Quẹo", "kind": "station",
              "quote": "Đến nay, công tác phân luồng giao thông đã hoàn thành tại 5 ga ST04, ST05, ST06, ST09 và ST10."},
             {"name": "Phạm Văn Hai", "kind": "station", "quote": "Tại ga ST06 - Phạm Văn Hai, tường dẫn đã thi công 101,5/280 m, đạt khoảng 36,3%;"}],
         "bad_news": [{"quote": "Dự án đội vốn 20.000 tỷ đồng."}]},
        {"name": {"value": "Metro số 99", "quote": "Metro số 99 sẽ chạy năm 2027"}, "type": "metro"},
    ]}
    found = evidence.checked_fields(raw, PAGE)
    assert [f["name"] for f in found] == ["Metro số 2 Bến Thành - Tham Lương"]
    assert [(field, value) for field, value, _ in found[0]["fields"]] == [
        ("name", "Metro số 2 Bến Thành - Tham Lương"), ("status", "construction"), ("station", "Phạm Văn Hai")]
    assert found[0]["dropped"] == ["mốc: mốc trong câu là mốc xong một hạng mục", "tên ga hoặc nút giao", "tin xấu"]


@pytest.mark.parametrize("raw", [None, [], {"projects": "không"}, {"projects": [None, {"name": "x"}]}, {}])
def test_a_malformed_model_answer_yields_no_projects(raw):
    assert evidence.checked_fields(raw, PAGE) == []


# --- Gộp dự án ---

@pytest.mark.parametrize("a, b", [
    ("Dự án đường Vành đai 3 TP.HCM", "Vành đai III Thành phố Hồ Chí Minh"),
    ("Dự án đầu tư xây dựng cao tốc Biên Hòa - Vũng Tàu", "Cao tốc Biên Hòa – Vũng Tàu"),
])
def test_two_articles_naming_one_project_get_one_key(a, b):
    assert store.name_key(a) == store.name_key(b)


@pytest.mark.parametrize("a, b", [
    ("Vành đai 4 TP.HCM", "Vành đai 4 Hà Nội"),
    ("Vành đai 3 TP.HCM", "Vành đai 4 TP.HCM"),
    ("Metro số 2 Bến Thành - Tham Lương", "Metro số 1 Bến Thành - Suối Tiên"),
])
def test_different_projects_keep_different_keys(a, b):
    assert store.name_key(a) != store.name_key(b)


OFFICIAL = [{"id": "hcm-metro-2-ben-thanh-tham-luong", "name": "Metro số 2 TP.HCM (Bến Thành – Tham Lương)"}]


@pytest.mark.parametrize("name, kind, province, expected", [
    ("Tuyến metro số 2 Bến Thành - Tham Lương", "metro", "TP Hồ Chí Minh", "hcm-metro-2-ben-thanh-tham-luong"),
    ("Đường sắt đô thị số 2", "metro", "TP Hồ Chí Minh", "hcm-metro-2-ben-thanh-tham-luong"),
    ("Đường sắt đô thị số 2", "metro", "Hà Nội", None),
    ("Metro số 1 Bến Thành - Suối Tiên", "metro", "TP Hồ Chí Minh", None),
])
def test_metro_2_articles_map_to_the_hand_checked_project(name, kind, province, expected):
    assert store.official_id_for(name, kind, province, None, OFFICIAL) == expected


def test_a_same_as_id_the_model_invented_is_ignored():
    found = {"name": "Cao tốc Gia Nghĩa - Chơn Thành", "kind": "expressway", "same_as": "ma-khong-co"}
    assert store.project_id_for(found, "Đồng Nai", {}, OFFICIAL) == "cao-toc-gia-nghia-chon-thanh"


# --- Toạ độ ---

# Trích từ bản OSM Việt Nam của Geofabrik ngày 17/12/2026, đúng dạng osm.extract trả về.
POINTS = [
    {"kind": "station", "names": ["bến thành"], "lat": 10.770985, "lon": 106.697873, "osm": "https://www.openstreetmap.org/way/1162981728"},
    {"kind": "station", "names": ["cát linh"], "lat": 21.02838, "lon": 105.827276, "osm": "https://www.openstreetmap.org/node/11176220549"},
    {"kind": "interchange", "names": ["dầu giây"], "lat": 10.94247, "lon": 107.165233, "osm": "https://www.openstreetmap.org/way/1162683513"},
]


@pytest.mark.parametrize("kind, name, province, found", [
    ("station", "ga Bến Thành", "TP Hồ Chí Minh", True),
    ("interchange", "nút giao Dầu Giây", "Đồng Nai", True),
    ("station", "Cát Linh", "TP Hồ Chí Minh", False),   # cùng tên nhưng ở Hà Nội
    ("interchange", "Bến Thành", "TP Hồ Chí Minh", False),   # ga không phải nút giao
    ("station", "Ben Thanh", "TP Hồ Chí Minh", False),   # không đoán tên mất dấu
])
def test_a_coordinate_comes_only_from_an_osm_point_of_that_name_kind_and_province(kind, name, province, found):
    assert (osm.locate(kind, name, province, POINTS) is not None) is found


def test_one_name_at_two_places_in_a_province_gets_no_coordinate():
    twin = {**POINTS[2], "lat": 11.20, "osm": "https://www.openstreetmap.org/way/2"}
    assert osm.locate("interchange", "Dầu Giây", "Đồng Nai", [*POINTS, twin]) is None


# --- Năm điều kiện ---

TODAY = date(2026, 12, 17)
URL = "https://dongnai.gov.vn/vi/news/cao-toc"


def row(field, value, *, tier="A", published=date(2026, 11, 2), url=URL):
    return {"run_id": 1, "project_id": "p", "province": "Đồng Nai", "url": url, "title": "Tiến độ", "tier": tier,
            "published": published, "checked": TODAY, "field": field, "value": value, "quote": f"{field}: {value}"}


FULL = [row("status", "construction"), row("milestone", "2028-12-31"), row("interchange", "Dầu Giây")]
POINT = [{"kind": "interchange", "name": "Dầu Giây", "lat": 10.94247, "lon": 107.165233, "osm": "https://www.openstreetmap.org/way/1162683513"}]


def resolve(rows, points=POINT, kind="expressway", project_id="p", official=()):
    return store.resolve(project_id, "Cao tốc", kind, rows, points, TODAY, set(official))


def test_a_project_meeting_all_five_conditions_is_counted():
    p = resolve(FULL)
    assert (p["counted"], p["reasons"]) == (True, [])


@pytest.mark.parametrize("rows, points, reason", [
    ([{**r, "tier": "B"} for r in FULL], POINT, "Chỉ có nguồn báo chí, chưa có nguồn chính thức."),
    (FULL[1:], POINT, "Chưa có câu trích chính thức nói rõ đang thi công hay đang khai thác."),
    ([row("status", "approved"), *FULL[1:]], POINT, "Nguồn chính thức mới nhất nói dự án đang ở mức: đã duyệt, chưa khởi công."),
    ([FULL[0], FULL[2]], POINT, "Chưa có mốc hoàn thành hoặc khai thác từ nguồn chính thức."),
    ([FULL[0], row("milestone", "2026-06-30"), FULL[2]], POINT, "Đã quá mốc 30/6/2026 mà chưa có nguồn xác nhận khai thác."),
    (FULL[:2], [], "Nguồn chính thức chưa nêu tên nút giao nào của dự án."),
    (FULL, [], "Chưa tìm được toạ độ trên bản đồ OSM cho nút giao: Dầu Giây."),
], ids=["press-only", "no-status", "not-started", "no-milestone", "milestone-passed", "no-point-named", "no-coordinate"])
def test_each_missing_condition_keeps_the_project_out_and_says_why(rows, points, reason):
    p = resolve(rows, points)
    assert (p["counted"], p["reasons"]) == (False, [reason])


def test_an_operating_project_with_a_past_milestone_is_counted():
    assert resolve([row("status", "operating"), row("milestone", "2026-06-30"), FULL[2]])["counted"]


@pytest.mark.parametrize("kind", ["airport", "port", "industrial_park", "urban_area"])
def test_context_kinds_are_never_counted(kind):
    p = resolve(FULL, kind=kind)
    assert not p["counted"] and "chỉ là bối cảnh" in p["reasons"][0]


def test_the_hand_checked_project_is_never_counted_from_automatic_evidence():
    p = resolve(FULL, project_id="hcm-metro-2", official=["hcm-metro-2"])
    assert p["reasons"] == ["Dự án này đã có bản kiểm tay; hồ sơ khu dùng bản kiểm tay."]


def test_the_newest_official_source_decides_and_older_ones_stay_visible():
    rows = [*FULL, row("milestone", "2030-12-31", published=date(2026, 12, 10), url=URL + "-moi"),
            row("milestone", "2027-12-31", tier="B", published=date(2026, 12, 15), url="https://vnexpress.net/bai.html")]
    p = resolve(rows)
    assert p["milestone"] == "2030-12-31"
    assert sorted((o["label"], o["tier"]) for o in p["other"]) == [("Mốc 31/12/2027", "B"), ("Mốc 31/12/2028", "A")]


def test_milestone_history_counts_how_often_the_date_moved_back():
    rows = [FULL[0], FULL[2],
            row("milestone", "2028-12-31", published=date(2025, 3, 1)),
            row("milestone", "2028-12-31", published=date(2025, 9, 1), url=URL + "-2"),
            row("milestone", "2029-12-31", published=date(2026, 4, 1), url=URL + "-3"),
            row("milestone", "2030-12-31", published=date(2026, 11, 1), url=URL + "-4")]
    p = resolve(rows)
    assert [h["date"] for h in p["history"]] == ["2028-12-31", "2029-12-31", "2030-12-31"]
    assert p["delays"] == 2


def test_a_newer_official_pause_stops_counting():
    p = resolve([*FULL, row("status", "paused", published=date(2026, 12, 10))])
    assert p["reasons"] == ["Nguồn chính thức mới nhất nói dự án đang ở mức: tạm dừng."]


def test_two_statuses_published_the_same_day_take_the_less_favourable():
    assert resolve([*FULL, row("status", "approved")])["status"] == "approved"


def test_a_page_without_a_date_does_not_override_a_dated_one():
    assert resolve([*FULL, row("status", "operating", published=None)])["status"] == "construction"


def test_a_station_name_does_not_make_an_expressway_countable():
    p = resolve([*FULL[:2], row("station", "Bến Thành")], [])
    assert p["reasons"] == ["Nguồn chính thức chưa nêu tên nút giao nào của dự án."]


def test_whats_new_names_new_projects_and_changed_milestones():
    before = [resolve(FULL)]
    after = [resolve([*FULL, row("milestone", "2030-12-31", published=date(2026, 12, 10))]),
             store.resolve("q", "Cầu Cát Lái", "bridge", [row("status", "approved")], [], TODAY, set())]
    assert store.changes(before, after, "Đồng Nai") == [
        "Cao tốc: mốc đổi từ 31/12/2028 sang 31/12/2030.", "Dự án mới: Cầu Cát Lái."]
    assert store.changes(before, after, "Hà Nội") == []
