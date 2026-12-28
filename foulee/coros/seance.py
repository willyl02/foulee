"""Une séance de Foulée au format de COROS (l'objet « course » de ses outils), et retour.

Le pendant de ``garmin_training`` : chaque bloc devient une étape, un bloc répété une boucle, les % de VMA une fourchette
d'allure (± 3 %). Ce qui change chez COROS :

- course, vélo et trail seulement : il ne laisse pas encore une appli créer une séance de renfo ou de natation ;
- une étape de trail se mesure en distance ou en dénivelé, jamais en temps : une séance de trail au chrono part donc en course,
  et son commentaire dit de la lancer en mode Trail ;
- les zones cardio y sont six, réglées autrement que les cinq de Foulée : on envoie des battements, pas un numéro de zone ;
- vingt répétitions au plus par boucle, sans boucle dans une boucle : au-delà, il y a deux boucles ;
- une étape n'a pas de nom : le déroulé est dans le commentaire.
"""

from __future__ import annotations

from typing import Any

from .. import deroule
from ..workout_fit import PACE_SPORTS, TOLERANCE, WorkoutError, branded

RUN, BIKE, TRAIL = 1, 2, 5
SPORTS = {"course": RUN, "marche": RUN, "rando": RUN, "velo": BIKE, "trail": TRAIL}
FAMILIES = {RUN: "course", BIKE: "velo", TRAIL: "trail"}
WARMUP, WORK, REST, COOLDOWN = 1, 2, 3, 4            # sectionType
DISTANCE, TIME, CLIMB, FREE = 1, 2, 3, 4             # targetType
HEART, PACE = 1, 2                                   # intensityType
MAX_REPEATS = 20
MAX_NAME, MAX_TEXT = 100, 1000
PACE_BOUNDS, HEART_BOUNDS = (120, 1499), (30, 240)   # secondes par kilomètre, battements
KINDS = {"echauffement": WARMUP, "calme": COOLDOWN, "transition": REST}
CANCELLED = "Annulée : "


def _between(value: float, bounds: tuple[int, int]) -> int:
    return max(bounds[0], min(bounds[1], round(value)))


def _target(block: dict) -> dict:
    """La durée ou la distance de l'étape ; ni l'une ni l'autre : libre, jusqu'à la touche tour."""
    if block.get("duree_min"):
        return {"targetType": TIME, "targetValue": max(1, round(float(block["duree_min"]) * 60))}
    if block.get("distance_m"):
        return {"targetType": DISTANCE, "targetValue": max(1, round(float(block["distance_m"])))}
    return {"targetType": FREE}


def _effort(block: dict, family: str, vma: float | None, floors: list[float] | None) -> dict:
    """L'allure visée (en secondes au kilomètre), ou la zone cardio de Foulée, en battements."""
    if block.get("pct_vma") and vma and family in PACE_SPORTS:
        speed = float(vma) * float(block["pct_vma"]) / 100 / 3.6
        return {"intensityType": PACE, "intensityValueStart": _between(1000 / (speed * (1 + TOLERANCE)), PACE_BOUNDS),
                "intensityValueEnd": _between(1000 / (speed * (1 - TOLERANCE)), PACE_BOUNDS)}
    zone = int(block["zone_fc"]) if block.get("zone_fc") else 0
    if floors and len(floors) >= 5 and 1 <= zone <= 5:
        top = floors[zone] - 1 if zone < 5 else (floors[5] if len(floors) > 5 else floors[4] * 1.12)
        return {"intensityType": HEART, "intensityValueStart": _between(floors[zone - 1], HEART_BOUNDS),
                "intensityValueEnd": _between(max(top, floors[zone - 1]), HEART_BOUNDS)}
    return {}


def _rest(block: dict) -> dict | None:
    if block.get("recup_min"):
        return {"sectionType": REST, "targetType": TIME, "targetValue": max(1, round(float(block["recup_min"]) * 60))}
    return {"sectionType": REST, "targetType": FREE} if block.get("recup_texte") or block.get("recup_libre") else None


def _loops(work: dict, rest: dict | None, reps: int) -> list[dict]:
    """« 24 × 200 m » : une boucle de 20, puis une de 4."""
    members = [work] + ([rest] if rest else [])
    if reps < 2:
        return members
    return [{"intervalGroup": True, "repeats": min(MAX_REPEATS, reps - done), "sets": [dict(m) for m in members]}
            if reps - done > 1 else dict(work) for done in range(0, reps, MAX_REPEATS)]


def refused(family: str | None) -> str | None:
    """Pourquoi une séance de ce sport ne peut pas partir ; None si elle le peut."""
    if (family or "course") in SPORTS:
        return None
    what = {"renfo": "de renfo", "natation": "de natation", "cardio": "de cardio", "souplesse": "de souplesse"}.get(family or "", "de ce sport")
    return f"COROS ne laisse pas encore une application créer une séance {what} : elle reste dans Foulée."


def build(item: dict, vma: float | None, *, floors: list[float] | None = None) -> dict[str, Any]:
    """La séance (``item`` : titre, sport, blocs, consigne) pour ``createScheduledWorkout``. ``floors`` : les bas de zones
    cardio du membre, pour viser des battements."""
    family = item.get("sport") or "course"
    if why := refused(family):
        raise WorkoutError(why)
    blocks = item.get("blocs") or []
    if not blocks:
        raise WorkoutError("Cette séance n'a aucun bloc.")
    timed = any(b.get("duree_min") or b.get("recup_min") for b in blocks)
    sport = RUN if family == "trail" and timed else SPORTS[family]
    sections: list[dict] = []
    last_rests = 0.0                                 # une boucle finit par sa récup : COROS la compte, juste au-dessus de notre commentaire
    for block in blocks:
        reps = max(1, min(50, int(block.get("repetitions") or 1)))
        kind = KINDS.get(block.get("genre") or "corps", WORK)
        if reps > 1 and kind in (WARMUP, COOLDOWN):
            kind = WORK                              # dans une boucle, COROS ne connaît que l'effort et la récup
        work = {"sectionType": kind, **_target(block), **_effort(block, family, vma, floors)}
        sections += _loops(work, _rest(block) if reps > 1 else None, reps)
        if sections[-1].get("intervalGroup"):
            last_rests += float(block.get("recup_min") or 0)
    text = deroule.commentaire(item, vma, en_plus=last_rests) or "Séance envoyée par Foulée."
    if family == "trail" and sport == RUN:
        text = f"Séance de trail : sur ta montre, lance-la en mode Trail.\n{text}"
    if len(text) > MAX_TEXT:
        text = text[:MAX_TEXT - 1].rstrip() + "…"
    return {"sportType": sport, "courseName": branded(item.get("titre"), MAX_NAME), "courseDescription": text, "sections": sections}


def cancelled(course: dict, reason: str) -> dict:
    """COROS ne laisse pas une application retirer une séance : elle y reste, mais elle dit d'elle-même qu'elle ne compte plus."""
    name = str(course.get("courseName") or "Séance")
    return {**course, "courseName": (name if name.startswith(CANCELLED) else CANCELLED + name)[:MAX_NAME],
            "courseDescription": f"{reason} COROS ne laisse pas Foulée la retirer : dans l'appli COROS, ouvre-la et supprime-la."}


# ------------------------------------------------------------- le retour
def family_of(course: dict) -> str:
    return FAMILIES.get(course.get("sportType"), "course")


def _block(section: dict, vma: float | None) -> dict:
    out: dict[str, Any] = {"genre": {WARMUP: "echauffement", COOLDOWN: "calme"}.get(section.get("sectionType"), "corps")}
    value = section.get("targetValue") or 0
    if section.get("targetType") == TIME and value:
        out["duree_min"] = round(value / 60, 2)
    elif section.get("targetType") == DISTANCE and value:
        out["distance_m"] = value
    else:
        out["libre"] = True
    low, high = section.get("intensityValueStart"), section.get("intensityValueEnd")
    if section.get("intensityType") == PACE and low and high and vma:
        out["pct_vma"] = round(3600 / ((low + high) / 2) / vma * 100)
    return out


def blocks_of(course: dict, vma: float | None) -> list[dict]:
    """Les blocs de Foulée d'une séance lue dans le calendrier COROS : de quoi la dessiner étape par étape."""
    out: list[dict] = []
    for section in course.get("sections") or []:
        if not isinstance(section, dict):
            continue
        members = [s for s in section.get("sets") or [] if isinstance(s, dict)] if section.get("intervalGroup") else []
        if not members:
            if not section.get("intervalGroup"):
                out.append(_block(section, vma))
            continue
        work = [s for s in members if s.get("sectionType") != REST]
        rest = next((s for s in members if s.get("sectionType") == REST), None)
        reps = max(1, int(section.get("repeats") or 1))
        if len(work) != 1:                           # une boucle à plusieurs efforts : on la déroule, elle se lit mieux qu'à moitié
            for _ in range(min(reps, 5)):
                out += [_block(s, vma) for s in members]
            continue
        block = {**_block(work[0], vma), "repetitions": reps}
        if rest and rest.get("targetType") == TIME and rest.get("targetValue"):
            block["recup_min"] = round(rest["targetValue"] / 60, 2)
        elif rest and rest.get("targetType") == DISTANCE and rest.get("targetValue"):
            block["recup_texte"] = f"{round(rest['targetValue'])} m"
        elif rest:
            block["recup_libre"] = True
        out.append(block)
    return out
