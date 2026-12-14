"""Nạp dữ liệu vị trí: OpenStreetMap (Geofabrik), tệp dự án hạ tầng làm tay, WorldPop."""
from __future__ import annotations

import csv
from pathlib import Path

import requests

from .config import CACHE_DIR, INFRA_CSV, USER_AGENT

OSM_URL = "https://download.geofabrik.de/asia/vietnam-latest.osm.pbf"
WORLDPOP_URL = ("https://data.worldpop.org/GIS/Population/Global_2000_2020_1km/2020/VNM/"
                "vnm_ppp_2020_1km_Aggregated.tif")

# Thẻ OSM → (loại, trạng thái). Đường/ga đang xây là "hạ tầng mới"; còn lại là nơi tạo nhu cầu thuê.
OSM_TAGS = [
    (("landuse", "industrial"), "industrial", "existing"),
    (("amenity", "university"), "university", "existing"),
    (("amenity", "college"), "university", "existing"),
    (("amenity", "hospital"), "hospital", "existing"),
    (("railway", "station"), "station", "existing"),
    (("railway", "construction"), "rail_construction", "construction"),
    (("highway", "construction"), "road_construction", "construction"),
]
MAJOR_ROAD = {"motorway", "trunk", "primary"}


def download(url: str, dest: Path, refresh: bool = False) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    if dest.exists() and not refresh:
        return dest
    tmp = dest.with_suffix(dest.suffix + ".part")
    with requests.get(url, stream=True, headers={"User-Agent": USER_AGENT}, timeout=60) as r:
        r.raise_for_status()
        with open(tmp, "wb") as f:
            for chunk in r.iter_content(1 << 20):
                f.write(chunk)
    tmp.rename(dest)
    return dest


def load_manual_infra(path: Path = INFRA_CSV) -> list[tuple]:
    rows = []
    with open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            rows.append((r["kind"], r["name"], float(r["lat"]), float(r["lon"]),
                         "planned", int(r["year_done"]), "manual"))
    return rows


def extract_osm(pbf: Path) -> list[tuple]:
    import osmium

    wanted = {pair: (kind, status) for pair, kind, status in OSM_TAGS}
    flt = osmium.filter.TagFilter(*wanted.keys())
    out = []
    for o in osmium.FileProcessor(str(pbf)).with_locations().with_filter(flt):
        kind = status = None
        for pair, (k, st) in wanted.items():
            if o.tags.get(pair[0]) == pair[1]:
                kind, status = k, st
                break
        if kind is None:
            continue
        if kind == "road_construction" and o.tags.get("construction") not in MAJOR_ROAD:
            continue
        if o.is_node():
            pts = [(o.location.lat, o.location.lon)] if o.location.valid() else []
        elif o.is_way():
            pts = [(n.lat, n.lon) for n in o.nodes if n.location.valid()]
            if kind.endswith("_construction") and len(pts) > 5:
                step = max(1, len(pts) // 5)
                pts = pts[::step]
            elif pts:
                pts = [(sum(p[0] for p in pts) / len(pts), sum(p[1] for p in pts) / len(pts))]
        else:
            continue
        name = o.tags.get("name", "")
        for lat, lon in pts:
            out.append((kind, name, lat, lon, status, None, "osm"))
    return out


def read_population(tif: Path, min_pop: float = 1.0) -> list[tuple]:
    import numpy as np
    import rasterio

    with rasterio.open(tif) as ds:
        arr = ds.read(1, masked=True)
        rows, cols = np.nonzero((arr.filled(0) >= min_pop))
        xs, ys = rasterio.transform.xy(ds.transform, rows, cols)
        return list(zip(map(float, ys), map(float, xs), map(float, arr[rows, cols])))


def update_geo(con, refresh: bool = False, log=print) -> None:
    log("Nạp tệp dự án hạ tầng làm tay ...")
    manual = load_manual_infra()
    log(f"Tải/đọc OpenStreetMap Việt Nam (Geofabrik) ... ({OSM_URL})")
    osm = extract_osm(download(OSM_URL, CACHE_DIR / "vietnam-latest.osm.pbf", refresh))
    log("Tải/đọc mật độ dân WorldPop ...")
    pop = read_population(download(WORLDPOP_URL, CACHE_DIR / "vnm_ppp_2020_1km.tif", refresh))
    con.execute("DELETE FROM poi")
    con.executemany("INSERT INTO poi VALUES (?,?,?,?,?,?,?)", manual + osm)
    con.execute("DELETE FROM population")
    con.executemany("INSERT INTO population VALUES (?,?,?)", pop)
    log(f"poi: {len(manual)} làm tay + {len(osm)} OSM; ô dân số: {len(pop)}")
