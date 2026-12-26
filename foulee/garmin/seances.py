"""Les séances prévues du calendrier Garmin, lues étape par étape.

Le calendrier iCal de Garmin ne donne que le nom d'une séance prévue (« Endurance de Force : Avis de tempête »),
sans son contenu. Mais son identifiant (UID « …Z-1763763857@… ») porte le numéro de la séance dans Garmin
Connect : la synchro demande cette séance à Garmin (une fois, puis de temps en temps tant qu'elle est à venir),
la garde telle quelle (table garmin_workouts), et le calendrier la dessine fidèlement : échauffement, 7 × 30 s
rapides et leurs 3 min de récup, retour au calme… au lieu d'un profil deviné du nom.

Si la clé API de Garmin ne donne pas accès aux séances, Garmin répond par un refus : on le note, on ne redemande
pas avant une semaine, et le calendrier garde son profil deviné.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from .. import db
from .client import GarminError

LOG = logging.getLogger("foulee.garmin")

WORKOUT_ID = re.compile(r"-(\d{6,12})@")  # UID d'un événement du calendrier Garmin
PAST_DAYS = 35       # les séances prévues relues : un mois en arrière (séances faites ou manquées) …
AHEAD_DAYS = 70      # … et dix semaines devant
MAX_CALLS = 40       # par synchro : de quoi rattraper un plan entier sans peser sur Garmin
REFRESH_DAYS = 3     # une séance à venir est relue tous les 3 jours (le coach ou le plan peut l'avoir changée)
REFUSAL_KEY = "garmin_seances_essai"  # (0.8.3b8 : le refus noté par la b7 ne bloque plus)
REFUSAL_PAUSE = timedelta(days=7)

SCHEMA = """
CREATE TABLE IF NOT EXISTS garmin_workouts (
    id          TEXT PRIMARY KEY,         -- numéro de la séance dans Garmin Connect
    fetched_at  TEXT NOT NULL,
    status      INTEGER,                  -- 200, ou le refus de Garmin (404 : séance supprimée)
    json        TEXT                      -- la séance telle que Garmin l'envoie
);
"""

SPORTS = {  # sportTypeKey de Garmin → famille Foulée
    "running": "course", "trail_running": "trail", "treadmill_running": "course", "track_running": "course",
    "cycling": "velo", "road_biking": "velo", "mountain_biking": "velo", "indoor_cycling": "velo",
    "swimming": "natation", "lap_swimming": "natation", "open_water_swimming": "natation",
    "strength_training": "renfo", "cardio_training": "cardio", "hiit": "cardio", "yoga": "souplesse",
    "pilates": "souplesse", "walking": "marche", "hiking": "rando",
}
GENRES = {"warmup": "echauffement", "cooldown": "calme"}
RESTS = ("recovery", "rest")


def workout_id(uid: str | None) -> str | None:
    match = WORKOUT_ID.search(uid or "")
    return match.group(1) if match else None


def ensure_table(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


# ------------------------------------------------------------------ lecture d'une séance Garmin
def _key(value: Any, field: str) -> str:
    return str((value or {}).get(field) or "").lower() if isinstance(value, dict) else ""


def _amount(step: dict) -> dict:
    """La durée ou la distance d'une étape ; rien pour « jusqu'au bouton Lap »."""
    cond = _key(step.get("endCondition"), "conditionTypeKey")
    value = step.get("endConditionValue")
    try:
        value = float(value) if value is not None else None
    except (TypeError, ValueError):
        value = None
    if cond == "time" and value:
        return {"duree_min": round(value / 60, 2)}
    if cond == "distance" and value:
        return {"distance_m": round(value)}
    if cond == "lap.button":
        return {"libre": True}
    return {}


def pace_target(step: dict) -> list[float] | None:
    """La fourchette d'allure visée, en m/s : [la plus lente, la plus rapide]. Rien pour une allure relevée après coup."""
    if _key(step.get("targetType"), "workoutTargetTypeKey") not in ("pace.zone", "speed.zone"):
        return None
    try:
        speeds = sorted(float(v) for v in (step.get("targetValueOne"), step.get("targetValueTwo")) if v)
    except (TypeError, ValueError):
        return None
    return [speeds[0], speeds[-1]] if speeds and speeds[0] > 0 else None


def _intensity(step: dict, vma: float | None) -> dict:
    """La cible : % de VMA (fourchette d'allure ou de vitesse, en m/s) ou zone de FC."""
    speeds = pace_target(step)
    if speeds and vma:
        # le milieu de 3:02 et 3:32 est 3:17 : en minutes au kilomètre, comme la montre l'affiche, pas en vitesse
        kmh = 2 / (1 / speeds[0] + 1 / speeds[1]) * 3.6
        return {"pct_vma": max(40, min(130, round(kmh / vma * 100)))}
    if _key(step.get("targetType"), "workoutTargetTypeKey") == "heart.rate.zone":
        zone = step.get("zoneNumber")
        if isinstance(zone, (int, float)) and 1 <= int(zone) <= 5:
            return {"zone_fc": int(zone)}
    return {}


def _block(step: dict, vma: float | None) -> dict | None:
    kind = _key(step.get("stepType"), "stepTypeKey")
    amount = _amount(step)
    if not amount:
        return None
    block = {"genre": GENRES.get(kind, "corps"), **amount, **_intensity(step, vma)}
    if kind in RESTS:
        block["_recup"] = True
        if "pct_vma" not in block and "zone_fc" not in block:
            block["pct_vma"] = 55
    return block


def _iterations(step: dict) -> int:
    try:
        return max(1, min(50, int(step.get("numberOfIterations") or step.get("endConditionValue") or 1)))
    except (TypeError, ValueError):
        return 1


def _steps(steps: list, vma: float | None, out: list[dict], depth: int = 0) -> None:
    for step in sorted((s for s in steps or [] if isinstance(s, dict)), key=lambda s: s.get("stepOrder") or 0):
        if len(out) >= 60:
            return
        inner = step.get("workoutSteps")
        if isinstance(inner, list) and inner:  # une boucle : N fois les mêmes étapes
            reps = _iterations(step)
            parts: list[dict] = []
            _steps(inner, vma, parts, depth + 1)
            efforts = [p for p in parts if not p.get("_recup")]
            rests = [p for p in parts if p.get("_recup")]
            if len(efforts) == 1 and len(rests) <= 1:
                block = dict(efforts[0], repetitions=reps) if reps > 1 else dict(efforts[0])
                if rests and rests[0].get("duree_min"):
                    block["recup_min"] = rests[0]["duree_min"]
                elif rests:
                    block["recup_libre"] = True
                out.append(block)
            else:  # une boucle plus riche : déroulée telle quelle
                for _ in range(reps):
                    out.extend(dict(p) for p in parts)
                    if len(out) >= 60:
                        return
            continue
        block = _block(step, vma)
        if block:
            out.append(block)


def blocks_of(workout: dict | None, vma: float | None) -> list[dict]:
    """Les blocs de Foulée (ceux de l'esquisse) d'une séance Garmin : échauffement, boucles, récup, retour au calme."""
    if not isinstance(workout, dict):
        return []
    if sport_of(workout) not in (None, "course", "trail"):
        vma = None  # une allure de vélo ou de nage ne se lit pas en % de la VMA de course
    out: list[dict] = []
    for segment in sorted((s for s in workout.get("workoutSegments") or [] if isinstance(s, dict)),
                          key=lambda s: s.get("segmentOrder") or 0):
        _steps(segment.get("workoutSteps") or [], vma, out)
    return [{k: v for k, v in b.items() if k != "_recup"} for b in out[:60]]


def seconds_of(workout: dict | None) -> float | None:
    """La durée exacte d'une séance toute minutée, boucles et récups comprises ; None dès qu'une étape se compte en mètres ou
    « jusqu'à la touche Lap »."""
    def total(steps: list) -> float | None:
        size = 0.0
        for step in steps:
            if not isinstance(step, dict):
                return None
            inner = step.get("workoutSteps")
            part = total(inner) if isinstance(inner, list) and inner else (_amount(step).get("duree_min") or 0) * 60
            if not part:
                return None
            size += part * (_iterations(step) if inner else 1)
        return size

    segments = [s for s in (workout or {}).get("workoutSegments") or [] if isinstance(s, dict)]
    return total([step for s in segments for step in s.get("workoutSteps") or []]) or None


def sport_of(workout: dict | None) -> str | None:
    if not isinstance(workout, dict):
        return None
    return SPORTS.get(_key(workout.get("sportType"), "sportTypeKey"))


def stored(conn: sqlite3.Connection, ids: list[str]) -> dict[str, dict]:
    """Les séances Garmin déjà lues, par numéro."""
    if not ids:
        return {}
    try:
        rows = conn.execute(f"SELECT id, json FROM garmin_workouts WHERE status = 200 AND id IN "
                            f"({','.join('?' * len(ids))})", ids).fetchall()
    except sqlite3.OperationalError:  # table pas encore créée (aucune synchro depuis la mise à jour)
        return {}
    out = {}
    for row in rows:
        try:
            out[row["id"]] = json.loads(row["json"])
        except (TypeError, ValueError):
            continue
    return out


# ------------------------------------------------------------------ pendant la synchro
def refused_recently(conn: sqlite3.Connection, now: datetime | None = None) -> bool:
    raw = db.get_meta(conn, REFUSAL_KEY)
    if not raw:
        return False
    try:
        since = datetime.fromisoformat(json.loads(raw)["le"])
    except (KeyError, TypeError, ValueError):
        return False
    now = now or datetime.now(since.tzinfo)
    return now - since < REFUSAL_PAUSE


def _workout_in(payload: Any) -> dict | None:
    """La séance (avec ses étapes) dans une réponse de Garmin : la séance elle-même, ou la séance d'une planification."""
    if isinstance(payload, dict):
        if payload.get("workoutSegments"):
            return payload
        inner = payload.get("workout")
        if isinstance(inner, dict) and inner.get("workoutSegments"):
            return inner
    return None


# Le numéro de l'UID est celui de la séance planifiée (il change quand on la déplace d'un jour à l'autre) ou celui de
# la séance elle-même : on essaie les deux chemins, et on retient celui qui répond
ROUTES = (("planifiée", "/workout-service/schedule/{}"), ("séance", "/workout-service/workout/{}"))
ROUTE_KEY = "garmin_seances_chemin"


def _norm(text: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (text or "").lower()).strip()


def _store(conn: sqlite3.Connection, wid: str, status: int, workout: dict | None) -> None:
    conn.execute("INSERT OR REPLACE INTO garmin_workouts(id, fetched_at, status, json) VALUES (?, ?, ?, ?)",
                 (wid, db.now_iso(), status, json.dumps(workout, ensure_ascii=False) if workout else None))


def _ask(session: Any, path: str) -> tuple[Any, int]:
    """(réponse, statut HTTP) ; 404 quand Garmin ne trouve rien (le client rend alors None)."""
    try:
        payload = session.call("get", path)
    except GarminError as exc:
        return None, exc.status or 0
    return payload, 200 if payload is not None else 404


def sync(conn: sqlite3.Connection, session: Any, today: date | None = None) -> dict:
    """Les séances suivies (lues dans les activités du mois, avec leur fichier complet s'il le faut), puis les séances prévues."""
    ensure_table(conn)
    followed = followed_sync(conn, today)
    fetch_originals(conn, session, today)
    result = planned_sync(conn, session, today)
    if followed:
        result["suivies"] = followed
    return result


def planned_sync(conn: sqlite3.Connection, session: Any, today: date | None = None) -> dict:
    """Lit les séances prévues du calendrier Garmin qui manquent (ou à rafraîchir). Ne lève jamais : un souci ici
    ne doit pas faire échouer la synchro ; il est résumé et écrit dans le journal (statut HTTP de chaque chemin)."""
    ensure_table(conn)
    today = today or date.today()
    if refused_recently(conn):
        return {"lues": 0, "refus": True}
    rows = conn.execute("SELECT DISTINCT uid, date, title FROM calendar_events WHERE kind = 'seance' AND date BETWEEN ? AND ?",
                        ((today - timedelta(days=PAST_DAYS)).isoformat(),
                         (today + timedelta(days=AHEAD_DAYS)).isoformat())).fetchall()
    rows = [r for r in rows if workout_id(r["uid"])]
    wanted: dict[str, str] = {}
    for row in rows:
        wid = workout_id(row["uid"])
        wanted[wid] = max(wanted.get(wid, ""), row["date"])
    if not wanted:
        return {"lues": 0}
    known = {r["id"]: r for r in conn.execute(
        f"SELECT id, fetched_at, status FROM garmin_workouts WHERE id IN ({','.join('?' * len(wanted))})",
        list(wanted)).fetchall()}
    stale = (datetime.now().astimezone() - timedelta(days=REFRESH_DAYS)).isoformat()
    todo = [wid for wid, day in sorted(wanted.items(), key=lambda kv: kv[1], reverse=True)
            if wid not in known or (day >= today.isoformat() and (known[wid]["fetched_at"] or "") < stale
                                    and known[wid]["status"] in (200, None))]
    if not todo:
        return {"lues": 0}
    statuses: dict[str, int] = {}
    read = missing = 0
    route = db.get_meta(conn, ROUTE_KEY) or ""
    routes = [r for r in ROUTES if r[0] == route] or list(ROUTES)
    for wid in todo[:MAX_CALLS]:
        workout = None
        for name, path in routes:
            payload, status = _ask(session, path.format(wid))
            statuses[name] = status
            workout = _workout_in(payload)
            if workout:
                if len(routes) > 1:
                    routes = [(name, path)]
                    db.set_meta(conn, ROUTE_KEY, name)
                break
        if workout:
            _store(conn, wid, 200, workout)
            read += 1
            continue
        missing += 1
        if not read and missing >= 3:
            break  # aucun chemin ne répond : inutile d'insister séance par séance
        if read:
            _store(conn, wid, 404, None)  # le chemin marche : cette séance-là a été supprimée de Garmin Connect
    from_acts = 0
    summary = ", ".join(f"{name} HTTP {status}" for name, status in statuses.items())
    if not read and not from_acts:
        db.set_meta(conn, ROUTE_KEY, "")
        db.set_meta(conn, REFUSAL_KEY, json.dumps({"le": db.now_iso(), "chemins": statuses}, ensure_ascii=False))
        conn.commit()
        LOG.info("Séances prévues Garmin : rien de lisible (%s), nouvel essai dans 7 jours", summary)
        return {"lues": 0, "refus": True, "statut": next(iter(statuses.values()), None)}
    db.set_meta(conn, REFUSAL_KEY, "")
    conn.commit()
    LOG.info("Séances prévues Garmin : %s lue(s) (%s)", read, summary)
    return {"lues": read + from_acts}


def _done(conn: sqlite3.Connection, wid: str | None) -> bool:
    return bool(wid) and conn.execute("SELECT 1 FROM garmin_workouts WHERE id = ? AND status = 200", (wid,)).fetchone() is not None


# ------------------------------------------------------------------ les séances suivies
# Une séance structurée faite avec la montre laisse sa trace dans l'activité. Du plus fidèle au moins fidèle :
# - les étapes de la séance, dans le fichier FIT (messages workout_step : durées, allures ou zones visées, boucles) ;
# - ses tours : la durée de chaque étape, et s'il s'agissait d'un effort ou d'une récup, sans l'allure visée ;
# - le résumé des intervalles que Garmin donne avec l'activité (N efforts, N récups), qui en fait la moyenne.
# Garmin retire les étapes du fichier qu'il envoie à une appli quand c'est une autre appli qui a créé la séance (Campus,
# Nolio…). Le fichier de Garmin Connect, lui, les a toujours : qui a donné sa clé API le reprend (``fetch_originals``).
FIT_INTENSITY = {"warmup": "warmup", "cooldown": "cooldown", "active": "interval", "interval": "interval",
                 "rest": "rest", "recovery": "recovery"}
FIT_SPORTS = {"running": "running", "trail_running": "trail_running", "cycling": "cycling", "training": "strength_training",
              "walking": "walking", "hiking": "hiking", "swimming": "lap_swimming"}


def _fit_step(m: dict) -> dict:
    """Une étape du fichier, au format de Garmin Connect ; ``_nom`` : ce que l'appli qui l'a créée en dit (« Allure Seuil 30 »)."""
    kind = FIT_INTENSITY.get(str(m.get("intensity") or "active"), "interval")
    duration = str(m.get("duration_type") or "")
    if duration == "time" and m.get("duration_time"):
        cond, value = "time", float(m["duration_time"])
    elif duration == "distance" and m.get("duration_distance"):
        cond, value = "distance", float(m["duration_distance"])
    else:
        cond, value = "lap.button", None
    step = {"type": "ExecutableStepDTO", "stepType": {"stepTypeKey": kind}, "endCondition": {"conditionTypeKey": cond},
            "endConditionValue": value, "targetType": {"workoutTargetTypeKey": "no.target"}}
    names = [text for key in ("wkt_step_name", "notes") if isinstance(text := m.get(key), str) and text.strip()]
    if names:
        step["_nom"] = " · ".join(dict.fromkeys(" ".join(text.split()) for text in names))[:120]
    target = str(m.get("target_type") or "")
    if target == "speed" and m.get("custom_target_speed_low") and m.get("custom_target_speed_high"):
        step.update(targetType={"workoutTargetTypeKey": "pace.zone"}, targetValueOne=m["custom_target_speed_low"],
                    targetValueTwo=m["custom_target_speed_high"])
    elif target == "heart_rate" and isinstance(m.get("target_hr_zone"), int) and 1 <= m["target_hr_zone"] <= 5:
        step.update(targetType={"workoutTargetTypeKey": "heart.rate.zone"}, zoneNumber=m["target_hr_zone"])
    return step


def workout_from_fit(messages: dict) -> dict | None:
    """La séance suivie, telle que la montre l'a enregistrée dans le FIT, au format des séances de Garmin Connect."""
    steps = sorted((m for m in messages.get("workout_step_mesgs") or [] if isinstance(m, dict)),
                   key=lambda m: m.get("message_index") or 0)
    if not steps:
        return None
    out: list[tuple[int, dict]] = []
    for m in steps:
        index = int(m.get("message_index") or 0)
        if str(m.get("duration_type") or "").startswith("repeat"):
            first = int(m.get("duration_step") or 0)
            reps = int(m.get("repeat_steps") or m.get("target_value") or 1)
            inner = [item for i, item in out if i >= first]
            out = [(i, item) for i, item in out if i < first]
            if inner:
                out.append((first, {"type": "RepeatGroupDTO", "stepType": {"stepTypeKey": "repeat"},
                                    "numberOfIterations": reps, "workoutSteps": [
                                        dict(step, stepOrder=k) for k, step in enumerate(inner, 1)]}))
            continue
        out.append((index, dict(_fit_step(m), stepOrder=index + 1, _etape=index)))
    head = (messages.get("workout_mesgs") or [{}])[0] or {}
    name = head.get("wkt_name")
    if isinstance(name, list):  # le SDK rend parfois le nom en morceaux : le premier suffit
        name = next((part for part in name if isinstance(part, str) and part.strip()), None)
    return {"workoutName": name, "sportType": {"sportTypeKey": FIT_SPORTS.get(str(head.get("sport")), "running")},
            "workoutSegments": [{"segmentOrder": 1, "workoutSteps": [dict(item, stepOrder=k) for k, (_, item) in enumerate(out, 1)]}],
            "_source": "fit", "_tours": [lap.get("wkt_step_index") for lap in messages.get("lap_mesgs") or []]}


AUTO_LAPS = (1000.0, 1609.34)            # la montre coupe d'elle-même un tour à chaque kilomètre (ou mile)
LAP_KINDS = {"warmup": "warmup", "cooldown": "cooldown", "rest": "rest", "recovery": "recovery"}


def auto_lap(lap: dict) -> bool:
    """Un tour coupé par la montre au kilomètre : l'étape continue dans le suivant."""
    return any(abs((lap.get("distance_m") or 0) - size) <= 1.5 for size in AUTO_LAPS)


def _asked(parts: list[tuple[str, float, float]]) -> list[tuple[str, tuple[str, int] | None]]:
    """[(genre, secondes, mètres)] → ce que chaque étape avait demandé : une durée ronde, une distance ronde, ou rien (None) quand
    on l'a arrêtée à la main. Un 400 m couru par hasard en 1 min 15 pile reste un 400 m, comme les autres de la séance."""
    timed = [abs(s - 5 * round(s / 5)) <= 0.15 and s >= 5 or (s < 30 and abs(s - round(s)) <= 0.05) for _, s, _ in parts]
    ranged = [m >= 50 and abs(m - 50 * round(m / 50)) <= 1 for _, _, m in parts]
    out = []
    for (kind, seconds, meters), by_time, by_distance in zip(parts, timed, ranged):
        if by_time and by_distance:
            same = [i for i, part in enumerate(parts) if part[0] == kind]
            by_time = sum(timed[i] for i in same) >= sum(ranged[i] for i in same)
        amount = ("time", round(seconds)) if by_time else ("distance", 50 * round(meters / 50)) if by_distance else None
        out.append((kind, amount))
    return out


def _fold(steps: list[tuple]) -> list[tuple[int, list[tuple]]]:
    """[(combien de fois, les étapes)] : « 1 min, 2 min, 4 min, récup » quatre fois de suite devient une boucle."""
    out, i = [], 0
    while i < len(steps):
        turns, size = 1, 1
        for width in range(1, min(8, (len(steps) - i) // 2) + 1):
            count = 1
            while steps[i + count * width:i + (count + 1) * width] == steps[i:i + width]:
                count += 1
            if count > 1 and count * width > turns * size:
                turns, size = count, width
        out.append((turns, steps[i:i + size]))
        i += turns * size
    return out


def workout_from_laps(laps: list[dict]) -> dict | None:
    """La séance retrouvée dans ses tours, sans les étapes du fichier : la durée (ou la distance) de chaque étape, et sa place.
    Les allures sont celles qui ont été courues (``_reelle``) : celles qui étaient visées, les tours ne les disent pas. None pour
    une sortie libre (ni échauffement, ni récup : rien que des tours au kilomètre)."""
    used = [i for i, lap in enumerate(laps) if (lap.get("duration_s") or 0) > 0]
    if not any(laps[i].get("intensity") in LAP_KINDS for i in used):
        return None
    parts: list[list[int]] = []                       # les tours de chaque étape : un échauffement de 20 min en compte quatre
    for before, i in zip([None, *used], used):
        if before is not None and laps[i].get("intensity") == laps[before].get("intensity") and auto_lap(laps[before]):
            parts[-1].append(i)
        else:
            parts.append([i])
    total = lambda runs, key: sum(laps[i].get(key) or 0 for i in runs)  # noqa: E731
    if len(parts) > 1 and total(parts[-1], "duration_s") < 5:
        parts.pop()                                   # les deux secondes entre la fin de la séance et l'arrêt de la montre
    asked = _asked([(LAP_KINDS.get(laps[runs[0]].get("intensity"), "interval"), total(runs, "duration_s"), total(runs, "distance_m"))
                    for runs in parts])
    steps, tours, done = [], [None] * len(laps), 0
    for turns, inner in _fold(asked):
        built = []
        for k, (kind, amount) in enumerate(inner):
            runs = [i for turn in range(turns) for i in parts[done + turn * len(inner) + k]]
            seconds, meters = total(runs, "duration_s"), total(runs, "distance_m")
            cond, value = amount or ("time", round(seconds / turns))
            step = {"type": "ExecutableStepDTO", "stepType": {"stepTypeKey": kind}, "stepOrder": k + 1, "_etape": done + k,
                    "endCondition": {"conditionTypeKey": cond}, "endConditionValue": value,
                    "targetType": {"workoutTargetTypeKey": "no.target"}, **({} if amount else {"_libre": True})}
            if meters:
                step.update(targetType={"workoutTargetTypeKey": "pace.zone"}, targetValueOne=round(meters / seconds, 3),
                            targetValueTwo=round(meters / seconds, 3), _reelle=True)
            for i in runs:
                tours[i] = done + k
            built.append(step)
        steps += built if turns == 1 else [{"type": "RepeatGroupDTO", "numberOfIterations": turns, "workoutSteps": built}]
        done += turns * len(inner)
    return {"workoutSegments": [{"segmentOrder": 1, "workoutSteps": [dict(step, stepOrder=k) for k, step in enumerate(steps, 1)]}],
            "_source": "tours", "_tours": tours, "_mesuree": all(amount for _, amount in asked)}


def _leaves(workout: dict):
    """Les étapes une à une, boucles ouvertes."""
    def walk(steps):
        for step in steps or []:
            if isinstance(step, dict):
                if step.get("workoutSteps"):
                    yield from walk(step["workoutSteps"])
                else:
                    yield step
    for segment in workout.get("workoutSegments") or []:
        if isinstance(segment, dict):
            yield from walk(segment.get("workoutSteps"))


def fill_efforts(workout: dict, activity: dict, laps: list[dict] = ()) -> None:
    """Des efforts sans allure visée (« Allure rapide » d'un plan, 30 s à fond) : l'allure réellement courue, pour que le dessin
    les montre rapides et non au niveau d'un footing. Celle de leurs tours ; à défaut, celle de tous les intervalles actifs."""
    parts = {str(s.get("splitType")): s for s in activity.get("splitSummaries") or [] if isinstance(s, dict)}
    average = (parts.get("INTERVAL_ACTIVE") or {}).get("averageSpeed")
    tours = workout.get("_tours") or []
    for step in _leaves(workout):
        if _key(step.get("stepType"), "stepTypeKey") not in ("interval", "active") \
                or _key(step.get("targetType"), "workoutTargetTypeKey") not in ("", "no.target", "open"):
            continue
        own = [lap for lap, tour in zip(laps, tours) if tour is not None and tour == step.get("_etape")]
        meters, seconds = (sum(lap.get(key) or 0 for lap in own) for key in ("distance_m", "duration_s"))
        speed = round(meters / seconds, 3) if meters and seconds else average
        if speed:
            step.update(targetType={"workoutTargetTypeKey": "pace.zone"}, targetValueOne=speed, targetValueTwo=speed, _reelle=True)


def workout_from_intervals(activity: dict) -> dict | None:
    """À défaut du FIT : le résumé des intervalles de l'activité (durées et vitesses réellement courues)."""
    parts = {str(s.get("splitType")): s for s in activity.get("splitSummaries") or [] if isinstance(s, dict)}
    active = parts.get("INTERVAL_ACTIVE")
    if not active or not active.get("noOfSplits") or not active.get("duration"):
        return None

    def step(kind: str, seconds: float, speed: float | None) -> dict:
        out = {"type": "ExecutableStepDTO", "stepType": {"stepTypeKey": kind}, "endCondition": {"conditionTypeKey": "time"},
               "endConditionValue": round(seconds), "targetType": {"workoutTargetTypeKey": "no.target"}}
        if speed and kind not in RESTS:
            out.update(targetType={"workoutTargetTypeKey": "pace.zone"}, targetValueOne=speed, targetValueTwo=speed)
        return out

    reps = int(active["noOfSplits"])
    effort = step("interval", float(active["duration"]) / reps, active.get("averageSpeed"))
    rest_seconds = sum(float(parts[k].get("duration") or 0) for k in ("INTERVAL_REST", "INTERVAL_RECOVERY") if k in parts)
    inner = [effort] + ([step("recovery", rest_seconds / reps, None)] if rest_seconds else [])
    steps = []
    for key, kind in (("INTERVAL_WARMUP", "warmup"),):
        if key in parts and parts[key].get("duration"):
            steps.append(step(kind, float(parts[key]["duration"]), parts[key].get("averageSpeed")))
    steps.append({"type": "RepeatGroupDTO", "numberOfIterations": reps, "workoutSteps": inner} if reps > 1 else effort)
    if "INTERVAL_COOLDOWN" in parts and parts["INTERVAL_COOLDOWN"].get("duration"):
        steps.append(step("cooldown", float(parts["INTERVAL_COOLDOWN"]["duration"]), parts["INTERVAL_COOLDOWN"].get("averageSpeed")))
    for k, item in enumerate(steps, 1):
        item["stepOrder"] = k
    sport = (activity.get("activityType") or {}).get("typeKey") or "running"
    return {"workoutName": activity.get("activityName"), "sportType": {"sportTypeKey": sport},
            "workoutSegments": [{"segmentOrder": 1, "workoutSteps": steps}], "_source": "intervalles"}


FOLLOWED_VERSION = 3  # décembre 2026 : l'étape de chaque tour, et la séance relue dans ses tours quand le fichier n'a pas d'étapes
ORIGINALS = 12        # fichiers complets repris par synchro : le mois se rattrape en quelques fois, sans peser sur Garmin


def followed_key(activity_id: str) -> str:
    return f"activite:{activity_id}"


def follow(conn: sqlite3.Connection, activity_id: str, messages: dict | None, *, original: bool = False) -> dict | None:
    """Range la séance suivie d'une activité, lue dans son fichier (``messages`` : fitfile.decode()["suivie"]), sinon dans ses
    tours, sinon dans le résumé de Garmin. ``original`` : ce fichier vient de Garmin Connect, il n'y en a pas de plus complet."""
    ensure_table(conn)
    laps = [dict(r) for r in conn.execute("SELECT duration_s, distance_m, intensity FROM laps WHERE activity_id = ? ORDER BY idx",
                                          (activity_id,))]
    raw = conn.execute("SELECT r.payload FROM raw r JOIN activities a ON a.source_id = r.key WHERE a.id = ? AND r.source = "
                       "'garmin' AND r.kind = 'activity'", (activity_id,)).fetchone()
    try:
        summary = json.loads(raw["payload"]) if raw else {}
    except (TypeError, ValueError):
        summary = {}
    summary = summary if isinstance(summary, dict) else {}
    workout = workout_from_fit(messages) if messages else None
    if workout:
        fill_efforts(workout, summary, laps)
    else:
        workout = workout_from_laps(laps) or workout_from_intervals(summary)
    # sans rien à lire, la fiche le dit quand même (204) : on n'y revient que si un fichier arrive
    marks = {"_v": FOLLOWED_VERSION, "_fit": bool(messages), **({"_original": True} if original else {})}
    _store(conn, followed_key(activity_id), 200 if workout else 204, {**(workout or {}), **marks})
    return workout


def _notes(conn: sqlite3.Connection, ids: list[str]) -> dict[str, dict]:
    """{activité : sa fiche}, avec ce qui n'a rien donné (statut 204)."""
    out = {}
    for row in conn.execute(f"SELECT id, json FROM garmin_workouts WHERE id IN ({','.join('?' * len(ids))})",
                            [followed_key(i) for i in ids]) if ids else ():
        try:
            out[row["id"].split(":", 1)[1]] = json.loads(row["json"] or "{}")
        except ValueError:
            continue
    return out


def _recent(conn: sqlite3.Connection, today: date | None) -> list[sqlite3.Row]:
    return conn.execute("SELECT id, source_id, sport, fit_path FROM activities WHERE source = 'garmin' AND date >= ? ORDER BY date DESC",
                        (((today or date.today()) - timedelta(days=PAST_DAYS)).isoformat(),)).fetchall()


def _has_file(act: Any) -> bool:
    return bool(act["fit_path"]) and Path(act["fit_path"]).exists()


def unread(conn: sqlite3.Connection, today: date | None = None) -> list[sqlite3.Row]:
    """Les activités du mois dont la séance suivie n'a pas été lue, ou l'a été par une version de Foulée qui en tirait moins."""
    ensure_table(conn)
    acts = _recent(conn, today)
    known = _notes(conn, [a["id"] for a in acts])
    return [a for a in acts if (note := known.get(a["id"])) is None or note.get("_v") != FOLLOWED_VERSION
            or not note.get("_fit") and _has_file(a)]


def read_file(conn: sqlite3.Connection, act: Any) -> dict | None:
    """La séance suivie d'une activité, d'après son fichier déjà sur le disque (à défaut : ses tours, ou le résumé de Garmin)."""
    from .. import fitfile

    messages = None
    if _has_file(act):
        try:
            messages = fitfile.messages_of(Path(act["fit_path"]).read_bytes())
        except Exception as exc:  # noqa: BLE001
            LOG.info("Séance suivie illisible dans le FIT de %s (%s)", act["id"], type(exc).__name__)
            messages = {}                              # lu, sans rien y trouver : inutile d'y revenir à chaque synchro
    return follow(conn, act["id"], messages)


def followed_sync(conn: sqlite3.Connection, today: date | None = None, limit: int = 40) -> int:
    """Lit la séance suivie des activités Garmin du mois qui ne l'ont pas encore été (fichier déjà sur le disque)."""
    todo = unread(conn, today)[:limit]
    found = sum(read_file(conn, act) is not None for act in todo)
    if todo:
        conn.commit()
        LOG.info("Séances suivies : %s lue(s) dans %s activité(s) Garmin", found, len(todo))
    return found


# --------------------------------------------- le fichier complet, repris chez Garmin
def incomplete(conn: sqlite3.Connection, today: date | None = None) -> list[sqlite3.Row]:
    """Les séances du mois dont le fichier n'a pas les étapes, et qu'on n'a pas encore redemandées à Garmin Connect. Le renfo n'en a
    pas besoin : ses exercices et ses séries se lisent ailleurs."""
    ensure_table(conn)
    acts = [a for a in _recent(conn, today) if a["fit_path"] and a["sport"] not in ("renfo", "souplesse")]
    known = _notes(conn, [a["id"] for a in acts])
    return [a for a in acts if (note := known.get(a["id"])) and note.get("_source") != "fit" and not note.get("_original")]


def keep_original(conn: sqlite3.Connection, act: Any, content: bytes | None) -> bool:
    """Le fichier de Garmin Connect prend la place de celui qui avait été reçu, s'il a bien les étapes en plus."""
    from .. import analysis, fitfile

    fit = fitfile.extract_fit(content or b"")
    try:
        decoded = fitfile.decode(fit) if fit else {}
    except Exception as exc:  # noqa: BLE001 — abîmé : celui qu'on a déjà reste
        LOG.info("Fichier complet illisible pour %s (%s)", act["id"], type(exc).__name__)
        decoded = {}
    if not (decoded.get("suivie") or {}).get("workout_step_mesgs"):
        note = _notes(conn, [act["id"]]).get(act["id"]) or {"_v": FOLLOWED_VERSION, "_fit": True}
        _store(conn, followed_key(act["id"]), 200 if note.get("workoutSegments") else 204, {**note, "_original": True})
        return False
    Path(act["fit_path"]).write_bytes(fit)
    settings = db.get_settings(conn)
    analysis.store_activity_streams(conn, act["id"], decoded, act["fit_path"], settings, analysis.hr_profile(conn, settings))
    follow(conn, act["id"], decoded["suivie"], original=True)
    return True


def fetch_originals(conn: sqlite3.Connection, session: Any, today: date | None = None, limit: int = ORIGINALS) -> int:
    """Pendant la synchro, avec la clé API : le fichier complet des séances qui en ont besoin."""
    found = 0
    for act in incomplete(conn, today)[:limit]:
        conn.commit()                                  # la base n'attend pas le téléchargement
        try:
            content = session.download_activity(act["source_id"])
        except GarminError as exc:
            LOG.info("Fichier complet de %s : %s", act["id"], exc)
            if exc.key_rejected or exc.status not in (400, 403, 406, 410):
                break                                  # la clé ou Garmin ne répond pas : à la prochaine synchro
            content = None
        found += keep_original(conn, act, content)
    conn.commit()
    return found


def complete(limit: int = 2) -> int:
    """À l'arrivée d'un fichier sans étapes, pour qui a donné sa clé API : le fichier complet tout de suite, sans attendre la
    prochaine synchro (« Ma séance du jour » se regarde en rentrant)."""
    from .client import GarminSession

    with db.session() as conn:
        todo = incomplete(conn)[:limit]
    if not todo:
        return 0
    with GarminSession() as session, db.session() as conn:
        return fetch_originals(conn, session, limit=limit)


def followed(conn: sqlite3.Connection, activity_ids: list[str]) -> dict[str, dict]:
    """La séance suivie de chaque activité qui en a une, par identifiant d'activité."""
    out = stored(conn, [followed_key(a) for a in activity_ids])
    return {k.split(":", 1)[1]: v for k, v in out.items()}
