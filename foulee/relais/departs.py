"""« Supprimer mon compte » (Foulée en ligne) : le compte se ferme aussitôt, et tout s'efface sept jours plus tard. D'ici là,
rien n'est touché, mais personne n'y entre ni n'y voit : ni son coach, ni Claude. Son membre peut le garder en se
reconnectant (enligne_depart.py), et le retrouve tel qu'il était.

La date et le numéro de chaque compte parti restent dans « departs.json », à côté de la base : une sauvegarde plus ancienne, remise
en place, ne fait revenir personne."""

from __future__ import annotations

import json
import logging
import os
import secrets
import sqlite3
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path

from ..francais import day_text
from . import courriel, hotes, notifs, store

log = logging.getLogger("foulee.relais")

DAYS = 7
MINUTES = 30            # pour cliquer « Le garder », une fois le mot de passe donné
EVERY = 3600
_LOCK = threading.Lock()


def pending(conn: sqlite3.Connection, account_id: int) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM departs WHERE compte_id = ?", (account_id,)).fetchone()


def address(conn: sqlite3.Connection, account_id: int) -> str | None:
    """Où lui écrire : seulement une adresse qu'il a confirmée."""
    mail = notifs.settings(conn, account_id)["email"]
    return mail["adresse"] if mail["verifiee_le"] and courriel.ready() else None


def refusal(conn: sqlite3.Connection, account: sqlite3.Row) -> str | None:
    if account["admin"] and not conn.execute("SELECT 1 FROM comptes WHERE admin = 1 AND actif = 1 AND id != ?", (account["id"],)).fetchone():
        return "Tu es le seul administrateur : sans ton compte, plus personne ne s'occuperait de Foulée."
    return None


def _app() -> str:
    domain = hotes.domain()
    return f"https://app.{domain}" if domain else "Foulée"


def _write_to(conn: sqlite3.Connection, account_id: int, subject: str, text: str) -> None:
    """À lui, tout de suite, même aux heures calmes et sans rien avoir coché : il s'agit de son compte."""
    to = address(conn, account_id)
    if to:
        notifs._queue(conn, lambda: notifs._deliver_email(account_id, "compte", to, subject, text))


# ------------------------------------------------------------------ fermer
def _shut(conn: sqlite3.Connection, account: sqlite3.Row, until: str, keep_session: str | None = None) -> None:
    coach = conn.execute("SELECT nom FROM comptes WHERE id = ?", (account["coach_id"],)).fetchone() if account["coach_id"] else None
    conn.execute("INSERT INTO departs(compte_id, ferme_le, efface_le, role, coach_id, coach_nom) VALUES (?,?,?,?,?,?)",
                 (account["id"], store.now(), until, account["role"], account["coach_id"], coach["nom"] if coach else None))
    if account["role"] == "solo":
        store.cancel_coach_request(conn, account["id"])
    # sans coach le temps d'y réfléchir : son coach ne le voit plus, sans que rien de leur travail ne s'efface
    conn.execute("UPDATE comptes SET actif = 0, coach_id = NULL, role = CASE role WHEN 'eleve' THEN 'solo' ELSE role END WHERE id = ?",
                 (account["id"],))
    conn.execute("DELETE FROM sessions WHERE compte_id = ? AND empreinte IS NOT ?", (account["id"], keep_session))
    for table in ("admin_appareils", "admin_codes", "courriels_attente", "push_attente", "claude_codes", "claude_jetons"):
        conn.execute(f"DELETE FROM {table} WHERE compte_id = ?", (account["id"],))


def close(conn: sqlite3.Connection, account: sqlite3.Row, *, keep_session: str | None = None) -> str:
    """Ferme le compte et prévient ceux que ça touche ; renvoie le moment où tout s'effacera. ``keep_session`` : celle qui relie
    son espace au relais, inutilisable tant que le compte est fermé."""
    why_not = refusal(conn, account)
    if why_not:
        raise store.RelayError(why_not)
    until = (store.local_now() + timedelta(days=DAYS)).replace(microsecond=0).isoformat(sep=" ")
    day, name = day_text(until), account["nom"]
    _write_to(conn, account["id"], f"Foulée : ton compte est fermé, il s'efface le {day}", (
        f"Tu viens de supprimer ton compte « {account['identifiant']} ». Il est fermé, et toutes tes données s'effaceront le {day}.\n\n"
        f"Tu changes d'avis ? D'ici là, connecte-toi sur {_app()} avec ton mot de passe habituel et choisis « Le garder » : tu retrouveras "
        "tout comme avant.\n\nCe n'était pas toi ? Garde ton compte, puis change ton mot de passe."))
    _shut(conn, account, until, keep_session)
    if account["coach_id"]:
        notifs.notify(conn, [account["coach_id"]], "demande", f"Foulée : {name} a supprimé son compte",
                      "Ce compte n'est plus dans ton groupe.", "Du nouveau dans ton groupe.")
    if account["role"] == "coach":
        notifs.notify(conn, _group(conn, account["id"]), "coach_reponse", f"Foulée : {name} quitte Foulée",
                      f"Son compte s'efface le {day}. Le tien reste, avec tes données et ta montre ; tu pourras choisir un autre coach.",
                      "Du nouveau à propos de ton coach.")
    store.after_commit(conn, lambda: _note(account, until))
    log.info("%s supprime son compte : effacé le %s", account["identifiant"], until)
    return until


def _group(conn: sqlite3.Connection, coach_id: int) -> list[int]:
    return [r["id"] for r in conn.execute("SELECT id FROM comptes WHERE coach_id = ? AND role != 'solo' AND actif = 1", (coach_id,))]


# ------------------------------------------------------------------ changer d'avis
def ticket(conn: sqlite3.Connection, account_id: int) -> str:
    """Le bouton « Le garder », montré à qui vient de donner le bon mot de passe."""
    token = secrets.token_urlsafe(32)
    limit = (store.local_now() + timedelta(minutes=MINUTES)).replace(microsecond=0).isoformat(sep=" ")
    conn.execute("UPDATE departs SET jeton = ?, expire_le = ? WHERE compte_id = ?", (store._fingerprint(token), limit, account_id))
    return token


def holder(conn: sqlite3.Connection, token: str | None) -> int | None:
    row = conn.execute("SELECT compte_id FROM departs WHERE jeton = ? AND expire_le > ? AND efface_le > ?",
                       (store._fingerprint(token or ""), store.now(), store.now())).fetchone()
    return row["compte_id"] if row else None


def keep(conn: sqlite3.Connection, account_id: int) -> None:
    """Le compte rouvre, tel qu'il était. Son coach n'est plus là ? Il le garde sans coach, et choisira."""
    from . import garmin_recus

    was = pending(conn, account_id)
    if was is None:
        raise store.RelayError("Ce compte n'est pas en train de s'effacer.")
    name = conn.execute("SELECT nom FROM comptes WHERE id = ?", (account_id,)).fetchone()["nom"]
    coach = conn.execute("SELECT id FROM comptes WHERE id = ? AND role = 'coach' AND actif = 1", (was["coach_id"],)).fetchone()
    lost = bool(was["coach_id"]) and coach is None
    if lost:
        store._forget_sharing(conn, account_id)
        store._forget_work(conn, account_id)
    answer = {"accepte": False, "retire": True, "parti": True, "nom": was["coach_nom"], "le": store.now()}
    conn.execute("UPDATE comptes SET actif = 1, role = ?, coach_id = ?, coach_reponse = ? WHERE id = ?",
                 ("solo" if lost and was["role"] == "eleve" else was["role"], coach["id"] if coach else None,
                  json.dumps(answer, ensure_ascii=False) if lost and was["role"] == "eleve" else None, account_id))
    conn.execute("DELETE FROM departs WHERE compte_id = ?", (account_id,))
    _write_to(conn, account_id, "Foulée : ton compte est rouvert",
              "Tu as choisi de garder ton compte : il ne s'effacera pas, et tu y retrouves tout.\n\n"
              "Claude était relié ? Il faut le reconnecter (Réglages › Claude).\n\n"
              "Ce n'était pas toi ? Change ton mot de passe, et préviens l'administrateur de Foulée.")
    if coach:
        notifs.notify(conn, [coach["id"]], "demande", f"Foulée : {name} garde son compte", "Ce compte revient dans ton groupe, comme avant.",
                      "Du nouveau dans ton groupe.")
    if was["role"] == "coach":
        notifs.notify(conn, _group(conn, account_id), "coach_reponse", f"Foulée : {name} reste", "Finalement, son compte reste ouvert : rien ne change pour toi.",
                      "Du nouveau à propos de ton coach.")
    store.after_commit(conn, lambda: _forget_note(account_id))
    notifs._queue(conn, lambda: garmin_recus.replay(account_id))     # ce que sa montre a envoyé entre-temps attendait là
    log.info("Compte %s gardé", account_id)


# ------------------------------------------------------------------ effacer
def purge() -> int:
    """Les comptes dont les sept jours sont passés ; le nombre de comptes effacés."""
    done = 0
    with store.session() as conn:
        due = [r["compte_id"] for r in conn.execute("SELECT compte_id FROM departs WHERE efface_le <= ?", (store.now(),))]
    for account_id in due:
        try:
            with store.session() as conn:
                account = conn.execute("SELECT c.identifiant FROM comptes c JOIN departs d ON d.compte_id = c.id WHERE c.id = ?",
                                       (account_id,)).fetchone()
                if account is None:                  # gardé à l'instant
                    continue
                to = address(conn, account_id)
                store.delete_account(conn, account_id)
            done += 1
            log.info("Compte %s effacé, à la demande de son membre", account_id)
            if to:
                courriel.send(to, "Foulée : ton compte est effacé",
                              f"C'est fait : ton compte « {account['identifiant']} » et toutes tes données sont effacés de Foulée.\n\n"
                              "Merci d'avoir couru avec nous, et à bientôt sur la piste.",
                              footer="Dernier e-mail de Foulée : ton adresse est effacée elle aussi.")
        except courriel.MailError as exc:
            log.warning("Compte %s effacé, mais l'e-mail n'est pas parti (%s)", account_id, exc)
        except Exception:                            # le prochain tour réessaie, et les autres comptes passent
            log.exception("Effacement du compte %s", account_id)
    return done


def start_ticker() -> None:
    def loop() -> None:
        while True:
            try:
                purge()
            except Exception:                        # le serveur continue quoi qu'il arrive
                log.exception("Effacement des comptes supprimés")
            time.sleep(EVERY)

    threading.Thread(target=loop, name="departs", daemon=True).start()


# ------------------------------------------------------------------ face aux sauvegardes
def _ledger() -> Path:
    return store.db_path().parent / "departs.json"


def _notes() -> list[dict]:
    try:
        saved = json.loads(_ledger().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [n for n in saved if isinstance(n, dict) and {"id", "cree_le", "efface_le"} <= set(n)] if isinstance(saved, list) else []


def _save(notes: list[dict]) -> None:
    path = _ledger()
    draft = path.with_suffix(".tmp")
    draft.write_text(json.dumps(notes, indent=1), encoding="utf-8")
    os.replace(draft, path)


def _note(account: sqlite3.Row, until: str) -> None:
    with _LOCK:
        _save([n for n in _notes() if n["id"] != account["id"]] + [{"id": account["id"], "cree_le": account["cree_le"], "efface_le": until}])


def _forget_note(account_id: int) -> None:
    with _LOCK:
        _save([n for n in _notes() if n["id"] != account_id])


def export() -> str:
    """Pour les sauvegardes : elles emportent la liste des départs avec la base."""
    return json.dumps(_notes())


def adopt(text: str) -> None:
    """Sur un serveur neuf, la liste vient de la sauvegarde qu'on y remet. Ailleurs, celle d'ici fait foi : elle connaît aussi ceux qui
    ont finalement gardé leur compte."""
    with _LOCK:
        if not _ledger().exists():
            _ledger().write_text(text, encoding="utf-8")


def reapply() -> int:
    """Après la remise en place d'une sauvegarde : ceux qui avaient supprimé leur compte entre-temps ne reviennent pas."""
    count = 0
    for gone in _notes():
        with store.session() as conn:
            # le numéro d'un compte effacé peut resservir : la date de création dit si c'est bien lui
            row = conn.execute("SELECT * FROM comptes WHERE id = ? AND cree_le = ?", (gone["id"], gone["cree_le"])).fetchone()
            if row is not None and pending(conn, row["id"]) is None:
                _shut(conn, row, str(datetime.fromisoformat(gone["efface_le"])))
                count += 1
    return count
