"""Un parcours sur la montre, par la Courses API de Garmin : la voisine de celle des séances, dans le même programme et
avec la même appli. Le coureur l'autorise par l'interrupteur « Courses » de la page d'accord.

Garmin ne range pas un parcours à une date : il arrive dans le menu Parcours de la montre dès sa prochaine synchro. Le
relais n'en garde que le numéro, pour le remplacer ou le retirer."""
from __future__ import annotations

import logging
import re
import sqlite3
from typing import Any

from ..parcours import geo
from ..parcours.mes_parcours import read_trace
from ..parcours.moteur import ParcoursError
from . import club, garmin, store
from .garmin import GarminError, NeedLink

PERMISSION = "COURSE_IMPORT"
PATH = "/training-api/courses/v1/course"
STEP_M = 95                  # Garmin veut un point tous les 100 m au plus
MAX_POINTS = 10_000

log = logging.getLogger("foulee.relais.garmin")


def _call(conn: sqlite3.Connection, account_id: int, method: str, path: str, body: Any = None) -> tuple[int, Any]:
    """Un appel ; jeton renouvelé une fois. Un refus ne délie pas la montre : les séances, elles, passent toujours."""
    status, data = garmin._api(method, path, garmin._access(conn, account_id), body)
    if status == 401:
        status, data = garmin._api(method, path, garmin._access(conn, account_id, force=True), body)
    return status, data


def read(payload: Any) -> tuple[str, str, Any, str | None]:
    """Un parcours envoyé par l'espace du membre, contrôlé : (sa clé, son nom, son tracé, son sport)."""
    raw = payload if isinstance(payload, dict) else {}
    key = str(raw.get("cle") or "")
    name = club._txt(raw.get("nom"), 80)
    if not re.fullmatch(r"p[0-9a-f]{12}", key) or not name:
        raise GarminError("Parcours illisible.")
    points = raw.get("points")
    try:
        trace = read_trace({"points": points, "sol": "i" * (len(points) - 1) if isinstance(points, list) else ""})
    except ParcoursError as exc:
        raise GarminError(str(exc)) from None
    return key, name, trace, raw.get("sport")


def _course(payload: Any) -> tuple[str, dict]:
    key, name, trace, sport = read(payload)
    dense = geo.dense(trace.points, STEP_M)
    if len(dense) > MAX_POINTS:
        raise GarminError("Ce parcours est trop long pour la montre.")
    measures = trace.mesures()
    return key, {
        "courseName": name, "description": "Créé avec Foulée. Carte : © OpenStreetMap",
        "distance": round(measures["distance_m"], 1), "elevationGain": round(measures["dplus"] or 0, 1),
        "elevationLoss": round(measures["dmoins"] or 0, 1),
        "activityType": "TRAIL_RUNNING" if sport == "trail" else "RUNNING", "coordinateSystem": "WGS84",
        "geoPoints": [{"latitude": round(lat, 6), "longitude": round(lon, 6), **({"elevation": alt} if alt is not None else {})}
                      for lat, lon, alt in dense]}


def send(conn: sqlite3.Connection, account_id: int, payload: Any) -> dict:
    """Envoie le parcours ; déjà envoyé, il est remplacé sur la montre (même numéro) au lieu de s'y dédoubler."""
    key, course = _course(payload)
    if garmin.link_row(conn, account_id) is None:
        return {"a_relier": True, "adresse": garmin.authorize_url(conn, account_id)}
    try:
        status, data = garmin._user_api("GET", "permissions", garmin._access(conn, account_id))
        granted = garmin.permissions_list(data) if status < 400 else None
        if granted is not None and PERMISSION not in granted:
            return {"a_relier": True, "adresse": garmin.authorize_url(conn, account_id),
                    "raison": "Garmin attend ton accord pour les parcours : sur sa page, laisse « Courses » activé. Ta "
                              "montre reste reliée."}
        old = conn.execute("SELECT course_id FROM garmin_parcours WHERE compte_id = ? AND cle = ?",
                           (account_id, key)).fetchone()
        ident, status = None, 404
        if old is not None:
            ident = old["course_id"]
            status, data = _call(conn, account_id, "PUT", f"{PATH}/{ident}", {"courseId": ident, **course})
        if status == 404:                            # jamais envoyé, ou effacé à la main dans Garmin Connect
            status, data = _call(conn, account_id, "POST", PATH, course)
            ident = data.get("courseId") if isinstance(data, dict) else None
    except NeedLink as need:
        return {"a_relier": True, "adresse": need.url, "raison": need.reason or None}
    if status == 429:
        raise GarminError("Garmin limite le nombre d'envois : réessaie dans quelques minutes.", 429)
    if status >= 400 or not ident:
        log.warning("Parcours refusé par Garmin (HTTP %s)", status)
        raise GarminError(f"Garmin a refusé le parcours (HTTP {status}) : télécharge le fichier GPX, et importe-le dans "
                          "Garmin Connect.", 502)
    stamp = store.now()
    conn.execute("INSERT INTO garmin_parcours(compte_id, cle, course_id, envoye_le) VALUES (?,?,?,?) ON CONFLICT(compte_id, "
                 "cle) DO UPDATE SET course_id = excluded.course_id, envoye_le = excluded.envoye_le",
                 (account_id, key, int(ident), stamp))
    return {"envoi": {"envoye_le": stamp}}


def remove(conn: sqlite3.Connection, account_id: int, key: str) -> dict:
    old = conn.execute("SELECT course_id FROM garmin_parcours WHERE compte_id = ? AND cle = ?", (account_id, key)).fetchone()
    if old is None:
        return {"ok": True}
    try:
        status, _ = _call(conn, account_id, "DELETE", f"{PATH}/{old['course_id']}")
    except NeedLink:
        status = 404                                 # montre déliée : plus rien à retirer d'ici
    if status >= 400 and status != 404:
        raise GarminError(f"Garmin n'a pas retiré le parcours (HTTP {status}) : réessaie dans quelques minutes.", 502)
    conn.execute("DELETE FROM garmin_parcours WHERE compte_id = ? AND cle = ?", (account_id, key))
    return {"ok": True}
