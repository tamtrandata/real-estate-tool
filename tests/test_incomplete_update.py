"""TIND-19: cập nhật lỗi không công bố dữ liệu đang dở dang."""
import json
from datetime import date

import pytest

from nhafinder import db
from nhafinder.chotot import ChototClient
from nhafinder.publication import writer
from nhafinder.update import run_update
from conftest import FIX, load_fixture


class RecordedThenEmpty:
    def __init__(self):
        self.headers = {}
        self.responses = iter([json.loads((FIX / 'sale_house.json').read_text()), {'ads': [], 'total': 291}])

    def get(self, url, params, timeout):
        payload = next(self.responses, {'ads': [], 'total': 0})
        class Response:
            status_code = 200
            def json(self):
                return payload
        return Response()


class RecordedThenMalformed(RecordedThenEmpty):
    def __init__(self):
        super().__init__()
        self.responses = iter([json.loads((FIX / 'sale_house.json').read_text()), {}])


class NoDelay:
    def wait(self):
        pass


@pytest.mark.parametrize(('session', 'error'), [(RecordedThenEmpty, 'trang rỗng'),
                                              (RecordedThenMalformed, 'thiếu dữ liệu')])
def test_incomplete_response_does_not_publish(tmp_path, session, error):
    path = tmp_path / 'sample.duckdb'
    con = db.connect(path)
    rows = load_fixture('sale_house.json', 'sale')
    db.upsert_listings(con, rows, date(2026, 12, 14))
    con.close()
    client = ChototClient(session=session(), throttle=NoDelay())
    with pytest.raises(RuntimeError, match=error):
        with writer(path) as staged:
            staged.execute('DELETE FROM listings')
            run_update(staged, 1_000_000_000, client=client, log=lambda _: None)
    con = db.connect(path, read_only=True)
    try:
        assert con.execute('SELECT count(*) FROM listings').fetchone()[0] == 200
        assert con.execute('SELECT price FROM listings WHERE listing_id=?', [rows[0]['listing_id']]).fetchone()[0] == rows[0]['price']
    finally:
        con.close()
