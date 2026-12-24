"""Ce qu'il faut à la page « Parcours » pour s'ouvrir remplie : les zones, les parcours gardés, les derniers réglages, mes
allures, et les séances de course prévues dont on peut reprendre la durée."""
from __future__ import annotations

import json
import sqlite3
import statistics
from datetime import date, timedelta
from typing import Any

from .. import appariement, calendrier, db
from . import fraicheur, mes_parcours, zones
from .generateur import Demande
from .moteur import ParcoursError

LAST = "parcours_derniere"           # les réglages de la dernière recherche
AHEAD_DAYS = 14


def paces(conn: sqlite3.Connection) -> dict[str, int | None]:
    """L'allure réelle (secondes par km) médiane des dix dernières sorties, sur route et en trail."""
    out: dict[str, int | None] = {}
    for sport in ("course", "trail"):
        rows = conn.execute("SELECT distance_m, COALESCE(moving_s, duration_s) AS s FROM activities WHERE sport = ? AND "
                            "distance_m > 2000 AND COALESCE(moving_s, duration_s) > 0 ORDER BY start_local DESC LIMIT 10",
                            (sport,)).fetchall()
        values = [r["s"] / r["distance_m"] * 1000 for r in rows]
        out[sport] = round(statistics.median(values)) if values else None
    return out


def planned(conn: sqlite3.Connection, today: date) -> list[dict]:
    """Les séances de course à venir, avec la durée qu'annoncent leurs blocs."""
    vma = db.get_settings(conn).get("vma_kmh") or None
    out = []
    for p in calendrier.plan(conn, today, today + timedelta(days=AHEAD_DAYS), today):
        if p["type"] != "seance" or p["sport"] not in ("course", "trail") or p["statut"] not in ("a_venir", "aujourdhui"):
            continue
        minutes = round(appariement.estimated_minutes(p["blocs"], vma)) if p.get("blocs") else None
        out.append({"date": p["date"], "titre": p["titre"], "minutes": minutes or None})
    return out


def last(conn: sqlite3.Connection) -> dict | None:
    try:
        value = json.loads(db.get_meta(conn, LAST) or "null")
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def page(conn: sqlite3.Connection, today: date | None = None) -> dict:
    today = today or date.today()
    fraicheur.update(conn, today)
    kept = zones.liste(conn)
    return {"zones": kept, "habituelle": None if kept else zones.habitual(conn, today), "evites": zones.avoided(conn),
            "parcours": mes_parcours.liste(conn), "derniere": last(conn), "allures": paces(conn),
            "seances": planned(conn, today),
            "traces": conn.execute("SELECT COUNT(*) FROM parcours_cases_vues").fetchone()[0]}


def _number(value: Any, low: float, high: float, what: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError):
        number = float("nan")
    if not low <= number <= high:
        raise ParcoursError(f"{what} : choisis une valeur entre {low:g} et {high:g}.")
    return number


def read_request(conn: sqlite3.Connection, raw: dict) -> Demande:
    """La demande qu'envoie la page, contrôlée ; et gardée, pour rouvrir la page avec."""
    zone = zones.clean(raw.get("zone"))
    if not raw.get("depart"):
        raise ParcoursError("Choisis d'abord un point de départ.")
    one = lambda p: tuple(zones._point(p))  # noqa: E731
    stops = raw.get("passages") or []
    if not isinstance(stops, list) or len(stops) > 5:
        raise ParcoursError("Cinq lieux où passer au plus.")
    wanted = Demande(
        depart=one(raw["depart"]), arrivee=one(raw["arrivee"]) if raw.get("arrivee") else None,
        zone=[tuple(p) for p in zone["contour"]], interdits=[[tuple(p) for p in a] for a in zone["interdits"]],
        evites=[(e["lat"], e["lon"]) for e in zones.avoided(conn)],
        distance_m=_number(raw.get("distance_m"), 1000, 60_000, "Distance en mètres"),
        part_chemin=_number(raw.get("part_chemin", 0.5), 0, 1, "Part de chemin"),
        cran_dplus=int(_number(raw.get("cran_dplus", 3), 1, 5, "Dénivelé")),
        dplus_m=_number(raw["dplus_m"], 0, 5000, "D+ en mètres") if raw.get("dplus_m") is not None else None,
        passages=[one(p) for p in stops],
        direction=_number(raw["direction"], 0, 360, "Direction") if raw.get("direction") is not None else None,
        eviter_grands_axes=raw.get("eviter_grands_axes") is not False, accepter_doubles=raw.get("accepter_doubles") is True)
    wanted.check()
    kept = {k: raw.get(k) for k in ("zone_id", "depart", "depart_nom", "arrivee", "arrivee_nom", "distance_m", "minutes",
                                    "allure_s", "terrain", "part_chemin", "cran_dplus", "dplus_m", "passages", "direction",
                                    "eviter_grands_axes", "accepter_doubles") if raw.get(k) is not None}
    db.set_meta(conn, LAST, json.dumps(kept, ensure_ascii=False)[:8000])
    return wanted
