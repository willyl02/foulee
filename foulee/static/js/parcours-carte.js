// La carte des parcours : le fond, la zone (tout le reste est grisé), les tracés proposés, le départ, et les poignées pour
// corriger un contour. Leaflet, comme la carte d'une séance.
import { icon } from "./icons.js";
import { between, LIEUX } from "./parcours-outils.js";
import { dot, handle, mouse, spot } from "./parcours-tirer.js";
import { TILES } from "./tiles-activity.js";

const WORLD = [[-85, -360], [85, -360], [85, 360], [-85, 360]];
const FRANCE = [[42.3, -4.8], [51.1, 8.2]];
const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
// mes passages, du plus rare au plus fréquent : la même teinte, de plus en plus foncée, sur une carte qui reste claire dans les deux thèmes
export const CHALEUR = ["#ff9d4d", "#fb7a2a", "#ee5519", "#d63313", "#ab1c12", "#760f12", "#40070d"];
/** La nuance de ``times`` passages, quand le chemin le plus couru l'a été ``most`` fois. En doublements : de 1 à 2 fois, ça se voit. */
export const shade = (times, most) => Math.round((Math.log2(Math.max(1, times)) / Math.log2(Math.max(4, most))) * (CHALEUR.length - 1));

export class Carte {
  constructor(el, fond) {
    this.map = L.map(el, { zoomControl: false, attributionControl: true });
    L.control.zoom({ position: "bottomright", zoomInTitle: "Zoomer", zoomOutTitle: "Dézoomer" }).addTo(this.map);
    this.map.attributionControl.setPrefix("");
    const choice = TILES[fond];
    // les chemins viennent d'OpenStreetMap même sur le fond de l'IGN : sa licence demande de le dire
    if (choice) L.tileLayer(choice[0], choice[1]).addTo(this.map);
    if (fond !== "osm") this.map.attributionControl.addAttribution("Chemins : © OpenStreetMap");
    this.layers = { zone: L.layerGroup(), voies: L.layerGroup(), lieux: L.layerGroup(), pales: L.layerGroup(), choisi: L.layerGroup(), points: L.layerGroup(), edition: L.layerGroup() };
    Object.values(this.layers).forEach((g) => g.addTo(this.map));
    this.cursor = null;
    this.map.fitBounds(FRANCE);
    // de loin, les fontaines et les points de vue ne seraient qu'un tas d'icônes
    const near = () => el.classList.toggle("pc-loin", this.map.getZoom() < 13);
    this.map.on("zoomend", near); near();
    this.observer = new ResizeObserver(() => this.map.invalidateSize());
    this.observer.observe(el);
  }

  dispose() { this.observer.disconnect(); this.map.remove(); }

  /** Le contour en pointillé, et le monde autour en gris : on voit d'emblée où l'on ne va pas. */
  zone(contour, interdits = [], evites = [], cercle = null) {
    const g = this.layers.zone.clearLayers();
    if (contour?.length > 2) {
      L.polygon([WORLD, contour], { stroke: false, fillColor: "#15201b", fillOpacity: 0.26, interactive: false }).addTo(g);
      L.polygon(contour, { color: css("--ink"), weight: 2.2, dashArray: "2 7", fill: false, interactive: false }).addTo(g);
    }
    if (cercle) L.circle(cercle[0], { radius: cercle[1], color: css("--s1"), weight: 2, dashArray: "6 6", fill: false, interactive: false }).addTo(g);
    interdits.forEach((a) => L.polygon(a, { color: css("--gr-red"), weight: 1.5, dashArray: "4 4", fillColor: css("--gr-red"), fillOpacity: 0.16, interactive: false }).addTo(g));
    evites.forEach((e) => L.marker([e.lat, e.lon], { icon: dot("evite", 16, "×"), interactive: false, keyboard: false }).addTo(g));
  }

  /** « Explorer » : les chemins et les rues de la zone ([[genre, combien de fois couru, points, …]]) : d'autant plus foncés qu'on y
   *  passe souvent, et en trait fin ceux qui attendent ; null : on l'enlève. */
  explorer(voies) {
    const g = this.layers.voies.clearLayers();
    if (!voies) return;
    // des milliers de bouts : dessinés d'un coup, pas un par un, et sous le parcours
    if (!this.canvas) { this.map.createPane("voies").style.zIndex = 350; this.canvas = L.canvas({ padding: 0.4, pane: "voies" }); }
    const draw = (lines, color, weight, opacity) => { if (lines.length) L.polyline(lines, { renderer: this.canvas, pane: "voies", color, weight, opacity, lineCap: "round", interactive: false }).addTo(g); };
    const most = Math.max(...voies.map(([, times]) => times));
    const shades = Array.from({ length: CHALEUR.length }, () => []);
    draw(voies.filter(([, times]) => !times).map(([, , points]) => points), css("--pc-reste"), 1.4, 0.75);
    voies.forEach(([, times, points]) => { if (times) shades[shade(times, most)].push(points); });
    // les plus courus en dernier : à un carrefour, c'est leur couleur qui reste ; et un rien plus larges
    shades.forEach((lines, i) => draw(lines, CHALEUR[i], 1.9 + i * 0.17, 0.95));
  }

  /** L'eau, les toilettes, les points de vue : ``onPass(lieu)`` ajoute l'endroit au parcours cherché. */
  lieux(list, onPass) {
    const g = this.layers.lieux.clearLayers();
    (list || []).forEach((x) => {
      const [name, ico] = LIEUX[x.genre];
      const mark = L.marker([x.lat, x.lon], { icon: dot(`lieu ${x.genre}`, 24, icon(ico)), title: x.nom || name, alt: x.nom || name }).addTo(g);
      mark.on("click", () => {
        const box = document.createElement("div");
        box.className = "pc-bulle";
        const text = document.createElement("p");
        text.textContent = [x.nom || name, x.nom && x.genre !== "vue" ? name.toLowerCase() : "", x.genre === "cimetiere" ? "souvent un robinet" : ""].filter(Boolean).join(", ");
        const go = document.createElement("button");
        go.type = "button"; go.className = "btn btn-small"; go.textContent = "Passer par là";
        box.append(text, go);
        // la bulle ne se cache ni sous la barre du haut, ni sous les boutons de droite
        const popup = L.popup({ closeButton: false, offset: [0, -8], autoPanPaddingTopLeft: [20, 110], autoPanPaddingBottomRight: [130, 20] }).setLatLng([x.lat, x.lon]).setContent(box).openOn(this.map);
        go.onclick = () => { popup.remove(); onPass(x); };
      });
    });
  }

  points({ depart, arrivee, passages = [] }, onDrag) {
    const g = this.layers.points.clearLayers();
    const add = (p, cls, size, label, key) => {
      if (!p) return;
      const m = L.marker(p, { icon: dot(cls, size), draggable: Boolean(onDrag), title: label, alt: label, zIndexOffset: 500 }).addTo(g);
      if (onDrag) m.on("dragend", () => { const x = m.getLatLng(); onDrag(key, [x.lat, x.lng]); });
    };
    passages.forEach((p, i) => add(p, "passage", 16, "Lieu où passer", `passage-${i}`));
    add(arrivee, "arrivee", 20, "Arrivée", "arrivee");
    add(depart, "depart", 20, "Départ", "depart");
  }

  /** Les propositions en pâle, celle choisie en rouge par-dessus. ``onPick(i)`` : une autre a été touchée ; ``onTouch(p)`` et
   *  ``onPull(e)`` : la choisie, touchée ou prise à la souris ; ``alone`` : la choisie seulement, et en bleu (sur
   *  « Explorer », l'orange et le rouge disent déjà où l'on passe). */
  routes(list, sel, { onPick, onTouch, onPull, alone = false } = {}) {
    const pale = this.layers.pales.clearLayers();
    list.forEach((r, i) => {
      if (i === sel || alone) return;
      const line = L.polyline(r.points, { color: css("--s1"), weight: 4, opacity: 0.34, lineJoin: "round" }).addTo(pale);
      line.on("click", (e) => { L.DomEvent.stop(e); onPick(i); });
      line.on("mouseover", () => line.setStyle({ opacity: 0.8 }));
      line.on("mouseout", () => line.setStyle({ opacity: 0.34 }));
    });
    this.route(list[sel], alone ? "--s1" : "--gr-red", onTouch, onPull);
  }

  route(r, color, onTouch, onPull) {
    const g = this.layers.choisi.clearLayers();
    this.follow(null);
    if (!r?.points?.length) return;
    L.polyline(r.points, { color: "#fff", weight: 8, opacity: 0.9, lineJoin: "round", interactive: false }).addTo(g);
    L.polyline(r.points, { color: css(color), weight: 4, lineJoin: "round", interactive: false }).addTo(g);
    // une ligne invisible par-dessus, large pour le doigt ; la souris vise mieux, et doit pouvoir déplacer la carte juste à côté
    const line = L.polyline(r.points, { color: "#000", opacity: 0, weight: mouse() ? 16 : 24 }).addTo(g);
    line.on("click", (e) => { L.DomEvent.stop(e); onTouch(spot(e)); });
    if (mouse()) { line.on("mousedown", onPull); handle(this.map, line, g); }
    // les efforts de la séance, par-dessus : on voit d'emblée où ça accélère
    (r.calage?.blocs || []).forEach(([from, to]) => L.polyline(between(r.points, from, to), { color: css("--s4"), weight: 7, lineJoin: "round", interactive: false }).addTo(g));
    this.arrows(r.points, g);
  }

  /** Quelques flèches le long du tracé : dans quel sens on court. */
  arrows(points, g) {
    const n = Math.min(8, Math.floor(points.length / 12));
    for (let k = 1; k <= n; k += 1) {
      const i = Math.floor((k * (points.length - 1)) / (n + 1));
      const [a, b] = [points[i], points[i + 1]];
      const angle = (Math.atan2((b[1] - a[1]) * Math.cos((a[0] * Math.PI) / 180), b[0] - a[0]) * 180) / Math.PI;
      L.marker(a, { icon: dot("fleche", 14, `<i style="transform:rotate(${angle.toFixed(0)}deg)"></i>`), interactive: false, keyboard: false }).addTo(g);
    }
  }

  follow(p) {
    if (!p) { this.cursor?.remove(); this.cursor = null; return; }
    if (!this.cursor) this.cursor = L.marker(p, { icon: dot("curseur", 16), interactive: false, keyboard: false, zIndexOffset: 900 }).addTo(this.map);
    else this.cursor.setLatLng(p);
  }

  /** En regarde-t-on un bout de près ? Ni le tracé tout entier, ni ailleurs. */
  near(points) {
    const view = this.map.getBounds();
    return points.some((p) => view.contains(p)) && !points.every((p) => view.contains(p));
  }

  fit(points, pad = [30, 30, 30, 30]) {
    if (!points?.length) return;
    this.map.fitBounds(L.latLngBounds(points), { paddingTopLeft: [pad[3], pad[0]], paddingBottomRight: [pad[1], pad[2]], maxZoom: 16 });
  }

  /** Le prochain toucher de la carte donne un point ; rend de quoi annuler. */
  pick(callback) {
    const el = this.map.getContainer();
    el.classList.add("pc-vise");
    const done = () => { el.classList.remove("pc-vise"); this.map.off("click", hit); };
    const hit = (e) => { done(); callback(spot(e)); };
    this.map.on("click", hit);
    return done;
  }

  /** Un contour à corriger : des coins qu'on tire, et entre deux coins une petite poignée qui en crée un. */
  edit(contour, onChange, { onCorner } = {}) {
    let pts = contour.map((p) => [...p]);
    let sel = -1;
    const g = this.layers.edition;
    const poly = L.polygon(pts, { color: css("--gr-red"), weight: 2.5, fillColor: css("--gr-red"), fillOpacity: 0.06, interactive: false });
    const middle = (i) => { const a = pts[i]; const b = pts[(i + 1) % pts.length]; return [(a[0] + b[0]) / 2, (a[1] + b[1]) / 2]; };
    const draw = () => {
      g.clearLayers();
      poly.setLatLngs(pts).addTo(g);
      if (pts.length > 1) pts.forEach((_, i) => {
        if (pts.length === 2 && i) return;
        const h = L.marker(middle(i), { icon: dot("milieu", 26), draggable: true, title: "Tirer pour ajouter un coin", keyboard: false }).addTo(g);
        h.on("drag", (e) => { poly.setLatLngs([...pts.slice(0, i + 1), spot(e), ...pts.slice(i + 1)]); });
        h.on("dragend", () => { const x = h.getLatLng(); pts.splice(i + 1, 0, [x.lat, x.lng]); sel = i + 1; changed(); });
      });
      pts.forEach((p, i) => {
        const m = L.marker(p, { icon: dot(`coin${i === sel ? " choisi" : ""}`, 30), draggable: true, title: "Coin de la zone : tire-le" }).addTo(g);
        m.on("drag", (e) => { pts[i] = spot(e); poly.setLatLngs(pts); });
        m.on("dragend", () => { sel = i; changed(); });
        m.on("click", (e) => { L.DomEvent.stop(e); sel = sel === i ? -1 : i; draw(); onCorner?.(sel); });
      });
    };
    const changed = () => { draw(); onCorner?.(sel); onChange?.(pts); };
    draw();
    return {
      get points() { return pts; },
      set(next) { pts = next.map((p) => [...p]); sel = -1; changed(); },
      add(p) { pts.push([...p]); sel = -1; changed(); },
      removeSelected() { if (sel >= 0 && pts.length > 3) { pts.splice(sel, 1); sel = -1; changed(); } },
      stop() { g.clearLayers(); },
    };
  }
}

/** Un cercle de ``radius`` mètres autour d'un point, en 14 coins : facile à corriger ensuite. */
export function circle(center, radius) {
  const lat = radius / 111195; const lon = lat / Math.cos((center[0] * Math.PI) / 180);
  return Array.from({ length: 14 }, (_, k) => {
    const a = (k / 14) * 2 * Math.PI;
    return [center[0] + lat * Math.cos(a), center[1] + lon * Math.sin(a)];
  });
}

export function inside(p, contour) {
  let found = false;
  for (let i = 0, j = contour.length - 1; i < contour.length; j = i, i += 1) {
    const a = contour[j]; const b = contour[i];
    if ((a[0] > p[0]) !== (b[0] > p[0]) && p[1] < ((b[1] - a[1]) * (p[0] - a[0])) / (b[0] - a[0]) + a[1]) found = !found;
  }
  return found;
}
