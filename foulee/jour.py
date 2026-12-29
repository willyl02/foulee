"""« Ma séance du jour », en haut de l'Accueil : rien de prévu, la prochaine séance ; avant, ce qui est prévu, le verdict de la
nuit en une phrase, le meilleur créneau selon le poste et la météo ; après, le prévu face au fait et le ressenti.

La météo vient d'Open-Meteo (gratuit, sans clé) : la position envoyée est arrondie à 0,1° (une dizaine de
kilomètres), prise au départ de la dernière sortie en extérieur ; la réponse est gardée une heure.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date, datetime, timedelta

import requests

from . import analysis, calendrier, config, db, etapes, metrics, objectifs, renfo_catalogue, schedule

FORECAST = "https://api.open-meteo.com/v1/forecast"
CACHE_KEY = "meteo_cache"
CACHE_MINUTES = 60
DAY_START, DAY_END = 6, 21  # créneaux proposés de 6 h à 21 h (début de séance)
FOOT = ("course", "trail")
MAX_NOTE = 500
NEXT_DAYS = 21              # jusqu'où chercher la prochaine séance
REST = ("rest", "warmup", "cooldown", "recovery")  # étapes d'une séance suivie sur la montre qui ne sont pas des fractions
EFFORT_PCT = 75             # % de VMA : en dessous, c'est de l'endurance, son allure n'est pas un but
NEAR = 0.9                  # sans étapes : un tour couru à moins de 90 % de la vitesse prévue est un échauffement ou une récup


class DayError(ValueError):
    pass


# ------------------------------------------------------------------ verdict et conseil
def advice(verdict: str | None, planned: list[dict], done: int = 0) -> dict:
    """Une phrase, pas six chiffres : feu vert, doucement ou repos, selon la nuit et ce qu'il reste à faire."""
    if done and not planned:  # « Vas-y » restait affiché toute la soirée, la séance faite
        return {"niveau": "fait", "titre": "C'est fait, bravo" if done == 1 else f"{done} séances faites, bravo",
                "texte": "Place à la récup : mange, bois, et une bonne nuit."}
    if any(p.get("type") == "course" for p in planned):  # on ne décale pas une course, et ce n'est plus le moment d'alléger
        text = {"bon": "Bien récupéré : pars à ton allure, et profite.",
                "moyen": "Récupération correcte : pars prudemment, tu accéléreras ensuite.",
                "alerte": "La nuit a été courte, c'est fréquent avant une course : pars prudemment, et écoute tes sensations."}
        return {"niveau": "feu" if verdict == "bon" else "doucement" if verdict else None, "titre": "C'est le jour de ta course",
                "texte": text.get(verdict or "", "Pars à ton allure, et profite.")}
    hard = any((b.get("pct_vma") or 0) >= 88 or (b.get("zone_fc") or 0) >= 4
               for p in planned for b in p.get("blocs") or [])
    if verdict == "alerte":
        if hard:
            return {"niveau": "repos", "titre": "Allège la séance",
                    "texte": "Ta nuit n'a pas suffi : remplace l'intensité par un footing facile, ou décale la séance à demain."}
        return {"niveau": "repos", "titre": "Journée facile", "texte": "Ta nuit n'a pas suffi : reste en endurance, ou repose-toi."}
    if verdict == "moyen":
        return {"niveau": "doucement", "titre": "Vas-y, sans forcer",
                "texte": "Fais la séance, mais garde de la marge sur les allures et écoute tes sensations."
                if hard else "Une séance tranquille passe très bien aujourd'hui."}
    if verdict == "bon":
        return {"niveau": "feu", "titre": "Feu vert", "texte": "Bien récupéré : la séance peut se faire comme prévu."}
    return {"niveau": None, "titre": "Pas encore de mesures de la nuit", "texte": "Synchronise ta montre pour le verdict du jour."}


# ------------------------------------------------------------------ la journée
def _feel(conn: sqlite3.Connection, activity_id: str) -> dict | None:
    row = conn.execute("SELECT * FROM ressentis WHERE activity_id = ?", (activity_id,)).fetchone()
    if row is None:
        return None
    feel = {"rpe": row["rpe"], "note": row["note"], "envoye_le": row["envoye_le"]}
    if row["envoye_le"] and row["modifie_le"] > row["envoye_le"]:
        feel["a_renvoyer"] = True                    # changé depuis : son coach a encore l'ancien
    return feel


def _ready(conn: sqlite3.Connection, day: date) -> dict[int, dict]:
    """{séance prévue : les parcours préparés pour elle la veille, et la clé qui les ouvre}."""
    from .parcours import prets                      # ici : la page « Parcours » se sert déjà de ce module

    found = prets.apercus(conn, day)
    rows = conn.execute("SELECT * FROM calendar_events WHERE date = ?", (day.isoformat(),)) if found else []
    return {r["id"]: {"cle": key, "parcours": found[key]} for r in rows if (key := calendrier.event_key(r)) in found}


def _planned(conn: sqlite3.Connection, settings: dict, start: date, end: date, rows: list | None = None) -> list[dict]:
    """Les séances et les courses prévues : celles du calendrier, et les objectifs qui n'y sont pas (une course notée seulement
    dans Foulée est une course quand même). Une course passe devant les autres séances de son jour."""
    plan = objectifs.with_goals(conn, settings, calendrier.plan(conn, start, end, activities=rows), start, end)
    plan = [{**p, "renfo": renfo_catalogue.with_anim(p["renfo"])} if p.get("renfo") else p for p in plan]
    return sorted((p for p in plan if p["type"] != "autre"), key=lambda p: (p["date"], p["type"] != "course"))


def _next(conn: sqlite3.Connection, settings: dict, day: date) -> dict | None:
    """La prochaine séance (ou course) après ce jour, dans les trois semaines."""
    coming = _planned(conn, settings, day + timedelta(days=1), day + timedelta(days=NEXT_DAYS))
    return {k: coming[0].get(k) for k in ("date", "titre", "type", "sport", "minutes")} if coming else None


def efforts(conn: sqlite3.Connection, activity: sqlite3.Row, planned: dict | None, vma: float | None) -> dict | None:
    """Les fractions d'une séance faite, bout à bout : ce qui se met en face de « 3 × 2 km à 4:42 ». Rien quand ça ne se
    compare pas : pas de VMA, plusieurs allures prévues, de l'endurance, ou un contenu deviné du nom de la séance."""
    if not planned or not vma or planned.get("esquisse_approchee") or activity["sport"] not in FOOT:
        return None
    pcts = {b.get("pct_vma") for b in planned.get("blocs") or [] if b.get("genre") == "corps"}
    pct = pcts.pop() if len(pcts) == 1 else None
    if not pct or pct < EFFORT_PCT:
        return None
    laps = [lap for lap in conn.execute("SELECT duration_s, distance_m, intensity FROM laps WHERE activity_id = ?",
                                        (activity["id"],)) if lap["duration_s"] and lap["distance_m"]]
    if any(lap["intensity"] in REST for lap in laps):
        laps = [lap for lap in laps if lap["intensity"] not in REST]
    else:
        floor = NEAR * vma * pct / 100 / 3.6
        laps = [lap for lap in laps if lap["distance_m"] / lap["duration_s"] >= floor]
    meters, seconds = sum(lap["distance_m"] for lap in laps), sum(lap["duration_s"] for lap in laps)
    return {"distance_m": round(meters), "duree_s": round(seconds), "vitesse": round(meters / seconds, 3)} if laps else None


def day_page(conn: sqlite3.Connection, settings: dict, day: date | None = None) -> dict:
    day = day or date.today()
    rows = analysis.fetch_activities(conn, day, day)
    planned = _planned(conn, settings, day, day, rows)
    vma = settings.get("vma_kmh") or None
    form = analysis.day_form(conn, day, settings)
    hrp = analysis.hr_profile(conn, settings) if rows else None
    from .parcours import passages                   # ici : la page « Parcours » se sert déjà de ce module

    done, routes = [], passages.suivis(conn, day, day)
    for r in rows:
        answers = next((p for p in planned if p.get("seance_id") == r["id"]), None)
        steps = etapes.of(conn, r, answers, vma)
        done.append({"id": r["id"], "nom": r["name"], "sport": r["sport"], "sport_label": metrics.SPORTS.get(r["sport"], r["sport"]),
                     "heure": (r["start_local"] or "")[11:16] or None,
                     "distance_km": round((r["distance_m"] or 0) / 1000, 2) or None,
                     "duree": metrics.fmt_duration(r["moving_s"] or r["duration_s"]),
                     "duree_s": r["moving_s"] or r["duration_s"],
                     "fc_moy": round(r["avg_hr"]) if r["avg_hr"] else None,
                     "allure": metrics.fmt_pace(r["avg_speed"]) if r["avg_speed"] and r["sport"] in FOOT else None,
                     "prevue": answers["id"] if answers else None, "etapes": steps and {k: v for k, v in steps.items() if k != "visees"},
                     "efforts": None if steps else efforts(conn, r, answers, vma),
                     "zones_fc": analysis.zone_tables(hrp, r).get("fc"),  # temps par zone FC (ou None)
                     "parcours": routes.get(r["id"]), "ressenti": _feel(conn, r["id"])})
    ready = _ready(conn, day)
    for p in planned:
        if p["statut"] != "fait" and not p.get("parcours"):
            p["prets"] = ready.get(p["id"])
    plan = schedule.Schedule.of(settings).day(day)
    todo = [p for p in planned if p["statut"] != "fait"]
    return {"date": day.isoformat(), "poste": plan, "vma": vma,
            "forme": {"verdict": form.get("verdict"), "resume": form.get("resume")},
            "conseil": advice(form.get("verdict"), todo, len(done)),
            "prevues": planned, "faites": done, "prochaine": None if todo else _next(conn, settings, day)}


# ------------------------------------------------------------------ météo et créneau
def _place(conn: sqlite3.Connection) -> tuple[float, float] | None:
    row = conn.execute("SELECT start_lat, start_lon FROM activities WHERE start_lat IS NOT NULL AND start_lon IS NOT "
                       "NULL AND date >= ? ORDER BY start_local DESC LIMIT 1",
                       ((date.today() - timedelta(days=90)).isoformat(),)).fetchone()
    if not row:
        return None
    return round(row["start_lat"], 1), round(row["start_lon"], 1)


def _forecast(lat: float, lon: float) -> dict:
    # huit jours pour les séances à venir ; trois en arrière, pour savoir si les chemins sont détrempés (« Parcours »)
    params = {"latitude": lat, "longitude": lon, "timezone": "auto", "forecast_days": 8, "past_days": 3,
              "hourly": "temperature_2m,apparent_temperature,precipitation_probability,precipitation,wind_speed_10m,"
                        "weather_code,is_day"}
    response = requests.get(FORECAST, params=params, timeout=10)
    response.raise_for_status()
    return response.json()


def weather(conn: sqlite3.Connection, day: date) -> dict | None:
    """Les heures de la journée (température, pluie, vent, jour ou nuit), ou None sans position ni réseau."""
    if config.is_demo():
        return _demo_weather(day)
    data = _data(conn)
    return _hours(data, day) if data else None


def rain_before(conn: sqlite3.Connection, day: date, hour: int, days: int = 3) -> float | None:
    """Les millimètres tombés (ou annoncés) dans les jours d'avant cette heure-là ; None : on ne sait pas."""
    data = None if config.is_demo() else _data(conn)
    hourly = (data or {}).get("hourly") or {}
    end = f"{day.isoformat()}T{hour:02d}:00"
    start = f"{(day - timedelta(days=days)).isoformat()}T{hour:02d}:00"
    fallen = [mm for stamp, mm in zip(hourly.get("time") or [], hourly.get("precipitation") or []) if start <= stamp < end]
    if len(fallen) < 24 * days or any(mm is None for mm in fallen):     # une partie de la période manque : pas de chiffre
        return None
    return round(sum(fallen), 1)


def _data(conn: sqlite3.Connection) -> dict | None:
    """La réponse d'Open-Meteo pour le coin où il court, gardée une heure."""
    place = _place(conn)
    if place is None:
        return None
    key = f"{place[0]},{place[1]},8j"                # la prévision de 2 jours gardée d'avant ne se relit pas
    try:
        cached = json.loads(db.get_meta(conn, CACHE_KEY) or "{}")
    except ValueError:
        cached = {}
    fresh = cached.get("cle") == key and cached.get("le") and \
        datetime.fromisoformat(cached["le"]) > datetime.now() - timedelta(minutes=CACHE_MINUTES)
    data = cached.get("donnees") if fresh else None
    if data is None:
        try:
            data = _forecast(*place)
        except (requests.RequestException, ValueError):
            data = cached.get("donnees") if cached.get("cle") == key else None  # hors ligne : la dernière lue
            if data is None:
                return None
        else:
            try:
                db.set_meta(conn, CACHE_KEY, json.dumps({"cle": key, "le": datetime.now().isoformat(timespec="seconds"),
                                                         "donnees": data}))
            except sqlite3.Error:
                pass
    return data


def _hours(data: dict, day: date) -> dict | None:
    hourly = data.get("hourly") or {}
    times = hourly.get("time") or []
    out = []
    for i, stamp in enumerate(times):
        if not stamp.startswith(day.isoformat()):
            continue
        hour = int(stamp[11:13])
        row = {k: (hourly.get(k) or [None] * len(times))[i] for k in
               ("temperature_2m", "apparent_temperature", "precipitation_probability", "precipitation", "wind_speed_10m",
                "weather_code", "is_day")}
        out.append({"heure": hour, "temp": row["temperature_2m"], "ressentie": row["apparent_temperature"],
                    "pluie_pct": row["precipitation_probability"], "pluie_mm": row["precipitation"],
                    "vent": row["wind_speed_10m"], "code": row["weather_code"], "jour": bool(row["is_day"])})
    if not out:
        return None
    return {"heures": out, "source": "Open-Meteo", "lien": "https://open-meteo.com/"}


def _demo_weather(day: date) -> dict:
    hours = []
    for h in range(24):
        hours.append({"heure": h, "temp": round(4 + 6 * max(0, 1 - abs(h - 15) / 9), 1), "ressentie": round(2 + 6 * max(0, 1 - abs(h - 15) / 9), 1),
                      "pluie_pct": 70 if 7 <= h <= 10 else 20 if h < 13 else 5, "pluie_mm": 0.6 if 7 <= h <= 10 else 0,
                      "vent": 14 if h < 12 else 8, "code": 61 if 7 <= h <= 10 else 3 if h < 14 else 1, "jour": 8 <= h <= 17})
    return {"heures": hours, "source": "Open-Meteo (démo)", "lien": "https://open-meteo.com/"}


def _busy(plan: dict) -> list[tuple[float, float]]:
    """Heures prises par le travail (avec 1 h pour s'y rendre et souffler), en heures décimales."""
    if not plan.get("debut") or not plan.get("fin"):
        return []
    start = int(plan["debut"][:2]) + int(plan["debut"][3:]) / 60 - 1
    end = int(plan["fin"][:2]) + int(plan["fin"][3:]) / 60 + 1
    return [(start, end)] if end > start else [(start, 24), (0, end)]  # poste de nuit


def best_slot(plan: dict, hours: list[dict] | None, minutes: int | None, now: datetime | None = None,
              day: date | None = None) -> dict | None:
    """Le meilleur moment pour courir : hors du travail, de 6 h à 21 h, le moins de pluie, de vent et de nuit."""
    now = now or datetime.now()
    day = day or now.date()
    length = max(1, -(-int(minutes or 60) // 60))
    busy = _busy(plan)
    by_hour = {h["heure"]: h for h in hours or []}
    best = None
    for start in range(DAY_START, DAY_END + 1):
        if day == now.date() and start < now.hour + (1 if now.minute > 30 else 0):
            continue
        span = [start + i for i in range(length)]
        if any(a < h + 1 and h < b for h in span for a, b in busy):
            continue
        cost = 0.0
        for h in span:
            w = by_hour.get(h)
            if not w:
                continue
            cost += (w["pluie_pct"] or 0) / 10 + max(0, (w["vent"] or 0) - 15) / 5
            temp = w["ressentie"] if w["ressentie"] is not None else w["temp"]
            if temp is not None:
                cost += max(0, 5 - temp) / 2 + max(0, temp - 24) / 1.5
            cost += 0 if w["jour"] else 3
        if best is None or cost < best[0] - 0.01:
            best = (cost, start, span)
    if best is None:
        return None
    _, start, span = best
    weather_hours = [by_hour[h] for h in span if h in by_hour]
    why = []
    if plan.get("debut") and plan.get("fin"):
        why.append(f"après ton poste ({plan['debut']}–{plan['fin']})" if start >= int(plan["fin"][:2])
                   else f"avant ton poste ({plan['debut']}–{plan['fin']})")
    if weather_hours:
        rain = max(h["pluie_pct"] or 0 for h in weather_hours)
        temps = [h["temp"] for h in weather_hours if h["temp"] is not None]
        why.append("sans pluie annoncée" if rain < 20 else f"{rain} % de risque de pluie")
        if temps:
            why.append(f"{round(min(temps))} à {round(max(temps))} °C" if round(min(temps)) != round(max(temps))
                       else f"{round(temps[0])} °C")
        if not all(h["jour"] for h in weather_hours):
            why.append("à la frontale")
    return {"debut": f"{start:02d}:00", "fin": f"{(start + length) % 24:02d}:00", "raison": ", ".join(why)}


def weather_page(conn: sqlite3.Connection, settings: dict, day: date | None = None) -> dict:
    day = day or date.today()
    plan = schedule.Schedule.of(settings).day(day)
    rows = analysis.fetch_activities(conn, day, day)
    planned = [p for p in _planned(conn, settings, day, day, rows) if p["statut"] != "fait"]
    minutes = max((p.get("minutes") or 0 for p in planned), default=0) or None
    data = weather(conn, day)
    return {"meteo": data, "creneau": best_slot(plan, data["heures"] if data else None, minutes, day=day) if planned
            or not rows else None}


# ------------------------------------------------------------------ ressenti
def save_feel(conn: sqlite3.Connection, activity_id: str, payload: dict) -> dict:
    if not conn.execute("SELECT 1 FROM activities WHERE id = ?", (activity_id,)).fetchone():
        raise DayError("Séance introuvable.")
    rpe = payload.get("rpe")
    if rpe not in (None, ""):
        try:
            rpe = int(rpe)
        except (TypeError, ValueError):
            raise DayError("Ressenti : une note de 1 à 10.") from None
        if not 1 <= rpe <= 10:
            raise DayError("Ressenti : une note de 1 à 10.")
    else:
        rpe = None
    note = " ".join(str(payload.get("note") or "").split())[:MAX_NOTE] or None
    conn.execute("INSERT INTO ressentis(activity_id, rpe, note, modifie_le) VALUES (?,?,?,?) ON CONFLICT(activity_id) "
                 "DO UPDATE SET rpe = excluded.rpe, note = excluded.note, modifie_le = excluded.modifie_le "
                 "WHERE rpe IS NOT excluded.rpe OR note IS NOT excluded.note",
                 (activity_id, rpe, note, db.now_iso()))
    return _feel(conn, activity_id) or {}


def mark_sent(conn: sqlite3.Connection, activity_id: str) -> None:
    conn.execute("UPDATE ressentis SET envoye_le = ? WHERE activity_id = ?", (db.now_iso(), activity_id))


def coach_text(conn: sqlite3.Connection, activity_id: str) -> str:
    """Le mot pour le coach : la séance, le ressenti et la note."""
    row = conn.execute("SELECT * FROM activities WHERE id = ?", (activity_id,)).fetchone()
    feel = _feel(conn, activity_id) or {}
    if row is None:
        raise DayError("Séance introuvable.")
    parts = [f"Séance du {date.fromisoformat(row['date']).strftime('%d/%m')} : {row['name'] or 'séance'}"]
    figures = []
    if row["distance_m"]:
        figures.append(f"{row['distance_m'] / 1000:.1f} km".replace(".", ","))
    if row["duration_s"]:
        figures.append(metrics.fmt_duration(row["moving_s"] or row["duration_s"]))
    if figures:
        parts[0] += f" ({', '.join(figures)})"
    if feel.get("rpe"):
        parts.append(f"Ressenti : {feel['rpe']}/10")
    if feel.get("note"):
        parts.append(feel["note"])
    return "\n".join(parts)

