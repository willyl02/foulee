// Tracer ou retoucher un parcours à la main. Le tracé est une suite de points posés et de tronçons entre eux : un geste
// n'en recalcule que un ou deux, le reste ne bouge pas (une proposition retouchée garde donc son tracé partout ailleurs).
import * as api from "./api.js";
import { metres } from "./parcours-outils.js";

const same = (a, b) => Boolean(a && b) && metres(a, b) < 25;
const turn = (text) => [...text].reverse().join("");
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

export class Tracer {
  constructor(carte, { toast, onChange, onSelect }) {
    Object.assign(this, { carte, toast, onChange, onSelect });
    this.stops = []; this.legs = []; this.ferme = false;
    this.droit = false; this.sel = -1; this.busy = 0;
    this.past = []; this.future = [];
    this.queue = Promise.resolve();
    this.group = L.layerGroup().addTo(carte.map);
    this.onMap = (e) => { if (Date.now() - (this.pulled || 0) > 400) this.run(() => this.add([e.latlng.lat, e.latlng.lng])); };
    carte.map.on("click", this.onMap);
    carte.map.getContainer().classList.add("pc-trace");
  }

  stop() {
    this.carte.map.off("click", this.onMap);
    this.carte.map.getContainer().classList.remove("pc-trace");
    this.group.remove();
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

  async move(i, p) {
    const n = this.stops.length;
    const [before, after] = this.ferme && i === 0 ? [n - 2, 0] : [i - 1, i];  // les tronçons de part et d'autre
    const list = [];
    if (before >= 0) list.push({ de: this.stops[before], vers: p, droit: this.legs[before].droit });
    if (after < this.legs.length) list.push({ de: p, vers: this.stops[after + 1], droit: this.legs[after].droit });
    if (!list.length) { this.stops[i] = p; return; }
    const legs = await this.ask(list);
    if (before >= 0) this.legs[before] = legs.shift();
    if (after < this.legs.length && legs.length) this.legs[after] = legs.shift();
    this.stops[i] = before >= 0 ? this.legs[before].points[this.legs[before].points.length - 1].slice(0, 2) : this.legs[after].points[0].slice(0, 2);
    if (this.ferme && i === 0) this.stops[n - 1] = this.stops[0];
  }

  /** Un point de plus sur le tracé, là où il a été touché : rien à recalculer tant qu'on ne le tire pas. */
  insert(p) {
    let best = [Infinity, 0, 0];
    this.legs.forEach((leg, k) => leg.points.forEach((q, j) => { const d = metres(p, q); if (d < best[0]) best = [d, k, j]; }));
    const [, k, j] = best;
    const leg = this.legs[k];
    if (!leg) return false;
    if (j === 0 || j === leg.points.length - 1) { this.sel = j ? k + 1 : k; this.onSelect?.(this.sel); return false; }
    this.legs.splice(k, 1, { ...leg, points: leg.points.slice(0, j + 1), sol: leg.sol.slice(0, j), traits: leg.traits.slice(0, j) }, { ...leg, points: leg.points.slice(j), sol: leg.sol.slice(j), traits: leg.traits.slice(j) });
    this.stops.splice(k + 1, 0, leg.points[j].slice(0, 2));
    this.sel = k + 1;
    this.onSelect?.(this.sel);
    return true;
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
    this.legs.forEach((leg) => {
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
    const g = this.group.clearLayers();
    const { points } = this.trace();
    if (points.length > 1) {
      L.polyline(points, { color: "#fff", weight: 9, opacity: 0.9, interactive: false }).addTo(g);
      this.legs.forEach((l) => L.polyline(l.points, { color: css("--gr-red"), weight: 5, dashArray: l.droit ? "3 9" : null, interactive: false }).addTo(g));
      const line = L.polyline(points, { color: "#000", opacity: 0, weight: 26, bubblingMouseEvents: false }).addTo(g);
      line.on("click", (e) => { L.DomEvent.stop(e); this.run(() => this.insert([e.latlng.lat, e.latlng.lng])); });
      line.on("mousedown", (e) => this.pull(e));
    }
    this.stops.forEach((p, i) => {
      if (this.ferme && i === this.stops.length - 1) return;  // le même que le départ
      const cls = i === 0 ? "depart" : i === this.stops.length - 1 ? "arrivee" : "pose";
      const size = i === 0 || i === this.stops.length - 1 ? 22 : 18;
      const m = L.marker(p, { draggable: true, zIndexOffset: i ? 400 : 600, title: i ? "Tire ce point, ou touche-le pour l'enlever" : "Départ",
        icon: L.divIcon({ className: `pc-pt ${cls}${i === this.sel ? " choisi" : ""}`, iconSize: [size, size] }) }).addTo(g);
      m.on("dragend", () => { const x = m.getLatLng(); this.run(() => this.move(i, [x.lat, x.lng])); });
      m.on("click", (e) => { L.DomEvent.stop(e); this.sel = this.sel === i ? -1 : i; this.onSelect?.(this.sel); this.draw(); });
    });
    this.onChange?.();
  }

  /** À la souris : tirer le tracé lui-même le fait passer ailleurs. */
  pull(e) {
    if (e.originalEvent.pointerType === "touch" || e.originalEvent.button) return;
    const map = this.carte.map; const start = e.containerPoint; const from = [e.latlng.lat, e.latlng.lng];
    let ghost = null;
    map.dragging.disable();
    const move = (ev) => {
      if (!ghost && ev.containerPoint.distanceTo(start) < 6) return;
      if (!ghost) ghost = L.marker(ev.latlng, { interactive: false, icon: L.divIcon({ className: "pc-pt pose choisi", iconSize: [18, 18] }) }).addTo(map);
      ghost.setLatLng(ev.latlng);
    };
    const up = (ev) => {
      map.off("mousemove", move); map.dragging.enable();
      if (!ghost) return;  // un simple clic : l'ajout d'un point s'en occupe
      ghost.remove();
      this.pulled = Date.now();  // le clic qui suit le lâcher n'est pas un point de plus
      this.run(async () => { if (this.insert(from) === false && this.sel < 0) return false; const i = this.sel; await this.move(i, [ev.latlng.lat, ev.latlng.lng]); this.sel = -1; this.onSelect?.(-1); return true; });
    };
    map.on("mousemove", move);
    map.once("mouseup", up);
  }
}
