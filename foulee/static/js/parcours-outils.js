// Les outils communs aux parcours : mesurer un tracé (comme le serveur, foulee/parcours/moteur.py), le dessiner en
// petit, et son profil d'altitude. Un tracé : des points [latitude, longitude, altitude], une lettre de sol par segment
// (c chemin, s sentier, r route, g grand axe, i inconnu) et un caractère de traits (éclairé, boueux… : voies.py).
import * as F from "./format.js";

const M_LAT = 111195;
const LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_";
const TRAITS = { eclaire: 1, boue: 2, bruit: 4, bois: 8, eau: 16 };
const CARREFOUR = 32;  // il finit le segment (voies.py)
const STEP = 3;  // une montée ne compte qu'à partir de 3 m

export function metres(a, b) {
  const kx = M_LAT * Math.cos(((a[0] + b[0]) / 2) * Math.PI / 180);
  return Math.hypot((a[0] - b[0]) * M_LAT, (a[1] - b[1]) * kx);
}

/** Le point à la part ``t`` du segment de ``a`` à ``b``, avec son altitude si on la connaît aux deux bouts. */
const mix = (a, b, t) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, F.isNum(a[2]) && F.isNum(b[2]) ? a[2] + (b[2] - a[2]) * t : null];

/** L'endroit du tracé le plus proche de ``p`` : { d } mètres, sur le segment ``i``, à la part ``t`` ; ``q`` ce point-là. */
export function onto(points, p) {
  const kx = Math.cos((p[0] * Math.PI) / 180);
  let best = { d: Infinity, i: 0, t: 0, q: points[0] };
  for (let i = 0; i < points.length - 1; i += 1) {
    const [a, b] = [points[i], points[i + 1]];
    const [ux, uy, vx, vy] = [(b[1] - a[1]) * kx, b[0] - a[0], (p[1] - a[1]) * kx, p[0] - a[0]];
    const t = Math.max(0, Math.min(1, (ux * vx + uy * vy) / (ux * ux + uy * uy || 1)));
    const q = mix(a, b, t);
    const d = metres(p, q);
    if (d < best.d) best = { d, i, t, q };
  }
  return best;
}

/** L'endroit du tracé à ``m`` mètres de son début, comme ``onto`` le dit : { i, t, q } ; à un mètre près, un point déjà là. */
export function placeAt(points, m) {
  let run = 0;
  for (let i = 0; i < points.length - 1; i += 1) {
    const d = metres(points[i], points[i + 1]); const on = m - run;
    if (d && on <= d) { const t = on < 1 ? 0 : d - on < 1 ? 1 : on / d; return { i, t, q: mix(points[i], points[i + 1], t) }; }
    run += d;
  }
  return { i: points.length - 2, t: 1, q: points[points.length - 1] };
}

/** Où poser les flèches du sens le long de ces points : une tous les ``gap`` mètres, comptés du départ du parcours (``from`` : ce
 *  qu'on a déjà couru avant eux). Un bout refait n'en déplace aucune ailleurs. */
export function heading(points, from, gap) {
  const out = []; let run = from; let next = (Math.max(0, Math.ceil(from / gap - 0.5)) + 0.5) * gap;
  for (let i = 1; i < points.length; i += 1) {
    const [a, b] = [points[i - 1], points[i]]; const d = metres(a, b);
    for (; d && next <= run + d; next += gap) {
      const angle = (Math.atan2((b[1] - a[1]) * Math.cos((a[0] * Math.PI) / 180), b[0] - a[0]) * 180) / Math.PI;
      out.push({ p: mix(a, b, Math.max(0, (next - run) / d)).slice(0, 2), angle: Math.round(angle) });
    }
    run += d;
  }
  return out;
}

/** Un tronçon { points, sol, traits, … } coupé en deux à cet endroit (``onto``) ; null : c'est déjà l'un de ses bouts. */
export function split(leg, { i, t, q }) {
  const at = t <= 0 ? i : t >= 1 ? i + 1 : null;
  if (at === 0 || at === leg.points.length - 1) return null;
  if (at != null) return [[0, at], [at, leg.points.length]].map(([from, to], n) => ({ ...leg, points: leg.points.slice(from, n ? to : to + 1), sol: leg.sol.slice(from, to), traits: leg.traits.slice(from, to) }));
  const here = leg.traits[i];  // coupé au milieu d'un segment, le premier bout ne va plus jusqu'au carrefour qui le finissait
  return [{ ...leg, points: [...leg.points.slice(0, i + 1), q], sol: leg.sol.slice(0, i + 1), traits: here ? leg.traits.slice(0, i) + LETTERS[LETTERS.indexOf(here) & ~CARREFOUR] : "" },
    { ...leg, points: [q, ...leg.points.slice(i + 1)], sol: leg.sol.slice(i), traits: leg.traits.slice(i) }];
}

export const length = (points) => points.reduce((sum, p, n) => (n ? sum + metres(points[n - 1], p) : 0), 0);

/** Des tronçons qui se suivent, d'un seul tenant ; là où ils ne se touchent pas, un bout tout droit, au sol inconnu. */
export function join(legs) {
  const points = []; let sol = ""; let traits = "";
  legs.forEach((leg) => {
    const joined = points.length && metres(points[points.length - 1], leg.points[0]) < 1.5;
    if (points.length && !joined) { sol += "i"; traits += "A"; }
    points.push(...(joined ? leg.points.slice(1) : leg.points));
    sol += leg.sol; traits += leg.traits;
  });
  // un parcours gardé d'avant n'a pas de traits : on ne les connaît alors pas pour le tout
  return { points, sol, traits: traits.length === sol.length ? traits : "" };
}

export function climb(alts) {
  const total = { 1: 0, "-1": 0 };
  let turn = alts[0]; let top = alts[0]; let trend = 0;
  for (const z of alts.slice(1)) {
    if (!trend) {
      if (Math.abs(z - turn) >= STEP) { trend = z > turn ? 1 : -1; top = z; }
    } else if ((z - top) * trend > 0) top = z;
    else if ((top - z) * trend >= STEP) { total[trend] += Math.abs(top - turn); turn = top; top = z; trend = -trend; }
  }
  if (trend) total[trend] += Math.abs(top - turn);
  return [total[1], total[-1]];
}

/** Les altitudes, les trous comblés entre leurs voisines (un bout tout droit n'en a pas) ; null : aucune. */
export function heights(points) {
  const known = points.map((p, i) => (F.isNum(p[2]) ? i : -1)).filter((i) => i >= 0);
  if (!known.length) return null;
  let k = 0;
  return points.map((p, i) => {
    if (F.isNum(p[2])) return p[2];
    while (k < known.length - 1 && known[k + 1] < i) k += 1;
    const a = known[k]; const b = known[k + 1] ?? a;
    if (i <= a || a === b) return points[a][2];
    return points[a][2] + (points[b][2] - points[a][2]) * (i - a) / (b - a);
  });
}

/** La pente (%) à chaque pas de 50 m, lue sur 150 m : la carte est trop grossière pour moins (geo.slopes, sur le serveur). */
export function slopes(points, alts = heights(points)) {
  if (!alts) return [];
  const z = [alts[0]]; let run = 0;
  for (let i = 1; i < points.length; i += 1) {
    const d = metres(points[i - 1], points[i]);
    while (d && z.length * 50 <= run + d) z.push(alts[i - 1] + ((alts[i] - alts[i - 1]) * (z.length * 50 - run)) / d);
    run += d;
  }
  const found = z.slice(3).map((x, i) => (x - z[i]) / 1.5);
  return found.length ? z.slice(1).map((_, i) => found[Math.max(0, Math.min(found.length - 1, i - 1))]) : [];
}
const steepest = (list) => (list.length ? Math.max(...list.map(Math.abs)) : null);

/** Ce que la pente change au temps (courbe : [[pente, facteur], …], allure.py). */
export function factor(curve, slope) {
  if (slope <= curve[0][0]) return curve[0][1];
  for (let i = 1; i < curve.length; i += 1) if (slope <= curve[i][0]) { const [a, x] = curve[i - 1]; const [b, y] = curve[i]; return x + ((y - x) * (slope - a)) / (b - a); }
  return curve[curve.length - 1][1];
}
/** La distance à plat qui prendrait le même temps. */
export function effort(points, curve) {
  let total = 0;
  for (let i = 1; i < points.length; i += 1) total += metres(points[i - 1], points[i]);
  const list = slopes(points);
  return list.reduce((sum, p) => sum + 50 * factor(curve, p), 0) + Math.max(0, total - 50 * list.length);
}

export function mesurer(points, sol, traits = "") {
  const by = { c: 0, s: 0, r: 0, g: 0, i: 0 }; const seen = {};
  let total = 0;
  for (let i = 1; i < points.length; i += 1) {
    const d = metres(points[i - 1], points[i]); total += d; by[sol[i - 1]] += d;
    if (traits) seen[traits[i - 1]] = (seen[traits[i - 1]] || 0) + d;
  }
  const alts = heights(points);
  const [up, down] = alts ? climb(alts) : [null, null];
  const all = total || 1;
  const share = (flag) => Object.entries(seen).reduce((sum, [x, d]) => sum + (LETTERS.indexOf(x) & flag ? d : 0), 0) / all;
  return { distance_m: total, dplus: up, dmoins: down, chemin: (by.c + by.s) / all, sentier: by.s / all, route: (by.r + by.g) / all, inconnu: by.i / all,
    grand_axe: by.g / all, pente_max: steepest(slopes(points, alts)), ...(traits ? Object.fromEntries(Object.entries(TRAITS).map(([k, flag]) => [k, share(flag)])) : {}) };
}

// Espaces insécables : un nombre ne se sépare pas de son unité en bout de ligne
export const km = (m) => `${F.dec1(m / 1000)}\u00a0km`;
export const pct = (part) => `${Math.round((part || 0) * 100)}\u00a0%`;
export const dplus = (m) => (F.isNum(m) ? `${F.int(m)}\u00a0m` : "–");
/** « 54 % chemin · 43 % route (dont 6 % de grand axe) · 3 % sol inconnu » */
export function ground(m) {
  const main = m.grand_axe >= 0.005 ? ` (dont ${pct(m.grand_axe)} de grand axe)` : "";
  const narrow = m.sentier >= 0.005 && m.sentier < m.chemin - 0.005 ? ` (dont ${pct(m.sentier)} de sentier)` : "";
  return [[m.chemin, m.chemin && m.sentier >= m.chemin - 0.005 ? "sentier" : `chemin${narrow}`], [m.route, `route${main}`], [m.inconnu, "sol inconnu"]].filter(([v]) => v >= 0.005)
    .map(([v, label]) => `${pct(v)} ${label}`).join(" · ");
}

/** « 1 h 05 », « 1h05 », « 1:05 », « 65 » → des minutes (null si illisible). */
export function parseMinutes(text) {
  const t = String(text || "").trim().toLowerCase();
  const m = /^(\d{1,2})\s*(?:h|:)\s*(\d{1,2})?\s*(?:min|mn)?$/.exec(t);
  if (m) return Number(m[1]) * 60 + Number(m[2] || 0);
  const n = /^(\d{1,3})\s*(?:min|mn)?$/.exec(t);
  return n ? Number(n[1]) : null;
}
export const minutes = (n) => (n >= 60 ? `${Math.floor(n / 60)}\u00a0h\u00a0${String(Math.round(n % 60)).padStart(2, "0")}` : `${Math.round(n)}\u00a0min`);

/** « hier », « aujourd'hui », « demain », « dimanche » (d'ici six jours), « le 12 novembre », « le 12 novembre 2025 ». */
export function leJour(iso) {
  const today = new Date(); const away = [-1, 0, 1, 2, 3, 4, 5, 6].find((n) => iso === F.isoDate(F.addDays(today, n)));
  if (away == null) return `le ${F.dateLong(iso, { weekday: false, year: !iso.startsWith(String(today.getFullYear())) })}`;
  return ["hier", "aujourd'hui", "demain"][away + 1] || F.dateLong(iso).split(" ")[0].toLowerCase();
}
/** Le parcours qu'une sortie a suivi (passages.suivis) : « Tour des étangs, en 51:30 ». */
export const suivi = (r) => `${r.nom}, ${r.tours > 1 ? `${r.tours} tours` : `en ${F.chrono(r.secondes)}`}`;

/** Le tracé en petit, pour reconnaître un parcours d'un coup d'œil. */
export function shape(points, size = 56) {
  const kx = Math.cos((points[0][0] * Math.PI) / 180);
  const xy = points.map((p) => [p[1] * kx, -p[0]]);
  const xs = xy.map((p) => p[0]); const ys = xy.map((p) => p[1]);
  const x0 = Math.min(...xs); const y0 = Math.min(...ys);
  const k = (size - 10) / (Math.max(Math.max(...xs) - x0, Math.max(...ys) - y0) || 1);
  const ox = (size - (Math.max(...xs) - x0) * k) / 2; const oy = (size - (Math.max(...ys) - y0) * k) / 2;
  const at = (p) => `${((p[0] - x0) * k + ox).toFixed(1)} ${((p[1] - y0) * k + oy).toFixed(1)}`;
  const step = Math.max(1, Math.floor(xy.length / 160));
  const line = xy.filter((_, i) => i % step === 0 || i === xy.length - 1).map(at).join("L");
  const [cx, cy] = at(xy[0]).split(" ");
  return `<svg class="pc-forme" viewBox="0 0 ${size} ${size}" width="${size}" height="${size}" aria-hidden="true"><path d="M${line}"/><circle cx="${cx}" cy="${cy}" r="2.6"/></svg>`;
}

// Ce qu'on trouve en chemin (foulee/parcours/alentours.py) : son nom, son icône, et de quoi le dire sur la fiche d'un parcours
export const LIEUX = { eau: ["Eau potable", "drop", "Eau"], cimetiere: ["Cimetière", "drop", "Cimetière"], wc: ["Toilettes", "wc", "Toilettes"], vue: ["Point de vue", "eye", "Point de vue"] };

/** Les lieux à moins de 60 m du tracé, et à quel kilomètre : [{ genre, km: [4.2, 9.8] }]. */
export function along(points, places) {
  const found = {};
  places.forEach((x) => {
    const at = [x.lat, x.lon]; let run = 0; let best = 61; let where = 0;
    for (let i = 1; i < points.length; i += 1) {
      const step = metres(points[i - 1], points[i]);
      const parts = Math.max(1, Math.ceil(step / 40));
      for (let k = 1; k <= parts; k += 1) {
        const t = k / parts; const p = [points[i - 1][0] + (points[i][0] - points[i - 1][0]) * t, points[i - 1][1] + (points[i][1] - points[i - 1][1]) * t];
        const d = Math.abs(p[0] - at[0]) > 0.001 ? 99 : metres(p, at);
        if (d < best) { best = d; where = run + step * t; }
      }
      run += step;
    }
    if (best <= 60) (found[x.genre] ||= []).push(where / 1000);
  });
  return Object.keys(LIEUX).filter((k) => found[k]).map((genre) => ({ genre, km: found[genre].sort((a, b) => a - b).filter((v, i, all) => !i || v - all[i - 1] > 0.15) }));
}

/** Le bout du tracé entre deux distances (en mètres). */
export function between(points, from, to) {
  const out = []; let run = 0;
  for (let i = 1; i < points.length; i += 1) {
    const [a, b] = [points[i - 1], points[i]]; const d = metres(a, b);
    const at = (m) => { const t = d ? (m - run) / d : 0; return [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t]; };
    if (run + d > from && run < to) { if (!out.length) out.push(run >= from ? a.slice(0, 2) : at(from)); out.push(run + d <= to ? b.slice(0, 2) : at(to)); }
    run += d;
  }
  return out;
}

/** Le profil d'altitude, avec la nature du sol en dessous ; ``onMove(point ou null)`` suit le doigt ou la souris ; ``blocs`` :
 *  où tombent les efforts d'une séance ([[de, à], …] en mètres). */
export function drawProfile(box, points, sol, onMove, blocs = []) {
  const alts = heights(points);
  const dist = [0];
  for (let i = 1; i < points.length; i += 1) dist.push(dist[i - 1] + metres(points[i - 1], points[i]));
  const total = dist[dist.length - 1] || 1;
  const W = 300; const H = 58;
  const low = alts ? Math.min(...alts) : 0; const high = alts ? Math.max(...alts) : 1;
  const span = Math.max(high - low, 25);  // 5 m de bosses ne doivent pas ressembler aux Alpes
  const x = (d) => (d / total) * W; const y = (z) => H - 4 - ((z - low) / span) * (H - 12);
  const step = Math.max(1, Math.floor(points.length / 240));
  const line = alts ? alts.map((z, i) => [x(dist[i]), y(z)]).filter((_, i) => i % step === 0 || i === alts.length - 1).map((p) => `${p[0].toFixed(1)} ${p[1].toFixed(1)}`).join("L") : "";
  let bars = ""; let from = 0;
  for (let i = 1; i <= sol.length; i += 1) {
    if (i === sol.length || sol[i] !== sol[from]) {
      bars += `<rect class="sol-${sol[from]}" x="${x(dist[from]).toFixed(1)}" y="0" width="${(x(dist[i]) - x(dist[from])).toFixed(1)}" height="5"/>`;
      from = i;
    }
  }
  const efforts = blocs.map(([a, b]) => `<rect class="effort" x="${x(a).toFixed(1)}" y="0" width="${Math.max(1.5, x(b) - x(a)).toFixed(1)}" height="${H}"/>`).join("");
  box.innerHTML = `${alts ? `<svg class="pc-alt" viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true">${efforts}<path class="aire" d="M0 ${H}L${line}L${W} ${H}Z"/><path class="trait" d="M${line}"/></svg>` : ""}
    <svg class="pc-sol" viewBox="0 0 ${W} 5" preserveAspectRatio="none" aria-hidden="true">${bars}</svg>
    <div class="pc-lu"><span data-lu>${alts ? `${F.int(low)} à ${F.int(high)} m d'altitude` : "Altitude inconnue ici"}</span><span class="pc-legende"><i class="sol-c"></i>chemin${sol.includes("s") ? `<i class="sol-s"></i>sentier` : ""}<i class="sol-r"></i>route${sol.includes("g") ? `<i class="sol-g"></i>grand axe` : ""}</span></div>`;
  const read = box.querySelector("[data-lu]");
  const idle = read.textContent;
  const names = { c: "chemin", s: "sentier", r: "route", g: "grand axe", i: "sol inconnu" };
  const move = (e) => {
    const rect = box.getBoundingClientRect();
    const d = Math.max(0, Math.min(1, (e.clientX - rect.left) / rect.width)) * total;
    let i = dist.findIndex((v) => v >= d);
    if (i < 0) i = points.length - 1;
    read.textContent = `${km(dist[i])}${alts ? ` · ${F.int(alts[i])} m` : ""} · ${names[sol[Math.max(0, i - 1)]] || ""}`;
    onMove?.(points[i]);
  };
  const out = () => { read.textContent = idle; onMove?.(null); };
  box.onpointermove = move; box.onpointerdown = move; box.onpointerleave = out; box.onpointercancel = out;
}
