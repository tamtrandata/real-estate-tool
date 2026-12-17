"""Hồ sơ khu: bằng chứng cho tăng giá, bán lại và hạ tầng của từng xã/phường × loại × diện tích.

Mọi số ở đây là giá rao và tình trạng hiện diện của tin trong các đợt quét đầy đủ. Không số nào
là giá chốt, giao dịch hay thời gian bán. Thiếu bằng chứng thì trả `insufficient` kèm lý do;
không có điểm thay thế và không lấy số cấp tỉnh bù cho xã/phường.
"""
from __future__ import annotations

import calendar
import json
from datetime import date, timedelta
from statistics import median

import pandas as pd

from .config import DATA_DIR, TYPE_LABEL
from .projects import store as project_store
from .score import RENT_FRESH_DAYS, SALE_PPM2_RANGE, area_bucket
from .view import haversine_km
from .wards import VERSION as WARD_VERSION, ward_code

PERIOD_DAYS = 90
MIN_PER_PERIOD = 20
MIN_SCANS = 3
MIN_SPAN_DAYS = 56
MIN_TRACKED = 20
HISTORY_DAYS = 365
# Quá mốc này thì chuỗi quét mô tả thị trường cũ, không còn dùng để nói về hôm nay.
MAX_SCAN_AGE_DAYS = 45
# Giá rao phải hơn nhóm đối chứng ít nhất chừng này (điểm phần trăm) mới gọi là tín hiệu.
TREND_MARGIN = 0.03
# Chênh tỷ lệ giảm giá rao hoặc tỷ lệ không còn thấy (điểm phần trăm) để gọi là khác đối chứng.
RESALE_MARGIN = 0.10
ACCESS_KM = 1.0
# Dự án của tỉnh khác chỉ được nêu trong hồ sơ khi điểm tiếp cận gần nhất nằm trong tầm này.
LIST_KM = 10.0
POINT_LABEL = {"station": "ga", "interchange": "nút giao"}
HORIZONS = (2, 5)
DELAY_YEARS = 2
MODERATE_SAMPLE = 40

INFRA_PATH = DATA_DIR / "infra_official.json"

TIERS = {
    "both": "Đáng khảo sát trước",
    "weak_resale": "Yếu vế bán lại",
    "weak_growth": "Yếu vế tăng giá",
    "no_edge": "Chưa thấy lợi thế",
    "insufficient": "Chưa đủ dữ liệu",
}
TIER_ORDER = list(TIERS)

CHECKLIST = [
    "Sổ: xem bản gốc và kiểm tại văn phòng đăng ký đất đai; «Có sổ» trên tin chỉ là lời người đăng.",
    "Quy hoạch và lộ giới: tra đúng thửa tại cơ quan quy hoạch, kể cả phần bị thu hồi cho dự án.",
    "Lối đi: đi thử từ thửa ra đường và tới ga, hỏi lối đi có thuộc quyền sử dụng không.",
    "Ngập: hỏi hàng xóm và xem lúc mưa lớn hoặc triều cường.",
    "Nguồn cung: đếm dự án và lô cùng loại sắp bán quanh đó.",
]


def _d(value: date) -> str:
    return f"{value.day}/{value.month}/{value.year}"


def _pct(value: float, signed: bool = False) -> str:
    text = f"{value * 100:+.1f}" if signed else f"{value * 100:.0f}"
    return text.replace(".", ",") + "%"


def _points(value: float) -> str:
    return f"{value * 100:+.1f}".replace(".", ",") + " điểm %"


def _money(value: float) -> str:
    if value >= 1e9:
        return f"{value / 1e9:.2f}".rstrip("0").rstrip(".").replace(".", ",") + " tỷ"
    return f"{value / 1e6:.0f} triệu"


def add_years(day: date, years: int) -> date:
    year = day.year + years
    return day.replace(year=year, day=min(day.day, calendar.monthrange(year, day.month)[1]))


def official_projects() -> list[dict]:
    return json.loads(INFRA_PATH.read_text(encoding="utf-8"))["projects"]


# --- Hạ tầng ---

def scenario(project: dict, today: date, years: int, delay_years: int = 0) -> tuple[bool, str]:
    """(có tính là hưởng lợi trong mốc không, lý do)."""
    if project["status"] == "proposed":
        return False, "Dự án mới ở mức đề xuất, chưa tính."
    if not project.get("milestone"):
        return False, "Nguồn chưa nêu mốc khai thác, chưa tính."
    milestone = date.fromisoformat(project["milestone"])
    if project["status"] != "operating" and milestone < today:
        return False, f"Đã quá mốc {_d(milestone)} mà chưa có nguồn xác nhận vận hành, chưa tính."
    # Công trình đã khai thác thì không còn gì để trễ.
    due = milestone if project["status"] == "operating" else add_years(milestone, delay_years)
    end = add_years(today, years)
    if due <= end:
        if project["status"] == "operating":
            return True, f"Đang khai thác, mốc {_d(due)}."
        return True, f"Mốc {_d(due)} nằm trong {years} năm tới (đến {_d(end)})."
    return False, f"Mốc {_d(due)} nằm ngoài {years} năm tới (đến {_d(end)})."


def nearest_access(lat: float, lon: float, projects: list[dict]) -> list[dict]:
    """Mỗi dự án một dòng, với điểm tiếp cận gần nhất: nhiều ga cùng tuyến không cộng dồn."""
    out = []
    for project in projects:
        point = min(project["access_points"], key=lambda p: haversine_km(lat, lon, p["lat"], p["lon"]))
        out.append({"project": project, "point": point,
                    "km": float(haversine_km(lat, lon, point["lat"], point["lon"]))})
    return sorted(out, key=lambda item: item["km"])


def infrastructure(location: tuple[float, float] | None, projects: list[dict], today: date,
                   province: str | None = None) -> dict:
    """Có `province` thì chỉ nêu dự án cùng tỉnh hoặc trong LIST_KM."""
    if location is None:
        return {"location": None, "projects": [], "note": "Tin của khu này không có tọa độ, chưa ước lượng được khoảng cách."}
    rows = []
    for item in nearest_access(*location, projects):
        p = item["project"]
        if province is not None and province not in p["provinces"] and item["km"] > LIST_KM:
            continue
        within = item["km"] <= ACCESS_KM
        horizons = {}
        for years in HORIZONS:
            on_time, on_time_why = scenario(p, today, years)
            delayed, delayed_why = scenario(p, today, years, DELAY_YEARS)
            horizons[str(years)] = {
                "counted": within and on_time, "on_time": on_time_why,
                "delayed_counted": within and delayed, "delayed": delayed_why,
            }
        rows.append({
            "id": p["id"], "name": p["name"], "status_note": p["status_note"],
            "milestone_note": p["milestone_note"], "source": p["source"], "checked": p["checked"],
            "coordinates_note": p["coordinates_note"], "station": item["point"]["name"],
            "station_id": item["point"]["id"], "km": round(item["km"], 1), "within": within,
            "point": POINT_LABEL[item["point"].get("kind", "station")], "auto": p.get("auto", False), "status": p["status"],
            "bad_news": p.get("bad_news", []),
            "horizons": horizons,
        })
    return {"location": list(location), "projects": rows, "note": None}


# --- Chuỗi quét ---

class History:
    """Các đợt quét tin bán đầy đủ đã lưu, mỗi ngày và phạm vi giữ đợt cuối."""

    def __init__(self, scans: pd.DataFrame, rows: pd.DataFrame, snapshots: pd.DataFrame):
        self.scans, self.rows, self.snapshots = scans, rows, snapshots

    def scope(self, ptype: str, lo: int, hi: int):
        s = self.scans[(self.scans.ptype == ptype) & (self.scans.band_lo <= lo) & (self.scans.band_hi >= hi)]
        if s.empty:
            return None
        bands = s.groupby(["band_lo", "band_hi"]).scan_date.nunique()
        band = (lo, hi) if (lo, hi) in bands.index else bands.idxmax()
        s = s[(s.band_lo == band[0]) & (s.band_hi == band[1])]
        s = s.sort_values("scan_id").drop_duplicates("scan_date", keep="last")
        return Scope(ptype, int(band[0]), int(band[1]), s, self)


class Scope:
    def __init__(self, ptype: str, lo: int, hi: int, scans: pd.DataFrame, history: History):
        self.lo, self.hi = lo, hi
        self.dates = sorted(scans.scan_date)
        rows = history.rows.merge(scans[["scan_id", "scan_date"]], on="scan_id")
        # Mã tin nguồn trả về, kể cả tin thiếu trường hoặc ngoài khoảng giá.
        self.seen = rows
        ok = rows.dropna(subset=["price", "size", "province", "ward"])
        ok = ok[ok.price.between(lo, hi) & (ok["size"] > 0)]
        ok = ok.assign(ppm2=ok.price / ok["size"])
        ok = ok[ok.ppm2.between(*SALE_PPM2_RANGE)]
        self.obs = ok.assign(code=[ward_code(p, w) for p, w in zip(ok.province, ok.ward)],
                             bucket=[area_bucket(ptype, s) for s in ok["size"]])
        self.snapshots = history.snapshots
        self._periods = None

    def periods(self):
        if self._periods is None:
            last = self.dates[-1]
            out = []
            for k in (1, 0):
                end = last - timedelta(days=PERIOD_DAYS * k)
                start = end - timedelta(days=PERIOD_DAYS)
                rows = self.obs[(self.obs.scan_date > start) & (self.obs.scan_date <= end)]
                rows = rows.sort_values("scan_date").drop_duplicates("listing_id", keep="last")
                out.append({"from": start + timedelta(days=1), "to": end, "rows": rows,
                            "scans": sum(start < d <= end for d in self.dates)})
            self._periods = out
        return self._periods


def load_history(con, today: date) -> History:
    tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
    if not {"scans", "scan_listings"} <= tables:
        scans = pd.DataFrame(columns=["scan_id", "scan_date", "ptype", "band_lo", "band_hi"])
        rows = pd.DataFrame(columns=["scan_id", "listing_id", "price", "size", "lat", "lon", "province", "ward", "orig_list_time"])
    else:
        since = today - timedelta(days=HISTORY_DAYS)
        scans = con.execute(
            "SELECT scan_id, scan_date, ptype, band_lo, band_hi FROM scans "
            "WHERE complete AND scan_date BETWEEN ? AND ?", [since, today]).df()
        rows = con.execute(
            "SELECT * FROM scan_listings WHERE scan_id IN "
            "(SELECT scan_id FROM scans WHERE complete AND scan_date BETWEEN ? AND ?)", [since, today]).df()
    scans["scan_date"] = pd.to_datetime(scans["scan_date"]).dt.date
    snapshots = (con.execute("SELECT listing_id, snap_date, price FROM snapshots WHERE snap_date BETWEEN ? AND ?",
                             [today - timedelta(days=HISTORY_DAYS), today]).df()
                 if "snapshots" in tables else pd.DataFrame(columns=["listing_id", "snap_date", "price"]))
    snapshots["snap_date"] = pd.to_datetime(snapshots["snap_date"]).dt.date
    return History(scans, rows, snapshots)


def _clusters(rows: pd.DataFrame) -> list[int]:
    """Nhãn cụm nghi trùng: hai mã cùng xã/phường, cùng diện tích và cùng giá hoặc cùng tọa độ."""
    parent = list(range(len(rows)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    first: dict = {}
    for i, r in enumerate(rows.itertuples()):
        size = round(r.size)
        keys = [("price", r.province, r.ward, size, r.price)]
        if pd.notna(r.lat) and pd.notna(r.lon):
            keys.append(("place", r.province, r.ward, size, round(r.lat, 4), round(r.lon, 4)))
        for key in keys:
            if key in first:
                parent[root(i)] = root(first[key])
            else:
                first[key] = i
    return [root(i) for i in range(len(rows))]


def _collapse(rows: pd.DataFrame) -> pd.DataFrame:
    """Chỉ dùng để thử độ nhạy của kết luận; không gộp hay ẩn tin nào trong dữ liệu hiển thị."""
    if rows.empty:
        return rows
    ordered = rows.sort_values("listing_id")
    return ordered[~pd.Series(_clusters(ordered), index=ordered.index).duplicated()]


def _groups(rows: pd.DataFrame, seg: dict, excluded: set[str]):
    same = rows[(rows.bucket == seg["bucket"]) & (rows.province == seg["province"]) & rows.code.notna()]
    mine = same[same.code == seg["code"]]
    control = same[(same.code != seg["code"]) & ~same.code.isin(excluded)]
    return mine, control


# --- Tăng giá (giá rao) ---

def _trend_status(seg_rows, ctrl_rows):
    if min(len(r) for r in (*seg_rows, *ctrl_rows)) < MIN_PER_PERIOD:
        return None
    seg_change = seg_rows[1].ppm2.median() / seg_rows[0].ppm2.median() - 1
    ctrl_change = ctrl_rows[1].ppm2.median() / ctrl_rows[0].ppm2.median() - 1
    above = seg_change > 0 and seg_change - ctrl_change >= TREND_MARGIN
    return "above" if above else "not_above"


def price_evidence(scope: Scope | None, seg: dict, excluded: set[str], today: date) -> dict:
    out = {"status": "insufficient", "reasons": [], "facts": [], "confidence": "Chưa có"}
    if seg["code"] is None:
        out["reasons"].append("Chưa khớp được tên xã/phường của tin với mã trong danh mục hành chính.")
        return out
    if scope is None:
        out["reasons"].append("Chưa có đợt quét đầy đủ nào được lưu cho loại và khoảng giá này (0/2 kỳ 90 ngày có đợt quét).")
        return out
    periods = scope.periods()
    split = [_groups(p["rows"], seg, excluded) for p in periods]
    seg_rows = [s[0] for s in split]
    ctrl_rows = [s[1] for s in split]
    for name, p, mine, ctrl in zip(("Kỳ trước", "Kỳ này"), periods, seg_rows, ctrl_rows):
        span = f"{name} ({_d(p['from'])}–{_d(p['to'])})"
        if not p["scans"]:
            out["reasons"].append(f"{span}: chưa có đợt quét đầy đủ nào.")
            continue
        if len(mine) < MIN_PER_PERIOD:
            out["reasons"].append(f"{span}: khu này có {len(mine)}/{MIN_PER_PERIOD} tin phân biệt.")
        if len(ctrl) < MIN_PER_PERIOD:
            out["reasons"].append(f"{span}: nhóm đối chứng có {len(ctrl)}/{MIN_PER_PERIOD} tin phân biệt.")
    age = (today - scope.dates[-1]).days
    if age > MAX_SCAN_AGE_DAYS:
        out["reasons"].append(f"Đợt quét đầy đủ gần nhất đã cách {age} ngày (quá {MAX_SCAN_AGE_DAYS} ngày); cần cập nhật tin.")
    if out["reasons"]:
        return out

    status = _trend_status(seg_rows, ctrl_rows)
    collapsed = _trend_status([_collapse(r) for r in seg_rows], [_collapse(r) for r in ctrl_rows])
    suspected = sum(len(r) - len(_collapse(r)) for r in (*seg_rows, *ctrl_rows))
    if collapsed != status:
        out["reasons"].append(f"Có {suspected} tin nghi đăng trùng dưới mã khác, đủ để đảo kết luận. "
                              "Cần xem tay các tin này trước khi tin vào xu hướng giá.")
        return out

    changes = []
    for label, rows in (("Khu này", seg_rows), ("Đối chứng", ctrl_rows)):
        a, b = rows[0].ppm2.median(), rows[1].ppm2.median()
        changes.append(b / a - 1)
        out["facts"].append(f"{label}: trung vị giá rao {_money(a)}/m² ({len(rows[0])} tin) → "
                            f"{_money(b)}/m² ({len(rows[1])} tin), {_pct(b / a - 1, signed=True)}.")
    out["facts"].append(f"So hai kỳ 90 ngày: {_d(periods[0]['from'])}–{_d(periods[0]['to'])} và "
                        f"{_d(periods[1]['from'])}–{_d(periods[1]['to'])}. Chênh với đối chứng: {_points(changes[0] - changes[1])}.")
    if suspected:
        out["facts"].append(f"{suspected} tin nghi đăng trùng; bỏ chúng ra thử thì kết luận không đổi.")
    out["status"] = status
    smallest = min(len(r) for r in (*seg_rows, *ctrl_rows))
    out["confidence"] = "Vừa" if smallest >= MODERATE_SAMPLE else "Thấp"
    return out


# --- Bán lại (tín hiệu từ tin rao) ---

def _follow(scope: Scope, cohort: pd.DataFrame) -> pd.DataFrame:
    """Gắn cho từng tin theo dõi: còn thấy, đổi giá ra ngoài khoảng, hay không còn thấy."""
    first, last = scope.dates[0], scope.dates[-1]
    at_last = scope.seen[scope.seen.scan_date == last].set_index("listing_id").price
    later = scope.seen[scope.seen.scan_date > first].dropna(subset=["price"])
    snaps = scope.snapshots[(scope.snapshots.snap_date > first) & (scope.snapshots.snap_date <= last)]
    last_snap = snaps.sort_values("snap_date").drop_duplicates("listing_id", keep="last").set_index("listing_id").price
    lowest = pd.concat([later[["listing_id", "price"]], snaps[["listing_id", "price"]]]).groupby("listing_id").price.min()
    outcome, cut = [], []
    for r in cohort.itertuples():
        i = r.listing_id
        if i in at_last.index:
            price = at_last[i]
            outcome.append("moved" if pd.notna(price) and not scope.lo <= price <= scope.hi else "seen")
        elif i in last_snap.index and not scope.lo <= last_snap[i] <= scope.hi:
            outcome.append("moved")
        else:
            outcome.append("missing")
        cut.append(bool(i in lowest.index and lowest[i] < r.price))
    return cohort.assign(outcome=outcome, cut=cut)


def _resale_status(seg: pd.DataFrame, ctrl: pd.DataFrame):
    if len(seg) < MIN_TRACKED or len(ctrl) < MIN_TRACKED:
        return None
    cuts = seg.cut.mean() - ctrl.cut.mean()
    missing = (seg.outcome == "missing").mean() - (ctrl.outcome == "missing").mean()
    # Làm tròn để đúng 10 điểm phần trăm không bị sai số dấu phẩy động đẩy xuống dưới ngưỡng.
    cuts, missing = round(cuts, 9), round(missing, 9)
    # Tin rời danh sách có thể chỉ là hết hạn, nên riêng tỷ lệ không còn thấy cao không bao giờ là tín hiệu thuận.
    if cuts <= -RESALE_MARGIN and missing >= 0:
        return "favorable"
    if cuts >= 0 and missing <= 0 and (cuts >= RESALE_MARGIN or missing <= -RESALE_MARGIN):
        return "unfavorable"
    return "no_clear"


def _relisted(scope: Scope, cohort: pd.DataFrame) -> pd.DataFrame:
    """Coi tin không còn thấy là vẫn rao nếu sau đó có mã mới cùng nơi, cùng diện tích."""
    baseline_ids = set(scope.seen[scope.seen.scan_date == scope.dates[0]].listing_id)
    new = scope.obs[~scope.obs.listing_id.isin(baseline_ids) & scope.obs.lat.notna() & scope.obs.lon.notna()]
    places = {(r.province, r.ward, round(r.size), round(r.lat, 4), round(r.lon, 4)) for r in new.itertuples()}
    outcome = [
        "seen" if r.outcome == "missing" and pd.notna(r.lat)
        and (r.province, r.ward, round(r.size), round(r.lat, 4), round(r.lon, 4)) in places else r.outcome
        for r in cohort.itertuples()
    ]
    return cohort.assign(outcome=outcome)


def resale_evidence(scope: Scope | None, seg: dict, excluded: set[str], today: date) -> dict:
    out = {"status": "insufficient", "reasons": [], "facts": [], "confidence": "Chưa có"}
    if seg["code"] is None:
        out["reasons"].append("Chưa khớp được tên xã/phường của tin với mã trong danh mục hành chính.")
        return out
    n_scans = len(scope.dates) if scope else 0
    if n_scans < MIN_SCANS:
        out["reasons"].append(f"Mới có {n_scans}/{MIN_SCANS} đợt quét đầy đủ cùng loại và khoảng giá.")
    if scope is None:
        return out
    span = (scope.dates[-1] - scope.dates[0]).days
    if span < MIN_SPAN_DAYS:
        out["reasons"].append(f"Các đợt quét mới trải {span}/{MIN_SPAN_DAYS} ngày (cần ít nhất 8 tuần).")
    age = (today - scope.dates[-1]).days
    if age > MAX_SCAN_AGE_DAYS:
        out["reasons"].append(f"Đợt quét đầy đủ gần nhất đã cách {age} ngày (quá {MAX_SCAN_AGE_DAYS} ngày); cần cập nhật tin.")
    baseline = scope.obs[scope.obs.scan_date == scope.dates[0]]
    mine, control = _groups(baseline, seg, excluded)
    if len(mine) < MIN_TRACKED:
        out["reasons"].append(f"Nhóm theo dõi từ {_d(scope.dates[0])} có {len(mine)}/{MIN_TRACKED} tin phân biệt.")
    if len(control) < MIN_TRACKED:
        out["reasons"].append(f"Nhóm đối chứng từ {_d(scope.dates[0])} có {len(control)}/{MIN_TRACKED} tin phân biệt.")
    if out["reasons"]:
        return out

    mine, control = _follow(scope, mine), _follow(scope, control)
    status = _resale_status(mine, control)
    relisted = _resale_status(_relisted(scope, mine), _relisted(scope, control))
    collapsed = _resale_status(_collapse(mine), _collapse(control))
    if relisted != status:
        out["reasons"].append("Một số tin không còn thấy có vẻ đã đăng lại dưới mã khác, đủ để đảo kết luận.")
    if collapsed != status:
        out["reasons"].append("Một số tin theo dõi nghi là đăng trùng dưới mã khác, đủ để đảo kết luận.")
    if out["reasons"]:
        return out

    out["facts"].append(f"{n_scans} đợt quét đầy đủ từ {_d(scope.dates[0])} đến {_d(scope.dates[-1])} ({span} ngày).")
    for label, rows in (("Khu này", mine), ("Đối chứng", control)):
        n = len(rows)
        counts = rows.outcome.value_counts()
        line = (f"{label}: theo {n} tin; {_pct(rows.cut.mean())} từng giảm giá rao; "
                f"{_pct(counts.get('missing', 0) / n)} không còn thấy (không biết là đã bán, hết hạn hay ẩn)")
        ages = [(scope.dates[-1] - t.date()).days for t in rows[rows.outcome == "seen"].orig_list_time.dropna()]
        if ages:
            line += f"; tin còn thấy đã rao trung vị {median(ages):.0f} ngày"
        if counts.get("moved", 0):
            line += f"; {counts['moved']} tin vẫn rao nhưng đổi giá ra ngoài khoảng quét"
        out["facts"].append(line + ".")
    out["status"] = status
    out["confidence"] = "Vừa" if min(len(mine), len(control)) >= MODERATE_SAMPLE and n_scans >= 5 else "Thấp"
    return out


# --- Ghép hồ sơ ---

GROWTH_LABEL = {
    "insufficient": "Chưa đủ dữ liệu",
    "not_above": "Giá rao không tăng hơn nhóm đối chứng",
    "signal": "Giá rao tăng hơn đối chứng, chưa có căn cứ tiếp cận trong mốc này",
    "basis": "Có cơ sở để khảo sát",
}
RESALE_LABEL = {
    "insufficient": "Chưa đủ dữ liệu",
    "favorable": "Tín hiệu tin rao thuận hơn đối chứng",
    "unfavorable": "Tín hiệu tin rao yếu hơn đối chứng",
    "no_clear": "Không khác rõ so với đối chứng",
}


def verdict(price: str, resale: str, access: bool) -> tuple[str, str]:
    """(mức tăng giá, nhóm xếp). Hạ tầng chỉ nâng một tín hiệu giá đã đo được, không bù cho bán lại."""
    growth = price if price != "above" else ("basis" if access else "signal")
    if growth == "basis" and resale == "favorable":
        tier = "both"
    elif growth == "basis":
        tier = "weak_resale"
    elif resale == "favorable":
        tier = "weak_growth"
    elif growth != "insufficient" and resale != "insufficient":
        tier = "no_edge"
    else:
        tier = "insufficient"
    return growth, tier


def tier_label(tier: str, growth: str, resale: str) -> str:
    if tier == "weak_resale" and resale == "insufficient":
        return "Tăng giá có cơ sở, thiếu dữ liệu bán lại"
    if tier == "weak_growth" and growth == "insufficient":
        return "Bán lại thuận, thiếu dữ liệu giá"
    return TIERS[tier]


def _answer(tier: str, growth: str, resale: str, years: int) -> str:
    if tier == "both":
        return (f"Nên đi khảo sát khu này trước: giá rao tăng hơn nhóm đối chứng, có ga hoặc nút giao trong tầm ở mốc {years} năm "
                "và tín hiệu tin rao thuận hơn. Đây chưa phải lý do để đặt cọc.")
    if tier == "weak_resale":
        tail = "chưa đủ dữ liệu để nói về bán lại" if resale == "insufficient" else "vế bán lại chưa được ủng hộ"
        return f"Có lý do để xem khu này về tăng giá ở mốc {years} năm, nhưng {tail}."
    if tier == "weak_growth":
        tail = {"insufficient": "chưa đủ dữ liệu để nói về tăng giá", "not_above": "giá rao không tăng hơn nhóm đối chứng",
                "signal": f"giá rao tăng hơn nhưng chưa có căn cứ tiếp cận trong {years} năm"}[growth]
        return f"Tin rao ở khu này luân chuyển thuận hơn, nhưng {tail}."
    if tier == "no_edge":
        return f"Đã đủ dữ liệu để so, và chưa thấy lý do chọn khu này hơn các khu tương đương ở mốc {years} năm."
    if growth == "insufficient" and resale == "insufficient":
        return "Chưa thể nói khu này có tiềm năng hay không: chưa đủ lịch sử tin rao để so."
    if growth == "insufficient":
        return "Chưa thể kết luận: có tín hiệu bán lại nhưng chưa đủ dữ liệu về giá rao."
    return "Chưa thể kết luận: có số liệu giá rao nhưng chưa đủ dữ liệu về bán lại."


def _rent_note(rents: pd.DataFrame, seg: dict) -> str:
    if seg["ptype"] == "land":
        return "Đất: không có số liệu cho thuê để tham khảo."
    same = rents[(rents.province == seg["province"]) & (rents.ward == seg["ward"]) & (rents.ptype == seg["ptype"])]
    same = same[[area_bucket(seg["ptype"], s) == seg["bucket"] for s in same["size"]]]
    if same.empty:
        return f"Chưa có tin thuê cùng xã/phường, loại và diện tích thấy trong {RENT_FRESH_DAYS} ngày qua."
    return (f"{len(same)} tin thuê cùng xã/phường, loại và diện tích trong {RENT_FRESH_DAYS} ngày qua; "
            f"trung vị giá rao thuê {median(same.price / same['size']) / 1000:.0f} nghìn/m²/tháng.")


def _supply_note(scope: Scope | None, seg: dict) -> str:
    if scope is None or seg["code"] is None:
        return "Nguồn cung cạnh tranh: chưa rõ."
    last = scope.obs[scope.obs.scan_date == scope.dates[-1]]
    mine, _ = _groups(last, seg, set())
    return (f"Nguồn cung cạnh tranh: {len(mine)} tin cùng nhóm trong đợt quét đầy đủ {_d(scope.dates[-1])}; "
            "chưa tính dự án sắp mở bán.")


def build(con, lo: int, hi: int, today: date) -> dict[str, dict]:
    """Hồ sơ của các nhóm có tin bán trong khoảng giá được hỏi, khóa bằng JSON [tỉnh, xã, loại, nhóm diện tích]."""
    listings = con.execute(
        "SELECT kind, ptype, price, size, lat, lon, province, ward, last_seen FROM listings").df()
    listings = listings.dropna(subset=["ptype", "price", "size", "province", "ward"])
    listings = listings[listings.ptype.isin(TYPE_LABEL) & (listings["size"] > 0)]
    sales = listings[listings.kind == "sale"]
    rents = listings[(listings.kind == "rent")
                     & (pd.to_datetime(listings.last_seen) >= pd.Timestamp(today - timedelta(days=RENT_FRESH_DAYS)))]
    sales = sales.assign(bucket=[area_bucket(p, s) for p, s in zip(sales.ptype, sales["size"])])

    history = load_history(con, today)
    scopes = {ptype: history.scope(ptype, lo, hi) for ptype in TYPE_LABEL}
    official = official_projects()
    found = project_store.load(con, today, official)
    projects = official + [project_store.as_profile_project(p) for p in found if p["counted"]]
    official_ids = {p["id"] for p in official}
    uncounted: dict[str, list[dict]] = {}
    for p in found:
        if not p["counted"] and p["id"] not in official_ids:
            for province in p["provinces"]:
                uncounted.setdefault(province, []).append(
                    {"name": p["name"], "kind_label": p["kind_label"], "reason": p["reasons"][0]})
    located = sales.dropna(subset=["lat", "lon"])
    near_wards = set()
    for (province, ward), g in located.groupby(["province", "ward"]):
        if nearest_access(g.lat.median(), g.lon.median(), projects)[0]["km"] <= ACCESS_KM:
            near_wards.add(ward_code(province, ward))

    out = {}
    for (province, ward, ptype, bucket), g in sales.groupby(["province", "ward", "ptype", "bucket"]):
        if not g.price.between(lo, hi).any():
            continue
        seg = {"province": province, "ward": ward, "ptype": ptype, "bucket": bucket, "code": ward_code(province, ward)}
        points = g.dropna(subset=["lat", "lon"])
        location = (float(points.lat.median()), float(points.lon.median())) if len(points) else None
        infra = infrastructure(location, projects, today, province)
        infra["others"] = uncounted.get(province, [])
        near = any(p["within"] for p in infra["projects"])
        # Khu gần ga phải so với khu không gần ga, nếu không tác động của ga nằm ở cả hai vế.
        excluded = near_wards if near else set()
        scope = scopes[ptype]
        price = price_evidence(scope, seg, excluded, today)
        resale = resale_evidence(scope, seg, excluded, today)
        resale["label"] = RESALE_LABEL[resale["status"]]

        horizons = {}
        for years in HORIZONS:
            access = any(p["horizons"][str(years)]["counted"] for p in infra["projects"])
            growth, tier = verdict(price["status"], resale["status"], access)
            support, against = [], []
            if price["status"] == "above":
                support.append("Giá rao/m² tăng hơn các xã/phường tương đương cùng tỉnh.")
            elif price["status"] == "not_above":
                against.append("Giá rao/m² không tăng hơn các xã/phường tương đương cùng tỉnh.")
            if resale["status"] == "favorable":
                support.append("Tin theo dõi giảm giá rao ít hơn nhóm đối chứng và không nằm lại nhiều hơn.")
            elif resale["status"] == "unfavorable":
                against.append("Tin theo dõi giảm giá rao nhiều hơn hoặc nằm lại lâu hơn nhóm đối chứng.")
            for p in infra["projects"]:
                h = p["horizons"][str(years)]
                if h["counted"]:
                    state = "đang khai thác." if p["status"] == "operating" else f"dự kiến khai thác trong {years} năm tới nếu đúng tiến độ."
                    support.append(f"Cách {p['point']} {p['station']} khoảng {str(p['km']).replace('.', ',')} km; {p['name']} {state}")
                    if not h["delayed_counted"]:
                        against.append(f"Nếu {p['name']} trễ {DELAY_YEARS} năm thì {p['point']} không còn nằm trong mốc {years} năm.")
                    for news in p["bad_news"][:2]:
                        against.append(f"{p['name']}, tin xấu có nguồn: «{news['quote']}»")
            if price["status"] != "insufficient":
                against.append("Giá rao có thể đã tính trước kỳ vọng hạ tầng; tin đổi giá ra ngoài khoảng quét làm lệch trung vị.")
            horizons[str(years)] = {
                "growth": growth, "growth_label": GROWTH_LABEL[growth], "tier": tier, "tier_label": tier_label(tier, growth, resale["status"]),
                "tier_order": TIER_ORDER.index(tier), "answer": _answer(tier, growth, resale["status"], years),
                "support": support, "against": against,
            }
        sample = []
        if scope:
            sample.append(f"Mẫu: tin bán cả nước giá {_money(scope.lo)}–{_money(scope.hi)}, {len(scope.dates)} đợt quét đầy đủ.")
        sample.append(f"Đối chứng: cùng loại, cùng nhóm diện tích, các xã/phường khác trong {province}"
                      + (", trừ các xã/phường cũng gần ga hoặc nút giao đang tính." if near else "."))
        sample.append(f"Mã xã/phường {seg['code']} ({WARD_VERSION})." if seg["code"] else
                      f"Chưa có mã xã/phường ({WARD_VERSION}).")
        key = json.dumps([province, ward, ptype, bucket], ensure_ascii=False, separators=(",", ":"))
        out[key] = {
            "price": price, "resale": resale, "infra": infra, "horizons": horizons, "sample": sample,
            "resale_unknowns": ["Ai có thể mua lại: chưa rõ, chưa có nguồn.", _supply_note(scope, seg),
                                "Giá chốt và thời gian bán: chưa rõ, chưa có dữ liệu giao dịch."],
            "rent": _rent_note(rents, seg), "checklist": CHECKLIST,
        }
    return out
