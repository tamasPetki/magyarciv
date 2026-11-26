// Military advisor ("General"): the sites of the Hungarian Defence Forces as mapped in OpenStreetMap (outlines of one
// site merged, measured by the area of their union), the air bases listed in Wikidata, the largest training areas,
// military land by county and the Encampment towns. No headcount or budget is published by site or county, so none
// is shown.
import { esc, fin, el as mk } from "../core/util.js";
import { int } from "../core/fmt.js";
import { stackedBars, sizeLegend, swatchLegend } from "../core/charts.js";
import { createTable } from "../core/table.js";
import { section, tiles, chips, segmented, mapPicker, sourcesHtml } from "../core/view.js";
import { rowsHighlight, extendData } from "../core/data.js";
import { stateLens } from "../core/lenses.js";
import { frameBox, focusPoint } from "../core/frame.js";

// Original colours per kind of site.
const COMP_COLOR = { air_base: "#6fb3e0", training_area: "#c24a3e", naval_base: "#3f6fc2", barracks: "#a8bd78" };
const COMP_SHORT = { air_base: "Airfield", training_area: "Training", naval_base: "Harbour", barracks: "Barracks etc." };
const TIER_LABEL = { major: "Major", base: "Base", site: "Site" };
const AREA_CAP = 60; // km²: circles stop growing here (the two largest ranges are 66 and 91 km²)
const STEEL_RAMP = ["#141b26", "#2a3a52", "#46627f", "#6f91ad", "#a9c3d6", "#eef4f8"];
const km2 = (a) => (fin(a) ? `${a >= 10 ? int(a) : a.toFixed(a >= 1 ? 1 : 2)} km²` : "–");

export async function mount(ctx) {
  const { app, data, el, link } = ctx;
  await extendData(data, ["military"]);
  const mil = app.data.military;
  if (!mil) {
    el.innerHTML = `<p class="adv-empty pad">military.json is not built, so the General has nothing to report.</p>`;
    return {};
  }
  const { states: stLevel, metros } = data.levels;
  const comps = (mil.components || []).map((c) => ({ ...c, color: COMP_COLOR[c.id] || "#9a9aa8", short: COMP_SHORT[c.id] || c.name }));
  const compById = new Map(comps.map((c) => [c.id, c]));
  const insts = (mil.installations || []).map((it) => ({ ...it, key: it.id }));
  const instByKey = new Map(insts.map((it) => [it.key, it]));
  const nat = mil.national || {};
  const vint = mil.vintage || {};
  const rules = mil.rules || {};
  const stateIdx = (abbr) => stLevel.byKey.get(abbr)?.ref ?? null;
  const stateName = (abbr) => stLevel.byKey.get(abbr)?.name || abbr || "–";
  const instCells = (it) => (it.cells && it.cells.length ? it.cells : it.cell != null ? [it.cell] : []);
  const cellInst = new Map();
  for (const it of insts) for (const c of it.cells || []) if (!cellInst.has(c)) cellInst.set(c, it);
  const cellRange = new Map();
  for (const r of mil.ranges || []) for (const c of r.cells || []) if (!cellRange.has(c)) cellRange.set(c, r);

  const st = { comps: new Set(comps.map((c) => c.id)), tier: "big", state: null };

  // --- headline -------------------------------------------------------------------------------------------------
  const airs = insts.filter((it) => it.air_base);
  el.insertAdjacentHTML("beforeend", tiles([
    { label: "Military sites", value: int(nat.installations), sub: `${int(nat.major)} major · ${int(nat.base)} bases · ${int(nat.site)} smaller sites`, color: "#a9c3d6" },
    { label: "Mapped military land", value: km2(nat.area_km2), sub: `union of ${int(nat.outlines)} OpenStreetMap outlines` },
    { label: "Air bases", value: int(airs.length), sub: airs.map((a) => a.air_base.icao).filter(Boolean).join(" · ") || "Wikidata" },
  ]) + `<p class="adv-callout">The Defence Forces publish no headcount or budget by site or county, so the map sizes sites by the military land mapped in OpenStreetMap.</p>`);

  // --- map colour -----------------------------------------------------------------------------------------------
  const mapRow = mk("div", "adv-sec adv-mapsec");
  el.appendChild(mapRow);
  const landLens = () => stateLens(data, "mil-land", (abbr) => mil.states?.[abbr]?.area_km2 ?? null, {
    name: "Military land", emoji: "🛡️", format: "km2", unit: "km² mapped", ramp: STEEL_RAMP, source: "osm_military",
    description: `Mapped military land of each county's sites (${vint.installations || "OpenStreetMap"}): the union of their outlines, counted in the county holding most of each site.`,
  });
  mapPicker(ctx, mapRow, {
    value: "terrain",
    options: [{ value: "terrain", label: "Terrain", lens: () => null }, { value: "land", label: "Military land", lens: landLens }],
  });

  // --- installations --------------------------------------------------------------------------------------------
  const iBody = section(el, {
    title: "Military sites", kicker: esc(vint.installations || "OpenStreetMap"),
    note: `Circle area follows the mapped military land (capped at ${int(AREA_CAP)} km²; an air base without a mapped outline is a dot). ${esc(rules.tier || "")}`,
  });
  const counts = new Map();
  for (const it of insts) counts.set(it.component, (counts.get(it.component) || 0) + 1);
  const compChips = chips(iBody, {
    label: "Kinds",
    items: comps.filter((c) => counts.get(c.id)).map((c) => ({ key: c.id, label: c.short, color: c.color, count: counts.get(c.id) })),
    onChange: (on) => { st.comps = on; apply(); },
  });
  const tRow = mk("div", "adv-row");
  iBody.appendChild(tRow);
  segmented(tRow, {
    label: "Size", value: st.tier,
    options: [{ value: "major", label: "Major" }, { value: "big", label: "Major & bases" }, { value: "all", label: "Every site" }],
    onChange: (v) => { st.tier = v; apply(); },
  });
  const stateChip = mk("div", "adv-row adv-filterbar");
  iBody.appendChild(stateChip);
  stateChip.addEventListener("click", (e) => { if (e.target.closest("[data-clear-state]")) setState(null); });
  const legend = mk("div");
  legend.innerHTML = sizeLegend([1, 10, AREA_CAP], (v) => 14 * Math.sqrt(v / AREA_CAP), (v) => `${int(v)} km²`, "Circle area = mapped military land");
  iBody.appendChild(legend);
  const instTable = createTable(iBody, {
    caption: "Military sites", search: "Search sites, places, counties", rank: true, maxHeight: 300,
    searchText: (r) => `${r.name} ${r.place || ""} ${stateName(r.state)} ${(r.parts || []).join(" ")}`,
    columns: [
      { key: "name", label: "Site", align: "l", width: "minmax(0,1.9fr)", value: (r) => r.name, html: (r) => `<i class="dot" style="background:${esc(compById.get(r.component)?.color || "#999")}"></i>${esc(r.name)}${r.named ? "" : ` <span class="sub">unnamed</span>`}`, tip: (r) => `${r.name} · ${compById.get(r.component)?.name || r.component}${r.parts?.length ? ` · includes ${r.parts.join(", ")}` : ""}` },
      { key: "component", label: "Kind", align: "l", width: "minmax(0,.9fr)", hideBelow: 400, value: (r) => compById.get(r.component)?.short, text: (r) => compById.get(r.component)?.short || r.component },
      { key: "tier", label: "Tier", align: "l", width: "46px", value: (r) => ({ major: 0, base: 1, site: 2 })[r.tier], text: (r) => TIER_LABEL[r.tier] || r.tier },
      { key: "place", label: "Place", align: "l", width: "minmax(0,1fr)", hideBelow: 460, value: (r) => r.place, text: (r) => r.place || "–", tip: (r) => `${r.place || ""}, ${stateName(r.state)}` },
      { key: "area", label: "Area", width: "minmax(0,.8fr)", value: (r) => r.area_km2, text: (r) => km2(r.area_km2), title: "Mapped military land: the union of the site's OpenStreetMap outlines" },
    ],
    rows: [], sort: { key: "area", dir: "desc" },
    onHover: (r) => {
      link.hover(r ? { cells: new Set(instCells(r)), label: r.name } : null);
      bubbles.setHot(r ? r.key : null);
    },
    onClick: (r) => flyTo(r),
  });
  function flyTo(r) {
    if (r.cells && r.cells.length > 2) {
      const b = app.highlightBounds({ cells: new Set(r.cells) });
      if (b) return frameBox(app, b, { pad: 60, maxScale: 3 });
    }
    focusPoint(app, r.x, r.y, Math.min(app.cam.maxScale, Math.max(app.cam.scale, (app.cam.fitScale || 1) * 3)));
  }

  // --- air bases ------------------------------------------------------------------------------------------------
  const aBody = section(el, { title: "Air bases", kicker: esc(vint.air_bases || "Wikidata"), note: esc(rules.air_bases || "") });
  const aTable = createTable(aBody, {
    caption: "Air bases", maxHeight: 200,
    columns: [
      { key: "name", label: "Air base (Wikidata)", align: "l", width: "minmax(0,2fr)", value: (r) => r.air_base.name, html: (r) => `${esc(r.air_base.name)}${r.air_base.name !== r.name ? ` <span class="sub">${esc(r.name)}</span>` : ""}` },
      { key: "icao", label: "ICAO", align: "l", width: "52px", value: (r) => r.air_base.icao, text: (r) => r.air_base.icao || "–" },
      { key: "place", label: "Place", align: "l", width: "minmax(0,1fr)", value: (r) => r.place, text: (r) => r.place || "–" },
      { key: "area", label: "Area", width: "minmax(0,.8fr)", value: (r) => r.area_km2, text: (r) => km2(r.area_km2), title: "Mapped military land (none when no outline is mapped)" },
    ],
    rows: airs, sort: { key: "area", dir: "desc" },
    onHover: (r) => link.hover(r ? { cells: new Set(instCells(r)), label: r.air_base.name } : null),
    onClick: (r) => flyTo(r),
  });

  // --- by county ------------------------------------------------------------------------------------------------
  const sBody = section(el, {
    title: "Military land by county",
    note: "Mapped military land by kind of site, each site counted in the county holding most of it. Click a county to see its sites.",
  });
  const sHost = mk("div");
  sBody.appendChild(sHost);
  const sLegend = mk("div");
  sBody.appendChild(sLegend);
  let stacks = null;
  function drawStates() {
    const by = new Map();
    for (const it of insts) {
      if (!it.state || !fin(it.area_km2)) continue;
      const p = by.get(it.state) || {};
      p[it.component] = (p[it.component] || 0) + it.area_km2;
      by.set(it.state, p);
    }
    const rows = Object.entries(mil.states || {})
      .map(([abbr, s]) => ({ key: abbr, label: stateName(abbr), sub: `${int(s.installations)} sites`, parts: by.get(abbr) || {}, total: s.area_km2, text: km2(s.area_km2) }))
      .filter((r) => r.total > 0)
      .sort((a, b) => b.total - a.total);
    const keys = comps.filter((c) => counts.get(c.id)).map((c) => ({ key: c.id, label: c.name, color: c.color }));
    sHost.innerHTML = "";
    stacks = stackedBars(sHost, {
      rows, keys, fmt: km2, ariaLabel: "Military land by county",
      onHover: (x) => {
        if (!x) return link.hover(null);
        const i = stateIdx(x.row.key);
        link.hover(i != null ? { states: new Set([i]), dimOthers: true, label: x.row.label } : null);
      },
      onClick: (x) => setState(st.state === x.row.key ? null : x.row.key, true),
    });
    if (st.state) stacks.setSelected(st.state);
    sLegend.innerHTML = swatchLegend(keys);
  }

  // --- training areas -------------------------------------------------------------------------------------------
  const rBody = section(el, { title: "Training areas", note: esc(rules.ranges || "") });
  const ranges = (mil.ranges || []).map((r) => ({ ...r, key: r.id }));
  const rTable = createTable(rBody, {
    caption: "Largest training areas", rank: true, maxHeight: 200,
    columns: [
      { key: "name", label: "Training area", align: "l", width: "minmax(0,2fr)", value: (r) => r.name, html: (r) => `<i class="dot" style="background:${esc(COMP_COLOR.training_area)}"></i>${esc(r.name)}`, tip: (r) => (r.parts?.length ? `${r.name}: ${r.parts.join(", ")}` : r.name) },
      { key: "place", label: "Place", align: "l", width: "minmax(0,1fr)", value: (r) => r.place, text: (r) => r.place || "–", tip: (r) => `${r.place || ""}, ${stateName(r.state)}` },
      { key: "area", label: "Area", width: "minmax(0,.9fr)", value: (r) => r.area_km2, text: (r) => km2(r.area_km2), bar: { max: Math.max(...ranges.map((r) => r.area_km2 || 0), 1), color: "rgba(194,74,62,.3)" } },
    ],
    rows: ranges, sort: { key: "area", dir: "desc" },
    onHover: (r) => link.hover(r ? { cells: new Set(r.cells || []), dimOthers: true, color: "#f09a7f", label: r.name } : null),
    onClick: (r) => { const b = app.highlightBounds({ cells: new Set(r.cells || []) }); if (b) frameBox(app, b, { pad: 60, maxScale: 2.6 }); },
  });
  if (ranges.some((r) => r.parts?.length)) {
    rBody.insertAdjacentHTML("beforeend", `<p class="adv-note">Merged outlines: ${ranges.filter((r) => r.parts?.length).map((r) => `<b>${esc(r.name)}</b> includes ${r.parts.map(esc).join(", ")}`).join("; ")}.</p>`);
  }

  // --- encampments ----------------------------------------------------------------------------------------------
  const gBody = section(el, { title: "Encampment towns", note: esc(rules.encampment || mil.rule || "") });
  const garrisons = Object.entries(mil.cities || {}).map(([id, c]) => ({ ...c, key: id, row: metros.byKey.get(id) })).filter((g) => g.row);
  const siteNames = (g) => (g.installations || []).map((id) => instByKey.get(id)?.name || id);
  const gTable = createTable(gBody, {
    caption: "Encampment towns", rank: true, maxHeight: 250, search: "Search towns",
    searchText: (g) => `${g.row.name} ${siteNames(g).join(" ")}`,
    columns: [
      { key: "name", label: "Town", align: "l", width: "minmax(0,1.2fr)", value: (g) => g.row.name, html: (g) => `${esc(g.row.name)} <span class="sub">${esc(g.row.sub || "")}</span>` },
      { key: "tier", label: "Tier", align: "l", width: "minmax(0,.7fr)", value: (g) => (g.tier === "fortress" ? 0 : 1), text: (g) => (g.tier === "fortress" ? "Fortress" : "Garrison") },
      { key: "sites", label: "Sites nearby", align: "l", width: "minmax(0,2fr)", value: (g) => siteNames(g)[0], text: (g) => siteNames(g).join(", "), tip: (g) => siteNames(g).join(", ") },
    ],
    rows: garrisons, sort: { key: "tier", dir: "asc" },
    onHover: (g) => link.hover(g ? rowsHighlight(metros, [g.row]) : null),
    onClick: (g) => metros.focus(g.row),
  });

  const dropped = nat.outlines_dropped || {};
  el.insertAdjacentHTML("beforeend", sourcesHtml(data, mil.sources || ["osm_military", "wikidata_airbases"], [
    esc(mil.caveats || ""),
    esc(rules.installations || ""),
    Object.keys(dropped).length ? `Outlines left out: ${Object.entries(dropped).map(([k, n]) => `${esc(DROP_LABEL[k] || k)} ${int(n)}`).join(", ")}.` : "",
    "Tiers come from mapped area, never headcount: a major training area can have few people, a small headquarters many.",
  ].filter(Boolean)));

  // --- map ------------------------------------------------------------------------------------------------------
  const bubbles = ctx.bubbles("bases", {
    rMax: 14, minR: 2.6, alpha: 0.6,
    tip: (b) => {
      const it = b.it, c = compById.get(it.component);
      return `<b>${esc(it.name)}</b><br>${esc(c?.name || it.component)} · ${esc(TIER_LABEL[it.tier] || it.tier)}${fin(it.area_km2) ? ` · ${km2(it.area_km2)}` : ""}<br><span class="sub">${esc(it.place || "")}, ${esc(stateName(it.state))}</span>`;
    },
    onHover: (b) => {
      instTable.setHot(b ? b.key : null);
      link.hover(b && b.it.cells?.length ? { cells: new Set(b.it.cells), noBeacon: true } : null);
    },
    onClick: (b) => { instTable.setHot(b.key); flyTo(b.it); },
  });

  function visible() {
    return insts.filter((it) => st.comps.has(it.component) && (st.tier === "all" || it.tier === "major" || (st.tier === "big" && it.tier === "base")) && (!st.state || it.state === st.state));
  }
  function setState(abbr, fly = false) {
    st.state = abbr;
    stacks?.setSelected(abbr || null);
    apply();
    const i = abbr ? stateIdx(abbr) : null;
    if (i != null && fly) {
      const b = app.highlightBounds({ states: new Set([i]) });
      if (b) frameBox(app, b, { pad: 30, maxScale: 2.6 });
    }
  }
  function apply() {
    const vis = visible();
    instTable.setRows(vis);
    bubbles.set(vis.map((it) => ({ key: it.key, x: it.x, y: it.y, value: fin(it.area_km2) ? Math.min(AREA_CAP, it.area_km2) : 0, color: compById.get(it.component)?.color || "#999", it })), { vMax: AREA_CAP });
    const i = st.state ? stateIdx(st.state) : null;
    link.base(i != null ? { states: new Set([i]), dimOthers: true } : null);
    stateChip.innerHTML = st.state
      ? `<span class="adv-fchip">County: <b>${esc(stateName(st.state))}</b> · ${int(vis.length)} sites<button type="button" data-clear-state aria-label="Clear the county filter">✕</button></span>`
      : "";
  }
  drawStates();
  apply();

  return {
    onMapHover(h) {
      const owner = h.cell >= 0 ? app.w.raw.owner[h.cell] : -1;
      const abbr = owner >= 0 ? stLevel.rows[owner]?.key : null;
      stacks?.setHot(abbr || null);
      const r = h.cell >= 0 ? cellRange.get(h.cell) : null;
      rTable.setHot(r ? r.id : null, !!r);
      // A fort or range drawn by the map-art layer names its record; otherwise the site covering the hex.
      const inst = h.item?.kind === "fort" ? instByKey.get(h.item.data?.id) : h.cell >= 0 ? cellInst.get(h.cell) : null;
      if (inst) instTable.setHot(inst.key);
      aTable.setHot(inst?.air_base ? inst.key : null, false);
      if (h.item?.kind === "range") rTable.setHot(h.item.data?.id ?? null);
      const m = h.cell >= 0 ? metros.rowAtCell(h.cell) : null;
      gTable.setHot(m && mil.cities?.[m.key] ? m.key : null, false);
    },
    onMapClick(ev) {
      const fort = ev.item?.kind === "fort" ? instByKey.get(ev.item.data?.id) : null;
      if (fort) { instTable.setHot(fort.key); flyTo(fort); return true; }
      // A click on a county (not a town) filters the General's view to it; a second click clears it.
      if (ev.city || ev.state == null) return false;
      const abbr = stLevel.rows[ev.state]?.key;
      if (!abbr) return false;
      setState(st.state === abbr ? null : abbr);
      return true;
    },
    onEscape() {
      if (st.state) { setState(null); return true; }
      return false;
    },
  };
}

const DROP_LABEL = { police: "police", sport: "sport and model flying", building: "single buildings", former: "former sites", civilian: "civilian agencies", tiny: "under 1,000 m²" };
