"""Cơ sở dữ liệu DuckDB. Chỉ có cột thông tin tin rao; không có cột người đăng."""
from __future__ import annotations

from datetime import date

import duckdb

from .config import DATA_DIR, DB_PATH
from .projects.store import SCHEMA as PROJECT_SCHEMA

SCHEMA = """
CREATE TABLE IF NOT EXISTS listings (
    source VARCHAR, listing_id BIGINT, kind VARCHAR, ptype VARCHAR,
    price BIGINT, original_price BIGINT, size DOUBLE,
    lat DOUBLE, lon DOUBLE, province VARCHAR, ward VARCHAR, old_district VARCHAR,
    legal_code INTEGER, legal VARCHAR, rooms INTEGER,
    orig_list_time TIMESTAMP, list_time TIMESTAMP, url VARCHAR,
    first_seen DATE, last_seen DATE, active BOOLEAN,
    PRIMARY KEY (source, listing_id)
);
CREATE TABLE IF NOT EXISTS snapshots (
    source VARCHAR, listing_id BIGINT, snap_date DATE, price BIGINT,
    PRIMARY KEY (source, listing_id, snap_date)
);
CREATE TABLE IF NOT EXISTS poi (kind VARCHAR, name VARCHAR, lat DOUBLE, lon DOUBLE,
    status VARCHAR, year_done INTEGER, origin VARCHAR);
CREATE TABLE IF NOT EXISTS population (lat DOUBLE, lon DOUBLE, pop DOUBLE);
CREATE TABLE IF NOT EXISTS update_log (run_at TIMESTAMP, note VARCHAR, band_lo BIGINT, band_hi BIGINT);
ALTER TABLE update_log ADD COLUMN IF NOT EXISTS band_lo BIGINT;
ALTER TABLE update_log ADD COLUMN IF NOT EXISTS band_hi BIGINT;
CREATE TABLE IF NOT EXISTS scans (
    scan_id BIGINT PRIMARY KEY, scan_date DATE, ptype VARCHAR,
    band_lo BIGINT, band_hi BIGINT, complete BOOLEAN
);
CREATE TABLE IF NOT EXISTS scan_listings (
    scan_id BIGINT, listing_id BIGINT, price BIGINT, size DOUBLE,
    lat DOUBLE, lon DOUBLE, province VARCHAR, ward VARCHAR, orig_list_time TIMESTAMP
);
"""

LISTING_COLUMNS = [
    "source", "listing_id", "kind", "ptype", "price", "original_price", "size",
    "lat", "lon", "province", "ward", "old_district", "legal_code", "legal", "rooms",
    "orig_list_time", "list_time", "url",
]


def connect(path=DB_PATH, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path), read_only=read_only)
    if not read_only:
        con.execute(SCHEMA + PROJECT_SCHEMA)
    return con


def upsert_listings(con, rows: list[dict], today: date) -> None:
    """Ghi tin và chụp giá ngày `today`. Tin đã có giữ nguyên first_seen."""
    for r in rows:
        vals = [r[c] for c in LISTING_COLUMNS]
        con.execute(
            f"""INSERT INTO listings ({", ".join(LISTING_COLUMNS)}, first_seen, last_seen, active)
                VALUES ({", ".join("?" * len(LISTING_COLUMNS))}, ?, ?, TRUE)
                ON CONFLICT (source, listing_id) DO UPDATE SET
                  price=excluded.price, original_price=excluded.original_price,
                  old_district=excluded.old_district,
                  size=excluded.size, list_time=excluded.list_time,
                  legal_code=excluded.legal_code, legal=excluded.legal,
                  last_seen=excluded.last_seen, active=TRUE""",
            vals + [today, today],
        )
        con.execute(
            """INSERT INTO snapshots VALUES (?, ?, ?, ?)
               ON CONFLICT (source, listing_id, snap_date) DO UPDATE SET price=excluded.price""",
            [r["source"], r["listing_id"], today, r["price"]],
        )


def record_scan(con, today: date, ptype: str, price_lo: int, price_hi: int, complete: bool,
                seen: list[dict]) -> None:
    """Lưu một đợt quét tin bán cùng mọi mã tin nguồn đã trả về.

    `seen` gồm cả tin thiếu trường hoặc có giá ngoài khoảng: bỏ chúng thì lượt sau sẽ đọc
    nhầm một tin vẫn còn rao thành tin không còn thấy.
    """
    scan_id = con.execute("SELECT coalesce(max(scan_id), 0) + 1 FROM scans").fetchone()[0]
    con.execute("INSERT INTO scans VALUES (?, ?, ?, ?, ?, ?)",
                [scan_id, today, ptype, price_lo, price_hi, complete])
    rows = {r["listing_id"]: r for r in seen}
    if rows:
        con.executemany(
            "INSERT INTO scan_listings VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [[scan_id, i, r.get("price"), r.get("size"), r.get("lat"), r.get("lon"),
              r.get("province"), r.get("ward"), r.get("orig_list_time")] for i, r in rows.items()])


def mark_gone(con, source: str, ptype: str, price_lo: int, price_hi: int, today: date) -> int:
    """Tin bán trong khoảng giá vừa quét đầy đủ mà không còn thấy → coi là đã gỡ."""
    n = con.execute(
        """SELECT count(*) FROM listings WHERE source=? AND kind='sale' AND ptype=? AND active
           AND price BETWEEN ? AND ? AND last_seen < ?""",
        [source, ptype, price_lo, price_hi, today],
    ).fetchone()[0]
    con.execute(
        """UPDATE listings SET active=FALSE WHERE source=? AND kind='sale' AND ptype=? AND active
           AND price BETWEEN ? AND ? AND last_seen < ?""",
        [source, ptype, price_lo, price_hi, today],
    )
    return n


def counts_by_province_type(con, rent_since: date | None = None):
    """Tin bán đang rao và tin thuê thấy từ `rent_since` (tin thuê không có cơ chế "đã gỡ")."""
    return con.execute(
        """SELECT province, ptype, kind, count(*) AS n FROM listings
           WHERE active AND (kind = 'sale' OR ? IS NULL OR last_seen >= ?)
           GROUP BY ALL ORDER BY province, ptype, kind""",
        [rent_since, rent_since],
    ).fetchall()
