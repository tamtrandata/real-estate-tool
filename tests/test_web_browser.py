"""TIND-19: các lựa chọn trên web liên kết, kể cả khi lớp ảnh không tải."""
import os
import select
import socket
import subprocess
import sys
import time
from datetime import date

import pytest
from playwright.sync_api import sync_playwright

from conftest import load_fixture
from nhafinder import db


@pytest.fixture
def local_site(tmp_path):
    path = tmp_path / 'sample.duckdb'
    con = db.connect(path)
    for name in ('sale_house.json', 'sale_apt.json', 'sale_land_mekong.json'):
        db.upsert_listings(con, load_fixture(name, 'sale'), date(2026, 12, 14))
    con.close()
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        port = sock.getsockname()[1]
    env = {**os.environ, 'NHAFINDER_DB': str(path)}
    # Ngày xem cố định: mốc 2 và 5 năm của Metro 2 được tính từ ngày này.
    serve = ("from datetime import date; import sys, uvicorn; from nhafinder import web; "
             "web.today = lambda: date(2026, 12, 17); "
             "uvicorn.run(web.app, host='127.0.0.1', port=int(sys.argv[1]))")
    server = subprocess.Popen([sys.executable, '-c', serve, str(port)],
                              stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=env, text=True)
    try:
        deadline, output = time.monotonic() + 20, b''
        while b'Uvicorn running' not in output:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([server.stderr], [], [], remaining)[0]:
                raise RuntimeError('Máy chủ thử không khởi động.')
            chunk = os.read(server.stderr.fileno(), 4096)
            if not chunk:
                raise RuntimeError('Máy chủ thử đã dừng.')
            output += chunk
        yield f'http://127.0.0.1:{port}'
    finally:
        server.terminate()
        server.wait(timeout=20)


def test_search_selection_missing_tiles_and_mobile(local_site):
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get('NHAFINDER_TEST_BROWSER'), headless=True)
        try:
            context = browser.new_context(viewport={'width': 1440, 'height': 900})
            context.route('**/tile.openstreetmap.org/**', lambda route: route.abort())
            page = context.new_page()
            page.goto(local_site, wait_until='domcontentloaded')
            page.get_by_text('273 tin', exact=False).first.wait_for()
            assert page.locator('#band').inner_text() == '800.000.000 đ – 1.200.000.000 đ'
            page.locator('#map-error:not([hidden])').wait_for()
            assert page.locator('#areas button').count() == 101
            # TIND-19: luồng một màn hình, kể cả khi thông báo lỗi ô bản đồ đang chiếm chỗ.
            for row in (page.locator('#areas tr').nth(1), page.locator('#listings tr').nth(1), page.locator('#detail')):
                box = row.bounding_box()
                assert box['y'] + box['height'] <= 900
            page.locator('#areas button').first.click()
            assert page.locator('#listing-count').inner_text() == '(43)'
            page.locator('#listings button').first.click()
            assert 'Giá rao' in page.locator('#detail').inner_text()
            page.locator('#clear').click()
            assert page.locator('#listing-count').inner_text() == '(273)'
            page.locator('#map').scroll_into_view_if_needed()
            point = page.evaluate("() => { const a = visible().find(x => x.lat !== null && x.lon !== null); const p = map.latLngToContainerPoint([a.lat,a.lon]); return {x:p.x,y:p.y}; }")
            page.locator('#map').click(position=point)
            assert page.locator('#listing-count').inner_text() != '(273)'
            assert 'Giá rao' in page.locator('#detail').inner_text()
            # TIND-19: khu và tin đồng bộ, nên tiêu đề đếm đúng các dòng khu của xã/phường đã chọn.
            ward_rows = page.locator('#areas tr').count()
            assert 0 < ward_rows < 101
            assert page.locator('#area-count').inner_text() == f'({ward_rows})'
            page.locator('#clear').click()
            page.locator('#theme').select_option('toi')
            assert page.locator('#map').evaluate("el => el.classList.contains('map-dark')")
            page.reload(wait_until='domcontentloaded')
            page.get_by_text('273 tin', exact=False).first.wait_for()
            assert page.locator('#theme').input_value() == 'toi'
            assert page.locator('#map').evaluate("el => el.classList.contains('map-dark')")
            assert page.locator('.leaflet-control-attribution').get_by_text('OpenStreetMap contributors').is_visible()
            page.locator('#province').select_option(label='Hà Nội')
            assert page.locator('#empty').is_visible()
            page.locator('#province').select_option(label=['TP Hồ Chí Minh', 'Tây Ninh'])
            assert page.locator('#listing-count').inner_text() == '(265)'
            page.get_by_role('button', name='Cả nước').click()
            assert page.locator('#listing-count').inner_text() == '(273)'
            page.locator('#budget').fill('820000000')
            page.locator('#budget').dispatch_event('change')
            assert page.locator('#band').inner_text() == '656.000.000 đ – 984.000.000 đ'
            page.locator('#budget').fill('1000000000')
            page.locator('#budget').dispatch_event('change')
            page.locator('#map').click(position={'x': 20, 'y': 200})
            assert page.locator('#lat').input_value() and page.locator('#lon').input_value()
            page.locator('#clear-origin').click()
            assert page.locator('#listing-count').inner_text() == '(273)'
            page.set_viewport_size({'width': 390, 'height': 844})
            assert page.locator('#areas button').first.is_visible()
            page.locator('#areas button').first.focus()
            page.keyboard.press('Enter')
            assert page.locator('#listing-count').inner_text() == '(43)'
            context.close()
        finally:
            browser.close()


def test_selected_area_explains_itself_at_two_and_five_years(local_site):
    """TIND-19 phần 2: chọn một nơi thì biết vì sao; thiếu lịch sử thì từ chối kết luận."""
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get('NHAFINDER_TEST_BROWSER'), headless=True)
        try:
            page = browser.new_page(viewport={'width': 1440, 'height': 900})
            page.route('**/tile.openstreetmap.org/**', lambda route: route.abort())
            page.goto(local_site, wait_until='domcontentloaded')
            page.locator('#areas button', has_text='Phường Hòa Hưng').click()
            why = page.locator('#detail .why')
            why.locator('.answer').wait_for()
            assert why.locator('.answer strong').inner_text() == 'Chưa đủ dữ liệu'
            assert 'Mới có 0/3 đợt quét đầy đủ cùng loại và khoảng giá.' in why.inner_text()
            assert 'ga Hòa Hưng (ST04), cách khoảng 0,5 km' in why.inner_text()
            assert 'Đúng tiến độ: tính là có tiếp cận. Mốc 31/12/2030 nằm trong 5 năm tới' in why.inner_text()
            assert 'Nếu trễ 2 năm: không tính. Mốc 31/12/2032 nằm ngoài 5 năm tới' in why.inner_text()
            assert why.get_by_role('link').get_attribute('href').startswith('https://tphcm.chinhphu.vn/')
            why.get_by_role('button', name='2 năm').focus()
            page.keyboard.press('Enter')
            assert 'Đúng tiến độ: chưa tính. Mốc 31/12/2030 nằm ngoài 2 năm tới' in why.inner_text()
            assert why.get_by_role('button', name='2 năm').get_attribute('aria-pressed') == 'true'
            assert 'Mới có 0/3 đợt quét đầy đủ cùng loại và khoảng giá.' in why.inner_text()
            page.locator('#clear').click()
            assert page.locator('#detail .why').count() == 0
        finally:
            browser.close()
