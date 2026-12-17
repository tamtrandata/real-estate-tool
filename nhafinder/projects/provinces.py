"""34 tỉnh/thành và các tỉnh cũ nhập vào theo Nghị quyết 202/2025/QH15.

Bài viết trước 1/7/2025 dùng tên tỉnh cũ, nên câu tìm phải kèm cả tên cũ. Toạ độ đi kèm là trung tâm
tỉnh lỵ cũ (xấp xỉ), chỉ dùng để loại một ga hay nút giao trùng tên ở nơi khác trong nước.
"""
from __future__ import annotations

OLD_PROVINCES: dict[str, list[tuple[str, float, float]]] = {
    "Hà Nội": [("Hà Nội", 21.03, 105.85)],
    "Huế": [("Thừa Thiên Huế", 16.46, 107.59)],
    "Cao Bằng": [("Cao Bằng", 22.67, 106.26)],
    "Điện Biên": [("Điện Biên", 21.39, 103.02)],
    "Hà Tĩnh": [("Hà Tĩnh", 18.34, 105.90)],
    "Lai Châu": [("Lai Châu", 22.39, 103.46)],
    "Lạng Sơn": [("Lạng Sơn", 21.85, 106.76)],
    "Nghệ An": [("Nghệ An", 18.68, 105.68)],
    "Quảng Ninh": [("Quảng Ninh", 20.95, 107.08)],
    "Thanh Hóa": [("Thanh Hóa", 19.81, 105.78)],
    "Sơn La": [("Sơn La", 21.33, 103.91)],
    "Tuyên Quang": [("Tuyên Quang", 21.82, 105.21), ("Hà Giang", 22.82, 104.98)],
    "Lào Cai": [("Lào Cai", 22.49, 103.97), ("Yên Bái", 21.72, 104.91)],
    "Thái Nguyên": [("Thái Nguyên", 21.59, 105.84), ("Bắc Kạn", 22.15, 105.83)],
    "Phú Thọ": [("Phú Thọ", 21.32, 105.40), ("Vĩnh Phúc", 21.31, 105.60), ("Hòa Bình", 20.82, 105.34)],
    "Bắc Ninh": [("Bắc Ninh", 21.19, 106.07), ("Bắc Giang", 21.27, 106.19)],
    "Hưng Yên": [("Hưng Yên", 20.65, 106.05), ("Thái Bình", 20.45, 106.34)],
    "Hải Phòng": [("Hải Phòng", 20.86, 106.68), ("Hải Dương", 20.94, 106.33)],
    "Ninh Bình": [("Ninh Bình", 20.25, 105.97), ("Hà Nam", 20.54, 105.91), ("Nam Định", 20.42, 106.17)],
    "Quảng Trị": [("Quảng Trị", 16.82, 107.10), ("Quảng Bình", 17.47, 106.62)],
    "Đà Nẵng": [("Đà Nẵng", 16.05, 108.20), ("Quảng Nam", 15.57, 108.47)],
    "Quảng Ngãi": [("Quảng Ngãi", 15.12, 108.80), ("Kon Tum", 14.35, 108.00)],
    "Gia Lai": [("Gia Lai", 13.98, 108.00), ("Bình Định", 13.78, 109.22)],
    "Khánh Hòa": [("Khánh Hòa", 12.24, 109.19), ("Ninh Thuận", 11.56, 108.99)],
    "Lâm Đồng": [("Lâm Đồng", 11.94, 108.46), ("Đắk Nông", 12.00, 107.69), ("Bình Thuận", 10.93, 108.10)],
    "Đắk Lắk": [("Đắk Lắk", 12.67, 108.04), ("Phú Yên", 13.09, 109.30)],
    "TP Hồ Chí Minh": [("TP.HCM", 10.78, 106.70), ("Bình Dương", 11.06, 106.67),
                       ("Bà Rịa - Vũng Tàu", 10.50, 107.17)],
    "Đồng Nai": [("Đồng Nai", 10.95, 106.84), ("Bình Phước", 11.54, 106.89)],
    "Tây Ninh": [("Tây Ninh", 11.31, 106.10), ("Long An", 10.54, 106.41)],
    "Cần Thơ": [("Cần Thơ", 10.03, 105.78), ("Hậu Giang", 9.78, 105.47), ("Sóc Trăng", 9.60, 105.97)],
    "Vĩnh Long": [("Vĩnh Long", 10.25, 105.97), ("Bến Tre", 10.24, 106.38), ("Trà Vinh", 9.93, 106.34)],
    "Đồng Tháp": [("Đồng Tháp", 10.46, 105.63), ("Tiền Giang", 10.36, 106.36)],
    "Cà Mau": [("Cà Mau", 9.18, 105.15), ("Bạc Liêu", 9.29, 105.72)],
    "An Giang": [("An Giang", 10.39, 105.44), ("Kiên Giang", 10.01, 105.08)],
}

# Tên dùng trong câu tìm, khi khác tên hiển thị của ứng dụng.
SEARCH_NAME = {"TP Hồ Chí Minh": "TP.HCM", "Huế": "TP Huế"}


def old_names(province: str) -> list[str]:
    main = SEARCH_NAME.get(province, province)
    return [name for name, _, _ in OLD_PROVINCES[province] if name != main]


def centres(province: str) -> list[tuple[float, float]]:
    return [(lat, lon) for _, lat, lon in OLD_PROVINCES[province]]
