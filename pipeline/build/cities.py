"""Cities (every town of Hungary), counties and the nation: cities.json, states.json, nation.json.

A city is a settlement with town status or higher (Budapest, the cities with county rights, the towns). It keeps
its true position (x, y) from Wikidata and gets one land cell for its banner: the cell under it, or the nearest free
land cell in its county when a bigger city already took that one. Its footprint is the hexes whose majority of the
7 settlement samples fall in the city (Budapest: any of its districts).
"""

from __future__ import annotations

import math
from collections import Counter

from ..core.geo import MapProjection
from ..core.hexgrid import HexGrid
from ..core.store import load_interim, write_web
from .hu_economy import INDUSTRIES, NUTS3, YIELDS, load_economy, panel, sum_rows

REQUIRES = ["_world", "ksh_hnt", "wikidata_coords", "ksh_census", "ksh_timea", "ksh_gdp"]
PRODUCES = ["cities.json", "nation.json", "states.json"]

CAPITAL = "13578"
FOOTPRINT_MAJORITY = 4  # of a cell's 7 settlement samples
CITY_STATUSES = ("főváros", "megyeszékhely, megyei jogú város", "megyei jogú város", "város")


def ring_search(grid: HexGrid, start: int, max_rings: int):
    seen, frontier = {start}, [start]
    yield 0, start
    for ring in range(1, max_rings + 1):
        nxt = []
        for c in frontier:
            for n in grid.neighbours(c):
                if n not in seen:
                    seen.add(n)
                    nxt.append(n)
                    yield ring, n
        frontier = nxt


def banner_cell(grid, owner, taken, cell, x, y, state, max_rings=6):
    """Nearest untaken land cell, preferring the city's own county; the plain nearest land cell if all are taken."""
    best = fallback = None
    for _ring, c in ring_search(grid, max(cell, 0), max_rings):
        if owner[c] < 0:
            continue
        cx, cy = grid.center(*grid.col_row(c))
        score = (owner[c] != state, math.hypot(cx - x, cy - y))
        if fallback is None or score < fallback[0]:
            fallback = (score, c)
        if c not in taken and (best is None or score < best[0]):
            best = (score, c)
    return (best or fallback or (None, -1))[1]


def add_ranks(rows: list[dict], keys: dict) -> None:
    """rows[i]["ranks"][k] = 1-based rank by keys[k](row), descending; null where the value is null."""
    for k, get in keys.items():
        have = sorted((r for r in rows if get(r) is not None), key=lambda r: (-get(r), -(r["population"] or 0)))
        for r in rows:
            r.setdefault("ranks", {})[k] = None
        for n, r in enumerate(have, 1):
            r["ranks"][k] = n


def build() -> None:
    world = load_interim("_world")
    grid = HexGrid(**world["grid"])
    proj = MapProjection(**world["projection"])
    owner = world["owner"]
    eco = load_economy()
    rows = eco["settlements"]
    pts = load_interim("wikidata_coords")["points"]
    gdp = load_interim("ksh_gdp")
    state_fips = world["states"]  # index → fips
    state_idx = {f: k for k, f in enumerate(state_fips)}
    county_code = world["counties"]  # world county index → settlement (or district) code

    # settlement code of each world county index (districts → Budapest)
    to_city = [CAPITAL if rows.get(c) is None else c for c in county_code]

    # footprints: cells whose 7 samples mostly fall in one settlement
    foot: dict[str, set] = {}
    for cell, smp in enumerate(world["county_samples"]):
        if not smp or owner[cell] < 0:
            continue
        top, n = Counter(to_city[k] for k in smp if k >= 0).most_common(1)[0] if any(k >= 0 for k in smp) else (None, 0)
        if n >= FOOTPRINT_MAJORITY:
            foot.setdefault(top, set()).add(cell)

    abbr = {s["fips"]: s["abbr"] for s in load_interim("hu_boundaries")["states"]}
    cities = []
    for code, r in rows.items():
        if r["status"] not in CITY_STATUSES:
            continue
        x, y = proj(*pts[code])
        cities.append({
            "id": code,
            "name": r["name"],
            "full": f"{r['name']} ({r['status']})",
            "states": [abbr[r["fips"]]],
            "metro": r["type"] in ("FV", "MJV"),
            "capital": code == CAPITAL,
            "x": round(x, 1), "y": round(y, 1),
            "cell": grid.cell_at(x, y),
            **panel(r),
            "gdp": None, "gdp_year": None,
            "counties": sorted(r["members"]),
            "_fips": r["fips"],
        })
    cities.sort(key=lambda c: -(c["population"] or 0))

    taken: set = set()
    for c in cities:
        c["cell"] = banner_cell(grid, owner, taken, c["cell"], c["x"], c["y"], state_idx[c.pop("_fips")])
        taken.add(c["cell"])
        c["footprint"] = sorted(foot.get(c["id"], set()) | {c["cell"]})

    def per_capita(c, k):
        v = c["yields"].get(k)
        return v / c["population"] if v is not None and c["population"] else None

    add_ranks(cities, {"population": lambda c: c["population"], "gdp": lambda c: None, "gdp_per_capita": lambda c: None,
                       "growth": lambda c: c["growth"], **{y["key"]: (lambda k: lambda c: c["yields"][k])(y["key"])
                                                           for y in YIELDS}})
    for c in cities:
        p = c["population"] or 1
        c["peers"] = [o["id"] for o in sorted((o for o in cities if o is not c and o["population"]),
                                              key=lambda o: abs(math.log(o["population"] / p)))[:5]]
    write_web("cities.json", cities)

    # --- counties (states.json) ----------------------------------------------------------------
    names = {s["fips"]: s["name"] for s in load_interim("hu_boundaries")["states"]}
    pct = world["pct"]
    states = []
    for k, fips in enumerate(state_fips):
        tot = sum_rows([r for r in rows.values() if r["fips"] == fips], eco["industry"].get(f"{NUTS3[fips]}|HU"))
        cells = [i for i, o in enumerate(owner) if o == k]
        land_cells = [i for i in cells if world["cover"][i] > 0]
        xs = [grid.center(*grid.col_row(i)) for i in cells]
        g = gdp["gdp_huf"].get("Budapest" if fips == "01" else names[fips])
        states.append({
            "fips": fips, "abbr": abbr[fips], "name": names[fips],
            **panel(tot),
            "gdp": g, "gdp_year": gdp["year"],
            "label": None if not xs else {
                "x": round(sum(p[0] for p in xs) / len(xs), 1), "y": round(sum(p[1] for p in xs) / len(xs), 1),
                "angle": 0, "size": round(max(14.0, min(110.0, 0.55 * math.sqrt(len(xs)) * grid.radius)), 1),
            },
            "land": None if not land_cells else {key: round(sum(pct[key][i] for i in land_cells) / len(land_cells) / 100, 3)
                                                 for key in pct},
            "energy": None,
        })
    add_ranks(states, {y["key"]: (lambda k: lambda s: s["yields"][k])(y["key"]) for y in YIELDS})
    write_web("states.json", states)

    # --- nation ----------------------------------------------------------------------------------
    nat = panel(sum_rows(list(rows.values()), eco["industry"].get("HU|HU")))
    nat["gdp"] = gdp["gdp_huf"].get("Ország összesen")
    nat["gdp_year"] = gdp["year"]
    write_web("nation.json", {
        "vintage": "Census 2022 · Helységnévtár 2026 · KSH TIMEA 2024",
        "year": 2022,
        "gdp_vintage": f"KSH STADAT 21.1.2.1, {gdp['year']}",
        "nation": nat,
        "yields": [{k: v for k, v in y.items() if k != "industries"} | {"industries": y["industries"]} for y in YIELDS],
        "industries": {k: label for k, (_s, label) in INDUSTRIES.items()},
        "gdp_industries": {},
    })
    print(f"    {len(cities)} cities ({sum(c['metro'] for c in cities)} with county rights), {len(states)} counties; "
          f"{sum(1 for c in cities if len(c['footprint']) > 1)} with a multi-hex footprint")
