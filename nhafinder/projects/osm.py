"""Toạ độ ga và nút giao từ bản OpenStreetMap Việt Nam trên máy. Không nguồn nào khác được cấp toạ độ."""
from __future__ import annotations

import json
import os
import re
import tempfile
import unicodedata
from pathlib import Path

from ..view import haversine_km
from .provinces import centres

# Ga hay nút giao xa mọi tỉnh lỵ cũ của tỉnh hơn mức này được coi là trùng tên ở nơi khác.
PROVINCE_REACH_KM = 120
# Các đối tượng OSM cùng tên cách nhau quá mức này là hai nơi khác nhau, nên không chọn nơi nào.
SAME_PLACE_KM = 1.5

_PREFIX = {
    "station": re.compile(r"^((nhà )?ga( tàu điện| metro| ngầm| trên cao| đường sắt)?|trạm)\s+"),
    "interchange": re.compile(r"^(nút giao( thông)?( liên thông| khác mức)?|ic)\s+"),
}


def point_name(kind: str, name: str) -> str:
    text = " ".join(unicodedata.normalize("NFC", name).lower().split())
    return _PREFIX[kind].sub("", text).strip(" .,-–")


def _point_kind(tags) -> str | None:
    railway = tags.get("railway")
    if railway in ("station", "halt"):
        return "station"
    if "station" in (tags.get("construction:railway"), tags.get("proposed:railway")):
        return "station"
    if railway in ("construction", "proposed") and "station" in (tags.get("construction"), tags.get("proposed")):
        return "station"
    if tags.get("public_transport") == "station" and "yes" in (tags.get("train"), tags.get("subway"), tags.get("light_rail")):
        return "station"
    if tags.get("highway") == "motorway_junction":
        return "interchange"
    if (tags.get("highway") or tags.get("junction")) and \
            unicodedata.normalize("NFC", tags.get("name") or "").lower().startswith("nút giao"):
        return "interchange"
    return None


def extract(pbf: Path) -> list[dict]:
    import osmium

    out = []
    keys = osmium.filter.KeyFilter("railway", "highway", "junction", "public_transport",
                                   "construction:railway", "proposed:railway")
    processor = osmium.FileProcessor(str(pbf)).with_locations() \
        .with_filter(osmium.filter.KeyFilter("name")).with_filter(keys)
    for o in processor:
        kind = _point_kind(o.tags)
        if kind is None:
            continue
        if o.is_node():
            pts = [(o.location.lat, o.location.lon)] if o.location.valid() else []
            ref = f"node/{o.id}"
        elif o.is_way():
            pts = [(n.lat, n.lon) for n in o.nodes if n.location.valid()]
            ref = f"way/{o.id}"
        else:
            continue
        if not pts:
            continue
        lat, lon = sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts)
        names = {point_name(kind, n) for n in (o.tags.get("name"), o.tags.get("name:vi")) if n}
        out.append({"kind": kind, "names": sorted(n for n in names if len(n) >= 3),
                    "lat": round(lat, 6), "lon": round(lon, 6), "osm": f"https://www.openstreetmap.org/{ref}"})
    return out


def load(cache_dir: Path, log=print) -> list[dict]:
    """Ga và nút giao trong bản OSM đã tải; tải bản đồ lần đầu nếu máy chưa có."""
    from ..geo import OSM_URL, download

    pbf = cache_dir / "vietnam-latest.osm.pbf"
    if not pbf.exists():
        log("Tải bản đồ OpenStreetMap Việt Nam (chỉ lần đầu, vài trăm MB) ...")
        download(OSM_URL, pbf)
    stat = pbf.stat()
    stamp = [stat.st_size, int(stat.st_mtime)]
    index = cache_dir / "osm_access_points.json"
    if index.exists():
        saved = json.loads(index.read_text(encoding="utf-8"))
        if saved.get("pbf") == stamp:
            return saved["points"]
    log("Đọc ga và nút giao từ bản đồ OpenStreetMap ...")
    points = extract(pbf)
    fd, name = tempfile.mkstemp(dir=cache_dir, suffix=".part")
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump({"pbf": stamp, "points": points}, f, ensure_ascii=False)
    os.replace(name, index)
    return points


def locate(kind: str, name: str, province: str, points: list[dict]) -> dict | None:
    """Điểm OSM duy nhất mang tên này trong tầm của tỉnh, hoặc None khi không có hay không rõ là điểm nào."""
    wanted = point_name(kind, name)
    if len(wanted) < 3:
        return None
    near = [p for p in points if p["kind"] == kind and wanted in p["names"]
            and min(haversine_km(lat, lon, p["lat"], p["lon"]) for lat, lon in centres(province)) <= PROVINCE_REACH_KM]
    if not near:
        return None
    first = min(near, key=lambda p: p["osm"])
    if any(haversine_km(first["lat"], first["lon"], p["lat"], p["lon"]) > SAME_PLACE_KM for p in near):
        return None
    return {"lat": first["lat"], "lon": first["lon"], "osm": first["osm"]}
