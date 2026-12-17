"""TIND-24: cập nhật dự án giữ dữ liệu khi lỗi và chỉ gửi nội dung công khai."""
import hashlib
import json
import threading
from contextlib import contextmanager
from datetime import date
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from nhafinder import db, profile, web
from nhafinder.projects import deepseek, evidence, run
from nhafinder.publication import UpdateBusy, writer

FIXTURE = json.loads((Path(__file__).parent / 'fixtures/projects/deepseek-bien-hoa-vung-tau.json').read_text())
KEY = 'test-deepseek-key-never-persist'


@contextmanager
def local_api(fail_chat=False):
    requests = []
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
            requests.append((self.path, body, self.headers.get('Authorization')))
            if self.path == '/v1/tools/search':
                data = {'results': [FIXTURE['page']]}
                code = 200
            elif fail_chat:
                data, code = {'error': {'message': 'Insufficient Balance'}}, 402
            else:
                data, code = {'choices': [{'message': {'content': json.dumps(FIXTURE['result'], ensure_ascii=False)}}],
                              'usage': {'prompt_tokens': 300, 'completion_tokens': 200}}, 200
            raw = json.dumps(data).encode()
            self.send_response(code)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
        def log_message(self, *args):
            pass
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever)
    thread.start()
    try:
        yield f'http://127.0.0.1:{server.server_port}', requests
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def settings(url):
    return deepseek.Settings(KEY, url, KEY, url, 'deepseek-flash', deepseek.PEAK_PRICES['deepseek-flash'])


def test_recorded_deepseek_response_checks_the_real_page():
    page = FIXTURE['page']
    text = (page['title'] + '\n' + page['content'])[:run.PAGE_CHARS]
    result = evidence.checked_fields(FIXTURE['result'], text)
    assert [p['name'] for p in result] == ['Cao tốc Biên Hòa - Vũng Tàu']
    assert not any(field == 'milestone' for field, _, _ in result[0]['fields'])


def test_low_cap_prevents_the_request(tmp_path):
    with local_api() as (url, calls):
        client = deepseek.Client(settings(url), 0.0001, tmp_path, '2026-12-17')
        with pytest.raises(deepseek.CapReached):
            client.search('tiến độ dự án Đồng Nai lang:vi')
        assert calls == []
        assert client.usage.cost_usd == 0


def test_missing_key_is_explained_without_using_keychain(monkeypatch):
    monkeypatch.delenv('DEEPSEEK_API_KEY', raising=False)
    monkeypatch.setattr(deepseek.shutil, 'which', lambda _: None)
    with pytest.raises(deepseek.ApiError, match='Chưa có khoá DeepSeek'):
        deepseek.load_settings()


def test_402_does_not_publish_partial_update_or_leak_key(tmp_path, monkeypatch):
    path = tmp_path / 'saved.duckdb'
    db.connect(path).close()
    before = hashlib.sha256(path.read_bytes()).hexdigest()
    monkeypatch.setattr(run, 'queries', lambda province, after: ['tiến độ cao tốc Đồng Nai lang:vi'])
    monkeypatch.setattr(run.osm, 'load', lambda *args: [])
    messages = []
    with local_api(fail_chat=True) as (url, calls):
        with pytest.raises(deepseek.ApiError, match='402'):
            with writer(path) as con:
                run.update_province(con, 'Đồng Nai', 0.50, date(2026, 12, 17), messages.append, tmp_path / 'cache', settings(url))
    assert [c[0] for c in calls] == ['/v1/tools/search', '/chat/completions']
    assert calls[0][1]['query'] == 'tiến độ cao tốc Đồng Nai lang:vi'
    sent = calls[1][1]['messages'][1]['content']
    assert FIXTURE['page']['title'] in sent
    assert FIXTURE['page']['content'][:500] in sent
    assert KEY not in json.dumps(calls[1][1], ensure_ascii=False)
    assert all(auth == 'Bearer ' + KEY for _, _, auth in calls)
    assert hashlib.sha256(path.read_bytes()).hexdigest() == before
    assert KEY not in '\n'.join(messages)
    assert all(KEY.encode() not in f.read_bytes() for f in tmp_path.rglob('*') if f.is_file())


def test_one_writer_prevents_a_second_publication(tmp_path):
    path = tmp_path / 'saved.duckdb'
    with writer(path):
        with pytest.raises(UpdateBusy):
            with writer(path):
                pass


def test_successful_update_uses_recorded_public_page_and_respects_cap(tmp_path, monkeypatch):
    path = tmp_path / 'saved.duckdb'
    monkeypatch.setattr(run, 'queries', lambda province, after: ['tiến độ cao tốc Đồng Nai lang:vi'])
    monkeypatch.setattr(run.osm, 'load', lambda *args: [])
    messages = []
    with local_api() as (url, calls):
        with writer(path) as con:
            result = run.update_province(con, 'Đồng Nai', 0.50, date(2026, 12, 17), messages.append, tmp_path / 'cache', settings(url))
    assert 0 < result['usage'].cost_usd < 0.50
    assert [p['name'] for p in result['projects']] == ['Cao tốc Biên Hòa - Vũng Tàu']
    assert not result['projects'][0]['counted']
    assert [c[0] for c in calls] == ['/v1/tools/search', '/chat/completions']
    assert all(KEY.encode() not in f.read_bytes() for f in tmp_path.rglob('*') if f.is_file())
    assert KEY not in '\n'.join(messages)


def test_projects_api_includes_manual_metro_without_a_database(tmp_path, monkeypatch):
    monkeypatch.setattr(web, 'DB_PATH', tmp_path / 'absent.duckdb')
    monkeypatch.setattr(deepseek, 'key_available', lambda: False)
    response = TestClient(web.app, base_url='http://localhost').get('/api/projects', params={'province': 'TP Hồ Chí Minh'})
    assert response.status_code == 200
    data = response.json()
    assert data['key_missing']
    assert data['cap_usd'] == 0.5
    assert [(p['id'], p['counted'], p['manual']) for p in data['projects']] == [
        ('hcm-metro-2-ben-thanh-tham-luong', True, True)]


def test_project_update_rejects_a_cap_above_fifty_cents():
    response = TestClient(web.app, base_url='http://localhost').post(
        '/api/projects/update', json={'province': 'Đồng Nai', 'cap_usd': 0.51})
    assert response.status_code == 422


def test_operating_milestone_is_not_described_as_future():
    counted, reason = profile.scenario({'status': 'operating', 'milestone': '2023-12-31'}, date(2026, 12, 17), 2)
    assert counted
    assert reason == 'Đang khai thác, mốc 31/12/2023.'
