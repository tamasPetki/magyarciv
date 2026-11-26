from collections import Counter

from ..core.geo import Shape, geojson_rings, load_geojson
from ..core.source import Source, SourceInfo

# Counties: Natural Earth 1:10m admin-1 (pinned release). It splits the 23 cities with county rights into units
# of their own; they are merged back into their county (CITY_IN). Settlements: geoBoundaries ADM3 (OpenStreetMap),
# pinned by the snapshot hash. Its names are mangled (broken accents), so only the outlines are used and each is
# named after the KSH settlement whose point falls inside it (see the world builder).
NE_TAG = "v5.1.2"
NE_URL = f"https://raw.githubusercontent.com/nvkelso/natural-earth-vector/{NE_TAG}/geojson/ne_10m_admin_1_states_provinces.geojson"
NE_FILE = f"{NE_TAG}/ne_10m_admin_1_states_provinces.geojson"
GB_URL = ("https://www.geoboundaries.org/data/snapshots/1c423398df24ddf6e730b116567d2181c9782778d0459c3f3b76ca2f9f12b6bc"
          "/gbOpen/HUN/ADM3/geoBoundaries-HUN-ADM3_simplified.geojson")
GB_FILE = "HUN-ADM3_simplified.geojson"

# KSH county code, ISO 3166-2:HU code, name.
MEGYE = [
    ("01", "BU", "Budapest"), ("02", "BA", "Baranya"), ("03", "BK", "Bács-Kiskun"), ("04", "BE", "Békés"),
    ("05", "BZ", "Borsod-Abaúj-Zemplén"), ("06", "CS", "Csongrád-Csanád"), ("07", "FE", "Fejér"),
    ("08", "GS", "Győr-Moson-Sopron"), ("09", "HB", "Hajdú-Bihar"), ("10", "HE", "Heves"), ("11", "KE", "Komárom-Esztergom"),
    ("12", "NO", "Nógrád"), ("13", "PE", "Pest"), ("14", "SO", "Somogy"), ("15", "SZ", "Szabolcs-Szatmár-Bereg"),
    ("16", "JN", "Jász-Nagykun-Szolnok"), ("17", "TO", "Tolna"), ("18", "VA", "Vas"), ("19", "VE", "Veszprém"), ("20", "ZA", "Zala"),
]
# Natural Earth units of the cities with county rights → their county.
CITY_IN = {
    "BC": "BE", "DE": "HB", "DU": "FE", "ED": "PE", "EG": "HE", "GY": "GS", "HV": "CS", "KM": "BK", "KV": "SO",
    "MI": "BZ", "NK": "ZA", "NY": "SZ", "PS": "BA", "SD": "CS", "SF": "FE", "SH": "VA", "SK": "JN", "SN": "GS",
    "SS": "TO", "ST": "NO", "TB": "KE", "VM": "VE", "ZE": "ZA",
}


class HuBoundaries(Source):
    info = SourceInfo(
        id="hu_boundaries",
        title="Hungary: county and settlement outlines",
        publisher="Natural Earth (counties); geoBoundaries, from OpenStreetMap (settlements)",
        homepage="https://www.geoboundaries.org/countryDownloads.html",
        license="Counties: public domain (Natural Earth). Settlements: ODbL 1.0 (© OpenStreetMap contributors)",
        description="Outlines of the 19 counties and Budapest (Natural Earth 1:10m, with the cities with county rights "
        "merged back into their county) and simplified settlement outlines (geoBoundaries ADM3). Used to decide which "
        "county and settlement each hex belongs to.",
        used_for=["Map: land vs. outside Hungary", "County borders", "Settlement lookup for lenses"],
    )

    def fetch(self, force=False):
        self.download(NE_URL, NE_FILE, force=force)
        self.download(GB_URL, GB_FILE, force=force)

    def process(self):
        rings_by = {abbr: [] for _, abbr, _ in MEGYE}
        for f in load_geojson(self.raw_dir / NE_FILE):
            p = f["properties"]
            if p.get("adm0_a3") != "HUN":
                continue
            iso = p["iso_3166_2"].removeprefix("HU-")
            rings_by[CITY_IN.get(iso, iso)].extend(geojson_rings(f["geometry"]))
        states = [{"fips": code, "abbr": abbr, "name": name, "rings": rings_by[abbr]} for code, abbr, name in MEGYE]
        if empty := [s["name"] for s in states if not s["rings"]]:
            raise ValueError(f"counties without an outline: {empty}")
        shapes = [Shape(s["rings"]) for s in states]

        def megye_of(rings):
            # Majority county of the outer ring's vertices (robust to the two datasets' border mismatch).
            votes = Counter()
            for x, y in rings[0][:: max(1, len(rings[0]) // 40)]:
                for k, sh in enumerate(shapes):
                    if sh.contains(x, y):
                        votes[k] += 1
                        break
            return states[votes.most_common(1)[0][0]]["fips"] if votes else None

        counties, orphans = [], 0
        for f in load_geojson(self.raw_dir / GB_FILE):
            rings = geojson_rings(f["geometry"])
            if not rings:
                continue
            st = megye_of(rings)
            orphans += st is None
            counties.append({"geoid": f["properties"]["shapeID"], "state_fips": st, "rings": rings})
        print(f"    {len(states)} counties, {len(counties)} settlement outlines ({orphans} outside every county)")
        return {
            "vintage": f"Natural Earth {NE_TAG} admin-1; geoBoundaries gbOpen HUN ADM3 (OpenStreetMap, 2023)",
            "_files": [NE_FILE, GB_FILE],
            "states": states,
            "counties": [c for c in counties if c["state_fips"]],
        }
