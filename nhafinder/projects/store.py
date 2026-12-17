"""Dự án và bằng chứng trong DuckDB, và luật quyết dự án nào được tính vào hồ sơ khu.

Bằng chứng chỉ được thêm, không sửa; trạng thái, mốc và lịch sử mốc được tính lại từ bằng chứng mỗi lần đọc.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date

from .provinces import OLD_PROVINCES
from .evidence import CONTEXT_KINDS, KINDS, POINT_KINDS, STATUSES, fold
from .osm import locate, point_name

SCHEMA = """
CREATE TABLE IF NOT EXISTS projects (project_id VARCHAR PRIMARY KEY, name VARCHAR, kind VARCHAR);
CREATE TABLE IF NOT EXISTS project_evidence (
    run_id BIGINT, project_id VARCHAR, province VARCHAR, url VARCHAR, title VARCHAR, tier VARCHAR,
    published DATE, checked DATE, field VARCHAR, value VARCHAR, quote VARCHAR
);
CREATE TABLE IF NOT EXISTS project_points (
    project_id VARCHAR, kind VARCHAR, name VARCHAR, lat DOUBLE, lon DOUBLE, osm VARCHAR
);
CREATE TABLE IF NOT EXISTS project_runs (
    run_id BIGINT PRIMARY KEY, province VARCHAR, run_date DATE, model VARCHAR,
    searches INTEGER, fetches INTEGER, pages INTEGER, input_tokens BIGINT, output_tokens BIGINT,
    cost_usd DOUBLE, changes VARCHAR[]
);
"""

# Loại điểm tiếp cận được tính cho từng loại dự án: ga cho đường ray, nút giao cho đường bộ.
POINT_KIND_FOR = {"metro": "station", "railway": "station", "expressway": "interchange",
                  "ring_road": "interchange", "road": "interchange", "bridge": "interchange"}
_ROMAN = {"i": "1", "ii": "2", "iii": "3", "iv": "4", "v": "5", "vi": "6"}


def name_key(name: str) -> str:
    """Khoá gộp: hai bài gọi cùng một dự án hơi khác nhau phải ra cùng khoá, hai dự án khác nhau thì không."""
    t = unicodedata.normalize('NFC', name).lower()
    for pattern, repl in (
        (r"\bthành phố hồ chí minh\b|\btp\.?\s*hồ chí minh\b|\btp\.?\s*hcm\b|\bhồ chí minh\b", "hcm"),
        (r"\bđường sắt đô thị\b|\btàu điện (ngầm|đô thị)\b", "metro"),
        (r"\bđầu tư xây dựng\b|\bxây dựng\b|\bdự án\b|\bcông trình\b|\btuyến\b|\bđường\b|\bsố\b|\bthành phố\b|\btp\b", " "),
    ):
        t = re.sub(pattern, repl, t)
    t = fold(t)
    words = t.split()
    out = []
    for i, w in enumerate(words):
        out.append(_ROMAN[w] if w in _ROMAN and i and words[i - 1] in ("dai", "metro") else w)
    return " ".join(out)


def _regions(name: str) -> set[str]:
    text = fold(name)
    regions = set()
    for province, names in OLD_PROVINCES.items():
        for alias in [province, *(n for n, _, _ in names)]:
            value = fold(alias)
            if value and re.search(r'(?<!\w)' + re.escape(value) + r'(?!\w)', text):
                regions.add(province)
    if re.search(r'\b(hcm|tphcm|ho chi minh)\b', text):
        regions.add('TP Hồ Chí Minh')
    if 'vung thu do' in text:
        regions.add('Hà Nội')
    return regions


def _generic(name: str) -> bool:
    return bool(re.fullmatch(r'(?:vanh dai|metro|quoc lo) \d+', name_key(name)))


def _compatible(name: str, target: str, target_id: str, province: str) -> bool:
    left, right = _regions(name), _regions(target)
    if left and right and left.isdisjoint(right):
        return False
    if _generic(target) and not target_id.endswith('--' + '-'.join(fold(province).split())):
        return False
    def endpoints(value):
        parts = re.split(r'\s*[-–—]\s*', value)
        if len(parts) < 2:
            return set()
        return {name_key(part) for part in parts if name_key(part)}
    ends_a, ends_b = endpoints(name), endpoints(target)
    if len(ends_a) >= 2 and len(ends_b) >= 2 and not any(
            a == b or a.endswith(' ' + b) or b.endswith(' ' + a) for a in ends_a for b in ends_b):
        return False
    a, b = fold(name), fold(target)
    components = r'\b(?:giai doan|du an thanh phan)\b'
    if bool(re.search(components, a)) != bool(re.search(components, b)):
        return False
    section_a = re.search(r'\bđoạn\s+(.+)', name, re.IGNORECASE)
    section_b = re.search(r'\bđoạn\s+(.+)', target, re.IGNORECASE)
    if bool(section_a) != bool(section_b):
        section, other = (section_a, target) if section_a else (section_b, name)
        section_key = name_key(section.group(1))
        if not section_key or not name_key(other).endswith(section_key):
            return False
    phases = r'\b(?:giai doan|du an thanh phan) (\d+)\b'
    phase_a, phase_b = re.search(phases, a), re.search(phases, b)
    return not (phase_a and phase_b and phase_a.group(1) != phase_b.group(1))


def official_id_for(name: str, kind: str, province: str, same_as: str | None, official: list[dict]) -> str | None:
    by_id = {p["id"]: p for p in official}
    ids = set(by_id)
    if same_as in ids and _compatible(name, by_id[same_as]['name'], same_as, province):
        return same_as
    key = name_key(name)
    for p in official:
        if key == name_key(p["name"]):
            return p["id"]
    metro2 = "hcm-metro-2-ben-thanh-tham-luong"
    if metro2 in ids and kind == "metro" and province == "TP Hồ Chí Minh" and \
            _compatible(name, by_id[metro2]['name'], metro2, province) and \
            (re.search(r"\bmetro 2\b", key) or ("ben thanh" in key and "tham luong" in key)):
        return metro2
    return None


def project_id_for(found: dict, province: str, known: dict[str, str], official: list[dict]) -> str:
    official_id = official_id_for(found["name"], found["kind"], province, found["same_as"], official)
    if official_id:
        return official_id
    if found["same_as"] in known and _compatible(found['name'], known[found['same_as']], found['same_as'], province):
        return found["same_as"]
    key = "-".join(name_key(found["name"]).split()) or "du-an"
    if _generic(found['name']):
        key += '--' + '-'.join(fold(province).split())
    return key


def _has_tables(con) -> bool:
    return bool(con.execute("SELECT count(*) FROM duckdb_tables() WHERE table_name = 'project_evidence'").fetchone()[0])


def known_projects(con) -> dict[str, str]:
    if not _has_tables(con):
        return {}
    return dict(con.execute("SELECT project_id, name FROM projects ORDER BY project_id").fetchall())


def last_run(con, province: str) -> dict | None:
    if not _has_tables(con):
        return None
    row = con.execute("SELECT run_date, cost_usd, changes, model FROM project_runs WHERE province = ? "
                      "ORDER BY run_id DESC LIMIT 1", [province]).fetchone()
    if not row:
        return None
    return {"date": row[0].isoformat(), "cost_usd": row[1], "changes": list(row[2] or []), "model": row[3]}


def add_evidence(con, run_id: int, province: str, today: date, page: dict, found: dict, project_id: str) -> None:
    con.execute("INSERT INTO projects VALUES (?, ?, ?) ON CONFLICT DO NOTHING",
                [project_id, found["name"], found["kind"]])
    for name, value, quote in found["fields"]:
        row = [project_id, page["url"], name, value, quote]
        if con.execute("SELECT 1 FROM project_evidence WHERE project_id = ? AND url = ? AND field = ? "
                       "AND value = ? AND quote = ?", row).fetchone():
            continue
        con.execute("INSERT INTO project_evidence VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    [run_id, project_id, province, page["url"], page["title"], page["tier"],
                     page["published"], today, name, value, quote])


def locate_points(con, osm_points: list[dict]) -> None:
    """Tính lại toạ độ mọi dự án từ tên ga và nút giao trong câu trích nguồn A."""
    con.execute("DELETE FROM project_points")
    rows = con.execute(
        "SELECT DISTINCT e.project_id, p.kind, e.field, e.value, e.province FROM project_evidence e "
        "JOIN projects p USING (project_id) WHERE e.tier = 'A' AND e.field IN ('station', 'interchange') "
        "ORDER BY ALL").fetchall()
    seen = set()
    for project_id, kind, point_kind, name, province in rows:
        if POINT_KIND_FOR.get(kind) != point_kind:
            continue
        place = locate(point_kind, name, province, osm_points)
        key = (project_id, point_kind, point_name(point_kind, name))
        if place and key not in seen:
            seen.add(key)
            con.execute("INSERT INTO project_points VALUES (?, ?, ?, ?, ?, ?)",
                        [project_id, point_kind, name, place["lat"], place["lon"], place["osm"]])


def _vi_date(day: date) -> str:
    return f"{day.day}/{day.month}/{day.year}"


def _newest(rows: list[dict]) -> list[dict]:
    """Các dòng có ngày đăng mới nhất; trang không ghi ngày được coi là cũ nhất."""
    top = max(r["published"] or date.min for r in rows)
    return [r for r in rows if (r["published"] or date.min) == top]


# Khi hai câu trích cùng ngày nói khác nhau, chọn trạng thái ít thuận lợi hơn.
_CAUTION = ["paused", "proposed", "approved", "construction", "operating"]


def resolve(project_id: str, name: str, kind: str, rows: list[dict], points: list[dict],
            today: date, official_ids: set[str]) -> dict:
    official = [r for r in rows if r["tier"] == "A"]
    statuses = [r for r in official if r["field"] == "status"]
    milestones = [r for r in official if r["field"] == "milestone"]
    status_row = min(_newest(statuses), key=lambda r: _CAUTION.index(r["value"])) if statuses else None
    milestone_row = max(_newest(milestones), key=lambda r: r["value"]) if milestones else None
    status = status_row["value"] if status_row else None
    milestone = date.fromisoformat(milestone_row["value"]) if milestone_row else None

    history = []
    for r in sorted(milestones, key=lambda r: (r["published"] or date.min, r["value"])):
        if not history or history[-1]["date"] != r["value"]:
            history.append({"date": r["value"], "published": r["published"].isoformat() if r["published"] else None,
                            "url": r["url"]})
    delays = sum(b["date"] > a["date"] for a, b in zip(history, history[1:]))

    def cite(r):
        return {"quote": r["quote"], "url": r["url"], "title": r["title"], "tier": r["tier"], "value": r["value"],
                "published": r["published"].isoformat() if r["published"] else None, "checked": r["checked"].isoformat()}

    other = []
    for r in rows:
        if r["field"] == "milestone" and (milestone is None or r["value"] != milestone.isoformat()) \
                and r is not milestone_row:
            other.append({**cite(r), "label": "Mốc " + _vi_date(date.fromisoformat(r["value"]))})
        elif r["field"] == "status" and r["value"] != status:
            other.append({**cite(r), "label": STATUSES[r["value"]]})

    reasons = []
    point_kind = POINT_KIND_FOR.get(kind)
    named = sorted({r["value"] for r in official if r["field"] == point_kind})
    if project_id in official_ids:
        reasons.append("Dự án này đã có bản kiểm tay; hồ sơ khu dùng bản kiểm tay.")
    elif kind in CONTEXT_KINDS:
        reasons.append(f"{KINDS[kind]} chỉ là bối cảnh, không cộng vào mức xếp của khu.")
    elif not official:
        reasons.append("Chỉ có nguồn báo chí, chưa có nguồn chính thức.")
    else:
        if status is None:
            reasons.append("Chưa có câu trích chính thức nói rõ đang thi công hay đang khai thác.")
        elif status not in ("construction", "operating"):
            reasons.append(f"Nguồn chính thức mới nhất nói dự án đang ở mức: {STATUSES[status].lower()}.")
        if milestone is None:
            reasons.append("Chưa có mốc hoàn thành hoặc khai thác từ nguồn chính thức.")
        elif status == "construction" and milestone < today:
            reasons.append(f"Đã quá mốc {_vi_date(milestone)} mà chưa có nguồn xác nhận khai thác.")
        if not named:
            reasons.append(f"Nguồn chính thức chưa nêu tên {POINT_KINDS[point_kind]} nào của dự án.")
        elif not points:
            reasons.append(f"Chưa tìm được toạ độ trên bản đồ OSM cho {POINT_KINDS[point_kind]}: {', '.join(named[:4])}.")

    sources = {}
    for r in sorted(rows, key=lambda r: (r["tier"], -(r["published"] or date.min).toordinal(), r["url"])):
        sources.setdefault(r["url"], {"url": r["url"], "title": r["title"], "tier": r["tier"],
                                      "published": r["published"].isoformat() if r["published"] else None})
    news = {}
    for r in rows:
        if r["field"] == "bad_news":
            news.setdefault(r["quote"], cite(r))
    return {
        "id": project_id, "name": name, "kind": kind, "kind_label": KINDS[kind],
        "provinces": sorted({r["province"] for r in rows}),
        "status": status, "status_label": STATUSES[status] if status else "Chưa rõ trạng thái",
        "status_evidence": cite(status_row) if status_row else None,
        "milestone": milestone.isoformat() if milestone else None,
        "milestone_evidence": cite(milestone_row) if milestone_row else None,
        "history": history, "delays": delays, "other": other, "bad_news": list(news.values()),
        "points": points, "sources": list(sources.values()),
        "checked": max(r["checked"] for r in rows).isoformat(),
        "counted": not reasons, "reasons": reasons,
    }


def load(con, today: date, official: list[dict]) -> list[dict]:
    """Mọi dự án đã lưu, đã giải theo luật ở trên."""
    if not _has_tables(con):
        return []
    cursor = con.execute("SELECT * FROM project_evidence")
    columns = [c[0] for c in cursor.description]
    by_project: dict[str, list[dict]] = {}
    for values in cursor.fetchall():
        row = dict(zip(columns, values))
        by_project.setdefault(row["project_id"], []).append(row)
    points: dict[str, list[dict]] = {}
    for project_id, kind, name, lat, lon, osm in con.execute("SELECT * FROM project_points ORDER BY ALL").fetchall():
        points.setdefault(project_id, []).append({"kind": kind, "name": name, "lat": lat, "lon": lon, "osm": osm})
    ids = {p["id"] for p in official}
    out = []
    for project_id, name, kind in con.execute("SELECT project_id, name, kind FROM projects ORDER BY name").fetchall():
        if project_id in by_project:
            out.append(resolve(project_id, name, kind, by_project[project_id], points.get(project_id, []), today, ids))
    return out


def changes(before: list[dict], after: list[dict], province: str) -> list[str]:
    """Các dòng «Có gì mới» của một tỉnh sau một lượt."""
    old = {p["id"]: p for p in before if province in p["provinces"]}
    out = []
    for p in after:
        if province not in p["provinces"]:
            continue
        prev = old.get(p["id"])
        if prev is None:
            out.append(f"Dự án mới: {p['name']}.")
            continue
        if prev["status"] != p["status"]:
            out.append(f"{p['name']}: trạng thái đổi từ «{prev['status_label']}» sang «{p['status_label']}».")
        if prev["milestone"] != p["milestone"]:
            def show(value):
                return _vi_date(date.fromisoformat(value)) if value else "chưa có"
            out.append(f"{p['name']}: mốc đổi từ {show(prev['milestone'])} sang {show(p['milestone'])}.")
        seen = {n["quote"] for n in prev["bad_news"]}
        fresh = sum(n["quote"] not in seen for n in p["bad_news"])
        if fresh:
            out.append(f"{p['name']}: có {fresh} tin xấu mới.")
    return out


def as_profile_project(p: dict) -> dict:
    """Dạng của infra_official.json, để hồ sơ khu tính dự án tự động bằng đúng luật của bản kiểm tay."""
    ev, mile = p["status_evidence"], p["milestone_evidence"]
    note = f"Đã lùi mốc {p['delays']} lần. " if p["delays"] else ""
    return {
        "id": p["id"], "name": p["name"], "status": p["status"], "milestone": p["milestone"],
        "provinces": p["provinces"], "auto": True,
        "status_note": f"{p['status_label']}: «{ev['quote']}»",
        "milestone_note": f"{note}Mốc theo nguồn: «{mile['quote']}»",
        "source": {"publisher": "Nguồn chính thức, máy trích và kiểm câu trích", "title": mile["title"] or mile["url"],
                   "url": mile["url"], "published": mile["published"]},
        "checked": p["checked"],
        "coordinates_note": "Vị trí lấy từ OpenStreetMap theo tên (ODbL), là vị trí ước lượng.",
        "access_points": [{"id": pt["kind"], "name": pt["name"], "kind": pt["kind"], "lat": pt["lat"], "lon": pt["lon"]}
                          for pt in p["points"]],
        "bad_news": p["bad_news"],
    }
