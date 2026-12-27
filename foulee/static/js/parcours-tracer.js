// Tracer ou retoucher un parcours à la main. Le tracé est une suite de points posés et de tronçons entre eux : un geste
// n'en recalcule que un ou deux, le reste ne bouge pas (une proposition retouchée garde donc son tracé partout ailleurs).
// À la souris, le tracé lui-même se tire vers une autre route, et suit la main en direct.
import * as api from "./api.js";
import { metres, onto, split, unhook } from "./parcours-outils.js";

const same = (a, b) => Boolean(a && b) && metres(a, b) < 25;
const turn = (text) => [...text].reverse().join("");
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
const mouse = () => matchMedia("(hover: hover) and (pointer: fine)").matches;
const spot = (ev) => [ev.latlng.lat, ev.latlng.lng];
const dot = (cls, size) => L.divIcon({ className: `pc-pt ${cls}`, iconSize: [size, size] });
const PAUSE = 60;  // entre deux questions au moteur pendant qu'on tire, en millisecondes
/** Pendant qu'on tire, la carte ne glisse pas, et la page ne sélectionne pas ce que la souris survole : au geste d'après, le
 *  navigateur croirait qu'on déplace cette sélection. */
const hold = (map, on) => {
  map.dragging[on ? "disable" : "enable"]();
  ["TextSelection", "ImageDrag"].forEach((what) => L.DomUtil[(on ? "disable" : "enable") + what]());
};

export class Tracer {
  constructor(carte, { toast, onChange, onSelect }) {
    Object.assign(this, { carte, toast, onChange, onSelect });
    this.stops = []; this.legs = []; this.ferme = false;
    this.droit = false; this.sel = -1; this.busy = 0;
    this.past = []; this.future = [];
    this.live = null;       // ce que la main est en train de changer : { legs: Map(tronçon → ceux qui le remplacent), layer }
    this.souris = mouse();  // au doigt, on pose un point puis on le tire : tirer le tracé déplacerait la carte
    this.su = false;        // il l'a déjà fait : on ne le lui explique plus
    this.queue = Promise.resolve();
    this.group = L.layerGroup().addTo(carte.map);
    this.onMap = (e) => { if (Date.now() - (this.pulled || 0) > 400) this.run(() => this.add([e.latlng.lat, e.latlng.lng])); };
    carte.map.on("click", this.onMap);
    carte.map.getContainer().classList.add("pc-trace");
  }

  stop() {
    this.carte.map.off("click", this.onMap);
    this.carte.map.getContainer().classList.remove("pc-trace", "pc-tire");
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
    return res.troncons.map((t, i) => ({ points: t.points, sol: t.sol, traits: t.traits || "", droit: Boolean(list[i].droit) }));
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

  /** Ce qu'un geste refait. ``i`` : un point qui bouge, donc les tronçons d'avant et d'après ; ``k`` : un tronçon tiré par le
   *  milieu, donc ses deux moitiés. L'endroit où va la main manque : c'est ``vers`` pour l'un, ``de`` pour l'autre. */
  parts({ i, k }) {
    if (k != null) return [{ k, de: this.stops[k], droit: this.legs[k].droit }, { k, vers: this.stops[k + 1], droit: this.legs[k].droit }];
    const [before, after] = this.ferme && i === 0 ? [this.stops.length - 2, 0] : [i - 1, i];
    return [before >= 0 && { k: before, de: this.stops[before], droit: this.legs[before].droit },
      after < this.legs.length && { k: after, vers: this.stops[after + 1], droit: this.legs[after].droit }].filter(Boolean);
  }
  async askParts(parts, p) {
    const legs = await this.ask(parts.map(({ de = p, vers = p, droit }) => ({ de, vers, droit })));
    return legs.length === 2 && !legs[0].droit && !legs[1].droit ? unhook(...legs) : legs;
  }

  async move(i, p) {
    const parts = this.parts({ i });
    if (!parts.length) { this.stops[i] = p; return; }
    const legs = await this.askParts(parts, p);
    parts.forEach((x, n) => { this.legs[x.k] = legs[n]; });
    const [first] = legs;
    this.stops[i] = (parts[0].de ? first.points[first.points.length - 1] : first.points[0]).slice(0, 2);
    if (this.ferme && i === 0) this.stops[this.stops.length - 1] = this.stops[0];
  }

  /** Le tronçon ``k`` passe maintenant par ``p`` : un point de plus. */
  async bend(k, p) {
    const legs = await this.askParts(this.parts({ k }), p);
    this.legs.splice(k, 1, ...legs);
    this.stops.splice(k + 1, 0, legs[1].points[0].slice(0, 2));
    this.sel = -1;
    this.onSelect?.(-1);
  }

  /** L'endroit du tracé le plus proche, et son tronçon ``k``. */
  nearest(p) { return this.legs.map((leg, k) => ({ k, ...onto(leg.points, p) })).reduce((a, b) => (b.d < a.d ? b : a)); }

  /** Un point de plus sur le tracé, là où il a été touché : rien à recalculer tant qu'on ne le tire pas. */
  insert(p) {
    if (!this.legs.length) return false;
    const place = this.nearest(p); const { k, q } = place;
    const close = [k, k + 1].find((i) => same(this.stops[i], q));  // tout contre un point déjà posé : c'est lui qu'on choisit
    const halves = close == null && split(this.legs[k], place);
    if (halves) { this.legs.splice(k, 1, ...halves); this.stops.splice(k + 1, 0, q.slice(0, 2)); }
    this.sel = close ?? k + 1;
    if (this.ferme && this.sel === this.stops.length - 1) this.sel = 0;  // la fin d'une boucle, c'est son départ
    this.onSelect?.(this.sel);
    return Boolean(halves);
  }

  async remove(i) {
    const n = this.stops.length;
    if (this.ferme && (i === 0 || i === n - 1)) {  // le départ d'une boucle : elle se rouvre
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
    let total = 0;
    for (let i = 1; i < points.length; i += 1) total += metres(points[i - 1], points[i]);
    const every = Math.max(700, total / 12);
    this.stops = [points[0].slice(0, 2)]; this.legs = [];
    let from = 0; let walked = 0;
    for (let i = 1; i < points.length; i += 1) {
      walked += metres(points[i - 1], points[i]);
      if (walked >= every || i === points.length - 1) {
        this.legs.push({ points: points.slice(from, i + 1), sol: sol.slice(from, i), traits: traits.slice(from, i), droit: false });
        this.stops.push(points[i].slice(0, 2));
        from = i; walked = 0;
      }
    }
    this.ferme = this.stops.length > 2 && same(this.stops[0], this.stops[this.stops.length - 1]);
    this.past = []; this.future = [];
    this.draw();
  }

  trace() {
    const points = []; let sol = ""; let traits = "";
    this.legs.flatMap((leg, k) => this.live?.legs.get(k) || [leg]).forEach((leg) => {
      const joined = points.length && metres(points[points.length - 1], leg.points[0]) < 1.5;
      if (points.length && !joined) { sol += "i"; traits += "A"; }
      points.push(...(joined ? leg.points.slice(1) : leg.points));
      sol += leg.sol; traits += leg.traits;
    });
    // un parcours gardé d'avant n'a pas de traits : on ne les connaît alors pas pour le tout
    return { points, sol, traits: traits.length === sol.length ? traits : "" };
  }

  // ------------------------------------------------------------ le dessin
  draw() {
    this.release();
    const g = this.group.clearLayers();
    const { points } = this.trace();
    if (points.length > 1) {
      L.polyline(points, { color: "#fff", weight: 8, opacity: 0.9, interactive: false }).addTo(g);
      this.lines = this.legs.map((l) => L.polyline(l.points, { color: css("--gr-red"), weight: 4, dashArray: l.droit ? "3 9" : null, interactive: false }).addTo(g));
      const line = L.polyline(points, { color: "#000", opacity: 0, weight: 26, bubblingMouseEvents: false }).addTo(g);
      line.on("click", (e) => { L.DomEvent.stop(e); this.run(() => this.insert(spot(e))); });
      line.on("mousedown", (e) => this.pull(e));
      if (this.souris) this.handle(line, g);
    }
    this.stops.forEach((p, i) => {
      if (this.ferme && i === this.stops.length - 1) return;  // le même que le départ
      const cls = i === 0 ? "depart" : i === this.stops.length - 1 ? "arrivee" : "pose";
      const size = i === 0 || i === this.stops.length - 1 ? 22 : 18;
      const m = L.marker(p, { draggable: true, zIndexOffset: i ? 400 : 600, title: i ? "Tire ce point, ou touche-le pour l'enlever" : "Départ",
        icon: dot(`${cls}${i === this.sel ? " choisi" : ""}`, size) }).addTo(g);
      m.on("dragstart", () => this.follow({ i }));
      m.on("drag", (e) => this.live?.go(spot(e)));
      m.on("dragend", () => { const x = m.getLatLng(); this.su = true; this.run(() => this.move(i, [x.lat, x.lng])); });
      m.on("click", (e) => { L.DomEvent.stop(e); this.sel = this.sel === i ? -1 : i; this.onSelect?.(this.sel); this.draw(); });
    });
    this.onChange?.();
  }

  /** Sous la souris, une poignée court le long du tracé : on voit qu'il se prend. */
  handle(line, g) {
    const map = this.carte.map;
    const grip = L.marker(this.stops[0], { interactive: false, keyboard: false, zIndexOffset: 300, icon: dot("poignee", 16) });
    line.on("mousemove", (e) => {
      const near = !this.live && line.closestLayerPoint(e.layerPoint);
      if (near) grip.setLatLng(map.layerPointToLatLng(near)).addTo(g); else grip.remove();
    });
    line.on("mouseout", () => grip.remove());
  }

  /** Pendant qu'on tire, le nouveau tracé suit la main. Le moteur répond à une question à la fois, toujours sur le dernier
   *  endroit ; entre deux réponses, un pointillé relie la main aux points voisins. */
  follow(what) {
    this.release();
    const parts = this.parts(what);
    if (!parts.length) return;
    const map = this.carte.map; const layer = L.layerGroup().addTo(map); const color = css("--gr-red");
    const thread = L.polyline([], { color, weight: 2, opacity: 0.6, dashArray: "2 7", interactive: false }).addTo(layer);
    const halo = L.polyline([], { color: "#fff", weight: 8, opacity: 0.9, interactive: false }).addTo(layer);
    const shape = L.polyline([], { color, weight: 4, interactive: false }).addTo(layer);
    parts.forEach(({ k }) => this.lines?.[k]?.setStyle({ opacity: 0.28 }));
    map.getContainer().classList.add("pc-tire");
    let wanted = null; let asking = false;
    const live = this.live = { legs: new Map(), layer, go: (p) => {
      thread.setLatLngs([parts[0].de, p, parts[parts.length - 1].vers].filter(Boolean));
      wanted = p; ask();
    } };
    const ask = async () => {
      if (asking || !wanted || this.live !== live) return;
      const p = wanted; wanted = null; asking = true;
      let legs = [];
      try { legs = await this.askParts(parts, p); } catch { /* ici, aucun chemin : le pointillé le dit, et l'on tire plus loin */ }
      if (this.live === live) {
        live.legs = new Map(legs.length ? parts.map(({ k }) => [k, legs.filter((_, n) => parts[n].k === k)]) : []);
        [halo, shape].forEach((l) => l.setLatLngs(legs.map((x) => x.points)));
        this.onChange?.();
      }
      asking = false;
      setTimeout(ask, PAUSE);
    };
  }

  /** La main a lâché : plus rien ne suit. */
  release() {
    this.live?.layer.remove();
    this.live = null;
    this.carte.map.getContainer().classList.remove("pc-tire");
  }

  /** À la souris : tirer le tracé lui-même le fait passer ailleurs. */
  pull(e) {
    if (e.originalEvent.pointerType === "touch" || e.originalEvent.button) return;
    const map = this.carte.map; const start = e.containerPoint; const { k } = this.nearest(spot(e));
    let ghost = null; let last = null;
    hold(map, true);
    const move = (ev) => {
      if (!ghost && ev.containerPoint.distanceTo(start) < 6) return;
      if (!ghost) {
        ghost = L.marker(ev.latlng, { interactive: false, keyboard: false, zIndexOffset: 700, icon: dot("pose choisi", 18) }).addTo(map);
        this.follow({ k });
      }
      ghost.setLatLng(ev.latlng);
      last = spot(ev);
      this.live?.go(last);
    };
    // lâché sur la barre du bas ou hors de la page, c'est lâché quand même : au dernier endroit de la carte
    document.addEventListener("mouseup", () => {
      map.off("mousemove", move); hold(map, false);
      if (!ghost) return;  // un simple clic : l'ajout d'un point s'en occupe
      this.pulled = Date.now();  // le clic qui suit le lâcher n'est pas un point de plus
      this.su = true;
      this.run(() => this.bend(k, last)).finally(() => ghost.remove());
    }, { once: true });
    map.on("mousemove", move);
  }
}
