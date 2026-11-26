"""Military ground (military.json): the sites of the Hungarian Defence Forces as mapped in OpenStreetMap, plus the
air bases listed in Wikidata.

OpenStreetMap maps military land as outlines, often several per site (the parts of a range, a fence parcel next to
an airfield). The builder drops police, sport and single-building outlines, merges the parts of one site into an
installation, measures each installation as the area of the union of its outlines (overlaps counted once) and puts
it on the hex map. Hungary publishes no headcounts or spending below the national level, so none are shown.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict

from ..core.geo import MAP_SCALE, Albers, MapProjection, Shape, ShapeIndex
from ..core.hexgrid import HexGrid
from ..core.paths import WEB_DATA
from ..core.store import load_interim, load_interim_payload, write_web

REQUIRES = ["_world", "osm_military", "wikidata_airbases", "hu_boundaries", "ksh_hnt", "wikidata_coords", "cities.json"]
PRODUCES = ["military.json"]

CAPITAL = "13578"
MIN_AREA_KM2 = 0.001        # smaller outlines are fences, towers or markers drawn as areas
TOUCH_KM = 0.05             # outlines this close share a boundary: the same ground, whatever their names
GAP_KM = 1.0                # parts of one site: outlines this close that share a name stem (or one is unnamed)
FOLD_KM, FOLD_MAX_KM2 = 5.0, 0.1   # tiny parcels with the same operator as a bigger site this close are folded into it
AIR_MATCH_KM = 3.0          # a Wikidata air base joins the installation within this distance
MAJOR_KM2, BASE_KM2 = 10.0, 1.0
RANGE_MIN_KM2 = 10.0
CELL_COVER = 0.25           # a hex belongs to an installation when this share of it is covered
ROW_KM = 0.02               # scanline step for areas
SAMPLE_KM = 0.1             # sample spacing for hex coverage and centroids
MAX_CITY_INST = 8

COMPONENTS = [
    {"id": "air_base", "name": "Military airfield", "description": "Military airfields, including the air bases listed in Wikidata."},
    {"id": "training_area", "name": "Training area",
     "description": "Firing ranges, training grounds and their safety zones."},
    {"id": "naval_base", "name": "River naval base", "description": "Military harbour on the Danube."},
    {"id": "barracks", "name": "Barracks and other sites",
     "description": "Barracks, depots, headquarters, radar and air-defence sites and other military land."},
]

POLICE = re.compile(r"rendőr|rendészeti|\bROKK\b|\bORFK\b|terrorelhárítás", re.I)
SPORT = re.compile(r"sport|\bRC\b", re.I)
FORMER = re.compile(r"\b(volt|egykori|szovjet)\b|használaton kívüli|romjai|hidegháborús|moszkva|\bMN ?\d|\bBARSZ\b|"
                    r"lezárt katonai terület|laktanya romj|lovassági laktanya|\bArmCom\b|\bILS\b|marker", re.I)
CIVIL = re.compile(r"nagykövetség|elnöki rezidencia|Információs Hivatal|Alkotmányvédelmi|Nemzetbiztonsági Szakszolgálat|"
                   r"Nemzetbiztosági Szolgálat Szakértői", re.I)
DEFENCE_OPERATOR = re.compile(r"^(MH\b|Magyar Honvédség|Honvédelmi Minisztérium)")
AIR_NAME = re.compile(r"repülőtér|repülőbázis|helikopterbázis", re.I)
TRAIN_NAME = re.compile(r"lőtér|lő- és|gyakorló|kiképző|harcászati|biztonsági zóna", re.I)
STEM_SKIP = {"mh", "magyar", "honvédség", "a", "az", "hm"}
GENERIC = {"lőtér", "gyakorlótér", "gyakorlóterület", "laktanya", "bunker", "telephely", "alakulótér", "akadálypálya",
           "lezárt", "bombavető", "robbantókert", "gyakorlótér"}

RULES = {
    "installations": (
        f"Every OpenStreetMap outline tagged landuse=military or military=base/airfield/training_area/range/naval_base, "
        f"except: police sites (name or operator: rendőrség, ROKK, ORFK, rendészeti, Terrorelhárítási Központ); sport "
        f"and model-flying grounds (tagged sport or leisure, or 'sport' in the name) unless operated by the Defence "
        f"Forces; single buildings (building tag); sites named as former (volt, egykori, használaton kívüli, ruins, "
        f"Cold War bunkers); civilian agencies and residences mapped as military; and outlines under "
        f"{MIN_AREA_KM2 * 1e6:,.0f} m². Outlines that overlap or touch (within {TOUCH_KM * 1000:.0f} m), or lie within "
        f"{GAP_KM:g} km of each other and share a "
        f"name stem (or one is unnamed), are one installation; parcels under {FOLD_MAX_KM2:g} km² with the same "
        f"operator as a bigger site within {FOLD_KM:g} km are folded into it. An installation's area is the area of "
        f"the union of its outlines, so overlaps count once."),
    "tier": (f"Major: at least {MAJOR_KM2:g} km² of mapped military land; base: at least {BASE_KM2:g} km²; else site. "
             f"The air bases listed in Wikidata are at least base (curated)."),
    "air_bases": (f"Items that are an instance of air base (Q695850) in Hungary in Wikidata, joined to the mapped "
                  f"site within {AIR_MATCH_KM:g} km. One with no mapped military land nearby is left out (Taszár, "
                  f"closed in 2004–05), as are items without a coordinate."),
    "ranges": (f"Training areas of at least {RANGE_MIN_KM2:g} km², drawn on the hexes at least "
               f"{CELL_COVER:.0%} covered (at least the most covered hex)."),
    "encampment": ("A town gets an Encampment when a major or base site lies in its area or a neighbouring "
                   "hex (the site's point, or a hex it covers): Fortress when one of them is major, else Garrison."),
    "names": ("Names as mapped in OpenStreetMap (text before the first comma; parts of a range are listed in parts). "
              "An unnamed site is called after the settlement holding most of it."),
}
CAVEATS = ("OpenStreetMap is mapped by volunteers from imagery and signage: some sites are missing, unnamed or drawn "
           "loosely, and outlines can include safety zones around ranges. Areas are of the mapped outlines, not "
           "official figures. The Defence Forces publish no headcount or budget by site or county, so none is shown.")


# --- geometry ---------------------------------------------------------------------------------------------------

def shoelace(r):
    return abs(sum(x1 * y2 - x2 * y1 for (x1, y1), (x2, y2) in zip(r, r[1:] + r[:1]))) / 2


def crossings(rings, y):
    xs = []
    for r in rings:
        for (x1, y1), (x2, y2) in zip(r[-1:] + r[:-1], r):
            if (y1 > y) != (y2 > y):
                xs.append(x1 + (y - y1) * (x2 - x1) / (y2 - y1))
    xs.sort()
    return list(zip(xs[0::2], xs[1::2]))


def union_rows(polys):
    """[(y, merged intervals)] of the union of polygons (each a list of rings, even-odd), every ROW_KM."""
    y0 = min(p["bbox"][1] for p in polys)
    y1 = max(p["bbox"][3] for p in polys)
    out = []
    y = y0 + ROW_KM / 2
    while y < y1:
        iv = sorted(seg for p in polys if p["bbox"][1] <= y <= p["bbox"][3] for seg in crossings(p["km"], y))
        merged = []
        for a, b in iv:
            if merged and a <= merged[-1][1]:
                merged[-1][1] = max(merged[-1][1], b)
            else:
                merged.append([a, b])
        if merged:
            out.append((y, merged))
        y += ROW_KM
    return out


def union_area(polys):
    return sum(b - a for _y, iv in union_rows(polys) for a, b in iv) * ROW_KM


def min_dist(p, q):
    """Smallest vertex-to-vertex distance (km) between two polygons."""
    best = math.inf
    qa = [pt for r in q["km"] for pt in r]
    for r in p["km"]:
        for x, y in r:
            for u, v in qa:
                d = (x - u) ** 2 + (y - v) ** 2
                if d < best:
                    best = d
    return math.sqrt(best)


def bbox_gap(a, b):
    dx = max(a[0] - b[2], b[0] - a[2], 0)
    dy = max(a[1] - b[3], b[1] - a[3], 0)
    return math.hypot(dx, dy)


# --- names and kinds ---------------------------------------------------------------------------------------------

def stem(name):
    if not name:
        return None
    for w in re.findall(r"[^\W\d_]+", name.lower()):
        if w not in STEM_SKIP:
            return None if w in GENERIC else w[:5]
    return None


def kind_of(t):
    name = t.get("name") or ""
    if t.get("military") == "airfield" or t.get("aeroway") or AIR_NAME.search(name):
        return "air_base"
    if t.get("military") == "naval_base" or "hadikikötő" in name.lower():
        return "naval_base"
    if t.get("military") in ("training_area", "range", "danger_area", "obstacle_course") or TRAIN_NAME.search(name):
        return "training_area"
    return "barracks"


def drop_reason(p):
    t = p["tags"]
    text = " ".join(t.get(k, "") for k in ("name", "official_name", "alt_name", "operator"))
    defence = bool(DEFENCE_OPERATOR.search(t.get("operator", "")))
    if POLICE.search(text):
        return "police"
    if (t.get("sport") or t.get("leisure") or SPORT.search(t.get("name", ""))) and not defence:
        return "sport"
    if t.get("building"):
        return "building"
    if FORMER.search(t.get("name", "")) or t.get("military") == "disused":
        return "former"
    if CIVIL.search(text):
        return "civilian"
    if p["area_km2"] < MIN_AREA_KM2:
        return "tiny"
    return None


# --- build ---------------------------------------------------------------------------------------------------------

class DSU:
    def __init__(self, n):
        self.p = list(range(n))

    def find(self, i):
        while self.p[i] != i:
            self.p[i] = self.p[self.p[i]]
            i = self.p[i]
        return i


def build() -> None:
    world = load_interim("_world")
    grid = HexGrid(**world["grid"])
    proj = MapProjection(**world["projection"])
    owner = world["owner"]
    albers = Albers()
    osm = load_interim_payload("osm_military")
    snapshot = osm["data"]["snapshot"]
    air = load_interim("wikidata_airbases")["bases"]
    abbr_by_fips = {s["fips"]: s["abbr"] for s in load_interim("hu_boundaries")["states"]}
    cities = json.loads((WEB_DATA / "cities.json").read_text("utf-8"))
    town_ids = {c["id"] for c in cities}

    def to_map(x, y):  # Albers km → map units
        return x * MAP_SCALE - proj.min_x + proj.margin, proj.max_y - y * MAP_SCALE + proj.margin

    def to_km(mx, my):
        return (mx + proj.min_x - proj.margin) / MAP_SCALE, (proj.max_y + proj.margin - my) / MAP_SCALE

    locate = settlement_locator(proj)

    # 1. keep / drop
    dropped = Counter()
    polys = []
    for p in osm["data"]["polygons"]:
        why = drop_reason(p)
        if why:
            dropped[why] += 1
            continue
        km = [[albers(lon, lat) for lon, lat in r] for r in p["outer"] + p["inner"]]
        xs = [x for r in km for x, _ in r]
        ys = [y for r in km for _, y in r]
        name = (p["tags"].get("name") or "").strip() or None
        polys.append({"osm": p["osm"], "name": name, "stem": stem(name), "operator": p["tags"].get("operator"),
                      "kind": kind_of(p["tags"]), "km": km, "bbox": (min(xs), min(ys), max(xs), max(ys)),
                      "area": sum(shoelace(r) for r in km[:len(p["outer"])]) - sum(shoelace(r) for r in km[len(p["outer"]):])})

    # 2. merge the parts of one site
    dsu = DSU(len(polys))
    stems = [{p["stem"]} - {None} for p in polys]

    def union(i, j, guard):
        a, b = dsu.find(i), dsu.find(j)
        if a == b or (guard and stems[a] and stems[b] and not stems[a] & stems[b]):
            return
        dsu.p[b] = a
        stems[a] |= stems[b]

    near = []
    for i, p in enumerate(polys):
        for j in range(i + 1, len(polys)):
            q = polys[j]
            g = bbox_gap(p["bbox"], q["bbox"])
            if g > GAP_KM:
                continue
            d = min_dist(p, q)
            if d <= TOUCH_KM or (g == 0 and union_area([p, q]) < p["area"] + q["area"] - 0.001):
                union(i, j, guard=False)  # overlapping or touching outlines are the same ground
            else:
                near.append((d, i, j))
    for d, i, j in sorted(near):
        if d <= GAP_KM and (polys[i]["stem"] is None or polys[j]["stem"] is None or polys[i]["stem"] == polys[j]["stem"]):
            union(i, j, guard=True)

    groups = defaultdict(list)
    for i in range(len(polys)):
        groups[dsu.find(i)].append(polys[i])
    sites = [{"members": m, "area": union_area(m)} for m in groups.values()]

    # 3. fold tiny parcels into a bigger site of the same operator nearby
    def ops(s):
        return {p["operator"] for p in s["members"] if p["operator"]}

    for s in sorted(sites, key=lambda s: s["area"]):
        if s["area"] >= FOLD_MAX_KM2 or not ops(s) or s.get("folded"):
            continue
        cand = [(min(min_dist(p, q) for p in s["members"] for q in t["members"]), id(t), t) for t in sites
                if t is not s and not t.get("folded") and t["area"] > s["area"] and ops(s) & ops(t)
                and min(bbox_gap(p["bbox"], q["bbox"]) for p in s["members"] for q in t["members"]) <= FOLD_KM]
        cand = [c for c in cand if c[0] <= FOLD_KM]
        if cand:
            t = min(cand)[2]
            t["members"] += s["members"]
            t["area"] = union_area(t["members"])
            s["folded"] = True
    sites = [s for s in sites if not s.get("folded")]

    # 4. measure: centroid, hex coverage
    hex_km2 = 3 * math.sqrt(3) / 2 * (grid.radius / MAP_SCALE) ** 2
    for s in sites:
        rows = union_rows(s["members"])
        a = sum(b - x for _y, iv in rows for x, b in iv) * ROW_KM
        cx = sum((b * b - x * x) / 2 for _y, iv in rows for x, b in iv) * ROW_KM / a
        cy = sum(y * (b - x) for y, iv in rows for x, b in iv) * ROW_KM / a
        cover, samples = Counter(), []
        step = max(1, round(SAMPLE_KM / ROW_KM))
        for y, iv in rows[::step]:
            for x0, x1 in iv:
                x = x0 + SAMPLE_KM / 2
                while x < x1:
                    samples.append(to_map(x, y))
                    c = grid.cell_at(*samples[-1])
                    if c >= 0:
                        cover[c] += SAMPLE_KM * SAMPLE_KM
                    x += SAMPLE_KM
        # the drawn point: the sample nearest the centroid (a C-shaped site's centroid can lie outside it)
        mx, my = to_map(cx, cy)
        pt = min(samples, key=lambda q: (q[0] - mx) ** 2 + (q[1] - my) ** 2) if samples else (mx, my)
        # the settlement holding most of the area
        places = Counter(locate(*q) for q in samples[::4]) or Counter([locate(mx, my)])
        s.update(area=a, pt=pt, cover=cover, place=places.most_common(1)[0][0])

    # 5. air bases (Wikidata)
    air_sites = []
    for b in air:
        if b["lon"] is None:
            continue
        bx, by = albers(b["lon"], b["lat"])
        pt = {"km": [[(bx, by)]]}
        best = min(((min(min_dist(pt, p) for p in s["members"]), s["members"][0]["kind"] != "air_base", k)
                    for k, s in enumerate(sites)), default=None, key=lambda t: (t[0] > AIR_MATCH_KM, t[1], t[0]))
        if best and best[0] <= AIR_MATCH_KM:
            sites[best[2]]["air"] = b
        # else: an air base with no mapped military land nearby is left out (Taszár: closed in 2004–05, not mapped)
    sites += air_sites

    # 6. installations
    insts = []
    for s in sites:
        m = sorted(s["members"], key=lambda p: -p["area"])
        mx, my = s["pt"]
        lon, lat = proj.inverse(mx, my)
        place_code, place, fips = s["place"]
        kinds = sorted({p["kind"] for p in m} | ({"air_base"} if s.get("air") else set()))
        if "air_base" in kinds:
            comp = "air_base"
        else:
            area_by = Counter()
            for p in m:
                area_by[p["kind"]] += p["area"]
            comp = area_by.most_common(1)[0][0]
        named = [p for p in m if p["name"]]
        if named:
            stem_area = Counter()
            for p in named:
                stem_area[p["stem"]] += p["area"]
            top = stem_area.most_common(1)[0][0]
            name = next(p["name"] for p in named if p["stem"] == top).split(",")[0].strip()
            op = m[0]["operator"] or ""
            if len(stem_area) > 1 and DEFENCE_OPERATOR.search(op) and len(op) < 60:
                name = op  # several named grounds of one Defence Forces unit (the Bakony Combat Training Centre)
        elif s.get("air"):
            name = s["air"]["name"]
        else:
            name = f"Military area, {place}"
        parts = sorted({p["name"] for p in named if p["name"] != name})
        area = s["area"]
        tier = "site" if area is None else "major" if area >= MAJOR_KM2 else "base" if area >= BASE_KM2 else "site"
        curated = bool(s.get("air")) and tier == "site"
        if curated:
            tier = "base"
        cells = sorted(c for c, v in s["cover"].items() if v >= CELL_COVER * hex_km2)
        if not cells and s["cover"] and (area or 0) >= BASE_KM2:
            cells = [s["cover"].most_common(1)[0][0]]
        cell = grid.cell_at(mx, my)
        if cell < 0 or owner[cell] < 0:
            cell = max(s["cover"], key=lambda c: s["cover"][c] if owner[c] >= 0 else -1) if s["cover"] else nearest_land(grid, owner, cell, mx, my)
        sum_parts = sum(p["area"] for p in m)
        inst = {
            "id": f"osm-{m[0]['osm']}" if m else f"wd-{s['air']['qid']}",
            "name": name, "named": bool(named) or bool(s.get("air")),
            "component": comp,
            **({"components": kinds} if len(kinds) > 1 else {}),
            "tier": tier, "curated": curated,
            "area_km2": None if area is None else round(area, 2),
            **({"area_parts_km2": round(sum_parts, 2)} if area is not None and sum_parts - area > 0.01 else {}),
            **({"parts": parts} if parts else {}),
            "osm": [p["osm"] for p in m],
            "air_base": None if not s.get("air") else {k: s["air"][k] for k in ("qid", "name", "icao")},
            "cells": cells or None,
            "x": round(mx, 1), "y": round(my, 1), "lon": round(lon, 5), "lat": round(lat, 5), "cell": cell,
            "place": place, "place_code": place_code,
            "town": place_code if place_code in town_ids else CAPITAL if fips == "01" else None,
            "state": abbr_by_fips.get(fips) or (abbr_by_fips.get(world["states"][owner[cell]]) if cell >= 0 and owner[cell] >= 0 else None),
        }
        insts.append(inst)
    order = {"major": 0, "base": 1, "site": 2}
    insts.sort(key=lambda i: (order[i["tier"]], -(i["area_km2"] or 0), i["name"]))

    # 7. ranges
    def hex_state(cells):
        c = Counter(world["states"][owner[x]] for x in cells if owner[x] >= 0).most_common(1)
        return abbr_by_fips.get(c[0][0]) if c else None

    ranges = [{"id": i["id"], "name": i["name"], "component": "training_area", "area_km2": i["area_km2"],
               "cells": i["cells"], "place": i["place"], "state": i["state"], "hex_state": hex_state(i["cells"]), "installation": i["id"],
               **({"parts": i["parts"]} if i.get("parts") else {})}
              for i in insts if i["component"] == "training_area" and (i["area_km2"] or 0) >= RANGE_MIN_KM2 and i["cells"]]

    # 8. encampments
    big = [i for i in insts if i["tier"] in ("major", "base")]
    out_cities = {}
    for c in cities:
        foot = set(c["footprint"])
        reach = foot | {n for f in foot for n in grid.neighbours(f)}
        hit = [i for i in big if i["cell"] in reach or foot & set(i["cells"] or [])]
        if hit:
            out_cities[c["id"]] = {"tier": "fortress" if any(i["tier"] == "major" for i in hit) else "garrison",
                                   "installations": [i["id"] for i in hit[:MAX_CITY_INST]], "installation_count": len(hit)}

    # 9. counties and the nation
    def totals(rows):
        t = Counter(i["tier"] for i in rows)
        return {"installations": len(rows), "area_km2": round(sum(i["area_km2"] or 0 for i in rows), 2),
                "major": t["major"], "base": t["base"], "site": t["site"],
                "air_bases": sum(1 for i in rows if i["air_base"]),
                "training_areas": sum(1 for i in rows if i["component"] == "training_area")}

    states = {a: totals([i for i in insts if i["state"] == a]) for a in sorted(abbr_by_fips.values())}
    national = {**totals(insts), "outlines": len(polys), "outlines_dropped": dict(sorted(dropped.items())),
                "scope": "Hungary, mapped military land in OpenStreetMap"}

    write_web("military.json", {
        "version": 1,
        "vintage": {"installations": f"OpenStreetMap, {snapshot}", "air_bases": "Wikidata (live query)"},
        "sources": ["osm_military", "wikidata_airbases"],
        "rule": RULES["encampment"], "rules": RULES, "caveats": CAVEATS,
        "components": COMPONENTS,
        "installations": insts, "ranges": ranges, "states": states, "national": national, "cities": out_cities,
    })
    print(f"    {len(insts)} installations ({national['major']} major, {national['base']} base), "
          f"{national['area_km2']} km², {len(ranges)} ranges, {len(out_cities)} encampment towns; dropped {dict(dropped)}")


def nearest_land(grid, owner, cell, x, y):
    best = None
    for c in range(grid.size):
        if owner[c] >= 0:
            cx, cy = grid.center(*grid.col_row(c))
            d = (cx - x) ** 2 + (cy - y) ** 2
            if best is None or d < best[0]:
                best = (d, c)
    return best[1]


def settlement_locator(proj):
    """(map x, y) → (KSH code, name, county fips) of the settlement there, as world.py names the outlines."""
    bounds = load_interim("hu_boundaries")
    fips_by_megye = {s["name"]: s["fips"] for s in bounds["states"]} | {"főváros": "01"}
    pts = load_interim("wikidata_coords")["points"]
    setts = [s for s in load_interim("ksh_hnt")["settlements"] if s["code"] != CAPITAL and s["code"] in pts]
    spt = [proj(*pts[s["code"]]) for s in setts]
    idx = ShapeIndex([Shape([[proj(lon, lat) for lon, lat in r] for r in c["rings"]]) for c in bounds["counties"]], cell_km=60)
    inside = defaultdict(list)
    for k, (x, y) in enumerate(spt):
        inside[idx.locate(x, y)].append(k)
    inside.pop(-1, None)

    def locate(x, y):
        pool = inside.get(idx.locate(x, y)) or range(len(setts))
        k = min(pool, key=lambda k: (spt[k][0] - x) ** 2 + (spt[k][1] - y) ** 2)
        s = setts[k]
        return s["code"], s["name"], fips_by_megye.get(s["megye"] or "Budapest")

    return locate


# --- check -----------------------------------------------------------------------------------------------------------

US_WORDS = re.compile(r"\b(DoD|MIRTA|DMDC|OLDCC|ACS|Army|Navy|Marines?|National Guard|Reserve|veterans?|metro)\b|\$")


def check(web_dir):
    path = web_dir / "military.json"
    if not path.exists():
        return [("NOTE", "military.json not built")]
    d = json.loads(path.read_text("utf-8"))
    out = []
    insts = d.get("installations") or []
    ids = [i["id"] for i in insts]
    out.append(("PASS" if len(ids) == len(set(ids)) else "FAIL", f"{len(ids)} installations, ids unique"))
    bad = [i["id"] for i in insts if i["area_km2"] is not None and not i["curated"] and i["tier"] !=
           ("major" if i["area_km2"] >= MAJOR_KM2 else "base" if i["area_km2"] >= BASE_KM2 else "site")]
    out.append(("FAIL" if bad else "PASS", f"tiers follow rules.tier{': ' + ', '.join(bad[:5]) if bad else ''}"))
    comps = {c["id"] for c in d.get("components") or []}
    bad = [i["id"] for i in insts if i["component"] not in comps or not isinstance(i["cell"], int) or i["cell"] < 0]
    out.append(("FAIL" if bad else "PASS", f"every installation has a known component and a cell{': ' + ', '.join(bad[:5]) if bad else ''}"))
    bad = [r["id"] for r in d.get("ranges") or [] if not r.get("cells") or r["installation"] not in ids]
    out.append(("FAIL" if bad else "PASS", f"{len(d.get('ranges') or [])} ranges with cells and an installation"))
    cities = {c["id"] for c in json.loads((web_dir / "cities.json").read_text("utf-8"))}
    bad = [k for k, v in (d.get("cities") or {}).items() if k not in cities or not set(v["installations"]) <= set(ids)]
    out.append(("FAIL" if bad else "PASS", f"{len(d.get('cities') or {})} encampment towns are cities.json towns"))
    states = {s["abbr"] for s in json.loads((web_dir / "states.json").read_text("utf-8"))}
    st = d.get("states") or {}
    out.append(("PASS" if set(st) == states else "FAIL", "states cover the 19 counties and Budapest"))
    n = d.get("national") or {}
    ok = n.get("installations") == len(insts) == sum(s["installations"] for s in st.values())
    out.append(("PASS" if ok else "WARN", f"national and county counts add up ({n.get('installations')} installations, {n.get('area_km2')} km²)"))
    text = json.dumps({k: d[k] for k in ("rules", "caveats", "components", "vintage")}, ensure_ascii=False)
    m = US_WORDS.search(text)
    out.append(("FAIL" if m else "PASS", f"no US wording in rules and labels{': ' + m.group(0) if m else ''}"))
    return out
