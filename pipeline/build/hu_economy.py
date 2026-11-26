"""The game-concept → Hungarian data mapping, in one place, and the per-settlement economy every builder shares.

Only published figures are used. Money is forints (the "usd" unit key is kept from upstream so the frontend formats
it as money, printed as Ft); farm output stays in euros, as KSH publishes it. Yields:

* Gold        total taxable personal income: SZJA base per resident (2024) × residents (KSH TIMEA, Helységnévtár)
* Food        agricultural standard output, 2020 farm census (KSH TIMEA), in euros
* Production  active enterprises in industry and construction: enterprises per 1,000 residents × their share (2024)
* Science     active enterprises in professional, scientific & technical activities, same way
* Culture     museum and theatre visits (KSH TIMEA)

Jobs by industry: census 2022 publishes them only by county × settlement type (Budapest, cities with county rights,
other towns, villages). A town gets them only when it is alone in its county-and-type group, so the figures are its
own; otherwise they stay null. Counties and the nation use their own published totals.
"""

from __future__ import annotations

from ..core.store import load_interim

# county KSH code → NUTS-3 code used by the census
NUTS3 = {
    "01": "HU110", "02": "HU231", "03": "HU331", "04": "HU332", "05": "HU311", "06": "HU333", "07": "HU211",
    "08": "HU221", "09": "HU321", "10": "HU312", "11": "HU212", "12": "HU313", "13": "HU120", "14": "HU232",
    "15": "HU323", "16": "HU322", "17": "HU233", "18": "HU222", "19": "HU213", "20": "HU223",
}

# industry key (upstream names, so icons and advisors keep working) → (TEÁOR sections, label)
INDUSTRIES = {
    "agriculture": ("A", "Agriculture, forestry & fishing"),
    "mining": ("B", "Mining & quarrying"),
    "manufacturing": ("C", "Manufacturing"),
    "utilities": ("DE", "Energy, water & waste"),
    "construction": ("F", "Construction"),
    "retail": ("G", "Trade & vehicle repair"),
    "transportation": ("H", "Transportation & storage"),
    "accommodation": ("I", "Accommodation & food services"),
    "information": ("J", "Information & communication"),
    "finance": ("K", "Finance & insurance"),
    "real_estate": ("L", "Real estate"),
    "professional": ("M", "Professional, scientific & technical"),
    "admin": ("N", "Administrative & support services"),
    "public_admin": ("O", "Public administration & defence"),
    "education": ("P", "Education"),
    "health": ("Q", "Health & social work"),
    "arts": ("R", "Arts, entertainment & recreation"),
    "other": ("STU", "Other services"),
}

YIELDS = [
    {"key": "food", "icon": "y-food", "emoji": "🌾", "label": "Food", "color": "#7fbf3f", "unit": "eur",
     "industries": [],
     "description": "Agricultural standard output of the farms registered in the settlement, in euros (2020 farm "
                    "census, KSH TIMEA TYWM503)."},
    {"key": "production", "icon": "y-production", "emoji": "⚙️", "label": "Production", "color": "#d9823b",
     "unit": "enterprises", "industries": [],
     "description": "Active enterprises in industry and construction, 2024: KSH's enterprises per 1,000 residents "
                    "(TYWP001) × their industry + construction share (TYWP008 + TYWP009) × residents."},
    {"key": "gold", "icon": "y-gold", "emoji": "💰", "label": "Gold", "color": "#f2c94c", "unit": "usd",
     "industries": [],
     "description": "Total taxable personal income in a year: the personal income tax base per resident (2024, "
                    "KSH TIMEA TYWQ002) × residents (Helységnévtár 2026). Counted where people live, not where they work. "
                    "Income taxed abroad (e.g. cross-border commuters to Austria) is not in the Hungarian tax base."},
    {"key": "science", "icon": "y-science", "emoji": "🔬", "label": "Science", "color": "#4fa3e0", "unit": "enterprises",
     "industries": [],
     "description": "Active enterprises in professional, scientific & technical activities, 2024: KSH's enterprises "
                    "per 1,000 residents (TYWP001) × their share (TYWP011) × residents."},
    {"key": "culture", "icon": "y-culture", "emoji": "🎭", "label": "Culture", "color": "#b07ce0", "unit": "visits",
     "industries": [],
     "description": "Museum visits plus theatre visits in 2024 (KSH TIMEA TYWL008 + TYWL009), where the venue is."},
]


def settlement_type(status: str) -> str:
    """Census settlement type of a Helységnévtár legal status."""
    if status.startswith(("főváros", "fővárosi")):
        return "FV"
    if "megyei jogú" in status:
        return "MJV"
    return "EV" if status == "város" else "K"


def load_economy() -> dict:
    """Per-settlement economy keyed by 5-digit KSH code (Budapest = 13578 = its districts summed).

    Returns {"settlements": {code: row}, "industry": {...}, "census_year": 2022} where a row has name, status, type,
    county fips, population, area, employed, unemployed, census population by year, jobs, yields and indicators.
    """
    hnt = load_interim("ksh_hnt")["settlements"]
    census = load_interim("ksh_census")
    timea = load_interim("ksh_timea")["indicators"]
    c22, c11, c01 = (census["settlements"][y] for y in ("2022", "2011", "2001"))
    industry = census["industry"]
    megye_fips = {name: f for f, name in (
        ("01", "főváros"), ("02", "Baranya"), ("03", "Bács-Kiskun"), ("04", "Békés"), ("05", "Borsod-Abaúj-Zemplén"),
        ("06", "Csongrád-Csanád"), ("07", "Fejér"), ("08", "Győr-Moson-Sopron"), ("09", "Hajdú-Bihar"), ("10", "Heves"),
        ("11", "Komárom-Esztergom"), ("12", "Nógrád"), ("13", "Pest"), ("14", "Somogy"), ("15", "Szabolcs-Szatmár-Bereg"),
        ("16", "Jász-Nagykun-Szolnok"), ("17", "Tolna"), ("18", "Vas"), ("19", "Veszprém"), ("20", "Zala"))}

    def tv(code: str, ind: str):
        return timea[ind]["values"].get(code[:4])

    def census_sum(table, codes, key):
        vals = [table.get(c, {}).get(key) for c in codes]
        return None if any(v is None for v in vals) else sum(vals)

    districts = [s["code"] for s in hnt if s["status"] == "fővárosi kerület"]
    group_size: dict = {}
    for s in hnt:
        if s["status"] != "fővárosi kerület":
            k = ("01" if s["code"] == "13578" else megye_fips[s["megye"]], settlement_type(s["status"]))
            group_size[k] = group_size.get(k, 0) + 1
    rows = {}
    for s in hnt:
        if s["status"] == "fővárosi kerület":
            continue
        code = s["code"]
        members = districts if code == "13578" else [code]
        fips = "01" if code == "13578" else megye_fips[s["megye"]]
        typ = settlement_type(s["status"])
        pop = {}
        for y, t in (("2001", c01), ("2011", c11), ("2022", c22)):
            m, f = census_sum(t, members, "M"), census_sum(t, members, "F")
            pop[y] = None if m is None or f is None else m + f
        emp = census_sum(c22, members, "EMP")
        # the published county-and-type figures are this town's own only when it is alone in that group
        mix = industry.get(f"{NUTS3[fips]}|{typ}") if group_size[(fips, typ)] == 1 else None
        jobs = jobs_of(mix)
        income = tv(code, "TYWQ002")
        farm = tv(code, "TYWM503")
        culture = [tv(code, "TYWL008"), tv(code, "TYWL009")]
        firms = tv(code, "TYWP001")

        def enterprises(*shares):
            v = [tv(code, k) for k in shares]
            if firms is None or not s["population"] or any(x is None for x in v):
                return None
            return round(firms * s["population"] / 1000 * sum(v) / 100)

        rows[code] = {
            "code": code, "name": s["name"], "status": s["status"], "type": typ, "fips": fips,
            "members": members, "population": s["population"] or None, "area_km2": s["area_km2"],
            "own_census_group": mix is not None,  # its county-and-type census rows are its own figures
            "employed": emp, "unemployed": census_sum(c22, members, "UNE"), "census_pop": pop,
            "jobs": jobs,
            "income_per_capita": None if income is None else income * 1000,
            "yields": {
                "food": None if farm is None else farm * 1000,
                "production": enterprises("TYWP008", "TYWP009"),
                "gold": None if income is None or not s["population"] else income * 1000 * s["population"],
                "science": enterprises("TYWP011"),
                "culture": None if all(v is None for v in culture) else sum(v or 0 for v in culture),
            },
            "census": {k: census_sum(c22, members, k) for k in (
                "LISK1", "LISK2", "LISK3", "LISK4", "LISK5", "RE_C", "RE_CA", "RE_LU", "RE_OC", "RE_CD", "RE_J",
                "RE_OCD", "RE_NOT", "RE_NA", "DIGI0", "DIGI1", "DIGI2", "DIGI3", "MY_GE65", "FY_GE65")},
            "indicators": {k: tv(code, k) for k in timea},
        }
    return {"settlements": rows, "industry": industry, "census_year": 2022}


def jobs_of(mix: dict | None) -> dict:
    """Industry jobs from a published census row ({section: employed}); null where a section is missing."""
    out = {}
    for key, (secs, _) in INDUSTRIES.items():
        part = [None if mix is None else mix.get(sec) for sec in secs]
        out[key] = None if any(p is None for p in part) else round(sum(part))
    return out


def sum_rows(rows: list[dict], mix: dict | None = None) -> dict:
    """Totals of several settlements (a county, the nation), same keys as a settlement row. Jobs come from the
    area's own published census row (`mix`), never from summing towns."""
    def add(vals):
        vals = [v for v in vals if v is not None]
        return sum(vals) if vals else None

    pop = add(r["population"] for r in rows)
    gold = add(r["yields"]["gold"] for r in rows)
    return {
        "population": pop,
        "employed": add(r["employed"] for r in rows),
        "unemployed": add(r["unemployed"] for r in rows),
        "census_pop": {y: add(r["census_pop"][y] for r in rows) for y in ("2001", "2011", "2022")},
        "jobs": jobs_of(mix),
        "yields": {y["key"]: add(r["yields"][y["key"]] for r in rows) for y in YIELDS},
        "income_per_capita": gold / pop if gold and pop else None,
    }


def panel(row: dict) -> dict:
    """The economic fields every city / county / nation record shares (DATA_CONTRACTS cities.json shape)."""
    emp, une = row["employed"], row["unemployed"]
    p11, p22 = row["census_pop"]["2011"], row["census_pop"]["2022"]
    return {
        "population": row["population"],
        "employed": emp,
        "yields": row["yields"],
        "jobs": row["jobs"],
        "median_income": None if row["income_per_capita"] is None else round(row["income_per_capita"]),
        "median_rent": None,
        "home_value": None,
        "unemployment": round(une / (emp + une), 4) if emp and une is not None else None,
        "rent_burden": None,
        "growth": round(p22 / p11 - 1, 4) if p11 and p22 else None,
        "growth_years": [2011, 2022],
        "pop_series": {y: v for y, v in row["census_pop"].items()},
    }
