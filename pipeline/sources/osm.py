"""OpenStreetMap features in Hungary, via the Overpass API (© OpenStreetMap contributors, ODbL 1.0).

Each query's answer is cached as a raw file; the snapshot date (osm3s.timestamp_osm_base) is the vintage. Overpass
servers are often at capacity, so the download tries a mirror when the main server fails.
"""

from __future__ import annotations

import json
import re
import urllib.parse

from ..core.source import Source, SourceInfo

ENDPOINTS = ["https://overpass-api.de/api/interpreter"]  # mirrors tried were stale (July 2026) or unreachable
AREA = 'area["ISO3166-1"="HU"][admin_level=2]->.hu;'
LICENSE = "ODbL 1.0 (© OpenStreetMap contributors)"


def overpass(source: Source, body: str, file: str, force=False, attempts=4):
    """Download an Overpass answer, refusing empty answers (a stale or overloaded server can answer with no
    elements): those are discarded and retried, never cached as data."""
    import time

    q = f"[out:json][timeout:300];{AREA}{body}"
    for n in range(attempts):
        for ep in ENDPOINTS:
            try:
                path = source.download(f"{ep}?{urllib.parse.urlencode({'data': q})}", file, force=force or n > 0)
            except Exception as exc:  # noqa: BLE001 - retry below
                print(f"      {ep} failed ({exc})")
                continue
            if json.loads(path.read_text("utf-8")).get("elements"):
                return path
            print(f"      {ep} answered with no elements; discarding")
            source.discard(file)
        time.sleep(30 * (n + 1))
    raise RuntimeError(f"Overpass gave no usable answer for {file}")


def load(path) -> tuple[list, str]:
    d = json.loads(path.read_text("utf-8"))
    return d["elements"], (d.get("osm3s", {}).get("timestamp_osm_base") or "")[:10]


def mw(text: str | None) -> float | None:
    """'794 MW', '65.7 MWp', '1,5 MW', '500 kW', '2 GW' → MW; 'yes' or junk → None."""
    if not text:
        return None
    m = re.match(r"\s*([\d.,]+)\s*([kKmMgG])W", text.replace(" ", " "))
    if not m:
        return None
    v = float(m[1].replace(",", "."))
    return v * {"k": 0.001, "m": 1, "g": 1000}[m[2].lower()]


def ring_area_km2(pts: list[tuple[float, float]]) -> float:
    """Area of a lon/lat ring (equal-area enough for Hungary: local equirectangular scaling)."""
    import math

    if len(pts) < 3:
        return 0.0
    lat0 = math.radians(sum(p[1] for p in pts) / len(pts))
    kx, ky = 111.32 * math.cos(lat0), 110.57
    a = 0.0
    for (x1, y1), (x2, y2) in zip(pts, pts[1:] + pts[:1]):
        a += (x1 * kx) * (y2 * ky) - (x2 * kx) * (y1 * ky)
    return abs(a) / 2


def stitch(parts: list[list[tuple[float, float]]]) -> list[list[tuple[float, float]]]:
    """Join open member ways of a multipolygon into closed rings by matching endpoints (greedy)."""
    rings, todo = [], [list(p) for p in parts if len(p) >= 2]
    while todo:
        ring = todo.pop(0)
        grown = True
        while ring[0] != ring[-1] and grown:
            grown = False
            for i, p in enumerate(todo):
                if p[0] == ring[-1]:
                    ring += p[1:]
                elif p[-1] == ring[-1]:
                    ring += p[::-1][1:]
                elif p[-1] == ring[0]:
                    ring = p + ring[1:]
                elif p[0] == ring[0]:
                    ring = p[::-1] + ring[1:]
                else:
                    continue
                todo.pop(i)
                grown = True
                break
        if ring[0] == ring[-1] and len(ring) >= 4:
            rings.append(ring[:-1])
    return rings


if __name__ == "__main__":  # self-check: two halves of a unit square stitch into one 1×1 ring
    sq = stitch([[(0, 0), (1, 0), (1, 1)], [(1, 1), (0, 1), (0, 0)]])
    assert len(sq) == 1 and len(sq[0]) == 4, sq


class OsmResources(Source):
    info = SourceInfo(
        id="osm_resources",
        title="Power plants, quarries and oil & gas wells (OpenStreetMap)",
        publisher="OpenStreetMap contributors, via the Overpass API",
        homepage="https://www.openstreetmap.org/",
        license=LICENSE,
        description="Every power plant mapped in Hungary (power=plant) with its source and, where tagged, its output "
        "capacity; mines and quarries (landuse=quarry, industrial=mine) with their outlines; and oil and gas wells "
        "(man_made=petroleum_well). Capacities are as tagged in OpenStreetMap; untagged plants are left out.",
        used_for=["Power plants", "Mines and quarries", "Oil and gas fields"],
    )
    QUERIES = {
        "plants": ('nwr["power"="plant"](area.hu);out center tags;', "plants.json"),
        "mines": ('way["landuse"="quarry"](area.hu);out geom;', "mines.json"),
        "mines_rel": ('(relation["landuse"="quarry"](area.hu);nwr["industrial"="mine"](area.hu););out geom;', "mines_rel_v2.json"),
        "wells": ('nwr["man_made"="petroleum_well"](area.hu);out center tags;', "wells.json"),
    }

    def fetch(self, force=False):
        for body, file in self.QUERIES.values():
            overpass(self, body, file, force=force)

    def process(self):
        plants, when = load(self.raw_dir / "plants.json")
        out_plants = []
        for e in plants:
            t = e.get("tags", {})
            c = e.get("center") or ({"lat": e["lat"], "lon": e["lon"]} if "lat" in e else None)
            if not c:
                continue
            out_plants.append({"osm": f"{e['type'][0]}{e['id']}", "name": t.get("name") or t.get("name:hu"),
                               "source": t.get("plant:source"), "mw": mw(t.get("plant:output:electricity")),
                               "operator": t.get("operator"), "start": t.get("start_date"),
                               "lon": round(c["lon"], 5), "lat": round(c["lat"], 5)})
        mines = load(self.raw_dir / "mines.json")[0] + load(self.raw_dir / "mines_rel_v2.json")[0]
        out_mines = []
        for e in mines:
            t = e.get("tags", {})
            if e["type"] == "way" and e.get("geometry"):
                ring = [(p["lon"], p["lat"]) for p in e["geometry"]]
                area = ring_area_km2(ring)
            elif e["type"] == "relation":
                rings = stitch([[(p["lon"], p["lat"]) for p in m.get("geometry", [])]
                                for m in e.get("members", []) if m.get("role") == "outer"])
                area = sum(ring_area_km2(r) for r in rings)
                ring = [p for r in rings for p in r]
            else:
                continue
            if not ring:
                continue
            out_mines.append({"osm": f"{e['type'][0]}{e['id']}", "name": t.get("name"), "resource": t.get("resource"),
                              "operator": t.get("operator"), "area_km2": round(area, 3),
                              "lon": round(sum(p[0] for p in ring) / len(ring), 5), "lat": round(sum(p[1] for p in ring) / len(ring), 5)})
        wells, _ = load(self.raw_dir / "wells.json")
        out_wells = [[round((e.get("center") or e)["lon"], 4), round((e.get("center") or e)["lat"], 4)]
                     for e in wells if (e.get("center") or "lat" in e)]
        print(f"    {len(out_plants)} plants, {len(out_mines)} mines/quarries, {len(out_wells)} wells (OSM {when})")
        return {"vintage": f"OpenStreetMap, {when}", "_files": [f for _, f in self.QUERIES.values()],
                "snapshot": when, "plants": out_plants, "mines": out_mines, "wells": out_wells}
