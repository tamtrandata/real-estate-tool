"""Nguồn ý định: Xong khi 6 (không có cột thông tin người đăng) và chụp hằng ngày để đo ngày rao."""
from datetime import date

from nhafinder import db
from conftest import TODAY, load_fixture

EXPECTED_COLUMNS = {
    "source", "listing_id", "kind", "ptype", "price", "original_price", "size", "lat", "lon",
    "province", "ward", "old_district", "legal_code", "legal", "rooms", "orig_list_time",
    "list_time", "url", "first_seen", "last_seen", "active",
}


def test_no_poster_columns_in_any_table(con):
    cols = {r[0]: set() for r in con.execute("SHOW TABLES").fetchall()}
    for t in cols:
        cols[t] = {r[0] for r in con.execute(f"DESCRIBE {t}").fetchall()}
    assert cols["listings"] == EXPECTED_COLUMNS
    every = set().union(*cols.values())
    assert not {c for c in every if any(w in c for w in ("phone", "account", "seller", "owner", "contact", "full_name"))}


def test_second_day_keeps_first_seen_and_adds_snapshot(con):
    rows = load_fixture("sale_house.json", "sale")[:3]
    db.upsert_listings(con, rows, date(2026, 12, 14))
    rows[0] = {**rows[0], "price": rows[0]["price"] - 50_000_000}
    db.upsert_listings(con, rows, date(2026, 12, 20))
    first = con.execute("SELECT first_seen, last_seen, price FROM listings WHERE listing_id=?",
                        [rows[0]["listing_id"]]).fetchone()
    assert first[0] == date(2026, 12, 14) and first[1] == date(2026, 12, 20)
    snaps = con.execute("SELECT price FROM snapshots WHERE listing_id=? ORDER BY snap_date",
                        [rows[0]["listing_id"]]).fetchall()
    assert [s[0] for s in snaps] == [rows[0]["price"] + 50_000_000, rows[0]["price"]]


def test_unseen_listing_in_scanned_band_is_marked_gone(con):
    rows = load_fixture("sale_house.json", "sale")[:5]
    db.upsert_listings(con, rows, date(2026, 12, 14))
    db.upsert_listings(con, rows[:4], date(2026, 12, 20))
    gone = db.mark_gone(con, "chotot", "house", 0, 10**12, date(2026, 12, 20))
    assert gone == 1
    active = con.execute("SELECT active FROM listings WHERE listing_id=?", [rows[4]["listing_id"]]).fetchone()[0]
    assert active is False
