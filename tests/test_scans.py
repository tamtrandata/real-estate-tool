"""Nguồn ý định: phương án TIND-19 phần 2 — lưu phạm vi, ngày và tình trạng hoàn tất từng đợt quét."""
import json
from datetime import date

import pytest

from conftest import FIX
from nhafinder.update import run_update

DAY = date(2026, 12, 14)


ADS = json.loads((FIX / "sale_house.json").read_text())["ads"]


class HousesOnly:
    def __init__(self, complete, ads=ADS):
        self.complete, self.ads = complete, ads

    def pages(self, params, max_pages=None):
        self.last_complete = self.complete
        if params["cg"] == 1020 and params["st"] == "s":
            yield self.ads


@pytest.mark.parametrize("complete", [True, False])
def test_each_category_records_its_scope_date_and_completeness(con, complete):
    run_update(con, 1_000_000_000, client=HousesOnly(complete), today=DAY, log=lambda _: None)
    rows = con.execute("SELECT ptype, scan_date, band_lo, band_hi, complete FROM scans ORDER BY ptype").fetchall()
    # Chung cư và đất không trả tin nào: một lượt rỗng không chứng minh đã đọc hết.
    assert rows == [("apartment", DAY, 800_000_000, 1_200_000_000, False),
                    ("house", DAY, 800_000_000, 1_200_000_000, complete),
                    ("land", DAY, 800_000_000, 1_200_000_000, False)]


def test_a_scan_keeps_every_listing_id_the_source_returned(con):
    ads = [{**ADS[0], "price": 1_500_000_000}, {**ADS[1], "ward_name_v3": None}, *ADS[2:]]
    run_update(con, 1_000_000_000, client=HousesOnly(True, ads), today=DAY, log=lambda _: None)
    stored = {r[0] for r in con.execute("SELECT listing_id FROM scan_listings").fetchall()}
    assert stored == {a["list_id"] for a in ads}
