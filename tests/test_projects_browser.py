"""TIND-24: thao tác cập nhật dự án và giữ câu trích đang mở khi theo dõi tiến độ."""
import json
import os

from playwright.sync_api import sync_playwright

from nhafinder import db
from test_web_browser import serve_site


def test_project_update_dialog_progress_and_open_evidence(tmp_path):
    path = tmp_path / 'browser.duckdb'
    db.connect(path).close()
    manual = {'id': 'hcm-metro-2-ben-thanh-tham-luong', 'name': 'Metro số 2 TP.HCM (Bến Thành – Tham Lương)',
              'manual': True, 'counted': True, 'kind_label': 'Đường sắt đô thị', 'status_label': 'Đang thi công',
              'milestone': '2030-12-31', 'checked': '2026-12-17', 'reasons': [], 'history': [], 'delays': 0,
              'bad_news': [], 'status_evidence': None, 'milestone_evidence': None, 'other': [], 'points': [],
              'sources': [{'url': 'https://tphcm.chinhphu.vn/', 'title': 'Báo Chính phủ', 'tier': 'A'}]}
    other = {**manual, 'id': 'bien-hoa-vung-tau', 'name': 'Cao tốc Biên Hòa - Vũng Tàu',
             'manual': False, 'counted': False, 'reasons': ['Chưa có mốc hoàn thành từ nguồn chính thức.']}
    state = {'running': False, 'polls': 0}
    with serve_site(path) as url, sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get('NHAFINDER_TEST_BROWSER'), headless=True)
        try:
            page = browser.new_page()
            page.route('**/tile.openstreetmap.org/**', lambda route: route.abort())
            def api(route):
                request = route.request
                if request.method == 'POST':
                    assert request.post_data_json == {'province': 'TP Hồ Chí Minh', 'cap_usd': 0.5}
                    state['running'] = True
                    body = {'started': True}
                elif '/api/projects?' in request.url:
                    body = {'province': 'TP Hồ Chí Minh', 'projects': [manual, other], 'last_run': None,
                            'estimate_usd': 0.09, 'cap_usd': 0.5, 'key_missing': None}
                else:
                    state['polls'] += 1
                    body = {'running': state['running'], 'generation': 0,
                            'messages': [f"Đang tìm {state['polls']}"], 'error': None}
                route.fulfill(status=200, content_type='application/json', body=json.dumps(body, ensure_ascii=False))
            page.route('**/api/projects?*', api)
            page.route('**/api/projects/update', api)
            page.route('**/api/update', api)
            page.goto(url, wait_until='domcontentloaded')
            page.locator('#province').select_option(label='TP Hồ Chí Minh')
            page.get_by_text('Cao tốc Biên Hòa - Vũng Tàu').wait_for()
            assert page.get_by_text('Chưa tính vì: Chưa có mốc hoàn thành từ nguồn chính thức.').count() == 1
            details = page.locator('#projects details').first
            details.locator('summary').click()
            assert details.get_attribute('open') is not None
            page.locator('#project-update').click()
            assert page.locator('#project-estimate').inner_text() == '0,09 USD'
            assert page.locator('#project-cap').input_value() == '0.50'
            page.locator('#project-dialog button[value=run]').click()
            page.get_by_text('Đang tìm 3', exact=True).wait_for()
            assert details.get_attribute('open') is not None
            assert page.locator('#project-update').is_disabled()
        finally:
            browser.close()


def test_missing_key_disables_the_update_button(tmp_path):
    path = tmp_path / 'missing-key.duckdb'
    db.connect(path).close()
    with serve_site(path) as url, sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get('NHAFINDER_TEST_BROWSER'), headless=True)
        try:
            page = browser.new_page()
            page.route('**/tile.openstreetmap.org/**', lambda route: route.abort())
            page.route('**/api/projects?*', lambda route: route.fulfill(
                status=200, content_type='application/json', body=json.dumps({
                    'projects': [], 'last_run': None, 'estimate_usd': 0.09,
                    'cap_usd': 0.5, 'key_missing': 'Chưa có khoá DeepSeek.'})))
            page.goto(url, wait_until='domcontentloaded')
            page.locator('#province').select_option(label='Đồng Nai')
            page.get_by_text('Chưa có khoá DeepSeek.').first.wait_for()
            assert page.locator('#project-update').is_disabled()
        finally:
            browser.close()


def test_http_official_source_remains_visible(tmp_path):
    path = tmp_path / 'http-source.duckdb'
    db.connect(path).close()
    with serve_site(path) as url, sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get('NHAFINDER_TEST_BROWSER'), headless=True)
        try:
            page = browser.new_page()
            page.route('**/tile.openstreetmap.org/**', lambda route: route.abort())
            page.goto(url, wait_until='domcontentloaded')
            page.evaluate('''() => {
                const p = {name:'Đường Vành đai 4 TP.HCM', station:'Tân Vạn', station_id:'Tân Vạn',
                  point:'nút giao', km:0.8, within:true, auto:true, status_note:'Đang lập nghiên cứu khả thi',
                  milestone_note:'Dự kiến hoàn thành năm 2029', checked:'2026-12-17',
                  coordinates_note:'Vị trí theo OpenStreetMap.',
                  source:{url:'http://www.tcvg.hochiminhcity.gov.vn/hinhanhposttin/2026-4/Phuluc_2301.pdf#7',title:'Nguồn chính thức',publisher:'Cổng thông tin TP.HCM',published:null},
                  horizons:{'5':{counted:true,on_time:'Trong mốc',delayed_counted:true,delayed:'Trong mốc'}}};
                document.body.append(infraBlock({projects:[p],others:[]}));
            }''')
            source = page.get_by_role('link', name='Nguồn chính thức')
            assert source.get_attribute('href') == 'http://www.tcvg.hochiminhcity.gov.vn/hinhanhposttin/2026-4/Phuluc_2301.pdf#7'
            assert page.get_by_text('kiểm 17/12/2026', exact=False).count() == 1
        finally:
            browser.close()
