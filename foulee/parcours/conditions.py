"""Les conditions de la sortie : nuit, chemins détrempés, chaleur, chasse. Foulée connaît le jour, l'heure et la météo ; il dit
ce qui va avec, le coureur accepte ou non.

Le soleil se calcule ici (à deux minutes près), sans rien demander à personne ; la pluie vient de la météo de « Ma séance du jour »."""
from __future__ import annotations

import math
import sqlite3
from collections.abc import Sequence
from datetime import date, datetime, timedelta, timezone

from .. import jour, schedule

DUSK_MIN = 25                # le crépuscule : on y voit encore une demi-heure après le coucher, un peu moins sous les arbres
WET_MM, WET_WARM_MM = 8, 18  # la pluie de trois jours qui laisse de la boue ; plus quand il fait chaud, ça sèche
WARM, HOT = 18, 26
USUAL_HOUR = 18


def soleil(lat: float, lon: float, day: date) -> tuple[datetime, datetime] | None:
    """Le lever et le coucher, à l'heure d'ici ; None : le soleil ne se couche pas, ou ne se lève pas."""
    n = day.timetuple().tm_yday
    turn = 2 * math.pi / 365 * (n - 1)               # la Terre sur son tour, en radians
    delay = 229.18 * (0.000075 + 0.001868 * math.cos(turn) - 0.032077 * math.sin(turn) - 0.014615 * math.cos(2 * turn)
                      - 0.040849 * math.sin(2 * turn))                                    # l'équation du temps, en minutes
    tilt = (0.006918 - 0.399912 * math.cos(turn) + 0.070257 * math.sin(turn) - 0.006758 * math.cos(2 * turn)
            + 0.000907 * math.sin(2 * turn) - 0.002697 * math.cos(3 * turn) + 0.00148 * math.sin(3 * turn))
    here = math.radians(lat)
    angle = (math.cos(math.radians(90.833)) - math.sin(here) * math.sin(tilt)) / (math.cos(here) * math.cos(tilt))
    if not -1 <= angle <= 1:
        return None
    half = 4 * math.degrees(math.acos(angle))        # la moitié du jour, en minutes
    noon = datetime(day.year, day.month, day.day, tzinfo=timezone.utc) + timedelta(minutes=720 - 4 * lon - delay)
    return tuple((noon + timedelta(minutes=side * half)).astimezone() for side in (-1, 1))


def chasse(day: date) -> bool:
    """Un week-end de chasse : de l'ouverture (un dimanche de septembre, selon le département) à la fin février."""
    first = date(day.year, 9, 1)
    opening = first + timedelta(days=(6 - first.weekday()) % 7 + 7)      # le deuxième dimanche, d'ordinaire
    return day.weekday() >= 5 and (day >= opening or day.month <= 2)


def _hour(raw: datetime) -> str:
    return f"{raw.hour} h {raw.minute:02d}"


def conditions(conn: sqlite3.Connection, settings: dict, place: Sequence[float] | None, day: date | None = None,
               hour: int | None = None, minutes: int | None = None, now: datetime | None = None) -> dict:
    """{"jour", "heure", "conseils": [{"cle", "texte"}]} : ce qui se coche pour cette sortie. Sans ``hour``, l'heure est
    celle du meilleur créneau du jour (« Ma séance du jour »), et le coureur peut en changer."""
    now = now or datetime.now()
    day = day or (now.date() if now.hour < 20 else now.date() + timedelta(days=1))
    weather = jour.weather(conn, day)
    hours = (weather or {}).get("heures")
    if hour is None:
        slot = jour.best_slot(schedule.Schedule.of(settings).day(day), hours, minutes, now=now, day=day)
        hour = int(slot["debut"][:2]) if slot else USUAL_HOUR
    out = []
    start = datetime(day.year, day.month, day.day, hour).astimezone()
    end = start + timedelta(minutes=minutes or 60)
    sun = soleil(place[0], place[1], day) if place else None
    if sun:
        if end > sun[1] + timedelta(minutes=DUSK_MIN):
            out.append({"cle": "nuit", "texte": f"il fera nuit (le soleil se couche à {_hour(sun[1])})"})
        elif start < sun[0] - timedelta(minutes=DUSK_MIN):
            out.append({"cle": "nuit", "texte": f"il fera encore nuit (le soleil se lève à {_hour(sun[0])})"})
    now_there = next((h for h in hours or [] if h["heure"] == hour), None)
    heat = (now_there or {}).get("temp")
    rain = jour.rain_before(conn, day, hour)
    if rain is not None and rain >= (WET_WARM_MM if heat is not None and heat >= WARM else WET_MM):
        out.append({"cle": "pluie", "texte": f"{round(rain)} mm de pluie en trois jours"})
    if heat is not None and heat >= HOT:
        out.append({"cle": "foret", "texte": f"{round(heat)} °C : de l'ombre en forêt"})
    elif chasse(day):
        out.append({"cle": "sans_bois", "texte": "week-end de chasse"})
    return {"jour": day.isoformat(), "heure": hour, "conseils": out}
