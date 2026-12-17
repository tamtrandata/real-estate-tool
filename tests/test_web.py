"""TIND-19: web cục bộ giữ dữ liệu công bố và hiển thị tin rao, không chấm dự báo."""
from datetime import date
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from nhafinder import db, web
from nhafinder.publication import UpdateBusy, writer
from conftest import load_fixture


@pytest.fixture
def saved_db(tmp_path, monkeypatch):
    path = tmp_path / 'sample.duckdb'
    con = db.connect(path)
    rows = load_fixture('sale_house.json', 'sale')
    db.upsert_listings(con, rows, date(2026, 12, 14))
    con.execute('UPDATE listings SET active=FALSE WHERE listing_id=?', [rows[0]['listing_id']])
    con.execute("INSERT INTO update_log VALUES (now(), 'fixture', 800000000, 1200000000)")
    con.close()
    monkeypatch.setattr(web, 'DB_PATH', path)
    return path, rows


def test_web_returns_saved_asking_prices_and_coverage(saved_db):
    _, rows = saved_db
    client = TestClient(web.app, base_url='http://localhost:8501')
    response = client.get('/api/listings')
    assert response.status_code == 200
    body = response.json()
    assert len(body['listings']) == 200
    assert body['bands'] == []
    actual = next(a for a in body['listings'] if a['id'] == rows[0]['listing_id'])
    assert actual['price'] == rows[0]['price']
    assert actual['ward'] == rows[0]['ward']
    assert actual['previously_missing'] is True
    assert 'score' not in actual


def test_failed_publication_preserves_saved_data(saved_db):
    path, rows = saved_db
    with pytest.raises(RuntimeError, match='interrupted'):
        with writer(path) as con:
            con.execute('DELETE FROM listings')
            raise RuntimeError('interrupted')
    con = db.connect(path, read_only=True)
    try:
        assert con.execute('SELECT count(*) FROM listings').fetchone()[0] == 200
        assert con.execute('SELECT price FROM listings WHERE listing_id=?', [rows[0]['listing_id']]).fetchone()[0] == rows[0]['price']
    finally:
        con.close()


def test_writer_rejects_second_update_and_publishes_on_success(saved_db):
    path, rows = saved_db
    with writer(path) as con:
        con.execute('DELETE FROM listings WHERE listing_id=?', [rows[0]['listing_id']])
        with pytest.raises(UpdateBusy):
            with writer(path):
                pass
        reader = db.connect(path, read_only=True)
        try:
            assert reader.execute('SELECT count(*) FROM listings').fetchone()[0] == 200
        finally:
            reader.close()
    con = db.connect(path, read_only=True)
    try:
        assert con.execute('SELECT count(*) FROM listings').fetchone()[0] == 199
    finally:
        con.close()


def test_writer_refuses_unrecovered_wal(saved_db):
    path, rows = saved_db
    script = ("import duckdb, os, sys; c=duckdb.connect(sys.argv[1]); "
              "c.execute('UPDATE listings SET price=price+1 WHERE listing_id=?', [int(sys.argv[2])]); os._exit(0)")
    subprocess.run([sys.executable, '-c', script, str(path), str(rows[0]['listing_id'])], check=True)
    wal = path.with_name(path.name + '.wal')
    assert wal.exists()
    before = path.read_bytes(), wal.read_bytes()
    with pytest.raises(RuntimeError, match='WAL'):
        with writer(path):
            pass
    assert (path.read_bytes(), wal.read_bytes()) == before


def test_web_rejects_nonlocal_host(saved_db):
    client = TestClient(web.app, base_url='http://example.test')
    assert client.get('/api/listings').status_code == 403
