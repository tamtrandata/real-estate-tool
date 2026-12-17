"""TIND-24: tên dự án cùng một tuyến phải gộp; dự án khác địa bàn và mốc hạng mục không được gộp nhầm."""
import json
from pathlib import Path

from nhafinder.projects import evidence, run, store


def test_newly_extracted_project_is_available_for_the_next_page():
    recorded = json.loads((Path(__file__).parent / 'fixtures/projects/deepseek-bien-hoa-vung-tau.json').read_text())
    page = {'title': recorded['page']['title'], 'content': recorded['page']['content'], 'url': recorded['page']['url']}
    class Client:
        def __init__(self):
            self.prompts = []
            self.usage = type('Usage', (), {'cost_usd': 0.0})()
        def chat_json(self, url, system, user):
            self.prompts.append(user)
            return recorded['result']
    client = Client()
    run.extract_pages(client, 'Đồng Nai', [page, page], {}, lambda _: None)
    assert 'cao-toc-bien-hoa-vung-tau: Cao tốc Biên Hòa - Vũng Tàu' in client.prompts[1]


def test_same_as_rejects_distinct_ring_roads_in_two_cities():
    hcm = {'name': 'Vành đai 4', 'kind': 'ring_road', 'same_as': None}
    hanoi = {'name': 'Dự án đầu tư xây dựng đường Vành đai 4 - Vùng Thủ đô Hà Nội', 'kind': 'ring_road', 'same_as': None}
    hcm_id = store.project_id_for(hcm, 'TP Hồ Chí Minh', {}, [])
    hanoi['same_as'] = hcm_id
    hanoi_id = store.project_id_for(hanoi, 'Hà Nội', {hcm_id: hcm['name']}, [])
    assert hcm_id != hanoi_id
    generic_hanoi = {'name': 'Vành đai 4', 'kind': 'ring_road', 'same_as': hcm_id}
    assert store.project_id_for(generic_hanoi, 'Hà Nội', {hcm_id: hcm['name']}, []) != hcm_id
    assert store.project_id_for(hcm, 'TP Hồ Chí Minh', {}, []) == hcm_id


def test_name_key_preserves_accented_place_names():
    assert 'duong' in store.name_key('Tuyến metro liên tỉnh TP.HCM - Bình Dương').split()
    assert 'so' in store.name_key('Cầu Mễ Sở').split()


def test_bridges_milestone_is_not_assigned_to_the_ring_road():
    quote = 'Theo kế hoạch, cả hai công trình sẽ thông xe kỹ thuật vào tháng 7/2027 và hoàn thành trước Hội nghị APEC 2027.'
    assert evidence.check_milestone('tháng 7/2027', quote, evidence.normalize_text(quote))[0] is None


def test_underground_sections_are_not_milestones_for_the_whole_metro():
    quotes = [
        ('tháng 12/2027', 'Theo tiến độ, dự án cần hoàn thành lắp đặt hệ thống, thiết bị vào tháng 4/2027; tiến hành thử nghiệm, tích hợp hệ thống, căn chỉnh và vận hành thử hoàn thành trong tháng 12/2027; đưa đoạn tuyến ngầm vào vận hành thương mại từ tháng 12/2027.'),
        ('năm 2027', 'Theo kế hoạch thực hiện được nêu trong thông cáo ngày 19/10, đoạn tuyến này dự kiến hoàn thành và đưa vào khai thác trong năm 2027.'),
    ]
    for value, quote in quotes:
        assert evidence.check_milestone(value, quote, evidence.normalize_text(quote))[0] is None


def test_same_as_resolves_real_article_names_for_one_route():
    pairs = [
        ('Dự án Tuyến đường sắt đô thị thí điểm thành phố Hà Nội, đoạn Nhổn - Ga Hà Nội',
         'Tuyến đường sắt đô thị số 3, đoạn Nhổn - Ga Hà Nội', 'Hà Nội'),
        ('Dự án Tuyến đường sắt đô thị thí điểm thành phố Hà Nội, đoạn Nhổn - Ga Hà Nội',
         'Tuyến đường sắt đô thị Nhổn - ga Hà Nội', 'Hà Nội'),
        ('Tuyến Metro thành phố mới Bình Dương - Suối Tiên',
         'Tuyến ĐSĐT Thành phố mới Bình Dương – Suối Tiên', 'TP Hồ Chí Minh'),
        ('Metro số 3 kết nối Vũng Tàu - Bà Rịa - Phú Mỹ',
         'Tuyến Metro kết nối Vũng Tàu - Bà Rịa - Phú Mỹ', 'TP Hồ Chí Minh'),
        ('Tuyến Thủ Thiêm - sân bay Long Thành',
         'Tuyến đường sắt Thủ Thiêm-Long Thành', 'TP Hồ Chí Minh'),
    ]
    for first, second, province in pairs:
        initial = {'name': first, 'kind': 'metro', 'same_as': None}
        pid = store.project_id_for(initial, province, {}, [])
        assert store.project_id_for({'name': second, 'kind': 'metro', 'same_as': pid}, province, {pid: first}, []) == pid


def test_project_phase_is_not_merged_with_the_whole_route():
    name = 'Cao tốc Biên Hòa - Vũng Tàu'
    first = {'name': name, 'kind': 'expressway', 'same_as': None}
    pid = store.project_id_for(first, 'Đồng Nai', {}, [])
    phase = {'name': 'Cao tốc Biên Hòa - Vũng Tàu giai đoạn 1', 'kind': 'expressway', 'same_as': pid}
    assert store.project_id_for(phase, 'Đồng Nai', {pid: name}, []) != pid


def test_same_as_rejects_distinct_endpoints_in_the_same_region():
    first = {'name': 'Cao tốc Hồ Tràm - Long Thành', 'kind': 'expressway', 'same_as': None}
    pid = store.project_id_for(first, 'TP Hồ Chí Minh', {}, [])
    other = {'name': 'Tuyến ĐSĐT Thành phố mới Bình Dương – Suối Tiên', 'kind': 'metro', 'same_as': pid}
    assert store.project_id_for(other, 'TP Hồ Chí Minh', {pid: first['name']}, []) != pid


def test_hanoi_metro_2_is_not_mapped_to_the_hand_checked_hcm_metro():
    official = [{'id': 'hcm-metro-2-ben-thanh-tham-luong',
                 'name': 'Metro số 2 TP.HCM (Bến Thành – Tham Lương)'}]
    assert store.official_id_for('Metro số 2 Hà Nội', 'metro', 'TP Hồ Chí Minh', None, official) is None
