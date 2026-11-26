"""Commuting "trade routes": trade.json – the largest flows of workers between counties (Census 2022, KSH WBS023).

Hungary publishes no freight origin–destination table, and commuting between settlements is not public; the census
county-to-county matrix of employed people (where they live → where they work) is the finest flow table there is.
Each route is drawn between the two counties' seats along the cheapest road links (a drawing aid, not data).
"""

from __future__ import annotations

import heapq
import json
from pathlib import Path

from ..core.hexgrid import HexGrid
from ..core.paths import WEB_DATA
from ..core.store import load_interim, load_interim_payload, write_web
from .hu_economy import NUTS3

REQUIRES = ["_world", "ksh_commuting", "ksh_hnt", "hu_boundaries", "cities.json", "infrastructure.json"]
PRODUCES = ["trade.json"]

TOP = 30
CAPITAL = "13578"
SEAT = "megyeszékhely, megyei jogú város"
# step costs along the cheapest path: motorway < expressway < rail < cross-country < water
COST = {"motorway": 1.0, "expressway": 1.4, "rail": 2.5, "land": 6.0, "water": 12.0}

RULE = (f"The {TOP} largest flows of employed people between two different counties (Budapest counts as one), from "
        "the census 2022 table of where people live and where they work (KSH WBS023). Each direction is its own "
        "route, from the county people live in to the county they work in.")
PATH_NOTE = ("The census records the county people live in and the county they work in, not the trip: each route is "
             "drawn between the two county seats (Pest county, seated in Budapest, from its largest town), and its "
             "highlighted path follows the cheapest motorway, expressway and rail links, as a drawing aid.")


def cheapest_path(grid, owner, step_cost, a: int, b: int) -> list[int]:
    """Dijkstra over neighbouring cells (foreign land excluded)."""
    dist, prev, heap = {a: 0.0}, {}, [(0.0, a)]
    while heap:
        d, c = heapq.heappop(heap)
        if c == b:
            break
        if d > dist[c]:
            continue
        for n in grid.neighbours(c):
            if owner[n] == -2:
                continue
            nd = d + step_cost(c, n)
            if nd < dist.get(n, float("inf")):
                dist[n], prev[n] = nd, c
                heapq.heappush(heap, (nd, n))
    if b not in dist:
        return []
    path = [b]
    while path[-1] != a:
        path.append(prev[path[-1]])
    return path[::-1]


def build() -> None:
    world = load_interim("_world")
    grid = HexGrid(**world["grid"])
    owner = world["owner"]
    com = load_interim("ksh_commuting")
    states = load_interim("hu_boundaries")["states"]
    abbr = {s["fips"]: s["abbr"] for s in states}
    name = {s["fips"]: s["name"] for s in states}
    fips_of = {v: k for k, v in NUTS3.items()}

    cities = json.loads((WEB_DATA / "cities.json").read_text("utf-8"))
    infra = json.loads((WEB_DATA / "infrastructure.json").read_text("utf-8"))
    seats = {s["code"] for s in load_interim("ksh_hnt")["settlements"] if s["status"] == SEAT} | {CAPITAL}

    # --- zones: the 20 counties, anchored at the seat's banner cell --------------------------------------------------
    zones = {}
    for fips in world["states"]:
        ab = abbr[fips]
        mine = [c for c in cities if c["states"] == [ab]]
        seat = next((c for c in mine if c["id"] in seats), None)
        anchor = seat or max(mine, key=lambda c: c["population"] or 0, default=None)  # Pest: its largest town
        row = com["flows"].get(NUTS3[fips], {})
        inflow = sum(v or 0 for h, r in com["flows"].items() if h != NUTS3[fips] for w, v in r.items() if w == NUTS3[fips])
        home = row.get(NUTS3[fips])
        zones[ab] = {
            "id": ab, "name": name[fips], "short": name[fips],
            "anchor": None if anchor is None else {"cell": anchor["cell"], "x": anchor["x"], "y": anchor["y"],
                                                   "city": anchor["id"], "seat": seat is not None},
            "employed": row.get("total"),  # by residence
            "work_home": home,
            "work_other": sum(v or 0 for w, v in row.items() if w.startswith("HU") and w != NUTS3[fips]),
            "abroad": row.get("abroad"),
            "inflow": inflow,
        }

    # --- routes ----------------------------------------------------------------------------------------------------
    flows = []
    for h, row in com["flows"].items():
        for w, v in row.items():
            if w.startswith("HU") and w != h and v:
                flows.append((v, abbr[fips_of[h]], abbr[fips_of[w]]))
    flows.sort(reverse=True)

    link = {}
    for a, b, c, _n in infra["roads"]:
        link[(a, b)] = COST["motorway" if c == 0 else "expressway"]
    for a, b, _t in infra["rail"]:
        link[(a, b)] = min(link.get((a, b), COST["rail"]), COST["rail"])

    def step_cost(c, n):
        k = (c, n) if c < n else (n, c)
        if k in link:
            return link[k]
        return COST["land"] if owner[c] >= 0 and owner[n] >= 0 else COST["water"]

    routes = []
    for rank, (v, a, b) in enumerate(flows[:TOP], 1):
        za, zb = zones[a]["anchor"], zones[b]["anchor"]
        path = cheapest_path(grid, owner, step_cost, za["cell"], zb["cell"]) if za and zb else []
        emp = zones[a]["employed"]
        routes.append({"a": a, "b": b, "rank": rank, "commuters": v,
                       "share_of_a": round(v / emp, 4) if emp else None, "path": path})

    between = sum(v for v, _a, _b in flows)
    write_web("trade.json", {
        "version": 1, "vintage": load_interim_payload("ksh_commuting")["vintage"], "year": com["year"], "sources": ["ksh_commuting"],
        "rule": RULE, "path_note": PATH_NOTE,
        "units": {"commuters": "employed people (census 2022)"},
        "national": {"employed": sum(z["employed"] or 0 for z in zones.values()), "between_counties": between,
                     "abroad": sum(z["abroad"] or 0 for z in zones.values())},
        "zones": sorted(zones.values(), key=lambda z: z["id"]),
        "routes": routes,
    })
    print(f"    {len(routes)} routes of {len(flows)} between-county flows; top {routes[0]['a']}→{routes[0]['b']} "
          f"{routes[0]['commuters']:,}; {between:,} people work in another county")


# --- check ------------------------------------------------------------------------------------------------------------


def check(web_dir: Path) -> list[tuple[str, str]]:
    path = Path(web_dir) / "trade.json"
    if not path.exists():
        return [("NOTE", "trade.json not built")]
    d = json.loads(path.read_text("utf-8"))
    w = json.loads((Path(web_dir) / "world.json").read_text("utf-8"))
    grid = HexGrid(**w["grid"])
    out = []
    for k in ("version", "vintage", "sources", "rule", "path_note", "zones", "routes"):
        if k not in d:
            out.append(("FAIL", f"trade.json lacks '{k}'"))
    if out:
        return out
    ids = {z["id"] for z in d["zones"]}
    bad = []
    for r in d["routes"]:
        p = r.get("path") or []
        chain = all(0 <= c < grid.size for c in p) and all(b in grid.neighbours(a) for a, b in zip(p, p[1:]))
        if r["a"] not in ids or r["b"] not in ids or r["a"] == r["b"] or not chain or not (r.get("commuters") or 0) > 0:
            bad.append(r.get("rank"))
    out.append(("FAIL" if bad else "PASS", f"routes: {len(d['routes'])} between {len(ids)} counties"
                + (f", invalid ranks {bad}" if bad else ", paths are neighbour chains")))
    no_anchor = [z["id"] for z in d["zones"] if not z.get("anchor")]
    out.append(("WARN" if no_anchor else "PASS", f"zones: {len(ids)}" + (f", no anchor {no_anchor}" if no_anchor else ", all anchored")))
    return out
