"""Les parcours déjà prêts : la veille au soir, trois boucles pour la séance du lendemain, avec les derniers réglages du
coureur et ce que disent la nuit, la pluie et la chasse. Il ouvre l'Accueil, il choisit, il envoie sur sa montre."""
from __future__ import annotations

import hashlib
import json
import logging
import random
import sqlite3
from datetime import date, datetime, timedelta

from .. import db
from . import conditions, fraicheur, geo, page, recherches, zones
from .demande import PENTES
from .generateur import Resultat, chercher
from .moteur import MoteurArrete, ParcoursError, Trace

KEPT = 3
SETTING = "parcours_prets"
EVENING, MORNING = range(19, 24), range(4, 8)        # le soir pour demain ; au petit matin, ce que la soirée n'a pas vu
# Propres à la recherche d'avant : les reprendre pour une autre séance n'aurait pas de sens
NOT_AGAIN = ("minutes", "distance_m", "passages", "arrivee", "arrivee_nom", "direction", "dplus_m", "nuit", "pluie")
AGAINST = {"nuit": ("foret",), "foret": ("sans_bois",), "sans_bois": ("foret",)}
LOG = logging.getLogger("foulee.parcours")


def day_to_prepare(now: datetime) -> date | None:
    if now.hour in EVENING:
        return now.date() + timedelta(days=1)
    return now.date() if now.hour in MORNING else None


def _free(conn: sqlite3.Connection, sessions: list[dict], day: date) -> list[dict]:
    """Parmi ces séances, celles de ce jour-là auxquelles aucun parcours n'est attaché."""
    taken = {r["seance"] for r in conn.execute("SELECT seance FROM parcours WHERE date_prevue = ?", (day.isoformat(),))}
    return [s for s in sessions if s["date"] == day.isoformat() and s["cle"] not in taken]


def _mark(session: dict) -> str:
    """De quoi savoir si la séance a changé depuis."""
    told = [session[k] for k in ("titre", "minutes", "distance_m", "efforts")]
    return hashlib.sha256(json.dumps(told, sort_keys=True).encode()).hexdigest()[:16]


def request_for(conn: sqlite3.Connection, session: dict, day: date) -> dict | None:
    """Ce qu'il demanderait lui-même : ses derniers réglages, la taille de la séance, et les conditions du jour."""
    known = zones.liste(conn)
    last = page.last(conn) or {}
    zone = next((z for z in known if z["id"] == last.get("zone_id")), known[0] if known else None)
    start = last.get("depart") or (zone or {}).get("depart")
    if zone is None or not start or not geo.inside(start, zone["contour"]):
        start = (zone or {}).get("depart")
    if zone is None or not start:
        return None
    raw = {k: v for k, v in last.items() if k not in NOT_AGAIN}
    raw.update(zone=zone, zone_id=zone["id"], depart=start, seance=session["cle"])
    usual = page.paces(conn)
    pace = last.get("allure_s") or usual["trail" if last.get("terrain") == "trail" else "course"] or usual["course"] or page.USUAL_PACE
    efforts, minutes = session["efforts"], session["minutes"] or (session["repere"] or {}).get("minutes")
    if efforts:
        raw["distance_m"] = efforts["avant_m"] + (0 if efforts["cote"] else efforts["coeur_m"]) + efforts["apres_m"]
    elif session["distance_m"]:
        raw["distance_m"] = session["distance_m"]
    elif minutes:
        raw.update(minutes=minutes, distance_m=minutes * 60 / pace * 1000)
    else:
        raw["distance_m"] = last.get("distance_m") or 10_000
    said = conditions.conditions(conn, db.get_settings(conn), start, day, None, round(raw["distance_m"] / 1000 * pace / 60))
    wishes = set(raw.get("ambiance") or [])
    for advice in said["conseils"]:
        wishes -= set(AGAINST.get(advice["cle"], ()))
        if advice["cle"] in ("nuit", "pluie"):
            raw[advice["cle"]] = True
        else:
            wishes.add(advice["cle"])
    if raw.get("nuit"):                              # la nuit passe avant l'ombre des arbres
        wishes.discard("foret")
    raw["ambiance"] = sorted(wishes)
    raw["conseils"] = [advice["texte"] for advice in said["conseils"]]
    return raw


def preparer(conn: sqlite3.Connection, engine, day: date, rng: random.Random | None = None) -> int:
    """Cherche les parcours des séances de ``day``, si ce n'est pas déjà fait ; rend leur nombre."""
    conn.execute("DELETE FROM parcours_prets WHERE jour < ?", ((date.today() - timedelta(days=1)).isoformat(),))
    if db.get_settings(conn).get(SETTING) is False or not zones.liste(conn):
        return 0
    return sum(_prepare(conn, engine, day, session, rng) for session in _free(conn, page.planned(conn, day), day))


def _accept(said: dict) -> dict:
    """Ce que ferait le bouton « Accepter … » de la page, sous un message."""
    what, value = said.get("quoi"), said.get("valeur")
    if what == "chemin":
        return {"part_chemin": value}
    if what == "pente":
        return {"pente_max": value if value <= PENTES[1] else None}
    return {"accepter_doubles": True} if what == "doubles" else {}


def _search(conn: sqlite3.Connection, raw: dict, engine, rng: random.Random | None) -> Resultat:
    """Les boucles de la séance. Sa zone ne permet pas ce qu'il demande d'habitude ? Personne n'est là, le soir, pour toucher
    « Accepter 32 % » : Foulée complète avec ce qui s'en approche, et le dit quand même."""
    fraicheur.update(conn)
    wanted, known = page.demande(conn, raw), fraicheur.Carte(conn)
    conn.commit()                                    # la recherche dure : l'espace ne reste pas verrouillé pendant ce temps
    found = chercher(wanted, engine, rng=rng, frais=known)
    eased = _accept(found.constat or {})
    if len(found.propositions) < KEPT and eased:
        more = chercher(page.demande(conn, {**raw, **eased}), engine, rng=rng, frais=known, deja=[p.trace for p in found.propositions])
        found = Resultat([*found.propositions, *more.propositions], found.constat)
    return found


def _prepare(conn: sqlite3.Connection, engine, day: date, session: dict, rng: random.Random | None) -> int:
    old = conn.execute("SELECT contenu FROM parcours_prets WHERE jour = ? AND seance = ?", (day.isoformat(), session["cle"])).fetchone()
    if old and json.loads(old["contenu"]).get("marque") == _mark(session):
        return 0
    raw = request_for(conn, session, day)
    if raw is None:
        return 0
    content = {"marque": _mark(session), "titre": session["titre"], "conseils": raw.pop("conseils"), "constat": None, "propositions": []}
    try:
        found = _search(conn, raw, engine, rng)
        content.update(constat=found.constat, propositions=[
            recherches.montrer(p.trace, id=f"pret-{day.isoformat()}-{n}", fraicheur=p.fraicheur, calage=p.calage)
            for n, p in enumerate(found.propositions[:KEPT])])
        content["reglages"] = {k: raw[k] for k in page.KEPT if raw.get(k) is not None}
    except MoteurArrete:
        return 0                                     # on réessaiera au prochain tour
    except ParcoursError as exc:                     # une zone qui ne va pas : inutile d'y revenir toutes les dix minutes
        LOG.info("Parcours de la veille : %s", exc)
    conn.execute("INSERT OR REPLACE INTO parcours_prets(jour, seance, contenu, cree_le) VALUES (?,?,?,?)",
                 (day.isoformat(), session["cle"], json.dumps(content, ensure_ascii=False), db.now_iso()))
    return len(content["propositions"])


def _rows(conn: sqlite3.Connection, start: date, end: date) -> list[dict]:
    try:
        rows = conn.execute("SELECT * FROM parcours_prets WHERE jour BETWEEN ? AND ? ORDER BY jour", (start.isoformat(), end.isoformat())).fetchall()
    except sqlite3.OperationalError:                 # un espace pas encore mis à niveau
        return []
    out = [{"jour": r["jour"], "seance": r["seance"], **json.loads(r["contenu"])} for r in rows]
    return [x for x in out if x["propositions"]]


def liste(conn: sqlite3.Connection, sessions: list[dict], today: date | None = None) -> list[dict]:
    """Ce qui attend, aujourd'hui et demain : la page « Parcours » l'annonce. ``sessions`` : les séances à venir (page.planned) ;
    une séance courue, annulée, ou qui a déjà son parcours n'attend plus rien."""
    today = today or date.today()
    tomorrow = today + timedelta(days=1)
    waiting = {s["cle"] for day in (today, tomorrow) for s in _free(conn, sessions, day)}
    return [{"jour": x["jour"], "seance": x["seance"], "titre": x["titre"], "nombre": len(x["propositions"])}
            for x in _rows(conn, today, tomorrow) if x["seance"] in waiting]


def apercus(conn: sqlite3.Connection, day: date) -> dict[str, list[dict]]:
    """{séance : ses parcours, en petit} : pour la carte de la séance, dans « Ma séance du jour »."""
    return {x["seance"]: [{**{k: p["mesures"][k] for k in ("distance_m", "dplus", "chemin")},
                           "forme": [[round(a, 5), round(b, 5)] for a, b, *_ in geo.simplify(p["points"], 40)]} for p in x["propositions"]]
            for x in _rows(conn, day, day)}


def ouvrir(conn: sqlite3.Connection, day: date, seance: str | None = None) -> dict | None:
    """Ceux d'une séance ; sans ``seance``, de la première du jour."""
    return next((x for x in _rows(conn, day, day) if seance in (None, "", x["seance"])), None)


def traces(conn: sqlite3.Connection, day: date, seance: str | None = None) -> list[Trace]:
    """Pour « Encore » : ne pas remontrer ceux-là."""
    return [Trace([tuple(p) for p in x["points"]], x["sol"], x["traits"]) for x in (ouvrir(conn, day, seance) or {}).get("propositions", ())]
