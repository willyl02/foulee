"""Un faux moteur de chemins : un quadrillage inventé de 6 × 6 km (un carrefour tous les 300 m), des routes un rang sur
trois et des chemins ailleurs, un grand axe tout au sud, une colline au nord-est. Un village à l'ouest (rues éclairées), des
sentiers boueux un rang sur trois, une forêt au sud-est, une rivière au nord. Les mêmes questions que le vrai."""
from __future__ import annotations

import heapq
import math

from foulee.parcours import geo, voies
from foulee.parcours.moteur import AVOID_M, FAR_M, Couts, MoteurArrete, PasDeChemin, Trace

LAT0, LON0, STEP, SIZE = 49.0, 3.0, 300, 21
D_LAT = STEP / geo.M_LAT
D_LON = STEP / (geo.M_LAT * math.cos(math.radians(LAT0)))


def spot(i: float, j: float) -> tuple[float, float]:
    """Le carrefour de la colonne i (vers l'est) et du rang j (vers le nord)."""
    return LAT0 + j * D_LAT, LON0 + i * D_LON


ZONE = [spot(1.5, 1.5), spot(18.5, 1.5), spot(18.5, 18.5), spot(1.5, 18.5)]
CENTRE = spot(10, 10)


class FauxMoteur:
    def __init__(self, arrete: bool = False, chemins: bool = True) -> None:
        self.arrete, self.chemins, self.appels, self.maps, self.couts = arrete, chemins, 0, {}, []
        self.sait = {"forest", "river", "noise"}
        self.nodes = {}
        for i in range(SIZE):
            for j in range(SIZE):
                lat, lon = spot(i + 0.18 * math.sin(3 * i + 5 * j), j + 0.18 * math.cos(4 * i + j))
                self.nodes[i, j] = (lat, lon, 100 + 120 * math.exp(-((i - 15) ** 2 + (j - 15) ** 2) / 20))

    def ground(self, a, b) -> str:
        if a[1] == b[1] == 3:
            return "g"
        line = a[1] if a[1] == b[1] else a[0]
        return "r" if line % 3 == 1 or not self.chemins else "s" if line % 3 == 0 else "c"

    def flags(self, a, b, ground) -> int:
        """Les traits d'un tronçon (voies.py)."""
        east, north = max(a[0], b[0]), max(a[1], b[1])
        return ((voies.ECLAIRE if ground == "r" and east <= 12 else 0) | (voies.BOUE if ground == "s" else 0)
                | (voies.BRUIT if ground == "g" or north <= 4 else 0) | (voies.BOIS if east >= 13 and north <= 9 else 0)
                | (voies.EAU if a[1] == b[1] and a[1] in (14, 15) else 0))

    def _near(self, point, why):
        node = min(self.nodes, key=lambda n: geo.metres(self.nodes[n], point))
        if geo.metres(self.nodes[node], point) > FAR_M:
            raise PasDeChemin(why)
        return node

    def _free(self, a, b, mur, interdits, evites, cercle) -> bool:
        p, q = self.nodes[a], self.nodes[b]
        if cercle and any(geo.metres(x, cercle[0]) > cercle[1] for x in (p, q)):
            return False
        if mur and any(geo.crosses(p, q, mur[k - 1], mur[k]) for k in range(len(mur))):
            return False
        middle = ((p[0] + q[0]) / 2, (p[1] + q[1]) / 2)
        if any(geo.inside(x, zone) for zone in interdits for x in (p, middle, q)):
            return False
        return all(min(geo.metres(x, e) for x in geo.resample([p, q], 10)) > AVOID_M for e in evites)

    def _map(self, *walls) -> dict:
        """Les voisins de chaque carrefour, une fois les murs posés (le même mur sert à toute une recherche)."""
        key = repr(walls)
        if key not in self.maps:
            self.maps[key] = {a: [(b, self.ground(a, b), geo.metres(self.nodes[a], self.nodes[b])) for b in
                                  ((a[0] + 1, a[1]), (a[0] - 1, a[1]), (a[0], a[1] + 1), (a[0], a[1] - 1))
                                  if b in self.nodes and self._free(a, b, *walls)] for a in self.nodes}
        return self.maps[key]

    def _taken(self, pris) -> set:
        """Les tronçons où tombe un rond « déjà pris »."""
        out = set()
        for p in pris:
            i, j = int((p[1] - LON0) / D_LON), int((p[0] - LAT0) / D_LAT)
            for a in ((x, y) for x in (i - 1, i, i + 1) for y in (j - 1, j, j + 1)):
                for b in ((a[0] + 1, a[1]), (a[0], a[1] + 1)):
                    if a in self.nodes and b in self.nodes:
                        u, v = self.nodes[a], self.nodes[b]
                        if geo.metres(u, p) + geo.metres(v, p) < geo.metres(u, v) + 2:
                            out |= {(a, b), (b, a)}
        return out

    @staticmethod
    def _extra(couts, ground, flags) -> float:
        on = lambda flag: bool(flags & flag)  # noqa: E731
        return ((0 if on(voies.ECLAIRE) else couts.sombre) + couts.boue * on(voies.BOUE) + couts.bruit * on(voies.BRUIT)
                + (couts.bois if on(voies.BOIS) else couts.clairiere) + (0 if on(voies.EAU) else couts.sec)
                + {"s": couts.sentier, "c": couts.piste}.get(ground, 0))

    def relier(self, points, *, mur=None, interdits=(), evites=(), pris=(), couts=Couts(), cercle=None, courus=(), garder=True) -> Trace:
        self.appels += 1
        self.couts.append(couts)
        if self.arrete:
            raise MoteurArrete()
        stops = [self._near(p, "depart" if k == 0 else "arrivee") for k, p in enumerate(points)]
        ways = self._map(mur, interdits, evites, cercle)
        price = {"c": couts.chemin, "s": couts.chemin, "r": couts.route, "g": couts.grand}
        gentle = couts.pente / 100 if couts.pente > 1.5 else 0
        taken = self._taken(pris) if couts.repris else ()
        run = self._taken(courus) if couts.couru else ()
        path, sol, traits = [stops[0]], [], []
        for start, end in zip(stops, stops[1:]):
            best, came, todo = {start: 0.0}, {}, [(0.0, start)]
            while todo:
                cost, node = heapq.heappop(todo)
                if node == end:
                    break
                if cost > best[node]:
                    continue
                for near, ground, size in ways[node]:
                    up = self.nodes[near][2] - self.nodes[node][2]
                    total = (cost + price[ground] * size * (1 + self._extra(couts, ground, self.flags(node, near, ground)))
                             + couts.montee * max(0, up - size * gentle) + couts.descente * max(0, -up - size * gentle))
                    if (node, near) in taken:
                        total += couts.repris * 100
                    if (node, near) in run:
                        total += couts.couru * size
                    if total < best.get(near, 1e12):
                        best[near], came[near] = total, node
                        heapq.heappush(todo, (total, near))
            if end not in best:
                raise PasDeChemin("chemin")
            leg = [end]
            while leg[-1] != start:
                leg.append(came[leg[-1]])
            for a, b in zip(leg[::-1], leg[::-1][1:]):
                path.append(b)
                sol.append(self.ground(a, b))
                traits.append(voies.LETTERS[self.flags(a, b, sol[-1])])
        return Trace([self.nodes[n] for n in path], "".join(sol), "".join(traits))

    def repond(self) -> bool:
        return not self.arrete


class Bourg(FauxMoteur):
    """La campagne telle qu'elle est souvent : deux rues qui se croisent au départ, un grand axe tout autour qui les relie, et
    des chemins partout ailleurs. Sans grand axe, pas de boucle sur route."""

    def ground(self, a, b) -> str:
        line, along = (a[1], (a[0], b[0])) if a[1] == b[1] else (a[0], (a[1], b[1]))
        if line in (4, 16) and all(4 <= x <= 16 for x in along):
            return "g"
        return "r" if line == 10 else "c"
