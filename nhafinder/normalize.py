"""Chuyển một tin rao thô thành một dòng chỉ chứa thông tin tin rao.

Chỉ giữ các trường trong danh sách trắng: mọi trường còn lại (tên, số điện thoại,
mã tài khoản người đăng, nội dung mô tả có thể chứa số điện thoại) bị bỏ ngay ở đây,
nên không bao giờ tới được cơ sở dữ liệu.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime, timezone

from .config import CATEGORY_TYPE

PROVINCES_34 = [
    "Hà Nội", "TP Hồ Chí Minh", "Hải Phòng", "Đà Nẵng", "Cần Thơ", "Huế",
    "Lai Châu", "Điện Biên", "Sơn La", "Lạng Sơn", "Quảng Ninh", "Thanh Hóa",
    "Nghệ An", "Hà Tĩnh", "Cao Bằng", "Tuyên Quang", "Lào Cai", "Thái Nguyên",
    "Phú Thọ", "Bắc Ninh", "Hưng Yên", "Ninh Bình", "Quảng Trị", "Quảng Ngãi",
    "Gia Lai", "Khánh Hòa", "Lâm Đồng", "Đắk Lắk", "Đồng Nai", "Tây Ninh",
    "Vĩnh Long", "Đồng Tháp", "Cà Mau", "An Giang",
]


def _key(text: str) -> str:
    text = text.replace("đ", "d").replace("Đ", "D")
    text = unicodedata.normalize("NFD", text)
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


_PREFIX = re.compile(r"^(tinh|thanh pho|tp|t p)\s+")
_BY_KEY = {_key(p): p for p in PROVINCES_34}
_BY_KEY[_key("Hồ Chí Minh")] = "TP Hồ Chí Minh"
_BY_KEY[_key("Ho Chi Minh City")] = "TP Hồ Chí Minh"
_BY_KEY[_key("Thừa Thiên Huế")] = "Huế"


def normalize_province(name: str | None) -> str | None:
    """Trả về tên một trong 34 tỉnh/thành mới, hoặc None nếu không khớp."""
    if not name:
        return None
    k = _PREFIX.sub("", _key(name))
    return _BY_KEY.get(k)


# Mã giấy tờ của Chợ Tốt đọc từ nhãn hiển thị trên chính tin rao (theo loại hình).
# "yes" có sổ, "pending" đang chờ sổ, "no" chắc chắn không có sổ, "unknown" không khai.
LEGAL_BY_TYPE = {
    "apartment": {6: "yes", 2: "pending", 5: "no", 4: "no"},
    "house": {1: "yes", 2: "pending", 4: "no", 5: "no", 6: "no"},
    "land": {1: "yes", 2: "pending", 4: "no", 5: "no", 6: "no"},
}
LEGAL_LABEL = {"yes": "Có sổ", "pending": "Đang chờ sổ", "no": "Không sổ", "unknown": "Chưa rõ"}


def legal_status(ptype: str, code) -> str:
    if code is None:
        return "unknown"
    return LEGAL_BY_TYPE.get(ptype, {}).get(int(code), "unknown")


def _ts(ms) -> datetime | None:
    if not ms:
        return None
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc).replace(tzinfo=None)


def listing_url(list_id: int) -> str:
    return f"https://www.chotot.com/{list_id}.htm"


def _old_district(raw: dict) -> str | None:
    """Tên huyện cũ kèm tỉnh cũ: sau sáp nhập nhiều tỉnh mới có hai «Huyện Châu Thành» ở hai tỉnh cũ."""
    district = (raw.get("area_name") or "").strip()
    if not district:
        return None
    old_province = (raw.get("region_name") or "").strip()
    return f"{district}, {old_province}" if old_province else district


def normalize_chotot(raw: dict, kind: str) -> dict | None:
    """kind: 'sale' hoặc 'rent'. Trả None nếu tin thiếu dữ liệu để chấm điểm."""
    ptype = CATEGORY_TYPE.get(raw.get("category"))
    province = normalize_province(raw.get("region_name_v3"))
    price, size = raw.get("price"), raw.get("size")
    lat, lon = raw.get("latitude"), raw.get("longitude")
    ward = raw.get("ward_name_v3")
    if not (ptype and province and ward and price and size and lat and lon and raw.get("list_id")):
        return None
    if price <= 0 or size <= 0:
        return None
    return {
        "source": "chotot",
        "listing_id": int(raw["list_id"]),
        "kind": kind,
        "ptype": ptype,
        "price": int(price),
        "original_price": int(raw["original_price"]) if raw.get("original_price") else None,
        "size": float(size),
        "lat": float(lat),
        "lon": float(lon),
        "province": province,
        "ward": ward.strip(),
        "old_district": _old_district(raw),
        "legal_code": raw.get("property_legal_document"),
        "legal": legal_status(ptype, raw.get("property_legal_document")),
        "rooms": raw.get("rooms"),
        "orig_list_time": _ts(raw.get("orig_list_time")),
        "list_time": _ts(raw.get("list_time")),
        "url": listing_url(int(raw["list_id"])),
    }
