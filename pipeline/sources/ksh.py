"""Hungarian statistics: KSH (Hungarian Central Statistical Office) and Wikidata.

The settlement key everywhere is the 5-digit KSH settlement code as a string ("13578" = Budapest). TIMEA uses its
first four digits. KSH content is CC BY 4.0 ("Forrás: KSH"); Wikidata is CC0.
"""

from __future__ import annotations

import csv
import io
import json
import re
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile

from ..core.source import Source, SourceInfo

KSH_LICENSE = "CC BY 4.0 (Forrás: KSH, https://www.ksh.hu/copyright)"


def _ksh_text(path) -> str:
    """A KSH file as text; its firewall sometimes answers with an HTML 'Request Rejected' page and status 200."""
    raw = path.read_bytes()
    if raw.lstrip()[:15].lower().startswith((b"<html", b"<!doctype")):
        raise ValueError(f"{path.name}: got an HTML page, not data (KSH firewall). Delete it and fetch again.")
    return raw.decode("iso-8859-2")


def _num(s: str) -> float | None:
    """'4 549 499' or '73,4' → number; '..', '–', '' → None."""
    s = s.strip().replace(" ", "").replace(" ", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def read_xlsx(path, sheet: int = 1) -> list[list[str]]:
    """Rows of one worksheet as lists of strings (stdlib only: shared strings + cell references)."""
    ns = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
    with zipfile.ZipFile(path) as z:
        shared = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", ns):
                shared.append("".join(t.text or "" for t in si.iter(f"{{{ns['m']}}}t")))
        root = ET.fromstring(z.read(f"xl/worksheets/sheet{sheet}.xml"))
    rows = []
    for row in root.iter(f"{{{ns['m']}}}row"):
        out: list[str] = []
        for c in row.findall("m:c", ns):
            letters = re.match(r"[A-Z]+", c.get("r")).group()
            col = 0
            for ch in letters:
                col = col * 26 + ord(ch) - 64
            v = c.find("m:v", ns)
            if c.get("t") == "s" and v is not None:
                text = shared[int(v.text)]
            elif c.get("t") == "inlineStr":
                text = "".join(t.text or "" for t in c.iter(f"{{{ns['m']}}}t"))
            else:
                text = v.text if v is not None else ""
            out.extend([""] * (col - 1 - len(out)))
            out.append(text)
        rows.append(out)
    return rows


# ---------------------------------------------------------------------------------------------- settlements


class KshHnt(Source):
    YEAR = 2026
    info = SourceInfo(
        id="ksh_hnt",
        title=f"Helységnévtár {YEAR} (Gazetteer of Hungary)",
        publisher="KSH – Hungarian Central Statistical Office",
        homepage="https://www.ksh.hu/apps/hntr.egyeb?p_lang=HU&p_sablon=LETOLTES",
        license=KSH_LICENSE,
        description=f"Every settlement and Budapest district on 1 January {YEAR}: KSH code, legal status (town, village, "
        "city with county rights), county, district (járás), area and resident population.",
        used_for=["Settlement names and status", "Which settlements are cities", "Area"],
    )

    @property
    def file(self):
        return f"hnt_letoltes_{self.YEAR}.xlsx"

    def fetch(self, force=False):
        self.download(f"https://www.ksh.hu/docs/helysegnevtar/{self.file}", self.file, force=force, expect_binary=True)

    def process(self):
        rows = read_xlsx(self.raw_dir / self.file)
        head = [h.strip() for h in rows[2]]
        col = {h: k for k, h in enumerate(head)}
        out = []
        for r in rows[3:]:
            r = r + [""] * (len(head) - len(r))
            code = r[col["Helység KSH kódja"]].strip()
            if not re.fullmatch(r"\d{5}", code):
                continue  # the "Összesen" footer
            jaras = r[col["Járás kódja"]].strip()
            out.append({
                "code": code,
                "name": r[col["Helység megnevezése"]].strip(),
                "status": r[col["Helység jogállása"]].strip(),
                "megye": r[col["Megye megnevezése"]].strip() or None,
                "jaras": jaras[:3] or None,
                "jaras_name": r[col["Járás neve"]].strip() or None,
                "area_km2": (_num(r[col["Terület  (hektár)"] if "Terület  (hektár)" in col else col["Terület (hektár)"]]) or 0) / 100,
                "population": int(_num(r[col["Lakó-népesség"]]) or 0),
            })
        print(f"    {len(out)} settlements and districts")
        return {"vintage": f"Helységnévtár, 1 January {self.YEAR}", "_files": [self.file], "settlements": out}


class WikidataCoords(Source):
    QUERY = ("SELECT ?ksh (SAMPLE(?item) AS ?qid) (SAMPLE(?c) AS ?coord) WHERE { "
             "?item wdt:P939 ?ksh . OPTIONAL { ?item wdt:P625 ?c } } GROUP BY ?ksh")
    FILE = "ksh_coords.csv"
    info = SourceInfo(
        id="wikidata_coords",
        title="Settlement coordinates (Wikidata)",
        publisher="Wikidata",
        homepage="https://www.wikidata.org/wiki/Property:P939",
        license="CC0 1.0",
        description="The coordinate (P625) of every item with a KSH settlement code (P939): one point per settlement "
        "and Budapest district. Places city banners and names the settlement outlines on the map.",
        used_for=["City positions", "Naming the settlement outlines"],
    )

    def fetch(self, force=False):
        url = "https://query.wikidata.org/sparql?" + urllib.parse.urlencode({"query": self.QUERY})
        self.download(url, self.FILE, force=force, headers={"Accept": "text/csv"})

    def process(self):
        pts = {}
        with open(self.raw_dir / self.FILE, encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                m = re.match(r"Point\(([-\d.eE]+) ([-\d.eE]+)\)", row.get("coord") or "")
                if m and re.fullmatch(r"\d{5}", row["ksh"]):
                    pts[row["ksh"]] = [round(float(m[1]), 5), round(float(m[2]), 5)]
        print(f"    {len(pts)} coordinates")
        return {"vintage": "Wikidata (live query)", "_files": [self.FILE], "points": pts}


# ---------------------------------------------------------------------------------------------- TIMEA indicators

TIMEA = "https://map.ksh.hu/arcgis/rest/services/ksh_map/MapServer/2/query"
# code: (year, short name, unit)
INDICATORS = {
    "TYWQ002": (2024, "Taxable personal income per resident", "thousand HUF / resident / year"),
    "TYWN005": (2025, "Average gross monthly wage (full-time, by residence)", "HUF / month"),
    "TYWP001": (2024, "Active enterprises per 1,000 residents", "per 1,000"),
    "TYWP007": (2024, "Share of active enterprises in agriculture", "%"),
    "TYWP008": (2024, "Share of active enterprises in industry", "%"),
    "TYWP009": (2024, "Share of active enterprises in construction", "%"),
    "TYWP010": (2024, "Share of active enterprises in trade", "%"),
    "TYWP011": (2024, "Share of active enterprises in professional & scientific activities", "%"),
    "TYWP012": (2024, "Share of active enterprises in real estate", "%"),
    "TYWR001": (2025, "Passenger cars per 1,000 residents", "per 1,000"),
    "TYWM202": (2020, "Vineyards' share of farmland", "%"),
    "TYWM503": (2020, "Agricultural standard output", "thousand EUR"),
    "TYWL008": (2024, "Museum visits", "visits"),
    "TYWL009": (2024, "Theatre visits", "visits"),
}


class KshTimea(Source):
    info = SourceInfo(
        id="ksh_timea",
        title="Settlement indicators (KSH TIMEA map service)",
        publisher="KSH – Hungarian Central Statistical Office",
        homepage="https://map.ksh.hu/timea/",
        license=KSH_LICENSE,
        description="Settlement-level indicators from the KSH spatial statistics portal: "
        + "; ".join(f"{n} ({y})" for n, y in ((v[1], v[0]) for v in INDICATORS.values()))
        + ". Taxable income is the personal income tax base (SZJA-alap) per permanent resident.",
        used_for=["Gold (taxable income)", "Food (farm output)", "Production and Science (enterprises)", "Culture (museum and theatre visits)", "Lenses"],
    )

    def fetch(self, force=False):
        for code, (year, *_rest) in INDICATORS.items():
            q = urllib.parse.urlencode({
                "where": f"M_KOD='{code}' AND VON_IDO='{year}'", "outFields": "ELEM_KOD,VALUE",
                "returnGeometry": "false", "f": "json",
            })
            self.download(f"{TIMEA}?{q}", f"{code}_{year}.json", force=force)

    def process(self):
        out = {}
        for code, (year, name, unit) in INDICATORS.items():
            feats = json.loads((self.raw_dir / f"{code}_{year}.json").read_text("utf-8"))["features"]
            vals = {f["attributes"]["ELEM_KOD"]: f["attributes"]["VALUE"] for f in feats}
            out[code] = {"year": year, "name": name, "unit": unit, "values": vals}  # key: 4-digit TIMEA code
            print(f"    {code} {year}: {len(vals)} settlements")
        return {"vintage": "KSH TIMEA", "_files": [f"{c}_{y}.json" for c, (y, *_r) in INDICATORS.items()], "indicators": out}


# ---------------------------------------------------------------------------------------------- census 2022

CENSUS = "https://nepszamlalas2022.ksh.hu/api"


def _census_version(source: Source) -> str:
    path = source.download(f"{CENSUS}/version", "version.json")
    return json.loads(path.read_text("utf-8"))["version"]


class KshCensus(Source):
    info = SourceInfo(
        id="ksh_census",
        title="Census 2022 (Népszámlálás 2022)",
        publisher="KSH – Hungarian Central Statistical Office",
        homepage="https://nepszamlalas2022.ksh.hu/adatbazis/",
        license=KSH_LICENSE,
        description="Settlement table WBS003 (population, age, education, economic activity, religion, nationality; "
        "2022, 2011, 2001) and county table WBS016 (employed people by industry section and settlement type, 2022). "
        "Values the census suppressed for privacy stay null.",
        used_for=["Population and growth", "Jobs by industry and occupation (counties)", "Citizens, education, commuting, faith and digital-skills lenses"],
    )

    def _files(self, v):
        return {
            "settlements": (f"{CENSUS}/dataflows/WBS003/{v}/d/TIME_PERIOD,TERUL_GEO5,TEL_SZ_ADAT", f"{v}/WBS003.json"),
            "industry": (f"{CENSUS}/dataflows/WBS016/{v}/d/TIME_PERIOD:2022,TERUL_GEO3,TERUL_TELTIP2,NEME_SEX:TOTAL,"
                         "KEV_AGE_FOGL_MUNK:TOTAL,MUNKKOD_IND2,BISKV15_V1:TOTAL", f"{v}/WBS016.json"),
            "occupation": (f"{CENSUS}/dataflows/WBS014/{v}/d/TIME_PERIOD:2022,TERUL_GEO3,TERUL_TELTIP2,NEME_SEX:TOTAL,"
                           "KEV_AGE_FOGL_MUNK:TOTAL,FOGLKOD_OCC1,FMIN_SIE2:TOTAL,BISKV15_V1:TOTAL", f"{v}/WBS014.json"),
            "commute": (f"{CENSUS}/dataflows/WBS026/{v}/d/TIME_PERIOD11:2022,TERUL_GEO5_FOGL,"
                        "FOGL_JEL:0_ING_T+1_ING_T+2_ING_T+3_ING_T+4_ING_T", f"{v}/WBS026.json"),
        }

    def fetch(self, force=False):
        v = _census_version(self)
        for url, name in self._files(v).values():
            self.download(url, name, force=force)

    def process(self):
        v = json.loads((self.raw_dir / "version.json").read_text("utf-8"))["version"]
        files = self._files(v)
        sett: dict[str, dict] = {}  # year → code → {indicator: value}
        for o in json.loads((self.raw_dir / files["settlements"][1]).read_text("utf-8")):
            geo = o["TERUL_GEO5"]
            if not re.fullmatch(r"\d{5}", geo) and geo != "HU":
                continue
            val = None if o["OBS_VALUE"] is None else float(o["OBS_VALUE"])
            sett.setdefault(o["TIME_PERIOD"], {}).setdefault(geo, {})[o["TEL_SZ_ADAT"]] = val
        ind: dict[str, dict] = {}  # "HU211|MJV" → section → employed
        for o in json.loads((self.raw_dir / files["industry"][1]).read_text("utf-8")):
            key = f"{o['TERUL_GEO3']}|{o['TERUL_TELTIP2']}"
            ind.setdefault(key, {})[o["MUNKKOD_IND2"]] = None if o["OBS_VALUE"] is None else float(o["OBS_VALUE"])
        occ: dict[str, dict] = {}  # "HU211|MJV" → FEOR main group (OC0..OC9) → employed
        for o in json.loads((self.raw_dir / files["occupation"][1]).read_text("utf-8")):
            key = f"{o['TERUL_GEO3']}|{o['TERUL_TELTIP2']}"
            occ.setdefault(key, {})[o["FOGLKOD_OCC1"]] = None if o["OBS_VALUE"] is None else float(o["OBS_VALUE"])
        com: dict[str, dict] = {}  # settlement code → commuting indicator → people
        for o in json.loads((self.raw_dir / files["commute"][1]).read_text("utf-8")):
            com.setdefault(o["TERUL_GEO5_FOGL"], {})[o["FOGL_JEL"]] = None if o["OBS_VALUE"] is None else float(o["OBS_VALUE"])
        print(f"    {len(sett.get('2022', {}))} areas in 2022; {len(ind)} industry, {len(occ)} occupation rows; "
              f"{len(com)} commuting areas")
        return {"vintage": f"Census 2022 (KSH API {v})", "_files": [n for _, n in files.values()],
                "settlements": sett, "industry": ind, "occupation": occ, "commute": com}


# ---------------------------------------------------------------------------------------------- county GDP


class KshGdp(Source):
    FILE = "gdp0077.csv"
    info = SourceInfo(
        id="ksh_gdp",
        title="GDP by county (STADAT 21.1.2.1)",
        publisher="KSH – Hungarian Central Statistical Office",
        homepage="https://www.ksh.hu/stadat_files/gdp/hu/gdp0077.html",
        license=KSH_LICENSE,
        description="Gross domestic product by county and Budapest, at current prices (million HUF), latest year.",
        used_for=["County and national GDP"],
    )

    def fetch(self, force=False):
        self.download(f"https://www.ksh.hu/stadat_files/gdp/hu/{self.FILE}", self.FILE, force=force)

    def process(self):
        rows = list(csv.reader(io.StringIO(_ksh_text(self.raw_dir / self.FILE)), delimiter=";"))
        head = rows[1]
        year = max(int(h) for h in head[2:] if h.strip().isdigit())
        col = head.index(str(year))
        gdp = {}
        for r in rows[2:]:
            if len(r) > col and (v := _num(r[col])) is not None:
                gdp[r[0].strip()] = v * 1e6  # HUF
        print(f"    {year}: {len(gdp)} areas")
        return {"vintage": f"STADAT 21.1.2.1, {year}", "_files": [self.FILE], "year": year, "gdp_huf": gdp}
