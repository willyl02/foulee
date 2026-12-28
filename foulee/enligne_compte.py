"""Le compte de la requête en ligne : sa session, les autres comptes ouverts dans le navigateur, son espace relié au
relais, et ce que l'interface reçoit à la place des réglages de la machine."""

from __future__ import annotations

import json
import logging

from fastapi import HTTPException, Request

from .enligne_club import apply_club, club_source
from .enligne_pages import service_settings, site_url
from .relais import coros, espaces, garmin, montres, presence, service, store

log = logging.getLogger("foulee.enligne")

COOKIE = "foulee_compte"
OTHERS = "foulee_autres"  # les autres comptes ouverts dans ce navigateur (leurs jetons), pour passer de l'un à l'autre
COOKIE_DAYS = 180
MAX_BROWSER = 8           # comptes ouverts dans un même navigateur, au plus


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
    presence.saw(account, request.headers.get("x-foulee-geste"), request.url.path)  # la mise à jour attend qu'on ait fini
    account["profil"] = espaces.profile(account["id"])
    account["session"] = found[1]         # son empreinte : ce qui ne vaut que pour ce navigateur (enligne_push.py)
    account["autres"] = others_of(request)
    account["ferme"] = lambda method, path: service.closed_path(service_settings(), path, account)
    account["boot"] = lambda conn: boot(account, conn)
    account["prepare"] = lambda conn: prepare(account, conn)
    account["pastilles"] = lambda items: pills(account, items)
    return account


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
    """La montre dont on voit les données : « Garmin Forerunner 970 » (mention que Garmin exige), « COROS PACE 3 », ou les deux
    pendant qu'on change de l'une à l'autre."""
    from . import db, enligne_accueil
    from .coros import sync as coros_sync

    def seen(query: str) -> set[str]:
        return {r["source"] for r in conn.execute(query)} & {"garmin", "coros"}   # une balance Withings n'est pas une montre

    recent = seen("SELECT DISTINCT source FROM activities WHERE date >= date('now', '-60 day') "
                  "UNION SELECT DISTINCT source FROM daily WHERE date >= date('now', '-60 day')")
    if not recent:                                   # rien depuis deux mois : ses vues montrent encore ce qu'il a couru avant
        recent = seen("SELECT DISTINCT source FROM activities")
    if not recent:                                   # aucune donnée : la marque qu'il a dit avoir, rien s'il n'a ni l'une ni l'autre
        return {"coros": "COROS", "autre": ""}.get(enligne_accueil.answers(conn).get("montre"), "Garmin")
    if "coros" not in recent:
        return _garmin_device(conn)
    mine = db.get_meta(conn, coros_sync.DEVICE_KEY) or "COROS"
    return f"{_garmin_device(conn)}, {mine}" if "garmin" in recent else mine


def _garmin_device(conn) -> str:
    row = conn.execute("SELECT extra FROM activities WHERE source = 'garmin' AND extra LIKE '%appareil%' "
                       "AND extra NOT LIKE '%\"appareil\": \"unknown\"%' "
                       "ORDER BY start_local DESC LIMIT 1").fetchone()
    try:
        name = json.loads(row["extra"]).get("appareil") if row else None
    except ValueError:
        name = None
    if not name or str(name).lower() == "unknown":  # une séance modifiée dans Garmin Connect
        return "Garmin"
    return name if str(name).lower().startswith("garmin") else f"Garmin {name}"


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
                coach.follow_account(conn, info)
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


def boot(account: dict, conn) -> dict:
    """Ce que /api/bootstrap remplace en ligne : rien de la machine, ni des autres comptes."""
    from . import db, enligne_accueil, enligne_push, enligne_retours

    with store.session() as relay:
        row = relay.execute("SELECT * FROM comptes WHERE id = ?", (account["id"],)).fetchone()
        watch = garmin.status(relay, row) if row else {}
        other = coros.status(relay, row) if row else {}
        brand = montres.brand(relay, account["id"]) if row else None
        settings = service_settings()
        choice = store.coach_choice(relay, account["id"]) if row else {}
        coach_state = {"demande": choice.get("demande"), "reponse": choice.get("reponse")}
        reminders = enligne_accueil.todo(relay, row, conn, settings) if row else []
        feedback = enligne_retours.news(relay, row) if row else {}
        here = enligne_push.here(relay, account)
    return {
        "machine": "en_ligne", "acces": "en_ligne", "installation": "en_ligne", "application": False,
        "dossier_donnees": "", "maj": False, "claude_possible": False, "utilisateurs": browser_cards(account),
        "utilisateur": {"id": account["profil"]["id"], "principal": False, "code": False, "claude": False},
        "strava": {"connecte": False, "appli": False, "refus": None, "seances": 0},  # Strava : version installée
        "en_ligne": {"compte": {k: account.get(k) for k in ("identifiant", "nom", "role", "admin")},
                     "garmin": watch, "coros": other, "montre": brand, "appareil": device(conn), "site": site_url("").rstrip("/"),
                     "mise_en_route": db.get_meta(conn, "mise_en_route"),
                     "mise_en_route_etape": db.get_meta(conn, "mise_en_route_etape"),  # où il s'était arrêté
                     "reponses": enligne_accueil.answers(conn),                        # sa montre, son historique ailleurs
                     "coach": coach_state, "a_completer": reminders,
                     "sans_montre": enligne_accueil.without_watch(conn, watch),
                     "retours": feedback,             # « Un bug, une idée ? » : les pastilles
                     "push": here,                    # « M'avertir sur ce téléphone » : ce navigateur l'est-il ?
                     # choisis par l'administrateur pour tous (relais/service.py)
                     "fonctions": features(settings, account),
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
        brand = montres.brand(relay, account["id"]) if row else None
        sent = relay.execute("SELECT MAX(recu_le) FROM garmin_recus WHERE compte_id = ?", (account["id"],)).fetchone()[0]
    from . import db, enligne_accueil

    out = [item for item in items if item.get("cle") != "strava"]
    if brand is None and not watch.get("relie") and not any(c.get("cle") == "coros" for c in out):
        with db.session(readonly=True) as conn:
            expected = enligne_accueil.answers(conn).get("montre")
        if expected == "coros":                      # sa montre, qu'il n'a pas encore reliée ; pas une Garmin qu'il n'a pas
            missing = {"cle": "coros", "nom": "COROS", "reglages": "coros", "etat": "ko", "bloque": True, "derniere": None, "derniere_reussie": None,
                       "erreur": None, "alertes": 0, "texte": "Montre pas encore reliée : relie-la dans Réglages → Connexions."}
            return [missing, *[item for item in out if item.get("cle") != "garmin" or not item.get("bloque")]]
    garmin_item = next((item for item in out if item.get("cle") == "garmin"), None)
    if brand == "coros" and not watch.get("relie"):   # une montre COROS, pas de Garmin : rien à lui réclamer de ce côté
        return [item for item in out if item is not garmin_item or not item.get("bloque")]
    if garmin_item is None:
        garmin_item = {"cle": "garmin", "nom": "Garmin", "derniere": None, "derniere_reussie": None, "erreur": None,
                       "alertes": 0}
        out.insert(0, garmin_item)
    keyed = garmin_item.get("etat") == "ok" or (garmin_item.get("etat") == "attente" and not garmin_item.get("bloque"))
    garmin_item.update(reglages="montre", relisible=keyed)  # sans clé, « Synchroniser » n'aurait rien à relire
    if watch.get("relie") and watch.get("donnees"):
        # « pousse » : c'est Garmin qui envoie ; sa dernière synchro est donc son dernier envoi (gardé sept jours)
        garmin_item.update(etat="ok", bloque=False, erreur=None, pousse=True,
                           derniere_reussie=max(filter(None, (sent, garmin_item["derniere_reussie"])), default=None),
                           texte="Montre reliée : Garmin envoie tes données à chaque synchro de ta montre."
                                 + (" Clé personnelle enregistrée : synchro manuelle complète possible." if keyed else ""))
    elif watch.get("relie"):
        garmin_item.update(etat="attente", bloque=True,
                           texte="Montre reliée : autorise la réception de tes données (Réglages → Connexions).")
    elif not keyed:
        with db.session(readonly=True) as conn:
            before = conn.execute("SELECT 1 FROM activities WHERE source = 'garmin' LIMIT 1").fetchone()
        garmin_item.update(etat="ko", bloque=True,
                           texte="Montre non reliée : tes séances d'avant sont toujours là, les nouvelles n'arrivent plus. Relie-la dans "
                                 "Réglages → Connexions." if before else "Montre pas encore reliée : relie-la dans Réglages → Connexions.")
    return out


def _need(request: Request) -> dict:
    account = account_of(request)
    if account is None:
        raise HTTPException(401, "Connexion requise.")
    if request.method not in ("GET", "HEAD") and request.headers.get("x-foulee") != "1":
        raise HTTPException(403, "En-tête X-Foulee manquant.")
    return account


def _admin(request: Request) -> dict:
    """L'administrateur, sur un appareil qui a donné le code reçu par e-mail (enligne_admin_code.py)."""
    from . import enligne_admin_code

    account = _need(request)
    if not account.get("admin"):
        raise HTTPException(403, "Réservé à l'administrateur.")
    if enligne_admin_code.device(request, account["id"]) is None:
        raise HTTPException(403, "L'administration te redemande un code : recharge la page.", headers={"X-Foulee-Code": "1"})
    return account


def _cookie(response, token: str) -> None:
    response.set_cookie(COOKIE, token, max_age=COOKIE_DAYS * 86400, httponly=True, secure=True, samesite="lax", path="/")


# Les nouveautés en test de la carte du même nom (relais/service.py, PREVIEWS) : (titre, explication)
PREVIEW_LABELS: dict[str, tuple[str, str]] = {
    "coros": ("Montres COROS", "Relier une montre COROS comme une Garmin : séances, sommeil et VFC, calendrier d'entraînement, "
                               "envoi des séances et des parcours. Fermée, la synchro COROS de ceux qui l'ont reliée s'arrête."),
}


def features(settings: dict, account: dict) -> dict[str, bool]:
    """Les fonctions proposées à ce compte. Sans le moteur des parcours, un membre ne voit pas une page morte ;
    l'administrateur si, avec la commande qui l'installe."""
    from .parcours import moteur

    out = {name: service.enabled(settings, name) for name in service.FEATURES}
    out["parcours"] = out["parcours"] and bool(account.get("admin") or moteur.actuel())
    return out
