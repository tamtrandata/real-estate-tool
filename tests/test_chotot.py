"""Nguồn ý định: mỗi lần đọc cách nhau ít nhất 3 giây, khai báo đúng tên công cụ."""
from nhafinder.chotot import ChototClient, Throttle


class FakeClock:
    def __init__(self):
        self.t = 100.0
        self.sleeps = []

    def now(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s


def test_throttle_spaces_requests_by_three_seconds():
    clk = FakeClock()
    th = Throttle(clock=clk.now, sleep=clk.sleep)
    stamps = []
    for _ in range(4):
        th.wait()
        stamps.append(clk.now())
        clk.t += 0.5  # thời gian xử lý mỗi lần đọc
    gaps = [b - a for a, b in zip(stamps, stamps[1:])]
    assert all(g >= 3.0 - 1e-9 for g in gaps)


class Resp:
    def __init__(self, data, status=200):
        self._d, self.status_code = data, status

    def json(self):
        return self._d


class FakeSession:
    def __init__(self, pages):
        self.headers, self.pages, self.calls = {}, pages, []

    def get(self, url, params, timeout):
        self.calls.append(params["o"])
        return Resp(self.pages[len(self.calls) - 1])


def test_declares_tool_name_and_reads_every_page():
    clk = FakeClock()
    ads = [{"list_id": i} for i in range(50)]
    sess = FakeSession([{"ads": ads, "total": 120}, {"ads": ads, "total": 120}, {"ads": ads[:20], "total": 120}])
    c = ChototClient(sess, Throttle(clock=clk.now, sleep=clk.sleep))
    got = [len(p) for p in c.pages({"cg": 1020})]
    assert got == [50, 50, 20] and sess.calls == [0, 50, 100]
    assert c.last_complete is True
    assert sess.headers["User-Agent"].startswith("nha-finder-personal/")


def test_page_cap_leaves_scan_incomplete():
    clk = FakeClock()
    ads = [{"list_id": i} for i in range(50)]
    sess = FakeSession([{"ads": ads, "total": 500}] * 3)
    c = ChototClient(sess, Throttle(clock=clk.now, sleep=clk.sleep))
    assert len(list(c.pages({}, max_pages=2))) == 2
    assert c.last_complete is False


def test_empty_page_before_total_is_not_a_complete_scan():
    clk = FakeClock()
    ads = [{"list_id": i} for i in range(50)]
    sess = FakeSession([{"ads": ads, "total": 120}, {"ads": [], "total": 120}])
    c = ChototClient(sess, Throttle(clock=clk.now, sleep=clk.sleep))
    assert [len(p) for p in c.pages({})] == [50]
    assert c.last_complete is False


def test_a_query_with_no_listings_is_empty_without_being_an_error_or_a_full_scan():
    """Lỗi đã gặp: tin thuê chung cư ở Cà Mau trả {"ads": []} và làm hỏng cả lượt cập nhật."""
    clk = FakeClock()
    c = ChototClient(FakeSession([{"ads": []}]), Throttle(clock=clk.now, sleep=clk.sleep))
    assert list(c.pages({"cg": 1010, "st": "u", "region_v2": 5025})) == []
    assert c.last_error is None
    assert c.last_complete is False


def test_the_same_answer_after_a_page_of_listings_is_still_an_error():
    """Nguồn ý định: phần 2 TIND-19 — quét lỗi không được thành lịch sử."""
    clk = FakeClock()
    ads = [{"list_id": i} for i in range(50)]
    c = ChototClient(FakeSession([{"ads": ads, "total": 120}, {"ads": []}]), Throttle(clock=clk.now, sleep=clk.sleep))
    assert [len(p) for p in c.pages({})] == [50]
    assert c.last_error == "Nguồn trả phản hồi thiếu dữ liệu kết quả."
