// Economy advisor (Hungary): county GDP, towns' taxable income on the map, leaders, county specialisation and
// income vs growth. Only published figures: GDP exists for counties, taxable income for every settlement, jobs by
// industry for counties (census 2022).
import { esc, fin, ratio, colorScale, robustDomain, RAMPS } from "../core/util.js";
import { money, dollars, pct, signedPct, count3, fmtShort } from "../core/fmt.js";
import { barList, rampLegend, sizeLegend } from "../core/charts.js";
import { createTable } from "../core/table.js";
import { createScatter } from "../core/scatter.js";
import { section, tiles, segmented, selectBox, sourcesHtml, frameBtn } from "../core/view.js";
import { rowsHighlight } from "../core/data.js";

export const METRO_MIN = 10000;
const short = (s) => String(s || "").replace(/\s*\(.*\)\s*$/, "");

export function mount(ctx) {
  const { app, data, el, link, params } = ctx;
  const nation = app.data.nation;
  const n = nation.nation || {};
  const metros = data.levels.metros;
  const rows = metros.rows;
  const states = app.data.states || [];
  const jobInd = Object.keys(nation.industries || {}).filter((k) => fin(n.jobs?.[k]));

  // --- headline -------------------------------------------------------------------------------------------------
  const topInd = jobInd.map((k) => [k, n.jobs[k]]).sort((a, b) => b[1] - a[1])[0];
  el.insertAdjacentHTML("beforeend", tiles([
    { label: `GDP ${n.gdp_year || ""}`, value: money(n.gdp), sub: "current prices" },
    { label: "Taxable income", value: money(n.yields?.gold), sub: `${money(n.median_income)} per resident, 2024` },
    { label: "Biggest employer", value: topInd ? short(nation.industries[topInd[0]]) : "–", sub: topInd ? `${pct(topInd[1] / n.employed)} of the employed (2022)` : "" },
  ]));

  // --- GDP by county --------------------------------------------------------------------------------------------
  const gBody = section(el, { title: "GDP by county", kicker: `KSH ${n.gdp_year || ""}`, note: "Gross domestic product, where the work is done. Hover a county to light it up on the map. Settlement-level GDP is not published." });
  barList(gBody, {
    rows: states.map((s, i) => ({ key: s.abbr, i, label: s.name, value: s.gdp, text: money(s.gdp), sub: `${money(ratio(s.gdp, s.population))} per person` }))
      .filter((r) => fin(r.value)).sort((a, b) => b.value - a.value),
    ariaLabel: "GDP by county",
    onHover: (r) => link.hover(r ? { states: new Set([r.i]), dimOthers: true } : null),
    onClick: (r) => app.selectState(r.i, { fly: true }),
  });

  // --- map: towns' taxable income -------------------------------------------------------------------------------
  const mapBody = section(el, { title: "Towns' income on the map", note: "Each circle is a town: its area is the town's total taxable income, its colour the income per resident. Hover a circle for numbers; click to open the town." });
  const ppDomain = robustDomain(rows.map((r) => r.v.median_income), 0.03, true) || [2e6, 5e6];
  const ppColor = colorScale({ type: "seq", domain: ppDomain, ramp: RAMPS.gold });
  const gMax = Math.max(...rows.map((r) => r.v.taxable_income || 0));
  const bubbles = ctx.bubbles("income", {
    rMax: 30, minR: 1.5, alpha: 0.6,
    tip: (b) => `<b>${esc(b.row.name)}</b> <span class="sub">${esc(b.row.sub)}</span><br>Taxable income <b>${money(b.row.v.taxable_income)}</b> · per resident <b>${money(b.row.v.median_income)}</b><br>${count3(b.row.v.population)} people`,
    onHover: (b) => { table.setHot(b ? b.key : null); scatter.setHot(b ? b.key : null); link.hover(b ? rowsHighlight(metros, [b.row]) : null); },
    onClick: (b) => app.selectCity(b.row.ref),
  });
  const bubbleItems = rows.filter((r) => fin(r.v.taxable_income)).map((r) => ({ key: r.key, x: app.w.grid.cx(r.ref.cell), y: app.w.grid.cy(r.ref.cell), value: r.v.taxable_income, color: ppColor(r.v.median_income), row: r }));
  bubbles.set(bubbleItems, { vMax: gMax });
  const showBubbles = document.createElement("label");
  showBubbles.className = "adv-check";
  showBubbles.innerHTML = `<input type="checkbox" checked> Show income circles`;
  showBubbles.querySelector("input").addEventListener("change", (e) => bubbles.set(e.target.checked ? bubbleItems : [], { vMax: gMax }));
  mapBody.appendChild(showBubbles);
  mapBody.insertAdjacentHTML("beforeend", rampLegend({ ramp: RAMPS.gold, domain: ppDomain, fmt: money, label: "Taxable income per resident" })
    + sizeLegend([1e10, 1e11, 1e12].filter((v) => v <= gMax), (v) => 30 * Math.sqrt(v / gMax), money, "Circle area = total taxable income (at the home zoom)"));

  // --- leaders --------------------------------------------------------------------------------------------------
  const lBody = section(el, { title: "Leading towns", note: `Per-resident income and growth rank only towns of ${count3(METRO_MIN)}+ people.` });
  const big = rows.filter((r) => (r.v.population || 0) >= METRO_MIN);
  segmented(lBody, {
    label: "Rank by", value: "taxable_income",
    options: [{ value: "taxable_income", label: "Total income" }, { value: "median_income", label: "Per resident" }, { value: "growth", label: "Fastest growing" }],
    onChange: (v) => { table.setRows(v === "taxable_income" ? rows : big); table.setColumns(cols, { key: v, dir: "desc" }); },
  });
  const cols = [
    { key: "name", label: "Town", align: "l", value: (r) => r.name, html: (r) => `${esc(r.name)} <span class="sub">${esc(r.sub)}</span>` },
    { key: "taxable_income", label: "Income", value: (r) => r.v.taxable_income, text: (r) => money(r.v.taxable_income), bar: { max: gMax, color: "rgba(224,181,76,.35)" } },
    { key: "median_income", label: "Per resident", value: (r) => r.v.median_income, text: (r) => money(r.v.median_income) },
    { key: "growth", label: "2011–22", value: (r) => r.v.growth, text: (r) => signedPct(r.v.growth) },
  ];
  const table = createTable(lBody, {
    caption: "Towns by taxable income", columns: cols, rows, sort: { key: "taxable_income", dir: "desc" }, rank: true, maxHeight: 280,
    search: "Search towns",
    onHover: (r) => { link.hover(r ? rowsHighlight(metros, [r]) : null); bubbles.setHot(r ? r.key : null); scatter.setHot(r ? r.key : null); },
    onClick: (r) => app.selectCity(r.ref),
  });

  // --- specialisation by county ---------------------------------------------------------------------------------
  const specBody = section(el, { title: "Which county specialises in what", note: "Location quotient: the county's share of employed residents in the industry ÷ the national share (census 2022). ×2 means twice as concentrated as the country. Jobs by industry are published for counties; for towns only where a town is alone in its county-and-type group." });
  let industry = params.industry && jobInd.includes(params.industry) ? params.industry : "manufacturing";
  const indSel = selectBox(specBody, {
    label: "Industry", value: industry,
    options: jobInd.map((k) => ({ value: k, label: short(nation.industries[k]) })),
    onChange: (v) => setIndustry(v),
  });
  const specInfo = document.createElement("p");
  specInfo.className = "adv-note";
  specBody.appendChild(specInfo);
  const lq = (s, k = industry) => {
    const nat = ratio(n.jobs?.[k], n.employed);
    return nat ? ratio(ratio(s.jobs?.[k], s.employed), nat) : null;
  };
  const stRows = states.map((s, i) => ({ key: s.abbr, name: s.name, i, s }));
  const specTable = createTable(specBody, {
    caption: "Counties by specialisation", rank: true, maxHeight: 300, rows: stRows,
    columns: [],
    sort: { key: "lq", dir: "desc" },
    onHover: (r) => link.hover(r ? { states: new Set([r.i]), dimOthers: true } : null),
    onClick: (r) => app.selectState(r.i, { fly: true }),
  });

  // --- scatter --------------------------------------------------------------------------------------------------
  const scBody = section(el, { title: "Income vs growth", note: "Each dot is a town: taxable income per resident across, population change 2011–2022 up, size = population. Drag a rectangle to select towns and outline them on the map." });
  const scCtl = document.createElement("div");
  scCtl.className = "adv-row";
  scBody.appendChild(scCtl);
  let colorBy = "unemployment", allMetros = false;
  selectBox(scCtl, {
    label: "Colour", value: colorBy,
    options: [{ value: "unemployment", label: "Unemployment" }, { value: "none", label: "None" }],
    onChange: (v) => { colorBy = v; drawScatter(); },
  });
  segmented(scCtl, { label: "Towns", value: "big", options: [{ value: "big", label: `${count3(METRO_MIN)}+` }, { value: "all", label: "All" }], onChange: (v) => { allMetros = v === "all"; drawScatter(); } });
  const legendEl = document.createElement("div");
  const scatter = createScatter(scBody, {
    points: [], height: 300,
    x: { label: "Taxable income per resident", fmt: (v) => money(v), log: true },
    y: { label: "Population change 2011–2022", fmt: (v) => fmtShort("signed", v) },
    size: { label: "Population", fmt: count3, max: 15, min: 2 },
    refY: [{ v: n.growth ?? 0, label: `HU ${signedPct(n.growth)}` }],
    onHover: (p) => { link.hover(p ? rowsHighlight(metros, [p.row]) : null); bubbles.setHot(p ? p.key : null); table.setHot(p ? p.key : null, false); },
    onClick: (p) => app.selectCity(p.row.ref),
    onBrush: (set) => {
      const sel = set ? rows.filter((r) => set.has(r.key)) : [];
      link.base(sel.length ? rowsHighlight(metros, sel, { dim: true }) : null, { frame: sel.length > 1 });
      bubbles.setSelected(set);
      brushInfo.innerHTML = sel.length ? brushSummary(sel) : "";
    },
  });
  scBody.appendChild(legendEl);
  const brushInfo = document.createElement("div");
  brushInfo.className = "adv-brushinfo";
  scBody.appendChild(brushInfo);
  function brushSummary(sel) {
    const pop = sel.reduce((a, r) => a + (r.v.population || 0), 0);
    const inc = sel.reduce((a, r) => a + (r.v.taxable_income || 0), 0);
    return `<b>${sel.length}</b> towns selected · ${count3(pop)} people · ${money(inc)} taxable income (${pct(inc / n.yields?.gold)} of HU) ${frameBtn()}<button type="button" class="adv-mini" data-clear>Clear</button>`;
  }
  brushInfo.addEventListener("click", (e) => { if (e.target.closest("[data-clear]")) { scatter.setSelected(null); link.base(null); bubbles.setSelected(null); brushInfo.innerHTML = ""; } });

  function drawScatter() {
    const list = rows.filter((r) => allMetros || (r.v.population || 0) >= METRO_MIN);
    const cv = (r) => (colorBy === "none" ? null : r.v[colorBy]);
    let color = null, legend = "";
    if (colorBy !== "none") {
      const dom = robustDomain(list.map(cv), 0.03, false) || [0, 0.1];
      const cs = colorScale({ type: "seq", domain: dom, ramp: RAMPS.heat });
      color = (c) => cs(c);
      legend = rampLegend({ ramp: RAMPS.heat, domain: dom, fmt: (v) => pct(v), label: "Unemployment" });
    }
    const labels = [...list].sort((a, b) => (b.v.population || 0) - (a.v.population || 0)).slice(0, 8).map((r) => r.key);
    scatter.update({
      points: list.filter((r) => fin(r.v.median_income) && fin(r.v.growth)).map((r) => ({ key: r.key, x: r.v.median_income, y: r.v.growth, s: r.v.population, c: cv(r), label: r.name, sub: r.sub, row: r })),
      color, labels, colorLabel: colorBy === "none" ? null : "Unemployment", colorFmt: pct,
    });
    legendEl.innerHTML = legend;
  }

  function setIndustry(k) {
    industry = k;
    indSel.set(k);
    const maxLq = Math.max(1, ...stRows.map((r) => lq(r.s) || 0));
    specTable.setColumns([
      { key: "name", label: "County", align: "l", value: (r) => r.name, html: (r) => esc(r.name) },
      { key: "share", label: "Share of jobs", value: (r) => ratio(r.s.jobs?.[industry], r.s.employed), text: (r) => pct(ratio(r.s.jobs?.[industry], r.s.employed)) },
      { key: "lq", label: "LQ", value: (r) => lq(r.s), text: (r) => (fin(lq(r.s)) ? `×${lq(r.s).toFixed(2)}` : "–"), bar: { max: maxLq, color: "rgba(74,134,214,.45)" } },
      { key: "workers", label: "Workers", value: (r) => r.s.jobs?.[industry], text: (r) => count3(r.s.jobs?.[industry]) },
    ], { key: "lq", dir: "desc" });
    specTable.setRows(stRows);
    const nat = ratio(n.jobs?.[k], n.employed);
    specInfo.innerHTML = `HU: <b>${pct(nat)}</b> of employed residents (${count3(n.jobs?.[k])} people) work in ${esc(short(nation.industries[k]).toLowerCase())}.`;
    drawScatter();
  }
  setIndustry(industry);

  el.insertAdjacentHTML("beforeend", sourcesHtml(data, ["ksh_gdp", "ksh_census", "ksh_timea", "ksh_hnt"], [
    "GDP (KSH STADAT) is published for counties and the nation only; towns are compared by taxable personal income (KSH TIMEA, 2024), counted where people live.",
    "Jobs by industry are census 2022 figures, counted where workers live.",
  ]));

  return {
    onMapHover(h) {
      const r = h.cell >= 0 ? metros.rowAtCell(h.cell) : null;
      scatter.setHot(r ? r.key : null);
    },
    onEscape() {
      if (scatter.selected) { scatter.setSelected(null); link.base(null); bubbles.setSelected(null); brushInfo.innerHTML = ""; return true; }
      return false;
    },
  };
}
