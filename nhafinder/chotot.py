"""Đọc API JSON công khai của Chợ Tốt/Nhà Tốt, chậm và có khai báo tên công cụ."""
from __future__ import annotations

import time
from typing import Callable, Iterator

import requests

from .config import MIN_REQUEST_INTERVAL_S, USER_AGENT

BASE = "https://gateway.chotot.com/v1/public/ad-listing"
PAGE = 50
API_RESULT_CAP = 10000  # API không trả quá 10.000 tin cho một truy vấn


class Throttle:
    """Bảo đảm hai lần đọc liên tiếp cách nhau ít nhất `interval` giây."""

    def __init__(self, interval: float = MIN_REQUEST_INTERVAL_S,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], None] = time.sleep):
        self.interval, self._clock, self._sleep, self._last = interval, clock, sleep, None

    def wait(self) -> None:
        now = self._clock()
        if self._last is not None:
            gap = self.interval - (now - self._last)
            if gap > 0:
                self._sleep(gap)
                now = self._clock()
        self._last = now


class ChototClient:
    def __init__(self, session=None, throttle: Throttle | None = None):
        self.session = session or requests.Session()
        self.session.headers["User-Agent"] = USER_AGENT
        self.throttle = throttle or Throttle()

    def get(self, params: dict) -> dict:
        last_err = None
        for attempt in range(3):
            self.throttle.wait()
            try:
                resp = self.session.get(BASE, params=params, timeout=30)
                if resp.status_code == 200:
                    return resp.json()
                last_err = f"HTTP {resp.status_code}"
            except requests.RequestException as exc:
                last_err = str(exc)
        raise RuntimeError(f"Chợ Tốt không trả dữ liệu: {last_err}")

    def pages(self, params: dict, max_pages: int | None = None) -> Iterator[list[dict]]:
        """Trả từng trang tin. Sau khi chạy xong, `self.last_complete` cho biết đã đọc hết
        mọi tin của truy vấn (chưa bị cắt bởi max_pages hoặc giới hạn 10.000 của API)."""
        offset, n = 0, 0
        self.last_complete = False
        self.last_error = None
        while True:
            data = self.get({**params, "limit": PAGE, "o": offset})
            # Truy vấn không có tin nào được trả đúng {"ads": []}, không kèm `total`. Đó không
            # phải lỗi, nhưng thiếu `total` nên cũng không chứng minh đã đọc hết.
            if offset == 0 and data == {"ads": []}:
                return
            if not isinstance(data, dict) or "ads" not in data or "total" not in data:
                self.last_error = "Nguồn trả phản hồi thiếu dữ liệu kết quả."
                return
            ads = data.get("ads") or []
            total = int(data.get("total") or 0)
            n += 1
            offset += PAGE
            if ads:
                yield ads
            # Trang rỗng khi chưa tới `total` là lỗi giữa chừng, không phải hết tin:
            # chỉ coi là đọc đủ khi đã đi qua toàn bộ `total`.
            if offset >= total and ads:
                self.last_complete = total <= API_RESULT_CAP
                return
            if not ads:
                if total > offset - PAGE:
                    self.last_error = "Nguồn trả trang rỗng trước khi hết kết quả."
                else:
                    self.last_complete = True
                return
            if (max_pages is not None and n >= max_pages) or offset >= API_RESULT_CAP:
                return
