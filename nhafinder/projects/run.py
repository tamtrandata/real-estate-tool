"""Một lượt «Cập nhật dự án» cho một tỉnh: tìm, đọc, trích, kiểm, rồi ghi vào kết nối được đưa."""
from __future__ import annotations

from concurrent.futures import FIRST_EXCEPTION, ThreadPoolExecutor, wait
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable

from .. import profile
from ..config import CACHE_DIR
from . import deepseek, osm, store
from .evidence import checked_fields, source_tier
from .provinces import OLD_PROVINCES, SEARCH_NAME, old_names

DEFAULT_CAP_USD = 0.50
MAX_PAGES = 40
PAGE_CHARS = 16_000
# Tài khoản số dư thấp có thể chỉ cho phép 5 yêu cầu đồng thời; tuần tự tránh tự chiếm hết hạn mức.
WORKERS = 1

OFFICIAL_SITES = "site:gov.vn OR site:chinhphu.vn OR site:baochinhphu.vn"
OFFICIAL_TOPICS = [
    "tiến độ dự án metro đường sắt nhà ga",
    "tiến độ dự án cao tốc nút giao dự kiến hoàn thành",
    "tiến độ dự án đường vành đai nút giao dự kiến thông xe",
    "dự án giao thông trọng điểm khởi công hoàn thành đưa vào khai thác",
    "dự án cầu nút giao lớn tiến độ thi công",
    "dự án sân bay cảng biển tiến độ",
    "dự án khu công nghiệp mới khởi công",
    "dự án khu đô thị lớn khởi công",
]
OPEN_TOPICS = [
    "tiến độ cao tốc vành đai metro dự kiến hoàn thành",
    "dự án hạ tầng giao thông khởi công thông xe",
]
COUNTER_TOPICS = [
    "dự án giao thông chậm tiến độ lùi thời gian hoàn thành",
    "dự án giao thông vướng giải phóng mặt bằng",
    "dự án hạ tầng thiếu vốn tạm dừng thi công",
]

SYSTEM = """Bạn trích thông tin về dự án hạ tầng từ chữ của một trang web tiếng Việt. Trả lời bằng một đối tượng json, không thêm gì khác.

Luật:
- Chỉ dùng chữ trong trang. Không dùng trí nhớ, không suy đoán. Thiếu thì để null hoặc [].
- Mỗi "quote" là một câu hoặc một đoạn câu CHÉP NGUYÊN VĂN từng ký tự từ trang, không sửa, không rút gọn, không nối hai chỗ.
- Chỉ lấy dự án cụ thể có tên, nằm ở hoặc đi qua địa bàn được nêu: metro, đường sắt, cao tốc, vành đai, đường lớn, cầu hoặc nút giao lớn, sân bay, cảng, khu công nghiệp, khu đô thị lớn. Tối đa 6 dự án.
- "name.value": tên riêng đầy đủ của dự án, gồm cả địa danh phân biệt (ví dụ "Vành đai 4 TP.HCM", "Cao tốc Gia Nghĩa - Chơn Thành").
- "type": một trong metro, railway, expressway, ring_road, road, bridge, airport, port, industrial_park, urban_area.
- "same_as": nếu dự án chính là một dự án trong danh sách đã biết thì ghi đúng mã của nó, không chắc thì null. Một đoạn hay một dự án thành phần có tên riêng KHÔNG phải là cả dự án.
- "status.value": proposed (đề xuất, nghiên cứu), approved (đã duyệt, chưa khởi công), construction (đã khởi công, đang thi công), operating (đã thông xe, đã khai thác), paused (tạm dừng). Lấy trạng thái của cả dự án tại thời điểm bài viết, kèm câu nói rõ điều đó.
- "milestone": mốc HOÀN THÀNH hoặc ĐƯA VÀO KHAI THÁC của cả dự án (không phải ngày khởi công, phê duyệt hay giải phóng mặt bằng). "value" là đúng cụm chữ chỉ thời điểm, chép từ trong câu trích, có năm, ví dụ "quý 3/2027", "cuối năm 2030", "30/4/2028". "quote" là câu chứa cụm đó và chữ cho biết đó là mốc hoàn thành hay khai thác.
- "access_points": ga (kind station) hoặc nút giao (kind interchange) THUỘC dự án này và được trang gọi tên riêng, ví dụ name "Tân Vạn". "quote" là câu chứa tên đó. Không ghi toạ độ.
- "bad_news": câu nói dự án chậm, lùi mốc, vướng mặt bằng, thiếu vốn, đội vốn hoặc tạm dừng.

Mẫu json:
{"projects": [{"name": {"value": "Cao tốc A - B", "quote": "..."}, "type": "expressway", "same_as": null,
  "status": {"value": "construction", "quote": "..."},
  "milestone": {"value": "quý 3/2027", "quote": "..."},
  "access_points": [{"name": "C", "kind": "interchange", "quote": "..."}],
  "bad_news": [{"quote": "..."}]}]}
Trang không nói về dự án nào như vậy: {"projects": []}"""


def queries(province: str, after: date | None) -> list[str]:
    main = SEARCH_NAME.get(province, province)
    old = old_names(province)
    place = main + (f" ({', '.join(old)})" if old else "")
    suffix = " lang:vi" + (f" after:{after.isoformat()}" if after else "")
    out = [f"{t} {place}{suffix} {OFFICIAL_SITES}" for t in OFFICIAL_TOPICS]
    # Trang trước 7/2025 chỉ nhắc tên tỉnh cũ, nên mỗi tên cũ có một câu riêng.
    out += [f"tiến độ dự án cao tốc vành đai cầu dự kiến hoàn thành {name}{suffix} {OFFICIAL_SITES}" for name in old]
    out += [f"{t} {place}{suffix}" for t in OPEN_TOPICS + COUNTER_TOPICS]
    return out


def _published(value) -> date | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date()
    except ValueError:
        return None


def collect_pages(client: deepseek.Client, province: str, after: date | None, log) -> list[dict]:
    asked = queries(province, after)
    log(f"Tìm trang mới: {len(asked)} câu tìm ...")
    with ThreadPoolExecutor(WORKERS) as pool:
        answers = list(pool.map(client.search, asked))
    pages: dict[str, dict] = {}
    for results in answers:
        for r in results:
            url = r.get("url") if isinstance(r, dict) else None
            if not isinstance(url, str) or url in pages:
                continue
            tier = source_tier(url)
            if tier == "C":
                continue
            score = r.get("rerank_score")
            pages[url] = {"url": url, "title": str(r.get("title") or ""), "tier": tier,
                          "published": _published(r.get("date")), "content": str(r.get("content") or ""),
                          "score": score if isinstance(score, (int, float)) else 0}
    ordered = sorted(pages.values(), key=lambda p: (p["tier"], -p["score"], p["url"]))
    official = [p for p in ordered if p["tier"] == "A"]
    press = [p for p in ordered if p["tier"] == "B"]
    # Chừa chỗ cho báo chí: tin phản chứng thường chỉ có ở đó.
    keep_press = press[:max(MAX_PAGES // 4, MAX_PAGES - len(official))]
    chosen = official[:MAX_PAGES - len(keep_press)] + keep_press
    for page in chosen:
        if not page["content"].strip() and page["tier"] == "A":
            page["content"] = client.fetch(page["url"])
    chosen = [p for p in chosen if p["content"].strip()]
    log(f"Có {len(chosen)} trang đọc được ({sum(p['tier'] == 'A' for p in chosen)} trang chính thức).")
    return chosen


def extract_pages(client: deepseek.Client, province: str, pages: list[dict], known: dict[str, str], log):
    listed = "\n".join(f"- {pid}: {name}" for pid, name in known.items()) or "(chưa có)"

    def one(page):
        text = (page["title"] + "\n" + page["content"])[:PAGE_CHARS]
        user = (f"Địa bàn: {', '.join(n for n, _, _ in OLD_PROVINCES[province])} (nay là {province}).\n"
                f"Dự án đã biết (mã: tên):\n{listed}\n\nTrang:\n<<<\n{text}\n>>>")
        raw = client.chat_json(page["url"], SYSTEM, user)
        return [] if raw is None else checked_fields(raw, text)

    out = []
    pool = ThreadPoolExecutor(WORKERS)
    futures = {pool.submit(one, page): page for page in pages}
    pending, done_count = set(futures), 0
    try:
        while pending:
            done, pending = wait(pending, return_when=FIRST_EXCEPTION)
            for future in done:
                future.result()
            done_count += len(done)
            log(f"Đã đọc {done_count}/{len(pages)} trang, chi {client.usage.cost_usd:.3f} USD.")
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
    # Ghi theo thứ tự trang, không theo thứ tự luồng xong, để cùng dữ liệu cho cùng kết quả.
    for future, page in futures.items():
        out.append((page, future.result()))
    return out


def estimate_usd(con, province: str, now: datetime) -> float:
    previous = store.last_run(con, province) if con is not None else None
    if previous and previous["cost_usd"]:
        return round(previous["cost_usd"], 2)
    factor = deepseek.price_factor(now, "deepseek-flash")
    miss, _, out = (p * factor / 1e6 for p in deepseek.PEAK_PRICES["deepseek-flash"])
    searches = len(queries(province, None)) * deepseek.TOOL_CALL_USD
    return round(searches + MAX_PAGES * (5500 * miss + 700 * out), 2)


def update_province(con, province: str, cap_usd: float = DEFAULT_CAP_USD, today: date | None = None,
                    log: Callable[[str], None] = print, cache_dir: Path = CACHE_DIR,
                    settings: deepseek.Settings | None = None) -> dict:
    """Ghi kết quả một lượt vào `con`. Gọi trong publication.writer để lượt lỗi không công bố gì."""
    if province not in OLD_PROVINCES:
        raise ValueError(f"Không có tỉnh/thành tên {province}.")
    settings = settings or deepseek.load_settings()
    today = today or date.today()
    client = deepseek.Client(settings, cap_usd, cache_dir, day=today.isoformat())
    osm_points = osm.load(cache_dir, log)
    official = profile.official_projects()
    previous = store.last_run(con, province)
    after = date.fromisoformat(previous["date"]) if previous else None

    pages = collect_pages(client, province, after, log)
    known = {**store.known_projects(con), **{p["id"]: p["name"] for p in official}}
    extracted = extract_pages(client, province, pages, known, log)

    log("Kiểm câu trích và tìm toạ độ trên máy ...")
    before = store.load(con, today, official)
    run_id = con.execute("SELECT coalesce(max(run_id), 0) + 1 FROM project_runs").fetchone()[0]
    for page, found_projects in extracted:
        for found in found_projects:
            project_id = store.project_id_for(found, province, known, official)
            store.add_evidence(con, run_id, province, today, page, found, project_id)
    store.locate_points(con, osm_points)
    result = store.load(con, today, official)
    changed = store.changes(before, result, province)
    u = client.usage
    con.execute("INSERT INTO project_runs VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [run_id, province, today, settings.model, u.searches, u.fetches, len(pages),
                 u.input_tokens, u.output_tokens, u.cost_usd, changed])
    mine = [p for p in result if province in p["provinces"]]
    log(f"Xong: {len(mine)} dự án của {province}, {sum(p['counted'] for p in mine)} dự án đang tính. "
        f"Chi phí lượt này {u.cost_usd:.3f} USD.")
    return {"projects": mine, "changes": changed, "usage": u}
