"""Le lien entre ce Foulée et le relais du club (coach et élèves).

Chaque profil peut se connecter à un relais : comme coach (il invite ses élèves) ou comme élève (il rejoint son
coach avec un code d'invitation). L'adresse du relais et le compte (identifiant, nom, rôle) sont gardés dans la
base du profil ; le jeton de session, lui, va dans le coffre, comme la clé Garmin, et ne repart jamais vers
l'interface ni vers Claude.

Le relais ne parle qu'en HTTPS (sauf sur la machine elle-même, pour les essais).
"""

from __future__ import annotations

import json
import logging
import platform
import re
import sqlite3
from datetime import date, datetime, timedelta
from typing import Any
from urllib.parse import urlsplit

import requests

from . import __version__, db, vault
from .relais import API_VERSION

log = logging.getLogger("foulee.coach")

TIMEOUT = 20
META_URL = "relais_adresse"
META_ACCOUNT = "relais_compte"
META_SINCE = "relais_relie_le"
META_SAME_CLUB = "relais_meme_club"  # « Ton coach fait-il partie de ton club ? » (élève) : le logo du club sur « Mon coach »


class CoachError(RuntimeError):
    """Problème expliqué en français ; ``status`` = code HTTP du relais (0 : injoignable)."""

    def __init__(self, message: str, status: int = 0) -> None:
        super().__init__(message)
        self.status = status


DEFAULT_RELAY = "https://relais.foulee-coach.com"  # le relais Foulée, proposé pour un compte sans coach


def clean_url(value: str | None) -> str:
    """« relais.mon-club.com » → « https://relais.mon-club.com » ; HTTPS obligatoire hors de la machine."""
    text = (value or "").strip().rstrip("/")
    if not text:
        raise ValueError("Indique l'adresse du relais (par exemple relais.mon-club.com).")
    if "://" not in text:
        text = "https://" + text
    parts = urlsplit(text)
    host = (parts.hostname or "").lower()
    if not host or parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError("Adresse du relais illisible : colle seulement son nom, par exemple relais.mon-club.com.")
    local = host in ("localhost", "127.0.0.1", "::1")
    if parts.scheme != "https" and not (parts.scheme == "http" and local):
        raise ValueError("Le relais doit être en HTTPS (adresse en https://).")
    path = parts.path.rstrip("/")
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme}://{host}{port}{path}"


def device_name() -> str:
    return f"Foulée {__version__} · {platform.node() or 'ordinateur'}"[:80]


# Transport HTTP, remplaçable dans les tests (le relais tourne alors dans le même processus)
def _send(method: str, url: str, *, headers: dict, payload: dict | None) -> tuple[int, dict]:
    response = requests.request(method, url, headers=headers, json=payload, timeout=TIMEOUT)
    try:
        data = response.json()
    except ValueError:
        data = {}
    return response.status_code, data if isinstance(data, dict) else {}


transport = _send


def call(base: str, method: str, path: str, *, token: str | None = None, payload: dict | None = None) -> dict:
    headers = {"Accept": "application/json", "X-Foulee-Version": __version__, "X-Foulee-Api": str(API_VERSION),
               "User-Agent": f"Foulee/{__version__}"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    try:
        status, data = transport(method, f"{base}{path}", headers=headers, payload=payload)
    except requests.RequestException as exc:
        log.info("Relais injoignable (%s) : %s", base, exc)
        raise CoachError("Foulée ne répond pas : vérifie ta connexion à Internet, puis réessaie.") from None
    if status >= 400:
        detail = data.get("detail") if isinstance(data.get("detail"), str) else None
        if status == 404 and not detail:
            detail = "Cette adresse ne répond pas comme un relais Foulée."
        if status in (502, 503, 504, 530) and not detail:
            detail = "Foulée ne répond pas pour l'instant (arrêtée, ou en cours de mise à jour) : réessaie dans une minute."
        raise CoachError(detail or f"Foulée a refusé la demande (HTTP {status}).", status)
    return data


# ------------------------------------------------------------------ état local
def linked() -> bool:
    return bool(vault.get_secret("relais"))


def status(conn: sqlite3.Connection) -> dict:
    """État du lien, sans jamais le jeton."""
    raw = db.get_meta(conn, META_ACCOUNT)
    account = json.loads(raw) if raw else None
    url = db.get_meta(conn, META_URL)
    if not (account and url and linked()):
        return {"relie": False, "adresse": url}
    return {"relie": True, "adresse": url, "compte": account, "relie_le": db.get_meta(conn, META_SINCE),
            "meme_club": same_club(conn)}


def light(conn: sqlite3.Connection) -> dict | None:
    """Ce que l'interface affiche dans la colonne : le rôle et le nom (ou None ; un compte sans coach n'a pas de page
    « Mon coach » : il sert à l'Atelier)."""
    info = status(conn)
    if not info.get("relie") or (info["compte"] or {}).get("role") == "solo":
        return None
    account = info["compte"]
    return {"role": account.get("role"), "nom": account.get("nom"), "coach": (account.get("coach") or {}).get("nom"),
            "meme_club": info["meme_club"], **({"double": True} if account.get("double") else {})}


def student_side(conn: sqlite3.Connection) -> bool:
    """Ce profil a-t-il un coach ? Un élève, ou un coach qui en a un aussi (la double casquette)."""
    info = status(conn)
    account = info.get("compte") or {}
    return bool(info.get("relie")) and (account.get("role") == "eleve" or bool(account.get("double")))


def same_club(conn: sqlite3.Connection) -> bool:
    return db.get_meta(conn, META_SAME_CLUB) == "1"


def set_same_club(conn: sqlite3.Connection, yes: bool) -> dict:
    """La réponse de l'élève à « Ton coach fait-il partie de ton club ? »."""
    info = status(conn)
    if not info.get("relie"):
        raise CoachError("Ce profil n'est relié à aucun relais.", 401)
    if not student_side(conn):
        raise CoachError("Cette question concerne les élèves.", 400)
    if yes:
        db.set_meta(conn, META_SAME_CLUB, "1")
    else:
        db.delete_meta(conn, META_SAME_CLUB)
    conn.commit()
    return status(conn)


def _save(conn: sqlite3.Connection, url: str, token: str, account: dict) -> None:
    vault.set_secret("relais", token)
    db.set_meta(conn, META_URL, url)
    db.set_meta(conn, META_ACCOUNT, json.dumps(_public(account), ensure_ascii=False))
    db.set_meta(conn, META_SINCE, db.now_iso())
    calendar_view(conn, account.get("role") != "solo")
    conn.commit()


def calendar_view(conn: sqlite3.Connection, linked: bool) -> None:
    """La vue « Calendrier » vient avec le mode coach ou élève (comme avec un calendrier relié), et repart avec
    lui seulement s'il n'y a pas de calendrier à soi (un agenda, une montre COROS). Le mode démo garde la sienne."""
    from . import calendrier, config, views

    if linked:
        views.sync_calendar_view(conn, True)
    elif not calendrier.mine(conn) and not config.is_demo():
        views.sync_calendar_view(conn, False)


def drop_empty_calendar(conn: sqlite3.Connection) -> None:
    """Ni coach, ni élèves, ni séance d'un plan à soi : la vue « Calendrier » serait vide."""
    raw = db.get_meta(conn, META_ACCOUNT)
    role = (json.loads(raw) if raw else {}).get("role")
    if role in (None, "solo") and not conn.execute("SELECT 1 FROM calendar_events LIMIT 1").fetchone():
        calendar_view(conn, False)


def _public(account: dict) -> dict:
    keys = ("id", "identifiant", "nom", "role", "admin", "coach", "double")
    return {key: account.get(key) for key in keys if key in account}


def drop_coach(conn: sqlite3.Connection) -> None:
    """Plus de coach : ses séances quittent le calendrier, et ce qui était partagé avec lui ne vaut pas pour le suivant."""
    for key in (META_SAME_CLUB, "relais_accord", "relais_envoye_le", "relais_propositions"):
        db.delete_meta(conn, key)
    if conn.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'calendar_events'").fetchone():
        conn.execute("DELETE FROM calendar_events WHERE uid LIKE 'coach:%'")


def follow_account(conn: sqlite3.Connection, info: dict) -> None:
    """Le compte a changé sur le relais (nom, rôle, coach) : ce profil suit. Un élève sans coach, ou passé chez un
    autre, laisse ce qui venait de l'ancien."""
    raw = db.get_meta(conn, META_ACCOUNT)
    known = json.loads(raw) if raw else {}
    before, after = ((x.get("coach") or {}).get("identifiant") for x in (known, info))
    db.set_meta(conn, META_ACCOUNT, json.dumps(info, ensure_ascii=False))
    if before and before != after:
        drop_coach(conn)
    if info.get("role") != "solo":
        calendar_view(conn, True)  # aussi pour les profils reliés avant que la vue vienne avec ce mode
    elif before:
        drop_empty_calendar(conn)


def forget(conn: sqlite3.Connection) -> None:
    vault.delete_secret("relais")
    for key in (META_ACCOUNT, META_SINCE):
        db.delete_meta(conn, key)
    drop_coach(conn)
    calendar_view(conn, False)
    conn.commit()  # l'adresse reste : on la repropose à la prochaine connexion


def _session(conn: sqlite3.Connection) -> tuple[str, str]:
    url, token = db.get_meta(conn, META_URL), vault.get_secret("relais")
    if not (url and token):
        raise CoachError("Ce profil n'est relié à aucun relais.", 401)
    return url, token


def _authed(conn: sqlite3.Connection, method: str, path: str, payload: dict | None = None) -> dict:
    url, token = _session(conn)
    try:
        return call(url, method, path, token=token, payload=payload)
    except CoachError as exc:
        if exc.status == 401:  # session fermée sur le relais (mot de passe changé, compte retiré…)
            forget(conn)
        raise


# ------------------------------------------------------------------ actions
def check_relay(url: str) -> dict:
    info = call(url, "GET", "/api/v1/sante")
    if info.get("service") != "foulee-relais":
        raise CoachError("Cette adresse ne répond pas comme un relais Foulée.")
    if int(info.get("api") or 0) != API_VERSION:
        raise CoachError("Ce relais n'a pas la même version que ton Foulée : mets à jour Foulée (ou le relais).")
    return info


def login(conn: sqlite3.Connection, url: str, ident: str, password: str) -> dict:
    url = clean_url(url)
    check_relay(url)
    data = call(url, "POST", "/api/v1/connexion",
                payload={"identifiant": ident, "mot_de_passe": password, "appareil": device_name()})
    _save(conn, url, data["jeton"], data["compte"])
    return status(conn)


def join(conn: sqlite3.Connection, url: str, *, code: str, ident: str, name: str, password: str) -> dict:
    url = clean_url(url)
    check_relay(url)
    data = call(url, "POST", "/api/v1/inscription",
                payload={"code": code, "identifiant": ident, "nom": name, "mot_de_passe": password,
                         "appareil": device_name()})
    _save(conn, url, data["jeton"], data["compte"])
    return status(conn)


def join_solo(conn: sqlite3.Connection, url: str, *, ident: str, name: str, password: str) -> dict:
    """Un compte sans coach sur le relais : pour envoyer les séances de l'Atelier sur sa montre."""
    url = clean_url(url or DEFAULT_RELAY)
    info = check_relay(url)
    if not info.get("solo"):
        raise CoachError("Ce relais n'ouvre pas (encore) de compte sans coach : il se met à jour seul chaque nuit, "
                         "ou son administrateur l'a fermé.", 409)
    data = call(url, "POST", "/api/v1/inscription",
                payload={"solo": True, "identifiant": ident, "nom": name, "mot_de_passe": password,
                         "appareil": device_name()})
    _save(conn, url, data["jeton"], data["compte"])
    return status(conn)


def attach(conn: sqlite3.Connection, code: str) -> dict:
    """Le compte sans coach rejoint un coach avec son code d'invitation : il devient élève."""
    data = _authed(conn, "POST", "/api/v1/moi/rejoindre", {"code": code})
    db.set_meta(conn, META_ACCOUNT, json.dumps(_public(data["compte"]), ensure_ascii=False))
    calendar_view(conn, True)
    conn.commit()
    return status(conn)


def join_double(conn: sqlite3.Connection, code: str) -> dict:
    """Un coach devient aussi l'élève d'un coach (son code d'invitation) : la double casquette."""
    data = _authed(conn, "POST", "/api/v1/moi/double", {"code": code})
    db.set_meta(conn, META_ACCOUNT, json.dumps(_public(data["compte"]), ensure_ascii=False))
    conn.commit()
    return status(conn)


def leave_double(conn: sqlite3.Connection) -> dict:
    """Fin de la double casquette : il reste coach ; ce qui venait de son coach repart de son calendrier."""
    data = _authed(conn, "DELETE", "/api/v1/moi/double")
    follow_account(conn, _public(data["compte"]))
    conn.commit()
    return status(conn)


def leave_my_coach(conn: sqlite3.Connection) -> dict:
    """L'élève quitte son coach ; son compte reste, sans coach."""
    data = _authed(conn, "DELETE", "/api/v1/moi/coach")
    follow_account(conn, _public(data["compte"]))
    conn.commit()
    return status(conn)


def refresh(conn: sqlite3.Connection) -> dict:
    """Relit le compte sur le relais (nom du coach, rôle) ; une session fermée délie le profil."""
    data = _authed(conn, "GET", "/api/v1/moi")
    follow_account(conn, _public(data["compte"]))
    conn.commit()
    return status(conn)


def logout(conn: sqlite3.Connection) -> dict:
    try:
        url, token = _session(conn)
        call(url, "POST", "/api/v1/deconnexion", token=token)
    except CoachError:
        pass  # relais injoignable : on oublie quand même la session ici
    forget(conn)
    return status(conn)


def change_password(conn: sqlite3.Connection, current: str, new: str) -> None:
    _authed(conn, "POST", "/api/v1/moi/mot-de-passe", {"actuel": current, "nouveau": new})


def leave(conn: sqlite3.Connection, password: str) -> dict:
    _authed(conn, "POST", "/api/v1/moi/quitter", {"mot_de_passe": password})
    forget(conn)
    return status(conn)


def students(conn: sqlite3.Connection) -> list[dict]:
    return _authed(conn, "GET", "/api/v1/eleves")["eleves"]


def remove_student(conn: sqlite3.Connection, student_id: int) -> list[dict]:
    return _authed(conn, "DELETE", f"/api/v1/eleves/{int(student_id)}")["eleves"]


def invitations(conn: sqlite3.Connection) -> list[dict]:
    return _authed(conn, "GET", "/api/v1/invitations")["invitations"]


def create_invitation(conn: sqlite3.Connection) -> dict:
    return _authed(conn, "POST", "/api/v1/invitations")


def cancel_invitation(conn: sqlite3.Connection, code: str) -> list[dict]:
    safe = "".join(ch for ch in (code or "").upper() if ch.isalnum() or ch == "-")[:12]
    return _authed(conn, "DELETE", f"/api/v1/invitations/{safe}")["invitations"]


# =================================================================== partage
# Ce que l'élève partage avec son coach (l'« accord ») : gardé ici et sur le relais. L'extrait des 4 dernières
# semaines est construit ici, selon l'accord, puis envoyé ; le relais le refiltre de toute façon.
META_ACCORD = "relais_accord"
META_PUSHED = "relais_envoye_le"
META_PROPOSALS = "relais_propositions"
SHARE_DAYS = 28
TRACE_POINTS = 400
MASK_RADIUS_M = 500
ACCORD_DEFAULT = {"seances": True, "objectif": True, "gps": False, "masquer": True, "sante": False, "poids": False,
                  "zones": False, "ressenti": False}
KEEP_META = ("relais_adresse", "relais_compte", "relais_relie_le", "relais_accord")


def role(conn: sqlite3.Connection) -> str | None:
    info = status(conn)
    return info["compte"].get("role") if info.get("relie") else None


def local_accord(conn: sqlite3.Connection) -> dict | None:
    raw = db.get_meta(conn, META_ACCORD)
    try:
        data = json.loads(raw) if raw else None
    except ValueError:
        data = None
    return {k: bool(data.get(k, v)) for k, v in ACCORD_DEFAULT.items()} if isinstance(data, dict) else None


def set_accord(conn: sqlite3.Connection, payload: dict) -> dict:
    """Enregistre les choix de l'élève (ici et sur le relais), puis envoie l'extrait qui va avec."""
    accord = {k: bool(payload.get(k, v)) for k, v in ACCORD_DEFAULT.items()}
    saved = _authed(conn, "PUT", "/api/v1/partage/accord", accord)["accord"]
    db.set_meta(conn, META_ACCORD, json.dumps(saved))
    conn.commit()
    result = exchange(conn, force=True)
    return {"accord": saved, "echange": result}


def _haversine(a: tuple[float, float], b: tuple[float, float]) -> float:
    import math

    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6371000 * math.asin(min(1.0, math.sqrt(h)))


def trace_points(streams: dict | None, mask: bool) -> list[list[float]] | None:
    """Le tracé GPS allégé (400 points au plus) ; masqué, sans rien à moins de 500 m du départ ni de l'arrivée."""
    if not streams:
        return None
    lats, lons = streams.get("lat") or [], streams.get("lon") or []
    points = [(la, lo) for la, lo in zip(lats, lons) if la is not None and lo is not None and (la or lo)]
    if len(points) < 2:
        return None
    if mask:
        start, end = points[0], points[-1]
        points = [p for p in points if _haversine(p, start) > MASK_RADIUS_M and _haversine(p, end) > MASK_RADIUS_M]
        if len(points) < 2:
            return None
    step = max(1, -(-len(points) // TRACE_POINTS))
    return [[round(la, 5), round(lo, 5)] for la, lo in points[::step]]


CURVE_POINTS = 240


def light_curve(streams: dict | None) -> dict | None:
    """Allure (vitesse, m/s) et FC allégées à CURVE_POINTS points, sur l'axe du temps des tours : de quoi
    dessiner l'analyse fraction par fraction chez le coach (jamais de position)."""
    if not streams or not streams.get("t"):
        return None
    times, speeds, hrs = streams["t"], streams.get("spd") or [], streams.get("hr") or []
    n = len(times)
    step = max(1, -(-n // CURVE_POINTS))
    t, v, fc = [], [], []
    for i in range(0, n, step):
        def mean(values: list) -> float | None:
            nums = [x for x in values[i:i + step] if x is not None]
            return sum(nums) / len(nums) if nums else None

        t.append(round(times[i]))
        speed, hr = mean(speeds), mean(hrs)
        v.append(round(speed, 2) if speed is not None else None)
        fc.append(round(hr) if hr is not None else None)
    if not any(x is not None for x in v + fc):
        return None
    return {"t": t, "v": v, "fc": fc}


def _shared_session(conn: sqlite3.Connection, row: sqlite3.Row, accord: dict, floors: list[float],
                    aims: list[list[float] | None] | None = None) -> dict:
    """Une séance telle que le coach la verra ; ``aims`` : la fourchette d'allure visée à chaque tour (etapes.py), s'il y en a une."""
    from . import analysis, metrics, renfo

    extra = json.loads(row["extra"]) if row["extra"] else {}
    running = row["sport"] in metrics.RUNNING_SPORTS + ("marche", "rando")
    benefit = analysis.te_benefit(extra.get("te_label"))
    item = {
        "cle": row["id"], "date": row["date"], "debut": row["start_local"], "sport": row["sport"],
        "sport_label": metrics.SPORTS.get(row["sport"]), "nom": row["name"], "description": row["description"],
        "duree_s": row["duration_s"], "deplacement_s": row["moving_s"], "distance_m": row["distance_m"],
        "denivele_m": row["elev_gain_m"], "fc_moy": row["avg_hr"], "fc_max": row["max_hr"],
        "vitesse_kmh": round(row["avg_speed"] * 3.6, 1) if row["avg_speed"] else None,
        "allure": metrics.fmt_pace(row["avg_speed"]) if running and row["avg_speed"] else None,
        "cadence": row["avg_cadence"], "puissance": row["avg_power"], "calories": row["calories"],
        "effet_aerobie": row["te_aerobic"], "effet_anaerobie": row["te_anaerobic"],
        "avantage": benefit["libelle"] if benefit else None, "charge": row["load"],
    }
    laps = []
    rows = [dict(lap) for lap in conn.execute("SELECT * FROM laps WHERE activity_id = ? ORDER BY idx", (row["id"],))]
    streams = analysis.load_streams(conn, row["id"]) if row["has_streams"] and len(rows) > 1 else None
    analysed = analysis.lap_analysis(rows, streams, floors) if len(rows) > 1 else []
    for lap, seg, aim in zip(rows, analysed, aims or [None] * len(rows)):
        laps.append({"duree_s": lap["duration_s"], "distance_m": lap["distance_m"], "fc_moy": lap["avg_hr"],
                     "vitesse_kmh": round(lap["avg_speed"] * 3.6, 1) if lap["avg_speed"] else None,
                     "allure": metrics.fmt_pace(lap["avg_speed"]) if running and lap["avg_speed"] else None,
                     "denivele_m": lap["elev_gain_m"], "intensite": lap["intensity"],
                     "debut_s": seg["debut_s"], "fin_s": seg["fin_s"], "zone": seg["zone"], "zone_pct": seg["zone_pct"],
                     **({"vise": aim} if aim else {})})
    if len(laps) > 1:
        item["tours"] = laps
        curve = light_curve(streams)
        if curve:
            item["courbe"] = curve  # allure et FC allégées : l'analyse fraction par fraction chez le coach
    sets = []
    for e in conn.execute("SELECT * FROM exercises WHERE activity_id = ? ORDER BY idx", (row["id"],)):
        info = renfo.describe(dict(e))
        chain = info["chaine"] or {}
        sets.append({"exercice": info["nom"], "series": info["series"], "reps": info["repetitions"],
                     "kg": info["charge_max_kg"], "effort": round(renfo.worth(dict(e)), 2), "chaine": chain.get("chaine_nom"), "famille": chain.get("famille")})
    if sets:
        item["renfo"] = sets
    if accord.get("ressenti"):
        feel = conn.execute("SELECT rpe, note FROM ressentis WHERE activity_id = ?", (row["id"],)).fetchone()
        if feel:
            item.update(effort=feel["rpe"], ressenti=feel["note"])
    if accord.get("gps") and row["has_streams"]:
        trace = trace_points(analysis.load_streams(conn, row["id"]), accord.get("masquer", True))
        if trace:
            item["trace"] = trace
    return {k: v for k, v in item.items() if v is not None}


def garmin_zone_profiles(conn: sqlite3.Connection) -> list[dict]:
    """Les zones FC réglées dans Garmin Connect, lues à la dernière synchro (raw hr_zones)."""
    from . import analysis

    return analysis.garmin_zone_profiles(conn)


def _coach_links(conn: sqlite3.Connection, planned: list[dict]) -> list[dict]:
    """[{"id": séance du coach, "seance": séance faite, "lie": reliée ou détachée}] : ce que l'élève a décidé à la main
    pour les séances de son coach ; le relais refait l'appariement de son côté et doit en tenir compte."""
    from . import calendrier

    coach = {(f"coach:{p['coach_id']}", p["date"]): p["coach_id"] for p in planned if p.get("coach") and p.get("coach_id")}
    if not coach:
        return []
    days = sorted({d for _, d in coach})
    out = []
    for link in calendrier._links(conn, date.fromisoformat(days[0]), date.fromisoformat(days[-1])):
        if (proposal := coach.get((link["event_key"], link["event_date"]))) is not None:
            out.append({"id": proposal, "seance": link["activity_id"], "lie": bool(link["lie"])})
    return out


def snapshot(conn: sqlite3.Connection, accord: dict, today: date | None = None) -> dict:
    """L'extrait des 4 dernières semaines, selon l'accord. Jamais les séances venues de Strava (ses règles
    l'interdisent), jamais de clé ni de jeton."""
    from . import analysis, calendrier, db, etapes, objectifs

    today = today or date.today()
    since = (today - timedelta(days=SHARE_DAYS)).isoformat()
    out: dict[str, Any] = {"seances": [], "jours": [], "profil": {}, "plan": []}
    if accord.get("seances"):
        rows = conn.execute("SELECT * FROM activities WHERE date >= ? AND source <> 'strava' AND id NOT LIKE "
                            "'strava:%' ORDER BY start_local DESC", (since,)).fetchall()
        settings = db.get_settings(conn)
        floors, vma = analysis.hr_profile(conn, settings)["floors"], analysis.vma_of(settings)
        planned = calendrier.plan(conn, today - timedelta(days=SHARE_DAYS), today + timedelta(days=28), today)
        answers = {p["seance_id"]: p for p in planned if p.get("seance_id")}
        out["seances"] = [_shared_session(conn, row, accord, floors, (etapes.of(conn, row, answers.get(row["id"]), vma) or {}).get("visees"))
                          for row in rows]
        out["plan"] = [{"date": p["date"], "heure": p["heure"], "titre": p["titre"], "type": p["type"],
                        "sport": p["sport"], "statut": p["statut"],
                        **({"blocs": p["blocs"], "esquisse_approchee": p.get("esquisse_approchee", False)}
                           if p.get("blocs") else {}),
                        **({"seance": p["seance_id"], "lien": "manuel"} if p.get("lien") == "manuel" else {})}
                       for p in planned if not p.get("coach") and not p.get("sortie")]   # ses parcours : à lui seul
        # Les séances du coach que l'élève a reliées (ou détachées) à la main dans son calendrier
        out["liens_coach"] = _coach_links(conn, planned)
    if accord.get("objectif"):
        settings = db.get_settings(conn)
        goal = settings.get("objectif") if isinstance(settings.get("objectif"), dict) else None
        out["profil"] = {"vma_kmh": settings.get("vma_kmh"), "fc_max": settings.get("fc_max"),
                         "objectif": {k: goal.get(k) for k in ("nom", "date", "distance_km", "temps_cible", "d_plus_m")}
                         if goal and goal.get("nom") else None,
                         "objectifs": objectifs.shared(settings, today)}
    if accord.get("zones"):  # les réglages des zones FC de Garmin Connect (général, course…)
        out["zones_fc"] = garmin_zone_profiles(conn)
    wanted = (["sleep_s", "sleep_score", "hrv_night", "resting_hr"] if accord.get("sante") else []) + \
        (["weight_kg"] if accord.get("poids") else [])
    if wanted:
        days: dict[str, dict] = {}
        rows = conn.execute(f"SELECT date, metric, value FROM daily WHERE date >= ? AND metric IN "
                            f"({','.join('?' * len(wanted))}) ORDER BY date, source", (since, *wanted))
        names = {"sleep_s": "sommeil_h", "sleep_score": "sommeil_score", "hrv_night": "vfc", "resting_hr": "fc_repos",
                 "weight_kg": "poids_kg"}
        for row in rows:
            value = row["value"] / 3600 if row["metric"] == "sleep_s" else row["value"]
            days.setdefault(row["date"], {"date": row["date"]})[names[row["metric"]]] = round(value, 1)
        out["jours"] = list(days.values())
    return out


def store_proposals(conn: sqlite3.Connection, items: list[dict]) -> None:
    """Les séances proposées par le coach rejoignent le calendrier (uid « coach:ID »), comme le plan Garmin."""
    from . import calendrier, metrics

    db.set_meta(conn, META_PROPOSALS, json.dumps(items, ensure_ascii=False))
    if not calendrier.ready(conn):
        return
    conn.execute("DELETE FROM calendar_events WHERE uid LIKE 'coach:%'")
    stamp = db.now_iso()
    for item in items:
        lines = [block_text(b, None) for b in item.get("blocs", [])]
        if item.get("consigne"):
            lines.append(f"« {item['consigne']} »")
        conn.execute(calendrier.INSERT, (item["date"], None, None, 1, f"{item['titre']} (coach)"[:200],
                                         "\n".join(lines)[:2000] or None, None, "seance",
                                         item.get("sport") if item.get("sport") in metrics.SPORTS else None,
                                         f"coach:{item['id']}", stamp))
    # une séance qu'il change de jour emmène le parcours que j'y ai attaché
    conn.execute("UPDATE parcours SET date_prevue = (SELECT e.date FROM calendar_events e WHERE e.uid = parcours.seance) "
                 "WHERE seance LIKE 'coach:%' AND EXISTS (SELECT 1 FROM calendar_events e WHERE e.uid = parcours.seance)")


# ------------------------------------------------- mon plan d'entraînement
def my_plan_data(conn: sqlite3.Connection) -> dict:
    """Ce dont mon plan part : mon objectif (et les suivants), ma VMA, ma course à pied des 4 dernières semaines."""
    from . import objectifs

    settings = db.get_settings(conn)
    goal = settings.get("objectif") if isinstance(settings.get("objectif"), dict) else None
    since = (date.today() - timedelta(days=28)).isoformat()
    row = conn.execute("SELECT SUM(distance_m) AS m FROM activities WHERE date >= ? AND sport IN ('course', 'trail')",
                       (since,)).fetchone()
    info = status(conn)
    return {"relie": bool(info.get("relie")), "role": (info.get("compte") or {}).get("role"),
            "objectif": {k: goal.get(k) for k in ("nom", "date", "distance_km", "temps_cible")}
            if goal and goal.get("nom") else None,
            "objectifs": objectifs.shared(settings), "vma_kmh": settings.get("vma_kmh"),
            "km_4s": round((row["m"] or 0) / 1000 / 4) if row and row["m"] else None}


def send_my_plan_week(conn: sqlite3.Connection, plan_id: int, num: int, watch: bool = False) -> dict:
    """Une semaine de mon plan : sur ma montre si je le demande (par le relais du club, comme les séances de
    l'Atelier), puis marquée envoyée au relais, et ses séances dans mon calendrier (uid « plan:… »).

    La montre d'abord : si la liaison avec Garmin est à faire ou à refaire, rien n'est marqué envoyé (une semaine ne
    s'envoie qu'une fois), et la réponse dit où aller (« a_relier »)."""
    from . import calendrier, metrics, renfo_seances

    plan = _authed(conn, "GET", f"/api/v1/plans/{int(plan_id)}").get("plan") or {}
    week = next((w for w in plan.get("semaines") or [] if w.get("num") == int(num)), None)
    if week is None:
        raise CoachError("Semaine introuvable.", 404)
    if week.get("envoi"):
        raise CoachError(f"La semaine {num} est déjà envoyée.")
    vma = (plan.get("parametres") or {}).get("vma_kmh") or db.get_settings(conn).get("vma_kmh")
    sessions = [x for x in week.get("seances") or [] if x.get("type") != "course"]
    sent_watch, errors = 0, []
    if watch:
        today = date.today().isoformat()
        for k, item in enumerate(sessions):
            if item["date"] < today:  # semaine déjà commencée : Garmin mettrait ses jours passés à aujourd'hui
                continue
            try:
                if item.get("renfo"):
                    one = renfo_seances.to_item({**item["renfo"], "titre": item["titre"]}, item["date"])
                else:
                    one = {"date": item["date"], "titre": item["titre"], "sport": item.get("sport") or "course",
                           "blocs": item["blocs"], "consigne": item.get("consigne"), "vma_kmh": vma}
                # une clé par séance du plan : deux footings le même jour restent deux ; la semaine renvoyée remplace
                answer = garmin_personal(conn, {**one, "cle": f"plan-{int(plan_id)}-{int(num)}-{k}"})
            except (CoachError, renfo_seances.SessionError) as exc:
                errors.append(f"{item['titre']} : {exc}")
                continue
            if answer.get("a_relier"):
                return {"a_relier": True, "adresse": answer.get("adresse"), "raison": answer.get("raison"),
                        **({"marque": answer["marque"]} if answer.get("marque") else {})}
            sent_watch += 1

    res = _authed(conn, "POST", f"/api/v1/plans/{int(plan_id)}/semaines/{int(num)}/envoi", {})
    stamp = db.now_iso()
    if calendrier.ready(conn):
        for k, item in enumerate(sessions):
            lines = [block_text(b, vma) for b in item.get("blocs") or []]
            for e in (item.get("renfo") or {}).get("exercices") or []:
                lines.append(f"{e['nom']} : {e.get('series')} × {e.get('reps') or '—'}")
            if item.get("consigne"):
                lines.append(f"« {item['consigne']} »")
            conn.execute(calendrier.INSERT, (item["date"], None, None, 1, f"{item['titre']} (plan)"[:200],
                                             "\n".join(lines)[:2000] or None, None, "seance",
                                             item.get("sport") if item.get("sport") in metrics.SPORTS else None,
                                             f"plan:{int(plan_id)}:{int(num)}:{k}", stamp))
    conn.commit()
    return {"plan": res.get("plan"), "seances": len(sessions), "montre": sent_watch, "erreurs": errors[:3]}


def workout_file(conn: sqlite3.Connection, proposal_id: int, student_id: int | None = None) -> tuple[str, bytes]:
    """Le fichier FIT d'une séance proposée : pour l'élève, avec sa VMA ; pour le coach, avec celle de l'élève."""
    from . import workout_fit

    if student_id is None:
        items = json.loads(db.get_meta(conn, META_PROPOSALS) or "[]")
        vma = db.get_settings(conn).get("vma_kmh")
    else:
        page = _authed(conn, "GET", f"/api/v1/eleves/{int(student_id)}/fiche")
        items = page.get("propositions") or []
        vma = (page.get("profil") or {}).get("vma_kmh")
    item = next((i for i in items if i.get("id") == proposal_id), None)
    if not item:
        raise CoachError("Cette séance proposée n'est plus là : elle a été supprimée, ou elle date de plus de "
                         "deux semaines. Ouvre « Mon coach » pour recharger la liste.", 404)
    try:
        return workout_fit.file_name(item), workout_fit.build(item, vma)
    except workout_fit.WorkoutError as exc:
        raise CoachError(str(exc), 400) from None


# ------------------------------------------------- séances sur la montre (Garmin)
def _garmin(conn: sqlite3.Connection, method: str, path: str, payload: dict | None = None) -> dict:
    try:
        return _authed(conn, method, "/api/v1/garmin" + path, payload)
    except CoachError as exc:
        if exc.status == 404 and "Introuvable" in str(exc):
            raise CoachError("L'envoi des séances sur la montre n'est pas encore en place : réessaie demain.", 404) from None
        raise


def garmin_status(conn: sqlite3.Connection) -> dict:
    return _garmin(conn, "GET", "")


def garmin_send(conn: sqlite3.Connection, proposal_id: int) -> dict:
    """« Envoyer sur ma montre » : la séance part (avec ma VMA), ou le relais donne l'adresse de Garmin pour relier
    mon compte d'abord (la séance part alors toute seule au retour de Garmin)."""
    vma = db.get_settings(conn).get("vma_kmh")
    return _garmin(conn, "POST", "/envoyer", {"proposition": int(proposal_id), "vma_kmh": vma})


def garmin_personal(conn: sqlite3.Connection, item: dict) -> dict:
    """Une séance que je me suis composée (renfo…), dans mon calendrier Garmin par le relais du club."""
    if (status(conn).get("compte") or {}).get("role") not in ("eleve", "solo", "coach"):
        raise CoachError("L'envoi sur la montre passe par le relais : relie ce profil (Réglages → Coach et élèves, avec "
                         "ou sans coach), ou télécharge plutôt le fichier .fit.", 409)
    return _garmin(conn, "POST", "/perso", item)


def garmin_course(conn: sqlite3.Connection, item: dict) -> dict:
    """Un parcours, dans Garmin Connect et sur ma montre."""
    if (status(conn).get("compte") or {}).get("role") not in ("eleve", "solo", "coach"):
        raise CoachError("L'envoi sur la montre demande un compte Foulée relié à Garmin : télécharge plutôt le fichier GPX.", 409)
    return _garmin(conn, "POST", "/parcours", item)


def garmin_course_remove(conn: sqlite3.Connection, key: str) -> dict:
    return _garmin(conn, "DELETE", f"/parcours/{key}")


def garmin_link(conn: sqlite3.Connection) -> dict:
    return _garmin(conn, "POST", "/relier", {})


def garmin_unlink(conn: sqlite3.Connection) -> dict:
    return _garmin(conn, "DELETE", "")


def garmin_settings(conn: sqlite3.Connection, coach_allowed: bool) -> dict:
    return _garmin(conn, "PUT", "", {"coach_peut_envoyer": bool(coach_allowed)})


def garmin_coach_send(conn: sqlite3.Connection, proposal_ids: list) -> dict:
    """Côté coach : envoie des séances proposées sur la montre des élèves reliés (qui le permettent)."""
    return _garmin(conn, "POST", "/coach", {"propositions": [int(i) for i in proposal_ids if str(i).isdigit()]})


def pace_for(vma_kmh: float | None, pct: float | None) -> str | None:
    if not vma_kmh or not pct:
        return None
    seconds = 3600 / (vma_kmh * pct / 100)
    minutes, secs = divmod(round(seconds), 60)
    return f"{minutes}:{secs:02d} /km"


def block_text(block: dict, vma_kmh: float | None) -> str:
    reps = block.get("repetitions") or 1
    size = []
    if block.get("duree_min"):
        minutes = block["duree_min"]
        size.append(f"{minutes:g} min" if minutes >= 1 else f"{round(minutes * 60)} s")
    if block.get("distance_m"):
        meters = block["distance_m"]
        size.append(f"{meters / 1000:g} km" if meters >= 1000 else f"{meters:g} m")
    if block.get("libre") and not size:
        size.append("libre (touche Lap)")
    text = f"{block.get('nom') or 'Bloc'} : " + (f"{reps} × " if reps > 1 else "") + " / ".join(size)
    if block.get("pct_vma"):
        pace = pace_for(vma_kmh, block["pct_vma"])
        text += f" à {block['pct_vma']:g} % VMA" + (f" ({pace})" if pace else "")
    elif block.get("zone_fc"):
        text += f" en zone FC {block['zone_fc']:g}"
    if reps > 1 and (block.get("recup_min") or block.get("recup_texte") or block.get("recup_libre")):
        rest = f"{block['recup_min']:g} min" if block.get("recup_min") else "libre (Lap)" if block.get("recup_libre") else ""
        text += f", récup {rest} {block.get('recup_texte') or ''}".rstrip()
    if block.get("note"):
        text += f" — {block['note']}"
    return text


def exchange(conn: sqlite3.Connection, *, force: bool = False) -> dict:
    """Pour un élève relié : envoie l'extrait (après une synchro, ou un changement de choix) et relit les séances
    proposées par le coach. Ne fait rien pour un coach (sauf à double casquette) ni sans accord."""
    if not student_side(conn):
        return {"fait": False}
    accord = local_accord(conn)
    result: dict[str, Any] = {"fait": True}
    if accord is not None:
        data = _authed(conn, "PUT", "/api/v1/partage", snapshot(conn, accord))
        db.set_meta(conn, META_PUSHED, db.now_iso())
        result["envoi"] = data
    page = _authed(conn, "GET", "/api/v1/moi/coach")
    if page.get("accord") and accord is None:  # accord donné depuis un autre appareil
        db.set_meta(conn, META_ACCORD, json.dumps(page["accord"]))
    store_proposals(conn, page.get("propositions") or [])
    conn.commit()
    result["propositions"] = len(page.get("propositions") or [])
    return result


def shares_feeling(conn: sqlite3.Connection) -> bool | None:
    """Partage-t-il son ressenti avec son coach ? None : pas de coach, ou il n'a encore rien choisi."""
    accord = local_accord(conn) if student_side(conn) else None
    return None if accord is None else accord["ressenti"]


def share_feel(conn: sqlite3.Connection, activity_id: str) -> None:
    """Il vient de noter une séance : son coach la voit tout de suite, sans attendre la prochaine synchro. Le relais en panne
    n'empêche pas de noter : elle partira avec le prochain extrait."""
    try:
        if not shares_feeling(conn):
            return
        feel = conn.execute("SELECT rpe, note FROM ressentis WHERE activity_id = ?", (activity_id,)).fetchone()
        data = _authed(conn, "PUT", "/api/v1/partage/ressenti", {"cle": activity_id, "effort": feel["rpe"], "ressenti": feel["note"]})
        if not data.get("recu"):          # une séance toute fraîche, pas encore dans l'extrait
            exchange(conn)
    except Exception as exc:
        log.info("Ressenti non envoyé au relais : %s", exc)


def exchange_quietly(conn: sqlite3.Connection) -> None:
    """Après une synchro : l'échange avec le relais ne doit jamais la faire échouer."""
    try:
        if linked():
            exchange(conn)
    except Exception as exc:  # relais injoignable, session fermée…
        log.info("Échange avec le relais impossible : %s", exc)


def my_page(conn: sqlite3.Connection) -> dict:
    """« Mon coach » : relit le relais (et envoie l'extrait s'il date de plus de 10 minutes)."""
    pushed = db.get_meta(conn, META_PUSHED)
    stale = not pushed or (datetime.now() - datetime.fromisoformat(pushed)).total_seconds() > 600
    exchanged = None
    if stale:
        try:
            exchanged = exchange(conn)
        except CoachError as exc:
            if exc.status == 401:
                raise
    page = _authed(conn, "GET", "/api/v1/moi/coach")
    store_proposals(conn, page.get("propositions") or [])  # le calendrier suit aussitôt
    conn.commit()
    settings = db.get_settings(conn)
    vma = settings.get("vma_kmh")
    for item in page.get("propositions") or []:
        item["lignes"] = [block_text(b, vma) for b in item.get("blocs", [])]
        for block in item.get("blocs", []):
            block["allure"] = pace_for(vma, block.get("pct_vma"))
    page["vma_kmh"] = vma
    page["envoye_le"] = db.get_meta(conn, META_PUSHED)
    page["echange"] = exchanged
    page["accord_local"] = local_accord(conn)
    return page


# ------------------------------------------------------- passerelle vers le relais
PROXY_PATHS = re.compile(r"^(groupe|eleves/\d+/fiche|eleves/\d+/calendrier|moi/calendrier|eleves/\d+/seances/[A-Za-z0-9:_.-]+|propositions(/\d+)?|"
                         r"niveaux|eleves/\d+/(niveau|prepa)|notifications(/essai|/email/code|/email/verifier)?|"
                         r"modeles(/\d+)?|plans(/apercu|/\d+(/semaines/\d+/envoi)?)?|fils(/[A-Za-z0-9:_.-]+)?|messages/\d+(/epingle)?|nouveautes|"
                         r"moi/seances/[A-Za-z0-9:_.-]+|partage/accord|demandes/\d+)$")


def proxy(conn: sqlite3.Connection, method: str, path: str, payload: dict | None = None,
          query: dict | None = None, student: bool = False) -> dict:
    """Relaie vers le relais une page de l'interface (Mes élèves, messages, séances…), avec le jeton de ce profil.
    Seules les routes connues passent ; c'est le relais qui vérifie les droits."""
    if method not in ("GET", "POST", "PUT", "DELETE") or not PROXY_PATHS.match(path or ""):
        raise CoachError("Demande inconnue.", 404)
    suffix = ""
    if query:
        allowed = {k: str(v) for k, v in query.items() if k in ("semaine", "apres", "debut", "fin", "moi") and re.fullmatch(r"[0-9-]{1,12}",
                                                                                                   str(v))}
        if allowed:
            suffix = "?" + "&".join(f"{k}={v}" for k, v in allowed.items())
    if student:  # la double casquette, côté élève (« Mon coach ») ; le relais n'en tient compte que pour elle
        suffix += ("&" if suffix else "?") + "casquette=eleve"
    from urllib.parse import quote

    return _authed(conn, method, "/api/v1/" + quote(path, safe="/:_.-") + suffix, payload)
