"""City View citizens (citizens.json): each town's people by occupation, age, commuting, education and citizenship.

Age, education, commuting and citizenship are the town's own census 2022 figures (WBS003, WBS026; Budapest = its
districts summed). Occupation (FEOR main groups, WBS014) is published only by county × settlement type, so a town has
a workforce row only when it is alone in its county-and-type group (Budapest and most cities with county rights);
otherwise the row is null. Keys reuse the upstream category ids so the figure art applies.
"""

from __future__ import annotations

import json

from ..core.paths import WEB_DATA
from ..core.store import load_interim, write_web
from .hu_economy import NUTS3, load_economy

REQUIRES = ["ksh_census", "ksh_hnt", "ksh_timea", "cities.json"]
PRODUCES = ["citizens.json"]

FIGURES = {"workforce": 20, "age": 10, "commute": 10}
ROWS = {
    "workforce": ("Employed residents by occupation (FEOR main group)", [
        ("executive", "Managers", "c-executive", ("OC1",)),
        ("engineer", "Professionals", "c-engineer", ("OC2",)),
        ("scholar", "Technicians & associate professionals", "c-scholar", ("OC3",)),
        ("clerk", "Office & administration", "c-clerk", ("OC4",)),
        ("service", "Trade, services & protection (incl. armed forces)", "c-service", ("OC5", "OC0")),
        ("farmer", "Agriculture & forestry", "c-farmer", ("OC6",)),
        ("builder", "Crafts & construction", "c-builder", ("OC7",)),
        ("maker", "Machine operators & elementary jobs", "c-maker", ("OC8", "OC9")),
    ]),
    "age": ("Residents by age", [
        ("child", "Under 20", "c-child", ("Y_LT10", "Y10-19")),
        ("young", "20–39", "c-young", ("Y20-29", "Y30-39")),
        ("midlife", "40–59", "c-midlife", ("Y40-49", "Y50-59")),
        ("elder", "60 and over", "c-elder", ("Y60-69", "Y70-79", "Y80-89", "Y_GE90")),
    ]),
    "commute": ("Employed residents by where they work", [
        ("home", "Works in own settlement", "c-home", ("2_ING_T",)),
        ("transit", "Commutes to another settlement", "c-transit", ("3_ING_T",)),
    ]),
    "education": ("Residents 7+ by highest education", [
        ("less_than_hs", "Primary school or less", "c-no-diploma", ("LISK1", "LISK2")),
        ("high_school", "Vocational qualification", "c-high-school", ("LISK3",)),
        ("some_college", "Secondary-school leaving exam (érettségi)", "c-some-college", ("LISK4",)),
        ("bachelors", "University or college degree", "c-bachelors", ("LISK5",)),
    ]),
    "nativity": ("Residents by citizenship", [
        ("born_in_state", "Hungarian citizens", "c-local", ("NAT",)),
        ("other_state", "Citizens of other EU countries", "c-newcomer", ("EU_FOR",)),
        ("foreign_born", "Citizens of non-EU countries", "c-immigrant", ("NEU",)),
    ]),
}
RULE = {"specialist_high": 1.5, "specialist_low": 0.67, "min_share": 0.01, "max_high": 4, "max_low": 2,
        "text": "A category is a speciality when its share is at least 1.5× (up to 4) or at most 0.67× (up to 2) the "
                "national share; categories under 1% both here and nationally are skipped. Occupations are shown "
                "only where the census publishes them for the town itself."}


def largest_remainder(counts: dict, n: int) -> dict:
    tot = sum(counts.values())
    if tot <= 0:
        return {k: 0 for k in counts}
    raw = {k: v / tot * n for k, v in counts.items()}
    out = {k: int(v) for k, v in raw.items()}
    for k in sorted(raw, key=lambda k: -(raw[k] - out[k]))[: n - sum(out.values())]:
        out[k] += 1
    return out


def make_row(rid: str, get) -> dict | None:
    counts = {}
    for key, _label, _icon, codes in ROWS[rid][1]:
        vals = [get(c) for c in codes]
        if any(v is None for v in vals):
            return None
        counts[key] = round(sum(vals))
    total = sum(counts.values())
    if total <= 0:
        return None
    row = {"total": total, "counts": counts, "shares": {k: round(v / total, 3) for k, v in counts.items()}}
    if rid in FIGURES:
        row["figures"] = largest_remainder(counts, FIGURES[rid])
    if rid == "age":
        row["median"] = None
    if rid == "education":
        row["bachelors_plus"] = row["shares"]["bachelors"]
    if rid == "nativity":
        row["foreign_born"] = round(1 - row["shares"]["born_in_state"], 3)
        row["born_in_state"] = row["shares"]["born_in_state"]
    return row


def specialists(row: dict, nat: dict) -> list:
    hi, lo = [], []
    for rid in ROWS:
        r, n = row.get(rid), nat.get(rid)
        if not r or not n:
            continue
        for k in r["counts"]:
            s, ns = r["counts"][k] / r["total"], n["counts"][k] / n["total"]
            if ns <= 0 or (s < RULE["min_share"] and ns < RULE["min_share"]):
                continue
            ratio = s / ns
            item = {"row": rid, "key": k, "share": round(s, 3), "national": round(ns, 3), "ratio": round(ratio, 2)}
            if ratio >= RULE["specialist_high"]:
                hi.append(item)
            elif ratio <= RULE["specialist_low"]:
                lo.append(item)
    hi.sort(key=lambda x: -x["ratio"])
    lo.sort(key=lambda x: x["ratio"])
    return hi[: RULE["max_high"]] + lo[: RULE["max_low"]]


def build() -> None:
    census = load_interim("ksh_census")
    c22, occ, com = census["settlements"]["2022"], census["occupation"], census["commute"]
    rows = load_economy()["settlements"]
    city_ids = [c["id"] for c in json.loads((WEB_DATA / "cities.json").read_text("utf-8"))]

    def area_row(members, fips, typ, commute_key, own_group=True):
        def cen(code):
            vals = [c22.get(m, {}).get(code) for m in members]
            return None if any(v is None for v in vals) else sum(vals)

        mix = (occ.get(f"{NUTS3[fips]}|{typ}") if own_group else None) if fips else occ.get("HU|HU")

        def work(code):
            return None if not mix else mix.get(code)

        out = {
            "workforce": make_row("workforce", work),
            "age": make_row("age", cen),
            "commute": make_row("commute", lambda k: com.get(commute_key, {}).get(k)),
            "education": make_row("education", cen),
            "nativity": make_row("nativity", cen),
        }
        return out

    national = area_row(["HU"], None, None, "HU")
    national["specialists"] = []
    out = {}
    for cid in city_ids:
        r = rows[cid]
        row = area_row(r["members"], r["fips"], r["type"], cid, r["own_census_group"])
        if not any(row.values()):
            out[cid] = None
            continue
        row["specialists"] = specialists(row, national)
        row["reliable"] = True
        out[cid] = row
    write_web("citizens.json", {
        "version": 1, "vintage": "Census 2022", "year": 2022, "sources": ["ksh_census"],
        "figures": FIGURES,
        "rows": {rid: title for rid, (title, _g) in ROWS.items()},
        "groups": {rid: [{"key": k, "label": lab, "icon": icon, "lines": "+".join(codes)} for k, lab, icon, codes in g]
                   for rid, (_t, g) in ROWS.items()},
        "rule": RULE, "national": national, "cities": out,
    })
    print(f"    {sum(v is not None for v in out.values())} of {len(out)} towns with citizen rows")
