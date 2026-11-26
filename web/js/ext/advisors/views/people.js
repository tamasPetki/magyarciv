// People advisor: residents, population change between the 2011 and 2022 censuses, density, share aged 65+.
import { esc, fin, colorScale, robustDomain, RAMPS } from "../core/util.js";
import { pct, int, signedPct, count3, fmtShort, fmtValue } from "../core/fmt.js";
import { barList, histogram, rampLegend } from "../core/charts.js";
import { createScatter } from "../core/scatter.js";
import { section, tiles, segmented, mapPicker, frameBtn, sourcesHtml, topBy } from "../core/view.js";
import { rowsHighlight } from "../core/data.js";
import { growthLens } from "../core/lenses.js";

const TOWN_MIN = 10000;
// counties.json `growth` is in percent (−5.3 = −5.3%), unlike the fractions on towns and counties.
const pctPts = (v) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${+Math.abs(v).toFixed(Math.abs(v) < 10 && v !== 0 ? 1 : 0)}%`;

export function mount(ctx) {
  const { data, el, link } = ctx;
  const n = data.nat;
  const { states, metros, counties } = data.levels;
  const yrs = (n.growth_years || []).join("–");

  // Settlement rows: Budapest comes as its 23 districts, so it counts once as a settlement.
  const buRows = counties ? counties.rows.filter((r) => r.v.state === "BU").length : 0;
  const nSettlements = counties ? counties.rows.length - buRows + (buRows ? 1 : 0) : 0;
  el.insertAdjacentHTML("beforeend", tiles([
    { label: "Residents", value: count3(n.population), sub: "1 January 2026 (Helységnévtár)" },
    { label: `Change ${yrs}`, value: signedPct(n.growth, 1), sub: "Census counts" },
    { label: "Towns", value: int(metros.rows.length), sub: counties ? `of ${int(nSettlements)} settlements` : "incl. Budapest" },
  ]));

  // --- the map: growth by default, so the map tells the same story as the first chart ---------------------------
  let gLevel = "metros";
  const mapRow = document.createElement("div");
  mapRow.className = "adv-sec adv-mapsec";
  el.appendChild(mapRow);
  const lensOpt = (value, label, id) => ({ value, label, lens: () => id });
  const picker = mapPicker(ctx, mapRow, {
    value: "growth",
    options: [
      { value: "growth", label: `Change ${yrs}`, lens: () => growthLens(data, gLevel) },
      ...(counties ? [lensOpt("density", "Density", "density"), lensOpt("age", "Aged 65+", "age")] : []),
      { value: "terrain", label: "Terrain", lens: () => null },
    ],
  });

  // --- growth ---------------------------------------------------------------------------------------------------
  const gBody = section(el, { title: "Who is growing, who is shrinking", note: `Population change ${yrs}: census population 2022 ÷ 2011 − 1 (KSH). Towns with ${int(TOWN_MIN)}+ residents on 1 January 2026, or all 19 counties and Budapest.` });
  const gHost = document.createElement("div");
  segmented(gBody, { label: "Areas", value: gLevel, options: [{ value: "metros", label: "Towns" }, { value: "states", label: "Counties" }], onChange: (v) => { gLevel = v; drawGrowth(); if (picker.value === "growth") picker.refresh(); } });
  gBody.appendChild(gHost);
  function drawGrowth() {
    gHost.innerHTML = "";
    const lv = gLevel === "metros" ? metros : states;
    const min = gLevel === "metros" ? TOWN_MIN : 0;
    const grow = topBy(lv.rows, (r) => r.v.growth, { n: 8, min }).filter((x) => x.v > 0);
    const shrink = topBy(lv.rows, (r) => r.v.growth, { n: 8, min, asc: true }).filter((x) => x.v < 0);
    const max = Math.max(...[...grow, ...shrink].map((x) => Math.abs(x.v)));
    const mk = (list) => list.map((x) => ({ key: x.r.key, label: x.r.name, sub: gLevel === "metros" ? x.r.sub : "", value: x.v, text: signedPct(x.v), tone: x.v >= 0 ? "good" : "bad", row: x.r }));
    const opts = {
      diverging: true, max,
      onHover: (r) => link.hover(r ? rowsHighlight(lv, [r.row]) : null),
      onClick: (r) => lv.focus(r.row),
    };
    const nGrow = lv.rows.filter((r) => (!min || (r.v.population ?? 0) >= min) && r.v.growth > 0).length;
    if (grow.length) {
      gHost.insertAdjacentHTML("beforeend", `<h4 class="adv-h4">${grow.length < 8 ? `Grew (only ${nGrow})` : "Grew fastest"}</h4>`);
      barList(gHost, { ...opts, rows: mk(grow), ariaLabel: "Grew fastest" });
    }
    if (shrink.length) {
      gHost.insertAdjacentHTML("beforeend", `<h4 class="adv-h4">Shrank most</h4>`);
      barList(gHost, { ...opts, rows: mk(shrink), ariaLabel: "Shrank most" });
    }
  }
  drawGrowth();

  if (!counties) {
    el.insertAdjacentHTML("beforeend", `<p class="adv-empty pad">counties.json is not built, so the settlement charts are missing.</p>`);
    el.insertAdjacentHTML("beforeend", sourcesHtml(data, ["ksh_census", "ksh_hnt"], []));
    return {};
  }

  // --- density --------------------------------------------------------------------------------------------------
  const dBody = section(el, { title: "How crowded", note: "Settlements by residents per km² on 1 January 2026 (log scale; Budapest by district). Switch to <i>People</i> to weight each settlement by its residents. Hover a bar to see those settlements; click to keep them outlined." });
  const dCtl = document.createElement("div");
  dCtl.className = "adv-row";
  dBody.appendChild(dCtl);
  let weighted = false, pinnedBin = null;
  segmented(dCtl, { label: "Count", value: "settlements", options: [{ value: "settlements", label: "Settlements" }, { value: "people", label: "People" }], onChange: (v) => { weighted = v === "people"; drawHist(); } });
  const dLens = document.createElement("button");
  dLens.type = "button";
  dLens.className = "adv-mini";
  dLens.textContent = "Colour the map by density";
  dLens.addEventListener("click", () => picker.set("density"));
  dCtl.appendChild(dLens);
  const histHost = document.createElement("div");
  dBody.appendChild(histHost);
  const binInfo = document.createElement("div");
  binInfo.className = "adv-brushinfo";
  dBody.appendChild(binInfo);
  let hist = null;
  const huDensity = counties.rows.reduce((a, r) => a + (r.v.population || 0), 0) / counties.rows.reduce((a, r) => a + (r.v.land_km2 || 0), 0);
  const cByKey = counties.byKey;
  const densRamp = RAMPS.heat;
  function drawHist() {
    histHost.innerHTML = "";
    const vals = counties.rows.map((r) => ({ key: r.key, v: r.v.density, w: r.v.population }));
    hist = histogram(histHost, {
      values: vals, log: true, bins: 30, domain: [1, 30000], weighted, height: 130,
      fmt: (v) => fmtShort("float", v), unitLabel: "settlements", weightFmt: (w) => `${count3(w)} residents`,
      label: "Histogram of settlement population density",
      colorOf: (_, t) => colorScale({ type: "seq", domain: [0, 1], ramp: densRamp })(t),
      markers: [{ v: huDensity, label: `Hungary ${int(huDensity)}/km²` }],
      onHover: (bin) => link.hover(bin ? rowsHighlight(counties, bin.keys.map((k) => cByKey.get(k)), { dim: true }) : null),
      onClick: (bin) => {
        pinnedBin = pinnedBin === bin.i ? null : bin.i;
        const rows = pinnedBin != null ? bin.keys.map((k) => cByKey.get(k)) : [];
        link.base(rows.length ? rowsHighlight(counties, rows, { dim: true }) : null, { frame: rows.length > 1 });
        binInfo.innerHTML = rows.length ? `<b>${int(rows.length)}</b> settlements of ${fmtShort("float", bin.x0)}–${fmtShort("float", bin.x1)} residents/km² · ${count3(rows.reduce((a, r) => a + (r.v.population || 0), 0))} residents ${frameBtn()}<button type="button" class="adv-mini" data-clear>Clear</button>` : "";
      },
    });
  }
  binInfo.addEventListener("click", (e) => { if (e.target.closest("[data-clear]")) { pinnedBin = null; link.base(null); binInfo.innerHTML = ""; } });
  drawHist();

  // --- ageing and shrinking -------------------------------------------------------------------------------------
  const aBody = section(el, { title: "Ageing and shrinking", note: `Each dot is a settlement (Budapest by district): population change ${yrs} across, share of residents aged 65+ in the 2022 census up, size = residents, colour = density. A few settlements beyond the ends of the change axis are drawn at its edge. Drag a rectangle to select settlements; they light up on the map. Hover the map to find a settlement here.` });
  const aCtl = document.createElement("div");
  aCtl.className = "adv-row";
  aBody.appendChild(aCtl);
  aCtl.innerHTML = `<button type="button" class="adv-mini" data-map="age">Colour the map by aged 65+</button>`;
  aCtl.addEventListener("click", (e) => { const v = e.target.closest("[data-map]")?.dataset.map; if (v) picker.set(v); });
  const dDom = robustDomain(counties.rows.map((r) => r.v.density), 0.02, true) || [1, 2000];
  const dColor = colorScale({ type: "seq", domain: dDom, log: true, ramp: RAMPS.heat });
  const big = topBy(counties.rows, (r) => r.v.population, { n: 6 }).map((x) => x.r.key);
  const scatter = createScatter(aBody, {
    height: 310,
    points: counties.rows.map((r) => ({ key: r.key, x: r.v.growth, y: r.v.age, s: r.v.population, c: r.v.density, label: r.name, sub: r.sub, row: r })),
    x: { label: `Population change ${yrs}`, fmt: pctPts, domain: robustDomain(counties.rows.map((r) => r.v.growth), 0.005) || undefined },
    y: { label: "Aged 65+", fmt: (v) => fmtShort("pct", v) },
    size: { label: "Residents", fmt: count3, max: 14, min: 1.4 },
    color: (c) => dColor(c), colorLabel: "Density", colorFmt: (v) => `${fmtValue("float", v)} /km²`,
    labels: big,
    refX: fin(n.growth) ? [{ v: n.growth * 100, label: "Hungary" }] : [],
    onHover: (p) => link.hover(p ? rowsHighlight(counties, [p.row]) : null),
    onClick: (p) => counties.focus(p.row),
    onBrush: (set) => {
      const sel = set ? counties.rows.filter((r) => set.has(r.key)) : [];
      link.base(sel.length ? rowsHighlight(counties, sel, { dim: true }) : null, { frame: sel.length > 1 });
      selInfo.innerHTML = sel.length ? selSummary(sel) : "";
    },
  });
  aBody.insertAdjacentHTML("beforeend", rampLegend({ ramp: RAMPS.heat, domain: dDom, log: true, fmt: (v) => fmtShort("float", v), label: "Residents per km²" }));
  const selInfo = document.createElement("div");
  selInfo.className = "adv-brushinfo";
  aBody.appendChild(selInfo);
  function selSummary(sel) {
    const pop = sel.reduce((a, r) => a + (r.v.population || 0), 0);
    const top = [...sel].sort((a, b) => (b.v.population || 0) - (a.v.population || 0)).slice(0, 5);
    return `<b>${int(sel.length)}</b> settlements · ${count3(pop)} residents (${pct(pop / n.population)} of Hungary)<br><span class="sub">Largest: ${top.map((r) => `${esc(r.name)}, ${esc(r.sub)}`).join(" · ")}</span> ${frameBtn()}<button type="button" class="adv-mini" data-clear>Clear</button>`;
  }
  selInfo.addEventListener("click", (e) => { if (e.target.closest("[data-clear]")) { scatter.setSelected(null); link.base(null); selInfo.innerHTML = ""; } });

  el.insertAdjacentHTML("beforeend", sourcesHtml(data, ["ksh_census", "ksh_hnt"], [
    "The change map colours each town's hexes by its own change; grey hexes lie outside the towns. Switch the chart to Counties to colour every hex by its county.",
    `Residents and density are the 1 January 2026 counts (Helységnévtár); change ${esc(yrs)} and the share aged 65+ come from the censuses. They are different counts and do not divide exactly.`,
    "Settlements without a published figure are left out of the chart they lack.",
    ...(data.countiesOffMap ? [`${int(data.countiesOffMap)} of the smallest settlements are smaller than one hex, so selecting them outlines nothing on the map.`] : []),
  ]));

  return {
    onMapHover(h) {
      const r = h.cell >= 0 ? counties.rowAtCell(h.cell) : null;
      scatter.setHot(r ? r.key : null);
      hist?.setHot(r ? hist.binOf(r.v.density)?.i ?? null : null);
    },
    onEscape() {
      if (scatter.selected || pinnedBin != null) {
        scatter.setSelected(null); pinnedBin = null; link.base(null); selInfo.innerHTML = ""; binInfo.innerHTML = "";
        return true;
      }
      return false;
    },
  };
}
