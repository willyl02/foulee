"""Un parcours fait pour une séance : ses efforts tombent là où l'on peut courir vite (plat, sol sûr, sans carrefour), et une
séance de côtes trouve une vraie montée.

Les blocs du calendrier deviennent des mètres, d'après la VMA. L'échauffement peut s'allonger ou raccourcir d'un quart pour
que le premier effort commence au bon endroit, et la boucle se court dans le sens qui s'y prête le mieux."""
from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import accumulate

from . import geo, voies

STEP = geo.SLOPE_STEP
ZONES = {1: 62, 2: 70, 3: 82, 4: 90, 5: 100}         # % de VMA d'une zone cardio, comme appariement.estimated_minutes
FAST = 78                    # à partir de là, un bloc est un effort
EASY, JOG = 68, 55           # % de VMA d'un footing, et d'une récup trottée
USUAL_VMA = 14.0             # sans VMA ni allure : seulement pour placer les blocs
LOOSE = 0.25                 # l'échauffement s'allonge ou raccourcit d'un quart
WARM_MIN, CALM_MIN = 20, 10  # proposés quand le calendrier ne les donne pas : des champs, qu'il corrige
HILL = (3.0, 14.0, 7.0)      # une côte : au moins 3 % en moyenne, au plus 14, l'idéal autour de 7
HILLS = re.compile(r"\bc[ôo]tes?\b|\bmont[ée]es?\b", re.I)


@dataclass(frozen=True)
class Seance:
    titre: str
    avant: float                                     # l'échauffement, en mètres
    efforts: tuple[tuple[float, float], ...]         # début et fin de chacun, depuis le premier
    longueur: float                                  # du début du premier effort à la fin du dernier
    apres: float
    cote: bool = False                               # des côtes : les efforts se font sur la même montée, aller-retour
    complete: bool = True                            # le calendrier dit l'échauffement et le retour au calme
    texte: str = ""                                  # « 3 × 10 min »
    minutes: int | None = None                       # la séance entière, si le calendrier la donne

    @property
    def total(self) -> float:
        """Ce que la boucle doit faire : les montées, elles, se courent sur place."""
        return self.avant + (0 if self.cote else self.longueur) + self.apres


def speed_of(vma: float | None, pace_s: float | None) -> float:
    """La VMA en m/min ; à défaut, d'après l'allure de footing."""
    kmh = vma or (3600 / pace_s / (EASY / 100) if pace_s else USUAL_VMA)
    return kmh * 1000 / 60


def texte(blocs: Sequence[dict] | None) -> str:
    """Les efforts, en deux mots : « 3 × 10 min », « 6 × 1000 m + 4 × 200 m »."""
    out = []
    for b in blocs or []:
        pct, reps = b.get("pct_vma") or ZONES.get(b.get("zone_fc"), EASY), int(b.get("repetitions") or 1)
        if b.get("genre") in ("echauffement", "calme", "transition") or (reps == 1 and pct < FAST):
            continue
        minutes = b.get("duree_min")
        size = f"{round(b['distance_m'])} m" if b.get("distance_m") else "libre" if not minutes else \
            f"{minutes:g} min".replace(".", ",") if minutes >= 1 and round(minutes * 2) == minutes * 2 else f"{round(minutes * 60)} s"
        out.append(f"{reps} × {size}" if reps > 1 else size)
    return " + ".join(out)


def seance(titre: str, blocs: Sequence[dict] | None, vma: float | None = None, pace_s: float | None = None,
           avant_min: float | None = None, apres_min: float | None = None, minutes: int | None = None) -> Seance | None:
    """Les blocs du calendrier, en mètres ; None : pas d'effort à placer (un footing, une séance dont on ne sait rien)."""
    full = speed_of(vma, pace_s)
    size = lambda b, pct: float(b.get("distance_m") or (b.get("duree_min") or 1.5) * full * pct / 100)  # noqa: E731
    warm = calm = tail = at = end = 0.0             # tail : le footing écrit après le dernier effort
    efforts: list[tuple[float, float]] = []
    given = {"echauffement": False, "calme": False}
    for b in blocs or []:
        pct = b.get("pct_vma") or ZONES.get(b.get("zone_fc"), EASY)
        reps = max(1, min(50, int(b.get("repetitions") or 1)))
        if b.get("genre") == "transition":           # on souffle, ou on va se placer au départ : comme une récup
            jog = (b.get("duree_min") or 1.5) * full * JOG / 100
            at, warm = (at + jog, warm) if efforts else (at, warm + jog)
            continue
        if b.get("genre") in given:
            given[b["genre"]] = True
            if b["genre"] == "echauffement" and not efforts:
                warm += size(b, pct) * reps
            else:
                calm += size(b, pct) * reps
            continue
        if reps == 1 and pct < FAST:                 # du footing : avant le premier effort il échauffe, entre deux il récupère
            if efforts:
                at, tail = at + size(b, pct), tail + size(b, pct)
            else:
                warm += size(b, pct)
                given["echauffement"] = True
            continue
        tail = 0.0
        rest = (b.get("recup_min") or (1.5 if reps > 1 else 0)) * full * JOG / 100
        for _ in range(reps):
            efforts.append((at, at + size(b, pct)))
            end = at + size(b, pct)
            at = end + rest
    if not efforts:
        return None
    if not given["calme"] and tail:
        calm, given["calme"] = tail, True
    warm = warm if given["echauffement"] and avant_min is None else (WARM_MIN if avant_min is None else avant_min) * full * EASY / 100
    calm = calm if given["calme"] and apres_min is None else (CALM_MIN if apres_min is None else apres_min) * full * JOG * 1.1 / 100
    first = efforts[0][0]
    return Seance(titre, warm, tuple((round(a - first, 1), round(b - first, 1)) for a, b in efforts), end - first, calm,
                  bool(HILLS.search(titre or "")) and efforts[0][1] - first <= 1200, all(given.values()), texte(blocs), minutes)


# ------------------------------------------------------------------ le parcours, pas à pas
def _steps(trace) -> list[tuple[float, float, int]]:
    """Tous les 50 m : la pente (signée), la gêne du sol (0 à 1), et le nombre de carrefours."""
    slopes = trace.pentes or [0.0] * int(geo.length(trace.points) // STEP)
    bother, cross, run = [0.0] * len(slopes), [0] * len(slopes), 0.0
    traits = trace.traits or "A" * len(trace.sol)
    for a, b, letter, trait in zip(trace.points, trace.points[1:], trace.sol, traits):
        size, flags = geo.metres(a, b), voies.FLAGS[trait]
        rough = 0.6 * (letter == "s" or bool(flags & voies.BOUE)) + 0.3 * (letter == "g" or bool(flags & voies.BRUIT))
        first, last = int(run // STEP), int((run + size) // STEP)
        for k in range(first, min(last, len(slopes) - 1) + 1):
            part = min(run + size, (k + 1) * STEP) - max(run, k * STEP)
            bother[k] += rough * max(0.0, part) / STEP
        run += size
        if flags & voies.CARREFOUR and slopes:
            cross[min(len(slopes) - 1, int(run // STEP))] += 1
    return list(zip(slopes, bother, cross))


def _flat(steps: list, s: Seance) -> dict | None:
    """Le meilleur début pour des efforts sur du plat, dans ce sens-là."""
    cost = [0.0, *accumulate(min(1.5, max(0.0, abs(p) - 1) / 5) + soft + 0.8 * n for p, soft, n in steps)]
    low = max(0, round(s.avant * (1 - LOOSE) / STEP))
    high = min(round(s.avant * (1 + LOOSE) / STEP + 4), len(steps) - round((s.longueur + 0.4 * s.apres) / STEP))
    parts = [(round(a / STEP), max(round(a / STEP) + 1, round(b / STEP))) for a, b in s.efforts]
    count = sum(b - a for a, b in parts)
    best = None
    for start in range(low, high + 1):
        if start + parts[-1][1] >= len(cost):
            break
        note = sum(cost[start + b] - cost[start + a] for a, b in parts) / count
        note += 0.25 * abs(start * STEP - s.avant) / max(500.0, s.avant)
        if best is None or note < best[0] - 1e-9:
            best = note, start
    if best is None:
        return None
    note, start = best
    inside = [steps[k] for a, b in parts for k in range(start + a, start + b)]
    return {"note": note, "debut": start * STEP, "pente": sum(abs(p) for p, _, _ in inside) / len(inside),
            "carrefours": sum(n for _, _, n in inside), "blocs": [[start * STEP + a, start * STEP + b] for a, b in s.efforts]}


def _hill(steps: list, s: Seance) -> dict | None:
    """La meilleure montée de la longueur voulue, à portée d'échauffement, dans ce sens-là."""
    size = max(2, round(s.efforts[0][1] / STEP))
    total = [0.0, *accumulate(p for p, _, _ in steps)]
    rough = [0.0, *accumulate(soft + 0.8 * n for _, soft, n in steps)]
    low, high = round(max(300.0, 0.4 * s.avant) / STEP), len(steps) - size - round(0.3 * s.apres / STEP)
    best = None
    for start in range(low, high + 1):
        mean = (total[start + size] - total[start]) / size
        if not HILL[0] <= mean <= HILL[1]:
            continue
        holes = sum(p < 1 for p, _, _ in steps[start:start + size]) / size      # un replat casse la montée
        note = abs(mean - HILL[2]) / 6 + holes + (rough[start + size] - rough[start]) / size \
            + 0.25 * abs(start * STEP - s.avant) / max(500.0, s.avant)
        if best is None or note < best[0] - 1e-9:
            best = note, start, mean
    if best is None:
        return None
    note, start, mean = best
    return {"note": note, "debut": start * STEP, "pente": mean, "carrefours": sum(n for _, _, n in steps[start:start + size]),
            "blocs": [[start * STEP, (start + size) * STEP]], "cote": True, "montees": len(s.efforts)}


def placer(trace, s: Seance, retour: bool = True) -> dict | None:
    """Où tombent les efforts, dans le meilleur des deux sens : {"note" (0 parfait), "sens", "debut", "pente", "carrefours",
    "blocs" : [[de, à], …] en mètres} ; None : la séance n'y tient pas, ou aucune côte. ``retour`` : le tracé peut aussi se
    courir à l'envers (une boucle, mais pas un aller de A vers B)."""
    steps = _steps(trace)
    look = _hill if s.cote else _flat
    ways = {1: steps, **({-1: [(-p, soft, n) for p, soft, n in reversed(steps)]} if retour else {})}
    found = [(way, x) for way, rows in ways.items() if (x := look(rows, s))]
    if not found:
        return None
    way, best = min(found, key=lambda x: (round(x[1]["note"], 3), -x[0]))        # à égalité, on ne retourne pas la boucle
    return {**best, "sens": way, "titre": s.titre, "texte": s.texte, "minutes": s.minutes}
