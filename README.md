# magyarciv: Hungary as a strategy game, built from real data

![Hungary drawn as a 4X strategy map: hex terrain, county borders and city banners](web/og-image.png)

**Live:** [magyarciv.vercel.app](https://magyarciv.vercel.app) · **Languages:** [English](#english) · [Magyar](#magyarul)

---

<a id="english"></a>
# English

A fork of **[usaciv](https://karpathy.ai/usaciv/) by Andrej Karpathy** (MIT), which draws the United States this
way. The renderer and app are his; this fork swaps the data pipeline for Hungarian public data.

## Just for fun

This is a hobby project made for fun: a playful way to browse public statistics, not a game, not an analysis and not
an official publication.

**Disclaimer.** Provided "as is", without warranty of any kind (see the MIT licence). The author accepts no
responsibility or liability for the content, its accuracy or completeness, or any use of it. Every number comes from
the published public sources listed below; where a figure is not published, the map leaves it empty instead of
estimating it. For decisions, use the original sources (KSH etc.).

## What's in it

- **The map.** 3,953 hexes of 3 km (radius) over Hungary: relief from NOAA ETOPO1, land cover from ESA WorldCover
  2021, county borders, Lake Balaton, the Danube, the Tisza and their tributaries (Hungarian names).
- **Cities.** All 348 settlements with town status or higher, placed at their Wikidata coordinate. The City View
  shows population 2001–2022, jobs, unemployment and taxable income.
- **Yields**, in the strategy-game sense:

| Yield | Real measure | Source |
|---|---|---|
| Gold | total taxable personal income (SZJA base per resident × residents), 2024 | KSH TIMEA |
| Food | agricultural standard output (euros), 2020 farm census | KSH TIMEA |
| Production | active enterprises in industry and construction, 2024 | KSH TIMEA |
| Science | active enterprises in professional, scientific & technical activities, 2024 | KSH TIMEA |
| Culture | museum + theatre visits, 2024 | KSH TIMEA |

- **16 lenses**: population density, change 2011–2022, aged 65+, taxable income, wages, unemployment, enterprises,
  cars, degrees, digital skills, religious affiliation, largest religious community, vineyards, forest, cropland,
  built-up land.
- **Map layers**: motorways and main rail lines, river ports and airports with their published traffic, power plants
  (tagged capacity), quarries and oil & gas fields, military areas and air bases, wonders (UNESCO World Heritage,
  national parks, largest universities, notable landmarks) and the largest county-to-county commuting routes.
- **Advisors**: ten dashboards (economy, people, prosperity, knowledge, land, energy, commerce, military, culture and
  an explorer of every settlement's numbers).

### Reading the map honestly

- Census 2022 publishes jobs by industry and occupations only per county × settlement type (Budapest, cities with
  county rights, other towns, villages). A town shows them only when it is alone in its group (Budapest and most
  cities with county rights); other towns leave them empty rather than borrow the county's mix.
- Enterprise counts are KSH's published rate per 1,000 residents × the published sector share × residents.
- Hungary has no settlement-level GDP. Gold is taxable income where people live; county and national GDP (KSH
  STADAT) appear on the county and nation panels.
- Settlement outlines come from OpenStreetMap via geoBoundaries and are imperfect; each hex sample takes the
  settlement whose KSH point lies in its outline, else the nearest one.
- Missing data stays missing (null), never 0.

## Data sources

| Source | Publisher | Licence | Used for |
|---|---|---|---|
| Helységnévtár 2026 | KSH | CC BY 4.0 | settlements, status, area, population |
| Census 2022 (WBS003, WBS014, WBS016, WBS023, WBS026) | KSH | CC BY 4.0 | population, jobs, occupations, education, faith, digital skills, commuting |
| TIMEA settlement indicators | KSH | CC BY 4.0 | income, wages, enterprises, cars, farm output, vineyards, museums, theatres |
| STADAT county GDP; inland port cargo | KSH | CC BY 4.0 | county and national GDP; port tonnage |
| Air passengers and freight (avia_paoa, avia_gooa) | Eurostat | CC BY 4.0 | airport traffic |
| Students by institution (FIR, 2025/26 autumn) | Oktatási Hivatal | cited with attribution | university wonders |
| World Heritage List | UNESCO | CC BY-SA 4.0 | World Heritage wonders |
| Settlement points, national parks, air bases, landmarks | Wikidata | CC0 | positions, wonders, air bases |
| Roads, rail, ports, airports, power plants, quarries, wells, military areas, park boundaries | OpenStreetMap | ODbL | map layers |
| Settlement outlines (ADM3) | geoBoundaries / OpenStreetMap | ODbL | which settlement each hex covers |
| Counties (admin-1), lakes, rivers, neighbours | Natural Earth | public domain | borders, water |
| ETOPO1 | NOAA NCEI | public domain | relief |
| WorldCover 2021 v200 | ESA | CC BY 4.0 | land cover |

Source: KSH (Forrás: KSH); © OpenStreetMap contributors. The in-app Almanac lists every file with its URL, checksum
and date.

## Quick start

You need [uv](https://docs.astral.sh/uv/) (it fetches Python 3.11+). The built data in `web/data/` is included.

```bash
uv run python -m pipeline serve        # http://127.0.0.1:8765
uv run python -m pipeline all          # re-download (cached) → process → build → check
uv run python -m pipeline package      # → magyarciv.zip / dist/magyarciv: the static site to upload
```

If Python cannot verify a site's certificate while downloading (some Eurostat hosts), point `SSL_CERT_FILE` at your
system's CA bundle. Overpass (OpenStreetMap) is often busy; the pipeline retries and never caches an empty answer.

## How it works

```
pipeline/
  core/       shared plumbing: cached downloads with a provenance manifest (fetch.py), the Source base class,
              projection (geo.py), hex grid (hexgrid.py), atomic JSON IO (store.py)
  sources/    one module per data source: fetch() raw files, process() → data/interim/<id>.json
  build/      builders that put the sources onto the hex map → web/data/*.json
  check.py    validates web/data against docs/DATA_CONTRACTS.md and prints a data-quality report
tests/        unittest suite (standard library only)
web/
  js/         main.js (app shell), camera, hex grid (mirrors pipeline/core/hexgrid.py),
              render/ (map layers, banners, off-screen snapshots) and render/art/ (all the tile art),
              ui/ (panels, lenses, Almanac, minimap), app/ (app API, search, sharing, URL state),
              ext/ (extensions: City View, Advisors, map layers)
  data/       the generated JSON the browser loads
  dev/        the art gallery
docs/         DATA_CONTRACTS.md: the shape of every web/data file, shared by pipeline and browser
```

The flow is always **source → interim → builder → web/data**:

- **Sources** know nothing about hexes or the UI. Each one turns a publisher's files into tidy JSON. Any `Source`
  subclass with a `SourceInfo` is discovered automatically.
- **Builders** put that data onto the shared hex grid (an Albers equal-area projection fitted to Hungary; map units are scaled so a 3 km hex is 25 units). They declare
  `REQUIRES` and `PRODUCES`, run in dependency order and are skipped when they are up to date. A builder may define
  `check(web_dir)` to add its own lines to the data-quality report.
- **`catalog`** writes `sources.json` from the source registry and the download manifests (URL, sha256, size and
  date of every file). That is the Almanac's bibliography, so provenance stays accurate automatically.
- **`check`** is the gate: every line is PASS, NOTE, WARN or FAIL, and any FAIL exits 1.

The browser side has a small app API (`web/js/app/api.js`, documented in `docs/DATA_CONTRACTS.md`). The City View,
the Advisors and the map layers are all **extensions** built on it, and so can anything you add:
- `registerStaticLayer` draws into the cached map.
- `registerOverlay` draws per frame.
- `registerMode` and `ui.dock` give you a docked screen.
- `addMapToggle` adds a switch to the Map menu.
- `loadData` lazy-loads a data file.
- `setHighlight` links a view to the map.

### Commands

```bash
uv run python -m pipeline list                        # sources and builders (in build order)
uv run python -m pipeline fetch [source …]            # download raw files (cached; --force re-downloads)
uv run python -m pipeline process [source …]          # raw → data/interim/<source>.json
uv run python -m pipeline build [builder …]           # interim → web/data; up-to-date builders are skipped
uv run python -m pipeline build cities --deps         # …also run the builders `cities` depends on
uv run python -m pipeline build --force               # rebuild everything
uv run python -m pipeline check                       # validate web/data + data-quality report (exit 1 on FAIL)
uv run python -m pipeline all [--offline]             # fetch + process + build + check
uv run python -m pipeline serve [--port 8765]         # serve web/
uv run python -m pipeline package                     # magyarciv.zip: the site to upload, with the source inside
uv run python -m unittest discover -s tests           # tests
```

`--offline` never touches the network: it uses the newest complete cached release of each source.

### Adding a data source

1. Create `pipeline/sources/<name>.py` with a `Source` subclass. Give it a `SourceInfo` (title, publisher,
   license, description, what it's used for), a `fetch()` that calls `self.download(url, filename)`, and a
   `process()` that returns a dict.
2. Use it from a builder: extend an existing one or add a module to `pipeline/build/` with `REQUIRES`, `PRODUCES`
   and `build()`. A new lens is just another entry in `lenses.json`. Document any new file shape in
   `docs/DATA_CONTRACTS.md`.
3. Run `uv run python -m pipeline fetch <name> && uv run python -m pipeline process <name> && uv run python -m pipeline build --deps <builder> && uv run python -m pipeline check`.


## Credits and licence

Code: MIT (see [LICENSE](LICENSE)), © 2026 Andrej Karpathy for usaciv; Hungarian data pipeline added in this fork. The licence covers the code, not the data: KSH and Eurostat data are CC BY 4.0, ESA WorldCover CC BY 4.0, the UNESCO list CC BY-SA 4.0, OpenStreetMap data ODbL (© OpenStreetMap contributors), Wikidata CC0, Natural Earth and NOAA public domain; university student counts are from the Oktatási Hivatal (FIR).


---

<a id="magyarul"></a>
# Magyarul

**Magyarország stratégiai játéktérképként, valódi nyilvános adatokból.** Andrej Karpathy
[usaciv](https://karpathy.ai/usaciv/) projektjének (MIT licenc) magyar változata: a térképet és az alkalmazást ő írta,
ez a fork az adatfeldolgozást cseréli magyar nyilvános adatokra.

## Csak szórakozásból

Hobbiprojekt, szórakozásból készült: játékos módja a nyilvános statisztikák böngészésének. Nem játék, nem elemzés és
nem hivatalos kiadvány. Semmi komoly.

**Felelősségkizárás.** A projekt „ahogy van” alapon, mindenféle garancia nélkül érhető el (lásd az MIT licencet). A
szerző semmilyen felelősséget nem vállal a tartalomért, annak pontosságáért vagy teljességéért, sem bármilyen
felhasználásáért. Minden szám a lent felsorolt, közzétett nyilvános forrásokból származik; ahol egy adatot nem tettek
közzé, a térkép üresen hagyja, nem becsüli meg. Döntésekhez az eredeti forrásokat (KSH stb.) használd.

## Mi van benne

- **A térkép.** 3953 darab 3 km sugarú hatszög Magyarország felett: domborzat (NOAA ETOPO1), felszínborítás (ESA
  WorldCover 2021), megyehatárok, a Balaton, a Duna, a Tisza és mellékfolyóik.
- **Városok.** Mind a 348 városi vagy magasabb jogállású település, a Wikidata-koordinátájukon. A városnézet a
  2001–2022-es népességet, a foglalkoztatást, a munkanélküliséget és az adóköteles jövedelmet mutatja.
- **Hozamok**, a stratégiai játékok értelmében:

| Hozam | Valós mutató | Forrás |
|---|---|---|
| Arany | a teljes adóköteles jövedelem (egy lakosra jutó SZJA-alap × lakosok), 2024 | KSH TIMEA |
| Élelem | mezőgazdasági standard termelési érték (euró), 2020-as agrárcenzus | KSH TIMEA |
| Termelés | működő ipari és építőipari vállalkozások, 2024 | KSH TIMEA |
| Tudomány | működő szakmai, tudományos és műszaki vállalkozások, 2024 | KSH TIMEA |
| Kultúra | múzeum- és színházlátogatások, 2024 | KSH TIMEA |

- **16 lencse** (térképszínezés): népsűrűség, népességváltozás 2011–2022, 65 év felettiek, adóköteles jövedelem,
  átlagkereset, munkanélküliség, vállalkozások, személyautók, diplomások, digitális jártasság, vallási hovatartozás,
  legnagyobb felekezet, szőlőterület, erdő, szántó, beépített terület.
- **Térképrétegek**: autópályák és fővasútvonalak, folyami kikötők és repülőterek a közzétett forgalmukkal,
  erőművek (megadott teljesítménnyel), bányák és olaj-/gázmezők, katonai területek és légibázisok, csodák
  (UNESCO-világörökség, nemzeti parkok, a legnagyobb egyetemek, nevezetességek) és a legnagyobb megyék közötti
  ingázási útvonalak.
- **Tanácsadók**: tíz adatpanel (gazdaság, népesség, jólét, tudás, föld, energia, kereskedelem, katonaság,
  kultúra, valamint minden település adatait böngésző Explorer).

### Hogyan olvasd a térképet

- A 2022-es népszámlálás az ágazati foglalkoztatást és a foglalkozásokat csak megye × településtípus bontásban közli
  (Budapest, megyei jogú városok, egyéb városok, községek). Egy város csak akkor mutatja ezeket, ha egyedül van a
  csoportjában (Budapest és a legtöbb megyei jogú város); a többi üresen hagyja, nem veszi át a megye arányait.
- A vállalkozásszám a KSH közzétett ezer lakosra jutó értéke × a közzétett ágazati arány × lakosok.
- Települési GDP-t Magyarországon nem közölnek. Az „Arany” a lakóhely szerinti adóköteles jövedelem; a megyei és
  országos GDP (KSH STADAT) a megyei és az országos paneleken látható.
- A településhatárok az OpenStreetMapből (geoBoundaries) jönnek, nem tökéletesek: minden hatszög-mintapont ahhoz a
  településhez tartozik, amelynek KSH-pontja a határvonalán belül van, különben a legközelebbihez.
- A hiányzó adat hiányzó marad (üres), sosem nulla.

## Adatforrások

A teljes forrástáblázat az angol részben van (fent). Röviden: KSH (Helységnévtár, népszámlálás 2022, TIMEA, STADAT;
CC BY 4.0, „Forrás: KSH”), Eurostat (repülőterek), Oktatási Hivatal (egyetemi hallgatók), UNESCO (világörökség),
Wikidata, OpenStreetMap (© OpenStreetMap contributors, ODbL), geoBoundaries, Natural Earth, NOAA és ESA WorldCover.
Az alkalmazáson belüli Almanach minden fájlt felsorol URL-lel, ellenőrzőösszeggel és letöltési dátummal.

## Indítás

Kell hozzá az [uv](https://docs.astral.sh/uv/) (ez letölti a Python 3.11+ verziót). A kész adatok a `web/data/`
mappában vannak.

```bash
uv run python -m pipeline serve        # http://127.0.0.1:8765
uv run python -m pipeline all          # újraletöltés (gyorsítótárból) → feldolgozás → építés → ellenőrzés
uv run python -m pipeline package      # → magyarciv.zip / dist/magyarciv: a feltölthető statikus oldal
```

A működés részletes leírása (adatfeldolgozó lánc, parancsok, új adatforrás hozzáadása) az angol részben található.

## Licenc

A kód MIT licencű (lásd [LICENSE](LICENSE)), © 2026 Andrej Karpathy (usaciv); a magyar adatfeldolgozást ez a fork
tette hozzá. A licenc a kódra vonatkozik, az adatokra nem: a KSH- és Eurostat-adatok CC BY 4.0, az ESA WorldCover
CC BY 4.0, a UNESCO-lista CC BY-SA 4.0, az OpenStreetMap-adatok ODbL, a Wikidata CC0, a Natural Earth és a NOAA
közkincs, az egyetemi hallgatói létszám forrása az Oktatási Hivatal (FIR).
