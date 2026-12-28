"""Les réponses de COROS → le modèle commun de Foulée.

COROS répond en anglais, pour un assistant qui lirait : « Sleep Score: 82 », « HRV Avg: 64 ms — Normal ». Aucun format n'est
publié. Deux règles, donc : on ne lit que des libellés connus, et ce qui manque reste absent, jamais deviné. ``unknown`` dit
les libellés que Foulée ne connaît pas encore, sans leurs valeurs : de quoi voir qu'une tournure a changé.

Rien ici ne touche au réseau ni à la base.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator

from ..garmin.parse import clock_hours, normalize_sport

DAY = re.compile(r"^\s*(\d{4})-(\d{2})-(\d{2})\s*:?\s*$")
DAY_DASHES = re.compile(r"^\s*-{2,}\s*(\d{4})-?(\d{2})-?(\d{2})\s*-{2,}\s*$")
DAY_VALUE = re.compile(r"^\s*(\d{4}-\d{2}-\d{2})\s*:\s*(\d+(?:\.\d+)?)\s*bpm\b", re.I)
RECORD = re.compile(r"^\s*\d+\.\s+(.+?)\s+[—–-]+\s+(\d{4}-\d{2}-\d{2})\s*$")
PAIR = re.compile(r"^\s*([A-Za-z0-9][^:|=]{0,48}?)\s*:\s*(.+?)\s*$")
NUMBER = re.compile(r"-?\d+(?:[.,]\d+)*")
CLOCK = re.compile(r"\b(\d{1,2}):(\d{2})(?::(\d{2}))?\b")

# Le code de sport de COROS → le type de séance de Foulée (celui de Garmin, que tout le reste connaît déjà)
SPORTS = {100: "running", 101: "treadmill_running", 102: "trail_running", 103: "track_running", 104: "hiking", 105: "mountaineering",
          200: "road_biking", 201: "indoor_cycling", 202: "e_bike_fitness", 203: "gravel_cycling", 204: "mountain_biking",
          205: "e_bike_mountain", 300: "lap_swimming", 301: "open_water_swimming", 400: "indoor_cardio", 401: "cardio",
          402: "strength_training", 700: "rowing", 701: "indoor_rowing", 800: "indoor_climbing", 801: "bouldering", 900: "walking",
          901: "jump_rope", 902: "floor_climbing"}
# Une séance que personne n'a nommée porte le nom anglais de son sport : il se lit en français
NAMES = {"outdoor run": "Course à pied", "run": "Course à pied", "indoor run": "Course sur tapis", "treadmill": "Course sur tapis",
         "trail run": "Trail", "track run": "Piste", "hike": "Randonnée", "walk": "Marche", "outdoor bike": "Vélo", "road bike": "Vélo",
         "bike": "Vélo", "indoor bike": "Vélo d'intérieur", "mountain bike": "VTT", "gravel bike": "Gravel", "pool swim": "Natation",
         "open water": "Natation en eau libre", "strength": "Renforcement", "gym cardio": "Cardio", "gps cardio": "Cardio"}


# ------------------------------------------------------------------ outils
def number(text: Any) -> float | None:
    """« 10,532 » → 10532 ; « 71 ms » → 71 ; « 3.74 km » → 3,74."""
    found = NUMBER.search(str(text or ""))
    if not found:
        return None
    digits = found.group(0)
    digits = digits.replace(",", "") if re.fullmatch(r"-?\d{1,3}(,\d{3})+(\.\d+)?", digits) else digits.replace(",", ".")
    try:
        return float(digits)
    except ValueError:                               # « 1.2.3 » n'est pas un nombre
        return None


def positive(text: Any) -> float | None:
    """Zéro et les négatifs veulent dire « pas encore calculé » (« Sleep Score: 0 », « Recovery: -1% »)."""
    value = number(text)
    return value if value is not None and value > 0 else None


def seconds(text: Any) -> float | None:
    """« 8h 34min (incl. naps) », « 45 min », « 1:15:00 », « 45:10 » → secondes."""
    said = str(text or "")
    if clock := CLOCK.search(said):
        first, second, third = clock.groups()
        return int(first) * 3600 + int(second) * 60 + int(third) if third else int(first) * 60 + int(second)
    hours, minutes = re.search(r"(\d+)\s*h", said, re.I), re.search(r"(\d+)\s*m(?:in|\b)", said, re.I)
    if not hours and not minutes:
        return None
    return (int(hours[1]) * 3600 if hours else 0) + (int(minutes[1]) * 60 if minutes else 0)


def metres(text: Any) -> float | None:
    value = number(text)
    if value is None:
        return None
    return value if re.search(r"\d\s*m\b", str(text)) else value * 1000


def pairs(line: str) -> dict[str, str]:
    """« Duration: 30:16 | Distance: 3.74 km » → {"duration": "30:16", "distance": "3.74 km"}."""
    out = {}
    for part in line.split("|"):
        if found := PAIR.match(part):
            out[" ".join(found[1].lower().split())] = found[2]
    return out


def _of_day(line: str) -> str | None:
    found = DAY.match(line) or DAY_DASHES.match(line)
    return "-".join(found.groups()) if found else None


def blocks(text: str) -> dict[str, dict[str, str]]:
    """Un texte rangé jour par jour : {jour: ses libellés}. Le jour « » porte ce qui est dit avant le premier. Une série de
    mesures à la fin (« Sleep HRV Time Series ») n'est pas un jour : on s'arrête là."""
    out: dict[str, dict[str, str]] = {"": {}}
    day = ""
    for line in text.splitlines():
        if re.search(r"time series", line, re.I):
            break
        if found := _of_day(line):
            day = found
            out.setdefault(day, {})
            continue
        for key, value in pairs(line).items():
            out[day].setdefault(key, value)
    return out


def pick(values: dict[str, str], *names: str) -> str | None:
    """La première valeur connue sous un de ces libellés."""
    return next((values[name] for name in names if name in values), None)


def by_day(text: str) -> Iterator[tuple[str, dict[str, str]]]:
    return ((day, values) for day, values in blocks(text).items() if day)


# Ce que Foulée connaît, qu'elle s'en serve ou non. Un libellé n'est ajouté ici qu'une fois vu avec sa valeur
KNOWN = {
    "seances": {"location", "time window", "duration", "distance", "average pace", "avg pace", "average speed", "avg hr", "average hr",
                "average heart rate", "calories", "labelid", "sporttype"},
    "forme": {"vo2max", "vo2 max", "running vo2max", "running level", "threshold pace", "lactate threshold pace", "threshold heart rate",
              "threshold hr", "lactate threshold heart rate", "5k", "5 km", "5k prediction", "5 km prediction", "10k", "10 km",
              "10k prediction", "10 km prediction", "half marathon", "half marathon prediction", "marathon", "marathon prediction", "note"},
    "recuperation": {"recovery", "level", "estimated full recovery", "time to full recovery", "note"},
    "sommeil": {"sleep score", "daily sleep", "main sleep (asleep)", "main sleep period (incl. awake)", "deep sleep ratio",
                "light sleep ratio", "rem ratio", "rem sleep ratio", "awake ratio", "awake time", "main sleep window",
                "naps total (asleep)", "naps total", "nap window", "sleep metrics scope", "note"},
    "vfc": {"hrv avg", "avg hrv", "hrv", "average", "normal range", "baseline", "evaluation", "assessment", "note"},
    "journee": {"steps", "calories", "exercise", "average stress", "avg stress", "stress", "resting hr", "test rhr", "resting heart rate",
                "hrv baseline", "sleep", "average heart rate", "avg heart rate", "avg hr", "note"},
}


NO_VALUE = re.compile(r"^(no data|n/?a|none|unknown|-+)\.?$", re.I)
NOTHING = re.compile(r"\bno\b[^.:\n]{0,40}\b(data|records?|devices?|workouts?|sessions?|schedule)\b|\bnot available yet\b|:\s*no data\b|"
                     r"\brecovery\s*:\s*-1\s*%", re.I)


def strange(kind: str, text: str) -> list[tuple[str, str]]:
    """Ce que Foulée ne connaît pas encore : [(libellé, sa ligne)], une fois chacun. Un libellé sans valeur n'apprend rien."""
    out: dict[str, str] = {}
    for line in text.splitlines():
        if re.search(r"time series", line, re.I):
            break
        if _of_day(line) or RECORD.match(line):      # le nom d'une séance peut avoir l'air d'un libellé (« Seuil : 3 × 10 »)
            continue
        for part in line.split("|"):
            for key, value in pairs(part).items():
                if key not in KNOWN[kind] and not NO_VALUE.match(value):
                    out.setdefault(key, part.strip())
    return sorted(out.items())


def unknown(kind: str, text: str) -> list[str]:
    """Les libellés que Foulée ne connaît pas, sans leurs valeurs (pour « foulee relais coros verifier »)."""
    return [key for key, _ in strange(kind, text)]


def nothing(text: str) -> bool:
    """COROS dit lui-même qu'il n'a rien de ce genre : pas de montre, pas de nuit, « No data »."""
    return bool(NOTHING.search(text or ""))


# ------------------------------------------------------------------ séances
def _zone():
    try:
        from zoneinfo import ZoneInfo

        return ZoneInfo(os.environ.get("FOULEE_RELAIS_TZ") or "Europe/Paris")
    except Exception:  # base des fuseaux absente
        return None


def local(stamp: float) -> datetime:
    """L'heure du club. COROS ne donne que l'instant ; le fichier de la séance, lui, corrige pour une sortie à l'étranger."""
    return datetime.fromtimestamp(stamp, tz=_zone() or timezone.utc).replace(tzinfo=None)


def records(text: str) -> list[dict]:
    """``querySportRecords`` : une séance par numéro, ses mesures en dessous."""
    out: list[dict] = []
    lines: list[str] = []

    def close() -> None:
        if out and lines:
            whole = "\n".join(lines)
            for line in lines:
                for key, value in pairs(line).items():
                    out[-1]["valeurs"].setdefault(key, value)
            for name, key in (("startTimestamp", "debut"), ("endTimestamp", "fin")):
                if stamp := re.search(rf"{name}\s*[=:]\s*(\d{{9,11}})\b", whole):
                    out[-1][key] = int(stamp[1])
            for name, key in (("LabelId", "id"), ("SportType", "sport")):
                if code := re.search(rf"\b{name}\s*[=:]\s*(\d+)", whole, re.I):
                    out[-1][key] = code[1]
        lines.clear()

    for line in text.splitlines():
        if found := RECORD.match(line):
            close()
            out.append({"titre": found[1].strip(), "date": found[2], "valeurs": {}})
        else:
            lines.append(line)
    close()
    return [r for r in out if r.get("id")]


def activity_row(record: dict) -> dict | None:
    """Une séance de la liste → une ligne de la table ``activities``. Le fichier .fit complète le reste."""
    values = record["valeurs"]
    if not record.get("debut"):
        return None                                  # sans l'heure de départ, elle ne se range nulle part
    code = int(record.get("sport") or 0)
    key = SPORTS.get(code) or re.sub(r"[^a-z]+", "_", record["titre"].lower()).strip("_") or None
    start, duration, sport = local(record["debut"]), seconds(values.get("duration")), normalize_sport(key)
    distance = metres(values.get("distance")) if sport not in ("renfo", "souplesse") else None   # des pas entre deux séries
    label = (values.get("location") or record["titre"]).strip()   # « Location » porte le nom de la séance, pas un lieu
    return {
        "id": f"coros:{record['id']}", "source": "coros", "source_id": str(record["id"]),
        "start_local": start.strftime("%Y-%m-%d %H:%M:%S"),
        "start_utc": datetime.fromtimestamp(record["debut"], tz=timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
        "date": start.strftime("%Y-%m-%d"), "sport": sport, "type_key": key,
        "name": NAMES.get(label.lower(), label)[:120], "duration_s": duration, "moving_s": duration,
        "elapsed_s": float(record["fin"] - record["debut"]) if (record.get("fin") or 0) > record["debut"] else duration,
        "distance_m": distance, "avg_hr": positive(pick(values, "avg hr", "average hr", "average heart rate")),
        "avg_speed": round(distance / duration, 3) if distance and duration else None,
        "calories": positive(values.get("calories")),
    }


# ------------------------------------------------------------------ santé
SLEEP_METRICS = ["sleep_s", "sleep_deep_s", "sleep_light_s", "sleep_rem_s", "sleep_awake_s", "sleep_score", "sleep_start_h",
                 "sleep_end_h", "sleep_mid_h", "nap_s", "sleep_deep_pct", "sleep_light_pct", "sleep_rem_pct"]


def _window(text: str | None) -> tuple[datetime, datetime] | None:
    """« 23:10 - 07:05 » → coucher, lever (deux heures du même jour fictif, le lever après le coucher)."""
    found = CLOCK.findall(text or "")
    if len(found) < 2:
        return None
    (h1, m1, _), (h2, m2, _) = found[0], found[-1]
    if int(h1) > 23 or int(h2) > 23:
        return None
    start, end = datetime(2000, 1, 1, int(h1), int(m1)), datetime(2000, 1, 1, int(h2), int(m2))
    return start, end if end > start else end + timedelta(days=1)


def nights(text: str) -> dict[str, dict[str, float | None]]:
    """``querySleepOverview`` : une nuit par jour de réveil, comme chez Garmin."""
    out = {}
    for day, v in by_day(text):
        asleep = seconds(pick(v, "main sleep (asleep)", "main sleep")) or seconds(v.get("daily sleep"))
        nap = seconds(pick(v, "naps total (asleep)", "naps total")) or None
        if not asleep:                               # « Sleep detail for this day is not available yet »
            if nap:
                out[day] = {"nap_s": nap}
            continue
        awake = seconds(v.get("awake time"))
        shares = {"deep": positive(pick(v, "deep sleep ratio", "deep ratio")), "light": positive(pick(v, "light sleep ratio", "light ratio")),
                  "rem": positive(pick(v, "rem ratio", "rem sleep ratio"))}
        # Les parts sont dites sur la nuit entière, réveils compris, quand COROS donne aussi celle des réveils
        whole = asleep + (awake or 0) if positive(v.get("awake ratio")) else asleep
        parts = {name: whole * share / 100 if share else None for name, share in shares.items()}
        window = _window(pick(v, "main sleep window", "sleep window"))
        out[day] = {
            "sleep_s": asleep, "sleep_awake_s": awake, "sleep_score": positive(v.get("sleep score")), "nap_s": nap,
            **{f"sleep_{name}_s": round(value) if value else None for name, value in parts.items()},
            **{f"sleep_{name}_pct": round(100 * value / asleep) if value else None for name, value in parts.items()},
            "sleep_start_h": clock_hours(window[0], bedtime=True) if window else None,
            "sleep_end_h": clock_hours(window[1]) if window else None,
            "sleep_mid_h": clock_hours(window[0] + (window[1] - window[0]) / 2, bedtime=True) if window else None,
        }
    return out


# Le mot de COROS → le statut que Foulée connaît déjà (celui de Garmin) : 3 équilibrée, 2 haute, 1 basse, 0 très basse
def _status(text: str | None) -> float | None:
    said = (text or "").lower()
    if not said:
        return None
    if re.search(r"(very|significantly|far|much|abnormally) (low|below)|poor", said):
        return 0
    if re.search(r"below|low|reduced|decreas", said):
        return 1
    if re.search(r"above|high|elevat", said):
        return 2
    return 3 if re.search(r"normal|balanced|good|within", said) else None


def hrv(text: str) -> dict[str, dict[str, float | None]]:
    """``querySleepHrv`` : la VFC de chaque nuit, et la zone habituelle quand COROS la connaît (après quelques nuits)."""
    out = {}
    for day, v in by_day(text):
        said = pick(v, "hrv avg", "avg hrv", "hrv", "average")
        value = positive(said)
        if value is None:
            continue
        span = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", v.get("normal range") or "")]
        words = re.split(r"\s[—–-]\s", said or "", maxsplit=1)
        out[day] = {"hrv_night": value, "hrv_bl_low": span[0] if len(span) >= 2 else None, "hrv_bl_high": span[1] if len(span) >= 2 else None,
                    "hrv_status": _status(words[1] if len(words) > 1 else pick(v, "evaluation", "assessment"))}
    return out


DAILY_METRICS = ["steps", "cal_active", "stress_avg", "resting_hr"]


def days(text: str) -> dict[str, dict[str, float | None]]:
    """``queryDailyHealthData`` : pas, calories, stress, FC de repos de chaque jour."""
    out = {}
    for day, v in by_day(text):
        values = {"steps": positive(v.get("steps")), "cal_active": positive(v.get("calories")),
                  "stress_avg": positive(pick(v, "average stress", "avg stress", "stress")),
                  "resting_hr": positive(pick(v, "resting hr", "test rhr", "resting heart rate"))}
        if any(value is not None for value in values.values()):
            out[day] = values
    for line in text.splitlines():                   # l'ancienne forme : « 2026-10-22: 66 bpm »
        if found := DAY_VALUE.match(line):
            out.setdefault(found[1], dict.fromkeys(DAILY_METRICS))["resting_hr"] = float(found[2])
    return out


def _pace(text: str | None) -> int | None:
    """« 4:42 /km » → 282 secondes au kilomètre."""
    clock = CLOCK.search(text or "")
    value = int(clock[1]) * 60 + int(clock[2]) if clock else 0
    return value if 120 <= value <= 900 else None


def fitness(text: str) -> dict[str, float]:
    """``queryEvoLab`` (« overview ») : VO2max, seuil, temps prédits."""
    v: dict[str, str] = {}
    for line in text.splitlines():
        for key, value in pairs(line).items():
            v.setdefault(key, value)
    race = {name: seconds(pick(v, *labels)) for name, labels in {
        "5": ("5k", "5 km", "5k prediction", "5 km prediction"), "10": ("10k", "10 km", "10k prediction", "10 km prediction"),
        "21": ("half marathon", "half marathon prediction"), "42": ("marathon", "marathon prediction")}.items()}
    pace = _pace(pick(v, "threshold pace", "lactate threshold pace"))
    out = {"vo2max": positive(pick(v, "vo2max", "vo2 max", "running vo2max")), "seuil_s_km": pace,
           "seuil_fc": positive(pick(v, "threshold heart rate", "threshold hr", "lactate threshold heart rate")),
           **{f"predit_{name}": value for name, value in race.items()}}
    return {key: float(value) for key, value in out.items() if value}


def recovery(text: str) -> dict[str, float]:
    v = {key: value for line in text.splitlines() for key, value in pairs(line).items()}
    share, hours = positive(v.get("recovery")), seconds(pick(v, "estimated full recovery", "time to full recovery"))
    return {**({"recup_pct": share} if share else {}), **({"recup_h": round(hours / 3600, 1)} if share and hours else {})}


MODEL = re.compile(r"\b(PACE\s?(?:Pro|\d(?:\s?Pro)?)|APEX\s?(?:Pro|\d(?:\s?(?:Pro|42mm|46mm))?)|VERTIX(?:\s?\d\s?S?)?|NOMAD|DURA)\b", re.I)


def device(text: str) -> str | None:
    """La montre du compte : « COROS PACE 3 »."""
    found = MODEL.search(text)
    return f"COROS {' '.join(found[1].split())}" if found else None


# ------------------------------------------------------------------ calendrier
def identifier(text: str, data: Any = None) -> str | None:
    """Le numéro d'une séance du calendrier (« idInPlan »), en texte ou en JSON. Trop long pour un nombre : il reste un texte."""
    for source in (text, json.dumps(data) if data is not None else ""):
        if found := re.search(r"idInPlan[\"']?\s*[:=]\s*[\"']?(\d+)", source or "", re.I):
            return found[1]
    return None


META = re.compile(r"^(=+|-+|training schedule\b.*|to (view|reschedule|move|delete)\b.*|use plan id\b.*|note\b.*|standalone workout\b.*|"
                  r"no (workouts?|training)\b.*|rest day\b.*|(from )?plan\s*:.*|\(.*\))$", re.I)


def schedule(text: str) -> list[dict]:
    """``queryTrainingSchedule`` : les séances prévues, jour par jour. Une séance va de son nom à son numéro."""
    out: list[dict] = []
    day, name, values = None, None, {}

    def close() -> None:
        nonlocal name, values
        if day and name and values.get("idinplan"):
            state = " ".join(str(values.get(k) or "") for k in ("status", "completion status", "state")).lower()
            out.append({"date": day, "id": re.sub(r"\D", "", values["idinplan"]), "titre": name[:200],
                        "distance_m": metres(values.get("distance")), "duree_s": seconds(pick(values, "estimated time", "duration")),
                        "faite": bool(re.search(r"\bcompleted\b|\bdone\b", state)) and "not" not in state})
        name, values = None, {}

    for raw in text.splitlines():
        line = raw.strip()
        found = _of_day(line) or ((m := re.match(r"^\W*(\d{4}-\d{2}-\d{2})\b[^:|]{0,24}:?$", line)) and m[1])
        if found:
            close()
            day = found
            continue
        if not line or META.match(line):
            continue
        said = pairs(line)
        if said and any(key in SCHEDULE_KEYS for key in said):
            values.update({key: value for key, value in said.items() if key not in values})
            continue
        if values.get("idinplan"):                   # celle d'avant a son numéro : ce qui vient est la suivante
            close()
        if name is None:
            name = re.sub(r"^(\d+\.|[-*•])\s+", "", line)
    close()
    return out


SCHEDULE_KEYS = {"idinplan", "distance", "estimated time", "duration", "load", "training load", "plan id", "status", "completion status",
                 "state", "type", "sport", "workout id"}


def course(text: str, data: Any = None) -> dict | None:
    """Le contenu d'une séance prévue (``queryScheduledWorkoutDetails``) : le JSON qui suit « Course JSON: »."""
    if isinstance(data, dict):
        found = data.get("course") or data.get("courseJson") or data
        return found if isinstance(found, dict) and found.get("sections") else None
    start = re.search(r"course\s*json\s*:?\s*", text or "", re.I)
    place = (text or "").find("{", start.end() if start else 0)
    if place < 0:
        return None
    try:
        value, _ = json.JSONDecoder().raw_decode(text[place:])
    except ValueError:
        return None
    return value if isinstance(value, dict) and value.get("sections") else None
