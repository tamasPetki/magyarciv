"""Wonders of Hungary: the raw material for wonders.json (see pipeline/build/wonders.py for the selection rules).

* unesco_whc          – UNESCO World Heritage List records for Hungary (UNESCO open data portal, CC BY-SA 4.0).
* wd_national_parks   – Hungary's national parks in Wikidata: centre point, area, founding year (CC0).
* osm_national_parks  – the parks' outlines in OpenStreetMap (Overpass, ODbL), for the protected land on the map.
* oh_fir_students     – students per higher-education institution, autumn 2025/26 (Oktatási Hivatal, FIR).
* wd_landmarks        – Wikidata items in Hungary with a coordinate and 15+ Wikipedia language editions (CC0).

process() keeps only what the builder needs: per-institution student totals (not the 320,000-row FIR file), the
landmark candidates' labels, classes and sitelink counts.
"""

from __future__ import annotations

import csv
import json
import re
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile

from ..core.source import Source, SourceInfo
from .osm import LICENSE as OSM_LICENSE, load, overpass

SPARQL = "https://query.wikidata.org/sparql?"
WD_LICENSE = "CC0 1.0"


def _sparql(source: Source, query: str, file: str, force: bool):
    return source.download(SPARQL + urllib.parse.urlencode({"query": query}), file, force=force,
                           headers={"Accept": "text/csv"})


def _qid(uri: str) -> str:
    return uri.rsplit("/", 1)[-1]


def _point(wkt: str):
    m = re.match(r"Point\(([-\d.eE]+) ([-\d.eE]+)\)", wkt or "")
    return [round(float(m[1]), 5), round(float(m[2]), 5)] if m else None


# ---------------------------------------------------------------------------------------------- UNESCO


class UnescoWhc(Source):
    URL = ("https://data.unesco.org/api/explore/v2.1/catalog/datasets/whc001/records?limit=100"
           "&refine=states_names%3AHungary")
    FILE = "whc_hungary.json"
    info = SourceInfo(
        id="unesco_whc",
        title="World Heritage List: sites in Hungary",
        publisher="UNESCO World Heritage Centre, via the UNESCO open data portal (dataset whc001)",
        homepage="https://data.unesco.org/explore/dataset/whc001/",
        license="CC BY-SA 4.0 (UNESCO)",
        description="Every World Heritage property that lists Hungary as a State Party: official English name, year "
        "of inscription, category, area in hectares and the coordinates of each component.",
        used_for=["World Heritage Sites (wonders)"],
    )

    def fetch(self, force=False):
        self.download(self.URL, self.FILE, force=force)

    def process(self):
        recs = json.loads((self.raw_dir / self.FILE).read_text("utf-8"))["results"]
        sites = []
        for r in recs:
            comps = json.loads(r["components_list"]) if isinstance(r.get("components_list"), str) else r.get("components_list") or []
            sites.append({
                "id_no": str(r["id_no"]), "name": r["name_en"], "inscribed": int(str(r["date_inscribed"])[:4]),
                "extended": r.get("secondary_dates"), "category": r["category"],
                "area_ha": r.get("area_hectares"), "states": r.get("states_names") or [],
                "transboundary": str(r.get("transboundary")).lower() == "true", "danger": str(r.get("danger")).lower() == "true",
                "centre": [r["geo_point_2d"]["lon"], r["geo_point_2d"]["lat"]] if r.get("geo_point_2d") else None,
                "components": [{"name": re.sub(r"<[^>]+>", "", c["name"]), "ref": c.get("ref"),
                                "lonlat": [c["longitude"], c["latitude"]]} for c in comps],
            })
        print(f"    {len(sites)} World Heritage properties")
        return {"vintage": "UNESCO World Heritage List (open data portal, live)", "_files": [self.FILE], "sites": sites}


# ---------------------------------------------------------------------------------------------- national parks


class WikidataNationalParks(Source):
    QUERY = ("SELECT ?item ?huLabel ?coord ?area ?areaUnit ?inception WHERE { ?item wdt:P31 ?class ; wdt:P17 wd:Q28 . "
             "?class wdt:P279* wd:Q46169 . OPTIONAL{?item wdt:P625 ?coord} "
             "OPTIONAL{?item p:P2046/psv:P2046 [wikibase:quantityAmount ?area; wikibase:quantityUnit ?areaUnit]} "
             "OPTIONAL{?item wdt:P571 ?inception} "
             'SERVICE wikibase:label { bd:serviceParam wikibase:language "hu,en". ?item rdfs:label ?huLabel } }')
    FILE = "national_parks.csv"
    UNIT_KM2 = {"Q35852": 0.01, "Q712226": 1.0}  # hectare, square kilometre
    info = SourceInfo(
        id="wd_national_parks",
        title="National parks of Hungary (Wikidata)",
        publisher="Wikidata",
        homepage="https://www.wikidata.org/wiki/Q46169",
        license=WD_LICENSE,
        description="Items that are an instance of national park (Q46169 or a subclass) in Hungary (Q28): name, "
        "coordinate (P625), area (P2046) and inception (P571).",
        used_for=["National parks (wonders)"],
    )

    def fetch(self, force=False):
        _sparql(self, self.QUERY, self.FILE, force)

    def process(self):
        parks: dict[str, dict] = {}
        with open(self.raw_dir / self.FILE, encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                p = parks.setdefault(_qid(row["item"]), {"qid": _qid(row["item"]), "name": row["huLabel"], "points": [],
                                                         "area_km2": None, "founded": None})
                pt = _point(row["coord"])
                if pt and pt not in p["points"]:
                    p["points"].append(pt)
                k = self.UNIT_KM2.get(_qid(row.get("areaUnit") or ""))
                if row.get("area") and k is not None and p["area_km2"] is None:
                    p["area_km2"] = round(float(row["area"]) * k, 2)
                if row.get("inception") and p["founded"] is None:
                    p["founded"] = int(row["inception"][:4])
        out = sorted(parks.values(), key=lambda p: p["qid"])
        print(f"    {len(out)} national parks")
        return {"vintage": "Wikidata (live query)", "_files": [self.FILE], "parks": out}


def stitch(ways: list[list[tuple]]) -> list[list[tuple]]:
    """Join open way segments that share end points into closed rings."""
    rings, rest = [], [list(w) for w in ways if len(w) >= 2]
    while rest:
        cur = rest.pop()
        while cur[0] != cur[-1]:
            for i, w in enumerate(rest):
                if w[0] == cur[-1]:
                    cur += w[1:]
                elif w[-1] == cur[-1]:
                    cur += w[::-1][1:]
                else:
                    continue
                rest.pop(i)
                break
            else:
                break  # cannot close (data error): keep it as an implicitly closed ring
        rings.append(cur[:-1] if cur[0] == cur[-1] else cur)
    return [r for r in rings if len(r) >= 3]


def thin(ring: list[tuple], step: float = 0.002) -> list[list[float]]:
    """Drop vertices closer than `step` degrees (~150-200 m) to the last kept one: plenty for 3 km hexes."""
    out = [ring[0]]
    for p in ring[1:]:
        if abs(p[0] - out[-1][0]) + abs(p[1] - out[-1][1]) >= step:
            out.append(p)
    return [[round(x, 4), round(y, 4)] for x, y in out]


class OsmNationalParks(Source):
    # OSM relation id → Wikidata item of the ten national parks (two relations carry no wikidata tag).
    RELATIONS = {377923: "Q855548", 1319262: "Q897623", 6106836: "Q543703", 6503266: "Q61757", 7409332: "Q516668",
                 9452058: "Q922898", 9581763: "Q897349", 22232005: "Q897334", 19279603: "Q789225", 21856012: "Q386630"}
    FILE = "national_park_boundaries.json"
    info = SourceInfo(
        id="osm_national_parks",
        title="National park boundaries (OpenStreetMap)",
        publisher="OpenStreetMap contributors, via the Overpass API",
        homepage="https://www.openstreetmap.org/",
        license=OSM_LICENSE,
        description="The outlines of Hungary's ten national parks as mapped in OpenStreetMap (one boundary relation "
        "each). Used only to shade the hexes a park covers; areas come from Wikidata.",
        used_for=["Protected land of the national parks"],
    )

    def fetch(self, force=False):
        overpass(self, f"rel(id:{','.join(map(str, self.RELATIONS))});out geom;", self.FILE, force=force)

    def process(self):
        elements, when = load(self.raw_dir / self.FILE)
        out = []
        for e in elements:
            if e["type"] != "relation":
                continue
            t = e.get("tags", {})
            outer = [[(p["lon"], p["lat"]) for p in m["geometry"]] for m in e.get("members", [])
                     if m.get("type") == "way" and m.get("role") in ("outer", "") and m.get("geometry")]
            inner = [[(p["lon"], p["lat"]) for p in m["geometry"]] for m in e.get("members", [])
                     if m.get("type") == "way" and m.get("role") == "inner" and m.get("geometry")]
            out.append({"osm": e["id"], "name": t.get("name"), "wikidata": self.RELATIONS.get(e["id"]),
                        "outer": [thin(r) for r in stitch(outer)], "inner": [thin(r) for r in stitch(inner)]})
        if not out:
            raise ValueError(f"{self.FILE}: no park relations (an empty Overpass answer?); delete it and fetch again")
        for p in out:
            tag = next(e.get("tags", {}).get("wikidata") for e in elements if e["id"] == p["osm"])
            if tag and tag != p["wikidata"]:
                raise ValueError(f"OSM relation {p['osm']} is tagged {tag}, expected {p['wikidata']}")
        print(f"    {len(out)} of {len(self.RELATIONS)} park boundaries (OSM {when})")
        return {"vintage": f"OpenStreetMap, {when}", "_files": [self.FILE], "snapshot": when, "parks": out}


# ---------------------------------------------------------------------------------------------- universities


def iter_xlsx(path, wanted: list[str]):
    """Stream a one-sheet .xlsx: yields {header: text} for the `wanted` headers (row 1 must contain all of them).

    Uses iterparse and clears what it has read, so a sheet of hundreds of MB stays in little memory (only the shared
    strings are kept).
    """
    m = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            with z.open("xl/sharedStrings.xml") as f:
                for _ev, el in ET.iterparse(f):
                    if el.tag == f"{m}si":
                        shared.append("".join(t.text or "" for t in el.iter(f"{m}t")))
                        el.clear()
        sheets = sorted(n for n in z.namelist() if re.fullmatch(r"xl/worksheets/sheet\d+\.xml", n))
        if len(sheets) != 1:
            raise ValueError(f"{path.name}: expected one worksheet, found {sheets}")
        cols: dict[str, str] | None = None
        with z.open(sheets[0]) as f:
            parent = None
            for ev, el in ET.iterparse(f, events=("start", "end")):
                if ev == "start":
                    if el.tag == f"{m}sheetData":
                        parent = el
                    continue
                if el.tag != f"{m}row":
                    continue
                row = {}
                for c in el.iter(f"{m}c"):
                    col = re.match(r"[A-Z]+", c.get("r")).group()
                    if cols is not None and col not in cols:
                        continue
                    v = c.find(f"{m}v")
                    if c.get("t") == "s" and v is not None:
                        row[col] = shared[int(v.text)]
                    elif c.get("t") == "inlineStr":
                        row[col] = "".join(t.text or "" for t in c.iter(f"{m}t"))
                    else:
                        row[col] = v.text if v is not None else ""
                if parent is not None:
                    parent.clear()  # drop the rows read so far
                if cols is None:
                    by_name = {v.strip(): k for k, v in row.items()}
                    missing = [h for h in wanted if h not in by_name]
                    if missing:
                        raise ValueError(f"{path.name}: header row lacks {missing}; it has {sorted(by_name)}")
                    cols = {by_name[h]: h for h in wanted}
                    continue
                yield {cols[k]: v for k, v in row.items()}


class FirStudents(Source):
    URL = "https://firstat.oh.gov.hu/storage/Hallgat%C3%B3_202521.xlsx"
    FILE = "Hallgato_202521.xlsx"
    TERM = "2025/26 autumn semester"
    CODE, NAME, SEAT, COUNT = ("Intézmény kód", "Intézmény név", "Intézmény székhely település név",
                               "Hallgatók statisztikai száma")
    info = SourceInfo(
        id="oh_fir_students",
        title="Students in higher education by institution, 2025/26 autumn (FIR)",
        publisher="Oktatási Hivatal (Educational Authority), Felsőoktatási Információs Rendszer (FIR) statistics",
        homepage="https://firstat.oh.gov.hu/",
        license="© Oktatási Hivatal; figures cited with attribution (Forrás: Oktatási Hivatal, FIR)",
        description="The FIR student statistics for the 2025/26 autumn semester (file Hallgató_202521.xlsx). Summed "
        "here into one total per institution: the statistical number of students (Hallgatók statisztikai száma), "
        "with the institution's name and seat. Only these totals are kept, not the file's rows.",
        used_for=["Universities (wonders)"],
    )

    def fetch(self, force=False):
        self.download(self.URL, self.FILE, force=force, expect_binary=True)

    def process(self):
        inst: dict[str, dict] = {}
        rows = 0
        for r in iter_xlsx(self.raw_dir / self.FILE, [self.CODE, self.NAME, self.SEAT, self.COUNT]):
            code = (r.get(self.CODE) or "").strip()
            if not code:
                continue
            rows += 1
            i = inst.setdefault(code, {"code": code, "name": (r.get(self.NAME) or "").strip(),
                                       "seat": (r.get(self.SEAT) or "").strip(), "students": 0.0})
            try:
                i["students"] += float(r.get(self.COUNT) or 0)
            except ValueError:
                raise ValueError(f"{self.FILE}: non-numeric {self.COUNT!r}: {r.get(self.COUNT)!r}") from None
        out = sorted(inst.values(), key=lambda i: -i["students"])
        for i in out:
            i["students"] = round(i["students"], 1) if i["students"] % 1 else int(i["students"])
        print(f"    {len(out)} institutions from {rows:,} rows; largest {out[0]['name']} {out[0]['students']:,}")
        return {"vintage": f"Oktatási Hivatal FIR, {self.TERM}", "_files": [self.FILE], "term": self.TERM,
                "rows": rows, "institutions": out}


# ---------------------------------------------------------------------------------------------- landmarks


class WikidataLandmarks(Source):
    MIN_SITELINKS = 15
    QUERY = ("SELECT ?item ?huLabel ?enLabel ?coord ?sl ?class ?classLabel WHERE { { SELECT ?item ?sl "
             "(SAMPLE(?c) AS ?coord) WHERE { ?item wdt:P17 wd:Q28 ; wdt:P625 ?c ; wikibase:sitelinks ?sl . "
             f"FILTER(?sl >= {MIN_SITELINKS}) }} GROUP BY ?item ?sl }} OPTIONAL{{ ?item wdt:P31 ?class . "
             'OPTIONAL{?class rdfs:label ?classLabel FILTER(lang(?classLabel)="en")} } '
             'OPTIONAL{?item rdfs:label ?huLabel FILTER(lang(?huLabel)="hu")} '
             'OPTIONAL{?item rdfs:label ?enLabel FILTER(lang(?enLabel)="en")} }')
    WHS_QUERY = ("SELECT ?item ?whs ?coord ?huLabel ?sl WHERE { ?item wdt:P17 wd:Q28 ; wdt:P757 ?whs ; "
                 "wikibase:sitelinks ?sl . "
                 'OPTIONAL{?item wdt:P625 ?coord} OPTIONAL{?item rdfs:label ?huLabel FILTER(lang(?huLabel)="hu")} }')
    FILE, WHS_FILE = "landmarks.csv", "world_heritage_items.csv"
    info = SourceInfo(
        id="wd_landmarks",
        title="Notable places in Hungary (Wikidata)",
        publisher="Wikidata",
        homepage="https://www.wikidata.org/",
        license=WD_LICENSE,
        description=f"Every Wikidata item in Hungary (P17 = Q28) with a coordinate and articles in at least "
        f"{MIN_SITELINKS} Wikipedia language editions (sitelinks), with its classes (P31), and the items carrying a "
        "World Heritage Site id (P757), with their coordinates.",
        used_for=["Landmarks (wonders)"],
    )

    def fetch(self, force=False):
        _sparql(self, self.QUERY, self.FILE, force)
        _sparql(self, self.WHS_QUERY, self.WHS_FILE, force)

    def process(self):
        items: dict[str, dict] = {}
        with open(self.raw_dir / self.FILE, encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                q = _qid(row["item"])
                it = items.setdefault(q, {"qid": q, "hu": row["huLabel"] or None, "en": row["enLabel"] or None,
                                          "lonlat": _point(row["coord"]), "sitelinks": int(row["sl"]), "classes": [],
                                          "whs": []})
                if row.get("class") and (c := row.get("classLabel") or _qid(row["class"])) not in it["classes"]:
                    it["classes"].append(c)
        whs_items = []
        with open(self.raw_dir / self.WHS_FILE, encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                if (it := items.get(_qid(row["item"]))) and row["whs"] not in it["whs"]:
                    it["whs"].append(row["whs"])
                whs_items.append({"qid": _qid(row["item"]), "whs": row["whs"], "hu": row["huLabel"] or None,
                                  "lonlat": _point(row["coord"]), "sitelinks": int(row["sl"])})
        out = sorted((i for i in items.values() if i["lonlat"]), key=lambda i: (-i["sitelinks"], i["qid"]))
        print(f"    {len(out)} items with {self.MIN_SITELINKS}+ sitelinks")
        return {"vintage": "Wikidata (live query)", "_files": [self.FILE, self.WHS_FILE],
                "min_sitelinks": self.MIN_SITELINKS, "items": out,
                "whs_items": sorted(whs_items, key=lambda i: (i["whs"], i["qid"]))}
