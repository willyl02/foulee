"""Un code par e-mail pour entrer dans l'administration (/admin).

De là, on télécharge une sauvegarde, donc les séances et le sommeil de tout le monde : un mot de passe volé ne doit pas
suffire. Sur un appareil nouveau, un code à six chiffres part à l'adresse de l'administrateur ; l'appareil est ensuite retenu
30 jours, et un e-mail annonce son arrivée. Foulée de tous les jours, elle, ne demande rien de plus.

L'adresse des codes est celle de ses notifications, confirmée, le jour du premier code ; elle n'en bouge plus que d'ici. Sinon
le voleur n'aurait qu'à mettre la sienne dans les Réglages. Quand l'e-mail n'arrive pas, une commande sur le serveur affiche
un code de secours (« sudo foulee relais code-admin »).
"""

from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
import sqlite3
from datetime import datetime, timedelta

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from .enligne_compte import COOKIE as SESSION
from .enligne_compte import _admin, account_of
from .enligne_pages import esc, page
from .relais import courriel, notifs, store

log = logging.getLogger("foulee.enligne")

COOKIE = "foulee_admin"
DAYS = 30
MINUTES = 15
TRIES = 5
PER_HOUR = 5
COMMAND = "sudo foulee relais code-admin"
FOOTER = "E-mail envoyé par Foulée, à l'administrateur du serveur."


def _later(**delay) -> str:
    return (store.local_now() + timedelta(**delay)).replace(microsecond=0).isoformat(sep=" ")


# ------------------------------------------------------------------ les appareils retenus
def device_name(agent: str) -> str:
    """« Chrome sur Windows », lu dans ce que le navigateur dit de lui (jamais recopié tel quel : n'importe qui l'écrit)."""
    browsers = (("Edge", "Edg"), ("Opera", "OPR/"), ("Firefox", "Firefox/|FxiOS/"), ("Chrome", "Chrome/|CriOS/"), ("Safari", "Safari/"))
    systems = (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android"), ("Windows", "Windows"), ("Mac", "Macintosh"), ("Linux", "Linux"))

    def first(names) -> str | None:
        return next((name for name, sign in names if re.search(sign, agent or "")), None)

    browser, system = first(browsers), first(systems)
    return f"{browser or 'Un navigateur'}{f' sur {system}' if system else ''}"


def remember(conn: sqlite3.Connection, account_id: int, name: str = "Un navigateur") -> str:
    """L'appareil peut entrer pendant 30 jours ; renvoie le jeton à y poser (gardé ici en empreinte seulement)."""
    token = secrets.token_urlsafe(32)
    conn.execute("DELETE FROM admin_appareils WHERE expire_le < ?", (store.now(),))
    conn.execute("INSERT INTO admin_appareils(empreinte, compte_id, nom, cree_le, expire_le) VALUES (?,?,?,?,?)",
                 (store._fingerprint(token), account_id, name, store.now(), _later(days=DAYS)))
    return token


def device(request: Request, account_id: int) -> sqlite3.Row | None:
    """L'appareil de cette demande, s'il a déjà donné le code (None : il faut le demander)."""
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    with store.session() as conn:
        return conn.execute("SELECT * FROM admin_appareils WHERE empreinte = ? AND compte_id = ? AND expire_le >= ?",
                            (store._fingerprint(token), account_id, store.now())).fetchone()


# ------------------------------------------------------------------ l'adresse où partent les codes
def _confirmed(conn: sqlite3.Connection, account_id: int) -> str | None:
    email = notifs.settings(conn, account_id)["email"]
    return email["adresse"] if email["adresse"] and email["verifiee_le"] else None


def _kept(conn: sqlite3.Connection, account_id: int) -> str | None:
    row = conn.execute("SELECT adresse FROM admin_adresses WHERE compte_id = ?", (account_id,)).fetchone()
    return row["adresse"] if row else None


def address(conn: sqlite3.Connection, account_id: int) -> str | None:
    return _kept(conn, account_id) or _confirmed(conn, account_id)


def _keep(conn: sqlite3.Connection, account_id: int, value: str) -> None:
    conn.execute("INSERT INTO admin_adresses(compte_id, adresse, depuis) VALUES (?,?,?) ON CONFLICT(compte_id) DO UPDATE SET "
                 "adresse = excluded.adresse, depuis = excluded.depuis", (account_id, value, store.now()))


def _masked(value: str) -> str:
    return f"{value[0]}•••@{value.rsplit('@', 1)[1]}"


# ------------------------------------------------------------------ les codes
def _digest(account_id: int, pin: str) -> str:
    return hashlib.sha256(f"foulee-admin:{account_id}:{pin}".encode()).hexdigest()


def _new(conn: sqlite3.Connection, account_id: int, session: str | None) -> str:
    """Un code pour cette session (sans session : de secours, pour n'importe laquelle) ; il remplace le précédent."""
    pin = store._new_pin()
    conn.execute("UPDATE admin_codes SET expire_le = '' WHERE compte_id = ? AND session IS ?", (account_id, session))
    conn.execute("INSERT INTO admin_codes(compte_id, session, code, expire_le, cree_le) VALUES (?,?,?,?,?)",
                 (account_id, session, _digest(account_id, pin), _later(minutes=MINUTES), store.now()))
    return pin


def rescue(conn: sqlite3.Connection, account_id: int) -> str:
    return _new(conn, account_id, None)


def _waiting(conn: sqlite3.Connection, account_id: int, session: str | None, *, rescue: bool = True) -> list[sqlite3.Row]:
    """Les codes qui valent encore pour cette session."""
    return conn.execute("SELECT * FROM admin_codes WHERE compte_id = ? AND expire_le >= ? AND essais < ? AND "
                        f"(session = ?{' OR session IS NULL' if rescue else ''})", (account_id, store.now(), TRIES, session)).fetchall()


def send(conn: sqlite3.Connection, account_id: int, session: str) -> str:
    """Envoie un code ; renvoie l'adresse où il est parti. Cinq codes par heure au plus."""
    conn.execute("DELETE FROM admin_codes WHERE cree_le < ?", ((store.local_now() - timedelta(hours=1)).isoformat(sep=" ", timespec="seconds"),))
    to = address(conn, account_id)
    if to is None:
        raise store.RelayError("Aucune adresse confirmée.")
    sent = conn.execute("SELECT COUNT(*) FROM admin_codes WHERE compte_id = ? AND session IS NOT NULL", (account_id,)).fetchone()[0]
    if sent >= PER_HOUR:
        raise store.RelayError("Trop de codes demandés : réessaie dans une heure.")
    pin = _new(conn, account_id, session)
    conn.commit()                                       # rien ne reste verrouillé pendant que le service d'envoi répond
    try:
        courriel.send(to, f"Foulée : ton code {pin}",
                      f"Ton code pour entrer dans l'administration de Foulée : {pin}\n\nIl vaut {MINUTES} minutes, dans le "
                      "navigateur qui l'a demandé.\n\nCe n'est pas toi ? Alors quelqu'un connaît ton mot de passe : change-le tout "
                      "de suite dans Foulée (Réglages → Club et coach). Sans ce code, il n'entre pas.", footer=FOOTER)
    except courriel.MailError:                          # un essai raté ne compte pas parmi les cinq
        conn.execute("DELETE FROM admin_codes WHERE code = ?", (_digest(account_id, pin),))
        raise
    return to


def confirm(conn: sqlite3.Connection, account_id: int, session: str, typed: str) -> None:
    """Le code reçu, ou celui de secours. Un code faux compte un essai ; cinq au plus par code."""
    rows = _waiting(conn, account_id, session)
    if not rows:
        raise store.RelayError("Ce code ne vaut plus. Demande un nouveau code.")
    digest = _digest(account_id, re.sub(r"\D", "", typed or ""))
    if not any(hmac.compare_digest(digest, row["code"]) for row in rows):
        conn.execute(f"UPDATE admin_codes SET essais = essais + 1 WHERE id IN ({','.join('?' * len(rows))})", [row["id"] for row in rows])
        conn.commit()                                   # compté, même si la suite refuse
        left = TRIES - 1 - min(row["essais"] for row in rows)
        raise store.RelayError(f"Code incorrect ({left} essai{'s' if left > 1 else ''} restant{'s' if left > 1 else ''})." if left
                               else "Code incorrect. Demande un nouveau code.")
    conn.execute("DELETE FROM admin_codes WHERE compte_id = ?", (account_id,))


# ------------------------------------------------------------------ la page
def _page(note: str = "", *, to: str | None = None, why: str = "", retry: bool = False, status: int = 200) -> HTMLResponse:
    """``to`` : où le code est parti. Sinon ``why`` dit pourquoi il n'est pas parti, et il reste le code de secours."""
    intro = (f"""<p>Un code à six chiffres vient de partir à <b>{esc(_masked(to))}</b>. Tape-le ici : cet appareil sera retenu
{DAYS} jours.</p><p class="hint">Il vaut {MINUTES} minutes. Rien reçu ? Regarde dans les indésirables.</p>""" if to else f"<p>{why}</p>")
    again = '<form method="post" action="/admin/code/renvoyer"><button type="submit">Renvoyer un code</button></form>' if to or retry else ""
    return page("Administration", f"""<div class="card"><h1>Un code pour entrer</h1>
{intro}{note}
<form method="post" action="/admin/code">
<label>{"Code reçu par e-mail" if to else "Code de secours"}<input type="text" name="code" inputmode="numeric" autocomplete="one-time-code" maxlength="9" pattern="[0-9 ]*" required autofocus></label>
<button class="primary" type="submit">Entrer</button></form>{again}</div>
<p class="hint">{"L'e-mail n'arrive pas ? " if to else ""}Une commande sur le serveur affiche un code de secours :
<code>{COMMAND}</code></p>
<p class="hint"><a href="/">Retour à Foulée</a></p>""", status=status)


def ask(request: Request, account: dict, *, again: bool = False) -> HTMLResponse:
    """L'appareil n'est pas connu : le code part (une fois, pas à chaque rechargement), et la page l'attend."""
    session = store._fingerprint(request.cookies.get(SESSION) or "")
    if not courriel.ready():
        return _page(why="Ce serveur ne sait pas encore envoyer d'e-mails : il te faut un code de secours.")
    with store.session() as conn:
        to = address(conn, account["id"])
        if to is None:
            return _page(why="Confirme d'abord ton adresse e-mail dans Foulée : <a href=\"/#/reglages?section=notifications\">Réglages → "
                             "Notifications</a>. Le code pour entrer ici partira à cette adresse.")
        if not again and _waiting(conn, account["id"], session, rescue=False):
            return _page(to=to)
        try:
            send(conn, account["id"], session)
        except store.RelayError as exc:
            return _page(f'<p class="msg">{esc(exc)}</p>', to=to, status=429)
        except courriel.MailError as exc:
            log.warning("Code de l'administration : l'e-mail n'est pas parti (%s)", exc)
            return _page(why=f"L'e-mail avec ton code n'est pas parti : {esc(exc)}", retry=True, status=502)
    log.info("Administration : code envoyé à %s pour un nouvel appareil", account["identifiant"])
    return _page('<p class="msg ok">Nouveau code envoyé : seul le dernier compte.</p>' if again else "", to=to)


def access(conn: sqlite3.Connection, account_id: int, here: sqlite3.Row) -> dict:
    """La rubrique « Sécurité » : où partent les codes, et les appareils retenus."""
    to, confirmed = address(conn, account_id), _confirmed(conn, account_id)
    rows = conn.execute("SELECT id, nom, cree_le, expire_le FROM admin_appareils WHERE compte_id = ? AND expire_le >= ? "
                        "ORDER BY cree_le DESC", (account_id, store.now())).fetchall()
    return {"adresse": to, "autre": confirmed if confirmed and to and confirmed.lower() != to.lower() else None,
            "appareils": [{**dict(row), "ici": row["id"] == here["id"]} for row in rows]}


def _announce(to: str, name: str) -> None:
    moment = datetime.fromisoformat(store.now())
    when = f"{notifs._day(moment.date().isoformat())} à {moment.hour} h {moment:%M}"
    try:
        courriel.send(to, "Foulée : un nouvel appareil dans l'administration",
                      f"{name} vient d'entrer dans l'administration de Foulée, {when}. Cet appareil est retenu {DAYS} jours."
                      "\n\nC'est toi ? Rien à faire.\n\nCe n'est pas toi ? Change tout de suite ton mot de passe "
                      "dans Foulée (Réglages → Club et coach) : toutes tes sessions se ferment, et plus aucun appareil n'est retenu.",
                      footer=FOOTER)
    except courriel.MailError as exc:
        log.warning("Administration : l'annonce du nouvel appareil n'est pas partie (%s)", exc)


def visitor(request: Request) -> dict | HTMLResponse | RedirectResponse:
    """L'administrateur connecté, ou la page à montrer à la place."""
    account = account_of(request)
    if account is None:
        return RedirectResponse("/connexion", status_code=303)
    if not account.get("admin"):
        return page("Administration", '<div class="card"><h1>Réservé à l\'administrateur</h1><p><a href="/">Retour à Foulée</a></p></div>',
                    status=403)
    return account


def install(app: FastAPI) -> None:
    @app.post("/admin/code", response_class=HTMLResponse)
    def enter(request: Request, code: str = Form("")):
        account = visitor(request)
        if not isinstance(account, dict):
            return account
        name = device_name(request.headers.get("user-agent") or "")
        with store.session() as conn:
            to = address(conn, account["id"]) if courriel.ready() else None
            try:
                confirm(conn, account["id"], store._fingerprint(request.cookies.get(SESSION) or ""), code)
            except store.RelayError as exc:
                return _page(f'<p class="msg">{esc(exc)}</p>', to=to, why="Il te faut un code de secours.", status=400)
            token = remember(conn, account["id"], name)
            if to:
                _keep(conn, account["id"], to)
                notifs._queue(conn, lambda: _announce(to, name))
        log.info("Administration : nouvel appareil pour %s (%s)", account["identifiant"], name)
        response = RedirectResponse("/admin", status_code=303)
        response.set_cookie(COOKIE, token, max_age=DAYS * 86400, httponly=True, secure=True, samesite="lax", path="/")
        return response

    @app.post("/admin/code/renvoyer", response_class=HTMLResponse)
    def again(request: Request):
        account = visitor(request)
        return ask(request, account, again=True) if isinstance(account, dict) else account

    @app.get("/api/en-ligne/admin/acces")
    def read(request: Request) -> dict:
        account = _admin(request)
        here = device(request, account["id"])
        with store.session() as conn:
            return access(conn, account["id"], here)

    @app.put("/api/en-ligne/admin/acces/adresse")
    def use_address(request: Request) -> dict:
        """Les codes partiront désormais à l'adresse des notifications."""
        account = _admin(request)
        here = device(request, account["id"])
        with store.session() as conn:
            confirmed = _confirmed(conn, account["id"])
            if confirmed is None:
                raise HTTPException(400, "Confirme d'abord ton adresse dans Foulée : Réglages → Notifications.")
            _keep(conn, account["id"], confirmed)
            return access(conn, account["id"], here)

    @app.delete("/api/en-ligne/admin/acces/appareils/{device_id}")
    def forget(request: Request, device_id: int) -> dict:
        account = _admin(request)
        here = device(request, account["id"])
        with store.session() as conn:
            conn.execute("DELETE FROM admin_appareils WHERE id = ? AND compte_id = ?", (device_id, account["id"]))
            return access(conn, account["id"], here)


