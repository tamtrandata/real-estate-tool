"""Gọi DeepSeek Search/Fetch và một model theo chuẩn OpenAI, có đếm tiền và trần chi tiêu.

Ra khỏi máy chỉ có: câu tìm, địa chỉ trang công khai và chữ của trang đó. Khoá chỉ nằm trong header
Authorization; mọi thông báo lỗi được xoá khoá trước khi rời mô-đun này.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlsplit

import requests

SEARCH_BASE = "https://api.deepseek.com"
KEY_ENV = "DEEPSEEK_API_KEY"
KEYCHAIN_SERVICE = "nhafinder-deepseek"
TOOL_CALL_USD = 0.75 / 1000
# USD mỗi 1M token (vào chưa có cache, vào đã cache, ra), giờ cao điểm. Ngoài giờ bằng một nửa.
# Bảng giá chính thức của DeepSeek, đọc ngày 17/12/2026.
PEAK_PRICES = {"deepseek-flash": (0.30, 0.006, 1.20), "deepseek-v4-pro": (1.32, 0.044, 3.96)}
MAX_OUTPUT_TOKENS = 3000


class ApiError(RuntimeError):
    pass


class CapReached(RuntimeError):
    pass


@dataclass(frozen=True)
class Settings:
    search_key: str
    search_base: str
    llm_key: str
    llm_base: str
    model: str
    prices: tuple[float, float, float]


def keychain_has_key() -> bool:
    """Chỉ hỏi mục có tồn tại không, không đọc giá trị, nên macOS không hiện hộp xin phép."""
    if not shutil.which("security"):
        return False
    done = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN_SERVICE],
                          capture_output=True, timeout=10)
    return done.returncode == 0


def read_key() -> str | None:
    key = os.environ.get(KEY_ENV, "").strip()
    if key:
        return key
    if not shutil.which("security"):
        return None
    done = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-w"],
                          capture_output=True, text=True, timeout=120)
    return (done.stdout.strip() or None) if done.returncode == 0 else None


def missing_key_reason() -> str:
    return (f"Chưa có khoá DeepSeek. Đặt biến môi trường {KEY_ENV} trước khi mở web, "
            f"hoặc lưu khoá vào Keychain với tên {KEYCHAIN_SERVICE} (xem README).")


def key_available() -> bool:
    return bool(os.environ.get(KEY_ENV, "").strip()) or keychain_has_key()


def load_settings() -> Settings:
    key = read_key()
    if not key:
        raise ApiError(missing_key_reason())
    search_base = os.environ.get("NHAFINDER_SEARCH_BASE_URL", SEARCH_BASE).rstrip("/")
    llm_base = os.environ.get("NHAFINDER_LLM_BASE_URL", search_base).rstrip("/")
    model = os.environ.get("NHAFINDER_LLM_MODEL", "deepseek-flash")
    llm_key = os.environ.get("NHAFINDER_LLM_API_KEY", "").strip()
    if not llm_key:
        # Khoá DeepSeek không được tự gửi sang một máy chủ model khác.
        if urlsplit(llm_base).netloc != urlsplit(search_base).netloc:
            raise ApiError("Model ở máy chủ khác cần khoá riêng trong biến NHAFINDER_LLM_API_KEY.")
        llm_key = key
    prices = PEAK_PRICES.get(model)
    custom = os.environ.get("NHAFINDER_LLM_PRICES")
    if custom:
        prices = tuple(float(x) for x in custom.split(","))
    if not prices or len(prices) != 3:
        raise ApiError(f"Chưa biết giá của model {model}, nên không giữ được trần chi tiêu. Đặt NHAFINDER_LLM_PRICES "
                       "bằng ba số USD mỗi 1M token: vào,vào-đã-cache,ra.")
    return Settings(key, search_base, llm_key, llm_base, model, prices)


def is_peak(now: datetime) -> bool:
    now = now.astimezone(timezone.utc)
    return now.weekday() < 5 and (1 <= now.hour < 4 or 6 <= now.hour < 10)


def price_factor(now: datetime, model: str) -> float:
    # Ngày lễ Trung Quốc được giảm giá nhưng không được tính ở đây, nên ước tính chỉ có thể cao hơn thật.
    return 1.0 if model not in PEAK_PRICES or is_peak(now) else 0.5


@dataclass
class Usage:
    searches: int = 0
    fetches: int = 0
    model_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cache_hits: int = 0
    cost_usd: float = 0.0


@dataclass
class Client:
    settings: Settings
    cap_usd: float
    cache_dir: Path
    day: str
    session: requests.Session = field(default_factory=requests.Session)
    usage: Usage = field(default_factory=Usage)
    retry_wait_s: float = 2.0

    def __post_init__(self):
        self._lock = threading.Lock()
        self._reserved = 0.0

    def _clean(self, text: str) -> str:
        for secret in {self.settings.search_key, self.settings.llm_key}:
            text = text.replace(secret, "***")
        return text

    def _cached(self, kind: str, key) -> tuple[Path, dict | None]:
        digest = hashlib.sha256(json.dumps(key, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        path = self.cache_dir / "deepseek" / kind / f"{digest}.json"
        if path.exists():
            with self._lock:
                self.usage.cache_hits += 1
            return path, json.loads(path.read_text(encoding="utf-8"))
        return path, None

    @staticmethod
    def _save(path: Path, value: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(dir=path.parent, suffix=".part")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False)
        os.replace(name, path)

    def _reserve(self, worst: float) -> None:
        with self._lock:
            if self.usage.cost_usd + self._reserved + worst > self.cap_usd:
                raise CapReached(f"Chạm trần {self.cap_usd:.2f} USD (đã chi {self.usage.cost_usd:.3f} USD). "
                                 "Chưa lưu gì mới; các trang đã trả tiền nằm trong bộ đệm nên chạy lại không trả lần nữa.")
            self._reserved += worst

    def _settle(self, worst: float, actual: float) -> None:
        with self._lock:
            self._reserved -= worst
            self.usage.cost_usd += actual

    def _post(self, url: str, key: str, body: dict, timeout: int, soft: tuple[int, ...] = ()) -> dict | None:
        """JSON trả về, hoặc None với mã lỗi trong `soft`. 408, 429, 5xx và lỗi mạng được thử lại."""
        last = ""
        for attempt in range(3):
            if attempt:
                time.sleep(self.retry_wait_s * attempt)
            try:
                response = self.session.post(url, json=body, timeout=timeout,
                                             headers={"Authorization": f"Bearer {key}"}, allow_redirects=False)
            except requests.RequestException as exc:
                last = self._clean(f"không kết nối được ({type(exc).__name__})")
                continue
            code = response.status_code
            if code == 200:
                try:
                    return response.json()
                except ValueError:
                    last = "phản hồi không phải JSON"
                    continue
            if code in soft:
                return None
            if code == 401:
                raise ApiError("Máy chủ từ chối khoá API (401). Kiểm tra lại khoá.")
            if code == 402:
                raise ApiError("Tài khoản API hết tiền (402). Nạp thêm rồi chạy lại.")
            try:
                detail = str(response.json()["error"]["message"])[:300]
            except (ValueError, KeyError, TypeError):
                detail = ""
            last = self._clean(f"máy chủ trả lỗi {code} {detail}".strip())
            if code not in (408, 429) and code < 500:
                break
        raise ApiError(f"{urlsplit(url).path}: {last}")

    def search(self, query: str) -> list[dict]:
        body = {"query": query, "count": 10, "need_content": True}
        # Khoá đệm có ngày: chạy lại trong ngày không trả tiền, hôm khác thì tìm tin mới.
        path, hit = self._cached("search", [self.settings.search_base, self.day, body])
        if hit is not None:
            return hit["results"]
        self._reserve(TOOL_CALL_USD)
        cost = 0.0
        try:
            data = self._post(self.settings.search_base + "/v1/tools/search", self.settings.search_key, body, 60)
            results = data.get("results") if isinstance(data, dict) else None
            if not isinstance(results, list):
                raise ApiError("/v1/tools/search: phản hồi thiếu danh sách results")
            if results:
                cost = TOOL_CALL_USD
        finally:
            self._settle(TOOL_CALL_USD, cost)
        with self._lock:
            self.usage.searches += 1
        self._save(path, {"query": query, "results": results})
        return results

    def fetch(self, url: str) -> str:
        """Chữ của trang, hoặc chuỗi rỗng khi trang không đọc được."""
        path, hit = self._cached("fetch", [self.settings.search_base, self.day, url])
        if hit is not None:
            return hit["content"]
        self._reserve(TOOL_CALL_USD)
        cost, content = 0.0, ""
        try:
            data = self._post(self.settings.search_base + "/v1/tools/fetch", self.settings.search_key,
                              {"url": url}, 60, soft=(400, 403, 404))
            content = str(data.get("content") or "") if isinstance(data, dict) else ""
            if content:
                cost = TOOL_CALL_USD
        except ApiError as exc:
            # Một cổng tỉnh chậm hay hỏng không làm hỏng cả lượt; khoá sai và hết tiền thì có.
            if "(401)" in str(exc) or "(402)" in str(exc):
                raise
        finally:
            self._settle(TOOL_CALL_USD, cost)
        with self._lock:
            self.usage.fetches += 1
        if content:
            self._save(path, {"url": url, "content": content})
        return content

    def chat_json(self, url: str, system: str, user: str) -> dict | None:
        """Đối tượng JSON model trả về cho một trang, hoặc None nếu hai lần liền không đọc được."""
        s = self.settings
        body = {"model": s.model, "max_tokens": MAX_OUTPUT_TOKENS, "response_format": {"type": "json_object"},
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}]}
        if s.model in PEAK_PRICES:
            body["thinking"] = {"type": "disabled"}
        path, hit = self._cached("extract", [s.llm_base, url, body])
        if hit is not None:
            return hit["result"]
        factor = price_factor(datetime.now(timezone.utc), s.model)
        miss, cached, out = (p * factor / 1e6 for p in s.prices)
        for _ in range(2):
            # Chặn trên: mỗi ký tự không quá một token, và model trả hết max_tokens.
            worst = (len(system) + len(user)) * miss + MAX_OUTPUT_TOKENS * out
            self._reserve(worst)
            actual = worst
            try:
                data = self._post(s.llm_base + "/chat/completions", s.llm_key, body, 180)
                usage = data.get("usage") or {}
                prompt = int(usage.get("prompt_tokens") or 0)
                hit_tokens = int(usage.get("prompt_cache_hit_tokens") or 0)
                completion = int(usage.get("completion_tokens") or 0)
                if usage:
                    actual = (prompt - hit_tokens) * miss + hit_tokens * cached + completion * out
            finally:
                self._settle(worst, actual)
            with self._lock:
                self.usage.model_calls += 1
                self.usage.input_tokens += prompt
                self.usage.output_tokens += completion
            try:
                result = json.loads(data["choices"][0]["message"]["content"])
            except (ValueError, KeyError, IndexError, TypeError):
                continue
            if isinstance(result, dict):
                self._save(path, {"url": url, "result": result})
                return result
        return None
