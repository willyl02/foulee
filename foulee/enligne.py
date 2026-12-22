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
import os
import re
import secrets
import shutil
import threading
import time
from typing import Any
from urllib.parse import quote

from fastapi import Body, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from . import __version__, config, desktop, statique, web
from .relais import courriel, espaces, garmin, notifs, service, store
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
p.field-hint { margin: 6px 0 0; font-size: 13px; }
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
.msg.toast { position: fixed; left: 50%; bottom: 20px; transform: translateX(-50%); z-index: 60; margin: 0;
  width: max-content; max-width: min(92vw, 640px); padding: 12px 16px; cursor: pointer; background: #2a1a1c;
  border: 1px solid rgba(230, 103, 103, .5); box-shadow: 0 10px 30px rgba(0, 0, 0, .45); animation: toast-in .2s ease-out; }
.msg.toast.ok { background: #13281f; border-color: rgba(31, 174, 123, .5); }
@keyframes toast-in { from { opacity: 0; transform: translate(-50%, 10px); } }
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
<footer>Foulée {html.escape(__version__)} · <a href="/notice.pdf" target="_blank">La notice (PDF)</a> · <a href="{site_url('/confidentialite')}">Confidentialité</a> ·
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
    account["ferme"] = lambda method, path: service.closed_path(service_settings(), path)
    account["boot"] = lambda conn: boot(account, conn)
    account["prepare"] = lambda conn: prepare(account, conn)
    account["pastilles"] = lambda items: pills(account, items)
    return account


def service_settings() -> dict:
    """Les réglages du service, choisis par l'administrateur (relus au plus toutes les 10 secondes)."""
    return service.cached(store.session)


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


def shared_atelier_sessions(current: int, entries: list[dict]) -> dict:
    """Les séances partagées (course et renfo) des autres comptes de la liste, avec le prénom de qui les partage."""
    from . import atelier, db, renfo_seances

    out: dict[str, list[dict]] = {"course": [], "renfo": []}
    for entry in entries:
        if entry["id"] == current or not espaces.exists(entry["id"]):
            continue
        who = (entry["nom"] or "?").split()[0]
        try:
            with espaces.using(entry["id"]), db.session(readonly=True) as conn:
                found = {"course": atelier.saved(conn), "renfo": renfo_seances.saved(conn)}
        except Exception:  # un espace illisible ne prive pas des autres
            log.exception("Séances partagées du compte %s", entry["id"])
            continue
        for kind, sessions in found.items():
            out[kind] += [{**s, "de": who} for s in sessions if s.get("partage")]
    return out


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


def club_settings(source: int, parts: list[str] | None = None) -> dict:
    """Les réglages du club du compte modèle, limités à ce que l'administrateur diffuse (``parts`` : service.SHARED ;
    « logos » se lit dans apply_club)."""
    from . import db

    if not espaces.exists(source):
        return {}
    parts = service_settings()["diffusion"] if parts is None else parts
    with espaces.using(source), db.session(readonly=True) as conn:
        settings = db.get_settings(conn)
    values = {key: settings.get(key) for key in CLUB_SETTINGS if key in parts and settings.get(key)}
    if isinstance(values.get("club"), dict):  # le club, pas la licence de l'administrateur
        values["club"] = {k: v for k, v in values["club"].items() if k != "licence"}
    return values


def _site_key(address) -> str:
    """Une adresse de site, pour reconnaître le même site chez deux comptes (https, www et / final mis à part)."""
    text = str(address or "").strip().lower().rstrip("/")
    for prefix in ("https://", "http://", "www."):
        text = text.removeprefix(prefix)
    return text


def merge_sites(mine, club) -> tuple[list[dict], dict[str, str]]:
    """Les sites du club ajoutés à ceux du compte, sans rien lui retirer : un site déjà là (même adresse) prend le nom
    du club et garde sa place ; les autres arrivent à la suite, sous un identifiant libre (8 sites au plus). Renvoie
    aussi, pour chaque site du club, l'identifiant qu'il a chez le compte (pour son logo)."""
    from . import partenaire

    result = [dict(site) for site in (mine or [])]
    mapping: dict[str, str] = {}
    for site in club or []:
        same = next((s for s in result if _site_key(s.get("adresse")) == _site_key(site.get("adresse"))), None)
        if same is not None:
            same["nom"] = site["nom"]
            mapping[site["id"]] = same["id"]
            continue
        if len(result) >= partenaire.MAX_SITES:
            continue
        taken, new_id, counter = {s["id"] for s in result}, site["id"], 1
        while new_id in taken:
            new_id, counter = f"s{counter}", counter + 1
        result.append({**site, "id": new_id})
        mapping[site["id"]] = new_id
    return result, mapping


def _read_logos(path) -> dict:
    import json

    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def merge_logos(source: int, target: int, sites: dict[str, str], logos: set[str] | None = None,
                overwrite: bool = False) -> None:
    """La logothèque du club portée chez le compte. ``logos`` : les logos importés choisis (None : tous).

    Fusion : ils arrivent à côté des siens (renumérotés s'il le faut, un même fichier n'entre qu'une fois), les choix du
    club (club, application partenaire, sites du club) s'appliquent quand leur logo fait partie de l'envoi, ceux du
    compte pour ses propres sites restent, et sa case « Accueil » ne bouge pas. Écraser : sa logothèque devient celle
    envoyée (ses logos importés partent)."""
    import json
    import shutil

    origin, dest = espaces.folder(source) / "logos", espaces.folder(target) / "logos"
    if origin.is_dir():
        dest.mkdir(parents=True, exist_ok=True)
        club, mine = _read_logos(origin / "logos.json"), _read_logos(dest / "logos.json")
        if overwrite:
            for item in mine.get("importes") or []:
                if isinstance(item, dict):
                    (dest / f"{item.get('id')}.png").unlink(missing_ok=True)
            mine = {"accueil": club.get("accueil", True)}
        imported = [dict(x) for x in mine.get("importes") or [] if isinstance(x, dict)]
        used = {str(x.get("id")) for x in imported}
        sent = {str(x.get("id")) for x in club.get("importes") or [] if isinstance(x, dict)}
        renamed: dict[str, str] = {}
        for item in club.get("importes") or []:
            if not isinstance(item, dict) or not (origin / f"{item.get('id')}.png").exists():
                continue
            if logos is not None and str(item["id"]) not in logos:
                continue
            same = next((x for x in imported if item.get("empreinte") and x.get("empreinte") == item.get("empreinte")), None)
            if same is not None:
                renamed[str(item["id"])] = str(same["id"])
                continue
            number = 1
            while f"u{number}" in used:
                number += 1
            new_id = f"u{number}"
            used.add(new_id)
            shutil.copyfile(origin / f"{item['id']}.png", dest / f"{new_id}.png")
            imported.append({**item, "id": new_id})
            renamed[str(item["id"])] = new_id

        def carried(logo):     # un logo livré avec Foulée, ou un logo importé qui fait partie de l'envoi
            if not isinstance(logo, str):
                return None
            return renamed.get(logo) if logo in sent else logo

        state = {**mine, "importes": imported}
        for use in ("club", "partenaire"):
            if (logo := carried(club.get(use))) is not None:
                state[use] = logo
        own_sites = dict(mine.get("sites") or {}) if isinstance(mine.get("sites"), dict) else {}
        for site_id, logo in (club.get("sites") or {}).items() if isinstance(club.get("sites"), dict) else ():
            if site_id in sites and (logo := carried(logo)) is not None:
                own_sites[sites[site_id]] = logo
        state["sites"] = own_sites
        state["accueil"] = mine["accueil"] if "accueil" in mine else club.get("accueil", True)
        tmp = dest / "logos.json.tmp"
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(dest / "logos.json")
    origin, dest = espaces.folder(source) / "sites-logos", espaces.folder(target) / "sites-logos"
    if origin.is_dir():      # les logos d'avant la logothèque : l'application partenaire et les sites du club
        dest.mkdir(parents=True, exist_ok=True)
        for path in origin.glob("*.png"):
            name = "partenaire" if path.stem == "partenaire" else sites.get(path.stem)
            if name:
                shutil.copyfile(path, dest / f"{name}.png")


MODES = ("fusion", "ecraser")


CLUB_FIELDS = {"actif": "Fait partie du club", "nom": "Nom du club", "numero": "Numéro FFA du club",
               "president": "Président(e)", "adresse": "Adresse", "code_postal": "Code postal", "ville": "Ville",
               "telephone": "Téléphone", "email": "E-mail", "site": "Site du club", "page": "Page athle.fr"}


def apply_club(conn, target: int, source: int, values: dict | None = None, parts: list[str] | None = None, *,
               mode: str = "fusion", sites: list[str] | None = None, logos: list[str] | None = None,
               champs: list[str] | None = None) -> bool:
    """Porte les réglages du club du compte modèle chez le compte ``target`` (connexion ouverte sur sa base) : ce que
    l'administrateur diffuse parmi application partenaire, sites externes, club, logos ; ``sites`` et ``logos``
    limitent l'envoi à ceux choisis (None : tous, ou le choix gardé pour les nouveaux comptes).

    « fusion » (par défaut) : les sites du club s'ajoutent aux siens, le club et l'application partenaire complètent
    les siens, les logos rejoignent sa logothèque. « ecraser » : ces réglages deviennent ceux du club (sa licence
    reste la sienne). Renvoie False s'il n'y a rien à porter."""
    from . import db

    if target == source:
        return False
    chosen = service_settings().get("diffusion_choix") or {}
    sites = chosen.get("sites") if sites is None else sites
    logos = chosen.get("logos") if logos is None else logos
    champs = chosen.get("champs") if champs is None else champs
    parts = service_settings()["diffusion"] if parts is None else parts
    values = club_settings(source, parts) if values is None else dict(values)
    if sites is not None and isinstance(values.get("sites_externes"), list):
        values["sites_externes"] = [x for x in values["sites_externes"] if x.get("id") in set(sites)]
    if champs is not None and isinstance(values.get("club"), dict):   # seulement les infos du club choisies
        values["club"] = {k: v for k, v in values["club"].items() if k in set(champs)}
        if not values["club"]:
            values.pop("club")
    logos_on = "logos" in parts and any((espaces.folder(source) / name).is_dir() for name in CLUB_FOLDERS)
    if not values and not logos_on:
        return False
    overwrite = mode == "ecraser"
    current = db.get_settings(conn)
    mapping: dict[str, str] = {}
    if "sites_externes" not in values and logos_on:  # les logos seuls : ceux des sites que le compte a déjà
        club_sites = club_settings(source, ["sites_externes"]).get("sites_externes")
        _, found = merge_sites(current.get("sites_externes"), club_sites)
        own = {x["id"] for x in current.get("sites_externes") or []}
        mapping = {k: v for k, v in found.items() if v in own}
    for key, value in values.items():
        mine = current.get(key)
        if key == "club":
            mine = mine if isinstance(mine, dict) else {}
            base = {} if overwrite and champs is None else mine     # écraser une seule info : les autres restent
            value = {**base, **value, **({"licence": mine["licence"]} if mine.get("licence") else {})}
        elif key == "partenaire" and isinstance(mine, dict) and isinstance(value, dict) and not overwrite:
            value = {**mine, **value}
        elif key == "sites_externes":
            if overwrite:
                mapping = {x["id"]: x["id"] for x in value}
            else:
                value, mapping = merge_sites(mine, value)
        db.set_setting(conn, key, value)
    if logos_on:
        merge_logos(source, target, mapping, None if logos is None else set(logos), overwrite)
    db.set_meta(conn, "club_modele", store.now())
    return True


def retire_club(conn, target: int, source: int, part: str, *, sites: list[str] | None = None,
                logos: list[str] | None = None, champs: list[str] | None = None) -> bool:
    """Retire du compte ``target`` ce que le club lui avait donné : l'application partenaire (si c'est celle de
    l'administrateur, même adresse), les sites choisis (reconnus à leur adresse), les infos du club choisies, les logos
    choisis (reconnus à leur fichier). ``None`` : tous ceux de l'administrateur. Ce que le compte a ajouté lui-même
    reste. Renvoie True si quelque chose a changé."""
    import json

    from . import db

    if target == source:
        return False
    current = db.get_settings(conn)
    model = club_settings(source, [part]) if part != "logos" else {}
    changed = False
    state_path = espaces.folder(target) / "logos" / "logos.json"
    state = _read_logos(state_path)
    if part == "partenaire":
        mine, theirs = current.get("partenaire"), model.get("partenaire")
        if isinstance(mine, dict) and isinstance(theirs, dict) and _site_key(mine.get("adresse")) == _site_key(theirs.get("adresse")):
            conn.execute("DELETE FROM settings WHERE key = 'partenaire'")
            state.pop("partenaire", None)
            changed = True
    elif part == "sites_externes":
        wanted = [x for x in model.get("sites_externes") or [] if sites is None or x.get("id") in set(sites)]
        keys = {_site_key(x.get("adresse")) for x in wanted}
        mine = current.get("sites_externes") or []
        kept = [x for x in mine if _site_key(x.get("adresse")) not in keys]
        if len(kept) != len(mine):
            gone = {x["id"] for x in mine} - {x["id"] for x in kept}
            db.set_setting(conn, "sites_externes", kept)
            if isinstance(state.get("sites"), dict):
                state["sites"] = {k: v for k, v in state["sites"].items() if k not in gone}
            changed = True
    elif part == "club":
        mine = current.get("club")
        if isinstance(mine, dict):
            fields = [f for f in (champs if champs is not None else CLUB_FIELDS) if f in CLUB_FIELDS]
            value = {**mine, **{f: (False if f == "actif" else "") for f in fields}}
            if value != mine:
                db.set_setting(conn, "club", value)
                changed = True
    elif part == "logos":
        club_state = _read_logos(espaces.folder(source) / "logos" / "logos.json")
        prints = {x.get("empreinte") for x in club_state.get("importes") or []
                  if isinstance(x, dict) and x.get("empreinte") and (logos is None or str(x.get("id")) in set(logos))}
        gone = [x for x in state.get("importes") or [] if isinstance(x, dict) and x.get("empreinte") in prints]
        if gone:
            ids = {str(x["id"]) for x in gone}
            state["importes"] = [x for x in state["importes"] if str(x.get("id")) not in ids]
            for use in ("club", "partenaire"):
                if state.get(use) in ids:
                    state.pop(use)
            if isinstance(state.get("sites"), dict):
                state["sites"] = {k: v for k, v in state["sites"].items() if v not in ids}
            for logo in ids:
                (state_path.parent / f"{logo}.png").unlink(missing_ok=True)
            changed = True
    if changed and state_path.exists():
        tmp = state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(state_path)
    return changed


def club_material(source: int) -> dict:
    """Pour la carte « Réglages du club pour tous » : ce que l'administrateur peut diffuser, tel qu'il l'a réglé dans
    son propre Foulée en ligne (application partenaire, sites, club, logos importés et livrés)."""
    from . import db, logotheque

    out: dict = {"partenaire": None, "sites": [], "club": None, "champs": [], "logos": [], "choix": {}}
    if not espaces.exists(source):
        return out
    with espaces.using(source):
        with db.session(readonly=True) as conn:
            settings = db.get_settings(conn)
        listing = logotheque.listing()
    partner = settings.get("partenaire")
    if isinstance(partner, dict) and partner.get("nom"):
        out["partenaire"] = {"nom": partner.get("nom"), "adresse": partner.get("adresse"), "actif": bool(partner.get("actif"))}
    out["sites"] = [{"id": x.get("id"), "nom": x.get("nom"), "adresse": x.get("adresse")}
                    for x in settings.get("sites_externes") or [] if isinstance(x, dict)]
    club = settings.get("club")
    if isinstance(club, dict) and (club.get("nom") or club.get("adresse")):
        out["club"] = {"nom": club.get("nom"), "ville": club.get("ville") or club.get("adresse")}
        out["champs"] = [{"id": key, "nom": label, "valeur": ("oui" if club.get(key) else "non") if key == "actif"
                          else club.get(key) or ""} for key, label in CLUB_FIELDS.items()
                         if key == "actif" or club.get(key)]
    out["logos"] = [{"id": x["id"], "nom": x["nom"], "integre": x["integre"], "v": x.get("v")} for x in listing["logos"]]
    out["choix"] = {"club": listing.get("club"), "partenaire": listing.get("partenaire"), "sites": listing.get("sites") or {}}
    return out


def prepare(account: dict, conn) -> None:
    """Avant /api/bootstrap : au premier passage, les réglages du club arrivent d'eux-mêmes dans l'espace ; le compte
    est relié au relais (coach, élèves, messages, notifications), comme un profil de la version installée."""
    from . import db

    if db.get_meta(conn, "club_modele") is None:
        source = club_source()
        if source is not None and source != account["id"] and apply_club(conn, account["id"], source):
            conn.commit()
    if not service_settings()["cle_garmin"]:  # retirée par l'administrateur : la clé ne reste pas sur le serveur
        from . import vault

        if vault.has_key():
            vault.delete_key()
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
    settings = service_settings()
    return {
        "machine": "en_ligne", "acces": "en_ligne", "installation": "en_ligne", "application": False,
        "dossier_donnees": "", "maj": False, "claude_possible": False, "utilisateurs": browser_cards(account),
        "utilisateur": {"id": account["profil"]["id"], "principal": False, "code": False, "claude": False},
        "strava": {"connecte": False, "appli": False, "refus": None, "seances": 0},  # Strava : version installée
        "en_ligne": {"compte": {k: account.get(k) for k in ("identifiant", "nom", "role", "admin")},
                     "garmin": watch, "appareil": device(conn), "site": site_url("").rstrip("/"),
                     "mise_en_route": db.get_meta(conn, "mise_en_route"),
                     # choisis par l'administrateur pour tous (relais/service.py)
                     "fonctions": {name: service.enabled(settings, name) for name in service.FEATURES},
                     "annonce": service.active_announcement(settings),
                     # nouveautés en test : ouvertes à ce compte ou non (testeurs, ou tous)
                     "testeur": service.is_tester(account),
                     "canal": service.server_channel(settings)[0],
                     "en_test": [PREVIEW_LABELS.get(name, (name,))[0] for name in service.PREVIEWS
                                 if settings.get(name) == "testeurs"],
                     "nouveautes": {name: service.open_to(settings, name, account) for name in service.PREVIEWS},
                     "maintenance": bool(settings["maintenance"])},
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
def next_page(value: str | None) -> str:
    """Où aller après la connexion : seulement la page « Autoriser Claude » (claude_en_ligne.py), jamais ailleurs."""
    value = (value or "").strip()
    return value if re.fullmatch(r"/claude/autoriser\?demande=[A-Za-z0-9_-]{16,64}", value) else ""


def login_page(message: str = "", ident: str = "", status: int = 200, *, adding: bool = False,
               suite: str = "") -> HTMLResponse:
    head = ("<h1>Ajouter un compte</h1><p class=\"hint\">Celui d'une autre personne qui utilise ce navigateur (ta famille, "
            "par exemple). Les comptes déjà ouverts restent dans le menu en haut à droite de l'Accueil : tu passes de "
            "l'un à l'autre sans retaper de mot de passe.</p>" if adding
            else "<h1>Connexion</h1><p class=\"hint\">Avec l'identifiant et le mot de passe de ton compte Foulée.</p>")
    back = '<p class="hint"><a href="/#/vue/accueil">Annuler</a></p>' if adding else ""
    return page("Connexion", f"""<div class="card">{head}
{f'<p class="msg">{esc(message)}</p>' if message else ''}
<form method="post" action="/connexion">{'<input type="hidden" name="ajout" value="1">' if adding else ''}{f'<input type="hidden" name="suite" value="{esc(suite)}">' if suite else ''}
<label>Identifiant<input type="text" name="identifiant" value="{esc(ident)}" autocomplete="username" autocapitalize="off" required></label>
<label>Mot de passe<input type="password" name="mot_de_passe" autocomplete="current-password" required></label>
<button class="primary" type="submit">Se connecter</button></form>
{'' if adding else '<p class="hint"><a href="/mot-de-passe-oublie">Mot de passe oublié ?</a></p>'}</div>{back}
<p class="hint">Pas encore de compte ? Il te faut un code d'inscription, donné par ton coach ou par le club :
<a href="/inscription">je m'inscris</a>.</p>""", status=status)


def forgot_page(message: str = "", ident: str = "", status: int = 200) -> HTMLResponse:
    """« Mot de passe oublié », premier temps : l'identifiant."""
    return page("Mot de passe oublié", f"""<div class="card"><h1>Mot de passe oublié</h1>
<p class="hint">Un code à six chiffres part à l'adresse e-mail confirmée de ton compte (celle de l'inscription, ou des
réglages de notifications).</p>
{f'<p class="msg">{esc(message)}</p>' if message else ''}
<form method="post" action="/mot-de-passe-oublie">
<label>Ton identifiant<input type="text" name="identifiant" value="{esc(ident)}" autocomplete="username" autocapitalize="off" required autofocus></label>
<button class="primary" type="submit">Recevoir un code</button></form></div>
<p class="hint"><a href="/connexion">Retour à la connexion</a></p>""", status=status)


def reset_page(token: str, message: str = "", status: int = 200) -> HTMLResponse:
    """« Mot de passe oublié », deuxième temps : le code reçu et le nouveau mot de passe. Même page que le compte
    existe ou non : elle ne dit pas si un identifiant est pris."""
    return page("Mot de passe oublié", f"""<div class="card"><h1>Nouveau mot de passe</h1>
<p>Si ce compte a une adresse e-mail confirmée, un code à six chiffres vient d'y partir. Il vaut
{store.RESET_MINUTES} minutes ; regarde aussi dans les indésirables.</p>
{f'<p class="msg">{esc(message)}</p>' if message else ''}
<form method="post" action="/mot-de-passe-oublie/changer"><input type="hidden" name="jeton" value="{esc(token)}">
<label>Code reçu par e-mail<input type="text" name="code_email" inputmode="numeric" autocomplete="one-time-code" maxlength="7" pattern="[0-9 ]*" required autofocus></label>
<label>Nouveau mot de passe (10 caractères au moins)<input type="password" name="mot_de_passe" autocomplete="new-password" required></label>
<label>Le même, pour confirmer<input type="password" name="mot_de_passe2" autocomplete="new-password" required></label>
<button class="primary" type="submit">Changer mon mot de passe</button></form></div>
<p class="hint">Rien reçu ? Ton compte n'a peut-être pas encore d'adresse confirmée : l'administrateur de Foulée
peut remettre ton mot de passe. <a href="/mot-de-passe-oublie">Redemander un code</a>.</p>""", status=status)


def signup_page(code: str = "", message: str = "", values: dict | None = None, status: int = 200) -> HTMLResponse:
    v = values or {}
    checked = "checked" if v.get("moins15") else ""
    return page("Inscription", f"""<div class="card"><h1>Créer mon compte</h1>
<p class="hint">Avec le code à usage unique que t'a donné ton coach ou le club.</p>
{f'<p class="msg">{esc(message)}</p>' if message else ''}
<form method="post" action="/inscription">
<label>Code d'inscription<input type="text" name="code" value="{esc(code)}" autocapitalize="characters" required></label>
<label>Prénom et nom (vus par ton coach)<input type="text" name="nom" value="{esc(v.get('nom'))}" required></label>
<label>Ton adresse e-mail<input type="email" name="email" value="{esc(v.get('email'))}" autocomplete="email" autocapitalize="off" spellcheck="false" required></label>
<p class="hint field-hint">Un code à six chiffres y part pour la confirmer. Ensuite, Foulée t'y prévient quand ton coach
ajoute, modifie ou annule une séance, et quand il t'écrit (à couper quand tu veux, dans les réglages).</p>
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


def verify_page(token: str, address: str, code: str, message: str = "", status: int = 200, *, sent: bool = False) -> HTMLResponse:
    """Inscription, deuxième temps : le code reçu par e-mail. Le compte n'existe qu'une fois l'adresse confirmée."""
    note = (f'<p class="msg">{esc(message)}</p>' if message
            else '<p class="msg ok">Nouveau code envoyé : seul le dernier compte.</p>' if sent else "")
    return page("Inscription", f"""<div class="card"><h1>Vérifie ton e-mail</h1>
<p>Un code à six chiffres vient de partir à <b>{esc(address)}</b>. Tape-le ici pour créer ton compte.</p>
<p class="hint">Il vaut {store.SIGNUP_MINUTES} minutes. Rien reçu ? Regarde dans les indésirables (ou « Promotions »).</p>
{note}
<form method="post" action="/inscription/verifier"><input type="hidden" name="jeton" value="{esc(token)}">
<label>Code reçu par e-mail<input type="text" name="code_email" inputmode="numeric" autocomplete="one-time-code" maxlength="7" pattern="[0-9 ]*" required autofocus></label>
<button class="primary" type="submit">Créer mon compte</button></form>
<form method="post" action="/inscription/renvoyer"><input type="hidden" name="jeton" value="{esc(token)}">
<button type="submit">Renvoyer un code</button></form></div>
<p class="hint">Mauvaise adresse ? <a href="/inscription?code={quote(code)}">Recommence l'inscription</a>.</p>""", status=status)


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


def closed_signup_page() -> HTMLResponse:
    return page("Inscription", """<div class="card"><h1>Inscriptions fermées</h1><p>Le club n'ouvre pas de nouveaux
comptes pour l'instant. Vois avec ton coach ou le club.</p></div>
<p class="hint">Déjà un compte ? <a href="/connexion">Connexion</a>.</p>""", status=403)


def maintenance_text() -> str:
    return (service_settings()["message_maintenance"]
            or "Foulée en ligne est en maintenance : reviens dans un moment. Les données de ta montre arrivent quand même.")


def _folder_size(path) -> int:
    total = 0
    stack = [path]
    while stack:
        try:
            with os.scandir(stack.pop()) as entries:
                for entry in entries:
                    if entry.is_dir(follow_symlinks=False):
                        stack.append(entry.path)
                    elif entry.is_file(follow_symlinks=False):
                        total += entry.stat(follow_symlinks=False).st_size
        except OSError:
            continue
    return total


def server_state() -> dict:
    """État du serveur, pour la page d'administration : comptes, montres, réception Garmin, disque."""
    import shutil
    from datetime import timedelta

    from .relais import garmin_recus

    base = store.db_path().parent
    with store.session() as conn:
        def count(sql: str, *args) -> int:
            return conn.execute(sql, args).fetchone()[0]
        six_months = (store.local_now() - timedelta(days=183)).isoformat(sep=" ")
        accounts = {
            "total": count("SELECT COUNT(*) FROM comptes"),
            "actifs": count("SELECT COUNT(*) FROM comptes WHERE actif = 1"),
            "coachs": count("SELECT COUNT(*) FROM comptes WHERE role = 'coach'"),
            "eleves": count("SELECT COUNT(*) FROM comptes WHERE role = 'eleve'"),
            "a_valider": count("SELECT COUNT(*) FROM comptes WHERE a_valider = 1"),
            "parents": count("SELECT COUNT(*) FROM accords_parentaux WHERE accepte_le IS NULL"),
            "endormis": count("SELECT COUNT(*) FROM comptes WHERE COALESCE(derniere_connexion, cree_le) < ?", six_months),
        }
        watches = {"reliees": count("SELECT COUNT(*) FROM garmin_liens"),
                   "donnees": count("SELECT COUNT(*) FROM garmin_liens WHERE donnees = 1")}
        last = garmin_recus.last_push(conn)
        settings = service.get(conn)
    disk = shutil.disk_usage(base)
    channel, source = service.server_channel(settings)
    return {"version": __version__, "canal": channel, "canal_choisi": source == "administration", "comptes": accounts,
            "montres": watches, "dernier_envoi_garmin": last,
            "disque": {"libre": disk.free, "total": disk.total, "espaces": _folder_size(base / "comptes"),
                       "relais": (base / "relais.db").stat().st_size if (base / "relais.db").exists() else None}}


ADMIN_SCRIPT = """<script>
const H = { "X-Foulee": "1", "Content-Type": "application/json" };
const $ = (s) => document.querySelector(s);
const $$ = (s) => [...document.querySelectorAll(s)];
const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
async function call(method, url, body) {
  const res = await fetch(url, { method, headers: H, body: body ? JSON.stringify(body) : undefined });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || res.statusText);
  return data;
}
// Le message flotte en bas de l'écran, sans faire remonter la page ; il s'en va seul (un clic le ferme aussi).
let sayTimer = null;
function say(text, ok) {
  const m = $("#msg"); m.textContent = text; m.className = ok ? "msg toast ok" : "msg toast"; m.hidden = !text;
  clearTimeout(sayTimer); if (text) sayTimer = setTimeout(() => { m.hidden = true; }, ok ? 5000 : 10000);
}
document.addEventListener("click", (e) => { if (e.target.id === "msg") e.target.hidden = true; });
const bytes = (n) => n == null ? "—" : n >= 1e9 ? `${(n / 1e9).toFixed(1)} Go` : n >= 1e6 ? `${(n / 1e6).toFixed(1)} Mo` : `${Math.round(n / 1e3)} ko`;
const day = (iso) => iso ? new Date(iso.replace(" ", "T")).toLocaleString("fr-FR", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "jamais";
let state = null;
function paintService(sv) {
  $$("[data-svc]").forEach((el) => {
    const key = el.dataset.svc;
    if (el.type === "checkbox") el.checked = Boolean(sv[key]);
    else if (el.tagName === "SELECT") el.value = String(sv[key]);
    else if (document.activeElement !== el) el.value = sv[key] ?? "";
  });
  $$("[data-part]").forEach((el) => { el.checked = sv.diffusion.includes(el.dataset.part); });
  const a = sv.annonce;
  if (document.activeElement?.closest?.("#annonce") == null) {
    $("#an-texte").value = a?.texte || ""; $("#an-lien").value = a?.lien || ""; $("#an-fin").value = a?.jusqu_au || "";
  }
  $("#an-etat").innerHTML = a ? `<span class="chip good">publiée</span> ${a.jusqu_au ? `jusqu'au ${esc(a.jusqu_au)}` : "sans date de fin"}` : '<span class="chip">aucune annonce</span>';
  $("#an-retirer").hidden = !a;
  $("#mt-etat").innerHTML = sv.maintenance ? '<span class="chip bad">maintenance en cours : seul l\\'administrateur entre</span>' : "";
  $("#days").textContent = sv.codes_jours;
}
function paintState(e) {
  const c = e.comptes, w = e.montres, d = e.disque;
  const used = d.total ? Math.round(100 * (1 - d.libre / d.total)) : 0;
  $("#etat").innerHTML = [
    ["Comptes", `${c.actifs} actif${c.actifs > 1 ? "s" : ""} sur ${c.total}`, `${c.coachs} coach${c.coachs > 1 ? "s" : ""} · ${c.eleves} élève${c.eleves > 1 ? "s" : ""}`],
    ["En attente", `${c.a_valider + c.parents}`, `${c.a_valider} à valider · ${c.parents} accord${c.parents > 1 ? "s" : ""} parental${c.parents > 1 ? "aux" : ""}`],
    ["Montres Garmin", `${w.reliees} reliée${w.reliees > 1 ? "s" : ""}`, `${w.donnees} avec l'accord pour les données`],
    ["Dernier envoi Garmin", e.dernier_envoi_garmin ? day(e.dernier_envoi_garmin.le || e.dernier_envoi_garmin.date || e.dernier_envoi_garmin.quand) : "jamais", "réception des données des montres"],
    ["Disque", `${bytes(d.libre)} libres`, `${used} % occupé · espaces ${bytes(d.espaces)} · relais ${bytes(d.relais)}`],
    ["Sans connexion depuis 6 mois", `${c.endormis}`, c.endormis ? "à relancer, ou à supprimer (RGPD : ne garder que l'utile)" : "tout le monde est passé récemment"],
    ["Version", esc(e.version), `canal ${e.canal === "beta" ? "bêta" : "stable"}${e.canal_choisi ? " (choisi ici)" : ""}`],
  ].map(([t, v, h]) => `<div class="stat"><small>${t}</small><b>${v}</b><span>${h}</span></div>`).join("");
}
async function load() {
  state = await call("GET", "/api/en-ligne/admin");
  paintService(state.service);
  paintState(state.etat);
  const coachs = state.comptes.filter((c) => c.role === "coach");
  $("#coach").innerHTML = coachs.map((c) => `<option value="${c.id}">${esc(c.nom)} (${esc(c.identifiant)})</option>`).join("");
  $("#codes").innerHTML = state.codes.length ? state.codes.map((c) => `<tr><td><code>${esc(c.code)}</code></td>
    <td>${c.role === "coach" ? '<span class="chip warn">coach</span>' : c.role === "solo" ? "coureur, choisira son coach" : `élève de ${esc(c.coach || "?")}`}</td>
    <td>${esc(c.expire_le.slice(0, 10))}</td><td><div class="actions"><button class="small" data-copy="${esc(c.lien)}">Copier le lien</button>
    <button class="small danger" data-drop="${esc(c.code)}">Annuler</button></div></td></tr>`).join("")
    : `<tr><td colspan="4" class="hint">Aucun code en attente.</td></tr>`;
  $("#comptes").innerHTML = state.comptes.map((c) => `<tr id="compte-${c.id}"><td><b>${esc(c.nom)}</b><br><span class="hint">${esc(c.identifiant)}</span></td>
    <td>${c.admin ? '<span class="chip warn">admin</span> ' : ""}${esc({ coach: "coach", eleve: "élève", solo: "sans coach" }[c.role])}${c.coach ? `<br><span class="hint">de ${esc(c.coach.nom)}</span>` : ""}</td>
    <td>${c.actif ? '<span class="chip good">actif</span>' : c.a_valider ? '<span class="chip warn">à valider</span>' : c.parent_en_attente ? '<span class="chip warn">accord parental attendu</span>' : '<span class="chip bad">bloqué</span>'}${c.a_valider && c.parent_en_attente ? '<br><span class="chip warn">accord parental attendu</span>' : ""}</td>
    <td>${c.garmin ? `<span class="chip good">montre reliée</span>${c.donnees ? ' <span class="chip good">données reçues</span>' : ""}` : '<span class="hint">—</span>'}</td>
    <td>${c.admin ? '<span class="chip good">bêta</span><br><span class="hint">toujours</span>' : c.testeur ? '<span class="chip good">bêta</span>' : '<span class="hint">stable</span>'}</td>
    <td class="hint">${esc((c.derniere_connexion || "jamais").slice(0, 16))}</td>
    <td><div class="actions">${c.moi ? '<span class="hint">toi</span>' : `
      ${c.a_valider ? `<button class="small" data-validate="${c.id}">Valider</button>` : `<button class="small" data-active="${c.id}" data-value="${c.actif ? 0 : 1}">${c.actif ? "Bloquer" : "Rouvrir"}</button>`}
      ${c.role !== "coach" ? `<button class="small" data-role="${c.id}" data-value="coach">Passer coach</button>` : ""}
      <button class="small" data-tester="${c.id}" data-value="${c.testeur ? 0 : 1}">${c.testeur ? "Repasser en stable" : "Passer en bêta"}</button>
      <button class="small" data-password="${c.id}">Nouveau mot de passe</button>
      <button class="small danger" data-delete="${c.id}" data-name="${esc(c.nom)}">Supprimer</button>`}</div></td></tr>`).join("");
  paintOrg(state.comptes);
  paintCommandAccounts(state.comptes);
}
// L'organigramme : chaque coach et ses élèves ; les coureurs sans coach à part
function paintOrg(list) {
  const coachs = list.filter((c) => c.role === "coach");
  const kids = new Map(coachs.map((c) => [c.identifiant, []]));
  const alone = [];
  list.forEach((c) => {
    if (c.role === "eleve" && kids.has(c.coach?.identifiant)) kids.get(c.coach.identifiant).push(c);
    else if (c.role !== "coach") alone.push(c);
  });
  const status = (c) => c.actif ? ["on", "actif"] : (c.a_valider || c.parent_en_attente) ? ["wait", c.a_valider ? "à valider" : "accord parental attendu"] : ["off", "bloqué"];
  const node = (c, kind) => {
    const [cls, label] = status(c);
    const tags = [c.admin ? '<span class="chip warn">admin</span>' : "", c.testeur || c.admin ? '<span class="chip good">bêta</span>' : "",
      c.garmin ? `<span class="chip good" title="${c.donnees ? "montre reliée, données reçues" : "montre reliée"}">montre</span>` : ""].join("");
    return `<button type="button" class="node ${kind} ${cls}" data-goto="${c.id}" title="${esc(label)} · dernière connexion : ${esc((c.derniere_connexion || "jamais").slice(0, 16))}">
      <i class="dot"></i><span><b>${esc(c.nom)}</b><small>${esc(c.identifiant)}${c.moi ? " · toi" : ""}</small>${tags ? `<em>${tags}</em>` : ""}</span></button>`;
  };
  const column = (head, members, empty) => `<div class="org-col">${head}
    ${members.length ? `<div class="org-kids">${members.map((k) => node(k, "kid")).join("")}</div>` : `<p class="hint org-empty">${empty}</p>`}</div>`;
  const cols = coachs.map((c) => column(node(c, "coach"), kids.get(c.identifiant), "Aucun élève pour l'instant."));
  if (alone.length) cols.push(column('<div class="node group"><span><b>Sans coach</b><small>coureurs qui n\\'ont pas encore choisi</small></span></div>', alone, ""));
  const students = list.filter((c) => c.role === "eleve").length;
  $("#org").innerHTML = `<div class="org-tree"><div class="org-root"><b>Foulée</b><small>${coachs.length} coach${coachs.length > 1 ? "s" : ""} · ${students} élève${students > 1 ? "s" : ""}${alone.length ? ` · ${alone.length} sans coach` : ""}</small></div>
    <div class="org-cols ${cols.length === 1 ? "single" : ""}">${cols.join("")}</div></div>`;
}
function showTab(name) {
  $$("[data-tab]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.tab === name)));
  $$("[data-pane]").forEach((p) => { p.hidden = p.dataset.pane !== name; });
  try { localStorage.setItem("foulee-admin-comptes", name); } catch (e) { /* navigation privée */ }
}
// Les commandes du serveur : IDENTIFIANT remplacé par le compte choisi
function paintCommandAccounts(list) {
  const select = $("#cmd-compte"); if (!select) return;
  const kept = select.value;
  select.innerHTML = '<option value="">IDENTIFIANT (choisis un compte)</option>' + list.map((c) => `<option value="${esc(c.identifiant)}">${esc(c.nom)} (${esc(c.identifiant)})</option>`).join("");
  select.value = kept; paintCommands();
}
function paintCommands() {
  const who = $("#cmd-compte")?.value || "IDENTIFIANT";
  $$("[data-cmd]").forEach((el) => { el.textContent = el.dataset.cmd.replaceAll("IDENTIFIANT", who); });
}
async function saveService(change, done) {
  try {
    const res = await call("PUT", "/api/en-ligne/admin/service", change);
    state.service = res.service; paintService(res.service); say(done || "Enregistré.", true);
  } catch (err) { say(err.message); paintService(state.service); }
}
document.addEventListener("change", (e) => {
  const el = e.target;
  if (el.dataset.part) {
    const parts = $$("[data-part]").filter((x) => x.checked).map((x) => x.dataset.part);
    saveService({ diffusion: parts }, "Enregistré : les nouveaux comptes recevront ces réglages du club.");
    return;
  }
  const key = el.dataset.svc;
  if (!key || el.dataset.manual) return;
  if (key === "maintenance" && el.checked && !confirm("Fermer Foulée en ligne à tous sauf toi ? La réception des données Garmin continue.")) { el.checked = false; return; }
  if (key === "cle_garmin" && !el.checked && !confirm("Retirer la clé API Garmin personnelle ? Les clés enregistrées sont effacées des espaces à leur prochaine visite.")) { el.checked = true; return; }
  const value = el.type === "checkbox" ? el.checked : el.tagName === "SELECT" ? (el.dataset.text ? el.value : Number(el.value)) : el.value;
  saveService({ [key]: value });
});
document.addEventListener("click", async (e) => {
  const b = e.target.closest("button"); if (!b) return;
  if (b.dataset.tab) { showTab(b.dataset.tab); return; }
  if (b.dataset.goto) {
    showTab("liste");
    const row = document.getElementById(`compte-${b.dataset.goto}`);
    if (row) { row.scrollIntoView({ block: "center", behavior: "smooth" }); row.classList.remove("flash"); void row.offsetWidth; row.classList.add("flash"); }
    return;
  }
  if (b.dataset.copyCmd !== undefined) {
    const text = b.closest(".cmd").querySelector("[data-cmd]").textContent;
    try { await navigator.clipboard.writeText(text); say("Commande copiée : colle-la dans ta session SSH.", true); }
    catch (err) { say("Copie impossible : sélectionne la commande à la main."); }
    return;
  }
  try {
    if (b.id === "an-publier") {
      await saveService({ annonce: { texte: $("#an-texte").value, lien: $("#an-lien").value, jusqu_au: $("#an-fin").value || null } },
        "Annonce publiée : elle s'affiche en haut de l'Accueil de chacun (qui peut la fermer).");
      return;
    } else if (b.id === "an-retirer") { await saveService({ annonce: null }, "Annonce retirée."); return; }
    else if (b.id === "mt-message") { await saveService({ message_maintenance: $("#mt-texte").value }, "Message enregistré."); return; }
    else if (b.id === "new-code") {
      const role = $("#kind").value;
      const res = await call("POST", "/api/en-ligne/admin/codes", { role, coach_id: role === "eleve" ? Number($("#coach").value) : null });
      say(`Code ${res.code} créé : valable ${state.service.codes_jours} jour(s), une seule fois. Lien d'inscription : ${res.lien}`, true);
    } else if (b.dataset.copy) { await navigator.clipboard.writeText(b.dataset.copy); say("Lien copié.", true); return; }
    else if (b.dataset.drop) { await call("DELETE", `/api/en-ligne/admin/codes/${b.dataset.drop}`); say("Code annulé.", true); }
    else if (b.dataset.validate) { const r = await call("PUT", `/api/en-ligne/admin/comptes/${b.dataset.validate}`, { valider: true }); say(r.ouvert ? "Compte validé et ouvert." : "Compte validé : il s'ouvrira avec l'accord de son parent.", true); }
    else if (b.dataset.active) { await call("PUT", `/api/en-ligne/admin/comptes/${b.dataset.active}`, { actif: b.dataset.value === "1" }); say("C'est fait.", true); }
    else if (b.dataset.tester) { await call("PUT", `/api/en-ligne/admin/comptes/${b.dataset.tester}`, { testeur: b.dataset.value === "1" }); say(b.dataset.value === "1" ? "En bêta : il voit les nouveautés en test (il peut changer d\\'avis dans ses Réglages)." : "En stable : il ne voit plus les nouveautés en test.", true); }
    else if (b.dataset.role) { if (!confirm("En faire un compte coach ? Il quitte son groupe.")) return; await call("PUT", `/api/en-ligne/admin/comptes/${b.dataset.role}`, { role: "coach" }); say("C'est un compte coach.", true); }
    else if (b.dataset.password) { if (!confirm("Lui donner un nouveau mot de passe ? Ses sessions se ferment.")) return; const r = await call("POST", `/api/en-ligne/admin/comptes/${b.dataset.password}/mot-de-passe`); say(`Nouveau mot de passe, à lui transmettre (il ne s'affichera plus) : ${r.mot_de_passe}`, true); }
    else if (b.dataset.delete) { if (!confirm(`Supprimer le compte de ${b.dataset.name} et tout ce qu'il contient ? C'est définitif.`)) return; await call("DELETE", `/api/en-ligne/admin/comptes/${b.dataset.delete}`); say("Compte supprimé.", true); }
    else return;
    await load();
  } catch (err) { say(err.message); }
});
$("#kind").addEventListener("change", () => { $("#coach-field").hidden = $("#kind").value !== "eleve"; });
$("#cmd-compte")?.addEventListener("change", paintCommands);
try { showTab(localStorage.getItem("foulee-admin-comptes") === "org" ? "org" : "liste"); } catch (e) { showTab("liste"); }
load().catch((err) => say(err.message));
// « Revenir en haut » : le même bouton rond que dans l'appli, dès qu'on a bien descendu
(() => {
  const up = document.createElement("button");
  up.type = "button"; up.className = "to-top"; up.hidden = true;
  up.title = "Revenir en haut de la page"; up.setAttribute("aria-label", "Revenir en haut de la page");
  up.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 19V5M6 11l6-6 6 6"/></svg>';
  up.addEventListener("click", () => window.scrollTo({ top: 0, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }));
  document.body.append(up);
  let ticking = false;
  window.addEventListener("scroll", () => {
    if (ticking) return; ticking = true;
    requestAnimationFrame(() => { ticking = false; up.hidden = window.scrollY < 700; });
  }, { passive: true });
})();
</script>"""

ADMIN_STYLE = """<style>
.stats { display: grid; grid-template-columns: repeat(auto-fill, minmax(190px, 1fr)); gap: 10px; }
.stat { background: var(--surface-2); border: 1px solid var(--hair); border-radius: 12px; padding: 12px 14px; display: grid; gap: 2px; }
.stat small { color: var(--muted); font-size: 13px; } .stat b { font-size: 20px; } .stat span { color: var(--ink-2); font-size: 13px; }
.grid2 { display: grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap: 18px; align-items: start; }
.grid2 > .card { margin-bottom: 0; }
.sw { display: flex; gap: 12px; align-items: flex-start; padding: 10px 0; border-top: 1px solid var(--hair); margin: 0; color: var(--ink); }
.sw:first-of-type { border-top: 0; }
.sw input[type=checkbox] { margin-top: 4px; width: 18px; height: 18px; accent-color: var(--good); flex: none; }
.sw b { display: block; font-weight: 600; } .sw span { color: var(--muted); font-size: 13.5px; }
.sw select { width: auto; margin: 0 0 0 auto; padding: 6px 10px; flex: none; }
.parts { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 0 18px; margin-top: 6px; }
textarea { width: 100%; margin-top: 6px; padding: 11px 12px; border-radius: 10px; border: 1px solid var(--hair);
  background: var(--surface-2); color: var(--ink); font: inherit; resize: vertical; min-height: 70px; }
input[type=date], input[type=url] { width: 100%; margin-top: 6px; padding: 10px 12px; border-radius: 10px; border: 1px solid var(--hair);
  background: var(--surface-2); color: var(--ink); font: inherit; color-scheme: dark; }
.inline { display: flex; gap: 8px; flex-wrap: wrap; align-items: center; }
.inline button { margin-top: 12px; }
h2 .hint { font-weight: 400; font-size: 13px; margin-left: 6px; }
.tabs-head { display: flex; align-items: center; justify-content: space-between; gap: 12px; flex-wrap: wrap; margin-bottom: 10px; }
.tabs-head h2 { margin: 0; }
.seg { display: inline-flex; border: 1px solid var(--hair); border-radius: 10px; overflow: hidden; }
.seg button { width: auto; margin: 0; border: 0; border-radius: 0; padding: 7px 14px; background: transparent; color: var(--ink-2); font-size: 14px; }
.seg button[aria-pressed="true"] { background: var(--surface-2); color: var(--ink); font-weight: 600; }
tr.flash td { animation: flash 1.6s ease-out; }
@keyframes flash { from { background: rgba(31, 174, 123, .22); } to { background: transparent; } }
/* organigramme */
.org { overflow-x: auto; padding: 4px 2px 12px; }
.org-tree { display: flex; flex-direction: column; align-items: center; min-width: max-content; margin: 0 auto; }
.org-root { position: relative; display: grid; justify-items: center; gap: 2px; padding: 10px 18px; border-radius: 12px;
  background: var(--red); color: #fff; }
.org-root small { color: rgba(255, 255, 255, .85); font-size: 12.5px; }
.org-root::after { content: ""; position: absolute; left: 50%; bottom: -22px; height: 22px; border-left: 2px solid var(--hair); }
.org-cols { display: flex; gap: 22px; align-items: flex-start; }
.org-col { position: relative; padding-top: 44px; min-width: 200px; max-width: 260px; }
.org-col::before { content: ""; position: absolute; top: 22px; left: -11px; right: -11px; border-top: 2px solid var(--hair); }
.org-col:first-child::before { left: 50%; } .org-col:last-child::before { right: 50%; }
.org-cols.single .org-col::before { display: none; }
.org-col::after { content: ""; position: absolute; top: 22px; left: 50%; height: 22px; border-left: 2px solid var(--hair); }
.org-cols.single .org-col::after { top: 0; height: 44px; }
.node { display: flex; gap: 9px; align-items: flex-start; justify-content: flex-start; width: 100%; margin: 0; padding: 9px 11px; text-align: left; border-radius: 11px;
  border: 1px solid var(--hair); background: var(--surface-2); color: var(--ink); font-size: 14px; cursor: pointer; }
.node:hover { border-color: #3a4743; }
.node span { display: grid; gap: 1px; min-width: 0; } .node b { font-weight: 600; overflow-wrap: anywhere; }
.node small { color: var(--muted); font-size: 12px; overflow-wrap: anywhere; } .node em { font-style: normal; display: flex; gap: 4px; flex-wrap: wrap; margin-top: 3px; }
.node .chip { font-size: 11px; padding: 0 6px; }
.node.coach { border-color: #3a4743; background: var(--surface); box-shadow: inset 3px 0 0 var(--good); }
.node.group { border-style: dashed; cursor: default; background: transparent; justify-content: center; text-align: center; }
.node .dot { width: 9px; height: 9px; border-radius: 50%; margin-top: 5px; flex: none; background: var(--good); }
.node.wait .dot { background: var(--warn); } .node.off .dot { background: var(--bad); } .node.off b { color: var(--muted); }
.org-kids { display: flex; flex-direction: column; gap: 8px; margin-left: 20px; padding: 8px 0 0 18px; }
.org-kids .node { position: relative; }
.org-kids .node::before { content: ""; position: absolute; left: -19px; top: -9px; height: calc(50% + 9px); width: 15px;
  border-left: 2px solid var(--hair); border-bottom: 2px solid var(--hair); border-bottom-left-radius: 7px; }
.org-kids .node:not(:last-child)::after { content: ""; position: absolute; left: -19px; top: 50%; bottom: -9px; border-left: 2px solid var(--hair); }
.org-empty { margin: 8px 0 0 20px; font-size: 13px; }
.org-legend { display: flex; gap: 14px; flex-wrap: wrap; color: var(--muted); font-size: 13px; margin-top: 6px; }
.org-legend i { display: inline-block; width: 9px; height: 9px; border-radius: 50%; margin-right: 5px; background: var(--good); }
.org-legend i.wait { background: var(--warn); } .org-legend i.off { background: var(--bad); }
@media (max-width: 700px) {  /* au téléphone : les coachs l'un sous l'autre, reliés à gauche */
  .org-tree { align-items: stretch; min-width: 0; }
  .org-root { justify-self: start; align-self: flex-start; justify-items: start; }
  .org-root::after { left: 13px; bottom: -14px; height: 14px; }
  .org-cols { flex-direction: column; gap: 14px; padding: 14px 0 0 18px; margin-left: 14px; }
  .org-col { padding-top: 0; max-width: none; min-width: 0; }
  .org-col::before, .org-col:first-child::before, .org-col:last-child::before, .org-cols.single .org-col::before {
    display: block; left: -19px; right: auto; top: -15px; height: 37px; width: 15px; border-top: 0;
    border-left: 2px solid var(--hair); border-bottom: 2px solid var(--hair); border-bottom-left-radius: 7px; }
  .org-col::after, .org-cols.single .org-col::after { left: -19px; top: 22px; bottom: -14px; height: auto; }
  .org-col:last-child::after { display: none; }
}
/* commandes du serveur */
.term { background: #0b0f0e; border: 1px solid var(--hair); border-radius: 12px; padding: 4px 0; margin-top: 10px;
  font-family: ui-monospace, "Cascadia Mono", Consolas, "SF Mono", monospace; }
.term details { border-top: 1px solid #1c2422; } .term details:first-child { border-top: 0; }
.term summary { cursor: pointer; padding: 10px 14px; color: var(--ink); font-family: inherit; font-weight: 600; font-size: 14px; }
.term summary span { color: var(--muted); font-weight: 400; margin-left: 8px; font-size: 12.5px; }
.cmd { display: grid; grid-template-columns: 1fr auto; gap: 2px 12px; padding: 8px 14px 10px; border-top: 1px dashed #1c2422; }
.cmd code { color: #7fe3b4; font-size: 13.5px; overflow-wrap: anywhere; } .cmd code::before { content: "$ "; color: var(--muted); }
.cmd button { width: auto; margin: 0; padding: 4px 10px; font-size: 12.5px; align-self: start; grid-row: span 2; }
.cmd p { margin: 0; color: var(--ink-2); font-family: system-ui, sans-serif; font-size: 13px; }
.cmd p b { color: var(--ink); font-weight: 600; }
.cmd-for { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; }
.cmd-for select { width: auto; margin: 0; }
.to-top { position: fixed; right: 22px; bottom: 22px; z-index: 40; display: grid; place-items: center; width: 44px; height: 44px;
  margin: 0; padding: 0; border-radius: 50%; border: 0; background: #e8efec; color: #111615; box-shadow: 0 6px 18px rgba(0, 0, 0, .35); cursor: pointer; }
.to-top svg { width: 20px; height: 20px; }
.to-top:hover { opacity: .9; }
.to-top[hidden] { display: none; }
@media (max-width: 640px) { .to-top { right: 14px; bottom: 14px; width: 40px; height: 40px; } }
</style>"""


def _switch(key: str, title: str, hint: str) -> str:
    return f"""<label class="sw"><input type="checkbox" data-svc="{key}"><div><b>{title}</b><span>{hint}</span></div></label>"""


def _select(key: str, title: str, hint: str, options: list[tuple[int | str, str]]) -> str:
    choices = "".join(f'<option value="{v}">{esc(label)}</option>' for v, label in options)
    text = ' data-text="1"' if any(isinstance(v, str) for v, _ in options) else ""
    return f"""<label class="sw"><div><b>{title}</b><span>{hint}</span></div><select data-svc="{key}"{text}>{choices}</select></label>"""


def _commands_card() -> str:
    """Les commandes usuelles du serveur, expliquées et à copier (relais/commandes.py). Rien ne s'exécute d'ici."""
    from .relais import commandes

    groups = "".join(f"""<details{' open' if i == 0 else ''}><summary>{esc(g['titre'])}<span>{esc(g['aide'])}</span></summary>
{''.join(f'<div class="cmd"><code data-cmd="{esc(c["commande"])}">{esc(c["commande"])}</code><button type="button" data-copy-cmd>Copier</button><p><b>{esc(c["titre"])}.</b>{(" " + esc(c["aide"])) if c["aide"] else ""}</p></div>' for c in g['commandes'])}</details>"""
                     for i, g in enumerate(commandes.groups()))
    return f"""<div class="card" id="carte-commandes"><h2>Commandes du serveur</h2>
<p class="hint">Les commandes usuelles de la VM du relais, à taper dans une session SSH (ou la console de la VM dans
Proxmox). La page ne les exécute pas : un terminal dans le navigateur donnerait la main sur le serveur à quiconque
volerait ta session. « Copier », puis colle dans ta session (clic droit, ou Ctrl+Maj+V).</p>
<div class="cmd-for"><label for="cmd-compte" class="hint" style="margin:0">Pour le compte :</label><select id="cmd-compte"></select></div>
<div class="term">{groups}</div></div>"""


# Les rubriques de l'administration, dans l'ordre de la colonne : (clé, titre, icône). Une seule rubrique à la fois,
# comme les Réglages de Foulée : la page reste lisible quand on y ajoute des réglages.
ADMIN_SECTIONS = (
    ("serveur", "Serveur", '<rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 7.5h.01M7 16.5h.01"/>'),
    ("inscriptions", "Inscriptions", '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M19 8v6M22 11h-6"/>'),
    ("club", "Club", '<path d="M4 22V4a1 1 0 0 1 1-1h12l-2 4 2 4H5"/>'),
    ("fonctions", "Fonctions", '<rect x="2" y="5" width="20" height="14" rx="7"/><circle cx="15" cy="12" r="3"/>'),
    ("beta", "Bêta et version", '<path d="M9 3h6M10 3v6L4.5 19a1.5 1.5 0 0 0 1.3 2h12.4a1.5 1.5 0 0 0 1.3-2L14 9V3"/><path d="M7 15h10"/>'),
    ("maintenance", "Maintenance", '<path d="M14.7 6.3a4 4 0 0 0-5.4 5.2L3 17.8V21h3.2l6.3-6.3a4 4 0 0 0 5.2-5.4l-2.6 2.6-2.4-.6-.6-2.4z"/>'),
    ("sauvegardes", "Sauvegardes", '<rect x="3" y="4" width="18" height="5" rx="1"/><path d="M5 9v10a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1V9M10 13h4"/>'),
    ("comptes", "Comptes", '<path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M23 21v-2a4 4 0 0 0-3-3.9M16 3.1a4 4 0 0 1 0 7.8"/>'),
    ("commandes", "Commandes", '<path d="M4 17l6-5-6-5M12 19h8"/>'),
)


def _icon(path: str) -> str:
    return (f'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
            f'stroke-linejoin="round" aria-hidden="true">{path}</svg>')


def _section(key: str, title: str, desc: str) -> str:
    """Ouvre une rubrique (fermée par </section>) ; le script n'en montre qu'une à la fois."""
    return (f'<section class="adm-sec" id="sec-{key}" data-sec="{key}" aria-labelledby="titre-{key}">'
            f'<header class="adm-head"><h1 id="titre-{key}">{esc(title)}</h1><p class="hint">{esc(desc)}</p></header>')


# Passe d'une rubrique à l'autre : l'adresse garde la rubrique (#/comptes), les anciens liens (#sauvegardes,
# #carte-comptes…) mènent à la rubrique qui contient la carte, et la page rouvre la dernière rubrique vue.
ADMIN_NAV_SCRIPT = """<script>
(() => {
  const secs = [...document.querySelectorAll(".adm-sec")];
  const items = [...document.querySelectorAll(".adm-rail .nav-item[data-go]")];
  const rail = document.querySelector(".adm-rail"), toggle = document.getElementById("adm-menu");
  const fromHash = () => {
    const h = decodeURIComponent(location.hash.replace(/^#\\/?/, ""));
    if (!h) return null;
    if (secs.some((s) => s.dataset.sec === h)) return h;
    const el = document.getElementById(h);
    return el?.closest(".adm-sec")?.dataset.sec || null;
  };
  const show = (key, push) => {
    if (!secs.some((s) => s.dataset.sec === key)) key = secs[0].dataset.sec;
    secs.forEach((s) => { s.hidden = s.dataset.sec !== key; });
    items.forEach((a) => { if (a.dataset.go === key) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current"); });
    const title = items.find((a) => a.dataset.go === key)?.textContent.trim();
    if (title) document.title = `${title} · Administration · Foulée`;
    if (push && location.hash !== `#/${key}`) history.pushState(null, "", `#/${key}`);
    try { localStorage.setItem("foulee-admin-rubrique", key); } catch (e) {}
    rail.classList.remove("open"); toggle?.setAttribute("aria-expanded", "false");
    window.scrollTo(0, 0);
  };
  let first = fromHash();
  if (!first) { try { first = localStorage.getItem("foulee-admin-rubrique"); } catch (e) {} }
  show(first, false);
  items.forEach((a) => a.addEventListener("click", (e) => { e.preventDefault(); show(a.dataset.go, true); }));
  window.addEventListener("popstate", () => show(fromHash(), false));
  window.addEventListener("hashchange", () => { const k = fromHash(); if (k) show(k, false); });
  toggle?.addEventListener("click", () => { const open = rail.classList.toggle("open"); toggle.setAttribute("aria-expanded", String(open)); });
  document.addEventListener("click", (e) => { if (rail.classList.contains("open") && !rail.contains(e.target) && !toggle.contains(e.target)) { rail.classList.remove("open"); toggle.setAttribute("aria-expanded", "false"); } });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && rail.classList.contains("open")) { rail.classList.remove("open"); toggle?.setAttribute("aria-expanded", "false"); } });
})();
</script>"""


# Le thème de Foulée (même adresse, même navigateur) : clair, sombre ou automatique (bouton ◐), et le style choisi
# dans Réglages → Apparence, dont static/js/apparence.js garde les jetons calculés dans le navigateur.
ADMIN_THEME_SCRIPT = """<script>
(() => {
  const root = document.documentElement;
  const paint = () => {
    let choice = null, cache = null;
    try { choice = localStorage.getItem("foulee-theme"); cache = JSON.parse(localStorage.getItem("foulee-apparence-jetons") || "null"); } catch (e) {}
    const dark = choice === "light" ? false : choice === "dark" ? true : matchMedia("(prefers-color-scheme: dark)").matches;
    root.dataset.theme = dark ? "dark" : "light";
    const set = cache && cache[dark ? "dark" : "light"];
    for (const k of ["--page", "--surface", "--surface-2", "--ink", "--ink-2", "--muted", "--hair", "--red"]) root.style.removeProperty(k);
    if (set) { for (const k in set) root.style.setProperty(k, set[k]); if (set["--gr-red"]) root.style.setProperty("--red", set["--gr-red"]); }
  };
  paint();
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", paint);
  addEventListener("storage", paint);
})();
</script>"""


def admin_shell(account: dict, body: str, *, script: str = "") -> HTMLResponse:
    """La page d'administration, bâtie comme l'appli : une colonne à gauche (rubriques, retour à Foulée) et une
    rubrique à la fois à droite."""
    nav = "".join(f'<a class="nav-item" href="#/{key}" data-go="{key}">{_icon(path)}<span>{esc(title)}</span></a>'
                  for key, title, path in ADMIN_SECTIONS)
    back = _icon('<path d="M19 12H5M11 6l-6 6 6 6"/>')
    text = f"""<!doctype html><html lang="fr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Administration · Foulée</title>
<meta name="theme-color" content="#101614"><link rel="icon" href="data:image/svg+xml,{quote(LOGO.format(s=32))}">
<style>{STYLE}</style>
<link rel="stylesheet" href="{statique.url("/static/css/admin-serveur.css")}">{ADMIN_THEME_SCRIPT}</head><body>
<div class="adm">
<header class="adm-top"><button type="button" class="adm-menu" id="adm-menu" aria-controls="adm-rail" aria-expanded="false"
aria-label="Les rubriques">{_icon('<path d="M4 7h16M4 12h16M4 17h16"/>')}</button>
<span class="adm-brand">{LOGO.format(s=28)}<span>Foulée</span></span><small>Administration</small></header>
<aside class="adm-rail" id="adm-rail">
<div class="adm-brand">{LOGO.format(s=34)}<span>Foulée</span></div>
<p class="adm-kicker">Administration</p>
<nav class="adm-nav" aria-label="Rubriques de l'administration">{nav}</nav>
<div class="adm-foot">
<a class="btn primary adm-back" href="/">{back}Retour à Foulée</a>
<p class="adm-who">Connecté en tant que <b>{esc(account['nom'])}</b><br><a href="/deconnexion">Déconnexion</a></p>
<p class="adm-ver">Foulée {esc(__version__)} · <a href="/notice.pdf" target="_blank">La notice</a></p>
</div></aside>
<main class="adm-main"><p id="msg" class="msg" hidden></p>
{body}
</main></div>{ADMIN_NAV_SCRIPT}{script}</body></html>"""
    response = HTMLResponse(text)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    return response


# Les nouveautés en test de la carte du même nom (relais/service.py, PREVIEWS) : (titre, explication)
PREVIEW_LABELS: dict[str, tuple[str, str]] = {}


def admin_page(account: dict) -> HTMLResponse:
    parts = "".join(f"""<label class="sw"><input type="checkbox" data-part="{key}" data-label="{esc(label)}"><div><b>{label}</b>
<span>{hint}</span></div></label>""" for key, label, hint in (
        ("partenaire", "L'application partenaire", "Club en ligne (ou l'appli du club), son nom, son adresse et son logo."),
        ("sites_externes", "Les sites externes", "La FFA, la ligue, un site de course… avec leur place dans la colonne."),
        ("club", "Le club", "Nom, adresse, contacts du club (« Mon club ») ; la licence de chacun ne bouge pas."),
        ("logos", "Les logos", "La logothèque : logos importés et choix du club, de l'application partenaire et des sites.")))
    levels = [("non", "Fermée"), ("testeurs", "Comptes en bêta seulement"), ("tous", "Ouverte à tous")]
    configured = os.environ.get("FOULEE_CANAL") if os.environ.get("FOULEE_CANAL") in service.CHANNELS else "stable"
    channels = [("", f"Selon le serveur ({'bêta' if configured == 'beta' else 'stable'})"), ("beta", "Bêta"),
                ("stable", "Stable")]
    previews = ("".join(_select(key, *PREVIEW_LABELS[key], levels) for key in service.PREVIEWS)
                or '<p class="hint"><b>Aucune nouveauté en test pour l’instant.</b></p>')
    sync_choices = [(30, "30 minutes"), (60, "1 heure"), (120, "2 heures"), (180, "3 heures"), (360, "6 heures"),
                    (720, "12 heures")]
    return admin_shell(account, f"""{ADMIN_STYLE}
{_section("serveur", "Serveur", "L'état du serveur, qui parle à qui, et la machine en direct.")}
<div class="card" id="serveur"><h2>État du serveur</h2><div class="stats" id="etat"></div>
<div class="sv-head"><h3>Le schéma</h3><span class="hint">Qui parle à qui : les membres, Cloudflare, la VM du relais et
ses voisins. Les pastilles sont relues en direct.</span></div>
<div class="sc-wrap" id="schema"></div>
<p class="sc-legend"><span><i class="ok"></i>en marche</span><span><i class="warn"></i>à surveiller</span>
<span><i class="bad"></i>en panne ou injoignable</span><span><i class="unknown"></i>pas d'information</span>
<span><i class="soon"></i>à venir</span><span>Pointillés estompés : la version installée, en fin de vie.</span></p>
<div class="sv-head"><h3><span class="live" aria-hidden="true"></span>Supervision de la VM</h3>
<span class="hint" id="sv-heure">lecture…</span><button type="button" class="small" id="sv-pause">Pause</button></div>
<div class="sv" id="supervision"></div></div>
</section>
{_section("inscriptions", "Inscriptions", "Les codes d'inscription, et qui peut s'inscrire.")}
<div class="card" id="carte-codes"><h2>Créer un code d'inscription</h2>
<div class="row"><label>Sorte de compte<select id="kind"><option value="eleve">Élève (rejoint le groupe d'un coach)</option>
<option value="solo">Coureur qui choisira son coach (à la première connexion)</option>
<option value="coach">Coach</option></select></label>
<label id="coach-field">Groupe du coach<select id="coach"></select></label>
<div><button class="primary" id="new-code" type="button">Créer le code</button></div></div>
<p class="hint">Un code sert une seule fois, pendant <span id="days">7</span> jour(s). La personne l'utilise sur la page
d'inscription (le lien copié l'y emmène, code rempli).</p>
<div class="scroll"><table><thead><tr><th>Code</th><th>Pour</th><th>Jusqu'au</th><th></th></tr></thead>
<tbody id="codes"></tbody></table></div></div>
<div class="card"><h2>Inscriptions</h2>
{_switch("inscriptions", "Inscriptions ouvertes", "Avec un code, sur la page d'inscription. Fermées : plus aucun nouveau compte, même avec un code.")}
{_switch("validation", "Valider chaque nouveau compte", "Le compte reste fermé jusqu'à ce que tu cliques « Valider » dans la liste des comptes (en plus de l'accord parental avant 15 ans).")}
{_switch("coachs_invitent", "Les coachs créent les codes de leurs élèves", "Sinon, seul l'administrateur crée les codes (ici).")}
{_select("codes_jours", "Durée d'un code", "Les codes déjà créés gardent leur date.", [(1, "1 jour"), (3, "3 jours"), (7, "7 jours"), (14, "14 jours"), (30, "30 jours")])}
</div>
</section>
{_section("club", "Club", "Les réglages du club pour tous, et l'annonce en haut de l'Accueil.")}
<div class="card" id="carte-club"><h2>Réglages du club pour tous</h2>
<p class="hint">Ce que tu as réglé dans ton propre Foulée en ligne (Réglages → Club et coach). Ce qui est coché ici
(et les sites et logos choisis dessous) arrive de lui-même dans chaque nouveau compte, ajouté à ce qu'il a ; pour les
comptes existants, choisis comment et à qui l'envoyer, puis diffuse.</p>
<div class="parts">{parts}</div>
<div id="club-detail"><p class="hint">Chargement…</p></div></div>
<div class="card" id="annonce"><h2>Annonce du club <span class="hint" id="an-etat"></span></h2>
<p class="hint">Un bandeau en haut de l'Accueil de chacun : une séance de club, une course, un changement d'horaire…
Chacun peut le fermer ; une nouvelle annonce réapparaît.</p>
<label>Texte (300 caractères au plus)<textarea id="an-texte" maxlength="300" placeholder="Samedi 9 h : séance de côtes au parc, départ du stade."></textarea></label>
<div class="row"><label>Lien (facultatif)<input type="url" id="an-lien" placeholder="https://…"></label>
<label>Jusqu'au (facultatif)<input type="date" id="an-fin"></label></div>
<div class="inline"><button class="primary" style="width:auto" id="an-publier" type="button">Publier l'annonce</button>
<button id="an-retirer" type="button" hidden>Retirer l'annonce</button></div></div>
</section>
{_section("fonctions", "Fonctions", "Ce que Foulée en ligne propose à chacun, et la synchro automatique.")}
<div class="grid2">
<div class="card"><h2>Fonctions proposées en ligne</h2>
{_switch("cle_garmin", "Clé API Garmin personnelle", "Pour importer tout son historique et compléter la synchro. Retirée : les clés enregistrées sont effacées des espaces.")}
{_switch("withings", "Withings", "Balance, tensiomètre, Sleep Analyzer : chacun relie son compte Withings.")}
{_switch("calendrier", "Calendrier d'entraînement", "Le calendrier Garmin Connect (ou un agenda) de chacun, relu à chaque synchro.")}
{_switch("claude", "Le connecteur Claude", "Claude (claude.ai, l'appli de bureau, le téléphone) lit les données Foulée de ceux qui l'autorisent, compte par compte. Retiré : plus aucune connexion de Claude ne passe.")}
<p class="hint">Une fonction retirée disparaît des Réglages et de la mise en route de tous ; les montres continuent
d'envoyer leurs données.</p></div>
<div class="card"><h2>Synchro automatique</h2>
{_switch("synchro_auto", "Synchro automatique des comptes", "Withings, calendrier et clé Garmin gardée, au rythme choisi par chacun. Les données des montres arrivent de toute façon (Garmin les envoie).")}
{_select("synchro_min", "Délai minimal pour tous", "Ménage le serveur : personne ne synchronise plus souvent, quel que soit son réglage.", sync_choices)}
</div>
</div>
</section>
{_section("beta", "Bêta et version", "La version du serveur, et les nouveautés en test.")}
<div class="card"><h2>Bêta</h2>
{_select("canal", "Version du serveur", "Pour tous les comptes.", channels)}
<p class="hint">Prise en compte à la mise à jour automatique (chaque nuit vers 4 h 45, après la sauvegarde), ou tout de suite avec
« Mettre à jour tout de suite » (section Commandes). Foulée ne revient jamais en arrière : de bêta à
stable, le serveur garde sa version jusqu'à la version stable suivante.</p>
<p class="hint">Chaque compte choisit s'il reçoit les nouveautés en test (Réglages → Application → Version bêta) : son
choix est dans la colonne « Version » de la liste des comptes, où tu peux le changer. Une nouveauté réservée aux
testeurs n'apparaît que pour eux et pour toi ; ouverte à tous quand tu l'as validée, elle rejoint les fonctions
proposées en ligne.</p>
{previews}
</div>
</section>
{_section("maintenance", "Maintenance", "Fermer Foulée en ligne le temps d'une intervention.")}
<div class="card"><h2>Maintenance <span class="hint" id="mt-etat"></span></h2>
{_switch("maintenance", "Fermer Foulée en ligne pour maintenance", "Seul l'administrateur entre ; les autres voient ton message. La réception des données Garmin continue.")}
<label>Message affiché<textarea id="mt-texte" data-svc="message_maintenance" data-manual="1" maxlength="300" placeholder="Foulée en ligne est en maintenance : reviens dans un moment."></textarea></label>
<div class="inline"><button id="mt-message" type="button">Enregistrer le message</button></div></div>
</section>
{_section("sauvegardes", "Sauvegardes", "Sauvegarder, télécharger, restaurer.")}
<div class="card" id="sauvegardes"><h2>Sauvegardes</h2>
<p class="hint">Une sauvegarde complète, ou une partie seulement : la base du relais (comptes, coachs, codes,
messages), les réglages du service, les espaces des membres (leurs données), les secrets. Elle se télécharge chez toi ;
la restauration remet tout ou partie d'une sauvegarde, après en avoir fait une de sécurité.</p>
<p class="hint"><b>Chaque nuit à 4 h 30</b>, une sauvegarde automatique : tout, sauf les secrets. Seule la dernière est
gardée ; celles que tu fais à la main ne sont jamais effacées.</p>
<div id="bk"><p class="hint">Chargement…</p></div></div>
</section>
{_section("comptes", "Comptes", "Coachs et élèves, en liste ou en organigramme.")}
<div class="card" id="carte-comptes"><div class="tabs-head"><h2>Comptes</h2>
<div class="seg" role="group" aria-label="Affichage des comptes"><button type="button" data-tab="liste" aria-pressed="true">Liste</button>
<button type="button" data-tab="org" aria-pressed="false">Organigramme</button></div></div>
<div class="scroll" data-pane="liste"><table><thead><tr><th>Nom</th><th>Rôle</th><th>État</th>
<th>Garmin</th><th>Version</th><th>Dernière connexion</th><th></th></tr></thead><tbody id="comptes"></tbody></table></div>
<div data-pane="org" hidden><div class="org" id="org"></div>
<p class="org-legend"><span><i></i>actif</span><span><i class="wait"></i>à valider ou accord parental attendu</span>
<span><i class="off"></i>bloqué</span><span>Un clic sur un compte l'ouvre dans la liste.</span></p></div></div>
</section>
{_section("commandes", "Commandes", "Les commandes usuelles du serveur, à copier dans une session SSH.")}
{_commands_card()}
</section>""",
                script=ADMIN_SCRIPT + f'<script type="module" src="{statique.url("/static/js/admin-serveur.js")}"></script>'
                f'<script type="module" src="{statique.url("/static/js/admin-club.js")}"></script>')


# ---------------------------------------------------------------------- app
def create_online_app() -> FastAPI:
    app = FastAPI(title="Foulée en ligne", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    throttle = Throttle()

    @app.get("/connexion", response_class=HTMLResponse)
    def login_form(request: Request, ajout: int = 0, suite: str = ""):
        nxt = next_page(suite)
        if account_of(request) and not ajout:
            return RedirectResponse(nxt or "/", status_code=303)
        return login_page(adding=bool(ajout) and account_of(request) is not None, suite=nxt)

    @app.get("/mot-de-passe-oublie", response_class=HTMLResponse)
    def forgot_form():
        if not courriel.ready():
            return page("Mot de passe oublié", """<div class="card"><h1>Mot de passe oublié</h1><p>L'administrateur
de Foulée remet ton mot de passe : préviens-le, ou ton coach.</p><a class="btn" href="/connexion">Connexion</a></div>""")
        return forgot_page()

    @app.post("/mot-de-passe-oublie", response_class=HTMLResponse)
    def forgot(request: Request, identifiant: str = Form("")):
        keys = (f"ip:{client_ip(request)}",)
        if throttle.blocked(*keys):
            return forgot_page("Trop d'essais : réessaie dans 15 minutes.", identifiant, 429)
        if not courriel.ready():
            return forgot_form()
        address = None
        with store.session() as conn:
            row = store.find(conn, identifiant)
            if row is not None and row["actif"]:
                mail = notifs.settings(conn, row["id"]).get("email") or {}
                if mail.get("verifiee_le") and mail.get("adresse"):
                    address = mail["adresse"]
            token, pin = store.reset_request(conn, row["id"] if address else None)
        if pin and address:
            try:
                courriel.send(address, f"Foulée : ton code {pin}",
                              f"Ton code pour changer le mot de passe de ton compte « {row['identifiant']} » : {pin}\n\n"
                              f"Il vaut {store.RESET_MINUTES} minutes.\n\nTu n'as rien demandé ? Ignore cet e-mail : "
                              "sans le code, ton mot de passe ne change pas.",
                              footer="E-mail envoyé par Foulée, à la suite d'une demande « Mot de passe oublié ».")
                log.info("Mot de passe oublié : code envoyé pour %s", row["identifiant"])
            except courriel.MailError as exc:
                log.warning("Mot de passe oublié : l'e-mail pour %s n'est pas parti (%s)", row["identifiant"], exc)
        return reset_page(token)

    @app.post("/mot-de-passe-oublie/changer", response_class=HTMLResponse)
    def forgot_change(request: Request, jeton: str = Form(""), code_email: str = Form(""),
                      mot_de_passe: str = Form(""), mot_de_passe2: str = Form("")):
        keys = (f"ip:{client_ip(request)}",)
        if throttle.blocked(*keys):
            return reset_page(jeton, "Trop d'essais : réessaie dans 15 minutes.", 429)
        if mot_de_passe != mot_de_passe2:
            return reset_page(jeton, "Les deux mots de passe ne sont pas identiques.", 400)
        with store.session() as conn:
            try:
                account = store.reset_confirm(conn, jeton, code_email, mot_de_passe)
            except store.RelayError as exc:
                if "Code incorrect" in str(exc):
                    throttle.failure(*keys)
                return reset_page(jeton, str(exc), 400)
            mail = (notifs.settings(conn, account["id"]).get("email") or {}).get("adresse")
        claude_en_ligne.disconnect(account["id"])  # un compte peut-être pris : Claude se reconnectera
        log.info("Mot de passe changé par e-mail pour %s", account["identifiant"])
        if mail:
            try:
                courriel.send(mail, "Foulée : ton mot de passe a changé",
                              f"Le mot de passe de ton compte « {account['identifiant']} » vient d'être changé, avec le "
                              "code envoyé à cette adresse. Toutes tes sessions ont été fermées.\n\nCe n'était pas "
                              "toi ? Préviens tout de suite l'administrateur de Foulée.")
            except courriel.MailError:
                pass
        return page("Mot de passe oublié", f"""<div class="card"><h1>C'est fait</h1><p class="msg ok">Ton mot de passe
est changé. Par sécurité, tu es déconnecté partout (y compris de Claude s'il était relié).</p>
<a class="btn" href="/connexion">Se connecter</a></div>""")

    @app.post("/connexion", response_class=HTMLResponse)
    def login(request: Request, identifiant: str = Form(""), mot_de_passe: str = Form(""), ajout: int = Form(0),
              suite: str = Form("")):
        ident = identifiant.strip().lower()[:64]
        keys = (f"ip:{client_ip(request)}", f"id:{ident}")
        adding = bool(ajout)
        nxt = next_page(suite)
        if throttle.blocked(*keys):
            return login_page("Trop d'essais : réessaie dans 15 minutes.", ident, 429, adding=adding, suite=nxt)
        with store.session() as conn:
            row = store.authenticate(conn, ident, mot_de_passe)
            if row is None:
                throttle.failure(*keys)
                return login_page("Identifiant ou mot de passe incorrect.", ident, 401, adding=adding, suite=nxt)
            if not row["actif"]:
                waiting = store.parent_pending(conn, row["id"])
                message = ("Ton compte attend l'accord de ton parent : il a reçu un e-mail avec un lien." if waiting
                           else "Ton compte attend la validation de l'administrateur du club." if row["a_valider"]
                           else "Ce compte est bloqué : vois avec ton coach ou le club.")
                return login_page(message, ident, 403, adding=adding, suite=nxt)
            if service_settings()["maintenance"] and not row["admin"]:
                return login_page(maintenance_text(), ident, 503, adding=adding, suite=nxt)
            throttle.success(*keys)
            token = store.open_session(conn, row["id"], "navigateur (en ligne)")
            account_id = row["id"]
        response = RedirectResponse(nxt or ("/#/vue/accueil" if adding else "/"), status_code=303)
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

    # L'Atelier : les séances que mes autres comptes ouverts dans ce navigateur ont cochées « partagée » (William
    # coach compose, William élève l'envoie sur sa montre). Rien d'un compte qui n'est pas ouvert ici.
    @app.get("/api/en-ligne/atelier/partagees")
    def shared_sessions(request: Request) -> dict:
        account = _need(request)
        return shared_atelier_sessions(account["id"], browser_accounts(others_of(request)))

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
        if not service_settings()["inscriptions"]:
            return closed_signup_page()
        return signup_page(code)

    def signup_mail(address: str, pin: str) -> None:
        courriel.send(address, f"Foulée : ton code {pin}",
                      f"Ton code de vérification : {pin}\n\nTape-le sur la page d'inscription de Foulée pour créer ton "
                      f"compte. Il vaut {store.SIGNUP_MINUTES} minutes.\n\nTu n'as rien demandé ? Ignore cet e-mail : "
                      "sans le code, aucun compte n'est créé.",
                      footer="E-mail envoyé par Foulée, à la suite d'une inscription avec cette adresse.")

    def signup_done(request: Request, conn, account: dict, address: str, parent_address: str | None, *,
                    verified: bool, retry):
        """Le compte vient d'être créé : l'adresse dans ses notifications, l'accord du parent s'il le faut, sinon la
        session. `retry(message, status)` : la page à remontrer si l'e-mail pour le parent ne part pas."""
        notifs.signup_email(conn, account["id"], address, verified=verified)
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
                return retry(f"L'e-mail pour ton parent n'est pas parti : {exc}", 502)
            log.info("Inscription en ligne de %s : accord parental demandé", account["identifiant"])
            also = " et que le club l'aura validé" if account.get("a_valider") else ""
            return page("Inscription", f"""<div class="card"><h1>Presque fini</h1><p class="msg ok">Ton compte
est créé. Un e-mail est parti chez ton parent : ton compte s'ouvrira dès qu'il aura donné son accord{also}.</p>
<p>Ensuite, connecte-toi avec ton identifiant « {esc(account['identifiant'])} ».</p>
<a class="btn" href="/connexion">Connexion</a></div>""")
        if account.get("a_valider"):
            log.info("Inscription en ligne de %s : validation de l'administrateur attendue", account["identifiant"])
            return page("Inscription", f"""<div class="card"><h1>Presque fini</h1><p class="msg ok">Ton compte
est créé. L'administrateur de Foulée valide chaque nouveau compte : il s'ouvrira dès que l'administrateur l'aura validé.</p>
<p>Ensuite, connecte-toi avec ton identifiant « {esc(account['identifiant'])} ».</p>
<a class="btn" href="/connexion">Connexion</a></div>""")
        token = store.open_session(conn, account["id"], "navigateur (en ligne)")
        conn.commit()  # le compte est enregistré avant d'ouvrir son espace (une autre connexion à la base)
        log.info("Inscription en ligne de %s", account["identifiant"])
        response = RedirectResponse("/#/reglages?section=en-ligne", status_code=303)
        open_in_browser(request, response, account["id"], token)
        return response

    @app.post("/inscription", response_class=HTMLResponse)
    def signup(request: Request, code: str = Form(""), nom: str = Form(""), identifiant: str = Form(""),
               email: str = Form(""), mot_de_passe: str = Form(""), mot_de_passe2: str = Form(""),
               moins15: str = Form(""), parent: str = Form(""), conditions: str = Form("")):
        values = {"nom": nom, "identifiant": identifiant, "email": email, "moins15": bool(moins15), "parent": parent}
        if not service_settings()["inscriptions"]:
            return closed_signup_page()
        keys = (f"ip:{client_ip(request)}",)
        if throttle.blocked(*keys):
            return signup_page(code, "Trop d'essais : réessaie dans 15 minutes.", values, 429)
        if not conditions:
            return signup_page(code, "Il faut accepter les conditions d'utilisation et la politique de confidentialité.",
                               values, 400)
        if mot_de_passe != mot_de_passe2:
            return signup_page(code, "Les deux mots de passe ne sont pas identiques.", values, 400)
        address = courriel.valid_address(email)
        if not address:
            return signup_page(code, "Indique ton adresse e-mail : un code y part pour la confirmer.", values, 400)
        parent_address = courriel.valid_address(parent) if moins15 else None
        if moins15 and not parent_address:
            return signup_page(code, "Indique l'e-mail d'un parent : il doit donner son accord.", values, 400)
        if moins15 and not courriel.ready():
            return signup_page(code, "Le serveur ne sait pas encore envoyer d'e-mails : l'inscription des moins de "
                                     f"{MINOR_AGE} ans attend. Préviens ton coach.", values, 503)
        if not courriel.ready():
            # relais sans service d'envoi : le compte se crée tout de suite, l'adresse se confirmera dans les réglages
            with store.session() as conn:
                try:
                    account = store.join(conn, code=code, ident=identifiant, name=nom, password=mot_de_passe)
                except store.RelayError as exc:
                    if "invitation" in str(exc):
                        throttle.failure(*keys)
                    return signup_page(code, str(exc), values, 400)
                return signup_done(request, conn, account, address, None, verified=False,
                                   retry=lambda message, status: signup_page(code, message, values, status))
        with store.session() as conn:
            try:
                token, pin = store.signup_hold(conn, code=code, ident=identifiant, name=nom, password=mot_de_passe,
                                               email=address, parent=parent_address)
            except store.RelayError as exc:
                if "invitation" in str(exc):
                    throttle.failure(*keys)
                return signup_page(code, str(exc), values, 400)
        try:
            signup_mail(address, pin)
        except courriel.MailError as exc:
            with store.session() as conn:
                conn.execute("DELETE FROM inscriptions_attente WHERE empreinte = ?", (store._fingerprint(token),))
            return signup_page(code, f"L'e-mail n'est pas parti à {address} : {exc}. Vérifie l'adresse.", values, 502)
        log.info("Inscription en ligne de %s : code envoyé pour confirmer l'adresse", identifiant.strip().lower())
        return verify_page(token, address, code)

    @app.post("/inscription/verifier", response_class=HTMLResponse)
    def signup_verify(request: Request, jeton: str = Form(""), code_email: str = Form("")):
        """Le code reçu : cinq essais par code, cinq codes par heure (store.signup_confirm, signup_resend)."""
        with store.session() as conn:
            pending = store.signup_pending(conn, jeton)
            if pending is None:
                return page("Inscription", """<div class="card"><h1>Inscription expirée</h1><p>Le code ne vaut que
30 minutes : recommence l'inscription, ce n'est pas long.</p><a class="btn" href="/inscription">Recommencer</a></div>""",
                            status=410)

            def retry(message: str, status: int) -> HTMLResponse:
                return verify_page(jeton, pending["email"], pending["code"], message, status)

            try:
                account, asked = store.signup_confirm(conn, jeton, code_email)
            except store.RelayError as exc:
                return retry(str(exc), 400)
            return signup_done(request, conn, account, asked["email"], asked["parent"], verified=True, retry=retry)

    @app.post("/inscription/renvoyer", response_class=HTMLResponse)
    def signup_resend(jeton: str = Form("")):
        with store.session() as conn:
            pending = store.signup_pending(conn, jeton)
            if pending is None:
                return page("Inscription", """<div class="card"><h1>Inscription expirée</h1><p>Recommence
l'inscription, ce n'est pas long.</p><a class="btn" href="/inscription">Recommencer</a></div>""", status=410)
            try:
                address, pin = store.signup_resend(conn, jeton)
            except store.RelayError as exc:
                return verify_page(jeton, pending["email"], pending["code"], str(exc), 429)
        try:
            signup_mail(address, pin)
        except courriel.MailError as exc:
            return verify_page(jeton, address, pending["code"], f"L'e-mail n'est pas parti : {exc}", 502)
        return verify_page(jeton, address, pending["code"], sent=True)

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

    # Mise en route : « As-tu un coach ? » — son coach, sa demande en attente, ou la liste des coachs (sans les
    # administrateurs) ; le coach accepte la demande dans « Mes élèves »
    @app.get("/api/en-ligne/coachs")
    def coach_choice(request: Request) -> dict:
        account = _need(request)
        with store.session() as conn:
            return store.coach_choice(conn, account["id"])

    @app.post("/api/en-ligne/coachs/demande")
    def ask_coach(request: Request, payload: dict = Body(...)) -> dict:  # noqa: B008
        from .relais import notifs

        account = _need(request)
        try:
            coach_id = int(payload.get("coach_id") or 0)
        except (TypeError, ValueError):
            coach_id = 0
        with store.session() as conn:
            try:
                target = store.ask_coach(conn, account["id"], coach_id)
            except store.RelayError as exc:
                raise HTTPException(400, str(exc)) from None
            conn.commit()
            try:  # le coach est prévenu (ntfy, e-mail) s'il l'a choisi dans ses notifications
                notifs.notify(conn, [target["id"]], "demande", "Foulée : une demande pour ton groupe",
                              f"{account['nom']} demande à rejoindre ton groupe : réponds dans « Mes élèves ».",
                              "Une demande pour rejoindre ton groupe")
            except Exception:  # la demande est faite, la notification n'est qu'un plus
                log.exception("Notification de la demande au coach %s", target["id"])
            log.info("Demande de %s pour rejoindre le coach %s", account["identifiant"], target["id"])
            return store.coach_choice(conn, account["id"])

    @app.delete("/api/en-ligne/coachs/demande")
    def cancel_coach_request(request: Request) -> dict:
        account = _need(request)
        with store.session() as conn:
            store.cancel_coach_request(conn, account["id"])
            return store.coach_choice(conn, account["id"])

    @app.put("/api/en-ligne/mise-en-route")
    def onboarding_seen(request: Request) -> dict:
        """La mise en route a été vue (terminée ou passée) : elle ne s'ouvre plus d'elle-même."""
        from . import db

        account = _need(request)
        with espaces.using(account["id"]), db.session() as conn:
            db.set_meta(conn, "mise_en_route", store.now())
        return {"ok": True}

    @app.put("/api/en-ligne/beta")
    def beta_choice(request: Request, payload: dict) -> dict:
        """Réglages → Application → Version bêta : le compte reçoit (ou non) les nouveautés en test. L'administrateur
        voit ce choix dans la liste des comptes, et peut le changer."""
        account = _need(request)
        if not isinstance(payload.get("beta"), bool):
            raise HTTPException(400, "Version bêta : oui ou non.")
        with store.session() as conn:
            store.set_tester(conn, account["id"], payload["beta"])
        log.info("%s %s la version bêta", account["identifiant"], "choisit" if payload["beta"] else "quitte")
        return {"beta": payload["beta"] or bool(account.get("admin"))}

    # ------------------------------------------------- administration
    @app.get("/api/en-ligne/admin/club")
    def admin_club_material(request: Request) -> dict:
        """Ce que l'administrateur peut diffuser (son application partenaire, ses sites, son club, ses logos), le choix
        gardé pour les nouveaux comptes, et les comptes à qui l'envoyer."""
        me_ = _admin(request)
        with store.session() as conn:
            rows = conn.execute("SELECT c.id, c.nom, c.identifiant, c.role, c.coach_id, k.nom AS coach FROM comptes c "
                                "LEFT JOIN comptes k ON k.id = c.coach_id WHERE c.id != ? AND c.actif = 1 "
                                "ORDER BY c.role, c.nom COLLATE NOCASE", (me_["id"],)).fetchall()
        settings = service_settings()
        return {**club_material(me_["id"]), "diffusion": settings["diffusion"],
                "diffusion_choix": settings.get("diffusion_choix") or {"sites": None, "logos": None},
                "comptes": [dict(r) for r in rows]}

    @app.post("/api/en-ligne/admin/club")
    def admin_club(request: Request, payload: dict | None = None) -> dict:
        """Diffuse (ou retire) les réglages du club : quoi (application partenaire, sites, club, logos — ou une seule
        partie, « partie »), lesquels (sites, logos, infos du club cochés), comment (fusionner ou écraser) et à qui
        (tous, ou les comptes choisis). Les cases « quoi » et les choix valent aussi pour les nouveaux comptes."""
        from . import db

        me_ = _admin(request)
        payload = payload or {}
        action = payload.get("action", "diffuser")
        mode = payload.get("mode", "fusion")
        if action not in ("diffuser", "retirer"):
            raise HTTPException(400, "Action : diffuser ou retirer.")
        if mode not in MODES:
            raise HTTPException(400, "Mode : fusionner ou écraser.")
        single = payload.get("partie")
        if single is not None and single not in service.SHARED:
            raise HTTPException(400, "Partie inconnue.")
        change = {}
        if "quoi" in payload and single is None:
            change["diffusion"] = payload["quoi"]
        if action == "diffuser" and any(k in payload for k in ("sites", "logos", "champs")):
            saved = service_settings().get("diffusion_choix") or {}
            change["diffusion_choix"] = {k: payload[k] if k in payload else saved.get(k) for k in ("sites", "logos", "champs")}
        if change:
            with store.session() as conn:
                try:
                    service.update(conn, change)
                except service.ServiceError as exc:
                    raise HTTPException(400, str(exc)) from None
        settings = service_settings()
        parts = [single] if single else settings["diffusion"]
        chosen = settings.get("diffusion_choix") or {}
        pick = {k: payload[k] if k in payload else chosen.get(k) for k in ("sites", "logos", "champs")}
        if not parts:
            raise HTTPException(400, "Coche d'abord ce que tu diffuses.")
        values = club_settings(me_["id"], parts)
        has_logos = "logos" in parts and any((espaces.folder(me_["id"]) / n).is_dir() for n in CLUB_FOLDERS)
        if not values and not has_logos:
            raise HTTPException(400, "Règle d'abord, dans ton propre Foulée en ligne, ce que tu veux diffuser "
                                     "(Réglages → Club et coach).")
        who = payload.get("comptes", "tous")
        with store.session() as conn:
            existing = [r["id"] for r in conn.execute("SELECT id FROM comptes WHERE id != ? AND actif = 1", (me_["id"],))]
        if who == "tous":
            ids = existing
        elif isinstance(who, list) and who and all(isinstance(i, int) for i in who):
            ids = [i for i in existing if i in set(who)]
            if len(ids) != len(set(who)):
                raise HTTPException(400, "Un des comptes choisis n'existe plus.")
        else:
            raise HTTPException(400, "Choisis à qui envoyer : tous les comptes, ou au moins un.")
        touched = 0
        for account_id in ids:
            with espaces.using(account_id), db.session() as conn:
                if action == "retirer":
                    touched += sum(retire_club(conn, account_id, me_["id"], part, **pick) for part in parts) > 0
                else:
                    touched += apply_club(conn, account_id, me_["id"], values, parts, mode=mode, **pick)
        log.info("Réglages du club : %s par %s (%s, %s) chez %d compte(s)", action, me_["identifiant"], ", ".join(parts),
                 mode, touched)
        return {"comptes": len(ids), "changes": touched, "reglages": parts, "mode": mode, "action": action}

    @app.put("/api/en-ligne/admin/service")
    def admin_service(request: Request, payload: dict) -> dict:
        """Les réglages du service pour tous (inscriptions, fonctions, synchro, annonce, maintenance…)."""
        me_ = _admin(request)
        with store.session() as conn:
            try:
                settings = service.update(conn, payload)
            except service.ServiceError as exc:
                raise HTTPException(400, str(exc)) from None
        if "canal" in payload:
            service.write_channel(store.db_path().parent, settings["canal"])
        log.info("Réglages du service changés par %s : %s", me_["identifiant"], ", ".join(sorted(payload)))
        return {"service": settings}

    def signup_link(request: Request, code: str) -> str:
        return f"{origin(request)}/inscription?code={code}"

    # ------------------------------------------------- supervision et sauvegardes (page d'administration)
    @app.get("/api/en-ligne/admin/supervision")
    def admin_supervision(request: Request) -> dict:
        from .relais import supervision

        _admin(request)
        return supervision.snapshot()

    def backups_state() -> dict:
        from .relais import sauvegarde

        with store.session() as conn:
            accounts = [{"id": r["id"], "nom": r["nom"], "identifiant": r["identifiant"]}
                        for r in conn.execute("SELECT id, nom, identifiant FROM comptes ORDER BY nom")]
        return {"sauvegardes": sauvegarde.listing(), "travail": sauvegarde.job(),
                "parties": [{"cle": k, "nom": v, "aide": sauvegarde.PART_HELP[k]} for k, v in sauvegarde.PARTS.items()],
                "comptes": accounts, "libre": shutil.disk_usage(sauvegarde.folder()).free,
                "dossier": str(sauvegarde.folder()), "suggestion": sauvegarde.new_secret_hint(),
                "mot_de_passe_min": sauvegarde.MIN_PASSPHRASE}

    def backup_call(action):
        from .relais import sauvegarde

        try:
            return action()
        except sauvegarde.BackupError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.get("/api/en-ligne/admin/sauvegardes")
    def backups(request: Request) -> dict:
        _admin(request)
        return backups_state()

    @app.post("/api/en-ligne/admin/sauvegardes")
    def backup_create(request: Request, payload: dict) -> dict:
        from .relais import sauvegarde

        me_ = _admin(request)
        backup_call(lambda: sauvegarde.start_backup(payload.get("parties"), payload.get("mot_de_passe") or None))
        log.info("Sauvegarde lancée par %s : %s", me_["identifiant"], ", ".join(payload.get("parties") or []))
        return backups_state()

    @app.get("/api/en-ligne/admin/sauvegardes/fichier/{name}")
    def backup_download(request: Request, name: str):
        from fastapi.responses import FileResponse

        from .relais import sauvegarde

        me_ = _admin(request)
        path = backup_call(lambda: sauvegarde.path_of(name))
        log.info("Sauvegarde %s téléchargée par %s", name, me_["identifiant"])
        return FileResponse(path, media_type="application/zip", filename=name,
                            headers={"Cache-Control": "no-store"})

    @app.delete("/api/en-ligne/admin/sauvegardes/fichier/{name}")
    def backup_delete(request: Request, name: str) -> dict:
        from .relais import sauvegarde

        me_ = _admin(request)
        backup_call(lambda: sauvegarde.delete(name))
        log.info("Sauvegarde %s supprimée par %s", name, me_["identifiant"])
        return backups_state()

    @app.post("/api/en-ligne/admin/sauvegardes/fichier/{name}/restaurer")
    def backup_restore(request: Request, name: str, payload: dict) -> dict:
        from .relais import sauvegarde

        me_ = _admin(request)
        if payload.get("confirmation") != "RESTAURER":
            raise HTTPException(400, "Tape RESTAURER pour confirmer : ce qui est restauré remplace l'état actuel.")
        accounts = payload.get("comptes")
        if accounts is not None and not (isinstance(accounts, list) and all(isinstance(a, int) for a in accounts)):
            raise HTTPException(400, "Comptes illisibles.")
        backup_call(lambda: sauvegarde.start_restore(name, payload.get("parties"), accounts=accounts,
                                                     passphrase=payload.get("mot_de_passe") or None))
        log.warning("Restauration de %s lancée par %s : %s", name, me_["identifiant"],
                    ", ".join(payload.get("parties") or []))
        return backups_state()

    @app.put("/api/en-ligne/admin/sauvegardes/envoi")
    async def backup_upload(request: Request, nom: str = "") -> dict:
        """Une archive envoyée depuis l'ordinateur de l'administrateur (corps brut ; 100 Mo au plus chez Cloudflare)."""
        import asyncio

        from .relais import sauvegarde

        me_ = _admin(request)
        body = await request.body()
        if len(body) > 2_000_000_000:
            raise HTTPException(413, "Archive trop grosse.")
        name = await asyncio.to_thread(lambda: backup_call(lambda: sauvegarde.receive([body], nom)))
        log.info("Sauvegarde %s envoyée par %s", name, me_["identifiant"])
        return {**backups_state(), "recue": name}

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
        return {"comptes": accounts, "codes": codes, "service": service_settings(), "etat": server_state(),
                "bornes": {"codes_jours": service.CODE_DAYS, "synchro_min": service.SYNC_FLOOR}}

    @app.post("/api/en-ligne/admin/codes")
    def admin_code(request: Request, payload: dict) -> dict:
        me_ = _admin(request)
        role = payload.get("role")
        with store.session() as conn:
            if role in ("coach", "solo"):  # code coach, ou code du club : le coureur choisira son coach
                owner = me_["id"]
            else:
                owner = int(payload.get("coach_id") or 0)
                coach = conn.execute("SELECT role FROM comptes WHERE id = ?", (owner,)).fetchone()
                if coach is None or coach["role"] != "coach":
                    raise HTTPException(400, "Choisis le coach dont l'élève rejoindra le groupe.")
            try:
                made = store.create_invitation(conn, owner, role if role in ("coach", "solo") else "eleve")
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
            if "testeur" in payload:
                store.set_tester(conn, row["id"], payload["testeur"] is True)
            if payload.get("role") == "coach" and row["role"] != "coach":
                conn.execute("UPDATE comptes SET role = 'coach', coach_id = NULL WHERE id = ?", (row["id"],))
            if payload.get("valider") is True:
                opened = store.validate(conn, row["id"])
                return {"ok": True, "ouvert": opened}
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

    # La notice (la même que sur le site) : ouverte à tous, même sans compte
    @app.get("/notice.pdf")
    def notice():
        from .vitrine import notice_response

        return notice_response()

    @app.get("/presentation.pdf")
    def presentation():
        from .vitrine import presentation_response

        return presentation_response()

    @app.get("/guide-eleve.pdf")
    def guide_student():
        from .vitrine import guide_response

        return guide_response("/guide-eleve.pdf")

    @app.get("/guide-coach.pdf")
    def guide_coach():
        from .vitrine import guide_response

        return guide_response("/guide-coach.pdf")

    # Maintenance : seul l'administrateur entre (la réception Garmin, sur relais., continue)
    @app.middleware("http")
    async def maintenance(request: Request, call_next):
        path = request.url.path
        if (not service_settings()["maintenance"] or path in ("/connexion", "/deconnexion")
                or path.startswith(("/static/", "/polices/"))
                or path in ("/manifest.webmanifest", "/sw.js", "/notice.pdf", "/presentation.pdf", "/guide-eleve.pdf",
                            "/guide-coach.pdf")):
            return await call_next(request)
        account = account_of(request)
        if account is not None and account.get("admin"):
            return await call_next(request)
        if path.startswith("/api/"):
            return JSONResponse({"detail": maintenance_text()}, status_code=503)
        return page("Maintenance", f"""<div class="card"><h1>Maintenance</h1><p>{esc(maintenance_text())}</p>
<p class="hint"><a href="/connexion">Connexion</a></p></div>""", status=503)

    # Le connecteur Claude (MCP et OAuth, la page « Autoriser », Réglages → Claude)
    from . import claude_en_ligne

    claude_en_ligne.install(app)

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


PARALLEL_SYNCS = 3      # assez pour qu'une synchro lente ne bloque pas les autres, sans charger la petite VM


class AutoSync(desktop.AutoSync):
    """La synchro automatique de la version en ligne, comme celle du PC : Withings, le calendrier et la clé Garmin
    gardée, au rythme choisi dans les Réglages de chaque compte. Sans la veille de l'appli du PC : la montre envoie
    ses séances d'elle-même."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._slots, self._busy_lock = threading.BoundedSemaphore(PARALLEL_SYNCS), threading.Lock()
        self._busy: set[str] = set()  # les comptes en cours de synchro

    def watch(self) -> list[str]:
        return []

    def tick(self) -> dict | None:
        """Les comptes dont la synchro est due, plusieurs à la fois (PARALLEL_SYNCS) : une synchro lente ne retarde plus
        les autres. Celle qui dure encore au tour suivant continue de son côté, son compte passe son tour."""
        if not service_settings()["synchro_auto"]:  # arrêtée par l'administrateur
            return None
        results: list[dict] = []
        threads = []
        for entry in self.profiles():
            with self._busy_lock:
                if self.stopped.is_set() or entry["id"] in self._busy:
                    continue
                self._busy.add(entry["id"])
            # des fils « daemon » : l'arrêt du serveur n'attend pas la fin d'une synchro
            thread = threading.Thread(target=self._one, args=(entry, results), name=f"synchro-{entry['id']}", daemon=True)
            threads.append(thread)
            thread.start()
        end = time.monotonic() + self.check_every
        for thread in threads:
            thread.join(max(0.0, end - time.monotonic()))
        return results[-1] if results else None

    def _one(self, entry: dict, results: list[dict]) -> None:
        try:  # un espace en défaut ne prive pas les autres de leur synchro
            with self._slots, config.using_profile(entry):
                state = None if self.stopped.is_set() else self._tick_current(None)
            if state is not None:
                results.append(state)
        except Exception:
            log.exception("Synchro automatique de %s impossible", entry["id"])
        finally:
            with self._busy_lock:
                self._busy.discard(entry["id"])


def install_sync_rules() -> None:
    """Les choix de l'administrateur s'appliquent à toutes les synchros du serveur : sources retirées (clé Garmin,
    Withings, calendrier) et délai minimal entre deux synchros d'un compte."""
    from . import sync

    sync.disabled_sources = lambda: service.disabled_sources(service_settings())
    sync.interval_floor = lambda: int(service_settings()["synchro_min"])


def start_server(app: FastAPI, host: str = "127.0.0.1", port: int = 8770) -> None:
    """Au lancement du serveur (pas dans les tests) : la synchro automatique, et les appels des espaces au relais par
    la machine elle-même."""
    global LOOPBACK
    from . import coach, reseau

    LOOPBACK = f"http://{'127.0.0.1' if host in ('0.0.0.0', '::', '') else host}:{port}"
    coach.transport = _loopback_transport(coach.transport)
    install_sync_rules()
    reseau.PUBLIC_ONLY = True  # calendriers et serveurs ntfy des membres : jamais une adresse interne
    app.state.synchro_auto.begin()
    from .relais import sauvegarde

    sauvegarde.start_ticker()  # chaque nuit à 4 h 30

