// Ce que la fiche dit d'un parcours : ses chiffres, la place de son profil, son sol, ce qu'on y croise. La même, qu'on le regarde ou
// qu'on soit en train de le tracer (parcours.js).
import * as F from "./format.js";
import { icon } from "./icons.js";
import { kept } from "./parcours-demande.js";
import { along, dplus, effort, ground, km, LIEUX, pct } from "./parcours-outils.js";

const stat = (value, label) => `<div><b>${value}</b><span>${label}</span></div>`;

/** Le temps qu'il faudra : celui de la séance s'il est écrit ; sinon l'allure à plat, corrigée de la pente. */
const time = (item, { pace, pentes }) => (item.calage?.minutes ? [F.duration(item.calage.minutes * 60, { short: true }), "ta séance"]
  : [F.duration((effort(item.points, pentes) / 1000) * pace, { short: true }), `à ${F.pace(1000 / pace)} à plat`]);

/** « 3 × 10 min, du km 2,9 au km 8,1 : pente 1 %, sans carrefour » */
function blocks(c) {
  if (!c) return "";
  const [from, to] = [c.blocs[0][0], c.blocs[c.blocs.length - 1][1]];
  const cross = c.carrefours ? `${c.carrefours} carrefour${c.carrefours > 1 ? "s" : ""}` : "sans carrefour";
  return `<p class="pc-blocs"><span>${c.cote ? `<b>${c.montees} montées</b> de ${Math.round(to - from)} m à ${F.dec1(c.pente)} %, au km ${F.dec1(from / 1000)}` : `<b>${F.escape(c.texte || c.titre)}</b>, du km ${F.dec1(from / 1000)} au km ${F.dec1(to / 1000)} : pente ${F.dec1(c.pente)}\u00a0%, ${cross}`}</span></p>`;
}

/** « Eau au km 4,2 et 9,8 · Point de vue au km 6 » : ce qu'on croise en chemin. */
function passed(item, places) {
  if (!places?.length) return "";
  item.croise ||= along(item.points, places);
  const list = item.croise.map((x) => { const at = x.km.slice(0, 3).map((v) => F.dec1(v)); const last = at.pop(); return `<span>${icon(LIEUX[x.genre][1])}${LIEUX[x.genre][2]} au km ${at.length ? `${at.join(", ")} et ` : ""}${last}</span>`; });
  return list.length ? `<p class="pc-croise">${list.join("")}</p>` : "";
}

/** ``item`` : { points, sol, mesures, calage } ; rien de tracé encore (null) : les mêmes places, vides. ``ctx`` : { form, pace (s/km),
 *  pentes, places } de la page. Le profil se dessine ensuite dans « .pc-profil » (parcours-outils.js). */
export function facts(item, ctx) {
  if (!item) return `<div class="pc-stats">${["distance", "D+", "chemin", "temps"].map((x) => stat("–", x)).join("")}</div><p class="pc-profil pc-profil-vide">Ton profil se dessinera ici.</p>`;
  const m = item.mesures; const wishes = kept(ctx.form, m);
  return `<div class="pc-stats">${stat(km(m.distance_m), "distance")}${stat(dplus(m.dplus), "D+")}${stat(pct(m.chemin), "chemin")}${stat(...time(item, ctx))}</div>
    <div class="pc-profil"></div>
    ${blocks(item.calage)}
    <p class="pc-sols">${[ground(m), F.isNum(m.pente_max) ? `pente ${Math.round(m.pente_max)}\u00a0% au plus` : ""].filter(Boolean).join(" · ")}</p>
    ${passed(item, ctx.places)}
    ${wishes.length ? `<p class="pc-tenus">${wishes.map((x) => `<span>${x}</span>`).join("")}</p>` : ""}`;
}
