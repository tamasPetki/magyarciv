// Prosperity advisor (Hungary): taxable income, wages and unemployment across settlements, counties and towns.
// Only published figures: KSH TIMEA (income 2024, wages 2025) and census 2022 (unemployment).
import { esc, fin, colorScale, RAMPS } from "../core/util.js";
import { money, pct, int, count3, fmtShort } from "../core/fmt.js";
import { barList, histogram } from "../core/charts.js";
import { createTable } from "../core/table.js";
import { section, tiles, segmented, lensButton, sourcesHtml, topBy } from "../core/view.js";
import { rowsHighlight } from "../core/data.js";

const BIG_TOWN = 20000;

export function mount(ctx) {
  const { app, data, el, link } = ctx;
  const n = data.nat;
  const { states, metros, counties } = data.levels;

  const wMean = (key) => {
    let a = 0, w = 0;
    for (const r of counties?.rows || []) if (fin(r.v[key]) && fin(r.v.population)) { a += r.v[key] * r.v.population; w += r.v.population; }
    return w ? a / w : null;
  };
  el.insertAdjacentHTML("beforeend", tiles([
    { label: "Taxable income", value: money(n.median_income), sub: "per resident, 2024" },
    { label: "Average wage", value: money(wMean("wage")), sub: "gross, a month, 2025 (resident-weighted)" },
    { label: "Unemployment", value: pct(n.unemployment), sub: "census 2022" },
  ]));

  // a histogram of a settlement measure, with its lens and a table of every settlement
  const settlementSection = (key, { title, note, lens, lensLabel, domain, fmt, ramp, tableLabel }) => {
    if (!counties) return null;
    const body = section(el, { title, note });
    const ctl = document.createElement("div");
    ctl.className = "adv-row";
    body.appendChild(ctl);
    const lb = lensButton(app, lens, lensLabel);
    if (lb) ctl.appendChild(lb);
    const host = document.createElement("div");
    body.appendChild(host);
    const nat = wMean(key);
    const hist = histogram(host, {
      values: counties.rows.map((r) => ({ key: r.key, v: r.v[key], w: r.v.population })), bins: 30, domain, height: 120,
      fmt: (v) => fmt(v), unitLabel: "settlements", label: `Histogram of ${title.toLowerCase()}`,
      colorOf: (_, t) => colorScale({ type: "seq", domain: [0, 1], ramp })(t),
      markers: fin(nat) ? [{ v: nat, label: `HU ${fmt(nat)}` }] : [],
      onHover: (bin) => link.hover(bin ? rowsHighlight(counties, bin.keys.map((k) => counties.byKey.get(k)), { dim: true }) : null),
    });
    const table = createTable(body, {
      caption: tableLabel, rank: true, maxHeight: 240, rows: counties.rows.filter((r) => fin(r.v[key])), search: "Search settlements",
      columns: [
        { key: "name", label: "Settlement", align: "l", value: (r) => r.name, html: (r) => `${esc(r.name)} <span class="sub">${esc(r.sub)}</span>` },
        { key: "population", label: "People", value: (r) => r.v.population, text: (r) => count3(r.v.population) },
        { key, label: title, value: (r) => r.v[key], text: (r) => fmt(r.v[key]) },
      ],
      sort: { key, dir: "desc" },
      onHover: (r) => link.hover(r ? rowsHighlight(counties, [r]) : null),
      onClick: (r) => counties.focus(r),
    });
    ctx.cleanup(() => table.destroy());
    return { hist, key };
  };

  const hists = [
    settlementSection("income", {
      title: "Taxable income", lens: "income", lensLabel: "Income lens", domain: [1e6, 5e6], fmt: money, ramp: RAMPS.gold,
      note: "Personal income tax base per resident in every settlement, 2024. Hover a bar to outline those settlements; the table lists them all.",
      tableLabel: "Settlements by taxable income per resident",
    }),
    settlementSection("poverty", {
      title: "Unemployment", lens: "poverty", lensLabel: "Unemployment lens", domain: [0, 0.3], fmt: (v) => fmtShort("pct", v), ramp: RAMPS.heat,
      note: "Unemployed ÷ (employed + unemployed) in every settlement, census 2022.",
      tableLabel: "Settlements by unemployment",
    }),
  ].filter(Boolean);

  // --- unemployment by county and town --------------------------------------------------------------------------
  const uBody = section(el, { title: "Unemployment by area", note: `Census 2022. Towns of ${count3(BIG_TOWN)}+ people.` });
  const uHost = document.createElement("div");
  let uLevel = "states";
  segmented(uBody, { label: "Areas", value: uLevel, options: [{ value: "states", label: "Counties" }, { value: "metros", label: "Large towns" }], onChange: (v) => { uLevel = v; drawU(); } });
  uBody.appendChild(uHost);
  function drawU() {
    uHost.innerHTML = "";
    const lvU = uLevel === "states" ? states : metros;
    const min = uLevel === "states" ? 0 : BIG_TOWN;
    const high = topBy(lvU.rows, (r) => r.v.unemployment, { n: 8, min });
    const low = topBy(lvU.rows, (r) => r.v.unemployment, { n: 8, min, asc: true });
    const max = Math.max(...high.map((x) => x.v));
    const mk = (list) => list.map((x) => ({ key: x.r.key, label: x.r.name, sub: uLevel === "metros" ? x.r.sub : "", value: x.v, text: pct(x.v), tone: x.v > n.unemployment * 1.03 ? "bad" : x.v < n.unemployment * 0.97 ? "good" : null, row: x.r }));
    const o = { max, onHover: (r) => link.hover(r ? rowsHighlight(lvU, [r.row]) : null), onClick: (r) => lvU.focus(r.row) };
    uHost.insertAdjacentHTML("beforeend", `<h4 class="adv-h4">Highest</h4>`);
    barList(uHost, { ...o, rows: mk(high) });
    uHost.insertAdjacentHTML("beforeend", `<h4 class="adv-h4">Lowest</h4>`);
    barList(uHost, { ...o, rows: mk(low) });
  }
  drawU();

  el.insertAdjacentHTML("beforeend", sourcesHtml(data, ["ksh_timea", "ksh_census"], [
    "Taxable income is the personal income tax base per permanent resident (KSH TIMEA, 2024); Budapest's districts share Budapest's figure.",
    "Wages are average gross monthly earnings of full-time employees, by where they live (KSH TIMEA, 2025).",
    ...(data.countiesOffMap ? [`${int(data.countiesOffMap)} of the smallest settlements are smaller than one hex, so selecting them outlines nothing on the map.`] : []),
  ]));

  return {
    onMapHover(h) {
      const c = h.cell >= 0 && counties ? counties.rowAtCell(h.cell) : null;
      for (const x of hists) x.hist.setHot(c ? x.hist.binOf(c.v[x.key])?.i ?? null : null);
    },
  };
}
