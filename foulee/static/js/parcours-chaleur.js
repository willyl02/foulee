// La carte de chaleur d'« Explorer » : mes sorties telles que la montre les a tracées, l'une sur l'autre. Une seule, c'est un trait
// orange ; là où elles se superposent, il rougit, puis il fonce. Rien n'est ramené aux rues de la carte : de tout près, on voit
// par où je suis vraiment passé.

const UNIT = 1e5;  // les traces arrivent en cent-millièmes de degré, chaque point en écart au précédent (foulee/parcours/explorer.py)
const ONCE = [255, 150, 64]; const OFTEN = [205, 30, 20]; const DAILY = [56, 5, 11];
const RED = 0.2;   // ce qu'une sortie ajoute de rouge : la moitié en trois fois, presque tout en dix
const WIDTHS = { 12: 1.5, 13: 1.7, 14: 2, 15: 2.4, 16: 2.9, 17: 3.6, 18: 5, 19: 7 };  // fin de loin ; de tout près, large comme un trottoir

/** Ce qu'une sortie ajoute de sombre : au plus foncé là où l'on passe le plus (``most`` sorties), et jamais avant une trentaine. */
const dark = (most) => 1 - 0.1 ** (1 / Math.max(30, most));
const rgb = (c) => `rgb(${c.map(Math.round).join(", ")})`;

/** La couleur de ``n`` sorties l'une sur l'autre : ce que donnent les couches de ``paint``. */
export function shade(n, most) {
  const over = (below, above, part) => below.map((v, i) => v + (above[i] - v) * part);
  return rgb(over(over(ONCE, OFTEN, 1 - (1 - RED) ** n), DAILY, 1 - (1 - dark(most)) ** n));
}

/** La légende, d'une fois à ``most`` fois. En doublements : de 1 à 2 fois, ça se voit ; de 41 à 42, non. */
export const scale = (most) => `linear-gradient(90deg, ${Array.from({ length: 7 }, (_, k) => shade(Math.max(2, most) ** (k / 6), most)).join(", ")})`;

/** Un bout de trace, en position sur la carte du monde vue comme un carré de côté 1 (projection de Mercator). */
export function flat(part) {
  const out = new Float64Array(part.length);
  for (let i = 0, lat = 0, lon = 0; i < part.length; i += 2) {
    lat += part[i]; lon += part[i + 1];
    const s = Math.sin((lat / UNIT) * (Math.PI / 180));
    out[i] = (lon / UNIT + 180) / 360; out[i + 1] = 0.5 - Math.log((1 + s) / (1 - s)) / (4 * Math.PI);
  }
  return out;
}

/** Ce qu'une sortie (des bouts ``flat``) traverse du carreau ``x``, ``y`` : une seule ligne à tracer, pour qu'un aller-retour ou dix tours
 *  de piste ne comptent qu'une fois ; null : elle n'y passe pas. ``pen`` : un Path2D, ou de quoi le remplacer. */
export function crossing(parts, { x, y }, zoom, size, margin, pen = () => new Path2D()) {
  const world = 2 ** zoom; const more = margin / size;
  const [left, top, right, bottom] = [(x - more) / world, (y - more) / world, (x + 1 + more) / world, (y + 1 + more) / world];
  let path = null;
  for (const p of parts) {
    let down = false;
    for (let i = 2; i < p.length; i += 2) {
      const [ax, ay, bx, by] = [p[i - 2], p[i - 1], p[i], p[i + 1]];
      if ((ax < left && bx < left) || (ax > right && bx > right) || (ay < top && by < top) || (ay > bottom && by > bottom)) { down = false; continue; }
      path ||= pen();
      if (!down) path.moveTo((ax * world - x) * size, (ay * world - y) * size);
      path.lineTo((bx * world - x) * size, (by * world - y) * size);
      down = true;
    }
  }
  return path;
}

/** Le calque : les carreaux se dessinent un par un, comme ceux du fond de carte. ``traces`` : une liste de bouts par sortie. */
export function chaleur(traces, most, options) {
  const outings = traces.map((parts) => parts.map(flat));
  const Tiles = L.GridLayer.extend({
    createTile(at, done) {
      const size = this.getTileSize().x;
      const tile = document.createElement("canvas");
      tile.width = tile.height = Math.round(size * Math.min(2, window.devicePixelRatio || 1));  // 1,1 ou 1,25 : Windows et le zoom du navigateur
      setTimeout(() => { paint(tile, at, size); done(null, tile); });  // la carte bouge d'abord, les traits suivent
      return tile;
    },
  });
  function paint(tile, at, size) {
    const width = WIDTHS[Math.max(12, Math.min(19, at.z))];
    const paths = outings.map((parts) => crossing(parts, at, at.z, size, width)).filter(Boolean);
    if (!paths.length) return;
    const g = tile.getContext("2d");
    g.scale(tile.width / size, tile.width / size);
    Object.assign(g, { lineWidth: width, lineJoin: "round", lineCap: "round" });
    // tout l'orange, puis le rouge, puis le sombre : ce qui compte est le nombre de sorties, pas leur ordre
    [[ONCE, 1], [OFTEN, RED], [DAILY, dark(most)]].forEach(([color, part]) => {
      g.strokeStyle = rgb(color); g.globalAlpha = part;
      paths.forEach((path) => g.stroke(path));
    });
  }
  return new Tiles({ updateWhenZooming: false, ...options });
}
