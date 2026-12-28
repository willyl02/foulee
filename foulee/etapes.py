"""Une séance faite, étape par étape : ce qui était visé, et ce qui a été couru.

Ce qui était visé vient, du plus sûr au moins sûr : des étapes que la montre a suivies (garmin/seances.py), des blocs du coach, de
l'Atelier ou d'un texte, et à défaut des tours eux-mêmes, qui ne disent que les durées. En face, chaque tour de la montre est rangé
dans son étape. Rien quand ça ne se compare pas : une sortie libre, ou des tours faits à la main qui ne suivent pas la séance.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import date
from typing import Any

from . import workout_fit
from .garmin import seances

FOOT = ("course", "trail")
KINDS = {"warmup": "echauffement", "cooldown": "calme", "rest": "recup", "recovery": "recup"}
EASY_PCT = 75        # % de VMA : en dessous, on vise une fourchette (« entre 5:08 et 5:38 »), pas une allure
ENOUGH = 0.7         # sans l'étape écrite dans chaque tour : la part du temps qui doit suivre la séance pour qu'on compare
# Le nom que l'appli a donné à l'étape (« Allure Seuil 30 »), sauf s'il répète ce que la ligne dit déjà
PLAIN = {"echauffement", "retour au calme", "effort", "recup", "recuperation", "repos", "etape", "transition", "libre", "course",
         "run", "warm up", "warmup", "cool down", "cooldown", "recover", "recovery", "rest", "interval", "active", "work"}
FIGURES = re.compile(r"%|/\s*km|\d\s*[:']\s*\d\d|\d\s*vma\s*$", re.I)


# ------------------------------------------------------------------ ce qui était visé
def _name(step: dict) -> str | None:
    from .appariement import norm

    for part in str(step.get("_nom") or "").split(" · "):
        part = part.strip(" .:-")
        if 0 < len(part) <= 32 and norm(part) not in PLAIN and (not FIGURES.search(part) or part.lower().startswith("allure")):
            return part
    return None


def _step(step: dict) -> dict:
    kind = seances._key(step.get("stepType"), "stepTypeKey")
    amount = seances._amount(step)
    out: dict[str, Any] = {"genre": KINDS.get(kind, "corps"), "_etape": step.get("_etape")}
    if amount.get("duree_min"):
        out["duree_s"] = round(float(step["endConditionValue"]))
    elif amount.get("distance_m"):
        out["distance_m"] = amount["distance_m"]
    else:
        out["libre"] = True
    if step.get("_libre"):
        out["environ"] = True                        # arrêtée à la main : sa durée est celle qui a été faite
    if name := _name(step):
        out["nom"] = name
    if not step.get("_reelle"):
        if speeds := seances.pace_target(step):
            out["vise"] = speeds
        elif zone := seances._intensity(step, None).get("zone_fc"):
            out["zone_fc"] = zone
    return out


def groups_of(workout: dict | None) -> list[dict]:
    """[{"fois", "etapes"}] d'une séance de Garmin ; une boucle dans une boucle s'ouvre (« 2 × (10 × 30/30) » : deux fois dix)."""
    def walk(steps: list) -> list[dict]:
        out = []
        for step in sorted((s for s in steps or [] if isinstance(s, dict)), key=lambda s: s.get("stepOrder") or 0):
            inner = [s for s in step.get("workoutSteps") or [] if isinstance(s, dict)]
            if not inner:
                out.append({"fois": 1, "etapes": [_step(step)]})
            elif any(s.get("workoutSteps") for s in inner):
                for _ in range(seances._iterations(step)):
                    out += walk(inner)
            else:
                inner.sort(key=lambda s: s.get("stepOrder") or 0)
                out.append({"fois": seances._iterations(step), "etapes": [_step(s) for s in inner]})
        return out

    segments = [s for s in (workout or {}).get("workoutSegments") or [] if isinstance(s, dict)]
    return [group for s in sorted(segments, key=lambda s: s.get("segmentOrder") or 0) for group in walk(s.get("workoutSteps"))]


def groups_of_blocks(blocks: list[dict], vma: float | None) -> list[dict]:
    """La même chose pour des blocs (coach, Atelier, texte du calendrier), avec la fourchette que Foulée envoie à la montre."""
    out = []
    for block in blocks:
        genre = block.get("genre") or "corps"
        step: dict[str, Any] = {"genre": {"transition": "recup", "libre": "corps"}.get(genre, genre)}
        if block.get("duree_min"):
            step["duree_s"] = round(block["duree_min"] * 60)
        elif block.get("distance_m"):
            step["distance_m"] = block["distance_m"]
        else:
            step["libre"] = True
        if block.get("pct_vma") and vma:
            speed = vma * block["pct_vma"] / 100 / 3.6
            step["vise"] = [round(speed * (1 - workout_fit.TOLERANCE), 3), round(speed * (1 + workout_fit.TOLERANCE), 3)]
        elif block.get("zone_fc"):
            step["zone_fc"] = int(block["zone_fc"])
        if name := _name({"_nom": block.get("nom")}):
            step["nom"] = name
        turns = max(1, min(50, int(block.get("repetitions") or 1)))
        steps = [step]
        if turns > 1 and (block.get("recup_min") or block.get("recup_libre")):
            steps.append({"genre": "recup", **({"duree_s": round(block["recup_min"] * 60)} if block.get("recup_min") else {"libre": True})})
        out.append({"fois": turns, "etapes": steps})
    return out


# ------------------------------------------------------------------ ce qui a été couru
def _fits(step: dict, done: dict, lap: dict) -> bool:
    """Ce tour peut-il continuer (ou commencer) cette étape ? ``done`` : ce qu'elle a déjà reçu."""
    if KINDS.get(lap.get("intensity"), "corps") != step["genre"]:
        return False
    if step.get("libre"):
        return not done["tours"] or done["coupe"]
    key, slack = ("duree_s", 3) if "duree_s" in step else ("distance_m", 15)
    lap_size, target = lap[{"duree_s": "duration_s", "distance_m": "distance_m"}[key]] or 0, step[key]
    return not _full(step, done) and done[key] + lap_size <= target * 1.03 + slack


def _full(step: dict, done: dict) -> bool:
    if step.get("libre"):
        return bool(done["tours"]) and not done["coupe"]
    return done["duree_s"] >= step["duree_s"] - 1.5 if "duree_s" in step else done["distance_m"] >= step["distance_m"] * 0.995 - 1


def _place(runs: list[dict], laps: list[dict], tours: list) -> list[int | None]:
    """L'étape (sa place dans ``runs``, la séance déroulée) de chaque tour ; None : hors de la séance."""
    known = any(t is not None for t in tours)
    empty = lambda: {"tours": 0, "duree_s": 0.0, "distance_m": 0.0, "coupe": False}  # noqa: E731
    at, done, out = -1, empty(), []
    for i, lap in enumerate(laps):
        if known:                                     # la montre a écrit l'étape de chaque tour
            tour = tours[i] if i < len(tours) else None
            fits = lambda k, so_far: runs[k].get("_etape") == tour and not _full(runs[k], so_far)  # noqa: B023, E731
            where = None if tour is None else next((k for k in range(max(at, 0), len(runs)) if fits(k, done if k == at else empty())), None)
            if where is None and tour is not None and at >= 0 and runs[at].get("_etape") == tour:
                where = at                            # la dernière étape a duré plus que prévu
        else:
            where = next((k for k in range(max(at, 0), len(runs)) if _fits(runs[k], done if k == at else empty(), lap)), None)
        out.append(where)
        if where is None:
            continue
        if where != at:
            at, done = where, empty()
        done["tours"] += 1
        done["duree_s"] += lap["duration_s"] or 0
        done["distance_m"] += lap["distance_m"] or 0
        done["coupe"] = seances.auto_lap(lap)
    return out


def _done(laps: list[dict]) -> dict:
    seconds, meters = (sum(lap[key] or 0 for lap in laps) for key in ("duration_s", "distance_m"))
    beats = [(lap["avg_hr"], lap["duration_s"] or 0) for lap in laps if lap["avg_hr"]]
    weight = sum(s for _, s in beats)
    return {"duree_s": round(seconds), "distance_m": round(meters), "vitesse": round(meters / seconds, 3) if meters and seconds else None,
            "fc": round(sum(hr * s for hr, s in beats) / weight) if weight else None}


def _held(speed: float | None, target: list[float] | None) -> bool | None:
    """Dans la fourchette, à la seconde près : ce que la montre aurait dit."""
    if not speed or not target:
        return None
    return round(1000 / target[1]) <= round(1000 / speed) <= round(1000 / target[0])


def compare(groups: list[dict], laps: list[dict], tours: list, vma: float | None = None) -> dict | None:
    """{"groupes": la séance avec, à chaque étape, ce qui a été couru ; "visees": la fourchette visée à chaque tour}."""
    runs = [step for group in groups for _ in range(group["fois"]) for step in group["etapes"]]
    if not runs or not laps:
        return None
    places = _place(runs, laps, tours)
    if not any(t is not None for t in tours):
        total = sum(lap["duration_s"] or 0 for lap in laps)
        followed = sum(lap["duration_s"] or 0 for lap, place in zip(laps, places) if place is not None)
        efforts = {id(step) for step in runs if step["genre"] == "corps"}
        if followed < ENOUGH * total or efforts - {id(runs[p]) for p in places if p is not None}:
            return None
    mine: dict[int, list[dict]] = {}
    for lap, place in zip(laps, places):
        if place is not None:
            mine.setdefault(place, []).append(lap)
    results: dict[int, list[dict]] = {}
    for place in sorted(mine):
        fact = _done(mine[place])
        results.setdefault(id(runs[place]), []).append({**fact, "tenu": _held(fact["vitesse"], runs[place].get("vise"))})
    out = []
    for group in groups:
        steps = []
        for step in group["etapes"]:
            view = {k: v for k, v in step.items() if not k.startswith("_")}
            if target := step.get("vise"):
                middle = 2 / (1 / target[0] + 1 / target[1])
                view["fourchette"] = step["genre"] != "corps" or bool(vma and middle * 3.6 < vma * EASY_PCT / 100)
            steps.append({**view, "faits": results.get(id(step), [])})
        out.append({"fois": group["fois"], "etapes": steps})
    return {"groupes": out, "visees": [runs[p].get("vise") if p is not None else None for p in places]}


def of(conn: sqlite3.Connection, activity: Any, planned: dict | None, vma: float | None) -> dict | None:
    """Le prévu face au fait d'une séance, étape par étape ; ``planned`` : la séance du calendrier à laquelle elle répond."""
    if activity["sport"] not in FOOT:
        return None
    laps = [dict(r) for r in conn.execute("SELECT duration_s, distance_m, avg_hr, intensity FROM laps WHERE activity_id = ? ORDER BY idx",
                                          (activity["id"],))]
    followed = seances.followed(conn, [activity["id"]]).get(activity["id"]) or {}
    source, tours = followed.get("_source"), followed.get("_tours") or []
    if source == "fit" and (found := compare(groups_of(followed), laps, tours, vma)):
        return {**found, "source": "montre"}
    # le contenu écrit d'avance (coach, Atelier, texte) ; pas celui que le calendrier a lui-même relu dans la séance faite
    written = planned if planned and not planned.get("esquisse_approchee") and not planned.get("suivie") else {}
    if written.get("blocs") and (found := compare(groups_of_blocks(written["blocs"], vma), laps, [], vma)):
        return {**found, "source": "seance"}
    if source == "tours" and (found := compare(groups_of(followed), laps, tours, vma)):
        # tant que le fichier complet n'a pas été demandé à Garmin, il manque peut-être des allures visées : l'interface le dit
        return {**found, "source": "tours", "incomplet": not followed.get("_original")}
    return None


def of_activity(conn: sqlite3.Connection, activity: Any, vma: float | None) -> dict | None:
    """La même chose sans connaître la séance prévue (la page d'une séance) : elle est cherchée dans le calendrier de ce jour."""
    if activity["sport"] not in FOOT or activity["source"] not in ("garmin", "coros"):
        return None
    from . import calendrier

    day = date.fromisoformat(activity["date"])
    planned = [p for p in calendrier.plan(conn, day, day) if p.get("seance_id") == activity["id"]]
    return of(conn, activity, planned[0] if len(planned) == 1 else None, vma)
