// Knowledge advisor (Hungary): degrees and digital skills (census 2022, by settlement) and the Science yield
// (active professional, scientific & technical enterprises, KSH TIMEA 2024). Only published figures.
import { esc, fin, quantile, colorScale, robustDomain, RAMPS } from "../core/util.js";
import { money, pct, int, count3, fmtShort } from "../core/fmt.js";
import { barList, histogram, rampLegend } from "../core/charts.js";
import { createTable } from "../core/table.js";
import { createScatter } from "../core/scatter.js";
import { section, tiles, segmented, mapPicker, frameBtn, sourcesHtml, topBy } from "../core/view.js";
import { rowsHighlight } from "../core/data.js";

const TOWN_MIN = 10000;
const SCIENCE_RAMP = ["#0a1a33", "#173a6b", "#2f63a8", "#4f93d6", "#8cc2ee", "#e4f3ff"];
const per1k = (n, pop) => (fin(n) && pop > 0 ? (n / pop) * 1000 : null);

// Science enterprises per 1,000 residents, by town (other hexes grey). Cached per data model so the lens dock's
// histogram cache stays valid across reopenings.
const lensCache = new WeakMap();
function scienceLens(data) {
  if (lensCache.has(data)) return lensCache.get(data);
  const { app, cellMetro } = data;
  const owner = app.w.raw.owner;
  const values = new Array(app.w.grid.size).fill(null);
  const rate = (c) => per1k(c.yields?.science, c.population);
  for (const [cell, city] of cellMetro) if (owner[cell] >= 0) values[cell] = rate(city);
  const lens = {
    id: "adv-science-per1k", group: "knowledge", name: "Science enterprises",
    icon: "l-degrees", emoji: "🔬", unit: "per 1,000 residents", format: "float", scale: "linear",
    domain: robustDomain(data.levels.metros.rows.map((r) => rate(r.ref))) || [0, 30], ramp: SCIENCE_RAMP, higher_is: "neutral", source: "ksh_timea",
    description: "Active enterprises in professional, scientific & technical activities per 1,000 residents, by town (KSH TIMEA 2024). Grey hexes lie outside towns.",
    values,
  };
  lensCache.set(data, lens);
  return lens;
}

export async function mount(ctx) {
  const { app, data, el, link } = ctx;
  const n = data.nat;
  const { metros, counties } = data.levels;
  const sci = data.nation.yields?.find((y) => y.key === "science");
  const huSci = n.yields?.science;
  const huRate = per1k(huSci, n.population);
  // National degree share: the census count of residents 7+ with a degree (citizens.json), not a mean of settlements.
  const cz = await app.loadData("citizens").catch(() => null);
  const edu = cz?.national?.education;
  const degShare = fin(edu?.bachelors_plus) ? edu.bachelors_plus : null;
  // Digital skills: no national rate in this data, so the tile shows the median settlement.
  const digital = counties ? counties.rows.map((r) => r.v.broadband).filter(fin).sort((a, b) => a - b) : [];
  const digMedian = quantile(digital, 0.5);
  const digMissing = counties ? counties.rows.length - digital.length : 0;

  el.insertAdjacentHTML("beforeend", tiles([
    { label: "Science enterprises", value: count3(huSci), sub: `${huRate.toFixed(1)} per 1,000 residents, 2024`, color: sci?.color },
    ...(degShare != null ? [{ label: "Degree holders", value: pct(degShare), sub: "of residents 7+, census 2022" }] : []),
    ...(fin(digMedian) ? [{ label: "Digital skills", value: pct(digMedian), sub: "median settlement, residents 6+, 2022" }] : []),
  ]));

  // --- the map: degrees by default (the scatter's x axis), science enterprises by town, or digital skills ---------
  const mapRow = document.createElement("div");
  mapRow.className = "adv-sec adv-mapsec";
  el.appendChild(mapRow);
  const picker = mapPicker(ctx, mapRow, {
    value: counties ? "bachelors" : "science",
    options: [
      ...(counties ? [{ value: "bachelors", label: "Degrees", lens: () => "bachelors" }] : []),
      { value: "science", label: "Science enterprises", lens: () => scienceLens(data) },
      ...(counties ? [{ value: "broadband", label: "Digital skills", lens: () => "broadband" }] : []),
      { value: "terrain", label: "Terrain", lens: () => null },
    ],
  });

  // --- science yield --------------------------------------------------------------------------------------------
  const sBody = section(el, { title: "The Science yield", note: `${esc(sci?.description || "Active enterprises in professional, scientific & technical activities, 2024 (KSH TIMEA).")} The per-1,000 ranking counts towns of ${int(TOWN_MIN)}+ residents.` });
  const sHost = document.createElement("div");
  let mode = "rate";
  segmented(sBody, { label: "Rank by", value: mode, options: [{ value: "rate", label: "Per 1,000 residents" }, { value: "abs", label: "Most enterprises" }], onChange: (v) => { mode = v; drawSci(); } });
  const sMap = document.createElement("button");
  sMap.type = "button";
  sMap.className = "adv-mini";
  sMap.textContent = "Colour the map by science enterprises";
  sMap.addEventListener("click", () => picker.set("science"));
  sBody.querySelector(".adv-seg")?.after(sMap);
  sBody.appendChild(sHost);
  const rate = (r) => per1k(r.v.y_science, r.v.population);
  function drawSci() {
    sHost.innerHTML = "";
    const list = mode === "abs" ? topBy(metros.rows, (r) => r.v.y_science, { n: 12 }) : topBy(metros.rows, rate, { n: 12, min: TOWN_MIN });
    barList(sHost, {
      rank: true, ariaLabel: "Science leaders",
      rows: list.map((x) => ({
        key: x.r.key, label: x.r.name, value: x.v, color: sci?.color, row: x.r,
        sub: mode === "abs" ? `${rate(x.r).toFixed(1)} per 1,000` : `×${(x.v / huRate).toFixed(2)} national`,
        text: mode === "abs" ? count3(x.v) : x.v.toFixed(1),
      })),
      onHover: (r) => link.hover(r ? rowsHighlight(metros, [r.row]) : null),
      onClick: (r) => metros.focus(r.row),
    });
  }
  drawSci();

  const caveats = [
    "Science counts active professional, scientific and technical enterprises (KSH TIMEA 2024), not their size or staff: a one-person firm counts the same as a large one.",
    "Degrees (residents 7+) and digital skills (residents 6+) are census 2022 shares; income is 2024 and residents are counted on 1 January 2026.",
    ...(degShare != null ? [`The national degree share is the census count: ${count3(edu.counts?.bachelors)} of ${count3(edu.total)} residents aged 7+.`] : []),
  ];

  if (!counties) {
    el.insertAdjacentHTML("beforeend", `<p class="adv-empty pad">The settlement file (counties.json) is not built, so the settlement charts are missing.</p>`);
    el.insertAdjacentHTML("beforeend", sourcesHtml(data, ["ksh_census", "ksh_timea"], caveats));
    return {};
  }

  // --- degrees vs income, by settlement ---------------------------------------------------------------------------
  const dBody = section(el, { title: "Degrees and income", note: "Each dot is a settlement (Budapest by district): residents 7+ with a university or college degree against taxable income per resident; size = residents, colour = digital skills. Drag to select; hover the map to find a place." });
  const digDom = robustDomain(digital, 0.02) || [0, 0.2];
  const digColor = colorScale({ type: "seq", domain: digDom, ramp: RAMPS.seq });
  const scatter = createScatter(dBody, {
    height: 300, points: [],
    x: { label: "Residents 7+ with a degree", fmt: (v) => fmtShort("pct", v) },
    y: { label: "Taxable income per resident", fmt: money, log: true },
    size: { label: "Residents", fmt: count3, max: 14, min: 1.4 },
    color: (c) => digColor(c), colorLabel: "Digital skills", colorFmt: (v) => pct(v),
    onHover: (p) => link.hover(p ? rowsHighlight(counties, [p.row]) : null),
    onClick: (p) => counties.focus(p.row),
    onBrush: (set) => {
      const sel = set ? counties.rows.filter((r) => set.has(r.key)) : [];
      link.base(sel.length ? rowsHighlight(counties, sel, { dim: true }) : null, { frame: sel.length > 1 });
      selInfo.innerHTML = sel.length ? `<b>${int(sel.length)}</b> settlements · ${count3(sel.reduce((a, r) => a + (r.v.population || 0), 0))} residents ${frameBtn()}<button type="button" class="adv-mini" data-clear>Clear</button>` : "";
    },
  });
  dBody.insertAdjacentHTML("beforeend", rampLegend({ ramp: RAMPS.seq, domain: digDom, fmt: (v) => fmtShort("pct", v), label: "Residents 6+ with high-level digital activity" }));
  const selInfo = document.createElement("div");
  selInfo.className = "adv-brushinfo";
  dBody.appendChild(selInfo);
  const clearSel = () => { scatter.setSelected(null); link.base(null); selInfo.innerHTML = ""; };
  selInfo.addEventListener("click", (e) => { if (e.target.closest("[data-clear]")) clearSel(); });
  scatter.update({
    points: counties.rows.map((r) => ({ key: r.key, x: r.v.bachelors, y: r.v.income, s: r.v.population, c: r.v.broadband, label: r.name, sub: r.sub, row: r })),
    labels: topBy(counties.rows, (r) => r.v.population, { n: 6 }).map((x) => x.r.key),
  });

  // --- digital skills, least first ---------------------------------------------------------------------------------
  const digMax = Math.ceil(digital[digital.length - 1] * 20) / 20 || 0.25;
  const bBody = section(el, { title: "Least digital settlements", note: `Share of residents aged 6+ doing high-level digital activities (census 2022), by settlement; the table starts with the lowest. Small villages swing the most, so read it with the population column. Hover a bar to outline those settlements.` });
  const bHost = document.createElement("div");
  bBody.appendChild(bHost);
  const digHist = histogram(bHost, {
    values: counties.rows.map((r) => ({ key: r.key, v: r.v.broadband })), bins: 30, domain: [0, digMax], height: 120,
    fmt: (v) => fmtShort("pct", v), unitLabel: "settlements", label: "Histogram of settlement digital-skill shares",
    colorOf: (_, t) => colorScale({ type: "seq", domain: [0, 1], ramp: RAMPS.seq })(t),
    markers: [{ v: digMedian, label: `median ${pct(digMedian)}` }],
    onHover: (bin) => link.hover(bin ? rowsHighlight(counties, bin.keys.map((k) => counties.byKey.get(k)), { dim: true }) : null),
  });
  const table = createTable(bBody, {
    caption: "Digital skills by settlement", rank: true, maxHeight: 240, search: "Search settlements",
    rows: counties.rows.filter((r) => fin(r.v.broadband)),
    columns: [
      { key: "name", label: "Settlement", align: "l", value: (r) => r.name, html: (r) => `${esc(r.name)} <span class="sub">${esc(r.sub)}</span>` },
      { key: "population", label: "People", value: (r) => r.v.population, text: (r) => count3(r.v.population) },
      { key: "broadband", label: "Digital skills", value: (r) => r.v.broadband, text: (r) => pct(r.v.broadband), bar: { max: digMax, color: "rgba(74,134,214,.4)" } },
      { key: "bachelors", label: "Degrees", value: (r) => r.v.bachelors, text: (r) => (fin(r.v.bachelors) ? pct(r.v.bachelors) : "") },
    ],
    sort: { key: "broadband", dir: "asc" },
    onHover: (r) => link.hover(r ? rowsHighlight(counties, [r]) : null),
    onClick: (r) => counties.focus(r),
  });
  ctx.cleanup(() => table.destroy());

  el.insertAdjacentHTML("beforeend", sourcesHtml(data, ["ksh_census", "ksh_timea"], [
    ...caveats,
    ...(digMissing ? [`The census publishes no digital-skills share for ${int(digMissing)} settlements; they are grey in the scatter and left out of the table.`] : []),
    ...(data.countiesOffMap ? [`${int(data.countiesOffMap)} of the smallest settlements are smaller than one hex, so selecting them outlines nothing on the map.`] : []),
  ]));

  return {
    onMapHover(h) {
      const c = h.cell >= 0 ? counties.rowAtCell(h.cell) : null;
      scatter.setHot(c ? c.key : null);
      digHist.setHot(c ? digHist.binOf(c.v.broadband)?.i ?? null : null);
    },
    onEscape() {
      if (scatter.selected) { clearSel(); return true; }
      return false;
    },
  };
}
