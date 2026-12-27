"""Juger des boucles : leur note face à la demande, celles qui la tiennent, et ce que la zone ne permet pas.

Une demande se découpe en envies ; chacune mesure un écart, de 0 (parfait) à 1. L'écart fait la note, écarte ce qui est loin
quand il y a mieux, et donne la phrase quand même le meilleur en est loin : jamais une exigence baissée sans le dire."""
from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from .demande import NEW, USUAL, Demande
from .moteur import Trace

SIX = 6
TURN = 0.4                   # un demi-tour : accepté quand il le faut, jamais recherché
CORNERS, CORNER = 1.0, 0.3   # sur route, chaque virage par kilomètre au-delà du premier se paie
KNOT = 0.15                  # une boucle qui se recoupe (un « 8 », une anse au bout) : moins belle qu'une boucle simple
DOUBLE = 0.15                # au-delà, on repasse trop au même endroit
DOUBLE_OK = 0.6              # … quand le coureur accepte les passages en double
OFF_SHARE = 0.10             # la part de chemin s'écarte plus que ça de la demande : on le dit
SOL = 0.15                   # une boucle tient la demande : sa part de chemin est à 15 points près…
SOME, NONE = 0.2, 0.04       # … mais en dessous de 20 % demandés, de moins en moins, jusqu'à 4 points quand on n'en veut pas ;
AXES = 0.10                  # … elle ne fait que croiser les grands axes, ou en sortir (« éviter les grands axes »)…
RELIEF = 0.35                # … et son relief est au bon endroit, de la plus plate trouvée (0) à la plus vallonnée (1)
SLOPE = 10.0                 # moins de 10 m de D+ par km entre ces deux-là : le relief ne départage presque plus
FEW = 3                      # moins de trois propositions : on dit ce qui en donnerait d'autres
SHORE = 0.4                  # au bord de l'eau : 40 % du parcours suffisent, on n'en trouve guère plus
STEEP_OK = 1.0               # la pente se lit à un point près
BLOCKS_OK, NO_ROOM = 0.35, 2.0   # des blocs bien placés ; et la note d'une boucle où la séance ne tient pas


@dataclass
class Proposition:
    trace: Trace
    mesures: dict
    fraicheur: float | None = None
    note: float = 0.0
    calage: dict | None = None                       # où tombent les efforts de la séance (calage.placer)


@dataclass(frozen=True)
class Envie:
    """``ecart(mesures)`` : 0 parfait, 1 tout faux. ``poids`` dans la note. Une boucle est écartée au-delà de ``fin``, ou du
    meilleur trouvé plus ``marge``. Au-delà de ``dire``, même pour la meilleure, ``phrase(mesures)`` le dit."""
    cle: str
    ecart: Callable[[dict], float]
    poids: float
    fin: float
    marge: float
    dire: float = 1.1
    phrase: Callable[[dict], str] | None = None
    balise: str | None = None                        # la donnée de brouter.de dont elle dépend


def _pct(share: float) -> str:
    return f"{round(share * 100)} %"


def envies(d: Demande) -> list[Envie]:
    """Ce que le coureur a coché, au-delà de la distance, du sol et du relief."""
    share = lambda name: (lambda m: m.get(name) or 0.0)  # noqa: E731
    out = []
    if d.nuit:
        out.append(Envie("nuit", lambda m: 1 - (m.get("eclaire") or 0) + 0.5 * (m.get("bois") or 0), 5, 0.15, 0.18, 0.4, lambda m:
                         f"De nuit, le mieux éclairé l'est sur {_pct(m.get('eclaire') or 0)} du parcours : prends ta frontale."))
    if d.pluie:
        out.append(Envie("pluie", share("boue"), 5, 0.05, 0.05, 0.12, lambda m:
                         f"Au mieux, {_pct(m.get('boue') or 0)} du parcours risquent d'être boueux."))
    if "calme" in d.ambiance:
        out.append(Envie("calme", share("bruit"), 3, 0.08, 0.08, 0.3, lambda m:
                         f"Au mieux, {_pct(m.get('bruit') or 0)} du parcours longent une route passante."))
    if "foret" in d.ambiance:
        out.append(Envie("foret", lambda m: 1 - (m.get("bois") or 0), 2.5, 0.35, 0.15, 0.7, lambda m:
                         f"Il y a peu de forêt dans cette zone : {_pct(m.get('bois') or 0)} du parcours au mieux.", "forest"))
    if "sans_bois" in d.ambiance:
        out.append(Envie("sans_bois", share("bois"), 6, 0.02, 0.05, 0.1, lambda m:
                         f"Au mieux, {_pct(m.get('bois') or 0)} du parcours passent encore dans les bois.", "forest"))
    if "eau" in d.ambiance:
        out.append(Envie("eau", lambda m: max(0.0, 1 - (m.get("eau") or 0) / SHORE), 2.5, 0.3, 0.2, 0.75, lambda m:
                         f"Il y a peu d'eau à longer dans cette zone : {_pct(m.get('eau') or 0)} du parcours au mieux.", "river"))
    if d.chemins == "roulants":
        out.append(Envie("roulants", share("sentier"), 3, 0.05, 0.05, 0.15, lambda m:
                         f"Au mieux, {_pct(m.get('sentier') or 0)} du parcours restent des sentiers."))
    elif d.chemins == "sentiers" and d.part_chemin > 0 and not d.nuit:
        off = lambda m: max(0.0, 1 - (m.get("sentier") or 0) / max(0.1, d.part_chemin))  # noqa: E731
        out.append(Envie("sentiers", off, 2.5, 0.4, 0.2, 0.6, lambda m:
                         f"Il y a peu de sentiers dans cette zone : {_pct(m.get('sentier') or 0)} du parcours au mieux."))
    return out


def _stable(m: dict, d: Demande) -> float:
    """La part de chemin qui compte : après la pluie, seulement celle qui n'est pas boueuse."""
    return m["chemin"] - (m.get("boue") or 0.0) if d.pluie else m["chemin"]


def off_share(share: float, unknown: float, d: Demande) -> float:
    """De combien une part de chemin s'écarte de la demande. Un sol que la carte ne connaît pas est compté du mauvais côté. Près
    d'un bout du curseur, l'autre côté ne gêne pas : « 10 % » veut dire 10 % au plus, « 80 % » au moins."""
    if d.sol_libre:
        return 0.0
    less, more = d.part_chemin - share, share + unknown - d.part_chemin
    return max(0.0, 0.0 if d.part_chemin <= SOME else less, 0.0 if d.part_chemin >= 1 - SOME else more)


def ground_gap(m: dict, d: Demande) -> float:
    return off_share(_stable(m, d), m["inconnu"], d)


def extra_trail(m: dict, d: Demande) -> float:
    """Le chemin en trop, sol inconnu compris."""
    return 0.0 if d.sol_libre else max(0.0, _stable(m, d) + m["inconnu"] - d.part_chemin)


def trail_room(part: float) -> tuple[float, float]:
    """Le chemin en trop qu'on tolère, et ce qu'on tolère de plus que la meilleure. « 0 % », ce n'est pas « un peu » : plus le
    curseur s'en approche, moins un bout de sentier passe."""
    loose = min(1.0, part / SOME)
    return NONE + (SOL - NONE) * loose, 0.02 + 0.08 * loose


def main_road(m: dict) -> float:
    """La part de grand axe qu'on évite : hors des bourgs. Dans un bourg, c'est la grand-rue, avec ses trottoirs."""
    return m.get("axe_dehors", m["grand_axe"])


def zigzag_gap(m: dict, d: Demande) -> float:
    """Ce qu'un parcours a de trop en changements de direction, par kilomètre."""
    return d.fluide * max(0.0, m.get("virages", 0) / m["distance_m"] * 1000 - CORNERS)


def climb_gap(good: list[Proposition], d: Demande) -> Callable[[Proposition], float]:
    """L'écart au relief demandé. En mètres, il se mesure ; sur le curseur, il se compare aux boucles trouvées, et dans un
    seul sens : pour qui veut du plat, plus plat n'est jamais un défaut."""
    slope = lambda p: (p.mesures["dplus"] or 0) / p.mesures["distance_m"] * 1000  # noqa: E731
    low = min(map(slope, good), default=0.0)
    span = max(SLOPE, max(map(slope, good), default=0.0) - low)

    def gap(p: Proposition) -> float:
        if d.dplus_m is not None:
            return abs((p.mesures["dplus"] or 0) - d.dplus_m) / max(50.0, d.dplus_m)
        place = (slope(p) - low) / span              # 0 : la plus plate trouvée ; 1 : la plus vallonnée
        return max(0.0, {1: place, 2: place - 0.25, 4: 0.75 - place, 5: 1 - place}.get(d.cran_dplus, 0.0))
    return gap


def steep_gap(p: Proposition, d: Demande) -> float:
    """De combien de points la pente la plus raide dépasse celle qu'il accepte."""
    return max(0.0, (p.mesures.get("pente_max") or 0.0) - d.pente_max) if d.pente_max else 0.0


def block_gap(p: Proposition, d: Demande) -> float:
    """À quel point les efforts de la séance tombent mal ; 0 : du plat, sans carrefour (ou une belle côte)."""
    return (min(NO_ROOM, p.calage["note"]) if p.calage else NO_ROOM) if d.seance else 0.0


def newness(fresh: float | None, level: int) -> float:
    """Au milieu, la fraîcheur ne fait que départager. Vers un bout ou l'autre, elle pèse autant que le reste."""
    if fresh is None:
        return 0.0
    return {USUAL: 2.5 * fresh, 2: 1.0 * fresh, 4: 1.6 * (1 - fresh), NEW: 3.5 * (1 - fresh)}.get(level, 0.6 * (1 - fresh))


def draft_note(d: Demande) -> Callable[[float, float, float], float]:
    """La note d'une boucle dont on ne sait encore que l'essentiel (croisement.py), avec les mêmes poids que ``score``."""
    def note(share: float, double: float, corners: float) -> float:
        return 4 * max(0.0, off_share(share, 0.0, d) - 0.03) + 3 * double + CORNER * d.fluide * max(0.0, corners - CORNERS)
    return note


def score(good: list[Proposition], d: Demande) -> None:
    """La note : 0 est parfait. Ce que le coureur a demandé pèse le plus lourd ; la fraîcheur départage."""
    climb, wishes = climb_gap(good, d), envies(d)
    for p in good:
        m = p.mesures
        p.note = (4 * max(0.0, ground_gap(m, d) - 0.03) + 1.5 * climb(p) + 3 * m["double"] + TURN * m["demi_tours"]
                  + CORNER * zigzag_gap(m, d) + KNOT * m.get("croisements", 0)
                  + (4 * main_road(m) if d.eviter_grands_axes else 0) + 0.25 * min(12.0, steep_gap(p, d))
                  + sum(w.poids * w.ecart(m) for w in wishes) + newness(p.fraicheur, d.nouveaute) + 3 * block_gap(p, d))


def fideles(good: list[Proposition], d: Demande) -> list[Proposition]:
    """Les boucles qui tiennent la demande ou, si la zone ne le permet pas, celles qui s'en approchent le plus. Une boucle à
    moitié dans les bois n'a rien à faire dans une demande de route quand il y en a une à 10 %."""
    gaps = [(lambda p: main_road(p.mesures) if d.eviter_grands_axes else 0.0, AXES, 0.05),
            # après la pluie, moins de chemin vaut mieux que de la boue : on est moins strict sur la part
            (lambda p: ground_gap(p.mesures, d), *((2 * SOL, 0.20) if d.pluie else (SOL, 0.10))),
            (lambda p: extra_trail(p.mesures, d), *trail_room(d.part_chemin)), (climb_gap(good, d), RELIEF, 0.20),
            (lambda p: steep_gap(p, d), STEEP_OK, 1.0), (lambda p: block_gap(p, d), BLOCKS_OK, 0.25)]
    gaps += [(lambda p, w=w: w.ecart(p.mesures), w.fin, w.marge) for w in envies(d)]
    if d.nouveaute in (USUAL, NEW) and all(p.fraicheur is not None for p in good):
        gaps.append((lambda p: p.fraicheur if d.nouveaute == USUAL else 1 - p.fraicheur, 0.3, 0.2))
    for gap, fine, more in gaps:
        limit = max(fine, min(map(gap, good), default=0.0) + more)
        good = [p for p in good if gap(p) <= limit]
    return good


# ------------------------------------------------------------------ ce que la zone ne permet pas
def km(metres: float) -> str:
    return f"{metres / 1000:.1f}".replace(".", ",").removesuffix(",0") + " km"


def _levers(d: Demande, near: list[Trace], gap: float) -> list[dict]:
    """Ce qui rapprocherait nettement de la part de chemin demandée, d'après les boucles trouvées : accepter les grands axes,
    ou de repasser au même endroit. Chacun avec la part de chemin qu'il donne."""
    def best(axes: bool, double: bool) -> float | None:
        shares = [_stable(t.mesures(), d) for t in near if (axes or main_road(t.mesures()) <= AXES)
                  and t.mesures()["double"] <= (DOUBLE_OK if double else DOUBLE)]
        return min(shares, key=lambda x: abs(x - d.part_chemin), default=None)

    out = []
    for quoi, open_, share in (("grands_axes", d.eviter_grands_axes, best(True, d.accepter_doubles)),
                               ("doubles", not d.accepter_doubles, best(not d.eviter_grands_axes, True))):
        if open_ and share is not None and abs(share - d.part_chemin) < gap - 0.08:
            out.append({"quoi": quoi, "valeur": round(share, 2)})
    return out


def _others(d: Demande, near: list[Trace]) -> list[dict]:
    """Quand il y a peu de propositions : ce qui en écarte d'autres, dont le sol convient."""
    fine = [t.mesures() for t in near if ground_gap(t.mesures(), d) <= SOL]
    out = []
    if d.eviter_grands_axes and any(main_road(m) > AXES and m["double"] <= DOUBLE for m in fine):
        out.append({"quoi": "grands_axes"})
    if not d.accepter_doubles and any(DOUBLE < m["double"] <= DOUBLE_OK and main_road(m) <= AXES for m in fine):
        out.append({"quoi": "doubles"})
    if share := _a_little(d, [m for m in fine if m["double"] <= (DOUBLE_OK if d.accepter_doubles else DOUBLE)
                              and (not d.eviter_grands_axes or main_road(m) <= AXES)]):
        out.append({"quoi": "chemin", "valeur": share})
    return out


def _a_little(d: Demande, fine: list[dict]) -> float | None:
    """Il ne voulait pas de chemin, ou presque pas, et on l'a pris au mot : la part qui ouvrirait d'autres boucles ; None : aucune."""
    if d.sol_libre or d.part_chemin >= SOME:
        return None
    more = sorted(extra for m in fine if (extra := extra_trail(m, d)) > trail_room(d.part_chemin)[0])
    if not more:
        return None
    goal = d.part_chemin + more[min(FEW, len(more)) - 1]     # de quoi en montrer trois de plus, pas une
    return next((x for x in (0.05, 0.1, 0.15, 0.2) if x > d.part_chemin and x + trail_room(x)[0] >= goal), None)


LEVERS = {"grands_axes": "les grands axes", "doubles": "de repasser au même endroit", "chemin": "{} % de chemin"}
UNKNOWN = {"forest": "où est la forêt", "river": "où est l'eau"}


def _accepting(levers: list[dict]) -> str:
    """« En acceptant les grands axes, de repasser au même endroit ou 5 % de chemin »"""
    names = [LEVERS[x["quoi"]].format(round((x.get("valeur") or 0) * 100)) for x in levers]
    return "En acceptant " + " ou ".join([", ".join(names[:-1]), names[-1]] if len(names) > 1 else names)


def _wishes(d: Demande, shown: list[Proposition], known: set[str] | None) -> str:
    """Les envies que même la meilleure boucle montrée tient mal ; et celles dont la carte du serveur ne sait rien."""
    said = []
    if d.seance:
        best = min(shown, key=lambda p: block_gap(p, d))
        if best.calage is None:
            said.append("Je n'ai pas trouvé de vraie côte à portée d'échauffement." if d.seance.cote
                        else "Tes blocs ne tiennent pas dans une boucle de cette longueur.")
        elif not d.seance.cote and block_gap(best, d) > 2 * BLOCKS_OK:
            cross = best.calage["carrefours"]
            said.append(f"Au mieux, tes blocs rapides tombent sur {best.calage['pente']:.0f} % de pente"
                        + (f" et {cross} carrefour{'s' if cross > 1 else ''}." if cross else "."))
    for w in envies(d):
        if known is not None and w.balise and w.balise not in known:
            said.append(f"La carte du serveur ne dit pas {UNKNOWN[w.balise]} : cette envie ne change rien ici.")
            continue
        best = min(shown, key=lambda p: w.ecart(p.mesures))
        if w.phrase and w.ecart(best.mesures) > w.dire:
            said.append(w.phrase(best.mesures))
    return " ".join(dict.fromkeys(said))


def lasting(minutes: float) -> str:
    whole = round(minutes)
    return f"{whole // 60} h {whole % 60:02d}" if whole >= 60 else f"{whole} min"


def verdict(d: Demande, traces: list[Trace], near: list[Trace], fair: list[Proposition], chosen: list[Proposition],
            again: bool = False, known: set[str] | None = None, size: Callable[[Trace], float] | None = None) -> dict | None:
    """Ce que la zone ne permet pas, avec le mieux trouvé et ce qui le permettrait : jamais une exigence baissée sans le
    dire. ``fair`` : toutes les boucles fidèles, déjà montrées ou non ; ``again`` : c'est un « Encore » ; ``known`` : les
    balises calculées que la carte du serveur connaît (None : on ne sait pas)."""
    kind = "boucle" if d.arrivee is None else "parcours"
    size = size or (lambda t: t.mesures()["distance_m"])
    # en mode « Temps », on parle en temps : une distance à plat ne dirait rien
    told = (lambda metres: lasting(metres / 1000 * d.allure_s / 60)) if d.minutes else km
    wanted = told(d.distance_m)
    where = f"à {d.rayon_m / 1000:g} km au plus de ton départ".replace(".", ",") if d.rayon_m else "dans cette zone"
    if not near:
        if not traces:
            return {"quoi": "rien", "valeur": None,
                    "texte": f"Je ne trouve aucun {kind} ici sans sortir de la zone : agrandis-la, ou déplace le départ."
                    if kind == "parcours" else "Je ne trouve aucune boucle ici sans sortir de la zone : agrandis-la, ou "
                                               "déplace le départ."}
        best = min(map(size, traces), key=lambda x: abs(x - d.distance_m))
        word = "Le plus long" if best < d.distance_m else "Le plus court"
        if kind == "boucle":
            word = "La plus longue" if best < d.distance_m else "La plus courte"
        return {"quoi": "temps" if d.minutes else "distance",
                "valeur": round(best / 1000 * d.allure_s / 60) if d.minutes else round(best),
                "texte": f"{where[0].upper()}{where[1:]}, je ne trouve pas de {kind} de {wanted}. {word} que je trouve : "
                         f"{told(best)}."}
    if not chosen:
        other = ("d'autre boucle de " if kind == "boucle" else "d'autre parcours de ") if again else ""
        return {"quoi": "doubles", "valeur": None,
                "texte": f"Je ne trouve pas {other}{wanted} sans repasser au même endroit : accepte les passages en "
                         "double, ou agrandis la zone."}
    said = _wishes(d, chosen, known)
    share = min((_stable(p.mesures, d) for p in fair), key=lambda x: abs(x - d.part_chemin))
    gap = 0.0 if d.sol_libre else abs(share - d.part_chemin)
    levers = _levers(d, near, gap) if gap else []
    if gap > (min(OFF_SHARE, trail_room(d.part_chemin)[0]) if share > d.part_chemin else OFF_SHARE):
        few, best = ("seulement ", "Le moins") if share > d.part_chemin else ("", "Le mieux")
        ground = "chemin sans boue" if d.pluie and share <= d.part_chemin else "chemin"
        asked = f"avec {few}{round(d.part_chemin * 100)} % de {ground}" if d.part_chemin >= 0.005 else "sans chemin"
        return {"quoi": "chemin", "valeur": round(share, 2), "leviers": levers,
                "texte": f"Dans cette zone, je ne trouve pas {wanted} {asked}. {best} : {round(share * 100)} %."
                         + "".join(f" {_accepting([x])} : {round(x['valeur'] * 100)} %." for x in levers)}
    if d.dplus_m is not None:
        up = min((p.mesures["dplus"] or 0 for p in fair), key=lambda x: abs(x - d.dplus_m))
        if abs(up - d.dplus_m) > max(20.0, 0.25 * d.dplus_m):
            return {"quoi": "dplus", "valeur": round(up),
                    "texte": f"Dans cette zone, je ne trouve pas {wanted} avec {round(d.dplus_m)} m de D+. "
                             f"Le mieux : {round(up)} m."}
    if d.pente_max and min(steep_gap(p, d) for p in fair) > STEEP_OK:
        best = round(min(p.mesures["pente_max"] for p in fair))
        return {"quoi": "pente", "valeur": best,
                "texte": f"Dans cette zone, je ne trouve pas {wanted} sans pente à plus de {round(d.pente_max)} %. "
                         f"La moins raide monte à {best} %."}
    if said:
        more = _others(d, near) if len(chosen) < FEW and not again else []
        return {"quoi": "envie", "valeur": None, "leviers": more,
                "texte": said + (f" {_accepting(more)}, il y a d'autres parcours." if more else "")}
    if len(chosen) < FEW and not again:
        others = _others(d, near)
        found = (("Je ne trouve qu'une boucle qui tient" if kind == "boucle" else "Je ne trouve qu'un parcours qui tient")
                 if len(chosen) == 1 else f"Je ne trouve que {len(chosen)} {'boucles' if kind == 'boucle' else 'parcours'} "
                                          "qui tiennent")
        return {"quoi": "peu", "valeur": None, "leviers": others,
                "texte": f"{found} ta demande dans cette zone. "
                         + (f"{_accepting(others)}, il y en a d'autres." if others else
                            "Agrandis-la, ou change un peu la demande, pour en voir d'autres.")}
    return None
