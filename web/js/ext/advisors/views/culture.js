// Culture advisor ("Keeper of Wonders"): wonders by published rule (wonders.json: World Heritage Sites, national
// parks, the largest universities, the most-documented landmarks) and faith from the 2022 census (the Faith lenses
// and counties.json columns).
import { esc, fin, el as mk, colorScale } from "../core/util.js";
import { int, count3 } from "../core/fmt.js";
import { barList, shareBar } from "../core/charts.js";
import { section, tiles, segmented, mapPicker, sourcesHtml } from "../core/view.js";
import { rowsHighlight } from "../core/data.js";
import { frameBox, focusPoint } from "../core/frame.js";

const KIND = {
  natural: { label: "Nature", color: "#6aa84f" },
  university: { label: "Universities", color: "#4a86d6" },
  landmark: { label: "Landmarks", color: "#e0b54c" },
};
const RULE_TITLE = { world_heritage: "World Heritage Sites", national_park: "National parks", university: "Universities", landmark: "Landmarks" };

export async function mount(ctx) {
  const { app, data, el, link } = ctx;
  const won = await app.loadData("wonders");
  const { states: stLevel, counties } = data.levels;
  const lensFaith = app.lensById?.get("faith"), lensTrad = app.lensById?.get("faith_tradition");

  // --- headline -------------------------------------------------------------------------------------------------
  const wonders = (won?.wonders || []).map((w) => ({ ...w, key: w.id }));
  const byRule = (id) => wonders.filter((w) => w.rule === id).length;
  const byKind = (k) => wonders.filter((w) => w.kind === k).length;
  let members = null;
  if (counties) {
    let a = 0, p = 0;
    for (const r of counties.rows) if (fin(r.v.faith) && fin(r.v.population)) { a += (r.v.faith / 100) * r.v.population; p += r.v.population; }
    members = p ? (a / p) * 100 : null;
  }
  const nat = won?.national || {};
  el.insertAdjacentHTML("beforeend", tiles([
    { label: "Wonders", value: int(wonders.length), sub: `${byRule("world_heritage")} World Heritage · ${byRule("national_park")} national parks · ${byRule("university")} universities · ${byRule("landmark")} landmarks` },
    { label: "Students", value: fin(nat.students) ? count3(nat.students) : "–", sub: `in ${fin(nat.institutions) ? int(nat.institutions) : "–"} institutions, ${esc(nat.students_term || "")} (FIR)` },
    { label: "Religious ≈", value: fin(members) ? `${members.toFixed(0)} / 100` : "–", sub: "residents naming a church or religious community, census 2022" },
  ]));

  // --- map colour -----------------------------------------------------------------------------------------------
  const mapRow = mk("div", "adv-sec adv-mapsec");
  el.appendChild(mapRow);
  const picker = mapPicker(ctx, mapRow, {
    value: "terrain",
    options: [
      { value: "terrain", label: "Terrain", lens: () => null },
      ...(lensFaith ? [{ value: "faith", label: "Religious", lens: () => "faith" }] : []),
      ...(lensTrad ? [{ value: "trad", label: "Largest community", lens: () => "faith_tradition" }] : []),
    ],
  });

  // --- wonders --------------------------------------------------------------------------------------------------
  let wonderBars = [];
  const bubbles = ctx.bubbles("wonders", {
    rMax: 9, minR: 9, alpha: 0.28,
    tip: (b) => `<b>${esc(b.it.name)}</b><br>${esc(RULE_TITLE[b.it.rule] || b.it.kind)} #${b.it.rank} · ${esc(metricText(b.it))}`,
    onHover: (b) => { for (const w of wonderBars) w.setHot(b ? b.key : null); },
    onClick: (b) => flyTo(b.it),
  });
  if (won && wonders.length) {
    const wBody = section(el, { title: "Wonders", kicker: "Each chosen by a published rule", note: "Hover a wonder to find it on the map; click to fly there. World Heritage Sites are listed by year of inscription, national parks by area, universities by students and landmarks by the number of Wikipedia language editions about them." });
    let kind = "all";
    segmented(wBody, {
      label: "Kind", value: kind,
      options: [{ value: "all", label: "All" }, ...Object.entries(KIND).filter(([k]) => byKind(k)).map(([k, v]) => ({ value: k, label: v.label }))],
      onChange: (v) => { kind = v; drawWonders(); },
    });
    const wHost = mk("div");
    wBody.appendChild(wHost);
    function drawWonders() {
      wHost.innerHTML = "";
      wonderBars = [];
      const vis = wonders.filter((w) => kind === "all" || w.kind === kind);
      for (const rule of won.rules || []) {
        const list = vis.filter((w) => w.rule === rule.id);
        if (!list.length) continue;
        wHost.insertAdjacentHTML("beforeend", `<h4 class="adv-h4">${esc(RULE_TITLE[rule.id] || rule.id)}</h4><p class="adv-note adv-rule">${esc(rule.text)}</p>`);
        const host = mk("div");
        wHost.appendChild(host);
        wonderBars.push(barList(host, {
          rank: true, compact: true, ariaLabel: RULE_TITLE[rule.id] || rule.id,
          rows: list.map((w) => ({ key: w.key, label: w.rule === "university" ? w.name : w.short || w.name, full: w.name, sub: w.town !== (w.short || w.name) ? w.town : null, value: barValue(w), text: metricText(w), color: KIND[w.kind]?.color })),
          onHover: (r) => {
            const w = r ? wonders.find((x) => x.key === r.key) : null;
            link.hover(w ? { cells: new Set(w.cells && w.cells.length ? w.cells : w.cell != null ? [w.cell] : []), label: w.short || w.name } : null);
            bubbles.setHot(w ? w.key : null);
          },
          onClick: (r) => flyTo(wonders.find((x) => x.key === r.key)),
        }));
      }
      bubbles.set(vis.filter((w) => fin(w.x) && fin(w.y)).map((w) => ({ key: w.key, x: w.x, y: w.y, value: 1, color: KIND[w.kind]?.color || "#ccc", it: w })), { vMax: 1 });
    }
    drawWonders();
    wBody.insertAdjacentHTML("beforeend", `<p class="adv-note">Map markers: <i class="dot" style="background:${KIND.natural.color}"></i>nature · <i class="dot" style="background:${KIND.university.color}"></i>university · <i class="dot" style="background:${KIND.landmark.color}"></i>landmark or cultural site.</p>`);
  } else el.insertAdjacentHTML("beforeend", `<p class="adv-empty pad">wonders.json is not built.</p>`);
  function flyTo(w) {
    if (!w) return;
    if (w.cells && w.cells.length > 2) {
      const b = app.highlightBounds({ cells: new Set(w.cells) });
      if (b) return frameBox(app, b, { pad: 60, maxScale: 3 });
    }
    focusPoint(app, w.x, w.y, Math.min(app.cam.maxScale, Math.max(app.cam.scale, (app.cam.fitScale || 1) * 3.2)));
  }

  // --- faith ----------------------------------------------------------------------------------------------------
  let faithStates = null;
  if (counties && lensTrad) {
    const fBody = section(el, { title: "Faith", kicker: "Census 2022" });
    fBody.insertAdjacentHTML("beforeend", `<p class="adv-callout adv-caveat">${esc(lensTrad.note || lensFaith?.note || "")}</p>`);
    const cats = lensTrad.categories || [];
    const catByName = new Map(cats.map((c) => [c.name, c]));
    const popBy = new Map();
    for (const r of counties.rows) {
      const c = catByName.get(r.v.faith_tradition);
      if (c && fin(r.v.population)) popBy.set(c.id, (popBy.get(c.id) || 0) + r.v.population);
    }
    fBody.insertAdjacentHTML("beforeend", `<h4 class="adv-h4">Residents of settlements where each community is the largest</h4>`);
    const tradRows = (id) => counties.rows.filter((r) => catByName.get(r.v.faith_tradition)?.id === id);
    shareBar(fBody, {
      parts: cats.map((c) => ({ key: c.id, label: c.name, value: popBy.get(c.id) || 0, color: c.color, text: `${count3(popBy.get(c.id) || 0)} people` })),
      onHover: (p) => link.hover(p ? rowsHighlight(counties, tradRows(p.key), { dim: true, label: p.label }) : null),
      onClick: () => picker.set("trad"),
    });
    fBody.insertAdjacentHTML("beforeend", `<p class="adv-note">Budapest by district. "Largest" can be a plurality of a small share of residents. Click to colour the map by community.</p>`);
    let order = "most";
    const sRow = mk("div", "adv-row");
    fBody.appendChild(sRow);
    sRow.insertAdjacentHTML("beforeend", `<span class="adv-note" style="margin:0">Counties by residents naming a religious community, per 100 ≈</span>`);
    segmented(sRow, { label: "Order", value: order, options: [{ value: "most", label: "Most" }, { value: "fewest", label: "Fewest" }], onChange: (v) => { order = v; drawFaith(); } });
    const sHost = mk("div");
    fBody.appendChild(sHost);
    const fColor = colorScale({ type: "seq", domain: [0, 100], ramp: lensFaith?.ramp });
    function drawFaith() {
      sHost.innerHTML = "";
      const list = stLevel.rows.filter((r) => fin(r.v.faith)).sort((a, b) => (order === "most" ? b.v.faith - a.v.faith : a.v.faith - b.v.faith)).slice(0, 10);
      faithStates = barList(sHost, {
        rank: true, compact: true, max: 100, ariaLabel: "Counties by residents naming a religious community, per 100",
        rows: list.map((r) => ({ key: r.key, label: r.name, value: r.v.faith, text: r.v.faith.toFixed(0), color: fColor(r.v.faith) })),
        onHover: (x) => link.hover(x ? rowsHighlight(stLevel, [stLevel.byKey.get(x.key)], { dim: true }) : null),
        onClick: (x) => { picker.set("faith"); stLevel.focus(stLevel.byKey.get(x.key)); },
      });
    }
    drawFaith();
    fBody.insertAdjacentHTML("beforeend", `<p class="adv-note">County figures are population-weighted means of the settlement figures (≈). ${esc(lensFaith?.description || "")}</p>`);
  }

  el.insertAdjacentHTML("beforeend", sourcesHtml(data, [...(won?.sources || []), "ksh_census"], [
    `Faith: ${esc(lensTrad?.note || "self-declared belonging, not practice; answering was voluntary.")}`,
    "Hungary publishes no comparable visitor counts for its national parks or landmarks: parks are ranked by area, landmarks by the number of Wikipedia language editions about them, which measures how well documented a place is, not how many people visit.",
    "Universities stand at their seat town; most have campuses elsewhere too. Student numbers are the FIR statistical headcount summed per institution.",
    "The two shared World Heritage Sites (Aggtelek with Slovakia, Fertő with Austria) are drawn inside Hungary; their area is the whole site's.",
  ]));

  return {
    onMapHover(h) {
      const owner = h.cell >= 0 ? app.w.raw.owner[h.cell] : -1;
      const sr = owner >= 0 ? stLevel.rows[owner] : null;
      faithStates?.setHot(sr ? sr.key : null);
      if (h.item?.kind === "wonder") for (const w of wonderBars) w.setHot(h.item.data?.id ?? null);
    },
    onMapClick(ev) {
      if (ev.item?.kind !== "wonder") return false;
      flyTo(wonders.find((w) => w.id === ev.item.data?.id));
      return true;
    },
  };
}

function barValue(w) {
  const m = w.metrics || {};
  return { world_heritage: m.area_ha, national_park: m.area_km2, university: m.students, landmark: m.sitelinks }[w.rule] ?? null;
}

function metricText(w) {
  const m = w.metrics || {};
  switch (w.rule) {
    case "world_heritage": return `${fin(m.inscribed) ? `inscribed ${m.inscribed}` : "–"}${fin(m.area_ha) ? ` · ${m.area_ha.toLocaleString("en", { maximumFractionDigits: m.area_ha < 1000 ? 2 : 0 })} ha` : ""}`;
    case "national_park": return fin(m.area_km2) ? `${int(m.area_km2)} km²` : "–";
    case "university": return fin(m.students) ? `${int(m.students)} students` : "–";
    case "landmark": return fin(m.sitelinks) ? `${m.sitelinks} Wikipedia editions` : "–";
    default: return "–";
  }
}
