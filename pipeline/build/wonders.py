"""Wonders (wonders.json): Hungary's World Heritage Sites, national parks, largest universities and most-documented
landmarks, each picked by a published rule (rules[].text, shown in the app).

Positions: UNESCO component points (the one inside Hungary nearest the site's published centre), the parks' Wikidata
points, the universities' seat towns (Wikidata settlement points) and the landmarks' Wikidata points. A wonder's
`county` is the settlement (Budapest: district) of its hex, `town` that settlement's name (districts → Budapest),
`state` the county (megye) abbreviation.
"""

from __future__ import annotations

import re

from ..core.geo import MapProjection, Shape, ShapeIndex
from ..core.hexgrid import HexGrid
from ..core.store import load_interim, load_interim_payload, write_web

REQUIRES = ["_world", "hu_boundaries", "ksh_hnt", "wikidata_coords", "unesco_whc", "wd_national_parks",
            "osm_national_parks", "oh_fir_students", "wd_landmarks"]
PRODUCES = ["wonders.json"]

CAPITAL = "13578"
N_UNIVERSITIES, N_LANDMARKS, PER_TOWN = 12, 15, 3
# English class labels (Wikidata P31) that make an item a building, monument or site; word-start matches.
LANDMARK_CLASSES = ("castle", "château", "palace", "church", "cathedral", "basilica", "abbey", "synagogue", "museum",
                    "bastion", "citadel", "fortress", "parliament", "opera", "bath", "spa", "archaeological",
                    "necropolis", "memorial", "theatre", "market hall", "bridge")
NOT_LANDMARK = ("town", "city", "village", "municipality", "diocese", "district", "county")
_YES = re.compile(r"\b(" + "|".join(LANDMARK_CLASSES) + r")", re.I)
_NO = re.compile(r"\b(" + "|".join(NOT_LANDMARK) + r")\b", re.I)

# Short labels for the map plates (the official names are long); the full name is always kept in `name`.
WHS_SHORT = {"400": "Budapest", "401": "Hollókő", "725": "Aggtelek caves", "758": "Pannonhalma", "474": "Hortobágy",
             "853": "Pécs necropolis", "772": "Fertő", "1063": "Tokaj"}


def whole_site(whs: str) -> str | None:
    """'758' or '772rev' → the site id; a component id ('400-001') → None."""
    m = re.fullmatch(r"(\d+)(rev|bis|ter|quater)?", whs)
    return m[1] if m else None


def _rules(n_parks: int, students_term: str, min_sl: int) -> list[dict]:
    return [
        {"id": "world_heritage", "kind": "landmark", "kinds": ["landmark", "natural"], "year": None,
         "text": "Every UNESCO World Heritage Site that lists Hungary as a State Party (UNESCO open data, whc001), "
                 "ranked by year of inscription. Two are shared: the Caves of Aggtelek Karst and Slovak Karst (with "
                 "Slovakia) and Fertő / Neusiedlersee (with Austria); their area is the whole site's. Each site stands at the "
                 "coordinate of the Wikidata item for the whole site (the one with the most Wikipedia editions among "
                 "items carrying its UNESCO id) where that lies in Hungary, else at UNESCO's component point inside "
                 "Hungary nearest the site's centre; Fertő, whose published points all lie on the Austrian side of the "
                 "lake, stands on the nearest Hungarian hex. The Frontiers of the Roman Empire – Danube Limes is inscribed "
                 "for Austria, Germany and Slovakia only, so it is not on the list."},
        {"id": "national_park", "kind": "natural", "kinds": ["natural"], "year": None,
         "text": f"All {n_parks} national parks of Hungary (Wikidata: instance of national park, country Hungary), "
                 "ranked by area as recorded in Wikidata. There are no published, comparable visitor counts per "
                 "park, so they are ranked by size, not popularity. The shaded hexes are the park's OpenStreetMap "
                 "boundary (hexes whose centre lies inside it)."},
        {"id": "university", "kind": "university", "kinds": ["university"], "year": 2025,
         "text": f"The {N_UNIVERSITIES} higher-education institutions with the most students in the {students_term} "
                 "(Oktatási Hivatal, FIR: the statistical number of students summed per institution). Each stands "
                 "at its seat town, not at every campus."},
        {"id": "landmark", "kind": "landmark", "kinds": ["landmark"], "year": None,
         "text": f"Wikidata items in Hungary with a coordinate and articles in at least {min_sl} Wikipedia language "
                 "editions, whose class (P31) names a building, monument or site (" + ", ".join(LANDMARK_CLASSES) +
                 ") and none a settlement or diocese. Wikipedia editions are only a proxy for how well known a place "
                 "is: no per-site visitor statistics are published. Items Wikidata files as a whole World Heritage "
                 f"Site already listed are left out; at most {PER_TOWN} per settlement (Budapest counts as one); "
                 f"the top {N_LANDMARKS} by the number of editions."},
    ]


def build() -> None:
    world = load_interim("_world")
    grid = HexGrid(**world["grid"])
    proj = MapProjection(**world["projection"])
    owner = world["owner"]
    hnt = {s["code"]: s for s in load_interim("ksh_hnt")["settlements"]}
    pts = load_interim("wikidata_coords")["points"]
    bounds = load_interim("hu_boundaries")["states"]
    abbr = {s["fips"]: s["abbr"] for s in bounds}
    hungary = [Shape(s["rings"]) for s in bounds]

    def in_hungary(lon, lat) -> bool:
        return any(s.contains(lon, lat) for s in hungary)

    # The settlement under a point, as world.py names its hexes: the only settlement point inside its outline; else
    # the nearest settlement point among its outline's points; else the nearest settlement point.
    outlines = ShapeIndex([Shape([proj(*q) for q in r] for r in c["rings"]) for c in load_interim("hu_boundaries")["counties"]],
                          cell_km=60)
    codes = [c for c in hnt if c != CAPITAL and c in pts]
    spt = {c: proj(*pts[c]) for c in codes}
    in_outline: dict[int, list[str]] = {}
    for c in codes:
        in_outline.setdefault(outlines.locate(*spt[c]), []).append(c)
    in_outline.pop(-1, None)
    fips = {s["name"]: s["fips"] for s in bounds} | {"főváros": "01"}

    def locate(lon, lat) -> dict:
        x, y = proj(lon, lat)
        pool = in_outline.get(outlines.locate(x, y)) or codes
        code = pool[0] if len(pool) == 1 else min(pool, key=lambda c: (spt[c][0] - x) ** 2 + (spt[c][1] - y) ** 2)
        tc = CAPITAL if hnt[code]["status"] == "fővárosi kerület" else code
        return {"x": round(x, 1), "y": round(y, 1), "cell": grid.cell_at(x, y), "county": code, "town": hnt[tc]["name"],
                "_town": tc, "state": abbr[fips[hnt[code]["megye"]]]}

    wonders: list[dict] = []

    # --- World Heritage Sites --------------------------------------------------------------------------------------
    whc = load_interim("unesco_whc")["sites"]
    lm = load_interim("wd_landmarks")
    whs_ids = set()
    for s in sorted(whc, key=lambda s: (s["inscribed"], int(s["id_no"]))):
        cx, cy = s["centre"] or s["components"][0]["lonlat"]
        inside = [c for c in s["components"] if in_hungary(*c["lonlat"])]
        note = None
        wd = max((i for i in lm["whs_items"] if whole_site(i["whs"]) == s["id_no"] and i["lonlat"] and in_hungary(*i["lonlat"])),
                 key=lambda i: (i["sitelinks"], i["qid"]), default=None)
        if wd:
            at = {"name": None}
            loc = locate(*wd["lonlat"])
        elif inside:
            at = min(inside, key=lambda c: (c["lonlat"][0] - cx) ** 2 + (c["lonlat"][1] - cy) ** 2)
            loc = locate(*at["lonlat"])
        else:  # no published point inside Hungary: the nearest Hungarian hex to UNESCO's point
            at = s["components"][0]
            px, py = proj(*at["lonlat"])
            cell = min((c for c in range(grid.size) if owner[c] >= 0),
                       key=lambda c: (grid.center(*grid.col_row(c))[0] - px) ** 2 + (grid.center(*grid.col_row(c))[1] - py) ** 2)
            loc = locate(*proj.inverse(*grid.center(*grid.col_row(cell)))) | {"town": None}  # a lake hex, not a town
            note = ("UNESCO's and Wikidata's points for this site lie on the Austrian side of the lake; it is drawn "
                    "on the nearest Hungarian hex.")
        whs_ids.add(s["id_no"])
        wonders.append({
            "id": f"whs-{s['id_no']}", "name": s["name"], "short": WHS_SHORT.get(s["id_no"], s["name"]),
            "kind": "natural" if s["category"] == "Natural" else "landmark", "rule": "world_heritage",
            "metrics": {"inscribed": s["inscribed"], "area_ha": s["area_ha"], "category": s["category"],
                        "shared_with": [x for x in s["states"] if x != "Hungary"] or None,
                        "component": at["name"] if len(s["components"]) > 1 else None,
                        "position": f"Wikidata {wd['qid']}" if wd else "UNESCO component point" if inside else "nearest Hungarian hex"},
            **loc, "cells": None, "curated": False, "unesco_id": s["id_no"],
            **({"position_note": note} if note else {}),
        })

    # --- national parks -------------------------------------------------------------------------------------------
    parks = load_interim("wd_national_parks")["parks"]
    osm = {p["wikidata"]: p for p in load_interim("osm_national_parks")["parks"] if p.get("wikidata")}
    for p in sorted(parks, key=lambda p: (-(p["area_km2"] or 0), p["qid"])):
        b = osm.get(p["qid"])
        shape = cells = None
        if b:
            shape = Shape([[proj(*q) for q in r] for r in b["outer"] + b["inner"]])
            x0, y0, x1, y1 = shape.bbox
            cells = sorted(c for c in range(grid.size) if owner[c] != -2
                           for cx, cy in [grid.center(*grid.col_row(c))]
                           if x0 <= cx <= x1 and y0 <= cy <= y1 and shape.contains(cx, cy)) or None
        pt = next((q for q in p["points"] if shape and shape.contains(*proj(*q))), None) or p["points"][0]
        wonders.append({
            "id": f"np-{p['qid']}", "name": p["name"], "short": p["name"].replace(" Nemzeti Park", ""),
            "kind": "natural", "rule": "national_park",
            "metrics": {"area_km2": p["area_km2"], "founded": p["founded"], "osm": b["osm"] if b else None},
            **locate(*pt), "cells": cells, "curated": False, "wikidata": p["qid"],
        })

    # --- universities ---------------------------------------------------------------------------------------------
    fir = load_interim_payload("oh_fir_students")
    by_name = {}
    for code, s in hnt.items():
        if s["status"] != "fővárosi kerület":
            by_name.setdefault(s["name"], code)
    insts = fir["data"]["institutions"]
    for inst in insts[:N_UNIVERSITIES]:
        seat = "Budapest" if inst["seat"].startswith("Budapest") else inst["seat"]
        code = by_name.get(seat)
        if code is None or code not in pts:
            raise ValueError(f"FIR seat {inst['seat']!r} of {inst['name']} matches no settlement point")
        wonders.append({
            "id": f"uni-{inst['code']}", "name": inst["name"], "short": inst["code"],  # FIR's code: ELTE, BME…
            "kind": "university", "rule": "university",
            "metrics": {"students": inst["students"], "term": fir["data"]["term"], "fir_code": inst["code"], "seat": inst["seat"]},
            **locate(*pts[code]), "cells": None, "curated": False,
        })

    # --- landmarks ------------------------------------------------------------------------------------------------
    per_town: dict[str, int] = {}
    n = 0
    for it in lm["items"]:
        if n >= N_LANDMARKS:
            break
        if not any(_YES.search(c) for c in it["classes"]) or any(_NO.search(c) for c in it["classes"]):
            continue
        if any(whole_site(w) in whs_ids for w in it["whs"]):  # the item IS a listed site (components: 400-001)
            continue
        if not in_hungary(*it["lonlat"]):
            continue
        loc = locate(*it["lonlat"])
        if per_town.get(loc["_town"], 0) >= PER_TOWN:
            continue
        per_town[loc["_town"]] = per_town.get(loc["_town"], 0) + 1
        n += 1
        wonders.append({
            "id": f"wd-{it['qid']}", "name": it["hu"] or it["en"], "short": it["hu"] or it["en"],
            "name_en": it["en"], "kind": "landmark", "rule": "landmark",
            "metrics": {"sitelinks": it["sitelinks"], "classes": sorted(c for c in it["classes"] if _YES.search(c))},
            **loc, "cells": None, "curated": False, "wikidata": it["qid"],
        })

    rank: dict[str, int] = {}
    for w in wonders:
        rank[w["rule"]] = rank.get(w["rule"], 0) + 1
        w["rank"] = rank[w["rule"]]
        w.pop("_town")
    n_parks = rank.get("national_park", 0)
    students = [i["students"] for i in insts]
    write_web("wonders.json", {
        "version": 2,
        "vintage": {"world_heritage": load_interim_payload("unesco_whc")["vintage"],
                    "parks": "Wikidata (areas); " + load_interim_payload("osm_national_parks")["vintage"] + " (boundaries)",
                    "universities": fir["vintage"], "landmarks": load_interim_payload("wd_landmarks")["vintage"]},
        "sources": ["unesco_whc", "wd_national_parks", "osm_national_parks", "oh_fir_students", "wd_landmarks"],
        "rules": _rules(n_parks, fir["data"]["term"], lm["min_sitelinks"]),
        "national": {"world_heritage": rank.get("world_heritage", 0), "national_parks": n_parks,
                     "students": round(sum(students)), "institutions": len(insts), "students_term": fir["data"]["term"]},
        "wonders": wonders,
    })
    print(f"    {rank.get('world_heritage', 0)} World Heritage Sites, {n_parks} national parks "
          f"({sum(1 for w in wonders if w['cells'])} with protected land), {rank.get('university', 0)} universities, "
          f"{rank.get('landmark', 0)} landmarks")

