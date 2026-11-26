"""Transport in Hungary: motorways, main rail lines, airports and river ports (OpenStreetMap), airport passengers and
cargo (Eurostat), river-port tonnage (KSH STADAT) and commuting between counties (KSH census 2022).

Hungary publishes no freight origin–destination table and no settlement-to-settlement commuting matrix, so the map's
"trade routes" are the census county-to-county commuting flows.
"""

from __future__ import annotations

import csv
import io
import json
import re
import urllib.parse

from ..core.source import Source, SourceInfo
from .ksh import CENSUS, KSH_LICENSE, _census_version, _ksh_text, _num
from .osm import LICENSE as OSM_LICENSE
from .osm import load, overpass

# ICAO → the name we show. Budapest and Debrecen are the airports Eurostat reports; the other five are regional civil
# airports picked by hand (military airfields and small airstrips are left out).
AIRPORTS = {
    "LHBP": "Budapest Liszt Ferenc", "LHDC": "Debrecen", "LHSM": "Hévíz–Balaton", "LHPR": "Győr-Pér",
    "LHPP": "Pécs-Pogány", "LHUD": "Szeged", "LHNY": "Nyíregyháza",
}
# The ports KSH publishes one by one (sza0011 column header → our id). OSM relation of the port area, where mapped.
PORTS = {
    "Bajai": ("baja", "Baja", None),
    "Csepeli": ("csepel", "Csepel (Budapest)", 1358697),
    "Győr-Gönyű": ("gyor_gonyu", "Győr-Gönyű", 1681397),
}


def _geom(e) -> list:
    return [[round(p["lon"], 5), round(p["lat"], 5)] for p in e.get("geometry") or [] if p]


class OsmTransport(Source):
    info = SourceInfo(
        id="osm_transport",
        title="Motorways, main rail lines, airports and river ports (OpenStreetMap)",
        publisher="OpenStreetMap contributors, via the Overpass API",
        homepage="https://www.openstreetmap.org/",
        license=OSM_LICENSE,
        description="Every motorway and expressway way with an M number (highway=motorway or trunk, ref M0–M86); "
        "every main-line railway (railway=rail, usage=main) with its MÁV line number and electrification tag; "
        "aerodromes with a Hungarian ICAO code (LH..); and the mapped port areas of Csepel and Győr-Gönyű.",
        used_for=["Roads", "Railroads", "Airport and port positions"],
    )
    QUERIES = {
        "roads": ('way["highway"~"^(motorway|trunk)$"]["ref"~"^M[0-9]+"](area.hu);out tags geom qt;', "roads.json"),
        "rail": ('way["railway"="rail"]["usage"="main"](area.hu);out tags geom qt;', "rail.json"),
        "sites": ('(nwr["aeroway"="aerodrome"]["icao"~"^LH"](area.hu);'
                  + "".join(f"rel({p[2]});" for p in PORTS.values() if p[2]) + ");out center tags;", "sites.json"),
    }

    def fetch(self, force=False):
        for body, file in self.QUERIES.values():
            overpass(self, body, file, force=force)

    def process(self):
        roads, when = load(self.raw_dir / "roads.json")
        out_roads = [{"osm": e["id"], "highway": e["tags"]["highway"], "ref": e["tags"].get("ref"),
                      "oneway": e["tags"].get("oneway") == "yes", "geom": _geom(e)}
                     for e in roads if e["type"] == "way" and len(_geom(e)) > 1]
        rail, _ = load(self.raw_dir / "rail.json")
        out_rail = [{"osm": e["id"], "ref": e["tags"].get("ref"), "electrified": e["tags"].get("electrified"),
                     "geom": _geom(e)} for e in rail if e["type"] == "way" and len(_geom(e)) > 1]
        sites, _ = load(self.raw_dir / "sites.json")
        airports, ports = {}, {}
        for e in sites:
            t = e.get("tags", {})
            c = e.get("center") or ({"lat": e["lat"], "lon": e["lon"]} if "lat" in e else None)
            if not c:
                continue
            pt = [round(c["lon"], 5), round(c["lat"], 5)]
            if t.get("aeroway") == "aerodrome" and t.get("icao") in AIRPORTS:
                airports[t["icao"]] = {"osm": f"{e['type'][0]}{e['id']}", "name": t.get("name"), "lonlat": pt}
            elif e["type"] == "relation" and e["id"] in {o for *_x, o in PORTS.values()}:
                ports[str(e["id"])] = {"osm": f"r{e['id']}", "name": t.get("name"), "lonlat": pt}
        missing = sorted(set(AIRPORTS) - set(airports))
        print(f"    {len(out_roads)} road ways, {len(out_rail)} rail ways, {len(airports)} airports"
              f"{' (missing ' + ', '.join(missing) + ')' if missing else ''}, {len(ports)} port areas (OSM {when})")
        return {"vintage": f"OpenStreetMap, {when}", "_files": [f for _, f in self.QUERIES.values()], "snapshot": when,
                "roads": out_roads, "rail": out_rail, "airports": airports, "ports": ports}


EUROSTAT = "https://ec.europa.eu/eurostat/api/dissemination/statistics/1.0/data"


def jsonstat_series(d: dict, dim: str) -> dict:
    """JSON-stat 2.0 → {category of `dim`: {year: value}}; every other dimension must have exactly one category."""
    ids, size = d["id"], d["size"]
    strides = [1] * len(ids)
    for k in range(len(ids) - 2, -1, -1):
        strides[k] = strides[k + 1] * size[k + 1]
    cat = {k: d["dimension"][k]["category"]["index"] for k in ids}
    out: dict = {}
    for code, i in cat[dim].items():
        for year, j in cat["time"].items():
            flat = i * strides[ids.index(dim)] + j * strides[ids.index("time")]
            v = d.get("value", {}).get(str(flat))
            if v is not None:
                out.setdefault(code, {})[year] = v
    return out


class EurostatAirports(Source):
    info = SourceInfo(
        id="eurostat_avia",
        title="Air passengers and freight by reporting airport (avia_paoa, avia_gooa)",
        publisher="Eurostat",
        homepage="https://ec.europa.eu/eurostat/databrowser/view/avia_paoa/default/table",
        license="CC BY 4.0 (© European Union, https://ec.europa.eu/eurostat/about-us/policies/copyright)",
        description="Passengers carried (arriving and departing, all flights) and freight and mail loaded and "
        "unloaded (tonnes) per year at the Hungarian airports Eurostat reports: Budapest Liszt Ferenc and Debrecen.",
        used_for=["Airport passengers and cargo"],
    )
    FILES = {
        "pax": ("avia_paoa", "unit=PAS&tra_meas=PAS_CRD", "avia_paoa.json"),
        "cargo": ("avia_gooa", "unit=T&tra_meas=FRM_LD_NLD", "avia_gooa.json"),
    }

    def fetch(self, force=False):
        airps = "&".join(f"rep_airp=HU_{c}" for c in AIRPORTS)
        for table, q, file in self.FILES.values():
            url = (f"{EUROSTAT}/{table}?format=JSON&lang=EN&freq=A&{q}&schedule=TOTAL&tra_cov=TOTAL&{airps}"
                   "&sinceTimePeriod=2019")
            self.download(url, file, force=force)

    def process(self):
        out = {}
        for key, (_t, _q, file) in self.FILES.items():
            d = json.loads((self.raw_dir / file).read_text("utf-8"))
            for code, series in jsonstat_series(d, "rep_airp").items():
                out.setdefault(code.removeprefix("HU_"), {})[key] = series
        years = sorted({y for a in out.values() for s in a.values() for y in s})
        print(f"    {len(out)} airports reported ({', '.join(sorted(out))}), {years[0]}–{years[-1]}")
        return {"vintage": f"Eurostat avia_paoa / avia_gooa, {years[-1]}", "_files": [f for *_x, f in self.FILES.values()],
                "airports": out}


class KshPorts(Source):
    FILE = "sza0011.csv"
    info = SourceInfo(
        id="ksh_ports",
        title="Inland port cargo by port (STADAT 24.1.1.11)",
        publisher="KSH – Hungarian Central Statistical Office",
        homepage="https://www.ksh.hu/stadat_files/sza/hu/sza0011.html",
        license=KSH_LICENSE,
        description="Cargo loaded and unloaded per year (tonnes) at the three national public ports KSH lists by "
        "name (Baja, Csepel, Győr-Gönyű); all other inland ports are published only as one total.",
        used_for=["River ports"],
    )

    def fetch(self, force=False):
        self.download(f"https://www.ksh.hu/stadat_files/sza/hu/{self.FILE}", self.FILE, force=force)

    def process(self):
        rows = list(csv.reader(io.StringIO(_ksh_text(self.raw_dir / self.FILE)), delimiter=";"))
        head = rows[1]
        cols = {}
        for k, h in enumerate(head):
            for prefix, (pid, *_r) in PORTS.items():
                if h.startswith(prefix):
                    cols[k] = pid
            if h.startswith("Egyéb"):
                cols[k] = "other"
            if h.startswith("Összesen"):
                cols[k] = "total"
        part = None
        out: dict = {}  # port → year → {loaded, unloaded, total}
        for r in rows[2:]:
            if not r or not r[0].strip():
                continue
            label = r[0].strip()
            if not label.isdigit():
                part = {"Berakodott": "loaded", "Kirakodott": "unloaded", "Összes": "total"}[label.split()[0]]
                continue
            for k, pid in cols.items():
                if k < len(r) and (v := _num(r[k])) is not None:
                    out.setdefault(pid, {}).setdefault(label, {})[part] = round(v)
        year = max(y for p in out.values() for y in p)
        print(f"    {len(out)} columns, latest year {year}")
        return {"vintage": f"STADAT 24.1.1.11, {year}", "_files": [self.FILE], "year": int(year),
                "names": {pid: name for pid, name, _o in PORTS.values()},
                "osm": {pid: osm for pid, _n, osm in PORTS.values()}, "ports": out}


class KshCommuting(Source):
    info = SourceInfo(
        id="ksh_commuting",
        title="Employed people by county of residence and of workplace (Census 2022, WBS023)",
        publisher="KSH – Hungarian Central Statistical Office",
        homepage="https://nepszamlalas2022.ksh.hu/adatbazis/",
        license=KSH_LICENSE,
        description="Census 2022 county-to-county matrix of employed people: where they live (county or Budapest) "
        "and where they work (county, Budapest or abroad). It is the finest published origin–destination table: "
        "settlement-to-settlement commuting is not public.",
        used_for=["Commuting routes"],
    )

    @staticmethod
    def _url(v):
        return (f"{CENSUS}/dataflows/WBS023/{v}/d/TIME_PERIOD11:2022,TERUL_GEO3,TERUL_TELTIP2:HU,NEME_SEX:TOTAL,"
                "KEV_AGE_FOGL_MUNK:TOTAL,BISKV15_V1:TOTAL,TERUL_GEO_H,ING_5:TOTAL")

    def fetch(self, force=False):
        v = _census_version(self)
        self.download(self._url(v), f"{v}/WBS023.json", force=force)

    def process(self):
        v = json.loads((self.raw_dir / "version.json").read_text("utf-8"))["version"]
        flows: dict = {}  # residence NUTS3 → workplace (NUTS3 | "abroad" | "total") → people
        for o in json.loads((self.raw_dir / f"{v}/WBS023.json").read_text("utf-8")):
            home, work = o["TERUL_GEO3"], o["TERUL_GEO_H"]
            if not re.fullmatch(r"HU\d{3}", home):
                continue  # country and region rows
            dest = work[1:] if re.fullmatch(r"HHU\d{3}", work) else {"HFOR_OTH": "abroad", "TOTAL": "total"}.get(work)
            if dest is None:
                continue  # region rows, the national row, unknown workplace
            flows.setdefault(home, {})[dest] = None if o["OBS_VALUE"] is None else int(float(o["OBS_VALUE"]))
        print(f"    {len(flows)} counties of residence, {sum(len(x) for x in flows.values())} cells")
        return {"vintage": f"Census 2022 (KSH API {v}, WBS023)", "_files": ["version.json", f"{v}/WBS023.json"],
                "year": 2022, "flows": flows}
