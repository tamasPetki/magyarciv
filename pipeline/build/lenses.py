"""Lenses: one value per hex for each map colouring (lenses.json).

Settlement values are spread to hexes by area: a hex's value is the mean of the settlements under its 7 sample
points (null samples skipped). Budapest's districts each keep their own value where the census has one.
"""

from __future__ import annotations

import subprocess

from ..core.paths import ROOT
from ..core.store import load_interim, write_web
from .hu_economy import load_economy

REQUIRES = ["_world", "ksh_hnt", "ksh_census", "ksh_timea", "wikidata_coords"]
PRODUCES = ["lenses.json", "counties.json"]

GROUPS = [{"id": "people", "name": "People"}, {"id": "prosperity", "name": "Prosperity"},
          {"id": "knowledge", "name": "Knowledge"}, {"id": "faith", "name": "Faith"}, {"id": "land", "name": "Land"}]

FAITH = [  # id, name, colour, census keys
    ("catholic", "Catholic", "#4f7cc0", ("RE_C",)),
    ("reformed", "Reformed (Calvinist)", "#c8643b", ("RE_CA",)),
    ("lutheran", "Lutheran", "#d9b24a", ("RE_LU",)),
    ("other", "Other religion", "#8a5bb5", ("RE_OC", "RE_CD", "RE_J", "RE_OCD")),
    ("none", "No religion", "#7f8c8d", ("RE_NOT",)),
]


def upstream_ramps() -> dict:
    """Colour ramps of the upstream lenses (baseline commit), so colours match the art they were tuned for."""
    import json

    try:
        raw = subprocess.run(["git", "show", "b6508ba:web/data/lenses.json"], cwd=ROOT, capture_output=True, check=True).stdout
        return {l["id"]: l["ramp"] for l in json.loads(raw)["lenses"]}
    except (subprocess.CalledProcessError, FileNotFoundError):
        return {}


def share(num, den):
    return None if num is None or not den else num / den


def percentile_domain(vals, log=False):
    v = sorted(x for x in vals if x is not None and (not log or x > 0))
    if not v:
        return [0, 1]
    lo, hi = v[int(0.02 * (len(v) - 1))], v[int(0.98 * (len(v) - 1))]
    return [lo, hi if hi > lo else lo + 1]


def build() -> None:
    world = load_interim("_world")
    rows = load_economy()["settlements"]
    hnt = {s["code"]: s for s in load_interim("ksh_hnt")["settlements"]}
    census22 = load_interim("ksh_census")["settlements"]["2022"]
    ramps = upstream_ramps()
    codes = world["counties"]  # world county index → settlement / district code

    def row(code):  # a district reads its own census figures, Budapest's TIMEA figures
        return rows.get(code) or rows["13578"]

    def census(code, key):
        return census22.get(code, {}).get(key)

    def cpop(code):
        m, f = census(code, "M"), census(code, "F")
        return None if m is None or f is None else m + f

    def edu(code):
        tot = sum(census(code, k) or 0 for k in ("LISK1", "LISK2", "LISK3", "LISK4", "LISK5"))
        return share(census(code, "LISK5"), tot)

    def digital(code):
        tot = sum(census(code, k) or 0 for k in ("DIGI0", "DIGI1", "DIGI2", "DIGI3"))
        return share(census(code, "DIGI3"), tot)

    def unemployment(code):
        e, u = census(code, "EMP"), census(code, "UNE")
        return None if e is None or u is None else u / (e + u)

    def elderly(code):
        m, f = census(code, "MY_GE65"), census(code, "FY_GE65")
        return None if m is None or f is None else share(m + f, cpop(code))

    def religious(code):
        p, no, na = cpop(code), census(code, "RE_NOT"), census(code, "RE_NA")
        return None if not p or no is None or na is None else 100 * (p - no - na) / p

    def tradition(code):
        counts = [sum(census(code, k) or 0 for k in keys) for *_x, keys in FAITH]
        return None if not any(counts) else max(range(len(FAITH)), key=lambda k: counts[k])

    def growth(code):
        p = row(code)["census_pop"] if code in rows else None
        if p is None:  # a Budapest district
            c11 = load_interim("ksh_census")["settlements"]["2011"].get(code, {})
            p11 = None if c11.get("M") is None else c11["M"] + c11["F"]
            return share(cpop(code), p11) - 1 if p11 and cpop(code) else None
        return share(p["2022"], p["2011"]) - 1 if p["2011"] and p["2022"] else None

    def ind(key):  # TIMEA publishes Budapest as one settlement: its districts get no value of their own
        return lambda code: rows[code]["indicators"].get(key) if code in rows else None

    specs = [
        # id, group, name, icon, emoji, format, scale, unit, higher_is, fn, description, note
        ("density", "people", "Population density", "l-people", "👥", "int", "log", "people / km²", "neutral",
         lambda c: share(hnt[c]["population"], hnt[c]["area_km2"]),
         "Residents per km² (Helységnévtár 2026: population ÷ area).", None),
        ("growth", "people", "Population change 2011–2022", "l-growth", "📈", "float", "linear", "% change since 2011", "good",
         lambda c: None if growth(c) is None else 100 * growth(c), "Census population 2022 ÷ 2011 − 1, in percent.", None),
        ("age", "people", "Aged 65+", "l-age", "👴", "pct", "linear", "share of residents aged 65 or older", "neutral",
         elderly, "Residents aged 65 or older (census 2022).", None),
        ("income", "prosperity", "Taxable income", "l-income", "💵", "usd", "linear", "taxable income per resident, Ft / year",
         "good", lambda c: rows[c]["income_per_capita"] if c in rows else None,
         "Personal income tax base per permanent resident, 2024 (KSH TIMEA TYWQ002).",
         "Counted where people live. Budapest is published as one settlement, so its districts show no value."),
        ("wage", "prosperity", "Average wage", "l-income", "💼", "usd", "linear", "gross monthly wage, Ft", "good",
         ind("TYWN005"), "Average gross monthly wage of full-time employees, by residence, 2025 (KSH TIMEA TYWN005).", None),
        ("poverty", "prosperity", "Unemployment", "l-poverty", "📉", "pct", "linear", "unemployed ÷ (employed + unemployed)",
         "bad", unemployment, "Unemployed share of the active population, census 2022.", None),
        ("enterprises", "prosperity", "Enterprises", "l-home", "🏪", "float", "log", "active enterprises per 1,000 residents",
         "good", ind("TYWP001"), "Active enterprises per 1,000 residents, 2024 (KSH TIMEA TYWP001).", None),
        ("cars", "prosperity", "Cars", "l-commute", "🚗", "float", "linear", "passenger cars per 1,000 residents", "neutral",
         ind("TYWR001"), "Passenger cars per 1,000 residents, 2025 (KSH TIMEA TYWR001).", None),
        ("bachelors", "knowledge", "Degrees", "l-degrees", "🎓", "pct", "linear", "residents 7+ with a university degree",
         "good", edu, "Share with a university or college degree among residents aged 7+ (census 2022).", None),
        ("broadband", "knowledge", "Digital skills", "l-broadband", "💻", "pct", "linear", "residents with high-level digital activity",
         "good", digital, "Share doing high-level digital activities among residents aged 6+ (census 2022).", None),
        ("faith", "faith", "Religious affiliation", "l-faith", "🕍", "float", "linear", "members per 100 residents", "neutral",
         religious, "Residents who name a church or religious community, per 100 (census 2022; non-response counts as none).",
         "Self-declared belonging, not practice; answering was voluntary."),
        ("vineyards", "land", "Vineyards", "l-farmland", "🍇", "pct", "linear", "vineyards' share of farmland", "neutral",
         lambda c: None if ind("TYWM202")(c) is None else ind("TYWM202")(c) / 100,
         "Vineyards' share of the farmland used by farms in the settlement (2020 farm census, KSH TIMEA TYWM202).", None),
    ]

    samples = world["county_samples"]
    lenses = []
    table = {}  # lens id → per-settlement values, for counties.json (the Explorer)
    for lid, group, name, icon, emoji, fmt, scale, unit, higher, fn, desc, note in specs:
        per = [fn(c) for c in codes]
        table[lid] = (per, fmt, unit, higher, name, desc)
        # on the map, a Budapest district without its own figure shows Budapest's published one
        bp = fn("13578")
        per = [bp if v is None and c not in rows else v for v, c in zip(per, codes)]
        values = []
        for smp in samples:
            v = [per[k] for k in smp if k >= 0 and per[k] is not None]
            values.append(None if not v else round(sum(v) / len(v), 4 if fmt == "pct" else 1))
        dom = [0, 100] if lid == "faith" else percentile_domain(values, scale == "log")
        lens = {"id": lid, "group": group, "name": name, "icon": icon, "emoji": emoji, "unit": unit, "format": fmt,
                "scale": scale, "domain": dom, "ramp": ramps.get(lid) or ramps["income"], "higher_is": higher,
                "source": "ksh_timea" if "TIMEA" in desc else "ksh_census", "description": desc, "values": values}
        if note:
            lens["note"] = note
        lenses.append(lens)

    # categorical: largest religious community (or none)
    per = [tradition(c) for c in codes]
    vals = []
    for smp in samples:
        v = [per[k] for k in smp if k >= 0 and per[k] is not None]
        vals.append(None if not v else max(set(v), key=v.count))
    lenses.append({
        "id": "faith_tradition", "group": "faith", "name": "Largest community", "icon": "l-faith-tradition", "emoji": "⛪",
        "unit": "largest religious community (or none)", "format": "category", "scale": "linear",
        "domain": [0, len(FAITH) - 1], "ramp": [f[2] for f in FAITH], "higher_is": "neutral", "source": "ksh_census",
        "categories": [{"id": i, "name": n, "color": col} for i, n, col, _k in FAITH],
        "description": "The largest group among Catholics, Reformed, Lutherans, other religions and people with no "
                       "religion (census 2022); the most common in the hex's samples.",
        "note": "Self-declared belonging, not practice; answering was voluntary.", "values": vals,
    })

    # land cover from the world builder's shares
    pct = world["pct"]
    owner = world["owner"]
    for lid, name, key, icon, emoji in (("forest", "Tree cover", ("forest",), "l-forest", "🌲"),
                                        ("farmland", "Cropland", ("crop", "pasture"), "l-farmland", "🌾"),
                                        ("developed", "Built-up", ("developed",), "l-developed", "🏙️")):
        values = [None if owner[i] < 0 else round(sum(pct[k][i] for k in key) / 100, 2) for i in range(len(owner))]
        lenses.append({"id": lid, "group": "land", "name": name, "icon": icon, "emoji": emoji, "unit": "share of land", "format": "pct",
                       "scale": "linear", "domain": [0, 1], "ramp": ramps.get(lid) or ramps["income"],
                       "higher_is": "neutral", "source": "worldcover",
                       "description": f"{name} share of the hex's land (ESA WorldCover 2021, satellite land cover). "
                                      + ("Tree cover includes orchards, parks and tree lines, so it runs above the "
                                         "official forest share (about 21%)." if lid == "forest" else ""), "values": values})
    write_web("lenses.json", {"vintage": "Census 2022 · KSH TIMEA 2024–2025", "groups": GROUPS, "lenses": lenses})
    write_counties(world, codes, hnt, table, [tradition(c) for c in codes])
    print(f"    {len(lenses)} lenses")


def write_counties(world, codes, hnt, table, traditions) -> None:
    """counties.json: one row per settlement (Budapest: its 23 districts), the Explorer's table. Same values as the
    lenses; land shares are the mean over the settlement's hex samples."""
    from ..core.geo import MapProjection
    from ..core.hexgrid import HexGrid

    grid = HexGrid(**world["grid"])
    proj = MapProjection(**world["projection"])
    pts = load_interim("wikidata_coords")["points"]
    abbr = {s["name"]: s["abbr"] for s in load_interim("hu_boundaries")["states"]} | {"főváros": "BU"}
    import json
    from ..core.paths import WEB_DATA

    city_ids = {c["id"] for c in json.loads((WEB_DATA / "cities.json").read_text("utf-8"))}
    pct, samples = world["pct"], world["county_samples"]
    land: dict[int, list] = {}
    for cell, smp in enumerate(samples):
        for k in smp:
            if k >= 0:
                land.setdefault(k, []).append(cell)

    def land_share(k, keys):
        cells = land.get(k)
        return None if not cells else round(sum(sum(pct[x][c] for x in keys) for c in cells) / len(cells) / 100, 3)

    cols = ["geoid", "name", "state", "population", "land_km2"] + list(table) + ["faith_tradition", "forest", "crop",
                                                                                   "developed", "cbsa", "cell"]
    fields = [
        {"key": "geoid", "label": "KSH code", "format": "text", "higher_is": "neutral", "source": "ksh_hnt", "description": "5-digit KSH settlement code."},
        {"key": "name", "label": "Settlement", "format": "text", "higher_is": "neutral", "source": "ksh_hnt", "description": "Settlement or Budapest district."},
        {"key": "state", "label": "County", "format": "text", "higher_is": "neutral", "source": "ksh_hnt", "description": "County (BU = Budapest)."},
        {"key": "population", "label": "Population", "format": "int", "unit": "residents", "higher_is": "neutral", "source": "ksh_hnt", "description": "Residents on 1 January 2026 (Helységnévtár)."},
        {"key": "land_km2", "label": "Area", "format": "km2", "unit": "km²", "higher_is": "neutral", "source": "ksh_hnt", "description": "Area (Helységnévtár)."},
    ]
    for lid, (_per, fmt, unit, higher, name, desc) in table.items():
        fields.append({"key": lid, "label": name, "format": fmt, "unit": unit, "higher_is": higher,
                       "source": "ksh_timea" if "TIMEA" in desc else "ksh_census", "description": desc})
    fields += [
        {"key": "faith_tradition", "label": "Largest community", "format": "text", "higher_is": "neutral", "source": "ksh_census", "description": "Largest religious community, or none (census 2022)."},
        {"key": "forest", "label": "Tree cover", "format": "pct", "unit": "share of land", "higher_is": "neutral", "source": "worldcover", "description": "Tree-cover share of the land in the settlement's hex samples (ESA WorldCover 2021; includes orchards and parks)."},
        {"key": "crop", "label": "Farmland", "format": "pct", "unit": "share of land", "higher_is": "neutral", "source": "worldcover", "description": "Cropland share of the land in the settlement's hex samples (ESA WorldCover 2021)."},
        {"key": "developed", "label": "Built-up", "format": "pct", "unit": "share of land", "higher_is": "neutral", "source": "worldcover", "description": "Built-up share of the land in the settlement's hex samples (ESA WorldCover 2021)."},
        {"key": "cbsa", "label": "Town", "format": "text", "higher_is": "neutral", "source": "ksh_hnt", "description": "The town (cities.json id) this settlement is, or belongs to (Budapest districts → Budapest)."},
        {"key": "cell", "label": "Hex", "format": "int", "higher_is": "neutral", "source": "ksh_hnt", "description": "A map hex at the settlement's point."},
    ]
    for f in fields:
        f.setdefault("unit", "")
    rows = []
    for k, code in enumerate(codes):
        h = hnt[code]
        x, y = proj(*pts[code])
        cell = grid.cell_at(x, y)
        town = "13578" if h["status"] == "fővárosi kerület" else (code if code in city_ids else None)
        trad = traditions[k]
        rows.append([code, h["name"], abbr.get(h["megye"]), h["population"], round(h["area_km2"], 1)]
                    + [None if table[l][0][k] is None else round(table[l][0][k], 4) for l in table]
                    + [None if trad is None else FAITH[trad][0], land_share(k, ("forest",)), land_share(k, ("crop", "pasture")),
                       land_share(k, ("developed",)), town, cell if cell >= 0 else None])
    write_web("counties.json", {"vintage": "Census 2022 · KSH TIMEA 2024–2025 · Helységnévtár 2026",
                                "fields": fields, "columns": cols, "rows": rows})
