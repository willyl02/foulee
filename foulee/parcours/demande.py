"""Ce que le coureur demande : d'où il part, dans quelle zone, quelle distance, et ses envies. Contrôlé avant toute recherche."""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from . import geo
from .moteur import AVOID_M, ParcoursError

DISTANCES = (1_000, 60_000)
AMBIANCES = ("calme", "foret", "sans_bois", "eau")
CHEMINS = ("roulants", "tous", "sentiers")
USUAL, BALANCED, NEW = 1, 3, 5                       # la nouveauté : mes classiques, équilibré, que du neuf
PENTES = (3, 20)                                     # la pente maximale se choisit de 3 à 20 %
RAYONS = (1_000, 15_000)


class DemandeImpossible(ParcoursError):
    """La demande ne peut pas aboutir telle quelle : la phrase dit quoi changer."""


@dataclass
class Demande:
    depart: Sequence[float]
    zone: Sequence[Sequence[float]]
    distance_m: float
    arrivee: Sequence[float] | None = None           # None : une boucle
    part_chemin: float = 0.5
    cran_dplus: int = 3                              # 1 le plus plat … 5 le plus vallonné de la zone
    dplus_m: float | None = None                     # un D+ précis passe avant le cran
    passages: Sequence[Sequence[float]] = ()
    direction: float | None = None                   # degrés : 0 nord, 90 est…
    eviter_grands_axes: bool = True
    accepter_doubles: bool = False
    interdits: Sequence[Sequence[Sequence[float]]] = ()
    evites: Sequence[Sequence[float]] = ()
    nuit: bool = False                               # les rues éclairées d'abord : la part de chemin ne compte plus
    pluie: bool = False                              # la part de chemin se cherche sur du stabilisé
    ambiance: Sequence[str] = ()                     # AMBIANCES
    nouveaute: int = BALANCED                        # 1 mes classiques … 5 que du neuf
    chemins: str = "tous"                            # CHEMINS
    pente_max: float | None = None                   # en %, sur 150 m
    rayon_m: float | None = None                     # jamais plus loin du départ, à vol d'oiseau
    allure_s: float | None = None                    # en mode « Temps » : l'allure à plat, en secondes au km…
    courbe: Sequence[tuple[float, float]] | None = None   # … et ce que la pente y change (allure.py) ; distance_m est alors à plat
    seance: object | None = None                     # les blocs à placer (calage.Seance)
    decouvrir: bool = False                          # « un parcours qui en découvre » : le jamais couru passe avant tout (explorer.py)
    vignes: frozenset[int] = frozenset()             # les cases de vigne et de verger, que la carte du moteur prend pour des bois

    def check(self) -> None:
        if len(self.zone) < 3:
            raise DemandeImpossible("Dessine d'abord ta zone : il lui faut au moins trois coins.")
        if not DISTANCES[0] <= self.distance_m <= DISTANCES[1]:
            raise DemandeImpossible("Choisis une distance entre 1 et 60 km.")
        for point, text in [(self.depart, "Ton départ est en dehors de la zone : déplace-le, ou agrandis la zone."),
                            (self.arrivee, "Ton arrivée est en dehors de la zone : déplace-la, ou agrandis la zone."),
                            *((p, "Un lieu où passer est en dehors de la zone : enlève-le, ou agrandis la zone.")
                              for p in self.passages)]:
            if point is None:
                continue
            if not geo.inside(point, self.zone):
                raise DemandeImpossible(text)
            if any(geo.inside(point, area) for area in self.interdits):
                raise DemandeImpossible("Ton départ, ton arrivée ou un lieu où passer est dans un secteur à éviter.")
            if any(geo.metres(point, e) < 2 * AVOID_M for e in self.evites):
                raise DemandeImpossible("Ton départ, ton arrivée ou un lieu où passer touche un endroit où tu ne veux plus "
                                        "passer : enlève-le de la liste, ou déplace-toi un peu.")
            if self.rayon_m and geo.metres(point, self.depart) > self.rayon_m:
                raise DemandeImpossible(f"Un point demandé est à plus de {self.rayon_m / 1000:g} km du départ : ".replace(".", ",")
                                        + "élargis « Rester près », ou enlève-le.")
        if "foret" in self.ambiance and ("sans_bois" in self.ambiance or self.nuit):
            other = "Sans les bois" if "sans_bois" in self.ambiance else "De nuit"
            raise DemandeImpossible(f"« En forêt » et « {other} » ne vont pas ensemble : choisis.")

    @property
    def minutes(self) -> float | None:
        """Le temps demandé ; None : c'est une distance qu'il a demandée."""
        return self.distance_m / 1000 * self.allure_s / 60 if self.courbe and self.allure_s else None

    @property
    def sol_libre(self) -> bool:
        """La part de chemin ne compte pas : la nuit, on suit les lampadaires ; pour découvrir, les voies qui restent."""
        return self.nuit or self.decouvrir

    @property
    def fluide(self) -> float:
        """À quel point un parcours qui tourne sans arrêt déplaît : sur route on déroule (1), en trail les détours font partie
        du jeu (0)."""
        return 0.0 if self.decouvrir else 1.0 if self.nuit else 1 - self.part_chemin

    @property
    def bouts(self) -> list:
        return [self.depart] if self.arrivee is None else [self.depart, self.arrivee]

    @property
    def cercle(self) -> tuple | None:
        return (tuple(self.depart), self.rayon_m) if self.rayon_m else None

    def permis(self, point: Sequence[float]) -> bool:
        """Ce point est-il là où l'on veut bien aller ?"""
        return (geo.inside(point, self.zone) and not any(geo.inside(point, area) for area in self.interdits)
                and not (self.rayon_m and geo.metres(point, self.depart) > self.rayon_m))
