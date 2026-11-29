"""Foulée en ligne (app.<domaine>) : l'interface de Foulée, servie par le relais, pour chaque compte du relais.

Chaque requête vise l'espace du compte connecté (relais/espaces.py : sa base Foulée, remplie par ce que Garmin
pousse, relais/garmin_recus.py). L'interface est celle de la version installée (web.py, mode « en ligne ») : ce qui
touche à la machine, aux clés et aux autres comptes y reste fermé.

Ici, en plus : la connexion (cookie de session, mots de passe du relais), l'inscription avec un code (élève ou
coach), l'accord d'un parent pour les moins de 15 ans, la page d'administration, et la montre Garmin du compte
(relier, « Recevoir mes données Garmin », délier).
"""

from __future__ import annotations

import html
import json
import logging
import secrets
import time
from typing import Any
from urllib.parse import quote

from fastapi import Body, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from . import __version__, config, desktop, web
from .relais import courriel, espaces, garmin, store
from .relais.app import Throttle, client_ip

log = logging.getLogger("foulee.enligne")

COOKIE = "foulee_compte"
OTHERS = "foulee_autres"  # les autres comptes ouverts dans ce navigateur (leurs jetons), pour passer de l'un à l'autre
COOKIE_DAYS = 180
MAX_BROWSER = 8           # comptes ouverts dans un même navigateur, au plus
MINOR_AGE = 15

LOGO = ('<svg viewBox="0 0 32 32" width="{s}" height="{s}" aria-hidden="true"><rect width="32" height="32" rx="7" '
        'fill="#182020"/><rect x="8" y="6" width="5.5" height="20" rx="1.2" fill="#fff"/><rect x="8" y="6" '
        'width="16.5" height="5.5" rx="1.2" fill="#fff"/><rect x="8" y="14.5" width="12.5" height="5.5" rx="1.2" '
        'fill="#d3263a"/></svg>')

STYLE = """
@font-face { font-family: Barlow; font-weight: 400; src: url(/static/fonts/barlow-latin-400-normal.woff2) format("woff2"); }
@font-face { font-family: Barlow; font-weight: 600; src: url(/static/fonts/barlow-latin-600-normal.woff2) format("woff2"); }
@font-face { font-family: Barlow; font-weight: 700; src: url(/static/fonts/barlow-latin-700-normal.woff2) format("woff2"); }
:root { color-scheme: dark; --page: #101614; --surface: #182020; --surface-2: #1e2827; --ink: #e8eeeb;
  --ink-2: #aeb9b4; --muted: #84908a; --hair: #29332f; --red: #d3263a; --focus: #3987e5; --good: #1fae7b;
  --bad: #e66767; --warn: #e0a72e; }
* { box-sizing: border-box; }
body { margin: 0; background: var(--page); color: var(--ink); font: 16px/1.5 Barlow, system-ui, sans-serif; }
a { color: var(--ink); text-decoration-color: var(--red); text-underline-offset: 3px; }
main { max-width: 440px; margin: 0 auto; padding: 48px 16px 64px; }
main.wide { max-width: 1100px; }
.brand { display: flex; align-items: center; gap: 12px; font-weight: 700; font-size: 26px; margin-bottom: 28px; }
.brand small { font-weight: 400; color: var(--muted); font-size: 15px; margin-left: auto; }
.card { background: var(--surface); border: 1px solid var(--hair); border-radius: 14px; padding: 22px; margin-bottom: 18px; }
h1 { font-size: 22px; margin: 0 0 6px; } h2 { font-size: 18px; margin: 0 0 12px; }
p.hint, .hint { color: var(--muted); font-size: 14px; }
label { display: block; margin: 14px 0 0; font-size: 14px; color: var(--ink-2); }
input[type=text], input[type=password], input[type=email], select { width: 100%; margin-top: 6px; padding: 11px 12px;
  border-radius: 10px; border: 1px solid var(--hair); background: var(--surface-2); color: var(--ink); font: inherit; }
input:focus, select:focus, button:focus-visible { outline: 2px solid var(--focus); outline-offset: 1px; }
label.check { display: flex; gap: 10px; align-items: flex-start; color: var(--ink); }
label.check input { margin-top: 4px; }
button, .btn { display: inline-flex; align-items: center; justify-content: center; gap: 8px; margin-top: 18px;
  padding: 11px 16px; border-radius: 10px; border: 1px solid var(--hair); background: var(--surface-2); color: var(--ink);
  font: 600 15px Barlow, system-ui, sans-serif; cursor: pointer; text-decoration: none; }
button.primary, .btn.primary { background: var(--ink); color: var(--page); border-color: var(--ink); width: 100%; }
button.small { margin: 0; padding: 6px 10px; font-size: 13px; }
button.danger { color: var(--bad); }
.msg { padding: 10px 12px; border-radius: 10px; background: rgba(230, 103, 103, .12); color: var(--bad); margin: 0 0 12px; }
.msg.ok { background: rgba(31, 174, 123, .12); color: var(--good); }
table { width: 100%; border-collapse: collapse; font-size: 14px; }
th, td { text-align: left; padding: 8px 6px; border-bottom: 1px solid var(--hair); vertical-align: top; }
th { color: var(--muted); font-weight: 600; }
.chip { display: inline-block; padding: 1px 8px; border-radius: 99px; font-size: 12px; background: var(--surface-2);
  border: 1px solid var(--hair); color: var(--ink-2); white-space: nowrap; }
.chip.good { color: var(--good); } .chip.warn { color: var(--warn); } .chip.bad { color: var(--bad); }
.row { display: flex; gap: 10px; flex-wrap: wrap; align-items: end; }
.row > * { flex: 1 1 180px; }
code { font: 600 15px ui-monospace, Consolas, monospace; background: var(--surface-2); padding: 2px 6px; border-radius: 6px; }
.actions { display: flex; gap: 6px; flex-wrap: wrap; }
.scroll { overflow-x: auto; }
footer { color: var(--muted); font-size: 13px; text-align: center; margin-top: 28px; }
"""


def page(title: str, body: str, *, wide: bool = False, script: str = "", status: int = 200) -> HTMLResponse:
    text = f"""<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{html.escape(title)} · Foulée</title>
<meta name="theme-color" content="#182020"><link rel="icon" href="data:image/svg+xml,{quote(LOGO.format(s=32))}">
<style>{STYLE}</style></head><body><main class="{'wide' if wide else ''}">
<div class="brand">{LOGO.format(s=40)}<span>Foulée</span><small>en ligne</small></div>
{body}
<footer>Foulée {html.escape(__version__)} · <a href="{site_url('/confidentialite')}">Confidentialité</a> ·
<a href="{site_url('/conditions')}">Conditions d'utilisation</a></footer></main>{script}</body></html>"""
    response = HTMLResponse(text, status_code=status)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    return response


def site_url(path: str = "/") -> str:
    from .relais import hotes

    domain = hotes.domain()
    return f"https://{domain}{path}" if domain else path


def origin(request: Request) -> str:
    """L'adresse publique de l'appli (https://app.<domaine>), pour les liens envoyés par e-mail ou copiés : derrière
    le tunnel, la requête arrive en http sur la machine."""
    from .relais import hotes

    domain = hotes.domain()
    return f"https://app.{domain}" if domain else str(request.base_url).rstrip("/")


def esc(value: Any) -> str:
    return html.escape("" if value is None else str(value))


# ----------------------------------------------------------------- le compte
def account_of(request: Request) -> dict | None:
    """Le compte de la session (cookie), avec son profil Foulée (son espace) ; None sans session valable."""
    token = request.cookies.get(COOKIE)
    if not token:
        return None
    with store.session() as conn:
        found = store.session_account(conn, token)
        if found is None:
            return None
        row = found[0]
        account = store.account_dict(row, conn)
    account["profil"] = espaces.profile(account["id"])
    account["autres"] = others_of(request)
    account["boot"] = lambda conn: boot(account, conn)
    account["prepare"] = lambda conn: prepare(account, conn)
    account["pastilles"] = lambda items: pills(account, items)
    return account


# --------------------------------------------------------------- comptes de ce navigateur
def others_of(request: Request) -> list[str]:
    """Les jetons des autres comptes ouverts dans ce navigateur (cookie « foulee_autres »)."""
    raw = request.cookies.get(OTHERS) or ""
    return [t for t in raw.split(".") if 20 <= len(t) <= 64 and t.replace("-", "").replace("_", "").isalnum()][:MAX_BROWSER]


def browser_accounts(tokens: list[str | None]) -> list[dict]:
    """Les comptes valables parmi ces jetons, sans doublon, dans l'ordre : [{"id", "nom", "jeton", "empreinte"}]."""
    found_accounts, seen = [], set()
    with store.session() as conn:
        for token in tokens:
            found = store.session_account(conn, token) if token else None
            if found is None or found[0]["id"] in seen:
                continue
            seen.add(found[0]["id"])
            found_accounts.append({"id": found[0]["id"], "nom": found[0]["nom"], "jeton": token, "empreinte": found[1]})
    return found_accounts


def _set_others(response, tokens: list[str]) -> None:
    if tokens:
        response.set_cookie(OTHERS, ".".join(tokens[:MAX_BROWSER - 1]), max_age=COOKIE_DAYS * 86400, httponly=True,
                            secure=True, samesite="lax", path="/")
    else:
        response.delete_cookie(OTHERS, path="/")


def open_in_browser(request: Request, response, account_id: int, token: str) -> None:
    """Ce compte devient celui du navigateur ; ceux déjà ouverts restent dans le menu des comptes (une ancienne
    session du même compte se ferme)."""
    kept = []
    for entry in browser_accounts([request.cookies.get(COOKIE), *others_of(request)]):
        if entry["id"] == account_id:
            with store.session() as conn:
                store.close_session(conn, entry["empreinte"])
        else:
            kept.append(entry["jeton"])
    _cookie(response, token)
    _set_others(response, kept)


def browser_cards(account: dict) -> list[dict]:
    """Le menu des comptes (en haut à droite de l'Accueil), comme celui des profils de la version installée."""
    from . import utilisateurs

    entries = browser_accounts([None, *account.get("autres", [])])
    entries = [{"id": account["id"], "nom": account["nom"]}, *[e for e in entries if e["id"] != account["id"]]]
    cards = []
    for entry in entries:
        first = (entry["nom"] or "?").split()[0]
        card = {"id": espaces.profile(entry["id"])["id"], "prenom": first, "principal": False, "code": False,
                "claude": False, "logo": "foulee", "photo": False, "photo_maj": None}
        if espaces.exists(entry["id"]):
            try:
                card = utilisateurs.card(espaces.profile(entry["id"]))
            except Exception:  # un espace illisible garde sa carte simple
                log.exception("Carte du compte %s", entry["id"])
            if card.get("prenom") in (None, "", "Sans nom", "Moi"):
                card["prenom"] = first
        cards.append({**card, "principal": False, "code": False, "courant": entry["id"] == account["id"]})
    return sorted(cards, key=lambda c: (c["prenom"] or "").casefold())


def _space_id(profile_id: str) -> int | None:
    import re

    found = re.fullmatch(r"compte-(\d{1,9})", profile_id or "")
    return int(found.group(1)) if found else None


def device(conn) -> str:
    """« Garmin Forerunner 970 » : la montre de la dernière séance (mention de la source exigée par Garmin)."""
    row = conn.execute("SELECT extra FROM activities WHERE source = 'garmin' AND extra LIKE '%appareil%' "
                       "ORDER BY start_local DESC LIMIT 1").fetchone()
    try:
        name = json.loads(row["extra"]).get("appareil") if row else None
    except ValueError:
        name = None
    if not name:
        return "Garmin"
    return name if str(name).lower().startswith("garmin") else f"Garmin {name}"


# ------------------------------------------------- les réglages du club, pour tous
CLUB_SETTINGS = ("partenaire", "sites_externes", "club")
CLUB_FOLDERS = ("logos", "sites-logos")


def club_source() -> int | None:
    """Le compte modèle : l'administrateur (son application partenaire, ses sites externes, son club, ses logos)."""
    with store.session() as conn:
        row = conn.execute("SELECT id FROM comptes WHERE admin = 1 AND actif = 1 ORDER BY id LIMIT 1").fetchone()
    return row["id"] if row else None


def club_settings(source: int) -> dict:
    from . import db

    if not espaces.exists(source):
        return {}
    with espaces.using(source), db.session(readonly=True) as conn:
        settings = db.get_settings(conn)
    values = {key: settings.get(key) for key in CLUB_SETTINGS if settings.get(key)}
    if isinstance(values.get("club"), dict):  # le club, pas la licence de l'administrateur
        values["club"] = {k: v for k, v in values["club"].items() if k != "licence"}
    return values


def apply_club(conn, target: int, source: int, values: dict | None = None) -> bool:
    """Copie les réglages du club du compte modèle dans l'espace du compte ``target`` (connexion ouverte sur sa
    base) : application partenaire, sites externes, club, logos. Renvoie False sans modèle."""
    import shutil

    from . import db

    if target == source:
        return False
    values = club_settings(source) if values is None else values
    if not values:
        return False
    for key, value in values.items():
        if key == "club":
            mine = (db.get_settings(conn).get("club") or {})
            value = {**value, **({"licence": mine["licence"]} if mine.get("licence") else {})}
        db.set_setting(conn, key, value)
    for name in CLUB_FOLDERS:
        origin = espaces.folder(source) / name
        if origin.is_dir():
            shutil.copytree(origin, espaces.folder(target) / name, dirs_exist_ok=True)
    db.set_meta(conn, "club_modele", store.now())
    return True


def prepare(account: dict, conn) -> None:
    """Avant /api/bootstrap : au premier passage, les réglages du club arrivent d'eux-mêmes dans l'espace ; le compte
    est relié au relais (coach, élèves, messages, notifications), comme un profil de la version installée."""
    from . import db

    if db.get_meta(conn, "club_modele") is None:
        source = club_source()
        if source is not None and source != account["id"] and apply_club(conn, account["id"], source):
            conn.commit()
    link_relay(account, conn)


# --------------------------------------------------------------- le relais du club
SPACE_DEVICE = "Foulée en ligne"


def relay_url() -> str | None:
    """L'adresse publique du relais (relais.<domaine>), celle qu'affichent les Réglages."""
    from .relais import hotes

    base = hotes.domain()
    return f"https://relais.{base}" if base else None


def link_relay(account: dict, conn) -> bool:
    """En ligne, le compte EST un compte du relais : son espace y est relié d'office, avec une session à lui (gardée
    dans le coffre de l'espace, comme le jeton d'un profil de la version installée). Le rôle et le nom du coach
    suivent ceux du relais. Renvoie True si l'espace est relié."""
    import json as json_

    from . import coach, db

    url = relay_url()
    if url is None:
        return False
    with store.session() as relay:
        row = relay.execute("SELECT * FROM comptes WHERE id = ?", (account["id"],)).fetchone()
        if row is None or not row["actif"]:
            return False
        info = coach._public(store.account_dict(row, relay))
        raw = db.get_meta(conn, coach.META_ACCOUNT)
        known = json_.loads(raw) if raw else {}
        if coach.linked() and db.get_meta(conn, coach.META_URL) == url and known.get("id") == account["id"]:
            if known != info:  # rôle changé par l'administrateur, nouveau coach…
                db.set_meta(conn, coach.META_ACCOUNT, json_.dumps(info, ensure_ascii=False))
                coach.calendar_view(conn, info.get("role") != "solo")
                conn.commit()
            return True
        token = store.open_session(relay, account["id"], SPACE_DEVICE)
    coach._save(conn, url, token, info)
    log.info("Espace du compte %s relié au relais", account["id"])
    return True


def space_session(account_id: int) -> str | None:
    """L'empreinte de la session qui relie l'espace au relais (à garder quand le mot de passe change)."""
    from . import vault

    with espaces.using(account_id):
        token = vault.get_secret("relais")
    return store._fingerprint(token) if token else None


# Les appels de l'espace au relais restent sur la machine (sans passer par Internet) une fois le serveur lancé
LOOPBACK: str | None = None


def _loopback_transport(send):
    from urllib.parse import urlsplit

    def transport(method: str, url: str, *, headers: dict, payload: dict | None):
        public = relay_url()
        if LOOPBACK and public and (url == public or url.startswith(public + "/")):
            url = LOOPBACK + url[len(public):]
            headers = {**headers, "Host": urlsplit(public).netloc}  # hotes.Dispatch : le relais
        return send(method, url, headers=headers, payload=payload)
    return transport


def boot(account: dict, conn) -> dict:
    """Ce que /api/bootstrap remplace en ligne : rien de la machine, ni des autres comptes."""
    from . import db

    with store.session() as relay:
        row = relay.execute("SELECT * FROM comptes WHERE id = ?", (account["id"],)).fetchone()
        watch = garmin.status(relay, row) if row else {}
    return {
        "machine": "en_ligne", "acces": "en_ligne", "installation": "en_ligne", "application": False,
        "dossier_donnees": "", "maj": False, "claude_possible": False, "utilisateurs": browser_cards(account),
        "utilisateur": {"id": account["profil"]["id"], "principal": False, "code": False, "claude": False},
        "strava": {"connecte": False, "appli": False, "refus": None, "seances": 0},  # Strava : version installée
        "en_ligne": {"compte": {k: account.get(k) for k in ("identifiant", "nom", "role", "admin")},
                     "garmin": watch, "appareil": device(conn), "site": site_url("").rstrip("/"),
                     "mise_en_route": db.get_meta(conn, "mise_en_route")},
    }


def pills(account: dict, items: list[dict]) -> list[dict]:
    """Les pastilles de l'en-tête, en ligne : Garmin est vert dès que la montre est reliée et que ses données
    arrivent (API officielle) ; la clé personnelle, si elle est gardée, permet en plus la synchro manuelle."""
    with store.session() as relay:
        row = relay.execute("SELECT * FROM comptes WHERE id = ?", (account["id"],)).fetchone()
        watch = garmin.status(relay, row) if row else {}
    out = [item for item in items if item.get("cle") != "strava"]
    garmin_item = next((item for item in out if item.get("cle") == "garmin"), None)
    if garmin_item is None:
        garmin_item = {"cle": "garmin", "nom": "Garmin", "derniere": None, "derniere_reussie": None, "erreur": None,
                       "alertes": 0}
        out.insert(0, garmin_item)
    keyed = garmin_item.get("etat") == "ok" or (garmin_item.get("etat") == "attente" and not garmin_item.get("bloque"))
    garmin_item["reglages"] = "en-ligne"
    if watch.get("relie") and watch.get("donnees"):
        garmin_item.update(etat="ok", bloque=False, erreur=None,
                           texte="Montre reliée : Garmin envoie tes données à chaque synchro de ta montre."
                                 + (" Clé personnelle enregistrée : synchro manuelle complète possible." if keyed else ""))
    elif watch.get("relie"):
        garmin_item.update(etat="attente", bloque=True,
                           texte="Montre reliée : autorise la réception de tes données (Réglages → Connexions).")
    elif not keyed:
        garmin_item.update(etat="ko", bloque=True,
                           texte="Montre pas encore reliée : relie-la dans Réglages → Connexions.")
    return out


def _need(request: Request) -> dict:
    account = account_of(request)
    if account is None:
        raise HTTPException(401, "Connexion requise.")
    if request.method not in ("GET", "HEAD") and request.headers.get("x-foulee") != "1":
        raise HTTPException(403, "En-tête X-Foulee manquant.")
    return account


def _admin(request: Request) -> dict:
    account = _need(request)
    if not account.get("admin"):
        raise HTTPException(403, "Réservé à l'administrateur.")
    return account


def _cookie(response, token: str) -> None:
    response.set_cookie(COOKIE, token, max_age=COOKIE_DAYS * 86400, httponly=True, secure=True, samesite="lax", path="/")


# ------------------------------------------------------------------- pages
def login_page(message: str = "", ident: str = "", status: int = 200, *, adding: bool = False) -> HTMLResponse:
    head = ("<h1>Ajouter un compte</h1><p class=\"hint\">Celui d'une autre personne qui utilise ce navigateur (ta famille, "
            "par exemple). Les comptes déjà ouverts restent dans le menu en haut à droite de l'Accueil : tu passes de "
            "l'un à l'autre sans retaper de mot de passe.</p>" if adding
            else "<h1>Connexion</h1><p class=\"hint\">Avec l'identifiant et le mot de passe de ton compte du club.</p>")
    back = '<p class="hint"><a href="/#/vue/accueil">Annuler</a></p>' if adding else ""
    return page("Connexion", f"""<div class="card">{head}
{f'<p class="msg">{esc(message)}</p>' if message else ''}
<form method="post" action="/connexion">{'<input type="hidden" name="ajout" value="1">' if adding else ''}
<label>Identifiant<input type="text" name="identifiant" value="{esc(ident)}" autocomplete="username" autocapitalize="off" required></label>
<label>Mot de passe<input type="password" name="mot_de_passe" autocomplete="current-password" required></label>
<button class="primary" type="submit">Se connecter</button></form></div>{back}
<p class="hint">Pas encore de compte ? Il te faut un code d'inscription, donné par ton coach ou par le club :
<a href="/inscription">je m'inscris</a>.</p>""", status=status)


def signup_page(code: str = "", message: str = "", values: dict | None = None, status: int = 200) -> HTMLResponse:
    v = values or {}
    checked = "checked" if v.get("moins15") else ""
    return page("Inscription", f"""<div class="card"><h1>Créer mon compte</h1>
<p class="hint">Avec le code à usage unique que t'a donné ton coach ou le club.</p>
{f'<p class="msg">{esc(message)}</p>' if message else ''}
<form method="post" action="/inscription">
<label>Code d'inscription<input type="text" name="code" value="{esc(code)}" autocapitalize="characters" required></label>
<label>Prénom et nom (vus par ton coach)<input type="text" name="nom" value="{esc(v.get('nom'))}" required></label>
<label>Identifiant (pour te connecter)<input type="text" name="identifiant" value="{esc(v.get('identifiant'))}" autocapitalize="off" autocomplete="username" required></label>
<label>Mot de passe (10 caractères au moins)<input type="password" name="mot_de_passe" autocomplete="new-password" required></label>
<label>Le même, pour confirmer<input type="password" name="mot_de_passe2" autocomplete="new-password" required></label>
<label class="check"><input type="checkbox" name="moins15" value="1" {checked} onchange="document.getElementById('parent').hidden=!this.checked">
<span>J'ai moins de {MINOR_AGE} ans</span></label>
<div id="parent" {'' if checked else 'hidden'}><label>E-mail d'un parent : il recevra un lien pour donner son accord ; ton compte
s'ouvrira dès qu'il aura cliqué<input type="email" name="parent" value="{esc(v.get('parent'))}"></label></div>
<label class="check"><input type="checkbox" name="conditions" value="1" required>
<span>J'ai lu et j'accepte les <a href="{site_url('/conditions')}" target="_blank">conditions d'utilisation</a> et la
<a href="{site_url('/confidentialite')}" target="_blank">politique de confidentialité</a>.</span></label>
<button class="primary" type="submit">Créer mon compte</button></form></div>
<p class="hint">Déjà un compte ? <a href="/connexion">Connexion</a>.</p>""", status=status)


def parent_page(row, token: str, done: bool = False) -> HTMLResponse:
    if row is None:
        return page("Accord parental", '<div class="card"><h1>Lien inconnu</h1><p>Ce lien a expiré ou a déjà été '
                    'remplacé. Demande à ton enfant de refaire son inscription.</p></div>', status=404)
    if done or row["accepte_le"]:
        return page("Accord parental", f"""<div class="card"><h1>Merci</h1><p class="msg ok">Le compte de
<b>{esc(row['nom'])}</b> est ouvert.</p><p>Il peut se connecter sur Foulée avec son identifiant
« {esc(row['identifiant'])} ». Pour refermer le compte, écris au club ou à l'administrateur de Foulée.</p></div>""")
    return page("Accord parental", f"""<div class="card"><h1>Accord parental</h1>
<p><b>{esc(row['nom'])}</b> a créé un compte sur Foulée, l'outil d'entraînement du club, et indiqué avoir moins de
{MINOR_AGE} ans. La loi demande l'accord d'un parent.</p>
<p>Foulée affiche ses séances et, s'il relie sa montre Garmin, ses données d'activité et de santé (sommeil, fréquence
cardiaque…). Son coach voit ce que ton enfant choisit de partager. Rien n'est vendu ni montré à d'autres.</p>
<p class="hint">Détails : <a href="{site_url('/confidentialite')}" target="_blank">politique de confidentialité</a>.</p>
<form method="post" action="/accord-parent"><input type="hidden" name="jeton" value="{esc(token)}">
<button class="primary" type="submit">J'accepte que mon enfant utilise Foulée</button></form></div>""")


ADMIN_SCRIPT = """<script>
const H = { "X-Foulee": "1", "Content-Type": "application/json" };
const $ = (s) => document.querySelector(s);
const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
async function call(method, url, body) {
  const res = await fetch(url, { method, headers: H, body: body ? JSON.stringify(body) : undefined });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || res.statusText);
  return data;
}
function say(text, ok) { const m = $("#msg"); m.textContent = text; m.className = ok ? "msg ok" : "msg"; m.hidden = !text; }
let state = null;
async function load() {
  state = await call("GET", "/api/en-ligne/admin");
  const coachs = state.comptes.filter((c) => c.role === "coach");
  $("#coach").innerHTML = coachs.map((c) => `<option value="${c.id}">${esc(c.nom)} (${esc(c.identifiant)})</option>`).join("");
  $("#codes").innerHTML = state.codes.length ? state.codes.map((c) => `<tr><td><code>${esc(c.code)}</code></td>
    <td>${c.role === "coach" ? '<span class="chip warn">coach</span>' : `élève de ${esc(c.coach || "?")}`}</td>
    <td>${esc(c.expire_le.slice(0, 10))}</td><td><div class="actions"><button class="small" data-copy="${esc(c.lien)}">Copier le lien</button>
    <button class="small danger" data-drop="${esc(c.code)}">Annuler</button></div></td></tr>`).join("")
    : `<tr><td colspan="4" class="hint">Aucun code en attente.</td></tr>`;
  $("#comptes").innerHTML = state.comptes.map((c) => `<tr><td><b>${esc(c.nom)}</b><br><span class="hint">${esc(c.identifiant)}</span></td>
    <td>${c.admin ? '<span class="chip warn">admin</span> ' : ""}${esc({ coach: "coach", eleve: "élève", solo: "sans coach" }[c.role])}${c.coach ? `<br><span class="hint">de ${esc(c.coach.nom)}</span>` : ""}</td>
    <td>${c.actif ? '<span class="chip good">actif</span>' : c.parent_en_attente ? '<span class="chip warn">accord parental attendu</span>' : '<span class="chip bad">bloqué</span>'}</td>
    <td>${c.garmin ? `<span class="chip good">montre reliée</span>${c.donnees ? ' <span class="chip good">données reçues</span>' : ""}` : '<span class="hint">—</span>'}</td>
    <td class="hint">${esc((c.derniere_connexion || "jamais").slice(0, 16))}</td>
    <td><div class="actions">${c.moi ? '<span class="hint">toi</span>' : `
      <button class="small" data-active="${c.id}" data-value="${c.actif ? 0 : 1}">${c.actif ? "Bloquer" : "Rouvrir"}</button>
      ${c.role !== "coach" ? `<button class="small" data-role="${c.id}" data-value="coach">Passer coach</button>` : ""}
      <button class="small" data-password="${c.id}">Nouveau mot de passe</button>
      <button class="small danger" data-delete="${c.id}" data-name="${esc(c.nom)}">Supprimer</button>`}</div></td></tr>`).join("");
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("button"); if (!b) return;
  try {
    if (b.id === "club") {
      if (!confirm("Remplacer l'application partenaire, les sites externes, le club et les logos de tous les comptes par les tiens ?")) return;
      const res = await call("POST", "/api/en-ligne/admin/club");
      say(`Réglages du club diffusés à ${res.comptes} compte(s).`, true);
    } else if (b.id === "new-code") {
      const role = $("#kind").value;
      const res = await call("POST", "/api/en-ligne/admin/codes", { role, coach_id: role === "eleve" ? Number($("#coach").value) : null });
      say(`Code ${res.code} créé : valable 7 jours, une seule fois. Lien d'inscription : ${res.lien}`, true);
    } else if (b.dataset.copy) { await navigator.clipboard.writeText(b.dataset.copy); say("Lien copié.", true); return; }
    else if (b.dataset.drop) { await call("DELETE", `/api/en-ligne/admin/codes/${b.dataset.drop}`); say("Code annulé.", true); }
    else if (b.dataset.active) { await call("PUT", `/api/en-ligne/admin/comptes/${b.dataset.active}`, { actif: b.dataset.value === "1" }); say("C'est fait.", true); }
    else if (b.dataset.role) { if (!confirm("En faire un compte coach ? Il quitte son groupe.")) return; await call("PUT", `/api/en-ligne/admin/comptes/${b.dataset.role}`, { role: "coach" }); say("C'est un compte coach.", true); }
    else if (b.dataset.password) { if (!confirm("Lui donner un nouveau mot de passe ? Ses sessions se ferment.")) return; const r = await call("POST", `/api/en-ligne/admin/comptes/${b.dataset.password}/mot-de-passe`); say(`Nouveau mot de passe, à lui transmettre (il ne s'affichera plus) : ${r.mot_de_passe}`, true); }
    else if (b.dataset.delete) { if (!confirm(`Supprimer le compte de ${b.dataset.name} et tout ce qu'il contient ? C'est définitif.`)) return; await call("DELETE", `/api/en-ligne/admin/comptes/${b.dataset.delete}`); say("Compte supprimé.", true); }
    else return;
    await load();
  } catch (err) { say(err.message); }
});
$("#kind").addEventListener("change", () => { $("#coach-field").hidden = $("#kind").value !== "eleve"; });
load().catch((err) => say(err.message));
</script>"""


def admin_page(account: dict) -> HTMLResponse:
    return page("Administration", f"""<div class="card"><h1>Administration</h1>
<p class="hint">Connecté en tant que {esc(account['nom'])}. <a href="/">Retour à Foulée</a> · <a href="/deconnexion">Déconnexion</a></p>
<p id="msg" class="msg" hidden></p></div>
<div class="card"><h2>Créer un code d'inscription</h2>
<div class="row"><label>Sorte de compte<select id="kind"><option value="eleve">Élève (rejoint le groupe d'un coach)</option>
<option value="coach">Coach</option></select></label>
<label id="coach-field">Groupe du coach<select id="coach"></select></label>
<div><button class="primary" id="new-code" type="button">Créer le code</button></div></div>
<p class="hint">Un code sert une seule fois, pendant 7 jours. La personne l'utilise sur la page d'inscription
(le lien copié l'y emmène, code rempli).</p>
<div class="scroll"><table><thead><tr><th>Code</th><th>Pour</th><th>Jusqu'au</th><th></th></tr></thead>
<tbody id="codes"></tbody></table></div></div>
<div class="card"><h2>Réglages du club pour tous</h2>
<p class="hint">L'application partenaire (Club en ligne), les sites externes, le club et ses logos que tu as réglés dans
ton propre Foulée en ligne (Réglages → Club et coach) arrivent d'eux-mêmes dans chaque nouveau compte. Après un
changement, diffuse-les aux comptes existants (leur licence et leurs autres réglages ne bougent pas).</p>
<button id="club" type="button">Diffuser mes réglages du club à tous les comptes</button></div>
<div class="card"><h2>Comptes</h2><div class="scroll"><table><thead><tr><th>Nom</th><th>Rôle</th><th>État</th>
<th>Garmin</th><th>Dernière connexion</th><th></th></tr></thead><tbody id="comptes"></tbody></table></div></div>""",
                wide=True, script=ADMIN_SCRIPT)


# ---------------------------------------------------------------------- app
def create_online_app() -> FastAPI:
    app = FastAPI(title="Foulée en ligne", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    throttle = Throttle()

    @app.get("/connexion", response_class=HTMLResponse)
    def login_form(request: Request, ajout: int = 0):
        if account_of(request) and not ajout:
            return RedirectResponse("/", status_code=303)
        return login_page(adding=bool(ajout) and account_of(request) is not None)

    @app.post("/connexion", response_class=HTMLResponse)
    def login(request: Request, identifiant: str = Form(""), mot_de_passe: str = Form(""), ajout: int = Form(0)):
        ident = identifiant.strip().lower()[:64]
        keys = (f"ip:{client_ip(request)}", f"id:{ident}")
        adding = bool(ajout)
        if throttle.blocked(*keys):
            return login_page("Trop d'essais : réessaie dans 15 minutes.", ident, 429, adding=adding)
        with store.session() as conn:
            row = store.authenticate(conn, ident, mot_de_passe)
            if row is None:
                throttle.failure(*keys)
                return login_page("Identifiant ou mot de passe incorrect.", ident, 401, adding=adding)
            if not row["actif"]:
                waiting = store.parent_pending(conn, row["id"])
                return login_page("Ton compte attend l'accord de ton parent : il a reçu un e-mail avec un lien."
                                  if waiting else "Ce compte est bloqué : vois avec ton coach ou le club.", ident, 403,
                                  adding=adding)
            throttle.success(*keys)
            token = store.open_session(conn, row["id"], "navigateur (en ligne)")
            account_id = row["id"]
        response = RedirectResponse("/#/vue/accueil" if adding else "/", status_code=303)
        open_in_browser(request, response, account_id, token)
        log.info("Connexion en ligne de %s", ident)
        return response

    @app.get("/deconnexion")
    def logout(request: Request):
        """Ferme la session du compte affiché ; un autre compte ouvert dans ce navigateur prend la suite."""
        token = request.cookies.get(COOKIE)
        if token:
            with store.session() as conn:
                found = store.session_account(conn, token)
                if found:
                    store.close_session(conn, found[1])
        rest = [e["jeton"] for e in browser_accounts(others_of(request))]
        response = RedirectResponse("/#/vue/accueil" if rest else "/connexion", status_code=303)
        if rest:
            _cookie(response, rest[0])
        else:
            response.delete_cookie(COOKIE, path="/")
        _set_others(response, rest[1:])
        return response

    # Le menu des comptes (en haut à droite de l'Accueil) : passer d'un compte ouvert dans ce navigateur à l'autre,
    # sans retaper de mot de passe, comme les profils de la version installée
    @app.post("/api/utilisateurs/choisir")
    def switch_account(request: Request, payload: dict = Body(...)) -> JSONResponse:  # noqa: B008
        account = _need(request)
        target = _space_id(str(payload.get("id") or ""))
        if target == account["id"]:
            return JSONResponse({"ok": True, "id": account["profil"]["id"]})
        entries = browser_accounts(others_of(request))
        chosen = next((e for e in entries if e["id"] == target), None)
        if chosen is None:
            raise HTTPException(404, "Ce compte n'est pas ouvert dans ce navigateur : connecte-toi d'abord.")
        response = JSONResponse({"ok": True, "id": espaces.profile(target)["id"]})
        _cookie(response, chosen["jeton"])
        _set_others(response, [request.cookies.get(COOKIE), *[e["jeton"] for e in entries if e["id"] != target]])
        log.info("Bascule en ligne vers le compte %s", target)
        return response

    @app.get("/api/utilisateurs/{profile_id}/photo")
    def account_photo(request: Request, profile_id: str):
        from fastapi.responses import FileResponse

        from . import profile

        account = _need(request)
        target = _space_id(profile_id)
        allowed = {account["id"], *(e["id"] for e in browser_accounts(others_of(request)))}
        if target not in allowed or not espaces.exists(target):
            raise HTTPException(404, "Pas de photo de profil")
        with espaces.using(target):
            path = profile.photo_path()
        if not path.exists():
            raise HTTPException(404, "Pas de photo de profil")
        return FileResponse(path, media_type="image/jpeg",
                            headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"})

    @app.get("/inscription", response_class=HTMLResponse)
    def signup_form(code: str = ""):
        return signup_page(code)

    @app.post("/inscription", response_class=HTMLResponse)
    def signup(request: Request, code: str = Form(""), nom: str = Form(""), identifiant: str = Form(""),
               mot_de_passe: str = Form(""), mot_de_passe2: str = Form(""), moins15: str = Form(""),
               parent: str = Form(""), conditions: str = Form("")):
        values = {"nom": nom, "identifiant": identifiant, "moins15": bool(moins15), "parent": parent}
        keys = (f"ip:{client_ip(request)}",)
        if throttle.blocked(*keys):
            return signup_page(code, "Trop d'essais : réessaie dans 15 minutes.", values, 429)
        if not conditions:
            return signup_page(code, "Il faut accepter les conditions d'utilisation et la politique de confidentialité.",
                               values, 400)
        if mot_de_passe != mot_de_passe2:
            return signup_page(code, "Les deux mots de passe ne sont pas identiques.", values, 400)
        parent_address = courriel.valid_address(parent) if moins15 else None
        if moins15 and not parent_address:
            return signup_page(code, "Indique l'e-mail d'un parent : il doit donner son accord.", values, 400)
        if moins15 and not courriel.ready():
            return signup_page(code, "Le serveur ne sait pas encore envoyer d'e-mails : l'inscription des moins de "
                                     f"{MINOR_AGE} ans attend. Préviens ton coach.", values, 503)
        with store.session() as conn:
            try:
                account = store.join(conn, code=code, ident=identifiant, name=nom, password=mot_de_passe)
            except store.RelayError as exc:
                if "invitation" in str(exc):
                    throttle.failure(*keys)
                return signup_page(code, str(exc), values, 400)
            if parent_address:
                token = store.ask_parent(conn, account["id"], parent_address)
                link = f"{origin(request)}/accord-parent?jeton={token}"
                try:
                    courriel.send(parent_address, "Foulée : l'accord d'un parent",
                                  f"Bonjour,\n\n{account['nom']} a créé un compte sur Foulée, l'outil d'entraînement de "
                                  f"son club, et indiqué avoir moins de {MINOR_AGE} ans. Son compte s'ouvrira avec votre "
                                  f"accord :\n\n{link}\n\nSi vous n'êtes pas au courant, ignorez simplement cet e-mail : "
                                  "le compte restera fermé.")
                except courriel.MailError as exc:
                    conn.rollback()
                    return signup_page(code, f"L'e-mail pour ton parent n'est pas parti : {exc}", values, 502)
                log.info("Inscription en ligne de %s : accord parental demandé", account["identifiant"])
                return page("Inscription", f"""<div class="card"><h1>Presque fini</h1><p class="msg ok">Ton compte
est créé. Un e-mail est parti chez ton parent : ton compte s'ouvrira dès qu'il aura donné son accord.</p>
<p>Ensuite, connecte-toi avec ton identifiant « {esc(account['identifiant'])} ».</p>
<a class="btn" href="/connexion">Connexion</a></div>""")
            token = store.open_session(conn, account["id"], "navigateur (en ligne)")
        log.info("Inscription en ligne de %s", account["identifiant"])
        response = RedirectResponse("/#/reglages?section=en-ligne", status_code=303)
        open_in_browser(request, response, account["id"], token)
        return response

    @app.get("/accord-parent", response_class=HTMLResponse)
    def parent_form(jeton: str = ""):
        with store.session() as conn:
            return parent_page(store.parent_request(conn, jeton), jeton)

    @app.post("/accord-parent", response_class=HTMLResponse)
    def parent_accept(jeton: str = Form("")):
        with store.session() as conn:
            row = store.parent_accept(conn, jeton)
        if row is not None:
            log.info("Accord parental donné pour le compte %s", row["compte_id"])
        return parent_page(row, jeton, done=row is not None)

    @app.get("/admin", response_class=HTMLResponse)
    def admin(request: Request):
        account = account_of(request)
        if account is None:
            return RedirectResponse("/connexion", status_code=303)
        if not account.get("admin"):
            return page("Administration", '<div class="card"><h1>Réservé à l\'administrateur</h1>'
                        '<p><a href="/">Retour à Foulée</a></p></div>', status=403)
        return admin_page(account)

    # ------------------------------------------------------------ API
    def relay_call(action):
        try:
            return action()
        except garmin.NeedLink as exc:
            return {"a_relier": True, "adresse": exc.url}
        except store.RelayError as exc:
            status = getattr(exc, "status", 400)
            raise HTTPException(status, str(exc)) from None

    @app.get("/api/en-ligne/moi")
    def me(request: Request) -> dict:
        account = _need(request)
        with store.session() as conn:
            row = conn.execute("SELECT * FROM comptes WHERE id = ?", (account["id"],)).fetchone()
            return {"compte": store.account_dict(row, conn), "garmin": garmin.status(conn, row)}

    @app.post("/api/en-ligne/garmin/relier")
    def garmin_link(request: Request) -> dict:
        account = _need(request)

        def action():
            with store.session() as conn:
                return {"adresse": garmin.authorize_url(conn, account["id"])}
        return relay_call(action)

    @app.put("/api/en-ligne/garmin/donnees")
    def garmin_consent(request: Request, payload: dict) -> dict:
        account = _need(request)

        def action():
            with store.session() as conn:
                garmin.set_data_consent(conn, account["id"], payload.get("accepte") is True)
                row = conn.execute("SELECT * FROM comptes WHERE id = ?", (account["id"],)).fetchone()
                return garmin.status(conn, row)
        return relay_call(action)

    @app.delete("/api/en-ligne/garmin")
    def garmin_unlink(request: Request) -> dict:
        account = _need(request)

        def action():
            with store.session() as conn:
                garmin.unlink(conn, account["id"])
                row = conn.execute("SELECT * FROM comptes WHERE id = ?", (account["id"],)).fetchone()
                return garmin.status(conn, row)
        return relay_call(action)

    @app.put("/api/en-ligne/mise-en-route")
    def onboarding_seen(request: Request) -> dict:
        """La mise en route a été vue (terminée ou passée) : elle ne s'ouvre plus d'elle-même."""
        from . import db

        account = _need(request)
        with espaces.using(account["id"]), db.session() as conn:
            db.set_meta(conn, "mise_en_route", store.now())
        return {"ok": True}

    # ------------------------------------------------- administration
    @app.post("/api/en-ligne/admin/club")
    def admin_club(request: Request) -> dict:
        """Diffuse les réglages du club de l'administrateur (partenaire, sites externes, club, logos) à tous."""
        from . import db

        me_ = _admin(request)
        values = club_settings(me_["id"])
        if not values:
            raise HTTPException(400, "Règle d'abord, dans ton propre Foulée en ligne, l'application partenaire, les "
                                     "sites externes et le club (Réglages → Club et coach).")
        with store.session() as conn:
            ids = [r["id"] for r in conn.execute("SELECT id FROM comptes WHERE id != ?", (me_["id"],))]
        for account_id in ids:
            with espaces.using(account_id), db.session() as conn:
                apply_club(conn, account_id, me_["id"], values)
        return {"comptes": len(ids), "reglages": sorted(values)}

    def signup_link(request: Request, code: str) -> str:
        return f"{origin(request)}/inscription?code={code}"

    @app.get("/api/en-ligne/admin")
    def admin_state(request: Request) -> dict:
        me_ = _admin(request)
        with store.session() as conn:
            links = {r["compte_id"]: r for r in conn.execute("SELECT compte_id, donnees FROM garmin_liens")}
            waiting = {r["compte_id"] for r in conn.execute(
                "SELECT compte_id FROM accords_parentaux WHERE accepte_le IS NULL")}
            accounts = []
            for row in conn.execute("SELECT * FROM comptes ORDER BY role, nom COLLATE NOCASE").fetchall():
                item = store.account_dict(row, conn)
                link = links.get(row["id"])
                item.update({"garmin": link is not None, "donnees": bool(link and link["donnees"]),
                             "parent_en_attente": row["id"] in waiting, "moi": row["id"] == me_["id"]})
                accounts.append(item)
            codes = [{"code": r["code"], "role": r["role"], "coach": r["nom"] if r["role"] == "eleve" else None,
                      "expire_le": r["expire_le"], "lien": signup_link(request, r["code"])}
                     for r in conn.execute("""SELECT i.code, i.role, i.expire_le, c.nom FROM invitations i
                                              JOIN comptes c ON c.id = i.coach_id
                                              WHERE i.utilisee_par IS NULL AND i.expire_le >= ?
                                              ORDER BY i.cree_le DESC""", (store.now(),))]
        return {"comptes": accounts, "codes": codes}

    @app.post("/api/en-ligne/admin/codes")
    def admin_code(request: Request, payload: dict) -> dict:
        me_ = _admin(request)
        role = payload.get("role")
        with store.session() as conn:
            if role == "coach":
                owner = me_["id"]
            else:
                owner = int(payload.get("coach_id") or 0)
                coach = conn.execute("SELECT role FROM comptes WHERE id = ?", (owner,)).fetchone()
                if coach is None or coach["role"] != "coach":
                    raise HTTPException(400, "Choisis le coach dont l'élève rejoindra le groupe.")
            try:
                made = store.create_invitation(conn, owner, "coach" if role == "coach" else "eleve")
            except store.RelayError as exc:
                raise HTTPException(400, str(exc)) from None
        return {**made, "lien": signup_link(request, made["code"])}

    @app.delete("/api/en-ligne/admin/codes/{code}")
    def admin_drop_code(request: Request, code: str) -> dict:
        _admin(request)
        with store.session() as conn:
            conn.execute("DELETE FROM invitations WHERE code = ? AND utilisee_par IS NULL", (store.clean_code(code),))
        return {"ok": True}

    def target(conn, me_: dict, account_id: int):
        row = conn.execute("SELECT * FROM comptes WHERE id = ?", (account_id,)).fetchone()
        if row is None:
            raise HTTPException(404, "Compte introuvable.")
        if row["id"] == me_["id"]:
            raise HTTPException(400, "Pas sur ton propre compte.")
        return row

    @app.put("/api/en-ligne/admin/comptes/{account_id}")
    def admin_change(request: Request, account_id: int, payload: dict) -> dict:
        me_ = _admin(request)
        with store.session() as conn:
            row = target(conn, me_, account_id)
            if "actif" in payload:
                store.set_active(conn, row["id"], payload["actif"] is True)
                if payload["actif"] is True:  # rouvrir par l'administrateur vaut aussi pour un accord parental reçu ailleurs
                    conn.execute("UPDATE accords_parentaux SET accepte_le = COALESCE(accepte_le, ?) WHERE compte_id = ?",
                                 (store.now(), row["id"]))
            if payload.get("role") == "coach" and row["role"] != "coach":
                conn.execute("UPDATE comptes SET role = 'coach', coach_id = NULL WHERE id = ?", (row["id"],))
        return {"ok": True}

    @app.post("/api/en-ligne/admin/comptes/{account_id}/mot-de-passe")
    def admin_password(request: Request, account_id: int) -> dict:
        me_ = _admin(request)
        password = "-".join(secrets.token_hex(3) for _ in range(3))  # 20 caractères, facile à dicter
        with store.session() as conn:
            row = target(conn, me_, account_id)
            store.set_password(conn, row["id"], password)
        return {"mot_de_passe": password}

    @app.delete("/api/en-ligne/admin/comptes/{account_id}")
    def admin_delete(request: Request, account_id: int) -> dict:
        me_ = _admin(request)
        with store.session() as conn:
            row = target(conn, me_, account_id)
            store.delete_account(conn, row["id"])
        log.info("Compte %s supprimé par l'administrateur", account_id)
        return {"ok": True}

    @app.post("/api/coach/mot-de-passe")
    def change_password(request: Request, payload: dict = Body(...)) -> dict:  # noqa: B008
        """Réglages → Coach et élèves → « Changer le mot de passe » : celui de la connexion en ligne. Ce navigateur et
        l'espace du compte restent connectés ; les autres sessions se ferment."""
        account = _need(request)
        keep = [space_session(account["id"])]
        with store.session() as conn:
            found = store.session_account(conn, request.cookies.get(COOKIE))
            row = conn.execute("SELECT * FROM comptes WHERE id = ?", (account["id"],)).fetchone()
            if not store.check_password(str(payload.get("actuel") or ""), row["mot_de_passe"]):
                raise HTTPException(400, "Mot de passe actuel incorrect.")
            try:
                store.set_password(conn, account["id"], str(payload.get("nouveau") or ""),
                                   keep=tuple(k for k in [*keep, found[1] if found else None] if k))
            except store.RelayError as exc:
                raise HTTPException(400, str(exc)) from None
        log.info("Mot de passe changé par %s", account["identifiant"])
        return {"ok": True}

    # Tout le reste : l'interface de Foulée, sur l'espace du compte
    inner = web.create_app(online=account_of)
    jobs = inner.state.sync_jobs
    app.state.synchro_auto = AutoSync(lambda sources: jobs.get().start(sources=sources), lambda: wait_for(jobs),
                                      lambda message: log.info("Synchro automatique : %s", message),
                                      profiles=sync_profiles)
    app.mount("/", inner)
    return app


# --------------------------------------------------------------- synchro automatique
def sync_profiles() -> list[dict]:
    """Les espaces des comptes actifs : chacun se synchronise au rythme choisi dans ses Réglages."""
    with store.session() as conn:
        ids = [row["id"] for row in conn.execute("SELECT id FROM comptes WHERE actif = 1 ORDER BY id")]
    return [espaces.profile(account) for account in ids if espaces.exists(account)]


def wait_for(jobs, timeout: float = 3600) -> dict:
    """Attend la fin de la synchro de l'espace courant."""
    job = jobs.get()
    deadline = time.monotonic() + timeout
    while job.snapshot()["en_cours"] and time.monotonic() < deadline:
        time.sleep(1)
    return job.snapshot()


class AutoSync(desktop.AutoSync):
    """La synchro automatique de la version en ligne, comme celle du PC : Withings, le calendrier et la clé Garmin
    gardée, au rythme choisi dans les Réglages de chaque compte. Sans la veille de l'appli du PC : la montre envoie
    ses séances d'elle-même."""

    def watch(self) -> list[str]:
        return []

    def tick(self) -> dict | None:
        result = None
        for entry in self.profiles():
            if self.stopped.is_set():
                break
            try:  # un espace en défaut ne prive pas les autres de leur synchro
                with config.using_profile(entry):
                    state = self._tick_current(None)
            except Exception:
                log.exception("Synchro automatique de %s impossible", entry["id"])
                continue
            if state is not None:
                result = state
        return result


def start_server(app: FastAPI, host: str = "127.0.0.1", port: int = 8770) -> None:
    """Au lancement du serveur (pas dans les tests) : la synchro automatique, et les appels des espaces au relais par
    la machine elle-même."""
    global LOOPBACK
    from . import coach

    LOOPBACK = f"http://{'127.0.0.1' if host in ('0.0.0.0', '::', '') else host}:{port}"
    coach.transport = _loopback_transport(coach.transport)
    app.state.synchro_auto.begin()

