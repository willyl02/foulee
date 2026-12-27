// Tracer ou retoucher un parcours à la main. Le tracé est une suite de points posés et de tronçons entre eux. Tirer un point,
// ou le tracé lui-même à la souris, ne refait que ce qui entoure la main (foulee/parcours/tracer.py), et le suit en direct :
// une proposition retouchée garde son tracé partout ailleurs. Une retouche peut attendre, le temps de regarder un autre parcours :
// ``stop`` la sort de la carte telle quelle, ``start`` l'y remet.
import * as api from "./api.js";
import { join, length, mesurer, metres, onto, placeAt, split } from "./parcours-outils.js";
import { dot, grab, handle, mouse, spot } from "./parcours-tirer.js";

const same = (a, b) => Boolean(a && b) && metres(a, b) < 25;
const backwards = (list) => [...list].reverse();
const turn = (text) => backwards(text).join("");
const last = (leg) => leg.points[leg.points.length - 1];
const legOf = ({ points, sol, traits }) => ({ points, sol, traits: traits || "", droit: false });
/** Tout droit, de ``a`` à ``b`` : ni sol, ni traits, et l'altitude des bouts si on l'a (foulee/parcours/tracer.py). */
const direct = (a, b) => ({ points: [a, b].map((p) => [p[0], p[1], p[2] ?? null]), sol: "i", traits: "A", droit: true });
/** Le même tronçon, couru dans l'autre sens. */
const flip = (leg) => ({ ...leg, points: backwards(leg.points), sol: turn(leg.sol), traits: turn(leg.traits) });
const PAUSE = 60;  // au moins, entre une réponse et la question d'après pendant qu'on tire, en millisecondes
const SPREAD = 1500;  // mètres de chaque côté de la main : le serveur choisit là-dedans où l'ancien tracé reprend
const APART = 25;  // mètres, au moins, entre la main et l'endroit où l'on quitte le tracé en mode manuel

export class Tracer {
  /** ``item`` : le parcours qu'on retouche. ``onChange`` : à redessiner autour de la carte ; ``onHand`` : la main reprend le tracé. */
  constructor(carte, { toast, item = null, onChange, onHand }) {
    Object.assign(this, { carte, toast, item, onChange, onHand });
    this.stops = []; this.legs = []; this.ferme = false;
    this.droit = false;     // le mode manuel : ce qu'on trace ou qu'on tire va tout droit, sans suivre les chemins
    this.sel = -1; this.busy = 0;
    this.past = []; this.future = [];
    this.live = null;       // ce que la main est en train de changer : { legs: Map(tronçon → ceux qui le remplacent), layer }
    this.souris = mouse();  // au doigt, on pose un point puis on le tire : tirer le tracé déplacerait la carte
    this.su = false;        // il l'a déjà fait : on ne le lui explique plus
    this.queue = Promise.resolve();
    this.group = L.layerGroup();
    this.shown = false;     // sur la carte en ce moment ; sinon, elle attend
    // le clic que le navigateur ajoute au lâcher d'un tracé qu'on tirait n'est pas un point de plus
    this.click = (action) => { if (Date.now() - (this.pulled || 0) > 400) { this.onHand?.(); this.run(action); } };
    this.onMap = (e) => this.click(() => this.add(spot(e)));
  }

  start() {
    this.shown = true;
    this.carte.map.on("click", this.onMap);
    this.carte.map.getContainer().classList.add("pc-trace");
    this.group.addTo(this.carte.map);
    this.draw();
  }

  /** Hors de la carte, sans rien perdre. Un calcul en route va au bout : on le retrouvera fait. */
  stop() {
    this.shown = false;
    this.carte.map.off("click", this.onMap);
    this.carte.map.getContainer().classList.remove("pc-trace", "pc-pose", "pc-tire");
    this.release(); this.group.remove(); this.carte.arrows([]);
  }

  // ------------------------------------------------------------ l'état, et revenir en arrière
  snap() { return { stops: [...this.stops], legs: [...this.legs], ferme: this.ferme }; }
  restore(s) { this.stops = [...s.stops]; this.legs = [...s.legs]; this.ferme = s.ferme; this.sel = -1; this.draw(); }
  get canUndo() { return this.past.length > 0; }
  get canRedo() { return this.future.length > 0; }
  undo() { this.run(() => { const s = this.past.pop(); if (s) { this.future.push(this.snap()); this.restore(s); } }, false); }
  redo() { this.run(() => { const s = this.future.pop(); if (s) { this.past.push(this.snap()); this.restore(s); } }, false); }

  /** Un geste après l'autre : deux clics rapides ne se marchent pas dessus. */
  run(action, remember = true) {
    this.queue = this.queue.then(async () => {
      const before = this.snap();
      this.busy += 1; this.onChange?.();
      try {
        if ((await action()) === false) return;
        if (remember) { this.past.push(before); this.past = this.past.slice(-80); this.future = []; }
      } catch (err) {
        this.restore(before);
        this.toast(err.message, { error: true });
      } finally { this.busy -= 1; this.draw(); }
    });
    return this.queue;
  }

  /** De ``de`` à ``vers`` par les chemins ; ``eviter`` : ceux qu'on a déjà pris. */
  async way(de, vers, eviter) {
    const { troncons: [found] } = await api.post("/api/parcours/troncons", { troncons: [{ de, vers, ...(eviter ? { eviter } : {}) }] });
    if (found.erreur) throw new Error(found.erreur);
    return legOf(found);
  }

  // ------------------------------------------------------------ les gestes
  async add(p) {
    if (this.ferme) { this.toast("La boucle est fermée : touche le tracé pour y ajouter un point, ou annule."); return false; }
    if (this.stops.length) {
      const from = this.stops[this.stops.length - 1].slice(0, 2);
      const leg = this.droit ? direct(from, p) : await this.way(from, p);
      if (this.stops.length === 1) this.stops[0] = leg.points[0].slice(0, 2);
      this.legs.push(leg);
      this.stops.push(leg.points[leg.points.length - 1].slice(0, 2));
      if (this.stops.length > 2 && same(this.stops[0], this.stops[this.stops.length - 1])) this.ferme = true;
    } else this.stops.push(p);
    return true;
  }

  /** La main tient le point ``i`` : ce que le geste peut changer, les tronçons ``from`` à ``to``. ``avant`` : le bout qui arrive
   *  à elle ; ``apres`` : celui qui en repart. */
  around(i) {
    const n = this.legs.length;
    if (this.ferme && (i === 0 || i === n)) return { from: n - 1, to: 0, avant: this.legs[n - 1], apres: this.legs[0], loop: true };
    return this.spread({ from: Math.max(0, i - 1), to: Math.min(n - 1, i), avant: this.legs[i - 1], apres: this.legs[i], held: i });
  }
  /** Elle tient le tracé lui-même, à cet endroit (``nearest``). */
  through({ k, ...place }) {
    const halves = split(this.legs[k], place);
    return halves ? this.spread({ from: k, to: k, avant: halves[0], apres: halves[1] }) : this.around(place.i || place.t ? k + 1 : k);
  }
  /** Un point posé d'office n'est qu'un repère : tout près de la main, il ne retient pas le tracé. Un bout tout droit, lui, va
   *  d'un point à l'autre. */
  spread(span) {
    const out = { ...span, near: [span.from, span.to] };
    const over = (leg, i, next) => leg && !leg.droit && length(leg.points) < SPREAD && this.stops[i].soft && this.legs[next] && !this.legs[next].droit;
    while (over(out.avant, out.from, out.from - 1)) { out.from -= 1; out.avant = join([this.legs[out.from], out.avant]); }
    while (over(out.apres, out.to + 1, out.to + 1)) { out.to += 1; out.apres = join([out.apres, this.legs[out.to]]); }
    return out;
  }

  /** Les deux bouts, refaits pour passer par ``p`` : [les tronçons qui arrivent à la main, ceux qui en repartent]. Par les chemins,
   *  c'est le serveur ; tout droit, on le fait ici. */
  async reroute({ avant, apres }, p) {
    const [free, back] = [avant, apres].map((leg) => Boolean(leg) && !leg.droit && !this.droit);
    let hand = p; let res = {};
    if (free || back) {
      res = await api.post("/api/parcours/tirer", { ...(free ? { avant: legOf(avant) } : {}), ...(back ? { apres: legOf(apres) } : {}), vers: p });
      if (res.erreur) throw new Error(res.erreur);
      hand = res.avant ? last(res.avant) : res.apres.points[0];  // la main tombe sur un chemin : le bout tout droit part de là
    }
    return [avant ? (free ? [legOf(res.avant)] : this.straight(avant, hand, true)) : [], apres ? (back ? [legOf(res.apres)] : this.straight(apres, hand, false)) : []];
  }

  /** Tout droit entre le tracé et ``p`` : on le quitte (``arrives``), ou on le reprend, aussi loin de la main que ``p`` l'est de lui.
   *  Un bout déjà tout droit se refait d'un point à l'autre. */
  straight(leg, p, arrives) {
    const all = length(leg.points); const reach = leg.droit ? all : Math.max(APART, metres(arrives ? last(leg) : leg.points[0], p));
    const cut = all - reach > APART && split(leg, placeAt(leg.points, arrives ? all - reach : reach));
    if (!cut) return [arrives ? direct(leg.points[0], p) : direct(p, last(leg))];
    return arrives ? [legOf(cut[0]), direct(last(cut[0]), p)] : [direct(p, cut[1].points[0]), legOf(cut[1])];
  }

  /** Le tracé passe maintenant par ``p``, là où la main l'a lâché. */
  async pass(span, p) {
    const [left, right] = await this.reroute(span, p);
    const stop = (left.length ? last(left[left.length - 1]) : right[0].points[0]).slice(0, 2);
    this.sel = -1;
    if (span.loop) {
      this.legs.splice(span.from, 1, ...left); this.legs.splice(0, 1, ...right);
      const [before, after] = this.bends(left, right, stop);
      this.stops.splice(-1, 1, ...before, stop); this.stops.splice(0, 1, stop, ...after);
      return;
    }
    // un repère où le tracé passe encore reste en place : au-delà, rien n'a bougé
    let { from, to } = span; const { held, near: [first, end] } = span; const far = right.length - 1;
    const still = (leg, i, rest) => {
      const place = onto(leg.points, this.stops[i]); const cut = place.d < 1.5 && split(leg, place);
      return cut && length(cut[rest].points) > 5 ? cut : null;  // tout contre le nouveau point : c'est lui, maintenant, le repère
    };
    for (let cut; left.length && from < first && (cut = still(left[0], from + 1, 1)); from += 1) [, left[0]] = cut;
    for (let cut; right.length && to > end && (cut = still(right[far], to, 0)); to -= 1) [right[far]] = cut;
    this.put(from, to, left, right, stop, held);
  }

  /** Là où un bout tout droit quitte le tracé, et là où il le reprend : deux points, qui vont avec celui de la main. */
  bends(left, right, stop) {
    const bend = (p) => Object.assign(p.slice(0, 2), { avec: stop.avec });
    return [left.slice(1).map((leg) => bend(leg.points[0])), right.slice(0, -1).map((leg) => bend(last(leg)))];
  }

  /** ``left`` et ``right`` remplacent les tronçons ``from`` à ``to``, de part et d'autre du point ``stop``. Il retient ce qu'il y
   *  avait avant lui (avant ``held``, si c'est un point qu'on a déplacé) : l'enlever le remettra. */
  put(from, to, left, right, stop, held) {
    const start = left.length ? from + 1 : 0; const count = to - start + (right.length ? 1 : 2);
    const old = held != null && this.was(held);
    stop.avec = (old && this.stops[held].avec) || {};
    if (left.length && right.length) {
      // de quoi remettre : tout ce qu'il change, et tout ce que changeait le point qu'il remplace
      const [a, b] = old ? [Math.min(from, old.from), Math.max(to, old.to)] : [from, to];
      const { legs, stops } = this;
      stop.was = { at: from - a + left.length, now: [...legs.slice(a, from), ...left, ...right, ...legs.slice(to + 1, b + 1)],
        legs: old ? [...legs.slice(a, old.from), ...old.legs, ...legs.slice(old.to + 1, b + 1)] : legs.slice(from, to + 1),
        stops: old ? [...stops.slice(a + 1, old.from + 1), ...old.stops, ...stops.slice(old.to + 1, b + 1)] : stops.slice(from + 1, to + 1) };
    }
    const [before, after] = this.bends(left, right, stop);
    this.legs.splice(from, to - from + 1, ...left, ...right);
    this.stops.splice(start, count, ...before, stop, ...after);
  }
  /** Ce que le point ``i`` a remplacé, et les tronçons ``from`` à ``to`` qu'il a mis à la place ; rien, si le tracé a encore changé
   *  juste à côté. */
  was(i) {
    const { was } = this.stops[i]; const from = i - (was?.at || 0);
    return was && was.now.every((leg, n) => leg === this.legs[from + n]) ? { ...was, from, to: from + was.now.length - 1 } : null;
  }

  async move(stop, p) {
    const i = this.stops.indexOf(stop);
    if (i < 0) return false;
    if (this.legs.length) await this.pass(this.around(i), p); else this.stops[i] = p;
    return true;
  }

  /** L'endroit du tracé le plus proche, et son tronçon ``k``. */
  nearest(p) { return this.legs.map((leg, k) => ({ k, ...onto(leg.points, p) })).reduce((a, b) => (b.d < a.d ? b : a)); }

  /** Un point de plus sur le tracé, là où il a été touché : rien à recalculer tant qu'on ne le tire pas. */
  insert(p) {
    if (!this.legs.length) return false;
    const place = this.nearest(p); const { k, q } = place;
    const close = [k, k + 1].find((i) => same(this.stops[i], q));  // tout contre un point déjà posé : c'est lui qu'on choisit
    const soft = close != null && this.stops[close].soft;          // un repère touché devient un vrai point
    if (soft) this.stops[close] = this.stops[close].slice(0, 2);
    const halves = close == null && split(this.legs[k], place);
    if (halves) this.put(k, k, [halves[0]], [halves[1]], q.slice(0, 2));
    this.sel = close ?? k + 1;
    if (this.ferme && this.sel === this.stops.length - 1) this.sel = 0;  // la fin d'une boucle, c'est son départ
    return Boolean(halves || soft);
  }

  async remove(i) {
    const n = this.stops.length; const was = this.was(i); const { avec } = this.stops[i];
    // là où un détour quitte le tracé, ou le reprend : c'est le détour entier qu'on enlève
    const main = was || !avec ? -1 : this.stops.findIndex((p, k) => p.avec === avec && p.was && this.was(k));
    if (main >= 0) { await this.remove(main); return; }
    if (was) { this.legs.splice(was.from, was.now.length, ...was.legs); this.stops.splice(was.from + 1, was.now.length - 1, ...was.stops); } else if (this.ferme && (i === 0 || i === n - 1)) {  // le départ d'une boucle : elle se rouvre
      this.stops.pop(); this.legs.pop(); this.stops.shift(); this.legs.shift(); this.ferme = false;
    } else if (i === 0) { this.stops.shift(); this.legs.shift(); } else if (i === n - 1) { this.stops.pop(); this.legs.pop(); } else {
      const ends = [this.legs[i - 1].points[0], last(this.legs[i])];
      const leg = this.legs[i - 1].droit && this.legs[i].droit ? direct(...ends) : await this.way(...ends.map((p) => p.slice(0, 2)));
      this.legs.splice(i - 1, 2, leg); this.stops.splice(i, 1);
    }
    if (this.stops.length < 3) this.ferme = false;
    this.sel = -1;
  }

  /** Rentrer au départ sans refaire l'aller : les chemins déjà pris sont donnés comme à éviter. */
  async home() {
    const first = this.stops[0]; const here = this.stops[this.stops.length - 1];
    const taken = []; let walked = 0;
    this.trace().points.forEach((p, i, all) => {
      if (i) walked += metres(all[i - 1], p);
      if (walked >= 150 && metres(p, first) > 250 && metres(p, here) > 250) { taken.push(p.slice(0, 2)); walked = 0; }
    });
    this.legs.push(await this.way(here.slice(0, 2), first.slice(0, 2), taken.slice(0, 120))); this.stops.push(first); this.ferme = true;
  }

  back() {
    // au retour, les mêmes points en double : on doit pouvoir en tirer un sans toucher à l'aller
    this.stops = [...this.stops, ...backwards(this.stops).slice(1).map((p) => Object.assign(p.slice(0, 2), p.soft && { soft: true }))];
    this.legs = [...this.legs, ...backwards(this.legs).map(flip)];
    this.ferme = true;
  }

  reverse() {
    const seen = new Map();
    const leg = (x) => { if (!seen.has(x)) seen.set(x, flip(x)); return seen.get(x); };
    // ce que chaque point remettrait, si on l'enlève, se retourne avec le reste
    const stop = (p) => Object.assign([...p], p, p.was && { was: { at: p.was.now.length - p.was.at, now: backwards(p.was.now).map(leg), legs: backwards(p.was.legs).map(leg), stops: backwards(p.was.stops).map(stop) } });
    this.legs = backwards(this.legs).map(leg); this.stops = backwards(this.stops).map(stop);
    if (this.sel >= 0) this.sel = (this.stops.length - 1 - this.sel) % (this.ferme ? this.stops.length - 1 : this.stops.length);  // le même point reste choisi
  }

  // ------------------------------------------------------------ d'un tracé, et vers un tracé
  load(points, sol, traits = "") {
    const every = Math.max(700, length(points) / 12);
    this.stops = [points[0].slice(0, 2)]; this.legs = [];
    let from = 0; let walked = 0;
    for (let i = 1; i < points.length; i += 1) {
      walked += metres(points[i - 1], points[i]);
      if (walked >= every || i === points.length - 1) {
        this.legs.push({ points: points.slice(from, i + 1), sol: sol.slice(from, i), traits: traits.slice(from, i), droit: false });
        // de loin en loin, un repère posé d'office : le coureur ne l'a pas voulu, il peut s'effacer (``spread``)
        this.stops.push(Object.assign(points[i].slice(0, 2), i < points.length - 1 && { soft: true }));
        from = i; walked = 0;
      }
    }
    this.ferme = this.stops.length > 2 && same(this.stops[0], this.stops[this.stops.length - 1]);
    this.past = []; this.future = [];
    this.draw();
  }

  trace() { return join(this.legs.flatMap((leg, k) => this.live?.legs.get(k) || [leg])); }

  /** Le tracé du moment et ses mesures ; null tant qu'il n'y a rien. Compté une fois par changement : la fiche, le bandeau et la carte
   *  le demandent. */
  get now() {
    if (this.seen === undefined) { const t = this.legs.length ? this.trace() : null; this.seen = t && { ...t, mesures: mesurer(t.points, t.sol, t.traits) }; }
    return this.seen;
  }

  /** Pour les flèches du sens : chaque bout, et à combien de mètres du départ il commençait avant que la main y touche. Là où rien
   *  ne change, elles ne bougent pas. */
  pieces() {
    let start = 0;
    return this.legs.flatMap((leg, k) => {
      let from = start; start += length(leg.points);
      return (this.live?.legs.get(k) || [leg]).map(({ points }) => { const piece = { points, from }; from += length(points); return piece; });
    });
  }

  // ------------------------------------------------------------ le dessin
  draw() {
    this.release();
    if (!this.shown) { this.onChange?.(); return; }  // elle attend : elle se dessinera en revenant
    this.carte.map.getContainer().classList[this.ferme ? "remove" : "add"]("pc-pose");  // une boucle fermée ne s'allonge plus d'un toucher
    const g = this.group.clearLayers();
    const { points } = this.trace();
    if (points.length > 1) {
      L.polyline(points, { color: "#fff", weight: 8, opacity: 0.9, interactive: false }).addTo(g);
      this.lines = this.legs.map((l) => L.polyline(l.points, { color: this.carte.trait, weight: 4, dashArray: l.droit ? "3 9" : null, interactive: false }).addTo(g));
      const line = L.polyline(points, { color: "#000", opacity: 0, weight: 26, bubblingMouseEvents: false }).addTo(g);
      line.on("click", (e) => { L.DomEvent.stop(e); this.click(() => this.insert(spot(e))); });
      line.on("mousedown", (e) => grab(this.carte.map, e, () => this.take(spot(e))));
      if (this.souris) handle(this.carte.map, line, g, () => this.live);
    }
    this.stops.forEach((p, i) => {
      if (this.ferme && i === this.stops.length - 1) return;  // le même que le départ
      if (p.soft && this.souris) return;  // à la souris, le tracé se prend n'importe où : on ne montre que les points voulus
      const cls = i === 0 ? "depart" : i === this.stops.length - 1 ? "arrivee" : p.soft ? "pose repere" : "pose";
      const size = i === 0 || i === this.stops.length - 1 ? 22 : p.soft ? 14 : 18;
      const m = L.marker(p, { draggable: true, zIndexOffset: i ? 400 : 600, title: i ? "Tire ce point, ou touche-le pour l'enlever" : "Départ",
        icon: dot(`${cls}${i === this.sel ? " choisi" : ""}`, size) }).addTo(g);
      m.on("dragstart", () => { this.onHand?.(); if (this.legs.length) this.follow(this.around(i), p); });
      m.on("drag", (e) => this.live?.go(spot(e)));
      m.on("dragend", () => { const x = m.getLatLng(); this.su = true; this.run(() => this.move(p, [x.lat, x.lng])); });
      m.on("click", (e) => { L.DomEvent.stop(e); this.sel = this.sel === i ? -1 : i; this.draw(); });
    });
    this.carte.arrows(this.pieces());
    this.onChange?.();
  }

  /** Pendant qu'on tire, le nouveau tracé suit la main. Le moteur répond à une question à la fois, toujours sur le dernier
   *  endroit ; un fil en pointillé va de l'endroit où elle l'a pris (``from``) à celui où elle est. En mode manuel, rien à demander :
   *  le tracé est déjà sous la main. */
  follow(span, from) {
    this.release();
    const map = this.carte.map; const layer = L.layerGroup().addTo(map); const color = this.carte.trait;
    const thread = L.polyline([], { color, weight: 2, opacity: 0.6, dashArray: "2 7", interactive: false }).addTo(layer);
    const halo = L.polyline([], { color: "#fff", weight: 8, opacity: 0.9, lineCap: "butt", interactive: false }).addTo(layer);  // coupé net : il ne mord pas sur le tracé qui continue
    const shape = L.polyline([], { color, weight: 4, interactive: false }).addTo(layer);
    const straight = L.polyline([], { color, weight: 4, dashArray: "3 9", interactive: false }).addTo(layer);
    const inside = span.loop ? [span.from, 0] : Array.from({ length: span.to - span.from + 1 }, (_, n) => span.from + n);
    // l'ancien ne pâlit qu'une fois le nouveau dessiné ; là où rien ne passe, c'est lui qui restera
    const fade = (on) => inside.forEach((k) => this.lines?.[k]?.setStyle({ opacity: on ? 0.28 : 1 }));
    map.getContainer().classList.add("pc-tire");
    let wanted = null; let asking = false;
    const live = this.live = { legs: new Map(), layer, go: (p) => {
      if (!this.droit) thread.setLatLngs([from, p]);
      wanted = p; ask();
    } };
    const ask = async () => {
      if (asking || !wanted || this.live !== live) return;
      const p = wanted; wanted = null; asking = true;
      let sides = [];
      try { sides = await this.reroute(span, p); } catch { /* ici, aucun chemin : le fil le dit, et l'on tire plus loin */ }
      const legs = sides.flat();
      if (this.live === live) {
        live.legs = new Map(legs.length ? inside.map((k, n) => [k, span.loop ? sides[n] : n ? [] : legs]) : []);
        this.seen = undefined;
        halo.setLatLngs(legs.map((x) => x.points));
        [shape, straight].forEach((l, droit) => l.setLatLngs(legs.filter((x) => Number(x.droit) === droit).map((x) => x.points)));
        fade(legs.length);
        this.carte.arrows(this.pieces());
        this.onChange?.();
      }
      setTimeout(() => { asking = false; ask(); }, this.droit ? 16 : PAUSE);
    };
  }

  /** La main a lâché : plus rien ne suit. */
  release() {
    this.live?.layer.remove();
    this.live = null; this.seen = undefined;
    this.carte.map.getContainer().classList.remove("pc-tire");
  }

  /** Le tracé est pris ici, à la souris : il passera là où elle le lâchera. */
  take(p) {
    this.onHand?.();
    const ghost = L.marker(p, { interactive: false, keyboard: false, zIndexOffset: 700, icon: dot("pose choisi", 18) }).addTo(this.carte.map);
    this.follow(this.through(this.nearest(p)), p);
    return {
      go: (q) => { ghost.setLatLng(q); this.live?.go(q); },
      drop: (q) => { this.pulled = Date.now(); this.su = true; this.run(() => this.pass(this.through(this.nearest(p)), q)).finally(() => ghost.remove()); },
    };
  }
}
