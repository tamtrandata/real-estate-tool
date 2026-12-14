"""Nguồn ý định: Xong khi 1 (lệnh cập nhật in số tin theo tỉnh và loại) và khoảng giá ±20%."""
import json
from datetime import date

from nhafinder.update import budget_band, run_update
from conftest import FIX, TODAY


def test_budget_band_is_plus_minus_twenty_percent():
    assert budget_band(1_000_000_000) == (800_000_000, 1_200_000_000)


class FixtureClient:
    """Phát lại các tệp mẫu thật; thêm region_v2 (mẫu đã bỏ) để phần thu tin thuê chạy."""
    last_complete = True
    FILES = {(1010, "s"): "sale_apt.json", (1020, "s"): "sale_house.json", (1020, "u"): "rent_house.json",
             (1010, "u"): "rent_apt.json"}

    def pages(self, params, max_pages=None):
        f = self.FILES.get((params["cg"], params["st"]))
        ads = json.loads((FIX / f).read_text())["ads"] if f else []
        yield [{**a, "region_v2": 13000} for a in ads]


class EmptyClient:
    last_complete = True

    def pages(self, params, max_pages=None):
        return iter(())


def test_update_prints_counts_by_province_and_type(con):
    out = []
    summary = run_update(con, 1_000_000_000, client=FixtureClient(), today=TODAY, log=out.append)
    counts = {(p, t, k): n for p, t, k, n in summary}
    assert counts[("TP Hồ Chí Minh", "house", "sale")] == 200
    assert counts[("TP Hồ Chí Minh", "apartment", "sale")] == 35
    assert counts[("TP Hồ Chí Minh", "house", "rent")] == 198  # 200 tin, 2 trùng mã
    assert counts[("TP Hồ Chí Minh", "apartment", "rent")] == 200
    assert any("TP Hồ Chí Minh" in line and "Nhà" in line for line in out)
    prices = con.execute("SELECT min(price), max(price) FROM listings WHERE kind='sale'").fetchone()
    assert 800_000_000 <= prices[0] and prices[1] <= 1_200_000_000


def test_update_records_scanned_band(con):
    run_update(con, 1_000_000_000, client=FixtureClient(), today=TODAY, log=lambda _: None)
    assert con.execute("SELECT band_lo, band_hi FROM update_log").fetchall() == [(800_000_000, 1_200_000_000)]


def test_empty_scan_keeps_previous_listings(con):
    run_update(con, 1_000_000_000, client=FixtureClient(), today=TODAY, log=lambda _: None)
    run_update(con, 1_000_000_000, client=EmptyClient(), today=date(2026, 12, 20), log=lambda _: None)
    assert con.execute("SELECT count(*) FROM listings WHERE kind='sale' AND NOT active").fetchone()[0] == 0
