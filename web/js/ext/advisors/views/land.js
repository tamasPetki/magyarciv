// Land advisor: Hungary's land cover (ESA WorldCover 2021), where each cover dominates, the counties' make-up,
// where the farm output is (2020 farm census) and the wine country (vineyards' share of farmland).
import { esc, fin, ratio } from "../core/util.js";
import { pct, int } from "../core/fmt.js";
import { euros } from "../../../format.js";
import { shareBar, barList, donut, smallMultiples } from "../core/charts.js";
import { createTable } from "../core/table.js";
import { section, tiles, segmented, lensButton, sourcesHtml, topBy, frameBtn } from "../core/view.js";
import { LAND_LABEL, LAND_COLOR, rowsHighlight } from "../core/data.js";

// WorldCover has no pasture class and almost no shrubland in Hungary: those two are left out everywhere.
const KEYS = ["forest", "crop", "grass", "wetland", "developed"];
const LENS_OF = { forest: "forest", crop: "farmland", developed: "developed" };
const WINE_MIN_POP = 500;

export function mount(ctx) {
  const { app, data, el, link } = ctx;
  const w = app.w;
  const P = w.raw.pct;
  const owner = w.raw.owner;
  const { states, counties } = data.levels;
  if (!P) {
    el.innerHTML = `<p class="adv-empty pad">world.json has no land-cover shares.</p>`;
    return {};
  }

  // --- national shares and dominant cover per hex ---------------------------------------------------------------
  const sums = Object.fromEntries(KEYS.map((k) => [k, 0]));
  const dominant = new Map(KEYS.map((k) => [k, []]));
  let cells = 0;
  for (let i = 0; i < w.grid.size; i++) {
    if (!(owner[i] >= 0)) continue;
    let tot = 0, best = null, bv = 0;
    for (const k of KEYS) {
      const v = P[k]?.[i] || 0;
      tot += v;
      if (v > bv) { bv = v; best = k; }
    }
    if (tot <= 0) continue; // no land-cover samples
    cells++;
    for (const k of KEYS) sums[k] += P[k]?.[i] || 0;
    dominant.get(best).push(i);
  }
  const share = Object.fromEntries(KEYS.map((k) => [k, cells ? sums[k] / (cells * 100) : 0]));
  const natFood = app.data.nation.nation?.yields?.food;

  el.insertAdjacentHTML("beforeend", tiles([
    { label: "Forest", value: pct(share.forest, 0), sub: "tree cover", color: LAND_COLOR.forest },
    { label: "Cropland", value: pct(share.crop, 0), sub: "of the land", color: LAND_COLOR.crop },
    { label: "Built-up", value: pct(share.developed, 1), sub: "buildings and roads", color: LAND_COLOR.developed },
    ...(fin(natFood) ? [{ label: "Farm output", value: euros(natFood), sub: "standard output, 2020", color: "#7fbf3f" }] : []),
  ]));

  // --- composition ----------------------------------------------------------------------------------------------
  const cBody = section(el, { title: "What covers the country", kicker: "Hungary", note: "Share of the land in each cover type (ESA WorldCover 2021, averaged over every hex). Hover a type to light up the hexes where it is the largest cover; click to keep them lit." });
  let pinned = null;
  const parts = KEYS.map((k) => ({ key: k, label: LAND_LABEL[k], value: share[k], color: LAND_COLOR[k], text: pct(share[k]) })).sort((a, b) => b.value - a.value);
  const domHighlight = (k, dim = true) => (dominant.has(k) ? { cells: new Set(dominant.get(k)), dimOthers: dim, color: LAND_COLOR[k] } : null);
  const sb = shareBar(cBody, {
    parts,
    onHover: (p) => link.hover(p ? { ...domHighlight(p.key), color: "#fff3c4" } : null),
    onClick: (p) => pin(pinned === p.key ? null : p.key),
  });
  const pinInfo = document.createElement("div");
  pinInfo.className = "adv-brushinfo";
  cBody.appendChild(pinInfo);
  const lensRow = document.createElement("div");
  lensRow.className = "adv-row";
  for (const [id, label] of [["forest", "Forest lens"], ["farmland", "Cropland lens"], ["developed", "Built-up lens"]]) {
    const b = lensButton(app, id, label);
    if (b) lensRow.appendChild(b);
  }
  cBody.appendChild(lensRow);
  function pin(k) {
    pinned = k;
    sb.setSelected(k);
    link.base(k ? domHighlight(k) : null, { frame: true });
    if (!k) { pinInfo.innerHTML = ""; return; }
    const n = dominant.get(k).length;
    const lens = LENS_OF[k] && app.lensById.get(LENS_OF[k]);
    pinInfo.innerHTML = `<b>${esc(LAND_LABEL[k])}</b> is the largest cover on <b>${int(n)}</b> hexes (${pct(n / cells, 0)} of the land hexes) and covers ${pct(share[k])} of all land.
      ${lens ? `<button type="button" class="adv-mini" data-lens="${lens.id}">Show the ${esc(lens.name)} lens</button>` : ""}${frameBtn()}<button type="button" class="adv-mini" data-clear>Clear</button>`;
  }
  pinInfo.addEventListener("click", (e) => {
    if (e.target.closest("[data-clear]")) pin(null);
    const l = e.target.closest("[data-lens]")?.dataset.lens;
    if (l) app.setLens(l);
  });

  // --- per county -----------------------------------------------------------------------------------------------
  const sBody = section(el, { title: "The counties' make-up", note: "Each county's land by cover type (Budapest on its own). Sort by any cover; hover a county to outline it, click to open it." });
  const stRows = states.rows.filter((r) => KEYS.some((k) => fin(r.v[`land_${k}`])));
  const comp = (r) => `<span class="adv-minibar">${KEYS.map((k) => {
    const v = r.v[`land_${k}`];
    return fin(v) && v > 0 ? `<i style="width:${(v * 100).toFixed(2)}%;background:${LAND_COLOR[k]}" title="${esc(`${LAND_LABEL[k]} ${pct(v)}`)}"></i>` : "";
  }).join("")}</span>`;
  const domOf = (r) => KEYS.reduce((b, k) => ((r.v[`land_${k}`] ?? -1) > (r.v[`land_${b}`] ?? -1) ? k : b), KEYS[0]);
  let sortKey = "forest";
  const colsFor = (k) => [
    { key: "name", label: "County", align: "l", width: "minmax(0,1.1fr)", value: (r) => r.name, text: (r) => r.name },
    { key: "comp", label: "Land", align: "l", width: "minmax(0,1.6fr)", value: (r) => r.v[`land_${k}`], html: comp, title: `Sort by ${LAND_LABEL[k].toLowerCase()}` },
    { key: "share", label: LAND_LABEL[k], value: (r) => r.v[`land_${k}`], html: (r) => `<span class="dot" style="background:${LAND_COLOR[k]}"></span>${pct(r.v[`land_${k}`], 0)}` },
    { key: "dom", label: "Largest", align: "l", width: "minmax(0,.9fr)", value: (r) => LAND_LABEL[domOf(r)], text: (r) => LAND_LABEL[domOf(r)] },
  ];
  const sortSeg = document.createElement("div");
  sortSeg.className = "adv-row";
  sBody.appendChild(sortSeg);
  segmented(sortSeg, {
    label: "Sort by", value: sortKey,
    options: KEYS.map((k) => ({ value: k, label: LAND_LABEL[k] })),
    onChange: (k) => { sortKey = k; table.setColumns(colsFor(k), { key: "share", dir: "desc" }); drawShape(); },
  });
  let shape = "table";
  segmented(sortSeg, { label: "Show as", value: shape, options: [{ value: "table", label: "Table" }, { value: "grid", label: "Grid" }], onChange: (v) => { shape = v; drawShape(); } });
  const tableHost = document.createElement("div");
  const gridHost = document.createElement("div");
  sBody.append(tableHost, gridHost);
  const table = createTable(tableHost, {
    caption: "Land cover by county", rank: true, maxHeight: 320, rows: stRows, columns: colsFor(sortKey), sort: { key: "share", dir: "desc" },
    onHover: (r) => link.hover(r ? rowsHighlight(states, [r]) : null),
    onClick: (r) => states.focus(r),
  });
  // Small multiples: one donut per county, sorted by the chosen cover.
  let grid = null;
  function drawShape() {
    tableHost.hidden = shape !== "table";
    gridHost.hidden = shape !== "grid";
    if (shape !== "grid") return;
    gridHost.innerHTML = "";
    const sorted = [...stRows].sort((a, b) => (b.v[`land_${sortKey}`] ?? -1) - (a.v[`land_${sortKey}`] ?? -1));
    grid = smallMultiples(gridHost, {
      min: 104,
      items: sorted.map((r) => ({ key: r.key, label: r.name, sub: pct(r.v[`land_${sortKey}`], 0), row: r })),
      render: (cell, it) => donut(cell, {
        interactive: false, size: 62, thickness: 12,
        parts: KEYS.map((k) => ({ key: k, label: LAND_LABEL[k], value: it.row.v[`land_${k}`], color: LAND_COLOR[k] })),
        center: { big: pct(it.row.v[`land_${sortKey}`], 0), small: "" },
        ariaLabel: `${it.row.name}: ${KEYS.map((k) => `${LAND_LABEL[k]} ${pct(it.row.v[`land_${k}`], 0)}`).join(", ")}`,
      }),
      onHover: (it) => link.hover(it ? rowsHighlight(states, [it.row]) : null),
      onClick: (it) => states.focus(it.row),
    });
  }
  drawShape();

  // --- farm output ----------------------------------------------------------------------------------------------
  const food = app.data.nation.yields?.find((y) => y.key === "food");
  const fBody = section(el, { title: "Where the farm output is", note: "Agricultural standard output of the farms registered in each area, in euros (2020 farm census, KSH). A town counts only its own settlement, not its surroundings." });
  const fHost = document.createElement("div");
  let fLevel = "states";
  segmented(fBody, { label: "Areas", value: fLevel, options: [{ value: "states", label: "Counties" }, { value: "metros", label: "Towns" }], onChange: (v) => { fLevel = v; drawFood(); } });
  fBody.appendChild(fHost);
  function drawFood() {
    fHost.innerHTML = "";
    const lv = data.levels[fLevel];
    const list = topBy(lv.rows, (r) => r.v.y_food, { n: 10 });
    barList(fHost, {
      rank: true, ariaLabel: "Agricultural standard output",
      rows: list.map((x) => {
        const sh = ratio(x.v, natFood);
        return { key: x.r.key, label: x.r.name, sub: fin(sh) ? `${pct(sh)} of the national output` : "", value: x.v, text: euros(x.v), color: food?.color, row: x.r };
      }),
      onHover: (r) => link.hover(r ? rowsHighlight(lv, [r.row]) : null),
      onClick: (r) => lv.focus(r.row),
    });
  }
  drawFood();

  // --- wine country ---------------------------------------------------------------------------------------------
  if (counties) {
    const wBody = section(el, { title: "Wine country", note: `Settlements where vineyards take the largest share of the farms' land (2020 farm census, KSH). Only settlements of ${int(WINE_MIN_POP)}+ residents, so a handful of farms cannot top the list.` });
    const wine = topBy(counties.rows, (r) => r.v.vineyards, { n: 12, min: WINE_MIN_POP });
    barList(wBody, {
      rank: true, ariaLabel: "Vineyards' share of farmland",
      rows: wine.map((x) => ({ key: x.r.key, label: x.r.name, sub: states.byKey.get(x.r.v.state)?.name || "", value: x.v, text: pct(x.v, 0), color: "#b8781f", row: x.r })),
      onHover: (r) => link.hover(r ? rowsHighlight(counties, [r.row]) : null),
      onClick: (r) => counties.focus(r.row),
    });
    const wRow = document.createElement("div");
    wRow.className = "adv-row";
    const wb = lensButton(app, "vineyards", "Vineyards lens");
    if (wb) { wRow.appendChild(wb); wBody.appendChild(wRow); }
  }

  el.insertAdjacentHTML("beforeend", sourcesHtml(data, ["worldcover", "ksh_timea", "ksh_hnt"], [
    "Land cover is ESA WorldCover 2021 read from its ~300 m overview and sampled at about 400 points per hex, so narrow features (a village, a strip of riverside forest) blur into their surroundings.",
    "Built-up is WorldCover's built-up class: buildings and paved surfaces. Gardens, parks and street trees inside towns count as grassland, cropland or forest, so built-up is smaller than a town's whole extent.",
    "Forest is WorldCover's tree cover, which does not split forest types. WorldCover has no pasture class: grazed land is in grassland. Its shrubland (under 0.01% of the land) and bare / sparse vegetation classes are not shown, so the shares do not add to exactly 100%.",
    "Standard output is the EU's standardised value of what a farm's crops and livestock normally produce, not its actual sales or income. It is counted where the farm is registered, which need not be where its land lies.",
    "Vineyards are their share of the farmland used by the farms in the settlement (2020 farm census).",
  ]));

  return {
    onMapHover(h) {
      const r = h.cell >= 0 ? states.rowAtCell(h.cell) : null;
      table.setHot(r ? r.key : null);
      if (shape === "grid") grid?.setHot(r ? r.key : null);
      if (h.cell >= 0 && owner[h.cell] >= 0) {
        let best = null, bv = 0;
        for (const k of KEYS) { const v = P[k]?.[h.cell] || 0; if (v > bv) { bv = v; best = k; } }
        sb.setHot(best);
      } else sb.setHot(null);
    },
    onEscape() {
      if (pinned) { pin(null); return true; }
      return false;
    },
  };
}
