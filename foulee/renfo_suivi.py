"""Le suivi du renfo dans l'Atelier : ce que j'ai fait de chaque exercice (charges, répétitions) et le conseil de
progression qui en découle ; et la récupération de mes muscles (renfo et course des 72 dernières heures), avec
l'alerte avant une séance clé de mon calendrier.

Progression : la « double progression » des préparateurs physiques. Avec une charge, on monte les répétitions dans
la fourchette (« 8 à 12 ») ; arrivé en haut à toutes les séries, on ajoute un cran de charge et on repart du bas.
Au poids du corps, on ajoute des répétitions, puis on passe à une variante plus dure. En secondes, on allonge.

Récupération : chaque série laisse une fatigue sur ses muscles (1 sur un muscle principal, ½ sur un secondaire)
, selon ses répétitions et sa charge (renfo.effort), qui s'efface en 72 heures ; la course en laisse aussi sur les jambes (selon les kilomètres et l'intensité). Ce
sont des repères pour placer les séances, pas une mesure.
"""

from __future__ import annotations

import re
import sqlite3
from collections import defaultdict
from datetime import date, datetime, timedelta
from typing import Any

from . import renfo, renfo_catalogue

RENFO_SPORTS = ("renfo", "cardio")
RUN_SPORTS = ("course", "trail")
RECOVERY_H = 72.0
TIRED, RECOVERING = 6.0, 2.5  # séries « résiduelles » sur un muscle : fatigué, encore en récupération
LEGS = ("quadriceps", "ischios", "fessiers", "mollets", "tibias")
# Une séance clé du calendrier : ce qui demande des jambes fraîches
KEY_WORDS = re.compile(r"fractionn|\bvma\b|seuil|tempo|interval|côtes|\bcotes\b|pyramide|fartlek|\bas\d+|allure "
                       r"spécifique|\d+\s*[x×]\s*\d+|séance clé|compétition|course", re.I)


# ------------------------------------------------------------------ historique et progression
def _keys(category: str, name: str | None) -> list[str]:
    """Les clés d'un exercice fait : « squat/weighted_squat » compte aussi pour « squat/squat »."""
    if not name:
        return []
    keys = [f"{category}/{name}"]
    if name.startswith("weighted_"):
        keys.append(f"{category}/{name[len('weighted_'):]}")
    return keys


def history(conn: sqlite3.Connection, days: int = 365, today: date | None = None) -> dict[str, dict[str, list[dict]]]:
    """Ce que j'ai fait de chaque exercice, du plus récent au plus ancien : {"cle": {…}, "nom": {…}}."""
    since = ((today or date.today()) - timedelta(days=days)).isoformat()
    marks = ",".join("?" * len(RENFO_SPORTS))
    rows = conn.execute(
        f"SELECT a.id, a.date, e.category, e.name, e.sets, e.reps, e.duration_s, e.max_kg FROM exercises e "
        f"JOIN activities a ON a.id = e.activity_id WHERE a.sport IN ({marks}) AND a.date >= ? "
        f"AND (e.category NOT IN ('unknown', 'warm_up') OR e.name = 'ankle_dorsiflexion_with_band') ORDER BY a.start_local DESC, e.idx",
        (*RENFO_SPORTS, since)).fetchall()
    by_key: dict[str, list[dict]] = defaultdict(list)
    by_name: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        sets = max(1, int(r["sets"] or 1))
        reps, seconds = r["reps"] or 0, r["duration_s"] or 0
        timed = reps <= sets and seconds / sets >= 10
        done = {"date": r["date"], "seance": r["id"], "nom": renfo.exercise_name(r["category"], r["name"]), "series": sets,
                "reps": None if timed or not reps else round(reps / sets),
                "duree_s": round(seconds / sets) if timed else None,
                "charge_kg": round(r["max_kg"], 1) if r["max_kg"] else None}
        for key in _keys(r["category"], r["name"]):
            by_key[key].append(done)
        by_name[renfo.exercise_name(r["category"], r["name"]).lower()].append(done)
    return {"cle": dict(by_key), "nom": dict(by_name)}


def _range(reps: str) -> tuple[int, int] | None:
    """« 8 à 12 » → (8, 12) ; « 10 par jambe » → (10, 10) ; une durée → None."""
    found = re.match(r"\s*(\d+)(?:\s*(?:à|-)\s*(\d+))?(?!\s*s\b)", reps or "")
    if not found or re.match(r"^\s*\d+(?:\s*à\s*\d+)?\s*s\b", reps or ""):
        return None
    low = int(found.group(1))
    return low, int(found.group(2) or low)


def _seconds(reps: str) -> int | None:
    found = re.match(r"^\s*(\d+)(?:\s*à\s*(\d+))?\s*s\b", reps or "")
    return int(found.group(2) or found.group(1)) if found else None


def _step(kg: float) -> float:
    """Le cran de charge suivant : petit sur les petites charges."""
    return 1.0 if kg < 8 else 2.0 if kg < 20 else 2.5 if kg < 40 else 5.0


def _fmt(kg: float) -> str:
    return f"{kg:g}".replace(".", ",")


def beaten(this: dict, earlier: list[dict]) -> dict | None:
    """Ce que cette fois bat de toutes les fois d'avant (il en faut au moins une) : la charge ; à la même charge
    record, les répétitions par série ; au poids du corps, les répétitions ; en secondes, la durée."""
    if not earlier:
        return None
    kg = this["charge_kg"]
    if kg:
        best = max((d["charge_kg"] or 0 for d in earlier), default=0)
        if best and kg > best:
            return {"type": "charge", "texte": f"{_fmt(kg)} kg (avant : {_fmt(best)} kg)"}
        before = max((d["reps"] or 0 for d in earlier if d["charge_kg"] == kg), default=0)
        if best and kg == best and before and (this["reps"] or 0) > before:
            return {"type": "reps", "texte": f"{this['reps']} répétitions par série à {_fmt(kg)} kg (avant : {before})"}
        return None
    if this["duree_s"]:
        before = max((d["duree_s"] or 0 for d in earlier), default=0)
        return {"type": "duree", "texte": f"{this['duree_s']} s (avant : {before} s)"} \
            if before and this["duree_s"] > before else None
    before = max((d["reps"] or 0 for d in earlier if not d["charge_kg"]), default=0)
    if this["reps"] and before and this["reps"] > before:
        return {"type": "reps", "texte": f"{this['reps']} répétitions par série (avant : {before})"}
    return None


def advise(exercise: dict, done: list[dict], settings: dict | None = None) -> dict | None:
    """Le conseil pour la prochaine fois, d'après la dernière séance de cet exercice."""
    if not done:
        return None
    last = done[0]
    planned_sets = max(1, int(exercise.get("series") or 1))
    # « 10 par jambe » : la montre enregistre une série par côté ; ici, une série, c'est les deux côtés
    if re.search(r"\bpar (jambe|côté|bras|pied|main)", exercise.get("reps") or "") and last["series"] >= 2 * planned_sets:
        last = {**last, "series": last["series"] // 2}
    best = max((d["charge_kg"] or 0 for d in done), default=0) or None
    out: dict[str, Any] = {"derniere": last, "fois": len(done), "meilleure_charge": best,
                           "record": beaten(last, done[1:])}  # la dernière fois a battu un record : le trophée
    when = datetime.fromisoformat(last["date"]).strftime("%d/%m")
    side = re.search(r" par (?:jambe|côté|bras|pied|main)", exercise.get("reps") or "")
    both = side.group(0) if side else ""  # « Appliquer » change le nombre, pas le côté
    span = _range(exercise.get("reps") or "")
    target_s = _seconds(exercise.get("reps") or "")
    if last["charge_kg"] and last["reps"]:
        low, high = span or (last["reps"], last["reps"])
        did = f"{last['series']} × {last['reps']} à {_fmt(last['charge_kg'])} kg le {when}"
        if last["reps"] >= high and last["series"] < planned_sets:
            # le haut de la fourchette, mais sur moins de séries que prévu : les séries d'abord, la charge ensuite
            out["conseil"] = {"texte": f"{did} : les répétitions y sont, garde {_fmt(last['charge_kg'])} kg et tiens "
                                       f"{planned_sets} séries de {high}.", "charge_kg": last["charge_kg"]}
        elif last["reps"] >= high:
            new = last["charge_kg"] + _step(last["charge_kg"])
            out["conseil"] = {"texte": f"{did} : en haut de la fourchette, passe à {_fmt(new)} kg et repars à {low} "
                                       "répétitions.", "charge_kg": new, "reps": f"{low}{both}" if span else None}
        elif last["reps"] < low:
            out["conseil"] = {"texte": f"{did} : sous la fourchette, garde {_fmt(last['charge_kg'])} kg (ou allège "
                                       "un peu) jusqu'à tenir toutes les séries.", "charge_kg": last["charge_kg"]}
        else:
            out["conseil"] = {"texte": f"{did} : garde {_fmt(last['charge_kg'])} kg et vise {last['reps'] + 1} "
                                       f"répétitions, jusqu'à {high}.", "charge_kg": last["charge_kg"]}
    elif last["duree_s"]:
        did = f"{last['series']} × {last['duree_s']} s le {when}"
        if target_s and last["duree_s"] >= target_s:
            more = last["duree_s"] + (5 if last["duree_s"] < 45 else 10)
            out["conseil"] = {"texte": f"{did} : tenu, allonge à {more} s.", "reps": f"{more} s{both}"}
        else:
            out["conseil"] = {"texte": f"{did} : vise {target_s or last['duree_s']} s à chaque série."}
    elif last["reps"]:
        did = f"{last['series']} × {last['reps']} le {when}"
        high = span[1] if span else last["reps"]
        if last["reps"] >= high and last["series"] >= planned_sets:
            harder = next(iter(renfo_catalogue.alternatives(exercise.get("nom", ""), exercise.get("garmin"), settings,
                                                            limit=1, harder=True)), None)
            text = f"{did} : facile ? ajoute 2 répétitions"
            out["conseil"] = {"texte": text + (f", ou passe à « {harder['nom']} »." if harder else "."),
                              "reps": f"{last['reps'] + 2}{both}",
                              **({"variante": {"nom": harder["nom"], "garmin": harder["cle"], "reps": harder["reps"]}}
                                 if harder else {})}
        else:
            out["conseil"] = {"texte": f"{did} : vise {high} répétitions à chaque série."}
    else:
        return None
    return out


def progression(conn: sqlite3.Connection, session: Any, settings: dict | None = None) -> list[dict | None]:
    """Pour chaque exercice de la séance en cours : la dernière fois et le conseil (None s'il n'a jamais été fait)."""
    items = (session or {}).get("exercices") if isinstance(session, dict) else None
    if not isinstance(items, list) or not items:
        return []
    known = history(conn)
    out: list[dict | None] = []
    for e in items:
        if not isinstance(e, dict):
            out.append(None)
            continue
        name = str(e.get("nom") or "").strip()
        entry = renfo_catalogue.entry_of(e.get("garmin"), name)
        if entry and entry.get("cle_partagee"):         # la montre l'a noté sous le nom d'un autre : son histoire n'est pas la sienne
            out.append(None)
            continue
        done = known["cle"].get(e.get("garmin") or "") or known["cle"].get((entry or {}).get("cle") or "") \
            or known["nom"].get(name.lower()) or []
        out.append(advise(e, done, settings))
    return out


# ------------------------------------------------------------------ ma semaine (le côté jeu)
RECORDS_DAYS = 30


def week(conn: sqlite3.Connection, today: date | None = None, settings: dict | None = None) -> dict:
    """Ma semaine de renfo, de lundi à aujourd'hui : les séances, les séries par muscle (la carte du corps qui se
    remplit au fil de la semaine), l'objectif de Réglages → Renfo ; les semaines d'affilée avec au moins une séance
    (celle-ci comprise si elle en a une) ; et les records battus ces 30 derniers jours."""
    today = today or date.today()
    monday = today - timedelta(days=today.weekday())
    # une séance de renfo : comme le bilan du renfo (sport « renfo », ou des exercices enregistrés)
    weeks: set[date] = set()
    this_week = []
    for a in conn.execute(
            "SELECT a.id, a.date, a.name FROM activities a WHERE a.date BETWEEN ? AND ? AND (a.sport = 'renfo' "
            "OR EXISTS (SELECT 1 FROM exercises e WHERE e.activity_id = a.id)) ORDER BY a.start_local",
            ((monday - timedelta(weeks=104)).isoformat(), today.isoformat())):
        day = date.fromisoformat(a["date"])
        weeks.add(day - timedelta(days=day.weekday()))
        if day >= monday:
            this_week.append(a)
    streak, w = 0, monday if monday in weeks else monday - timedelta(weeks=1)
    while w in weeks:
        streak += 1
        w -= timedelta(weeks=1)
    muscles: dict[str, float] = defaultdict(float)
    sets_total = 0
    for a in this_week:
        for e in conn.execute("SELECT * FROM exercises WHERE activity_id = ?", (a["id"],)):
            if not renfo.counts(e):
                continue
            sets_total += e["sets"] or 0
            for muscle, weight in renfo.exercise_muscles(e["category"], e["name"]).items():
                muscles[muscle] += renfo.worth(dict(e)) * weight
    # les records : chaque exercice, la dernière fois qu'il a battu toutes celles d'avant (sur l'année)
    since = (today - timedelta(days=RECORDS_DAYS)).isoformat()
    records = []
    for done in history(conn, today=today)["nom"].values():
        for i, d in enumerate(done):
            if d["date"] < since:
                break
            got = beaten(d, done[i + 1:])
            if got:
                records.append({"nom": d["nom"], "date": d["date"], **got})
                break
    records.sort(key=lambda r: r["date"], reverse=True)
    return {"debut": monday.isoformat(), "seances": [{"date": a["date"], "nom": a["name"] or "Renfo"} for a in this_week],
            "series": sets_total, "objectif": renfo.settings_of(settings)["objectif_semaine"],
            "muscles": [{"cle": k, "nom": label, "series": round(muscles[k], 1)} for k, label in renfo.MUSCLES
                        if muscles.get(k)],
            "affilee": streak, "cette_semaine": monday in weeks, "records": records[:6]}


# ------------------------------------------------------------------ récupération musculaire
def _fade(hours: float) -> float:
    return max(0.0, 1.0 - hours / RECOVERY_H)


def recovery(conn: sqlite3.Connection, day: date | None = None, *, now: datetime | None = None,
             session: Any = None) -> dict:
    """Ce qu'il reste de fatigue sur chaque muscle au moment de la séance (aujourd'hui : maintenant ; un autre jour :
    17 h), d'après le renfo et la course des 72 heures d'avant ; et la prochaine séance clé du calendrier."""
    now = now or datetime.now()
    day = day or now.date()
    at = now if day == now.date() else datetime.combine(day, datetime.min.time()) + timedelta(hours=17)
    start = at - timedelta(hours=RECOVERY_H)
    loads: dict[str, list[tuple[float, float]]] = defaultdict(list)  # muscle → [(séries, heures écoulées)]
    sessions = []
    marks = ",".join("?" * len(RENFO_SPORTS))
    for a in conn.execute(f"SELECT id, date, name, start_local, duration_s FROM activities WHERE sport IN ({marks}) "
                          "AND start_local BETWEEN ? AND ? ORDER BY start_local",
                          (*RENFO_SPORTS, start.strftime("%Y-%m-%d %H:%M:%S"), at.strftime("%Y-%m-%d %H:%M:%S"))):
        end = datetime.fromisoformat(a["start_local"]) + timedelta(seconds=a["duration_s"] or 0)
        hours = max(0.0, (at - end).total_seconds() / 3600)
        total = 0
        for e in conn.execute("SELECT * FROM exercises WHERE activity_id = ?", (a["id"],)):
            if not renfo.counts(e):
                continue
            total += e["sets"] or 0
            for muscle, weight in renfo.exercise_muscles(e["category"], e["name"]).items():
                loads[muscle].append((renfo.worth(dict(e)) * weight, hours))
        if total:
            sessions.append({"date": a["date"], "nom": a["name"] or "Renfo", "series": total, "heures": round(hours)})
    run_km = 0.0
    marks = ",".join("?" * len(RUN_SPORTS))
    for a in conn.execute(f"SELECT start_local, duration_s, distance_m, sport, te_aerobic, te_anaerobic FROM activities "
                          f"WHERE sport IN ({marks}) AND start_local BETWEEN ? AND ?",
                          (*RUN_SPORTS, start.strftime("%Y-%m-%d %H:%M:%S"), at.strftime("%Y-%m-%d %H:%M:%S"))):
        km = (a["distance_m"] or 0) / 1000
        if not km:
            continue
        run_km += km
        end = datetime.fromisoformat(a["start_local"]) + timedelta(seconds=a["duration_s"] or 0)
        hours = max(0.0, (at - end).total_seconds() / 3600)
        hard = 1.5 if (a["te_anaerobic"] or 0) >= 2.5 or (a["te_aerobic"] or 0) >= 4 else 1.0
        trail = 1.3 if a["sport"] == "trail" else 1.0  # les descentes chargent les quadriceps
        for muscle, per_km in (("mollets", 0.3), ("quadriceps", 0.3 * trail), ("ischios", 0.2), ("fessiers", 0.2)):
            loads[muscle].append((km * per_km * hard, hours))

    def left(muscle: str, later: float = 0.0) -> float:
        return sum(sets * _fade(hours + later) for sets, hours in loads.get(muscle, []))

    muscles = []
    for key, label in renfo.MUSCLES:
        value = left(key)
        if value < 0.3:
            continue
        ready = next((h for h in range(0, int(RECOVERY_H) + 1, 2) if left(key, h) < RECOVERING), None)
        state = "fatigue" if value >= TIRED else "recup" if value >= RECOVERING else "leger"
        muscles.append({"cle": key, "nom": label, "reste": round(value, 1), "etat": state,
                        "pret_dans_h": ready, "pret_le": (at + timedelta(hours=ready)).isoformat(timespec="minutes")
                        if ready else None})
    key_run = _next_key_run(conn, day)
    return {"pour": at.isoformat(timespec="minutes"), "muscles": muscles, "seances": sessions,
            "course_km": round(run_km, 1), "cle": key_run, "alerte": _alert(muscles, key_run, session, day)}


def _next_key_run(conn: sqlite3.Connection, day: date) -> dict | None:
    """La prochaine séance clé de course du calendrier (fractionné, seuil, compétition…), le jour même ou dans les
    deux jours qui suivent."""
    for r in conn.execute("SELECT date, title, description, kind, sport FROM calendar_events WHERE date BETWEEN ? AND ? "
                          "AND kind IN ('seance', 'course') ORDER BY date, COALESCE(start_local, '')",
                          (day.isoformat(), (day + timedelta(days=2)).isoformat())):
        if r["sport"] not in (None, "course", "trail"):
            continue
        if r["kind"] == "course" or KEY_WORDS.search(f"{r['title']} {r['description'] or ''}"):
            return {"date": r["date"], "titre": r["title"], "course": r["kind"] == "course",
                    "jours": (date.fromisoformat(r["date"]) - day).days}
    return None


def _legs_sets(session: Any) -> float:
    from .renfo_seances import planned_effort

    items = (session or {}).get("exercices") if isinstance(session, dict) else None
    total = 0.0
    for e in items if isinstance(items, list) else []:
        if not isinstance(e, dict):
            continue
        entry = renfo_catalogue.entry_of(e.get("garmin"), str(e.get("nom") or ""))
        muscles = entry["muscles"] if entry else renfo.text_muscles(str(e.get("nom") or ""))
        try:
            sets = int(e.get("series") or 1)
        except (TypeError, ValueError):
            sets = 1
        family = entry["famille"] if entry else renfo.chain_family("texte", str(e.get("nom") or ""))
        total += sets * planned_effort(e, family) * max((muscles.get(m, 0) for m in LEGS), default=0)
    return round(total, 1)


def _alert(muscles: list[dict], key_run: dict | None, session: Any, day: date) -> str | None:
    """Une séance de jambes la veille (ou le jour) d'une séance clé, ou des jambes déjà fatiguées."""
    legs = _legs_sets(session)
    tired_legs = [m["nom"].lower() for m in muscles if m["cle"] in LEGS and m["etat"] == "fatigue"]
    if key_run and key_run["jours"] <= 1 and legs >= 6:
        when = "aujourd'hui" if key_run["jours"] == 0 else "demain"
        what = "ta course" if key_run["course"] else f"« {key_run['titre']} »"
        return (f"{what[0].upper()}{what[1:]} {when} : cette séance charge les jambes ({_fmt(legs)} séries). Garde-les "
                "légères (gainage, haut du corps, mobilité), ou place ce renfo après la séance clé.")
    if tired_legs and legs >= 6:
        return (f"Tes {', '.join(tired_legs)} sont encore fatigués : allège le bas du corps, ou décale ce renfo "
                "d'un jour.")
    return None
