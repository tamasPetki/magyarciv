// Commerce advisor ("Master of Trade"): commuting between counties as the "trade routes" (census 2022, trade.json),
// the airports and Danube ports with published traffic, and the motorway and rail network (infrastructure.json).
import { esc, fin, el as mk } from "../core/util.js";
import { int, pct, count3, signedPct } from "../core/fmt.js";
import { barList, stackedBars, swatchLegend } from "../core/charts.js";
import { createTable } from "../core/table.js";
import { section, tiles, sourcesHtml } from "../core/view.js";
import { frameBox, focusPoint } from "../core/frame.js";
import { rowsHighlight } from "../core/data.js";

const ROUTE_COLOR = "#ee8a1e", AIR_COLOR = "#e6cf86";
const PORT_KEYS = [{ key: "loaded", label: "Loaded", color: "#d9a457" }, { key: "unloaded", label: "Unloaded", color: "#4f9ad6" }];

export async function mount(ctx) {
  const { app, el, link, data } = ctx;
  const [trade, infra] = await Promise.all([app.loadData("trade"), app.loadData("infrastructure")]);
  if (!trade && !infra) {
    el.innerHTML = `<p class="adv-empty pad">trade.json and infrastructure.json are not built, so the Master of Trade has nothing to report.</p>`;
    return {};
  }
  const grid = app.w.grid;
  const states = data.levels.states;
  const api = { hotRoute: null };

  // --- headline -------------------------------------------------------------------------------------------------
  const nat = trade?.national || {};
  const len = infra?.length_km;
  const topAir = infra?.airports?.find((a) => fin(a.passengers)), topPort = infra?.ports?.[0];
  el.insertAdjacentHTML("beforeend", tiles([
    ...(fin(nat.between_counties) ? [{ label: "Work in another county", value: count3(nat.between_counties), sub: `of ${count3(nat.employed)} employed · census ${trade.year}`, color: ROUTE_COLOR }] : []),
    ...(len && fin(len.motorway) ? [{ label: "Motorway & expressway", value: `${int(len.motorway + len.expressway)} km`, sub: `as mapped in OpenStreetMap, ${len.as_of}` }] : []),
    ...(topAir ? [{ label: "Busiest airport", value: count3(topAir.passengers), sub: `${topAir.name} passengers, ${topAir.year}`, color: AIR_COLOR }] : []),
    ...(topPort && fin(topPort.tonnes) ? [{ label: "Busiest Danube port", value: `${count3(topPort.tonnes)} t`, sub: `${topPort.name}, ${topPort.year}`, color: "#4f9ad6" }] : []),
  ]) + (trade ? `<p class="adv-callout">There is no public table of freight moving between Hungarian towns, and commuting between settlements is not published either. The flow table used here, the census 2022 count of employed people by the county they live in and the county they work in, gives this advisor its "trade routes".</p>` : ""));

  // --- commuting routes -----------------------------------------------------------------------------------------
  let routes = [], zoneById = new Map(), routeCells = new Map(), routeBars = null, zTable = null;
  const st = { zone: null, route: null };
  if (trade) {
    zoneById = new Map((trade.zones || []).map((z) => [z.id, z]));
    const zName = (id) => zoneById.get(id)?.name || id;
    routes = (trade.routes || []).map((r) => {
      const pts = (r.path || []).filter((c) => c >= 0 && c < grid.size).map((c) => [grid.cx(c), grid.cy(c)]);
      return { ...r, key: `${r.a}-${r.b}`, label: `${zName(r.a)} → ${zName(r.b)}`, pts, path2d: smoothPath(pts) };
    });
    for (const r of routes) for (const c of r.path || []) { if (!routeCells.has(c)) routeCells.set(c, []); routeCells.get(c).push(r); }
    for (const list of routeCells.values()) list.sort((a, b) => b.commuters - a.commuters);
    const vMax = Math.max(1, ...routes.map((r) => r.commuters));

    const rBody = section(el, { title: "Commuting routes", kicker: esc(trade.vintage || ""), note: esc(trade.rule || "") });
    const fRow = mk("div", "adv-row adv-filterbar");
    rBody.appendChild(fRow);
    fRow.addEventListener("click", (e) => { if (e.target.closest("[data-clear-zone]")) setZone(null); });
    const rHost = mk("div");
    rBody.appendChild(rHost);
    const rDetail = mk("div", "adv-detail");
    rBody.appendChild(rDetail);
    rBody.insertAdjacentHTML("beforeend", `<p class="adv-note">${esc(trade.path_note || "")} Hover a route to light up its two counties; click to fly there.</p>`);

    const countyRows = (ids) => ids.map((id) => states.byKey.get(id)).filter(Boolean);
    const routeHighlight = (r) => rowsHighlight(states, countyRows([r.a, r.b]), { label: r.label });
    const visibleRoutes = () => routes.filter((r) => !st.zone || r.a === st.zone || r.b === st.zone);
    const drawRoutes = () => {
      const vis = visibleRoutes();
      rHost.innerHTML = "";
      routeBars = barList(rHost, {
        rank: !st.zone, ariaLabel: "Largest commuting flows between counties", max: vMax,
        rows: vis.map((r) => ({
          key: r.key, label: r.label, value: r.commuters, text: int(r.commuters), color: ROUTE_COLOR,
          sub: fin(r.share_of_a) ? `${pct(r.share_of_a)} of ${zName(r.a)}'s employed` : "", full: `#${r.rank} ${r.label}`,
        })),
        selected: st.route?.key,
        onHover: (row) => {
          const r = row ? routes.find((x) => x.key === row.key) : null;
          setHotRoute(r);
          link.hover(r ? routeHighlight(r) : null);
        },
        onClick: (row) => selectRoute(routes.find((x) => x.key === row.key)),
      });
      fRow.innerHTML = st.zone ? `<span class="adv-fchip">County: <b>${esc(zName(st.zone))}</b> · ${vis.length} routes<button type="button" data-clear-zone aria-label="Clear the county filter">✕</button></span>` : "";
      if (!vis.length) rHost.innerHTML = `<p class="adv-empty">None of the ${routes.length} largest routes starts or ends in this county.</p>`;
      redraw();
    };
    function setZone(id) {
      st.zone = id;
      drawRoutes();
      zTable?.setSelected(id ? new Set([id]) : null);
      const rows = id ? countyRows([id]) : [];
      link.base(rows.length ? rowsHighlight(states, rows, { dim: true }) : null, { frame: true });
    }
    function selectRoute(r) {
      st.route = st.route === r ? null : r;
      routeBars?.setSelected(st.route?.key ?? null);
      drawRouteDetail();
      redraw();
      if (st.route) frameRoute(st.route);
    }
    function frameRoute(r) {
      if (!r.pts.length) return;
      let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
      for (const [x, y] of r.pts) { x0 = Math.min(x0, x); x1 = Math.max(x1, x); y0 = Math.min(y0, y); y1 = Math.max(y1, y); }
      const R = grid.R * 3;
      frameBox(app, { x0: x0 - R, y0: y0 - R, x1: x1 + R, y1: y1 + R }, { pad: 40, maxScale: 2.6 });
    }
    function drawRouteDetail() {
      const r = st.route;
      if (!r) { rDetail.innerHTML = ""; return; }
      const za = zoneById.get(r.a), zb = zoneById.get(r.b);
      rDetail.innerHTML = `<div class="adv-card-detail">
        <h4 class="adv-h4">#${esc(r.rank)} ${esc(r.label)}</h4>
        ${tiles([
          { label: "Commuters", value: int(r.commuters), sub: `live in ${za?.name || r.a}, work in ${zb?.name || r.b}` },
          ...(fin(r.share_of_a) ? [{ label: "Share", value: pct(r.share_of_a), sub: `of ${za?.name || r.a}'s employed residents` }] : []),
          ...(fin(zb?.inflow) ? [{ label: `Into ${zb.name}`, value: count3(zb.inflow), sub: "from all other counties" }] : []),
        ])}
        <button type="button" class="adv-mini" data-unpin>Close</button></div>`;
      rDetail.querySelector("[data-unpin]").addEventListener("click", () => selectRoute(st.route));
    }

    // Counties table.
    const zBody = section(el, {
      title: "Counties",
      note: "Employed people by the county they live in (census 2022): how many work in another county or abroad, and how many come in from other counties to work. Hover to outline a county; click to see only its routes.",
    });
    const zones = (trade.zones || []).map((z) => ({ ...z, key: z.id, out_share: fin(z.work_other) && z.employed ? z.work_other / z.employed : null }));
    zTable = createTable(zBody, {
      caption: "Commuting by county", rank: true, maxHeight: 300, search: "Search counties",
      columns: [
        { key: "name", label: "County", align: "l", width: "minmax(0,1.6fr)", value: (z) => z.name, text: (z) => z.name },
        { key: "employed", label: "Employed", value: (z) => z.employed, text: (z) => int(z.employed), title: "Employed residents (by where they live)", hideBelow: 380 },
        { key: "out", label: "Work elsewhere", short: "Work in another county", value: (z) => z.out_share, text: (z) => `${int(z.work_other)} · ${pct(z.out_share, 0)}`, bar: { max: Math.max(...zones.map((z) => z.out_share || 0), 0.01), color: "rgba(238,138,30,.3)" }, title: "Residents who work in another county (Budapest counts as one)" },
        { key: "abroad", label: "Abroad", value: (z) => z.abroad, text: (z) => int(z.abroad), title: "Residents who work abroad" },
        { key: "inflow", label: "Come in", short: "Come in from other counties", value: (z) => z.inflow, text: (z) => int(z.inflow), title: "People who live in another county and work here" },
      ],
      rows: zones, sort: { key: "out", dir: "desc" },
      onHover: (z) => { const rows = z ? countyRows([z.id]) : []; link.hover(rows.length ? rowsHighlight(states, rows) : null); },
      onClick: (z) => setZone(st.zone === z.id ? null : z.id),
    });

    // The routes overlay: all visible routes (unless the map-art layer already draws them), the hovered one on top.
    const tradeLayerOn = () => {
      try { return (app.staticLayers?.() || []).some((l) => /trade/i.test(l.id) && (typeof l.visible !== "function" || l.visible())); } catch { return false; }
    };
    const overlayOff = app.registerOverlay({
      id: "adv-commerce-routes", z: 18, space: "world",
      draw(ctx2, cam) {
        const s = cam.scale;
        ctx2.save();
        ctx2.lineCap = "round";
        ctx2.lineJoin = "round";
        const hot = api.hotRoute || st.route;
        if (!tradeLayerOn()) {
          for (const r of visibleRoutes()) {
            if (r === hot) continue;
            const wpx = 1.2 + 4.5 * Math.sqrt(r.commuters / vMax);
            ctx2.strokeStyle = "rgba(10,8,4,.55)";
            ctx2.lineWidth = (wpx + 2) / s;
            ctx2.stroke(r.path2d);
            ctx2.strokeStyle = "rgba(238,138,30,.85)";
            ctx2.lineWidth = wpx / s;
            ctx2.stroke(r.path2d);
          }
        }
        if (hot) {
          const wpx = 2.5 + 5 * Math.sqrt(hot.commuters / vMax);
          ctx2.strokeStyle = "rgba(10,8,4,.9)";
          ctx2.lineWidth = (wpx + 4) / s;
          ctx2.stroke(hot.path2d);
          ctx2.strokeStyle = "#ffd36a";
          ctx2.lineWidth = wpx / s;
          ctx2.stroke(hot.path2d);
          for (const p of [hot.pts[0], hot.pts[hot.pts.length - 1]]) {
            if (!p) continue;
            ctx2.beginPath();
            ctx2.arc(p[0], p[1], 5 / s, 0, Math.PI * 2);
            ctx2.fillStyle = "#fff3c4";
            ctx2.fill();
            ctx2.strokeStyle = "rgba(10,8,4,.9)";
            ctx2.lineWidth = 1.5 / s;
            ctx2.stroke();
          }
        }
        ctx2.restore();
      },
    });
    ctx.cleanup(() => overlayOff?.());
    function setHotRoute(r) {
      if (api.hotRoute === r) return;
      api.hotRoute = r || null;
      redraw();
    }
    api.setHotRoute = setHotRoute;
    api.selectRoute = selectRoute;
    api.drawRoutes = drawRoutes;
    drawRoutes();
  }
  function redraw() { app.requestDraw(); }

  // --- airports and ports -----------------------------------------------------------------------------------------
  let portBars = null, airBars = null;
  if (infra) {
    const v = infra.vintage || {};
    const airports = (infra.airports || []).map((a) => ({ ...a, key: `a${a.id}` }));
    const counted = airports.filter((a) => fin(a.passengers)), unpublished = airports.filter((a) => !fin(a.passengers));
    const siteHover = (it, label) => link.hover(it ? { cells: new Set(it.cell != null ? [it.cell] : []), label } : null);
    const aBody = section(el, { title: "Airports", kicker: esc(v.airports || ""), note: esc(infra.rules?.airports || "") });
    airBars = barList(aBody, {
      rank: true, ariaLabel: "Airports by passengers",
      rows: counted.map((a) => {
        const ch = fin(a.passengers_prev) && a.passengers_prev > 0 ? a.passengers / a.passengers_prev - 1 : null;
        return {
          key: a.key, label: a.name, full: `${a.name} (${a.id})`, value: a.passengers, text: count3(a.passengers),
          sub: [fin(ch) ? `${signedPct(ch)} on ${a.year - 1}` : "", fin(a.cargo_t) ? `${count3(a.cargo_t)} t freight & mail` : ""].filter(Boolean).join(" · "),
          tone: fin(ch) ? (ch >= 0 ? "good" : "bad") : undefined, color: AIR_COLOR,
        };
      }),
      onHover: (r) => { const a = r ? airports.find((x) => x.key === r.key) : null; siteHover(a, a?.name); },
      onClick: (r) => flyTo(airports.find((x) => x.key === r.key)),
    });
    aBody.insertAdjacentHTML("beforeend", `<p class="adv-note">Passengers arriving and departing in ${esc(counted[0]?.year ?? "")}, and the change on the year before (Eurostat).${unpublished.length ? ` On the map but with no published passenger figure: ${unpublished.map((a) => esc(a.name)).join(", ")}.` : ""}</p>`);

    const ports = (infra.ports || []).map((p) => ({ ...p, key: `p${p.id}` }));
    const pn = infra.ports_national || {};
    const pBody = section(el, { title: "Danube ports", kicker: esc(v.ports || ""), note: esc(infra.rules?.ports || "") });
    portBars = stackedBars(pBody, {
      rows: ports.map((p) => ({ key: p.key, label: p.name, parts: { loaded: p.loaded, unloaded: p.unloaded }, total: p.tonnes, text: `${count3(p.tonnes)} t` })),
      keys: PORT_KEYS, fmt: (x) => `${count3(x)} t`, ariaLabel: "Danube ports by cargo handled",
      onHover: (x) => { const p = x ? ports.find((q) => q.key === x.row.key) : null; siteHover(p, p?.name); },
      onClick: (x) => flyTo(ports.find((p) => p.key === x.row.key)),
    });
    const named = ports.reduce((s, p) => s + (p.tonnes || 0), 0);
    pBody.insertAdjacentHTML("beforeend", swatchLegend(PORT_KEYS) + (fin(pn.tonnes) && pn.tonnes > 0
      ? `<p class="adv-note">All inland ports together handled ${count3(pn.tonnes)} t in ${esc(pn.year)}; these three ${pct(named / pn.tonnes, 0)} of it. KSH does not publish the others one by one.</p>` : ""));

    // Roads and rail: link counts, lengths and rules (the map-art layers draw them; switches live in the Map menu).
    const nBody = section(el, { title: "Roads and rail", open: false });
    const nRoad = [], nRail = [];
    for (const r of infra.roads || []) nRoad[r[2]] = (nRoad[r[2]] || 0) + 1;
    for (const r of infra.rail || []) nRail[r[2]] = (nRail[r[2]] || 0) + 1;
    const km = infra.length_km || {};
    const kmOf = (id) => (fin(km[id]) ? `, ${int(km[id])} km` : "");
    nBody.innerHTML = `<p class="adv-note">${(infra.road_classes || []).map((c, i) => `<b>${esc(c.name)}</b>: ${int(nRoad[i] || 0)} hex links${kmOf(c.id)}`).join(" · ")}<br>${(infra.rail_tiers || []).map((c, i) => `<b>${esc(c.name)}</b>: ${int(nRail[i] || 0)} hex links`).join(" · ")}</p>
      <p class="adv-note">${esc(infra.rules?.roads || "")}</p><p class="adv-note">${esc(infra.rules?.length || "")}</p><p class="adv-note">${esc(infra.rules?.rail || "")}</p>
      <p class="adv-note">Switch the road, rail and site art on or off from the <b>Map</b> menu.</p>`;
  }
  function flyTo(p) {
    if (!p) return;
    focusPoint(app, p.x, p.y, Math.min(app.cam.maxScale, Math.max(app.cam.scale, (app.cam.fitScale || 1) * 3)));
  }

  el.insertAdjacentHTML("beforeend", sourcesHtml(data, [...(trade?.sources || []), ...(infra?.sources || [])], [
    "Commuting counts are census 2022 (1 October 2022): where employed people lived and worked that day, by county. Settlement-to-settlement flows are not published.",
    "A route is drawn between the two county seats (Pest county, seated in Budapest, from its largest town, Érd); the commuters live and work all over both counties.",
    "Eurostat publishes passenger and cargo figures only for Budapest and Debrecen; the other airports on the map have none.",
    "KSH publishes cargo for three ports by name; all other inland ports appear only in the national total.",
    "Road and rail links are OpenStreetMap ways drawn on 3 km hexes: map art at that scale, not a survey of the network.",
  ]));

  return {
    onMapHover(h) {
      if (h.item?.kind === "port") portBars?.setHot(`p${h.item.data?.id}`);
      if (h.item?.kind === "airport") airBars?.setHot(`a${h.item.data?.id}`);
      if (!routes.length) return;
      const list = h.cell >= 0 ? (routeCells.get(h.cell) || []).filter((r) => !st.zone || r.a === st.zone || r.b === st.zone) : [];
      const fromLayer = h.item?.kind === "route" ? routes.find((x) => x.a === h.item.data?.route?.a && x.b === h.item.data?.route?.b) : null;
      const r = fromLayer || list[0] || null;
      routeBars?.setHot(r ? r.key : null);
      api.setHotRoute?.(r);
      const s = h.cell >= 0 ? states.rowAtCell(h.cell) : null;
      zTable?.setHot(s && zoneById.has(s.key) ? s.key : null, false);
    },
    onMapClick(ev) {
      if (ev.item?.kind === "port" || ev.item?.kind === "airport") { flyTo(ev.item.data); return true; }
      const list = ev.item?.kind === "route" ? routes.filter((x) => x.a === ev.item.data?.route?.a && x.b === ev.item.data?.route?.b) : ev.cell >= 0 ? routeCells.get(ev.cell) || [] : [];
      const r = list.find((x) => !st.zone || x.a === st.zone || x.b === st.zone);
      if (r && !ev.city) { api.selectRoute(r); return true; }
      return false;
    },
    onEscape() {
      if (st.route) { api.selectRoute(st.route); return true; }
      if (st.zone) { st.zone = null; link.base(null); api.drawRoutes?.(); zTable?.setSelected(null); return true; }
      return false;
    },
  };
}

/** A smooth Path2D through hex-centre points (quadratic curves through the midpoints), in km. */
function smoothPath(pts) {
  const p = new Path2D();
  if (!pts.length) return p;
  p.moveTo(pts[0][0], pts[0][1]);
  if (pts.length === 2) { p.lineTo(pts[1][0], pts[1][1]); return p; }
  for (let i = 1; i < pts.length - 1; i++) {
    const mx = (pts[i][0] + pts[i + 1][0]) / 2, my = (pts[i][1] + pts[i + 1][1]) / 2;
    p.quadraticCurveTo(pts[i][0], pts[i][1], mx, my);
  }
  const l = pts[pts.length - 1];
  p.lineTo(l[0], l[1]);
  return p;
}
