"""Resources (resources.json): power plants, mines and quarries, and oil & gas wells, from OpenStreetMap.

Only what OSM maps is shown, with the size OSM records: a plant's tagged capacity (plants without a tagged capacity
are left out, never estimated), a quarry's mapped outline area, the number of mapped wells per hex. Each type's
threshold is in its description.
"""

from __future__ import annotations

import json
import math
from collections import Counter

from ..core.geo import MapProjection
from ..core.hexgrid import HexGrid
from ..core.paths import WEB_DATA
from ..core.store import load_interim, write_web

REQUIRES = ["_world", "osm_resources", "ksh_hnt", "cities.json"]
PRODUCES = ["resources.json"]

OSM = "Capacity as tagged in OpenStreetMap (plant:output:electricity); plants without a tagged capacity are not shown."
# id, name, category, icon, emoji, colour, unit, threshold, description
TYPES = [
    ("nuclear", "Nuclear plant", "energy", "r-nuclear", "☢️", "#e8d44d", "MW", 0, f"Nuclear power plants. {OSM} Paks II is under construction and not shown."),
    ("coal_plant", "Lignite power plant", "energy", "r-coal_plant", "🏭", "#5a5a5a", "MW", 0, f"Plants burning coal or lignite. {OSM}"),
    ("gas_plant", "Gas power plant", "energy", "r-gas_plant", "⚡", "#f08a24", "MW", 50, f"Gas-fired plants of 50 MW or more. {OSM}"),
    ("oil_plant", "Oil-fired plant", "energy", "r-oil", "🛢️", "#7a5a3a", "MW", 0, f"Oil-fired (reserve) plants. {OSM}"),
    ("hydro", "Hydroelectric plant", "energy", "r-hydro", "💧", "#3fa7d6", "MW", 1, f"Hydro plants of 1 MW or more. {OSM}"),
    ("biomass", "Biomass plant", "energy", "r-geothermal", "🌳", "#7a9a3a", "MW", 20, f"Biomass and waste-to-energy plants of 20 MW or more. {OSM}"),
    ("wind", "Wind farm", "energy", "r-wind", "🌬️", "#9fd8cb", "MW", 10, f"Wind farms of 10 MW or more. {OSM}"),
    ("solar", "Solar farm", "energy", "r-solar", "☀️", "#ffc93c", "MW", 20, f"Solar farms of 20 MW or more. {OSM} Many solar parks carry no capacity tag, so this is far from all of Hungary's solar power."),
    ("battery", "Battery storage", "energy", "r-battery", "🔋", "#7bc96f", "MW", 5, f"Battery storage of 5 MW or more. {OSM}"),
    ("geothermal", "Geothermal plant", "energy", "r-geothermal", "♨️", "#d9534f", "MW", 0, f"Geothermal power plants. {OSM}"),
    ("coal_mine", "Lignite mine", "mineral", "r-coal_mine", "⛏️", "#4a4038", "km²", 0.5, "Coal and lignite mines (resource=lignite/coal) with a mapped outline of 0.5 km² or more; value = the outline's area."),
    ("quarry", "Quarry", "mineral", "r-lead_zinc", "🪨", "#9a8a7a", "km²", 1.0, "Other mines and quarries (stone, sand, gravel, clay…) whose mapped outline covers 1 km² or more; value = the outline's area."),
    ("oil", "Oil & gas field", "energy", "r-oil", "🛢️", "#3a2f2a", "wells", 15, "Groups of neighbouring hexes with 3+ mapped oil or gas wells each (OpenStreetMap man_made=petroleum_well), kept at 15+ wells; value = the number of mapped wells. Many wells are not mapped."),
]
NOT_ADDITIVE = set()


def kind_of(src: str | None) -> str | None:
    s = (src or "").lower()
    parts = set(s.replace(",", ";").split(";"))
    if "nuclear" in parts:
        return "nuclear"
    if parts & {"coal", "lignite"}:
        return "coal_plant"
    if "gas" in parts:
        return "gas_plant"
    if "oil" in parts:
        return "oil_plant"
    if "hydro" in parts:
        return "hydro"
    if parts & {"biomass", "waste", "biogas"}:
        return "biomass"
    for k in ("wind", "solar", "battery", "geothermal"):
        if k in parts:
            return k
    return None


def build() -> None:
    world = load_interim("_world")
    grid = HexGrid(**world["grid"])
    proj = MapProjection(**world["projection"])
    owner, county = world["owner"], world["county"]
    osm = load_interim("osm_resources")
    states = load_interim("hu_boundaries")["states"]
    abbr = [next(s["abbr"] for s in states if s["fips"] == f) for f in world["states"]]
    names = {s["code"]: s["name"] for s in load_interim("ksh_hnt")["settlements"]}
    codes = world["counties"]
    city_ids = {c["id"] for c in json.loads((WEB_DATA / "cities.json").read_text("utf-8"))}
    thr = {t[0]: t[7] for t in TYPES}

    def land_cell(x, y):
        c = grid.cell_at(x, y)
        if c >= 0 and owner[c] >= 0:
            return c
        best = None
        for i in range(grid.size):
            if owner[i] < 0:
                continue
            cx, cy = grid.center(*grid.col_row(i))
            d = math.hypot(cx - x, cy - y)
            if d <= 2.2 * grid.radius * 2 and (best is None or d < best[0]):
                best = (d, i)
        return best[1] if best else -1

    def place(lon, lat):
        x, y = proj(lon, lat)
        c = land_cell(x, y)
        if c < 0:
            return None
        code = codes[county[c]] if county[c] >= 0 else None
        town = "13578" if code and code not in city_ids and names.get(code, "").startswith("Budapest") else (code if code in city_ids else None)
        return {"x": round(x, 1), "y": round(y, 1), "cell": c, "state": abbr[owner[c]], "cbsa": town,
                "settlement": names.get(code) if code else None}

    items = []
    for p in osm["plants"]:
        k = kind_of(p["source"])
        if not k or p["mw"] is None or p["mw"] < thr[k] or (thr[k] == 0 and p["mw"] <= 0):
            continue
        pl = place(p["lon"], p["lat"])
        if not pl:
            continue
        name = p["name"] or f"{dict((t[0], t[1]) for t in TYPES)[k]}, {pl['settlement'] or pl['state']}"
        detail = ", ".join(x for x in [p["operator"], f"since {p['start'][:4]}" if p.get("start") else None] if x)
        items.append({"type": k, "name": name, **{kk: pl[kk] for kk in ("x", "y", "cell", "state", "cbsa")},
                      "value": round(p["mw"], 1), "detail": detail or None, "osm": p["osm"]})
    for m in osm["mines"]:
        res = (m["resource"] or "").lower()
        nm = (m["name"] or "").lower()
        k = "coal_mine" if ("lignite" in res or "coal" in res or "lignit" in nm or "szénbány" in nm) else "quarry"
        if m["area_km2"] < thr[k]:
            continue
        pl = place(m["lon"], m["lat"])
        if not pl:
            continue
        items.append({"type": k, "name": m["name"] or f"{'Lignite mine' if k == 'coal_mine' else 'Quarry'}, {pl['settlement'] or pl['state']}",
                      **{kk: pl[kk] for kk in ("x", "y", "cell", "state", "cbsa")}, "value": round(m["area_km2"], 2),
                      "detail": ", ".join(x for x in [m["resource"], m["operator"]] if x) or None, "osm": m["osm"]})
    per_cell: Counter = Counter()
    cell_pt: dict[int, list] = {}
    for lon, lat in osm["wells"]:
        x, y = proj(lon, lat)
        c = grid.cell_at(x, y)
        if c >= 0 and owner[c] >= 0:
            per_cell[c] += 1
            cell_pt.setdefault(c, []).append((x, y))
    # oil and gas: connected hexes with mapped wells form one field (a hex needs 3+ wells to join), kept at 15+ wells
    cells = {c for c, n in per_cell.items() if n >= 3}
    seen = set()
    for c in sorted(cells, key=lambda c: -per_cell[c]):
        if c in seen:
            continue
        group, todo = [], [c]
        seen.add(c)
        while todo:
            x = todo.pop()
            group.append(x)
            for nb in grid.neighbours(x):
                if nb in cells and nb not in seen:
                    seen.add(nb)
                    todo.append(nb)
        n = sum(per_cell[g] for g in group)
        if n < thr["oil"]:
            continue
        pts = [pt for g in group for pt in cell_pt[g]]
        x, y = sum(p[0] for p in pts) / n, sum(p[1] for p in pts) / n
        pl = place(*proj.inverse(x, y))
        top = place(*proj.inverse(*cell_pt[max(group, key=lambda g: per_cell[g])][0]))
        items.append({"type": "oil", "name": f"Oil & gas field near {top['settlement'] or top['state']}",
                      **{kk: pl[kk] for kk in ("x", "y", "cell", "state", "cbsa")}, "value": n,
                      "detail": f"{len(group)} hexes with mapped wells", "osm": None})
    order = {t[0]: i for i, t in enumerate(TYPES)}
    items.sort(key=lambda it: (order[it["type"]], -(it["value"] or 0)))

    summary = {"note": "Totals of the mapped sites only: each type's threshold applies, and plants without a tagged "
                       "capacity in OpenStreetMap are not counted, so these are not national capacity figures.",
               "national": {}, "states": {}}
    for t in TYPES:
        its = [it for it in items if it["type"] == t[0]]
        summary["national"][t[0]] = {"count": len(its), "value": round(sum(it["value"] for it in its), 1) if its else 0, "unit": t[6]}
    for it in items:
        st = summary["states"].setdefault(it["state"], {})
        e = st.setdefault(it["type"], {"count": 0, "value": 0, "unit": next(t[6] for t in TYPES if t[0] == it["type"])})
        e["count"] += 1
        e["value"] = round(e["value"] + it["value"], 1)

    write_web("resources.json", {
        "version": 1, "vintage": osm["snapshot"] and f"OpenStreetMap, {osm['snapshot']}", "sources": ["osm_resources"],
        "types": [{"id": i, "name": n, "category": c, "icon": ic, "emoji": e, "color": col, "unit": u, "description": d,
                   "source": "osm_resources"} for i, n, c, ic, e, col, u, _t, d in TYPES],
        "items": items, "summary": summary,
    })
    print(f"    {len(items)} sites: " + ", ".join(f"{t[0]} {summary['national'][t[0]]['count']}" for t in TYPES))
