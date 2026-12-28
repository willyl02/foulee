"""Quelle montre pour qui : Garmin (``garmin.py``) ou COROS (``coros.py``). Tout ce qui envoie une séance ou un parcours, et tout
ce qui dit au coach si son élève est joignable, passe par ici ; le reste du relais n'a pas à connaître la marque.

Un membre peut avoir les deux, le temps de changer de montre : ses données se suivent dans Foulée, et ses séances partent sur la
montre « principale », celle qu'il vient de relier sauf s'il en décide autrement. Une COROS reliée juste pour ses anciennes séances
(``coros.PAST``) n'est pas une montre à lui.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from ..workout_fit import WorkoutError
from . import coros, garmin, garmin_parcours, store
from .garmin import GarminError, NeedLink


def brand(conn: sqlite3.Connection, account_id: int) -> str | None:
    """« coros », « garmin », ou None : aucune montre reliée."""
    other = coros.link_row(conn, account_id)
    if other is not None and (other["historique"] or not coros.is_open(conn, account_id)):
        other = None                                 # celle d'avant, ou la nouveauté s'est refermée : comme s'il ne l'avait pas
    if other is not None and (other["principale"] or garmin.link_row(conn, account_id) is None):
        return "coros"
    return "garmin" if garmin.link_row(conn, account_id) is not None else None


def _on(conn: sqlite3.Connection, account_id: int):
    return coros if brand(conn, account_id) == "coros" else garmin


# ------------------------------------------------------------- ce que voit Foulée
def status(conn: sqlite3.Connection, account: sqlite3.Row) -> dict:
    """La montre où partent les séances du compte, telle que la montrent l'Atelier, « Mon coach » et les parcours. « marque » n'y
    est que pour une COROS."""
    base = garmin.status(conn, account)
    if brand(conn, account["id"]) != "coros":
        return base
    mine = coros.status(conn, account)
    return {**base, "disponible": True, "marque": "coros", "relie": not mine["refus"], "relie_le": mine["relie_le"],
            "coach_peut_envoyer": mine["coach_peut_envoyer"]}


def student_flags(conn: sqlite3.Connection, student_id: int) -> dict:
    """Pour le coach : l'élève est-il relié, à quelle marque, et le laisse-t-il envoyer ?"""
    if brand(conn, student_id) != "coros":
        return garmin.student_flags(conn, student_id)
    row = coros.link_row(conn, student_id)
    return {"relie": coros.usable(row), "coach_peut_envoyer": bool(row["coach_peut_envoyer"]), "marque": "coros"}


def set_coach_allowed(conn: sqlite3.Connection, account_id: int, allowed: bool) -> None:
    """Le choix du membre vaut pour ses montres, pas pour l'une d'elles."""
    garmin.set_coach_allowed(conn, account_id, allowed)
    if coros.link_row(conn, account_id) is not None:
        coros.set_options(conn, account_id, coach_allowed=allowed)


def decorate(conn: sqlite3.Connection, student_id: int, items: list[dict]) -> None:
    """Ajoute à chaque séance proposée son envoi sur la montre (« montre »)."""
    sent = {**garmin.sent_map(conn, student_id), **coros.sent_map(conn, student_id)}
    for item in items:
        item["montre"] = sent.get(item["id"])


# ---------------------------------------------------------------------- l'envoi
def authorize_url(conn: sqlite3.Connection, account_id: int) -> str:
    return _on(conn, account_id).authorize_url(conn, account_id)


def student_send(conn: sqlite3.Connection, student: sqlite3.Row, proposal_id: int, vma: Any) -> dict:
    """« Envoyer sur ma montre » : envoyée, ou l'adresse où relier son compte d'abord."""
    if _on(conn, student["id"]) is garmin:
        return garmin.student_send(conn, student, proposal_id, vma)
    row = conn.execute("SELECT * FROM propositions WHERE id = ? AND eleve_id = ?", (proposal_id, student["id"])).fetchone()
    if row is None:
        raise GarminError("Séance introuvable : ton coach l'a peut-être supprimée.", 404)
    try:
        value = float(vma) if vma not in (None, "") else None
    except (TypeError, ValueError):
        value = None
    try:
        return {"envoi": coros.send(conn, row, value if value and 8 <= value <= 30 else None, by="eleve")}
    except NeedLink as need:
        return {"a_relier": True, "adresse": need.url, "raison": need.reason or None, "marque": "coros"}
    except WorkoutError as exc:
        raise GarminError(str(exc)) from None


def personal_send(conn: sqlite3.Connection, account: sqlite3.Row, payload: dict) -> dict:
    return _on(conn, account["id"]).personal_send(conn, account, payload)


def coach_send(conn: sqlite3.Connection, coach: sqlite3.Row, proposal_ids: list[Any]) -> dict:
    """Le coach envoie des séances proposées sur la montre de ses élèves, chacun la sienne."""
    ids = list(dict.fromkeys(int(i) for i in proposal_ids if str(i).isdigit()))[:60]
    if not ids:
        raise GarminError("Aucune séance à envoyer.")
    rows = [r for r in (conn.execute("SELECT p.*, c.nom AS eleve_nom FROM propositions p JOIN comptes c ON c.id = p.eleve_id "
                                     "WHERE p.id = ? AND p.coach_id = ?", (i, coach["id"])).fetchone() for i in ids) if r is not None]
    mine = [r for r in rows if brand(conn, r["eleve_id"]) == "coros"]
    others = [i for i in ids if i not in {r["id"] for r in mine}]
    result = garmin.coach_send(conn, coach, others) if others else \
        {"envoyees": [], "non_reliees": [], "refusees": [], "passees": [], "erreurs": []}
    today = store.local_now().date().isoformat()
    for row in mine:
        name, link = row["eleve_nom"], coros.link_row(conn, row["eleve_id"])
        if row["date"] < today:
            result["passees"].append(name)
        elif not coros.usable(link):
            result["non_reliees"].append(name)
        elif not link["coach_peut_envoyer"]:
            result["refusees"].append(name)
        else:
            try:
                coros.send(conn, row, None, by="coach")
                result["envoyees"].append(name)
            except NeedLink:
                result["non_reliees"].append(name)
            except (GarminError, WorkoutError) as exc:
                result["erreurs"].append(f"{name} : {exc}")
    return result


def follow_update(conn: sqlite3.Connection, proposal_id: int) -> None:
    """Le coach modifie une séance déjà envoyée : chaque marque ne connaît que les siennes."""
    garmin.follow_update(conn, proposal_id)
    coros.follow_update(conn, proposal_id)


def withdraw(conn: sqlite3.Connection, proposal_id: int) -> None:
    garmin.withdraw(conn, proposal_id)
    coros.withdraw(conn, proposal_id)


def send_route(conn: sqlite3.Connection, account_id: int, payload: Any) -> dict:
    return coros.send_route(conn, account_id, payload) if _on(conn, account_id) is coros else garmin_parcours.send(conn, account_id, payload)


def remove_route(conn: sqlite3.Connection, account_id: int, key: str) -> dict:
    """Retiré de la montre Garmin ; chez COROS, il reste (« reste ») : c'est au membre de l'y supprimer."""
    stays = coros.remove_route(conn, account_id, key)
    return {**garmin_parcours.remove(conn, account_id, key), **({"reste": True} if stays else {})}
