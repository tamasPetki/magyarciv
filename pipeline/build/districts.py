"""Districts (districts.json): each town's real specialisation as strategy-game districts.

Hungary publishes no settlement-level jobs by industry, but KSH publishes, for every settlement, the number of active
enterprises per 1,000 residents and their split by sector (TIMEA TYWP001, TYWP007–TYWP011, 2024). A district appears
when the town's share of enterprises in that sector is at least MIN_LQ × the national share and it has at least
MIN_COUNT such enterprises. The Theater square uses museum and theatre visits per resident instead; the Government
plaza marks the county seats and the capital (a legal status, not a statistic).
"""

from __future__ import annotations

import json

from ..core.paths import WEB_DATA
from ..core.store import load_interim, write_web
from .hu_economy import load_economy

REQUIRES = ["ksh_timea", "ksh_hnt", "ksh_census", "cities.json", "_world", "infrastructure.json", "resources.json"]
PRODUCES = ["districts.json"]

MIN_LQ, MIN_COUNT, MAX_PER_CITY = 1.25, 20, 5
CULTURE_MIN_LQ, CULTURE_MIN_VISITS = 2.0, 20000

# id, name, colour, icon, TIMEA share codes, badge label, description
SECTORS = [
    ("industrial_zone", "Industrial zone", "#c0603a", "i-manufacturing", ("TYWP008",), "Factory town",
     "Industrial enterprises (manufacturing, mining, energy, water)."),
    ("campus", "Campus", "#4a7bd0", "y-science", ("TYWP011",), "Knowledge town",
     "Professional, scientific and technical enterprises (engineering, research, law, consulting…)."),
    ("commercial_hub", "Commercial hub", "#c9a23a", "i-finance", ("TYWP010",), "Market town",
     "Trade enterprises (wholesale, retail, vehicle trade and repair)."),
    ("farmstead", "Farmland", "#6c9a3a", "y-food", ("TYWP007",), "Farm town",
     "Agricultural, forestry and fishing enterprises."),
]
PLANT_MW = 100  # power plants that make a Power station district
POWER_BADGE_MW = 500  # …and the "Power town" badge
CATALOG_EXTRA = [
    {"id": "harbor", "name": "Harbor", "color": "#2f7fb8", "icon": "i-transportation", "unit": "tonnes",
     "badge": {"id": "maritime", "label": "Port town"},
     "description": "A river port whose cargo KSH publishes (sza0011): Csepel, Baja, Győr-Gönyű.", "caveat": None},
    {"id": "aerodrome", "name": "Aerodrome", "color": "#6a8ad0", "icon": "i-transportation", "unit": "passengers",
     "badge": {"id": "aviation", "label": "Air hub"},
     "description": "An airport with published passenger numbers (Eurostat): Budapest and Debrecen.", "caveat": None},
    {"id": "aqueduct", "name": "Power station", "color": "#3fa7d6", "icon": "i-utilities", "unit": "MW",
     "badge": {"id": "utility", "label": "Power town"},
     "description": f"Power plants of {PLANT_MW} MW or more (capacity as tagged in OpenStreetMap).", "caveat": None},
    {"id": "theater_square", "name": "Theater square", "color": "#b07ce0", "icon": "i-arts", "unit": "visits",
     "badge": {"id": "cultural", "label": "Culture town"},
     "description": "Museum and theatre visits (KSH TIMEA TYWL008 + TYWL009, 2024).", "caveat": None},
    {"id": "government_plaza", "name": "Government plaza", "color": "#7a8aa8", "icon": "i-public_admin", "unit": "",
     "badge": {"id": "governmental", "label": "Capital city"},
     "description": "Seat of a county government (megyeszékhely) or the national capital.", "caveat": None},
]
RULE_TEXT = (f"A district appears when the town's share of active enterprises in its sector is at least {MIN_LQ}× the "
             f"national share and the town has at least {MIN_COUNT} such enterprises (KSH TIMEA, 2024). The Theater "
             f"square needs museum and theatre visits per resident at least {CULTURE_MIN_LQ}× the national rate and "
             f"{CULTURE_MIN_VISITS:,} visits. County seats and the capital get a Government plaza; towns with a published port, an "
             f"airport with published passengers, or {PLANT_MW} MW+ of power plants get a Harbor, Aerodrome or Power station. Districts are ranked "
             "by how far they are above the national norm (value − value ÷ ratio); up to "
             f"{MAX_PER_CITY}. The town's badge is its strongest district; Budapest is the Capital city. KSH counts "
             "enterprises, not their size: one large factory (Audi in Győr, Mercedes in Kecskemét) counts as one "
             "enterprise, so big-employer towns can look diversified. Wineries are manufacturing, so wine towns "
             "can read as Factory towns.")


def build() -> None:
    rows = load_economy()["settlements"]
    cities = json.loads((WEB_DATA / "cities.json").read_text("utf-8"))

    def count(r, codes):
        firms, pop = r["indicators"].get("TYWP001"), r["population"]
        shares = [r["indicators"].get(c) for c in codes]
        if firms is None or not pop or any(s is None for s in shares):
            return None
        return firms * pop / 1000 * sum(shares) / 100

    def total(r):
        firms, pop = r["indicators"].get("TYWP001"), r["population"]
        return None if firms is None or not pop else firms * pop / 1000

    # national shares from the sums over every settlement
    nat_total = sum(t for r in rows.values() if (t := total(r)) is not None)
    nat_share = {sid: sum(c for r in rows.values() if (c := count(r, codes)) is not None) / nat_total
                 for sid, _n, _c, _i, codes, _b, _d in SECTORS}
    nat_pop = sum(r["population"] or 0 for r in rows.values())
    nat_culture = sum(r["yields"]["culture"] or 0 for r in rows.values()) / nat_pop

    # facility districts: published facts about each town (ports, airports, big power plants)
    world = load_interim("_world")
    codes, county = world["counties"], world["county"]
    city_ids = {c["id"] for c in cities}

    def town_of_cell(cell):
        if cell is None or cell < 0 or county[cell] < 0:
            return None
        code = codes[county[cell]]
        return code if code in city_ids else ("13578" if code not in rows else None)

    infra = json.loads((WEB_DATA / "infrastructure.json").read_text("utf-8"))
    res = json.loads((WEB_DATA / "resources.json").read_text("utf-8"))
    facility: dict[str, list] = {}
    for p in infra.get("ports", []):
        if (t := town_of_cell(p.get("cell"))) and p.get("tonnes"):
            facility.setdefault(t, []).append({"id": "harbor", "lq": None, "emp": p["tonnes"], "share": None, "strength": None,
                                               "via": "facility", "reason": f"{p['name']}: {p['tonnes']:,} t of cargo in {p.get('year', '')}"})
    by_name = {c["name"]: c["id"] for c in cities}
    for a_ in infra.get("airports", []):
        # the town the airport is named after and filed under (Liszt Ferenc lies on the Budapest–Vecsés border)
        named = next((by_name[w] for w in (a_["name"].split()[0], a_.get("city")) if w in by_name), None)
        if (t := named or town_of_cell(a_.get("cell"))) and a_.get("passengers"):
            facility.setdefault(t, []).append({"id": "aerodrome", "lq": None, "emp": a_["passengers"], "share": None, "strength": None,
                                               "via": "facility", "reason": f"{a_['name']}: {a_['passengers']:,} passengers in {a_.get('year', '')}"})
    plants: dict[str, float] = {}
    pnames: dict[str, list] = {}
    for it in res.get("items", []):
        if it["type"] not in ("coal_mine", "quarry", "oil") and (it.get("value") or 0) >= PLANT_MW:
            if t := (it.get("cbsa") or town_of_cell(it.get("cell"))):
                plants[t] = plants.get(t, 0) + it["value"]
                pnames.setdefault(t, []).append(it["name"])
    for t, v in plants.items():
        facility.setdefault(t, []).append({"id": "aqueduct", "lq": None, "emp": round(v), "share": None, "strength": None,
                                           "via": "facility", "reason": f"{', '.join(pnames[t][:3])}: {round(v):,} MW"})

    out = {}
    for c in cities:
        r = rows[c["id"]]
        tot = total(r)
        if tot is None:
            out[c["id"]] = None
            continue
        ds = []
        for sid, name, _col, _icon, codes, _badge, _desc in SECTORS:
            n = count(r, codes)
            if n is None:
                continue
            share = n / tot
            lq = share / nat_share[sid]
            if lq >= MIN_LQ and n >= MIN_COUNT:
                ds.append({"id": sid, "lq": round(lq, 2), "emp": round(n), "share": round(share, 3),
                           "strength": round(n - n / lq), "via": "broad"})
        cult = r["yields"]["culture"]
        if cult and r["population"]:
            lq = cult / r["population"] / nat_culture
            if lq >= CULTURE_MIN_LQ and cult >= CULTURE_MIN_VISITS:
                ds.append({"id": "theater_square", "lq": round(lq, 2), "emp": round(cult), "share": None,
                           "strength": round(cult - cult / lq), "via": "broad"})
        ds.sort(key=lambda d: -d["lq"])
        seat = "megyeszékhely" in r["status"] or c["capital"]
        if seat:
            ds.insert(0 if c["capital"] else len(ds), {"id": "government_plaza", "lq": None, "emp": None, "share": None,
                                                       "strength": None, "via": "status",
                                                       "reason": "Capital of Hungary" if c["capital"] else "County seat"})
        ds += facility.get(c["id"], [])
        ds = ds[:MAX_PER_CITY]
        badge = None
        if c["capital"]:
            badge = {"id": "governmental", "label": "Capital city", "district": "government_plaza", "basis": "status",
                     "text": "Seat of the national government"}
        elif ranked := [d for d in ds if d["lq"] is not None]:
            top = max(ranked, key=lambda d: d["lq"])
            label = next((b for sid, _n, _c, _i, _codes, b, _d in SECTORS if sid == top["id"]), "Culture town")
            what = "museum and theatre visits per resident" if top["id"] == "theater_square" else "share of enterprises"
            badge = {"id": top["id"], "label": label, "district": top["id"], "basis": "ksh",
                     "text": f"{top['lq']:.1f}× the national {what}"}
        if badge is None and (fac := [d for d in ds if d["via"] == "facility" and (d["id"] != "aqueduct" or (d["emp"] or 0) >= POWER_BADGE_MW)]):
            top = max(fac, key=lambda d: {"harbor": 0, "aerodrome": 1, "aqueduct": 2}[d["id"]] if d["id"] != "aqueduct" else (d["emp"] or 0) / 100)
            label = {"harbor": "Port town", "aerodrome": "Air hub", "aqueduct": "Power town"}[top["id"]]
            badge = {"id": top["id"], "label": label, "district": top["id"], "basis": "facility", "text": top["reason"]}
        out[c["id"]] = {"emp": round(tot), "districts": ds, "badge": badge}

    catalog = [{"id": sid, "name": name, "color": col, "icon": icon, "unit": "enterprises",
                "badge": {"id": sid, "label": badge}, "description": desc, "caveat": None}
               for sid, name, col, icon, _codes, badge, desc in SECTORS] + CATALOG_EXTRA
    write_web("districts.json", {
        "version": 1, "vintage": "KSH TIMEA 2024 (active enterprises by sector; museum and theatre visits)", "year": 2024,
        "sources": ["ksh_timea", "ksh_hnt"], "unit": "enterprises",
        "rule": {"min_lq": MIN_LQ, "min_count": MIN_COUNT, "max_per_city": MAX_PER_CITY, "text": RULE_TEXT},
        "catalog": catalog,
        "national": {"emp": round(nat_total), "shares": {k: round(v, 4) for k, v in nat_share.items()}},
        "cities": out,
    })
    n = sum(1 for v in out.values() if v and v["districts"])
    print(f"    {n} of {len(out)} towns with at least one district")
