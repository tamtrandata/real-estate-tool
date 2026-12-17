"""TIND-19: cập nhật CLI giữ chức năng đánh dấu tin không thấy, web không coi đó là đã bán."""
import json
from datetime import date

from nhafinder import db, web
from nhafinder.update import run_update
from fastapi.testclient import TestClient
from conftest import FIX, load_fixture


class ScanWithoutOne:
    last_complete = True

    def __init__(self, missing):
        self.missing = missing

    def pages(self, params, max_pages=None):
        if params['cg'] == 1020 and params['st'] == 's':
            ads = json.loads((FIX / 'sale_house.json').read_text())['ads']
            yield [a for a in ads if a.get('list_id') != self.missing]


def test_missing_listing_stays_visible_with_caveat(tmp_path, monkeypatch):
    path = tmp_path / 'sample.duckdb'
    con = db.connect(path)
    rows = load_fixture('sale_house.json', 'sale')
    db.upsert_listings(con, rows, date(2026, 12, 14))
    missing = rows[0]['listing_id']
    run_update(con, 1_000_000_000, client=ScanWithoutOne(missing), today=date(2026, 12, 15), log=lambda _: None)
    assert con.execute('SELECT active FROM listings WHERE listing_id=?', [missing]).fetchone() == (False,)
    con.close()
    monkeypatch.setattr(web, 'DB_PATH', path)
    listings = TestClient(web.app, base_url='http://localhost:8501').get('/api/listings').json()['listings']
    assert next(a for a in listings if a['id'] == missing)['previously_missing'] is True
