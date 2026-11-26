"""Tile improvements: infrastructure.json – motorways and main rail lines as hex links, river ports and airports as sites.

Roads and rail come from OpenStreetMap; port tonnage from KSH STADAT 24.1.1.11 (the three ports KSH lists by name);
airport passengers and cargo from Eurostat (published only for Budapest and Debrecen).
"""

from __future__ import annotations

import json
import math
import re
from pathlib import Path

from ..core.geo import MAP_SCALE, MapProjection
from ..core.hexgrid import HexGrid
from ..core.store import load_interim, write_web
from ..sources.transport import AIRPORTS
from .cities import ring_search

REQUIRES = ["_world", "osm_transport", "eurostat_avia", "ksh_ports", "wikidata_coords", "hu_boundaries"]
PRODUCES = ["infrastructure.json"]

STEP = 2.0  # map units between line samples (a hex radius is 25)
CLIP = 0.3  # a cell the line crosses for less than this share of a hex radius, between two neighbours, is a corner clip
FOREIGN = -2
BAJA = "03522"  # KSH code of Baja: KSH's Baja port has no mapped port area in OSM, so it stands at the town's point

ROAD_CLASSES = [{"id": "motorway", "name": "Motorway"}, {"id": "expressway", "name": "Expressway"}]
RAIL_TIERS = [{"id": "electrified", "name": "Main line (electrified)"},
              {"id": "diesel", "name": "Main line (not electrified)"}]
RULES = {
    "roads": "Every OpenStreetMap way with an M number (ref M0–M86): highway=motorway is a motorway, highway=trunk "
             "an expressway (autóút). Each line is sampled densely and drawn as links between neighbouring hexes; a "
             "hex the line only clips at a corner is skipped. Where several M numbers share a link the lowest wins.",
    "rail": "Every OpenStreetMap railway with usage=main (MÁV main lines, numbered by line). Electrified = tagged "
            "electrified=contact_line (or another electrified value); not electrified = tagged electrified=no. "
            "Ways without the tag are left out.",
    "ports": "The three national public ports KSH reports one by one (STADAT 24.1.1.11): Baja, Csepel and "
             "Győr-Gönyű, with cargo loaded and unloaded in tonnes. Csepel and Győr-Gönyű stand at the centre of "
             "their OpenStreetMap port area; Baja has no mapped port area and stands at the town's Wikidata point. "
             "KSH publishes every other inland port only as one total.",
    "airports": "Budapest and Debrecen, the two Hungarian airports Eurostat reports passengers (arriving and "
                "departing) and freight and mail (tonnes) for, plus five regional civil airports picked by hand "
                "(Hévíz–Balaton, Győr-Pér, Pécs-Pogány, Szeged, Nyíregyháza) that have no published passenger "
                "figure. Military airfields and small airstrips are left out. Placed at the OpenStreetMap aerodrome.",
    "length": "Length of the M-road ways inside Hungary as mapped in OpenStreetMap; a dual carriageway (two one-way "
              "ways) is counted once, as half the length of its two ways.",
}


def m_number(ref: str) -> int:
    m = re.match(r"M(\d+)", ref.strip())
    return int(m[1]) if m else 999


def rasterise(grid: HexGrid, pts: list[tuple[float, float]]) -> list[int]:
    """Cells a polyline (map units) runs through, in order, without corner clips; consecutive cells are neighbours."""
    runs: list[list] = []  # [cell, samples]
    for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
        n = max(1, math.ceil(math.hypot(x1 - x0, y1 - y0) / STEP))
        for k in range(n):
            c = grid.cell_at(x0 + (x1 - x0) * k / n, y0 + (y1 - y0) * k / n)
            if runs and runs[-1][0] == c:
                runs[-1][1] += 1
            else:
                runs.append([c, 1])
    if pts:
        c = grid.cell_at(*pts[-1])
        if not runs or runs[-1][0] != c:
            runs.append([c, 1])
    nb = lambda a, b: a >= 0 and b >= 0 and b in grid.neighbours(a)  # noqa: E731
    keep = [r for i, r in enumerate(runs)
            if not (0 < i < len(runs) - 1 and r[1] * STEP < CLIP * grid.radius and nb(runs[i - 1][0], runs[i + 1][0]))]
    out: list[int] = []
    for c, _n in keep:
        if c < 0:
            out.append(-1)
            continue
        if out and out[-1] >= 0 and out[-1] != c and not nb(out[-1], c):
            out.extend(walk(grid, out[-1], c))
        if not out or out[-1] != c:
            out.append(c)
    return out


def walk(grid: HexGrid, a: int, b: int) -> list[int]:
    """Cells strictly between a and b on a straight line between their centres (a hex line walk)."""
    (ax, ay), (bx, by) = grid.center(*grid.col_row(a)), grid.center(*grid.col_row(b))
    n = max(2, math.ceil(math.hypot(bx - ax, by - ay) / (grid.radius / 4)))
    out = []
    for k in range(1, n):
        c = grid.cell_at(ax + (bx - ax) * k / n, ay + (by - ay) * k / n)
        if c not in (a, b) and (not out or out[-1] != c):
            out.append(c)
    return out


def links_of(grid, owner, cells):
    for a, b in zip(cells, cells[1:]):
        if a < 0 or b < 0 or a == b or b not in grid.neighbours(a):
            continue
        if owner[a] == FOREIGN or owner[b] == FOREIGN or (owner[a] < 0 and owner[b] < 0):
            continue
        yield (a, b) if a < b else (b, a)


def site_cell(grid, owner, x, y):
    """The Hungarian land cell at a point, else the nearest one within 2 hexes (None if there is none)."""
    best = None
    for _ring, c in ring_search(grid, max(grid.cell_at(x, y), 0), 2):
        if owner[c] < 0:
            continue
        cx, cy = grid.center(*grid.col_row(c))
        d = math.hypot(cx - x, cy - y)
        if best is None or d < best[0]:
            best = (d, c)
        if _ring == 0:
            return c
    return best[1] if best else None


def build() -> None:
    world = load_interim("_world")
    grid = HexGrid(**world["grid"])
    proj = MapProjection(**world["projection"])
    owner = world["owner"]
    osm = load_interim("osm_transport")
    abbr_of = {s["fips"]: s["abbr"] for s in load_interim("hu_boundaries")["states"]}
    state_abbr = [abbr_of[f] for f in world["states"]]

    def where(x, y):
        cell = site_cell(grid, owner, x, y)
        if cell is None:
            return {"cell": None, "state": None}
        return {"cell": cell, "state": state_abbr[owner[cell]]}  # the county of the hex the site stands on

    # --- roads and rail ------------------------------------------------------------------------------------------
    roads: dict[tuple, list] = {}  # (a, b) → [class, name]
    km = [0.0, 0.0]
    for w in osm["roads"]:
        cls = 0 if w["highway"] == "motorway" else 1
        pts = [proj(*p) for p in w["geom"]]
        refs = [r for r in (w["ref"] or "").split(";") if r.strip().startswith("M")]
        name = min(refs, key=m_number).strip() if refs else None
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):
            c = grid.cell_at((x0 + x1) / 2, (y0 + y1) / 2)
            if c >= 0 and owner[c] != FOREIGN:
                km[cls] += math.hypot(x1 - x0, y1 - y0) / MAP_SCALE * (0.5 if w["oneway"] else 1)
        for key in links_of(grid, owner, rasterise(grid, pts)):
            old = roads.get(key)
            if old is None or (cls, m_number(name or "M999")) < (old[0], m_number(old[1] or "M999")):
                roads[key] = [cls, name]
    rail: dict[tuple, int] = {}
    untagged = 0
    for w in osm["rail"]:
        if w["electrified"] is None:
            untagged += 1
            continue
        tier = 1 if w["electrified"] == "no" else 0
        for key in links_of(grid, owner, rasterise(grid, [proj(*p) for p in w["geom"]])):
            rail[key] = min(tier, rail.get(key, tier))

    # --- ports ---------------------------------------------------------------------------------------------------
    kp = load_interim("ksh_ports")
    year = str(kp["year"])
    pts = load_interim("wikidata_coords")["points"]
    ports = []
    for pid, name in kp["names"].items():
        row = kp["ports"].get(pid, {}).get(year)
        if not row:
            continue
        rel = kp["osm"].get(pid)
        area = osm["ports"].get(str(rel)) if rel else None
        lonlat = area["lonlat"] if area else pts[BAJA]
        x, y = proj(*lonlat)
        ports.append({"id": pid, "name": name, "type": "inland", "rank": None,
                      "tonnes": row.get("total"), "loaded": row.get("loaded"), "unloaded": row.get("unloaded"),
                      "year": kp["year"], "placed": "OpenStreetMap port area" if area else "town point (Wikidata)",
                      "osm": area["osm"] if area else None, "x": round(x, 1), "y": round(y, 1), **where(x, y)})
    ports.sort(key=lambda p: -(p["tonnes"] or 0))
    for k, p in enumerate(ports, 1):
        p["rank"] = k
    nat = kp["ports"].get("total", {}).get(year, {})
    other = kp["ports"].get("other", {}).get(year, {})

    # --- airports ------------------------------------------------------------------------------------------------
    eu = load_interim("eurostat_avia")["airports"]
    eu_year = max(int(y) for a in eu.values() for y in a.get("pax", {}))
    airports = []
    for icao, name in AIRPORTS.items():
        site = osm["airports"].get(icao)
        if not site:
            print(f"    ! {icao} is not in the OSM snapshot; left out")
            continue
        x, y = proj(*site["lonlat"])
        pax, cargo = eu.get(icao, {}).get("pax", {}), eu.get(icao, {}).get("cargo", {})
        airports.append({"id": icao, "name": name, "osm": site["osm"],
                         "passengers": pax.get(str(eu_year)), "passengers_prev": pax.get(str(eu_year - 1)),
                         "cargo_t": cargo.get(str(eu_year)), "year": eu_year if pax or cargo else None,
                         "x": round(x, 1), "y": round(y, 1), **where(x, y)})
    airports.sort(key=lambda a: (a["passengers"] is None, -(a["passengers"] or 0), a["name"]))

    snap = osm["snapshot"]
    write_web("infrastructure.json", {
        "version": 1,
        "vintage": {"roads": f"OpenStreetMap, {snap}", "rail": f"OpenStreetMap, {snap}",
                    "ports": f"KSH STADAT 24.1.1.11, {kp['year']}", "airports": f"Eurostat, {eu_year}"},
        "sources": ["osm_transport", "ksh_ports", "eurostat_avia", "wikidata_coords"],
        "rules": RULES,
        "road_classes": ROAD_CLASSES,
        "rail_tiers": RAIL_TIERS,
        "roads": [[a, b, c, n] for (a, b), (c, n) in sorted(roads.items())],
        "rail": [[a, b, t] for (a, b), t in sorted(rail.items())],
        "length_km": {"motorway": round(km[0]), "expressway": round(km[1]), "as_of": snap},
        "ports": ports,
        "ports_national": {"tonnes": nat.get("total"), "other_tonnes": other.get("total"), "year": kp["year"]},
        "airports": airports,
    })
    print(f"    {len(roads)} road links ({sum(1 for v in roads.values() if v[0] == 0)} motorway), {len(rail)} rail links "
          f"({sum(1 for t in rail.values() if t == 0)} electrified); M-roads {km[0]:.0f} + {km[1]:.0f} km; "
          f"{len(ports)} ports, {len(airports)} airports; {untagged} rail ways without an electrified tag left out")


# --- check ------------------------------------------------------------------------------------------------------------


def check(web_dir: Path) -> list[tuple[str, str]]:
    path = Path(web_dir) / "infrastructure.json"
    if not path.exists():
        return [("NOTE", "infrastructure.json not built")]
    d = json.loads(path.read_text("utf-8"))
    w = json.loads((Path(web_dir) / "world.json").read_text("utf-8"))
    grid = HexGrid(**w["grid"])
    owner = w["owner"]
    out = []
    for k in ("version", "vintage", "sources", "rules", "road_classes", "rail_tiers", "roads", "rail", "ports", "airports"):
        if k not in d:
            out.append(("FAIL", f"infrastructure.json lacks '{k}'"))
    if any(lv == "FAIL" for lv, _ in out):
        return out
    for key, n_cls in (("roads", len(d["road_classes"])), ("rail", len(d["rail_tiers"]))):
        seen, bad = set(), 0
        for link in d[key]:
            a, b, c = link[0], link[1], link[2]
            ok = (isinstance(a, int) and isinstance(b, int) and 0 <= a < b < grid.size and b in grid.neighbours(a)
                  and 0 <= c < n_cls and (a, b) not in seen and owner[a] != FOREIGN and owner[b] != FOREIGN
                  and (owner[a] >= 0 or owner[b] >= 0))
            bad += not ok
            seen.add((a, b))
        out.append(("FAIL" if bad else "PASS", f"{key}: {len(d[key])} links" + (f", {bad} invalid" if bad else ", all neighbours, unique")))
    for key, val in (("ports", "tonnes"), ("airports", "passengers")):
        bad = [s.get("id") for s in d[key] if not (s.get("cell") is None or (0 <= s["cell"] < grid.size and owner[s["cell"]] >= 0))]
        neg = [s.get("id") for s in d[key] if s.get(val) is not None and s[val] < 0]
        if bad or neg:
            out.append(("FAIL", f"{key}: bad cell {bad} or negative {val} {neg}"))
        have = sum(1 for s in d[key] if s.get(val) is not None)
        out.append(("PASS", f"{key}: {len(d[key])} sites, {have} with {val}"))
    return out
