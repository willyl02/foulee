"""Une séance proposée par le coach, au format de la Training API de Garmin (spécification V2).

Le pendant de ``workout_fit`` (le fichier .fit pour l'USB) : mêmes blocs, même lecture. Chaque bloc devient une
étape ; un bloc répété devient une boucle (``WorkoutRepeatStep`` : l'effort, la récup, N fois) ; les % de VMA
deviennent une fourchette d'allure (± 3 % de vitesse, en m/s) calculée avec la VMA de l'élève ; la zone de FC,
une cible de zone de FC. Le relais envoie ce dictionnaire à Garmin, qui range la séance dans le calendrier
Garmin Connect de l'élève ; la montre la récupère à sa synchro.
"""

from __future__ import annotations

from typing import Any

from . import deroule
from .workout_fit import (
    CHANGE,
    GENRE_NAMES,
    PACE_SPORTS,
    TOLERANCE,
    WorkoutError,
    boucle,
    branded,
    change_min,
    fin_de_boucle,
    intensity,
    rest_intensity,
    sides,
)

PROVIDER = "Foulée"   # workoutProvider et workoutSourceId : 20 caractères au plus
MAX_STEPS = 100       # Garmin : 100 étapes au plus par séance
NAME_MAX = 80         # le nom d'une séance : sa documentation ne donne pas de limite, les autres applis s'arrêtent là
SHORT_NAME = 50       # … et si Garmin refuse, un nom qui est toujours passé
SPORTS = {  # famille Foulée → sport de la Training API
    "course": "RUNNING", "trail": "RUNNING", "velo": "CYCLING", "natation": "LAP_SWIMMING",
    "renfo": "STRENGTH_TRAINING", "cardio": "CARDIO_TRAINING", "souplesse": "YOGA",
    "marche": "GENERIC", "rando": "GENERIC", "autre": "GENERIC",
}


def _pace(speed_ms: float) -> str:
    seconds = round(1000 / speed_ms)
    return f"{seconds // 60}:{seconds % 60:02d} /km"


def _duration(block: dict) -> tuple[str, float | None, str | None]:
    """(durationType, durationValue, durationValueType) : le temps d'abord, comme sur la montre."""
    if block.get("duree_min"):
        return "TIME", float(round(float(block["duree_min"]) * 60)), None   # secondes
    if block.get("distance_m"):
        return "DISTANCE", float(round(float(block["distance_m"]))), "METER"
    return "OPEN", None, None                                              # jusqu'au bouton « tour »


def _target(block: dict, sport: str, vma: float | None, zones: bool) -> tuple[dict, str]:
    """La cible de l'étape, et la même en clair pour la description."""
    if block.get("pct_vma") and vma and sport in PACE_SPORTS:
        speed = vma * float(block["pct_vma"]) / 100 / 3.6
        # PACE se donne en vitesse (m/s) : « low » est la limite lente, « high » la rapide
        return ({"targetType": "PACE", "targetValue": None, "targetValueLow": round(speed * (1 - TOLERANCE), 4),
                 "targetValueHigh": round(speed * (1 + TOLERANCE), 4), "targetValueType": None},
                f"{block['pct_vma']:g} % VMA · {_pace(speed)}")
    if block.get("zone_fc"):
        zone = max(1, min(5, int(block["zone_fc"])))
        target = {"targetType": "HEART_RATE", "targetValue": zone, "targetValueLow": None, "targetValueHigh": None,
                  "targetValueType": None} if zones else {}
        return target, f"zone FC {zone}"
    return {}, f"{block['pct_vma']:g} % VMA" if block.get("pct_vma") else ""


def _open_target() -> dict:
    return {"targetType": "OPEN", "targetValue": None, "targetValueLow": None, "targetValueHigh": None,
            "targetValueType": None}


def _step(order: int, intensity: str, description: str | None, block: dict, target: dict,
          exercises: bool = False) -> dict:
    kind, value, unit = _duration(block)
    step = {"type": "WorkoutStep", "stepOrder": order, "intensity": intensity,
            "description": (description or None) and description[:512],
            "durationType": kind, "durationValue": value, "durationValueType": unit,
            **(_open_target() | target)}
    # Renfo : l'exercice de la base de Garmin (la montre l'affiche), les répétitions et la charge. Si Garmin refuse
    # la séance avec, le relais la renvoie sans (exercises=False) : l'exercice reste écrit dans la description.
    if exercises and block.get("garmin"):
        category, _, name = str(block["garmin"]).partition("/")
        step.update({"exerciseCategory": category.upper(), "exerciseName": name.upper()})
        if block.get("reps") and kind == "OPEN":
            step.update({"durationType": "REPS", "durationValue": float(int(block["reps"])), "durationValueType": None})
        if block.get("charge_kg"):
            step.update({"weightValue": float(block["charge_kg"]), "weightDisplayUnit": "KILOGRAM"})
    return step


def has_exercises(workout: dict) -> bool:
    """La séance porte-t-elle des exercices de la base de Garmin (à retirer si Garmin la refuse) ?"""
    def walk(steps):
        return any(s.get("exerciseName") or walk(s.get("steps") or []) for s in steps)
    return any(walk(seg.get("steps") or []) for seg in workout.get("segments") or [])


def named(item: dict, vma: float | None, *, sobre: bool = False) -> dict[str, str | None]:
    """Le nom et le commentaire de la séance dans Garmin Connect : ce que montre son calendrier, et ce qu'on y lit en
    l'ouvrant. ``sobre`` : un nom court et la consigne seule, si Garmin a refusé mieux."""
    whole = branded(item.get("titre"), 200)
    name = branded(item.get("titre"), SHORT_NAME if sobre else NAME_MAX)
    comment = (item.get("consigne") or None) and str(item["consigne"])[:deroule.LIMIT] if sobre else \
        deroule.commentaire(item, vma, avant=whole if len(name) < len(whole) else None)
    return {"workoutName": name, "description": comment}


def build(item: dict, vma: float | None, *, zones: bool = True, exercises: bool = True, sobre: bool = False) -> dict[str, Any]:
    """La séance (``item`` : titre, sport, blocs, consigne) au format de la Training API.

    ``zones`` : cibles en zone de FC (sinon la zone n'est rappelée que dans la description de l'étape) ;
    ``exercises`` : les exercices de renfo de la base de Garmin (sinon seulement leur nom en description) ;
    ``sobre`` : voir ``named``.
    """
    family = item.get("sport") or "course"
    sport = SPORTS.get(family, "GENERIC")
    pause = rest_intensity(family).upper()
    steps: list[dict] = []
    order = 0
    loop: dict | None = None
    blocks = item.get("blocs") or []

    def efforts(into: list[dict], how: str) -> None:
        """La série du bloc en cours : une étape, ou une par côté avec le temps de changer."""
        nonlocal order
        for n, description in enumerate(descriptions):
            if n and change_min(block):
                order += 1
                into.append(_step(order, pause, CHANGE, {"duree_min": change_min(block)}, {}))
            order += 1
            into.append(_step(order, how, description, block, target, exercises))

    for index, block in enumerate(blocks):
        genre = block.get("genre") or "corps"
        reps = max(1, min(50, int(block.get("repetitions") or 1)))
        target, said = _target(block, family, vma, zones)
        name = block.get("nom") or GENRE_NAMES.get(genre, "Étape")
        # une étape, ou une par côté : « Bird dog · côté gauche · 10 par côté »
        descriptions = [" · ".join(x for x in (name, side, said, block.get("note")) if x) for side in sides(block)]
        if circuit := boucle(item, block):
            # Un bloc de renfo : une boucle qui contient ses exercices (et leurs transitions), répétée N tours ; puis la suivante
            if loop is None:
                order += 1
                loop = {"type": "WorkoutRepeatStep", "stepOrder": order, "repeatType": "REPEAT_UNTIL_STEPS_CMPLT",
                        "repeatValue": max(2, min(10, int(circuit["tours"]))), "steps": []}
                steps.append(loop)
            efforts(loop["steps"], "INTERVAL")
            last = fin_de_boucle(item, blocks, index)
            rest = float(circuit.get("repos_min") or 0) if last else float(block.get("recup_min") or 0)
            lap = not last and not rest and block.get("recup_libre")
            if rest or lap:
                order += 1
                loop["steps"].append(_step(order, pause, "Repos du tour" if last else
                                           "Transition · touche Lap" if lap else "Transition",
                                           {"duree_min": rest} if rest else {}, {}))
            if last:
                loop = None
            continue
        if reps == 1:
            efforts(steps, intensity(genre, family).upper())
            continue
        order += 1  # la boucle prend son numéro avant ses étapes, comme dans l'exemple de Garmin
        repeat = {"type": "WorkoutRepeatStep", "stepOrder": order, "repeatType": "REPEAT_UNTIL_STEPS_CMPLT",
                  "repeatValue": reps, "steps": []}
        efforts(repeat["steps"], "INTERVAL" if genre in ("corps", "libre") else intensity(genre, family).upper())
        rest = float(block.get("recup_min") or 0)
        if rest or block.get("recup_texte") or block.get("recup_libre"):
            order += 1
            repeat["steps"].append(_step(order, pause, " · ".join(x for x in ("Récup", block.get("recup_texte"),
                                                                                   "touche Lap" if not rest else None)
                                                                        if x),
                                         {"duree_min": rest} if rest else {}, {}))
        steps.append(repeat)
    if not steps:
        raise WorkoutError("Cette séance n'a aucun bloc.")
    if order > MAX_STEPS:
        raise WorkoutError(f"Cette séance compte {order} étapes : Garmin en accepte {MAX_STEPS} au plus.")
    workout = {**named(item, vma, sobre=sobre),
               "sport": sport, "workoutProvider": PROVIDER, "workoutSourceId": PROVIDER,
               "isSessionTransitionEnabled": False,
               "segments": [{"segmentOrder": 1, "sport": sport, "steps": steps}]}
    if sport == "LAP_SWIMMING":
        workout.update({"poolLength": 25.0, "poolLengthUnit": "METER"})
        workout["segments"][0].update({"poolLength": 25.0, "poolLengthUnit": "METER"})
    return workout


def has_zones(workout: dict) -> bool:
    """La séance vise-t-elle une zone de FC ? (si Garmin la refuse, on la renvoie sans)"""
    def walk(steps):
        for step in steps:
            if step.get("type") == "WorkoutRepeatStep":
                yield from walk(step["steps"])
            else:
                yield step
    return any(s.get("targetType") == "HEART_RATE" for seg in workout.get("segments", []) for s in walk(seg["steps"]))
