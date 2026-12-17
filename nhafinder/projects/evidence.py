"""Kiểm trên máy những gì model trả về. Trường nào không qua thì bị bỏ, không sửa và không đoán."""
from __future__ import annotations

import calendar
import re
import unicodedata
from datetime import date
from urllib.parse import urlsplit

KINDS = {
    "metro": "Metro",
    "railway": "Đường sắt",
    "expressway": "Cao tốc",
    "ring_road": "Vành đai",
    "road": "Đường bộ",
    "bridge": "Cầu, nút giao",
    "airport": "Sân bay",
    "port": "Cảng",
    "industrial_park": "Khu công nghiệp",
    "urban_area": "Khu đô thị",
}
CONTEXT_KINDS = {"airport", "port", "industrial_park", "urban_area"}
STATUSES = {
    "proposed": "Đề xuất",
    "approved": "Đã duyệt, chưa khởi công",
    "construction": "Đang thi công",
    "operating": "Đang khai thác",
    "paused": "Tạm dừng",
}
POINT_KINDS = {"station": "ga", "interchange": "nút giao"}

# Báo chí được dùng làm tin tham khảo và phản chứng; tên miền ngoài hai nhóm này không được gửi đọc.
PRESS = {
    "vnexpress.net", "tuoitre.vn", "thanhnien.vn", "vietnamplus.vn", "vov.vn", "vtv.vn", "baodautu.vn",
    "daibieunhandan.vn", "nhandan.vn", "qdnd.vn", "sggp.org.vn", "hanoimoi.vn", "laodong.vn",
    "dantri.com.vn", "vietnamnet.vn", "znews.vn", "tienphong.vn", "baogiaothong.vn", "baoxaydung.vn",
    "plo.vn", "cafef.vn", "vneconomy.vn", "baodongnai.com.vn", "dangcongsan.vn", "vtcnews.vn",
    "baotintuc.vn", "nld.com.vn",
}


def _under(host: str, domain: str) -> bool:
    return host == domain or host.endswith("." + domain)


def source_tier(url: str) -> str:
    """A: cơ quan nhà nước và báo Chính phủ. B: báo chí trong danh sách. C: còn lại."""
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").rstrip(".")
    except ValueError:
        return "C"
    if parts.scheme not in ("http", "https") or not host:
        return "C"
    if any(_under(host, d) for d in ("gov.vn", "chinhphu.vn", "baochinhphu.vn")):
        return "A"
    if any(_under(host, d) for d in PRESS):
        return "B"
    return "C"


def normalize_text(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


def quote_in_page(quote, page: str) -> bool:
    """`page` đã qua normalize_text. Phân biệt hoa thường: câu trích phải nguyên văn."""
    if not isinstance(quote, str):
        return False
    q = normalize_text(quote)
    return len(q) >= 8 and q in page


def fold(text: str) -> str:
    text = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    text = "".join(c for c in text if unicodedata.category(c) != "Mn").lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", text).split())


_COMPLETION = re.compile(
    r"hoan thanh|khai thac|thong xe|thong tuyen|van hanh|dua vao (su dung|hoat dong|van hanh|khai thac)|"
    r"ve dich|can dich|di vao hoat dong|hoan tat")
# Xong một hạng mục thì chưa phải mốc của dự án.
_PARTIAL = re.compile(
    r"^ (xong |toan bo )?(ket cau|lap dat|giai phong|thu tuc|khao sat|thiet ke|ho so|cong tac|boi thuong|di doi|ban giao mat bang|"
    r"phe duyet|dau thau|lua chon)")
_START = re.compile(r"khoi cong|bat dau|khoi dong|phe duyet|trinh|giai phong mat bang|ban giao mat bang|lap ho so")
_QUARTER = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "1": 1, "2": 2, "3": 3, "4": 4}


def _month_end(year: int, month: int) -> date:
    return date(year, month, calendar.monthrange(year, month)[1])


def parse_milestone(text: str) -> date | None:
    """Ngày của một cụm mốc tiếng Việt. Cụm chỉ nêu khoảng thời gian lấy ngày cuối của khoảng."""
    t = unicodedata.normalize("NFC", text).lower()
    years = [int(y) for y in re.findall(r"(?<!\d)(20\d\d)(?!\d)", t)]
    if not years:
        return None
    if len(set(years)) > 1:
        return date(max(years), 12, 31)
    year = years[0]
    f = fold(t)
    m = re.search(r"(?<!\d)(\d{1,2})\s*[/.-]\s*(\d{1,2})\s*[/.-]\s*20\d\d", t) or \
        re.search(r"ngày\s+(\d{1,2})\s+tháng\s+(\d{1,2})\s+năm\s+20\d\d", t)
    if m:
        try:
            return date(year, int(m.group(2)), int(m.group(1)))
        except ValueError:
            return None
    m = re.search(r"\bquy (iv|iii|ii|i|[1-4])\b", f)
    if m:
        return _month_end(year, _QUARTER[m.group(1)] * 3)
    if "6 thang dau" in f or "giua nam" in f:
        return date(year, 6, 30)
    if "dau nam" in f:
        return date(year, 3, 31)
    m = re.search(r"thang (\d{1,2})\b", f) or re.search(r"(?<!\d)(\d{1,2})\s*[/.-]\s*20\d\d", t)
    if m:
        month = int(m.group(1))
        return _month_end(year, month) if 1 <= month <= 12 else None
    return date(year, 12, 31)


def check_milestone(value, quote, page: str) -> tuple[date | None, str | None]:
    """(mốc khai thác, lý do bỏ). Model chỉ chỉ ra cụm chữ; ngày do mã tính từ cụm đó."""
    if not quote_in_page(quote, page):
        return None, "câu trích không có trong trang"
    if not isinstance(value, str) or not value.strip():
        return None, "không nêu cụm mốc"
    q, v = normalize_text(quote), normalize_text(value)
    at = q.lower().find(v.lower())
    if at < 0:
        return None, "cụm mốc không nằm trong câu trích"
    day = parse_milestone(v)
    if day is None:
        return None, "cụm mốc không có năm"
    before, after = fold(q[:at]), fold(q[at + len(v):])
    if re.search(r'\b(?:ca hai|cac|hai|nhung) (?:cong trinh|cau|goi thau|hang muc)\b.*\b(?:thong xe|hoan thanh|khai thac|van hanh)\b', before) or \
            re.search(r'\bdoan (?:tuyen ngam|ngam|tuyen nay)\b.*\b(?:hoan thanh|khai thac|van hanh|thong xe)\b', fold(q)):
        return None, "mốc trong câu là mốc của các hạng mục"
    done = [m.end() for m in _COMPLETION.finditer(before)]
    if done and _PARTIAL.match(before[max(done):]):
        return None, "mốc trong câu là mốc xong một hạng mục"
    started = [m.end() for m in _START.finditer(before)]
    inside = fold(v)
    if _COMPLETION.search(inside):
        return day, None
    if _START.search(inside) or (started and (not done or max(started) > max(done))):
        return None, "mốc trong câu là mốc khởi công hoặc thủ tục"
    if not done and not _COMPLETION.search(after):
        return None, "câu trích không nói mốc này là hoàn thành hay khai thác"
    return day, None


_BUILDING = re.compile(r"thi cong|khoi cong|xay dung|xay lap|hop long")
_BUILDING_NOW = re.compile(
    r"dang( \w+){0,4} (thi cong|xay dung|xay lap)|da( duoc)? khoi cong|khoi cong (ngay|tu|vao thang)|thi cong dat|hop long")
_NOT_YET_BUILDING = re.compile(
    r"\b(se|du kien|chuan bi|phan dau|de xuat|ke hoach|dat muc tieu|muon|kien nghi|chua)\b.* (khoi cong|thi cong|xay dung)")
_RUNNING = re.compile(r"khai thac|thong xe|van hanh|dua vao su dung|hoat dong|thong tuyen")
_RUNNING_NOW = re.compile(
    r"\b(dang|da)( duoc)? (khai thac|van hanh|thong xe|thong tuyen|dua vao (su dung|khai thac|van hanh)|hoat dong)")
_NOT_YET_RUNNING = re.compile(
    r"\b(se|du kien|chuan bi|phan dau|de xuat|ke hoach|dat muc tieu|muc tieu|de|kip|chua|truoc khi)\b.* "
    r"(khai thac|thong xe|van hanh|dua vao su dung|hoat dong|thong tuyen)")


def check_status(value, quote, page: str) -> str | None:
    """Trạng thái đã kiểm, hoặc None. Hai trạng thái được tính vào hồ sơ phải có chữ chứng minh trong câu."""
    if value not in STATUSES or not quote_in_page(quote, page):
        return None
    f = fold(normalize_text(quote))
    if value == "construction" and not _BUILDING_NOW.search(f) and \
            (not _BUILDING.search(f) or _NOT_YET_BUILDING.search(f)):
        return None
    if value == "operating" and not _RUNNING_NOW.search(f) and \
            (not _RUNNING.search(f) or _NOT_YET_RUNNING.search(f)):
        return None
    return value


def checked_fields(raw, page_text: str) -> list[dict]:
    """Các dự án trong một phản hồi trích xuất, chỉ giữ trường đã qua kiểm.

    Trả về [{name, kind, same_as, fields: [(field, value, quote)], dropped: [lý do]}].
    """
    page = normalize_text(page_text)
    out = []
    projects = raw.get("projects") if isinstance(raw, dict) else None
    for item in projects if isinstance(projects, list) else []:
        if not isinstance(item, dict):
            continue
        name = item.get("name") if isinstance(item.get("name"), dict) else {}
        value, quote = name.get("value"), name.get("quote")
        kind = item.get("type")
        if not isinstance(value, str) or not value.strip() or kind not in KINDS or not quote_in_page(quote, page):
            continue
        fields = [("name", normalize_text(value), normalize_text(quote))]
        dropped = []
        status = item.get("status")
        if isinstance(status, dict):
            ok = check_status(status.get("value"), status.get("quote"), page)
            if ok:
                fields.append(("status", ok, normalize_text(status["quote"])))
            else:
                dropped.append("trạng thái")
        milestone = item.get("milestone")
        if isinstance(milestone, dict):
            day, why = check_milestone(milestone.get("value"), milestone.get("quote"), page)
            if day:
                fields.append(("milestone", day.isoformat(), normalize_text(milestone["quote"])))
            else:
                dropped.append(f"mốc: {why}")
        points = item.get("access_points")
        for point in points if isinstance(points, list) else []:
            if not isinstance(point, dict):
                continue
            pname, pkind, pquote = point.get("name"), point.get("kind"), point.get("quote")
            if (pkind in POINT_KINDS and isinstance(pname, str) and pname.strip()
                    and quote_in_page(pquote, page) and fold(pname) in fold(pquote)):
                fields.append((pkind, normalize_text(pname), normalize_text(pquote)))
            else:
                dropped.append("tên ga hoặc nút giao")
        news = item.get("bad_news")
        for entry in news if isinstance(news, list) else []:
            if isinstance(entry, dict) and quote_in_page(entry.get("quote"), page):
                fields.append(("bad_news", normalize_text(entry["quote"]), normalize_text(entry["quote"])))
            else:
                dropped.append("tin xấu")
        same_as = item.get("same_as")
        out.append({"name": fields[0][1], "kind": kind, "fields": fields, "dropped": dropped,
                    "same_as": same_as if isinstance(same_as, str) else None})
    return out
