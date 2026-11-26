"""Military ground in Hungary: OpenStreetMap polygons (Overpass) and the air bases listed in Wikidata.

OSM: every way and relation tagged landuse=military, or military=base/airfield/training_area/range/naval_base.
Multipolygon relations are stitched from their member ways into closed rings. Nothing is filtered here; the builder
drops police and sport sites and merges the parts of one site.

Wikidata: items that are an instance of air base (Q695850) in Hungary (Q28), with their coordinate and ICAO code.
"""

from __future__ import annotations

import csv
import re
import urllib.parse

from ..core.source import Source, SourceInfo
from .osm import LICENSE, load, overpass, ring_area_km2

QUERY = ('(wr["landuse"="military"](area.hu);'
         'wr["military"~"^(base|airfield|training_area|range|naval_base)$"](area.hu););out geom;')
KEEP_TAGS = ("name", "official_name", "alt_name", "operator", "landuse", "military", "aeroway", "icao", "sport",
             "leisure", "building", "access", "barrier", "amenity")


def stitch(ways: list[list[tuple[float, float]]]) -> list[list[tuple[float, float]]]:
    """Join open way segments that share end points into closed rings (a ring is returned without its repeat point)."""
    rings, open_ = [], [list(w) for w in ways if len(w) >= 2]
    while open_:
        cur = open_.pop()
        while cur[0] != cur[-1]:
            for i, w in enumerate(open_):
                if w[0] == cur[-1]:
                    cur += w[1:]
                elif w[-1] == cur[-1]:
                    cur += w[::-1][1:]
                elif w[-1] == cur[0]:
                    cur = w[:-1] + cur
                elif w[0] == cur[0]:
                    cur = w[::-1][:-1] + cur
                else:
                    continue
                open_.pop(i)
                break
            else:
                break  # cannot close: OSM data error; keep what there is (closed implicitly)
        rings.append(cur[:-1] if cur[0] == cur[-1] else cur)
    return [r for r in rings if len(r) >= 3]


class OsmMilitary(Source):
    FILE = "military.json"
    info = SourceInfo(
        id="osm_military",
        title="Military areas (OpenStreetMap)",
        publisher="OpenStreetMap contributors, via the Overpass API",
        homepage="https://wiki.openstreetmap.org/wiki/Key:military",
        license=LICENSE,
        description="Every area mapped in Hungary as military land (landuse=military) or as a military base, airfield, "
        "training area, range or naval base (military=*): outlines with their names and operators. Mapped by "
        "volunteers from imagery and signage; small or sensitive sites can be missing or unnamed.",
        used_for=["Military sites and their areas", "Training areas", "Encampments"],
    )

    def fetch(self, force=False):
        overpass(self, QUERY, self.FILE, force=force)

    def process(self):
        elements, when = load(self.raw_dir / self.FILE)
        out = []
        for e in elements:
            t = e.get("tags", {})
            if e["type"] == "way":
                g = [(p["lon"], p["lat"]) for p in e.get("geometry") or []]
                outer, inner = stitch([g]), []
            elif e["type"] == "relation":
                def ways(role):
                    return [[(p["lon"], p["lat"]) for p in m.get("geometry") or []]
                            for m in e.get("members", []) if m.get("type") == "way" and (m.get("role") or "outer") == role]
                outer, inner = stitch(ways("outer")), stitch(ways("inner"))
            else:
                continue
            if not outer:
                continue
            area = sum(map(ring_area_km2, outer)) - sum(map(ring_area_km2, inner))
            pts = [p for r in outer for p in r]
            out.append({
                "osm": f"{e['type'][0]}{e['id']}",
                "tags": {k: t[k] for k in KEEP_TAGS if k in t},
                "area_km2": round(max(area, 0.0), 4),
                "lon": round(sum(p[0] for p in pts) / len(pts), 5), "lat": round(sum(p[1] for p in pts) / len(pts), 5),
                "outer": [[[round(x, 6), round(y, 6)] for x, y in r] for r in outer],
                "inner": [[[round(x, 6), round(y, 6)] for x, y in r] for r in inner],
            })
        print(f"    {len(out)} military polygons, {sum(p['area_km2'] for p in out):.1f} km² (OSM {when})")
        return {"vintage": f"OpenStreetMap, {when}", "_files": [self.FILE], "snapshot": when, "polygons": out}


class WikidataAirBases(Source):
    QUERY = ("SELECT ?item ?huLabel ?coord ?icao WHERE { ?item wdt:P31 wd:Q695850 ; wdt:P17 wd:Q28 . "
             "OPTIONAL { ?item wdt:P625 ?coord } OPTIONAL { ?item wdt:P239 ?icao } "
             "SERVICE wikibase:label { bd:serviceParam wikibase:language \"hu,en\". ?item rdfs:label ?huLabel } }")
    FILE = "air_bases.csv"
    info = SourceInfo(
        id="wikidata_airbases",
        title="Air bases of Hungary (Wikidata)",
        publisher="Wikidata",
        homepage="https://www.wikidata.org/wiki/Q695850",
        license="CC0 1.0",
        description="Items that are an instance of air base (Q695850) in Hungary (Q28), with their Hungarian name, "
        "coordinate (P625) and ICAO code (P239).",
        used_for=["Air bases"],
    )

    def fetch(self, force=False):
        url = "https://query.wikidata.org/sparql?" + urllib.parse.urlencode({"query": self.QUERY})
        self.download(url, self.FILE, force=force, headers={"Accept": "text/csv"})

    def process(self):
        bases: dict[str, dict] = {}
        with open(self.raw_dir / self.FILE, encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                qid = row["item"].rsplit("/", 1)[-1]
                m = re.match(r"Point\(([-\d.eE]+) ([-\d.eE]+)\)", row.get("coord") or "")
                b = bases.setdefault(qid, {"qid": qid, "name": row["huLabel"], "lon": None, "lat": None, "icao": None})
                if m and b["lon"] is None:
                    b["lon"], b["lat"] = round(float(m[1]), 5), round(float(m[2]), 5)
                if row.get("icao") and not b["icao"]:
                    b["icao"] = row["icao"]
        print(f"    {len(bases)} air bases")
        return {"vintage": "Wikidata (live query)", "_files": [self.FILE], "bases": sorted(bases.values(), key=lambda b: b["qid"])}
