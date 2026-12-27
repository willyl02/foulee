// Prendre le tracé à la souris et le tirer vers une autre route : la poignée qui court sous la main, et le geste. Le même sur
// une proposition (parcours-carte.js) et en pleine retouche (parcours-tracer.js).

/** Une souris ? Au doigt, tirer le tracé fait glisser la carte : on y pose un point, puis on tire ce point. */
export const mouse = () => matchMedia("(hover: hover) and (pointer: fine)").matches;
export const spot = (ev) => [ev.latlng.lat, ev.latlng.lng];
export const dot = (cls, size, html = "") => L.divIcon({ className: `pc-pt ${cls}`, iconSize: [size, size], html });

/** Pendant qu'on tire, la carte ne glisse pas, et la page ne sélectionne pas ce que la souris survole : au geste d'après, le
 *  navigateur croirait qu'on déplace cette sélection. */
const hold = (map, on) => {
  map.dragging[on ? "disable" : "enable"]();
  ["TextSelection", "ImageDrag"].forEach((what) => L.DomUtil[(on ? "disable" : "enable") + what]());
};

/** Sous la souris, une poignée court le long de la ligne : on voit qu'elle se prend. ``busy()`` : pas en ce moment. */
export function handle(map, line, group, busy = () => false) {
  const grip = L.marker([0, 0], { interactive: false, keyboard: false, zIndexOffset: 300, icon: dot("poignee", 16) });
  line.on("mousemove", (e) => {
    const near = !busy() && line.closestLayerPoint(e.layerPoint);
    if (near) grip.setLatLng(map.layerPointToLatLng(near)).addTo(group); else grip.remove();
  });
  line.on("mouseout", () => grip.remove());
}

/** La main vient de prendre la ligne (``e`` : son « mousedown »). Un simple clic n'est pas un geste : ``open`` n'est appelé
 *  qu'une fois la main partie, et rend de quoi la suivre, { go(p), drop(p) }. */
export function grab(map, e, open) {
  if (e.originalEvent.pointerType === "touch" || e.originalEvent.button) return;
  const start = e.containerPoint; let hand = null; let last = null;
  hold(map, true);
  const move = (ev) => {
    if (!hand && ev.containerPoint.distanceTo(start) < 6) return;
    hand ||= open();
    last = spot(ev);
    hand.go(last);
  };
  // lâché sur une barre d'outils ou hors de la page, c'est lâché quand même : au dernier endroit de la carte
  document.addEventListener("mouseup", () => {
    map.off("mousemove", move); hold(map, false);
    hand?.drop(last);
  }, { once: true });
  map.on("mousemove", move);
}
