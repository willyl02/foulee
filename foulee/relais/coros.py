"""Les montres COROS des membres : relier un compte, lire ses données, y poser ses séances et ses parcours.

Le pendant de ``garmin.py``, par l'accès que COROS ouvre à toute application (``foulee/coros/client.py``). Trois différences :

- **Une seule liaison, pour tout.** Pas d'appli à déclarer ni de clé : Foulée s'inscrit lui-même la première fois, et l'accord
  du membre vaut pour ses données comme pour ses séances.
- **COROS ne prévient pas.** C'est la synchro du membre qui va voir (``foulee/coros/sync.py``).
- **Une séance envoyée ne se retire pas**, elle se corrige seulement. Supprimée ou déplacée dans Foulée, elle reste dans le
  calendrier COROS, renommée « Annulée : … » avec un mot qui dit quoi faire.

Les jetons sont chiffrés comme ceux de Garmin, dans la base du relais. Celle-ci n'est jamais tenue pendant qu'on attend COROS :
une transaction ouverte ferait attendre tous les autres membres.

Nouveauté en test : ``service.PREVIEWS`` dit à qui elle est ouverte.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
import threading
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any

from ..coros import client, parse, seance
from ..coros.client import CorosError
from ..francais import day_text
from ..workout_fit import WorkoutError
from . import espaces, garmin, service, store
from .garmin import GarminError, NeedLink

log = logging.getLogger("foulee.relais.coros")

CALLBACK_PATH = "/coros/retour"
FEATURE = "coros"
APP_KEY = "coros-appli"                   # table meta : le numéro que COROS a donné à Foulée (public, sans secret)
PENDING_MINUTES = 20
REFRESH_MARGIN = 5 * 86400                # l'accès dure 30 jours : renouvelé tranquillement par la synchro, pas au moment d'envoyer
AHEAD_DAYS = 90                           # COROS : une séance se pose d'aujourd'hui à dans 90 jours
KEEP_DAYS = 30                            # une séance envoyée est oubliée un mois après sa date
# coros_liens.historique : une COROS d'avant sa Garmin, reliée juste pour ses anciennes séances. Ce n'est pas sa montre : rien n'y est
# envoyé, et une fois tout lu Foulée n'y retourne plus
PAST, PAST_READ = 1, 2
PLAN_KEYS = "plan-%"                      # la clé d'une séance de plan (coach.send_my_plan_week), pour LIKE

# Posé par l'appli en ligne : lance la première synchro d'un compte tout juste relié
on_linked: Callable[[int], None] | None = None


class CorosRefusal(GarminError):
    """Refus expliqué en français ; ``status`` : le code HTTP à renvoyer à Foulée."""


def _refusal(exc: CorosError) -> CorosRefusal:
    return CorosRefusal(str(exc), 401 if exc.access_refused else 429 if exc.quota else 502)


# ------------------------------------------------------------- l'inscription
def redirect_uri() -> str:
    """Le retour se fait sur l'appli, pas sur le relais : là, on sait qui est connecté dans ce navigateur (``waiting_for``)."""
    from . import hotes

    base = hotes.domain()
    if not base:
        raise CorosRefusal("L'adresse publique de Foulée n'est pas connue : COROS ne saurait pas où te renvoyer.", 503)
    return f"https://app.{base}{CALLBACK_PATH}"


def _app(conn: sqlite3.Connection, *, again: bool = False) -> str:
    """Le numéro de Foulée chez COROS : demandé une fois, gardé tant que ni le serveur ni l'adresse de retour ne changent."""
    row = conn.execute("SELECT value FROM meta WHERE key = ?", (APP_KEY,)).fetchone()
    try:
        known = json.loads(row["value"]) if row else {}
    except ValueError:
        known = {}
    where = {"serveur": client.server(), "retour": redirect_uri()}
    if not again and known.get("client_id") and all(known.get(k) == v for k, v in where.items()):
        return known["client_id"]
    conn.commit()
    client_id = client.register(where["retour"])
    conn.execute("INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                 (APP_KEY, json.dumps({**where, "client_id": client_id, "le": store.now()})))
    log.info("Foulée est inscrite auprès de COROS")
    return client_id


# ----------------------------------------------------------------- la liaison
def link_row(conn: sqlite3.Connection, account_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM coros_liens WHERE compte_id = ?", (account_id,)).fetchone()


def usable(row: sqlite3.Row | None) -> bool:
    """Reliée, et COROS n'a pas retiré l'accès depuis."""
    return row is not None and not row["refus_le"]


def is_open(conn: sqlite3.Connection, account_id: int) -> bool:
    """La nouveauté est-elle ouverte à ce compte ?"""
    row = conn.execute("SELECT admin, testeur FROM comptes WHERE id = ?", (account_id,)).fetchone()
    return row is not None and service.open_to(service.get(conn), FEATURE, {"admin": bool(row["admin"]), "testeur": bool(row["testeur"])})


def _account_of_space() -> int | None:
    """Le compte de l'espace courant (« compte-12 ») ; None hors de Foulée en ligne."""
    from .. import config

    found = re.fullmatch(r"compte-(\d{1,9})", (config.current_profile() or {}).get("id") or "")
    return int(found.group(1)) if found else None


def _space_link() -> sqlite3.Row | None:
    """La liaison de l'espace courant, si la nouveauté lui est ouverte (appelé à chaque synchro : une lecture, pas plus)."""
    account_id = _account_of_space()
    if account_id is None or not store.db_path().exists():
        return None
    with store.session() as conn:
        return link_row(conn, account_id) if is_open(conn, account_id) else None


def connected() -> bool:
    """L'espace courant a-t-il une montre COROS à lire ?"""
    row = _space_link()
    return row is not None and row["historique"] != PAST_READ


def only_past() -> bool:
    """… reliée seulement pour ses anciennes séances ?"""
    row = _space_link()
    return row is not None and row["historique"] == PAST


def past_read() -> None:
    """Les anciennes séances de l'espace courant sont toutes là, avec leurs fichiers."""
    with store.session() as conn:
        conn.execute("UPDATE coros_liens SET historique = ? WHERE compte_id = ? AND historique = ?", (PAST_READ, _account_of_space(), PAST))


def authorize_url(conn: sqlite3.Connection, account_id: int, proposal_id: int | None = None, vma: float | None = None,
                  back: str | None = None, past: bool = False) -> str:
    """Prépare l'accord (et la séance qui attend), et renvoie l'adresse de COROS. ``back`` : la page de Foulée où revenir
    (``hotes.place``). ``past`` : juste pour ses anciennes séances (``PAST``)."""
    if not is_open(conn, account_id):
        raise CorosRefusal("Les montres COROS arrivent bientôt dans Foulée : c'est encore à l'essai.", 403)
    try:
        client_id = _app(conn)
    except CorosError as exc:
        raise _refusal(exc) from None
    limit = (store.local_now() - timedelta(minutes=PENDING_MINUTES)).isoformat(sep=" ")
    conn.execute("DELETE FROM coros_attentes WHERE cree_le < ? OR compte_id = ?", (limit, account_id))
    state, check = client.secrets.token_urlsafe(24), client.verifier()
    conn.execute("INSERT INTO coros_attentes(etat, compte_id, verificateur, client_id, proposition_id, vma_kmh, cree_le, retour, historique) "
                 "VALUES (?,?,?,?,?,?,?,?,?)", (state, account_id, check, client_id, proposal_id, vma, store.now(), back, PAST if past else 0))
    return client.authorize_url(client_id, redirect_uri(), state, check)


def _pending(conn: sqlite3.Connection, state: str | None) -> sqlite3.Row | None:
    limit = (store.local_now() - timedelta(minutes=PENDING_MINUTES)).isoformat(sep=" ")
    return conn.execute("SELECT * FROM coros_attentes WHERE etat = ? AND cree_le >= ?", (state or "", limit)).fetchone()


def waiting_for(conn: sqlite3.Connection, state: str | None) -> dict | None:
    """Le compte (numéro, nom) auquel cet accord reliera une montre, et la page d'où il est parti ; None s'il a expiré ou déjà servi."""
    pending = _pending(conn, state)
    row = conn.execute("SELECT id, nom FROM comptes WHERE id = ?", (pending["compte_id"],)).fetchone() if pending else None
    return {**dict(row), "retour": pending["retour"]} if row else None


def complete(conn: sqlite3.Connection, state: str | None, code: str | None, error: str | None) -> dict:
    """Retour de COROS : relie le compte, puis envoie la séance qui attendait. Renvoie ce que montre la page de retour."""
    pending = _pending(conn, state)
    if pending is None:
        return {"ok": False, "titre": "Lien expiré",
                "texte": "Cette autorisation a expiré ou a déjà servi. Reviens dans Foulée et clique de nouveau sur « Relier »."}
    conn.execute("DELETE FROM coros_attentes WHERE etat = ?", (pending["etat"],))
    if error or not code:
        return {"ok": False, "titre": "Compte COROS non relié",
                "texte": "COROS n'a pas donné l'accès : rien n'a été relié. Tu peux recommencer quand tu veux depuis Foulée."}
    account_id = pending["compte_id"]
    conn.commit()
    try:
        tokens = client.exchange(pending["client_id"], redirect_uri(), code, pending["verificateur"])
    except CorosError as exc:
        if exc.access_refused:                       # l'inscription a pu être oubliée par COROS : on en refera une
            conn.execute("DELETE FROM meta WHERE key = ?", (APP_KEY,))
        return {"ok": False, "titre": "Liaison avec COROS impossible", "texte": f"{exc} Relance la liaison depuis Foulée."}
    before = link_row(conn, account_id)
    past = PAST if pending["historique"] and (before is None or before["historique"]) else 0     # déjà sa montre : elle le reste
    # Reliée pour son passé, elle ne reçoit rien ; reliée comme sa montre, c'est la nouvelle : ses séances partent dessus. Reliée de
    # nouveau, ses choix d'avant tiennent
    main = 0 if past else 1 if before is None or before["historique"] else before["principale"]
    conn.execute("INSERT INTO coros_liens(compte_id, jetons, relie_le, principale, historique) VALUES (?,?,?,?,?) ON CONFLICT(compte_id) "
                 "DO UPDATE SET jetons = excluded.jetons, relie_le = excluded.relie_le, refus_le = NULL, principale = excluded.principale, "
                 "historique = excluded.historique", (account_id, garmin._seal(tokens), store.now(), main, past))
    conn.commit()
    log.info("Compte %s relié à COROS%s", account_id, " pour ses anciennes séances" if past else "")
    _begin(conn, account_id)
    done = {"ok": True, "titre": "Compte COROS relié",
            "texte": "C'est fait. " + ("Tes anciennes séances arrivent dans Foulée, les plus récentes d'abord." if past else
                                       "Tes séances et tes nuits arrivent dans Foulée dans quelques minutes, les plus récentes d'abord."
                                       if before is None else "Tout repart comme avant.")}
    if pending["proposition_id"]:
        row = conn.execute("SELECT * FROM propositions WHERE id = ? AND eleve_id = ?",
                           (pending["proposition_id"], account_id)).fetchone()
        if row is not None:
            try:
                sent = send(conn, row, pending["vma_kmh"], by="eleve")
            except (GarminError, NeedLink, WorkoutError) as exc:
                done["texte"] += f" La séance « {row['titre']} » n'est pas partie : {exc} Réessaie depuis Foulée."
            else:
                done["texte"] = (f"Ton compte est relié, et la séance « {row['titre']} » est dans ton calendrier COROS pour le "
                                 f"{day_text(sent['date'], weekday=False)}. Ouvre l'appli COROS pour qu'elle passe sur ta montre.")
    return done


def _begin(conn: sqlite3.Connection, account_id: int) -> None:
    """Tout juste reliée : son espace le sait, et la première lecture part sans attendre la prochaine synchro."""
    _in_space(account_id, _from_the_start if link_row(conn, account_id)["historique"] else _arrive)
    if on_linked is not None:
        store.after_commit(conn, lambda: on_linked(account_id))


def _in_space(account_id: int, change: Callable[[sqlite3.Connection], None]) -> None:
    """Ce qu'une liaison ou un envoi change dans l'espace du membre. Au mieux : ce qui est fait chez COROS est fait, et la prochaine
    synchro rattrape le reste."""
    from .. import db

    if not espaces.exists(account_id):
        return
    try:
        with espaces.using(account_id), db.session() as space:
            change(space)
            space.commit()
    except Exception:
        log.exception("Espace %s non mis à jour après un échange avec COROS", account_id)


def _allowed(space: sqlite3.Connection) -> None:
    """L'espace avait noté que COROS refusait l'accès : ce n'est plus vrai."""
    from .. import db
    from ..coros import sync

    db.delete_meta(space, sync.REFUSED)


def _from_the_start(space: sqlite3.Connection) -> None:
    """Une montre d'avant : ses séances se lisent en entier, même si une première lecture n'avait rien trouvé de récent."""
    from .. import db
    from ..coros import sync

    _allowed(space)
    db.delete_sync_state(space, sync.SOURCE, "seances")


def _arrive(space: sqlite3.Connection) -> None:
    """Le calendrier vient avec la montre."""
    from ..coros import sync

    _allowed(space)
    sync.arrive(space)


def _leave(space: sqlite3.Connection) -> None:
    from ..coros import sync

    _allowed(space)
    sync.leave(space)


_LOCKS: dict[int, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _lock(account_id: int) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(account_id, threading.Lock())


def _access(conn: sqlite3.Connection, account_id: int, refused: str | None = None) -> str:
    """Un jeton valable, renouvelé quelques jours avant sa fin. ``refused`` : celui que COROS vient de refuser.

    Le jeton de renouvellement ne sert qu'une fois : la synchro et un envoi qui s'en serviraient ensemble perdraient la liaison.
    D'où le verrou, pris après avoir rendu la base, et la relecture une fois dedans."""
    def read() -> dict:
        row = link_row(conn, account_id)
        tokens = garmin._open(row["jetons"]) if row else None
        if not tokens or (row["refus_le"] and refused is None):
            raise CorosError("Relie ton compte COROS.", access_refused=True)
        return tokens

    def good(tokens: dict) -> bool:
        return tokens["access"] != refused and tokens["expire"] - REFRESH_MARGIN > datetime.now().timestamp()

    tokens = read()
    if good(tokens):
        return tokens["access"]
    conn.commit()
    with _lock(account_id):
        tokens = read()
        if good(tokens):
            return tokens["access"]
        try:
            fresh = client.refresh(tokens)
        except CorosError as exc:
            if exc.access_refused:
                conn.execute("UPDATE coros_liens SET refus_le = ? WHERE compte_id = ?", (store.now(), account_id))
                conn.commit()
                log.info("COROS a retiré l'accès du compte %s", account_id)
            elif tokens["access"] != refused and tokens["expire"] > datetime.now().timestamp() + 60:
                return tokens["access"]              # COROS ne répond pas, mais l'accès vaut encore quelques jours
            raise
        conn.execute("UPDATE coros_liens SET jetons = ?, refus_le = NULL WHERE compte_id = ?", (garmin._seal(fresh), account_id))
        conn.commit()
        return fresh["access"]


def session(account_id: int, conn: sqlite3.Connection | None = None) -> client.CorosSession:
    """De quoi appeler COROS pour ce compte. ``conn`` : la base du relais, si l'appelant la tient déjà ; sinon elle ne s'ouvre
    que le temps de lire ou de renouveler le jeton."""
    last = {"token": ""}

    def access(force: bool) -> str:
        refused = last["token"] if force else None
        if conn is not None:
            last["token"] = _access(conn, account_id, refused)
            conn.commit()
        else:
            with store.session() as own:
                last["token"] = _access(own, account_id, refused)
        return last["token"]
    return client.CorosSession(access)


def space_session() -> client.CorosSession:
    """La même, pour l'espace courant (la synchro)."""
    account_id = _account_of_space()
    if account_id is None:
        raise CorosError("Relie ton compte COROS.", access_refused=True)
    return session(account_id)


def forget(conn: sqlite3.Connection, account_id: int) -> None:
    for table in ("coros_liens", "coros_attentes", "coros_envois", "coros_parcours"):
        conn.execute(f"DELETE FROM {table} WHERE compte_id = ?", (account_id,))


def unlink(conn: sqlite3.Connection, account_id: int, *, erase: bool = False) -> None:
    """Délier : l'accord est rendu à COROS (s'il répond), les jetons sont effacés. Ce qui est déjà dans Foulée y reste, sauf si le
    membre demande de l'effacer aussi."""
    row = link_row(conn, account_id)
    tokens = garmin._open(row["jetons"]) if row else None
    forget(conn, account_id)
    conn.commit()
    if tokens:
        try:
            client.revoke(tokens)
        except CorosError as exc:
            log.info("Accord non rendu à COROS pour %s : %s", account_id, exc)
    if row is not None:
        log.info("Compte %s délié de COROS", account_id)
    if erase:
        espaces.erase_source(conn, account_id, "coros")
    _in_space(account_id, _leave)


# ------------------------------------------------------------- ce que voit Foulée
def status(conn: sqlite3.Connection, account: sqlite3.Row) -> dict:
    row = link_row(conn, account["id"])
    return {"ouvert": is_open(conn, account["id"]), "relie": row is not None, "relie_le": row["relie_le"] if row else None,
            "refus": row["refus_le"] if row else None, "principale": bool(row["principale"]) if row else True,
            # reliée juste pour ses anciennes séances ; « fini » : elles sont toutes là
            "historique": bool(row and row["historique"]), "fini": bool(row and row["historique"] == PAST_READ),
            "coach_peut_envoyer": bool(row["coach_peut_envoyer"]) if row else True,
            "garmin": garmin.link_row(conn, account["id"]) is not None}


def set_options(conn: sqlite3.Connection, account_id: int, *, main: bool | None = None, coach_allowed: bool | None = None) -> None:
    row = link_row(conn, account_id)
    if row is None:
        raise CorosRefusal("Relie d'abord ton compte COROS.")
    for column, value in (("principale", main), ("coach_peut_envoyer", coach_allowed)):
        if value is not None:
            conn.execute(f"UPDATE coros_liens SET {column} = ? WHERE compte_id = ?", (int(value), account_id))
    if main and row["historique"]:                   # celle d'avant redevient la sienne : ses nuits et son calendrier viennent aussi
        conn.execute("UPDATE coros_liens SET historique = 0 WHERE compte_id = ?", (account_id,))
        conn.commit()
        _begin(conn, account_id)


# ---------------------------------------------------------------- les envois
def _floors(account_id: int, item: dict) -> list[float] | None:
    """Les bas des zones cardio du membre, tels que ses Réglages les calculent : COROS veut des battements."""
    from .. import analysis, db

    if not any(b.get("zone_fc") for b in item.get("blocs") or []) or not espaces.exists(account_id):
        return None
    try:
        with espaces.using(account_id), db.session(readonly=True) as space:
            return [float(x) for x in analysis.hr_profile(space, db.get_settings(space))["floors"]]
    except Exception:  # sans elles, l'étape part sans cible cardio : son commentaire dit la zone
        log.exception("Zones cardio illisibles pour le compte %s", account_id)
        return None


def _key(day: str) -> str:
    return day.replace("-", "")


def _find(calls: client.CorosSession, day: str, name: str, known: set[str]) -> str | None:
    """La séance qui porte ce nom ce jour-là dans le calendrier COROS, parmi celles que Foulée ne connaît pas encore."""
    items = parse.schedule(calls.call("queryTrainingSchedule", startDate=_key(day), endDate=_key(day)).text)
    return next((i["id"] for i in reversed(items) if i["titre"] == name and i["id"] not in known), None)


def _known(conn: sqlite3.Connection, account_id: int, day: str) -> set[str]:
    return {r["id_in_plan"] for r in conn.execute("SELECT id_in_plan FROM coros_envois WHERE compte_id = ? AND date = ?", (account_id, day))}


def _create(calls: client.CorosSession, day: str, course: dict, known: set[str]) -> str:
    try:
        reply = calls.call("createScheduledWorkout", date=_key(day), course=course)
    except CorosError as exc:
        # pas de réponse ne veut pas dire pas de séance : on regarde avant de laisser recommencer, sinon elle serait là deux fois
        if exc.unsure:
            try:
                found = _find(calls, day, course["courseName"], known)
            except CorosError:
                found = None
            if found:
                return found
        raise
    found = parse.identifier(reply.text, reply.data) or _find(calls, day, course["courseName"], known)
    if not found:
        log.warning("Séance créée chez COROS, sans numéro lisible : %s", " ".join(reply.text.split())[:200])
        raise CorosError("COROS n'a pas confirmé la séance : regarde ton calendrier COROS avant de la renvoyer.")
    return found


def _cancel(calls: client.CorosSession, sent: sqlite3.Row, reason: str) -> bool:
    """La séance reste chez COROS, renommée. Déjà passée, déjà courue ou déjà supprimée là-bas : il n'y a rien à faire."""
    if sent["date"] < store.local_now().date().isoformat():
        return True
    try:
        calls.call("updateScheduledWorkout", date=_key(sent["date"]), idInPlan=sent["id_in_plan"],
                   course=seance.cancelled(json.loads(sent["cours"]), reason))
    except (CorosError, ValueError) as exc:
        log.info("Séance %s non renommée chez COROS : %s", sent["id_in_plan"], exc)
        return False
    return True


def _put(conn: sqlite3.Connection, account_id: int, item: dict, vma: float | None, day: str, previous: sqlite3.Row | None,
         *, proposal: sqlite3.Row | None = None, key: str | None = None, by: str = "eleve") -> tuple[dict, str]:
    """Pose la séance dans le calendrier COROS, ou corrige celle déjà envoyée. Renvoie ce qu'on en dit, et son numéro là-bas."""
    today = store.local_now().date()
    if day > (today + timedelta(days=AHEAD_DAYS)).isoformat():
        raise CorosRefusal(f"COROS n'accepte une séance que {AHEAD_DAYS} jours à l'avance au plus : renvoie-la quand sa date approchera.")
    course = seance.build(item, vma, floors=_floors(account_id, item))
    known, calls = _known(conn, account_id, day), session(account_id, conn)
    conn.commit()
    ident = None
    try:
        if previous is not None and previous["date"] == day:
            try:
                calls.call("updateScheduledWorkout", date=_key(day), idInPlan=previous["id_in_plan"], course=course)
                ident = previous["id_in_plan"]
            except CorosError as exc:
                if exc.access_refused or exc.unsure or exc.quota or exc.missing:
                    raise
                log.info("Séance %s non corrigée chez COROS (%s) : une nouvelle est créée", previous["id_in_plan"], exc)
        if ident is None:
            ident = _create(calls, day, course, known)
            if previous is not None and previous["date"] != day:
                _cancel(calls, previous, f"Déplacée au {day_text(day, weekday=False)} dans Foulée.")
    except CorosError as exc:
        if exc.access_refused:
            raise NeedLink(authorize_url(conn, account_id, proposal["id"] if proposal is not None else None, vma), str(exc)) from None
        raise _refusal(exc) from None
    stamp = store.now()
    if previous is not None:
        conn.execute("DELETE FROM coros_envois WHERE id = ?", (previous["id"],))
    conn.execute("INSERT INTO coros_envois(compte_id, proposition_id, cle, titre, date, id_in_plan, cours, envoye_le, par, version, "
                 "vma_kmh) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                 (account_id, proposal["id"] if proposal is not None else None, key, item["titre"], day, ident,
                  json.dumps(course, ensure_ascii=False), stamp, by, proposal["modifie_le"] if proposal is not None else None, vma))
    limit = (today - timedelta(days=KEEP_DAYS)).isoformat()
    conn.execute("DELETE FROM coros_envois WHERE date < ? AND proposition_id IS NULL", (limit,))
    log.info("Séance envoyée sur le compte COROS de %s (%s)", account_id, by)
    return {"date": day, "envoye_le": stamp, "par": by, "marque": "coros", "remplace": previous is not None}, ident


def _sent(conn: sqlite3.Connection, proposal_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM coros_envois WHERE proposition_id = ?", (proposal_id,)).fetchone()


def send(conn: sqlite3.Connection, row: sqlite3.Row, vma: float | None, *, by: str) -> dict:
    """Envoie une séance du coach dans le calendrier COROS de son élève."""
    student_id = row["eleve_id"]
    vma = vma or garmin._shared_vma(conn, student_id)
    if not usable(link_row(conn, student_id)):
        raise NeedLink(authorize_url(conn, student_id, row["id"], vma))
    day = max(row["date"], store.local_now().date().isoformat())
    return _put(conn, student_id, garmin._item(row), vma, day, _sent(conn, row["id"]), proposal=row, by=by)[0]


def personal_send(conn: sqlite3.Connection, account: sqlite3.Row, payload: dict) -> dict:
    """Une séance composée dans l'Atelier, ou une semaine de son plan : dans son calendrier COROS, à sa date."""
    item, day, vma = garmin.personal_item(payload)
    if not usable(link_row(conn, account["id"])):
        return {"a_relier": True, "adresse": authorize_url(conn, account["id"]), "marque": "coros"}
    key = garmin._personal_key(payload)
    # Comme chez Garmin : la même séance de l'Atelier renvoyée le même jour se corrige, un autre jour elle s'y ajoute (on refait bien
    # le même seuil chaque mardi). Celle d'un plan n'a qu'une date : elle se déplace
    previous = conn.execute("SELECT * FROM coros_envois WHERE compte_id = ? AND proposition_id IS NULL AND "
                            "((cle = ? AND (date = ? OR cle LIKE ?)) OR (date = ? AND titre = ? AND (cle IS NULL OR ? IS NULL))) "
                            "ORDER BY id DESC LIMIT 1", (account["id"], key, day, PLAN_KEYS, day, item["titre"], key)).fetchone()
    try:
        sent, ident = _put(conn, account["id"], item, vma, day, previous, key=key)
    except NeedLink as need:
        return {"a_relier": True, "adresse": need.url, "raison": need.reason or None, "marque": "coros"}
    except WorkoutError as exc:
        raise CorosRefusal(str(exc)) from None
    garmin._remember_sent(account["id"], item["titre"], item, day)
    if not (key or "").startswith(PLAN_KEYS[:-1]):   # la semaine d'un plan s'écrit d'elle-même dans le calendrier (coach.send_my_plan_week)
        from ..coros import sync

        before = (previous["date"], previous["id_in_plan"]) if previous is not None else None
        _in_space(account["id"], lambda space: sync.place(space, item, day, ident, before))
    return {"envoi": sent}


def follow_update(conn: sqlite3.Connection, proposal_id: int) -> None:
    """Le coach modifie une séance déjà envoyée : elle est corrigée chez COROS (ou marquée « à renvoyer »)."""
    sent = _sent(conn, proposal_id)
    row = conn.execute("SELECT * FROM propositions WHERE id = ?", (proposal_id,)).fetchone()
    if sent is None or row is None or row["date"] < store.local_now().date().isoformat():
        return                                       # une séance passée qu'on range : COROS n'en ferait rien, sinon la remettre à aujourd'hui
    try:
        send(conn, row, sent["vma_kmh"], by=sent["par"])
    except (GarminError, NeedLink, WorkoutError) as exc:
        message = exc.reason if isinstance(exc, NeedLink) and exc.reason else str(exc)
        conn.execute("UPDATE coros_envois SET erreur = ? WHERE proposition_id = ?", (message[:300], proposal_id))


def withdraw(conn: sqlite3.Connection, proposal_id: int) -> None:
    """Le coach supprime une séance : dans le calendrier COROS de l'élève, elle dit qu'elle est annulée."""
    sent = _sent(conn, proposal_id)
    if sent is None:
        return
    if usable(link_row(conn, sent["compte_id"])):
        calls = session(sent["compte_id"], conn)
        conn.commit()
        _cancel(calls, sent, "Supprimée par ton coach dans Foulée.")
    conn.execute("DELETE FROM coros_envois WHERE proposition_id = ?", (proposal_id,))


def sent_map(conn: sqlite3.Connection, student_id: int) -> dict[int, dict]:
    rows = conn.execute("SELECT s.*, p.modifie_le FROM coros_envois s JOIN propositions p ON p.id = s.proposition_id "
                        "WHERE s.compte_id = ?", (student_id,)).fetchall()
    return {r["proposition_id"]: {"date": r["date"], "envoye_le": r["envoye_le"], "par": r["par"], "marque": "coros",
                                  "a_jour": r["version"] == r["modifie_le"] and not r["erreur"], "erreur": r["erreur"]} for r in rows}


def already_planned() -> set[tuple[str, str]]:
    """(jour, numéro) des séances envoyées chez COROS que l'espace courant a déjà dans son calendrier, celles du coach et des plans :
    la synchro ne les rapporte pas une seconde fois. Une séance de l'Atelier, elle, n'est écrite nulle part ailleurs."""
    account_id = _account_of_space()
    if account_id is None:
        return set()
    with store.session() as conn:
        return {(r["date"], r["id_in_plan"]) for r in conn.execute(
            "SELECT date, id_in_plan FROM coros_envois WHERE compte_id = ? AND (proposition_id IS NOT NULL OR cle LIKE ?)",
            (account_id, PLAN_KEYS))}


# --------------------------------------------------------------- les parcours
def send_route(conn: sqlite3.Connection, account_id: int, payload: Any) -> dict:
    """Un parcours, dans l'appli COROS ; de là, le membre le met sur sa montre (COROS ne laisse pas l'y pousser)."""
    from ..parcours import mes_parcours
    from . import garmin_parcours

    key, name, trace, _sport = garmin_parcours.read(payload)
    if not usable(link_row(conn, account_id)):
        return {"a_relier": True, "adresse": authorize_url(conn, account_id), "marque": "coros"}
    calls = session(account_id, conn)
    conn.commit()
    try:
        calls.call("uploadRouteFile", fileName=f"foulee-{key}.gpx", fileContent=mes_parcours.gpx(trace, name), routeName=name[:95],
                   routeType=2)
    except CorosError as exc:
        if exc.access_refused:
            return {"a_relier": True, "adresse": authorize_url(conn, account_id), "raison": str(exc), "marque": "coros"}
        if re.search(r"already|exist|duplicate", exc.detail, re.I):
            raise CorosRefusal("Ce parcours est déjà dans ton appli COROS. Pour le remplacer, supprime-le d'abord là-bas.", 409) from None
        raise _refusal(exc) from None
    stamp = store.now()
    conn.execute("INSERT INTO coros_parcours(compte_id, cle, envoye_le) VALUES (?,?,?) ON CONFLICT(compte_id, cle) DO UPDATE SET "
                 "envoye_le = excluded.envoye_le", (account_id, key, stamp))
    return {"envoi": {"envoye_le": stamp, "marque": "coros"}}


def remove_route(conn: sqlite3.Connection, account_id: int, key: str) -> bool:
    """Oublie qu'il est parti. Renvoie True s'il l'était : COROS ne laisse pas le retirer d'ici, l'interface le dit."""
    return conn.execute("DELETE FROM coros_parcours WHERE compte_id = ? AND cle = ?", (account_id, key)).rowcount > 0
