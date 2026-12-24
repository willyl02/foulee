"""Ce qu'il faut à la page « Parcours » pour s'ouvrir remplie : les zones, les parcours gardés, les derniers réglages, mes
allures, et les séances de course prévues dont on peut reprendre la durée."""
from __future__ import annotations

import json
import re
import sqlite3
import statistics
from datetime import date, timedelta
from typing import Any

from .. import appariement, calendrier, db, esquisse
from ..garmin import seances
from . import fraicheur, mes_parcours, recettes, zones
from .demande import AMBIANCES, CHEMINS, PENTES, RAYONS, Demande
from .moteur import ParcoursError

LAST = "parcours_derniere"           # la dernière recherche, gardée pour rouvrir la page avec
# Ses réglages : chacun a sa ligne dans la notice (docs/notice/chapitres/16-parcours.html, un test le vérifie)
KEPT = ("zone_id", "depart", "depart_nom", "arrivee", "arrivee_nom", "distance_m", "minutes", "allure_s", "terrain",
        "part_chemin", "cran_dplus", "dplus_m", "passages", "direction", "eviter_grands_axes", "accepter_doubles",
        "nuit", "pluie", "ambiance", "nouveaute", "chemins", "pente_max", "rayon_m")
AHEAD_DAYS = 14
ALIKE_DAYS = 60                      # jusqu'où chercher une séance du même nom déjà faite
SLOT = re.compile(r"-s\d+-(\d+)-", re.I)   # « 21KM-S8-5-… » : la 5e séance de la semaine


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


def _alike(conn: sqlite3.Connection, title: str, today: date) -> dict | None:
    """Un repère quand la durée n'est pas connue : la dernière séance du même nom que j'ai faite. D'un plan numéroté, plutôt
    la même place dans une semaine d'avant : la 5e séance de la semaine 7 pour la 5e de la semaine 8. Sa durée est celle que la
    montre a suivie (45 min), à défaut le chrono (46 min 48)."""
    name = appariement.norm(esquisse.PLAN_CODE.sub("", title))
    if len(name) < 4:
        return None
    rows = conn.execute("SELECT id, date, name, duration_s FROM activities WHERE sport IN ('course', 'trail') AND date >= ? AND "
                        "duration_s > 300 ORDER BY start_local DESC", ((today - timedelta(days=ALIKE_DAYS)).isoformat(),))
    same = [r for r in rows if f" {appariement.norm(r['name'])}".endswith(f" {name}")]
    slot = SLOT.search(title)
    placed = [r for r in same if slot and (s := SLOT.search(r["name"])) and s.group(1) == slot.group(1)]
    best = next(iter(placed or same), None)
    if best is None:
        return None
    followed = seances.seconds_of(seances.followed(conn, [best["id"]]).get(best["id"]))
    return {"minutes": round((followed or best["duration_s"]) / 60), "date": best["date"]}


def planned(conn: sqlite3.Connection, today: date) -> list[dict]:
    """Les séances de course à venir : leur clé (pour y attacher un parcours), leur durée ou leur distance si le calendrier
    la donne, sinon un repère."""
    end = today + timedelta(days=AHEAD_DAYS)
    keys = {r["id"]: calendrier.event_key(r) for r in conn.execute("SELECT * FROM calendar_events WHERE date BETWEEN ? AND ?",
                                                                   (today.isoformat(), end.isoformat()))}
    out = []
    for p in calendrier.plan(conn, today, end, today):
        if (p["type"] != "seance" or p["sport"] not in ("course", "trail") or p["statut"] not in ("a_venir", "aujourdhui")
                or p.get("sortie") or p["id"] not in keys):
            continue
        out.append({"cle": keys[p["id"]], **{k: p[k] for k in ("date", "titre", "minutes", "distance_m")},
                    "repere": None if p["minutes"] or p["distance_m"] else _alike(conn, p["titre"], today)})
    return out


def last(conn: sqlite3.Connection, today: date | None = None) -> dict | None:
    """Les réglages de la dernière recherche ; la nuit et la pluie d'hier ne disent rien d'aujourd'hui."""
    try:
        value = json.loads(db.get_meta(conn, LAST) or "null")
    except ValueError:
        return None
    if not isinstance(value, dict):
        return None
    if value.pop("le", None) != (today or date.today()).isoformat():
        value = {k: v for k, v in value.items() if k not in ("nuit", "pluie")}
    return value


def page(conn: sqlite3.Connection, today: date | None = None) -> dict:
    today = today or date.today()
    fraicheur.update(conn, today)
    kept = zones.liste(conn)
    return {"zones": kept, "habituelle": None if kept else zones.habitual(conn, today), "evites": zones.avoided(conn),
            "lieux": recettes.lieux(conn), "recettes": recettes.recettes(conn),
            "parcours": mes_parcours.liste(conn), "derniere": last(conn, today), "allures": paces(conn),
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


def _choices(raw: Any, allowed: tuple) -> tuple:
    return tuple(x for x in allowed if x in raw) if isinstance(raw, list) else ()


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
        distance_m=_number(raw.get("distance_m"), 0, 1e6, "Distance"),
        part_chemin=_number(raw.get("part_chemin", 0.5), 0, 1, "Part de chemin"),
        cran_dplus=int(_number(raw.get("cran_dplus", 3), 1, 5, "Dénivelé")),
        dplus_m=_number(raw["dplus_m"], 0, 5000, "D+ en mètres") if raw.get("dplus_m") is not None else None,
        passages=[one(p) for p in stops],
        direction=_number(raw["direction"], 0, 360, "Direction") if raw.get("direction") is not None else None,
        eviter_grands_axes=raw.get("eviter_grands_axes") is not False, accepter_doubles=raw.get("accepter_doubles") is True,
        nuit=raw.get("nuit") is True, pluie=raw.get("pluie") is True, ambiance=_choices(raw.get("ambiance"), AMBIANCES),
        nouveaute=int(_number(raw.get("nouveaute", 3), 1, 5, "Nouveauté")),
        chemins=raw["chemins"] if raw.get("chemins") in CHEMINS else "tous",
        pente_max=_number(raw["pente_max"], *PENTES, "Pente maximale") if raw.get("pente_max") is not None else None,
        rayon_m=_number(raw["rayon_m"], *RAYONS, "Rester près") if raw.get("rayon_m") is not None else None)
    wanted.check()
    kept = {"le": date.today().isoformat(), **{k: raw.get(k) for k in KEPT if raw.get(k) is not None}}
    db.set_meta(conn, LAST, json.dumps(kept, ensure_ascii=False)[:8000])
    return wanted
