// Hover tooltips for the map-art layers (HTML strings; every data value is escaped). Each says where the number comes
// from and the caveat that matters for it (most airports have no published passenger figure; bases have no published
// headcount; the commuting arc is a drawing aid; landmarks are ranked by Wikipedia editions, a notability proxy).
import { esc, compact, int, pct } from "../../format.js";
import { FORT_KINDS, fortKind, WONDER_KINDS } from "../../render/art/sites.js";

const muted = (s) => `<span class="muted">${s}</span>`;
const num = (n, d = 1) => (n == null || !Number.isFinite(n) ? "–" : compact(n));
const sign = (x) => (x > 0 ? "+" : x < 0 ? "−" : "±");
const km2 = (a) => (a == null || !Number.isFinite(a) ? "–" : `${a >= 10 ? int(a) : a.toFixed(a >= 1 ? 1 : 2)} km²`);

function usd(n) {
  if (n == null || !Number.isFinite(n)) return "–";
  const a = Math.abs(n);
  if (a >= 1e12) return `${(n / 1e12).toFixed(2)} trillion Ft`;
  if (a >= 1e9) return `${(n / 1e9).toFixed(a >= 1e10 ? 1 : 2)} billion Ft`;
  if (a >= 1e6) return `${(n / 1e6).toFixed(1)} million Ft`;
  return `${int(n)} Ft`;
}

const PORT_TYPE = { inland: "Danube port" };

export const tips = {
  port(p, m) {
    const lines = [
      `<b>${esc(p.name)}</b> ${muted(esc(PORT_TYPE[p.type] || "Port"))}`,
      `<b>${int(p.tonnes)}</b> tonnes of cargo handled in ${esc(p.year ?? "")}`,
    ];
    if (p.loaded != null || p.unloaded != null) lines.push(`Loaded ${int(p.loaded)} · unloaded ${int(p.unloaded)} t`);
    lines.push(muted(p.placed === "OpenStreetMap port area" ? "KSH STADAT 24.1.1.11; placed at the port area mapped in OpenStreetMap."
      : "KSH STADAT 24.1.1.11; no port area is mapped in OpenStreetMap, so it stands at the town's point."));
    return lines.join("<br>");
  },
  airport(a) {
    const lines = [`<b>${esc(a.name)}</b> ${muted(esc(a.id))}`];
    if (a.passengers != null) {
      let ch = "";
      if (a.passengers_prev > 0) {
        const r = a.passengers / a.passengers_prev - 1;
        ch = ` (${sign(r)}${Math.abs(r * 100).toFixed(1)}% on ${a.year - 1})`;
      }
      lines.push(`<b>${int(a.passengers)}</b> passengers in ${esc(a.year)}${ch}`);
      if (a.cargo_t != null) lines.push(`${int(a.cargo_t)} tonnes of freight and mail`);
      lines.push(muted("Eurostat: passengers arriving and departing; freight and mail loaded and unloaded."));
    } else {
      lines.push("Regional civil airport");
      lines.push(muted("No published passenger figure (Eurostat reports only Budapest and Debrecen)."));
    }
    return lines.join("<br>");
  },
  fort(f, m) {
    const comp = m.data.military?.components?.find((c) => c.id === f.component);
    const name = comp?.name || "Military site";
    const tier = { major: "Major installation", base: "Base", site: "Site" }[f.tier] || "";
    const lines = [
      `<b>${esc(f.name)}</b> ${muted(esc(f.place || ""))}`,
      `${esc(name)} · ${esc(tier)}${f.air_base?.icao ? ` · ${esc(f.air_base.icao)}` : ""}`,
    ];
    if (f.area_km2 != null) lines.push(`Mapped area ${km2(f.area_km2)}`);
    lines.push(muted(f.area_km2 == null ? "Wikidata air base; no outline is mapped in OpenStreetMap."
      : "OpenStreetMap outlines. Sized by mapped area: no per-site headcount is published."));
    return lines.join("<br>");
  },
  range(r, m) {
    const comp = m.data.military?.components?.find((c) => c.id === r.component);
    return [
      `<b>${esc(r.name)}</b> ${muted(esc(r.place || ""))}`,
      `Restricted ground · ${esc(comp?.name || "Training area")} · ${km2(r.area_km2)}`,
      muted("A training area of 10 km² or more (OpenStreetMap), drawn on the hexes it covers."),
    ].join("<br>");
  },
  wonder(x, m) {
    const k = WONDER_KINDS[x.kind]?.name || "Wonder";
    const rule = m.data.wonders?.rules?.find((r) => r.id === x.rule);
    const mt = x.metrics || {};
    const lines = [`<b>${esc(x.name)}</b> ${muted(esc(x.town || ""))}`];
    if (x.rule === "world_heritage") {
      lines.push(`UNESCO World Heritage Site (${esc(String(mt.category || "").toLowerCase())}) · inscribed ${esc(mt.inscribed)}`);
      if (mt.area_ha != null) lines.push(`${mt.area_ha.toLocaleString("en", { maximumFractionDigits: mt.area_ha < 1000 ? 2 : 0 })} ha${mt.shared_with ? `, whole site, shared with ${esc(mt.shared_with.join(", "))}` : ""}`);
      if (x.position_note) lines.push(muted(esc(x.position_note)));
    } else if (x.rule === "national_park") {
      lines.push(`National park · #${esc(x.rank)} by area`);
      if (mt.area_km2 != null) lines.push(`<b>${int(mt.area_km2)} km²</b>${mt.founded ? ` · founded ${esc(mt.founded)}` : ""}`);
    } else if (x.rule === "university") {
      lines.push(`${esc(k)} · #${esc(x.rank)} by students`);
      if (mt.students != null) lines.push(`<b>${int(mt.students)}</b> students, ${esc(mt.term || "")} (FIR)`);
    } else {
      lines.push(`${esc(k)} · #${esc(x.rank)} by Wikipedia language editions`);
      if (mt.sitelinks != null) lines.push(`${int(mt.sitelinks)} Wikipedia editions${x.name_en && x.name_en !== x.name ? ` · ${esc(x.name_en)}` : ""}`);
    }
    if (rule?.text) lines.push(muted(esc(rule.text)));
    return lines.join("<br>");
  },
  route(rt, m) {
    const r = rt.route;
    const t = m.data.trade || {};
    const a = rt.a?.name || r.a, b = rt.b?.name || r.b;
    const lines = [
      `<b>${esc(a)} → ${esc(b)}</b> ${muted(`commuting route #${esc(r.rank)}`)}`,
      `<b>${int(r.commuters)}</b> employed people live in ${esc(a)} and work in ${esc(b)} (census ${esc(t.year ?? "")})`,
    ];
    if (r.share_of_a != null) lines.push(`${pct(r.share_of_a)} of ${esc(a)}'s employed residents`);
    lines.push(muted(`Drawn between the two counties' seats${r.a === "PE" || r.b === "PE" ? " (Pest from its largest town, as Budapest is its seat)" : ""}: the census records where people live and work, not their trip.`));
    return lines.join("<br>");
  },
};
