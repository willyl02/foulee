"""Foulée en ligne, ce que l'accueil d'un membre lui dit de son inscription : où en est sa demande à un coach, et ce
qu'il lui reste à faire (« À compléter »), tant qu'il ne l'a ni fait ni écarté."""

from __future__ import annotations

import json
import logging
import sqlite3
import threading

from . import analysis, calendrier, coach, db, vault
from .relais import club, espaces, garmin, montres, service, store

log = logging.getLogger("foulee.enligne")

META_HIDDEN = "a_completer_masques"
META_ANSWERS = "mise_en_route_reponses"
# « Quelle montre as-tu ? », et « As-tu un historique chez l'autre marque ? » : une réponse par marque, il peut encore changer de montre
ANSWERS = {"montre": ("garmin", "coros", "autre"), "historique_garmin": ("oui", "non"), "historique_coros": ("oui", "non")}
BY_WATCH = ("montre", "calendrier", "historique")   # sans objet pour qui n'a ni Garmin ni COROS
TODO = ("coach", "partage", "montre", "donnees", "vma", "calendrier", "objectif", "historique", "horaires")
OLD_VMA = 16.0  # jusqu'en décembre 2026, la VMA de qui n'avait rien dit : enregistrée telle quelle par les formulaires
SYNC = False    # les tests règlent l'espace sur-le-champ


def hidden(conn: sqlite3.Connection) -> list[str]:
    try:
        saved = json.loads(db.get_meta(conn, META_HIDDEN) or "[]")
    except ValueError:
        saved = []
    return [item for item in saved if item in TODO] if isinstance(saved, list) else []


def hide(conn: sqlite3.Connection, item: str) -> list[str]:
    """« Ça ne me concerne pas » (pas de coach, pas de calendrier…), ou « Oui, c'est ma VMA »."""
    if item not in TODO:
        raise ValueError("Rappel inconnu.")
    items = hidden(conn)
    if item not in items:
        items.append(item)
        db.set_meta(conn, META_HIDDEN, json.dumps(items))
    return items


def unhide(conn: sqlite3.Connection, item: str) -> None:
    """Il change d'avis (la mise en route relancée) : le rappel revient, tant que ce n'est pas fait."""
    db.set_meta(conn, META_HIDDEN, json.dumps([x for x in hidden(conn) if x != item]))


def answers(conn: sqlite3.Connection) -> dict[str, str]:
    """Ce qu'il a répondu dans la mise en route : il part relier sa montre chez Garmin ou COROS, et la page se rouvre avec."""
    try:
        saved = json.loads(db.get_meta(conn, META_ANSWERS) or "{}")
    except ValueError:
        saved = {}
    return {key: value for key, value in saved.items() if value in ANSWERS.get(key, ())} if isinstance(saved, dict) else {}


def answer(conn: sqlite3.Connection, said: dict) -> bool:
    """Garde les réponses reconnues de ``said`` ; faux s'il n'y en avait aucune. Sa montre règle aussi les rappels de l'accueil : ni
    Garmin ni COROS, et rien de ce qui passe par elles ne lui est plus demandé."""
    before = answers(conn)
    new = {key: said[key] for key, allowed in ANSWERS.items() if said.get(key) in allowed}
    if not new:
        return False
    db.set_meta(conn, META_ANSWERS, json.dumps({**before, **new}))
    if new.get("montre") == "autre":
        for item in BY_WATCH:
            hide(conn, item)
    elif "montre" in new:
        for item in BY_WATCH if before.get("montre") == "autre" else ("montre",):
            unhide(conn, item)
    return True


def without_watch(conn: sqlite3.Connection, watch: dict) -> bool:
    """Il a dit ne pas avoir de montre, et n'en a pas relié depuis : ni bandeau, ni pastille rouge."""
    return not watch.get("relie") and "montre" in hidden(conn)


def todo(relay: sqlite3.Connection, account: sqlite3.Row, conn: sqlite3.Connection, features: dict) -> list[dict]:
    """Ce qui manque encore, dans l'ordre où ça compte."""
    settings = db.get_settings(conn)
    saved = {r["key"] for r in conn.execute("SELECT key FROM settings")}
    watch = garmin.status(relay, account)
    other = montres.brand(relay, account["id"]) == "coros"   # sa montre COROS donne tout, calendrier compris : rien à relier de plus
    said = answers(conn)
    past = "garmin" if other or said.get("montre") == "coros" else None   # une COROS au poignet : s'il a un passé ailleurs, il est chez Garmin
    if account["role"] == "coach" and not store.is_double(account) and without_watch(conn, watch) and not other:
        return []  # il ne court pas avec Foulée : rien à compléter pour lui, tant qu'il ne relie pas de montre
    vma = analysis.vma_of(settings)
    missing = {
        "coach": account["role"] == "solo" and not account["coach_demande"],
        "partage": (account["role"] == "eleve" or store.is_double(account)) and club.get_accord(relay, account["id"]) is None,
        "montre": bool(watch.get("disponible")) and not watch.get("relie") and not other,
        "donnees": bool(watch.get("disponible")) and bool(watch.get("relie")) and not watch.get("donnees"),
        "vma": vma is None or vma == OLD_VMA,
        "calendrier": service.enabled(features, "calendrier") and not calendrier.linked() and not other,
        "objectif": not (settings.get("objectif") or {}).get("nom"),
        "historique": service.enabled(features, "cle_garmin") and not settings.get("historique_depuis") and not vault.has_key()
        and not (past and said.get("historique_garmin") == "non"),
        "horaires": not saved & {"horaires", "postes"},  # « postes » : l'ancien réglage
    }
    done = set(hidden(conn))
    out = [{"id": item} for item in TODO if missing[item] and item not in done]
    brands = {"montre": said.get("montre"), "historique": past}
    for item in out:
        if item["id"] == "vma" and vma:
            item["a_confirmer"] = vma
        if brands.get(item["id"]) in ("garmin", "coros"):
            item["marque"] = brands[item["id"]]              # « Relie ta montre COROS », avec son logo
    return out


def answered(student_id: int) -> None:
    """Un coach vient d'accepter, de refuser ou de reprendre un groupe : l'espace du coureur suit sans attendre qu'il ouvre Foulée (son rôle, et
    ce qu'il avait choisi de partager part chez son nouveau coach)."""
    def settle() -> None:
        from .enligne_compte import link_relay

        try:
            if not espaces.exists(student_id):
                return
            with store.session() as relay:
                row = relay.execute("SELECT * FROM comptes WHERE id = ?", (student_id,)).fetchone()
                account = store.account_dict(row, relay)
            with espaces.using(student_id), db.session() as conn:
                unhide(conn, "partage")  # écarté pour l'ancien coach, le rappel vaut pour le nouveau
                if link_relay(account, conn):
                    coach.exchange_quietly(conn)
        except Exception:  # il se mettra à jour à sa prochaine visite
            log.exception("Espace du compte %s après la réponse du coach", student_id)

    if SYNC:
        settle()
    else:
        threading.Thread(target=settle, name="reponse-coach", daemon=True).start()
