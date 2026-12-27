// Tracer ou retoucher un parcours à la main. Le tracé est une suite de points posés et de tronçons entre eux. Tirer un point,
// ou le tracé lui-même à la souris, ne refait que ce qui entoure la main (foulee/parcours/tracer.py), et le suit en direct :
// une proposition retouchée garde son tracé partout ailleurs.
import * as api from "./api.js";
import { join, length, metres, onto, split } from "./parcours-outils.js";
import { dot, grab, handle, mouse, spot } from "./parcours-tirer.js";

const same = (a, b) => Boolean(a && b) && metres(a, b) < 25;
const turn = (text) => [...text].reverse().join("");
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const last = (leg) => leg.points[leg.points.length - 1];
const legOf = ({ points, sol, traits }, droit = false) => ({ points, sol, traits: traits || "", droit: Boolean(droit) });
const PAUSE = 60;  // au moins, entre une réponse et la question d'après pendant qu'on tire, en millisecondes
const SPREAD = 1500;  // mètres de chaque côté de la main : le serveur choisit là-dedans où l'ancien tracé reprend

export class Tracer {
  constructor(carte, { toast, item = null, onChange, onSelect }) {
    Object.assign(this, { carte, toast, item, onChange, onSelect });  // ``item`` : le parcours qu'on retouche, s'il y en a un
    this.stops = []; this.legs = []; this.ferme = false;
    this.droit = false; this.sel = -1; this.busy = 0;
    this.past = []; this.future = [];
    this.live = null;       // ce que la main est en train de changer : { legs: Map(tronçon → ceux qui le remplacent), layer }
    this.souris = mouse();  // au doigt, on pose un point puis on le tire : tirer le tracé déplacerait la carte
    this.su = false;        // il l'a déjà fait : on ne le lui explique plus
    this.queue = Promise.resolve();
    this.group = L.layerGroup().addTo(carte.map);
    // le clic que le navigateur ajoute au lâcher d'un tracé qu'on tirait n'est pas un point de plus
    this.click = (action) => { if (Date.now() - (this.pulled || 0) > 400) this.run(action); };
    this.onMap = (e) => this.click(() => this.add(spot(e)));
    carte.map.on("click", this.onMap);
    carte.map.getContainer().classList.add("pc-trace", "pc-pose");
  }

  stop() {
    this.carte.map.off("click", this.onMap);
    this.carte.map.getContainer().classList.remove("pc-trace", "pc-pose", "pc-tire");
    this.release(); this.group.remove();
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

  async ask(list) {
    const res = await api.post("/api/parcours/troncons", { troncons: list });
    const wrong = res.troncons.find((t) => t.erreur);
    if (wrong) throw new Error(wrong.erreur);
    return res.troncons.map((t, i) => legOf(t, list[i].droit));
  }

  // ------------------------------------------------------------ les gestes
  async add(p) {
    if (this.ferme) { this.toast("La boucle est fermée : touche le tracé pour y ajouter un point, ou annule."); return false; }
    if (this.stops.length) {
      const [leg] = await this.ask([{ de: this.stops[this.stops.length - 1], vers: p, droit: this.droit }]);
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
  /** Un point posé d'office n'est qu'un repère : tout près de la main, il ne retient pas le tracé. */
  spread(span) {
    const out = { ...span, near: [span.from, span.to] };
    if (out.avant?.droit || out.apres?.droit) return out;  // tout droit d'un côté : on refait d'un point à l'autre, sans aller plus loin
    const over = (leg, i, next) => leg && length(leg.points) < SPREAD && this.stops[i].soft && this.legs[next] && !this.legs[next].droit;
    while (over(out.avant, out.from, out.from - 1)) { out.from -= 1; out.avant = join([this.legs[out.from], out.avant]); }
    while (over(out.apres, out.to + 1, out.to + 1)) { out.to += 1; out.apres = join([out.apres, this.legs[out.to]]); }
    return out;
  }

  /** Les deux bouts, refaits pour passer par ``p``. */
  async reroute({ avant, apres }, p) {
    if (avant?.droit || apres?.droit) {  // tout droit d'un côté : chaque bout se refait en entier
      const legs = await this.ask([avant && { de: avant.points[0].slice(0, 2), vers: p, droit: avant.droit }, apres && { de: p, vers: last(apres).slice(0, 2), droit: apres.droit }].filter(Boolean));
      return [avant && legs.shift(), apres && legs.shift()];
    }
    const res = await api.post("/api/parcours/tirer", { avant: avant && legOf(avant), apres: apres && legOf(apres), vers: p });
    if (res.erreur) throw new Error(res.erreur);
    return [res.avant && legOf(res.avant), res.apres && legOf(res.apres)];
  }

  /** Le tracé passe maintenant par ``p``, là où la main l'a lâché. */
  async pass(span, p) {
    let [a, b] = await this.reroute(span, p);
    const stop = (a ? last(a) : b.points[0]).slice(0, 2);
    this.sel = -1;
    this.onSelect?.(-1);
    if (span.loop) { Object.assign(this.legs, { [span.from]: a, 0: b }); this.stops[0] = this.stops[this.stops.length - 1] = stop; return; }
    // un repère où le tracé passe encore reste en place : au-delà, rien n'a bougé
    let { from, to } = span; const { held, near: [first, end] } = span;
    const still = (leg, i) => { const place = onto(leg.points, this.stops[i]); return place.d < 1.5 && split(leg, place); };
    for (let cut; a && from < first && (cut = still(a, from + 1)); from += 1) [, a] = cut;
    for (let cut; b && to > end && (cut = still(b, to)); to -= 1) [b] = cut;
    this.put(from, to, a, b, stop, held);
  }

  /** ``a`` et ``b`` remplacent les tronçons ``from`` à ``to``, de part et d'autre du point ``stop``. Il retient ce qu'il y avait
   *  avant lui (avant ``held``, si c'est un point qu'on a déplacé) : l'enlever le remettra. */
  put(from, to, a, b, stop, held) {
    const start = a ? from + 1 : 0; const count = to - start + (b ? 1 : 2);
    if (a && b) {
      const legs = this.legs.slice(from, to + 1); const stops = this.stops.slice(start, start + count); const old = held != null && this.was(held);
      if (old) { legs.splice(held - 1 - from, 2, ...old.legs); stops.splice(held - start, 1, ...old.stops); }
      stop.was = { a, b, legs, stops };
    }
    this.legs.splice(from, to - from + 1, ...[a, b].filter(Boolean));
    this.stops.splice(start, count, stop);
  }
  /** Ce que le point ``i`` a remplacé ; rien, si le tracé a encore changé juste à côté. */
  was(i) { const { was } = this.stops[i]; return was && was.a === this.legs[i - 1] && was.b === this.legs[i] ? was : null; }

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
    if (halves) this.put(k, k, ...halves, q.slice(0, 2));
    this.sel = close ?? k + 1;
    if (this.ferme && this.sel === this.stops.length - 1) this.sel = 0;  // la fin d'une boucle, c'est son départ
    this.onSelect?.(this.sel);
    return Boolean(halves || soft);
  }

  async remove(i) {
    const n = this.stops.length; const was = this.was(i);
    if (was) { this.legs.splice(i - 1, 2, ...was.legs); this.stops.splice(i, 1, ...was.stops); } else if (this.ferme && (i === 0 || i === n - 1)) {  // le départ d'une boucle : elle se rouvre
      this.stops.pop(); this.legs.pop(); this.stops.shift(); this.legs.shift(); this.ferme = false;
    } else if (i === 0) { this.stops.shift(); this.legs.shift(); } else if (i === n - 1) { this.stops.pop(); this.legs.pop(); } else {
      const [leg] = await this.ask([{ de: this.stops[i - 1], vers: this.stops[i + 1], droit: this.legs[i - 1].droit && this.legs[i].droit }]);
      this.legs.splice(i - 1, 2, leg); this.stops.splice(i, 1);
    }
    if (this.stops.length < 3) this.ferme = false;
    this.sel = -1;
    this.onSelect?.(-1);
  }

  /** Rentrer au départ sans refaire l'aller : les chemins déjà pris sont donnés comme à éviter. */
  async home() {
    const first = this.stops[0]; const last = this.stops[this.stops.length - 1];
    const taken = []; let walked = 0;
    this.trace().points.forEach((p, i, all) => {
      if (i) walked += metres(all[i - 1], p);
      if (walked >= 150 && metres(p, first) > 250 && metres(p, last) > 250) { taken.push(p.slice(0, 2)); walked = 0; }
    });
    const [leg] = await this.ask([{ de: last, vers: first, eviter: taken.slice(0, 120) }]);
    this.legs.push(leg); this.stops.push(first); this.ferme = true;
  }

  back() {
    const legs = this.legs.map((l) => ({ ...l, points: [...l.points].reverse(), sol: turn(l.sol), traits: turn(l.traits) })).reverse();
    this.stops = [...this.stops, ...[...this.stops].reverse().slice(1)];
    this.legs = [...this.legs, ...legs];
    this.ferme = true;
  }

  reverse() {
    this.legs = this.legs.map((l) => ({ ...l, points: [...l.points].reverse(), sol: turn(l.sol), traits: turn(l.traits) })).reverse();
    this.stops = [...this.stops].reverse();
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

  // ------------------------------------------------------------ le dessin
  draw() {
    this.release();
    this.carte.map.getContainer().classList[this.ferme ? "remove" : "add"]("pc-pose");  // une boucle fermée ne s'allonge plus d'un toucher
    const g = this.group.clearLayers();
    const { points } = this.trace();
    if (points.length > 1) {
      L.polyline(points, { color: "#fff", weight: 8, opacity: 0.9, interactive: false }).addTo(g);
      this.lines = this.legs.map((l) => L.polyline(l.points, { color: css("--gr-red"), weight: 4, dashArray: l.droit ? "3 9" : null, interactive: false }).addTo(g));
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
      m.on("dragstart", () => { if (this.legs.length) this.follow(this.around(i), p); });
      m.on("drag", (e) => this.live?.go(spot(e)));
      m.on("dragend", () => { const x = m.getLatLng(); this.su = true; this.run(() => this.move(p, [x.lat, x.lng])); });
      m.on("click", (e) => { L.DomEvent.stop(e); this.sel = this.sel === i ? -1 : i; this.onSelect?.(this.sel); this.draw(); });
    });
    this.onChange?.();
  }

  /** Pendant qu'on tire, le nouveau tracé suit la main. Le moteur répond à une question à la fois, toujours sur le dernier
   *  endroit ; un fil en pointillé va de l'endroit où elle l'a pris (``from``) à celui où elle est. */
  follow(span, from) {
    this.release();
    const map = this.carte.map; const layer = L.layerGroup().addTo(map); const color = css("--gr-red");
    const thread = L.polyline([], { color, weight: 2, opacity: 0.6, dashArray: "2 7", interactive: false }).addTo(layer);
    const halo = L.polyline([], { color: "#fff", weight: 8, opacity: 0.9, interactive: false }).addTo(layer);
    const shape = L.polyline([], { color, weight: 4, interactive: false }).addTo(layer);
    const inside = span.loop ? [span.from, 0] : Array.from({ length: span.to - span.from + 1 }, (_, n) => span.from + n);
    // l'ancien ne pâlit qu'une fois le nouveau dessiné ; là où rien ne passe, c'est lui qui restera
    const fade = (on) => inside.forEach((k) => this.lines?.[k]?.setStyle({ opacity: on ? 0.28 : 1 }));
    map.getContainer().classList.add("pc-tire");
    let wanted = null; let asking = false;
    const live = this.live = { legs: new Map(), layer, go: (p) => {
      thread.setLatLngs([from, p]);
      wanted = p; ask();
    } };
    const ask = async () => {
      if (asking || !wanted || this.live !== live) return;
      const p = wanted; wanted = null; asking = true;
      let legs = [];
      try { legs = (await this.reroute(span, p)).filter(Boolean); } catch { /* ici, aucun chemin : le fil le dit, et l'on tire plus loin */ }
      if (this.live === live) {
        live.legs = new Map(legs.length ? inside.map((k, n) => [k, span.loop ? [legs[n]] : n ? [] : legs]) : []);
        [halo, shape].forEach((l) => l.setLatLngs(legs.map((x) => x.points)));
        fade(legs.length);
        this.onChange?.();
      }
      setTimeout(() => { asking = false; ask(); }, PAUSE);
    };
  }

  /** La main a lâché : plus rien ne suit. */
  release() {
    this.live?.layer.remove();
    this.live = null;
    this.carte.map.getContainer().classList.remove("pc-tire");
  }

  /** Le tracé est pris ici, à la souris : il passera là où elle le lâchera. */
  take(p) {
    const ghost = L.marker(p, { interactive: false, keyboard: false, zIndexOffset: 700, icon: dot("pose choisi", 18) }).addTo(this.carte.map);
    this.follow(this.through(this.nearest(p)), p);
    return {
      go: (q) => { ghost.setLatLng(q); this.live?.go(q); },
      drop: (q) => { this.pulled = Date.now(); this.su = true; this.run(() => this.pass(this.through(this.nearest(p)), q)).finally(() => ghost.remove()); },
    };
  }
}
