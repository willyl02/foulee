"""Foulée en ligne (app.<domaine>) : l'interface de Foulée, servie par le relais, pour chaque compte du relais.

Chaque requête vise l'espace du compte connecté (relais/espaces.py : sa base Foulée, remplie par ce que Garmin
pousse, relais/garmin_recus.py). L'interface est celle de la version installée (web.py, mode « en ligne ») : ce qui
touche à la machine, aux clés et aux autres comptes y reste fermé.

Ici, en plus : la connexion (cookie de session, mots de passe du relais), l'inscription avec un code (élève ou
coach), l'accord d'un parent pour les moins de 15 ans, la page d'administration, et la montre Garmin du compte
(relier, « Recevoir mes données Garmin », délier).

Autour : enligne_compte.py (le compte de la requête et son espace), enligne_pages.py (les pages vues sans être
connecté), enligne_club.py (les réglages du club diffusés), enligne_admin.py et enligne_admin_api.py (/admin),
enligne_admin_code.py (le code par e-mail pour y entrer).
"""

from __future__ import annotations

import json
import logging
import threading
import time
from datetime import datetime

from fastapi import Body, FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from . import (
    __version__,
    coach,
    config,
    db,
    desktop,
    enligne_accueil,
    enligne_admin_api,
    enligne_admin_code,
    enligne_depart,
    enligne_donnees,
    enligne_drive,
    enligne_push,
    enligne_recap,
    enligne_retours,
    saisie,
    vault,
    vitrine,
    web,
)
from .enligne_admin import admin_page
from .enligne_compte import (
    COOKIE,
    _cookie,
    _need,
    _set_others,
    _space_id,
    account_of,
    browser_accounts,
    open_in_browser,
    others_of,
    relay_url,
    shared_atelier_sessions,
    space_session,
)
from .enligne_pages import (
    MINOR_AGE,
    closed_signup_page,
    coros_confirm_page,
    coros_page,
    esc,
    forgot_mail,
    forgot_page,
    login_page,
    maintenance_text,
    next_page,
    origin,
    page,
    parent_page,
    recap_page,
    reset_page,
    service_settings,
    signup_page,
    verify_page,
)
from .relais import club, coros, courriel, departs, espaces, garmin, hotes, journal, notifs, service, store
from .relais.app import SignInRefused, Throttle, client_ip, sign_in

log = logging.getLogger("foulee.enligne")

# Les appels de l'espace au relais restent sur la machine (sans passer par Internet) une fois le serveur lancé, et par une
# entrée à part (_relay_door)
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


def _relay_door(relay) -> str | None:
    """Une entrée du relais réservée aux espaces, avec ses propres fils : son adresse, ou None si elle ne s'ouvre pas.

    Une page de coach occupe un fil pendant qu'elle interroge le relais. Par l'entrée de tout le monde, le relais avait
    besoin d'un fil du même lot (40) : avec 40 pages ouvertes d'un coup, chacune attendait l'autre, et Foulée se figeait.
    Un serveur dans un autre fil a sa propre boucle, donc son propre lot."""
    import socket

    import uvicorn

    try:
        door = socket.create_server(("127.0.0.1", 0), backlog=256)  # cette machine seulement, un port libre
    except OSError:
        log.exception("Entrée du relais réservée aux espaces")
        return None
    inner = uvicorn.Server(uvicorn.Config(relay, log_level="warning", proxy_headers=False, lifespan="off"))
    threading.Thread(target=inner.run, kwargs={"sockets": [door]}, name="relais-espaces", daemon=True).start()
    end = time.monotonic() + 15
    while not inner.started and time.monotonic() < end:
        time.sleep(0.02)
    if not inner.started:
        log.error("L'entrée du relais réservée aux espaces ne s'ouvre pas : les espaces passent par celle de tout le monde")
        inner.should_exit = True
        return None
    return f"http://127.0.0.1:{door.getsockname()[1]}"


def create_online_app() -> FastAPI:
    app = FastAPI(title="Foulée en ligne", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    saisie.answer_plainly(app)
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
        asked, address = {}, None
        with store.session() as conn:
            for row in store.candidates(conn, identifiant):
                mail = notifs.settings(conn, row["id"]).get("email") or {}
                if (row["actif"] or departs.pending(conn, row["id"])) and mail.get("verifiee_le") and mail.get("adresse"):
                    asked[row["id"]], address = row, mail["adresse"]
            token, pins = store.reset_request(conn, list(asked))
        if pins:
            who = ", ".join(asked[n]["identifiant"] for n in pins)
            try:
                courriel.send(address, *forgot_mail([(asked[n], pin) for n, pin in pins.items()]),
                              footer="E-mail envoyé par Foulée, à la suite d'une demande « Mot de passe oublié ».")
                log.info("Mot de passe oublié : code envoyé pour %s", who)
            except courriel.MailError as exc:
                log.warning("Mot de passe oublié : l'e-mail pour %s n'est pas parti (%s)", who, exc)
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
        return page("Mot de passe oublié", f"""<div class="card"><h1>C'est fait</h1><p class="msg ok">Le mot de
passe de ton compte « {esc(account['identifiant'])} » est changé. Par sécurité, tu es déconnecté partout (y compris de
Claude s'il était relié).</p>
<a class="btn" href="/connexion">Se connecter</a></div>""")

    @app.post("/connexion", response_class=HTMLResponse)
    def login(request: Request, identifiant: str = Form(""), mot_de_passe: str = Form(""), ajout: int = Form(0),
              suite: str = Form("")):
        ident, adding, nxt = identifiant.strip()[:254], bool(ajout), next_page(suite)
        with store.session() as conn:
            try:
                row = sign_in(conn, throttle, client_ip(request), ident, mot_de_passe)
            except SignInRefused as exc:
                return login_page(str(exc), ident, exc.status, adding=adding, suite=nxt)
            leaving = not row["actif"] and departs.pending(conn, row["id"])
            if not row["actif"] and not leaving:
                waiting = store.parent_pending(conn, row["id"])
                message = ("Ton compte attend l'accord de ton parent : il a reçu un e-mail avec un lien." if waiting
                           else "Ton compte attend la validation de l'administrateur du club." if row["a_valider"]
                           else "Ce compte est bloqué : vois avec ton coach ou le club.")
                return login_page(message, ident, 403, adding=adding, suite=nxt)
            if service_settings()["maintenance"] and not row["admin"]:
                return login_page(maintenance_text(), ident, 503, adding=adding, suite=nxt)
            token = None if leaving else store.open_session(conn, row["id"], "navigateur (en ligne)")
            account_id = row["id"]
        if leaving:                                  # supprimé il y a moins de sept jours : le garder ?
            return enligne_depart.shut_page(row) or login_page("Ce compte a été supprimé.", ident, 403, adding=adding, suite=nxt)
        response = RedirectResponse(nxt or ("/#/vue/accueil" if adding else "/"), status_code=303)
        open_in_browser(request, response, account_id, token)
        log.info("Connexion en ligne de %s", row["identifiant"])     # jamais l'adresse e-mail dans le journal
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
    def signup_form(request: Request, code: str = ""):
        """Avec un code dans le lien, la page dit tout de suite qui invite, ou que le code ne marche plus."""
        if not service_settings()["inscriptions"]:
            return closed_signup_page()
        if not store.clean_code(code):
            return signup_page(code)
        key = f"code:{client_ip(request)}"
        if throttle.blocked(key):
            return signup_page(code, "Trop d'essais : réessaie dans 15 minutes.", status=429)
        with store.session() as conn:
            try:
                return signup_page(code, invitation=store.invitation_kind(conn, code))
            except store.RelayError as exc:
                throttle.failure(key)
                return signup_page("", str(exc), status=400)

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
        response = RedirectResponse("/#/mise-en-route", status_code=303)
        open_in_browser(request, response, account["id"], token)
        return response

    @app.post("/inscription", response_class=HTMLResponse)
    def signup(request: Request, code: str = Form(""), nom: str = Form(""), identifiant: str = Form(""),
               email: str = Form(""), mot_de_passe: str = Form(""), mot_de_passe2: str = Form(""),
               moins15: str = Form(""), parent: str = Form(""), conditions: str = Form("")):
        values = {"nom": nom, "identifiant": identifiant, "email": email, "moins15": bool(moins15), "parent": parent,
                  "conditions": bool(conditions)}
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
            return signup_page(code, "", values, 400, age=True)
        if moins15 and not courriel.ready():
            return signup_page(code, "Le serveur ne sait pas encore envoyer d'e-mails : l'inscription des moins de "
                                     f"{MINOR_AGE} ans attend. Préviens ton coach.", values, 503)

        def refused(conn, exc: store.RelayError) -> HTMLResponse:
            """La page remontrée avec le motif ; un identifiant pris est remplacé par un libre, à garder ou à changer."""
            message = str(exc)
            if "invitation" in message:
                throttle.failure(*keys)
            if isinstance(exc, store.IdentTaken) and (free := store.free_ident(conn, nom)):
                values["identifiant"] = free
                message = f"L'identifiant « {identifiant.strip().lower()} » est déjà pris. « {free} » est libre : garde-le, ou change-le."
            return signup_page(code, message, values, 400)

        with store.session() as conn:       # laissé vide : celui que la page propose
            identifiant = identifiant.strip() or store.free_ident(conn, nom)
        if not courriel.ready():
            # relais sans service d'envoi : le compte se crée tout de suite, l'adresse se confirmera dans les réglages
            with store.session() as conn:
                try:
                    account = store.join(conn, code=code, ident=identifiant, name=nom, password=mot_de_passe)
                except store.RelayError as exc:
                    return refused(conn, exc)
                return signup_done(request, conn, account, address, None, verified=False,
                                   retry=lambda message, status: signup_page(code, message, values, status))
        with store.session() as conn:
            try:
                token, pin = store.signup_hold(conn, code=code, ident=identifiant, name=nom, password=mot_de_passe,
                                               email=address, parent=parent_address)
            except store.RelayError as exc:
                return refused(conn, exc)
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
                return page("Inscription", """<div class="card"><h1>Inscription terminée, ou expirée</h1><p>Ton compte vient
d'être créé ? Connecte-toi. Sinon, le code ne vaut que 30 minutes : recommence l'inscription, ce n'est pas long.</p>
<a class="btn" href="/connexion">Connexion</a><p class="hint"><a href="/inscription">Recommencer l'inscription</a></p></div>""",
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

    # Le lien en bas du récap du dimanche. L'ouvrir n'arrête rien : l'antivirus d'une boîte mail ouvre les liens tout seul.
    # La page envoie la demande elle-même ; le « Se désabonner » de la boîte mail l'envoie sans passer par elle.
    @app.get("/recap/arret", response_class=HTMLResponse)
    def recap_stop_page(c: str = ""):
        return recap_page(c)

    @app.post("/recap/arret", response_class=HTMLResponse)
    def recap_stop(c: str = ""):
        return recap_page(c, done=enligne_recap.stop(c))

    # Le retour de COROS. Une adresse d'accord peut avoir été préparée par quelqu'un d'autre et envoyée à un membre : en
    # acceptant, il relierait sa montre au compte de l'autre. Si ce navigateur n'a pas ouvert le compte qui l'a demandée (c'est aussi le
    # cas de l'appli installée sur un iPhone, qui ne partage rien avec Safari), la page dit lequel et attend un oui.
    def coros_back(request: Request, state: str, code: str, error: str, sure: bool):
        here = [entry["id"] for entry in browser_accounts([request.cookies.get(COOKIE), *others_of(request)])]
        with store.session() as conn:
            waiting = coros.waiting_for(conn, state)
            if waiting and code and not error and not sure and waiting["id"] not in here:
                return coros_confirm_page(waiting["nom"], state, code)
            try:
                result = coros.complete(conn, state, code, error)
            except garmin.GarminError as exc:
                result = {"ok": False, "titre": "Liaison avec COROS impossible", "texte": str(exc)}
        if waiting is None:                              # expiré : plus rien ne dit d'où il venait, sinon l'accueil
            return coros_page(result, "/" if here else None)
        where = waiting["retour"] if here[:1] == [waiting["id"]] else None     # le compte ouvert ici est bien celui qui l'a demandé
        if where and result["ok"]:
            return RedirectResponse(hotes.linked(where, "coros"), status_code=303)
        return coros_page(result, f"/{where}" if where else None)

    @app.get(coros.CALLBACK_PATH, response_class=HTMLResponse)
    def coros_return(request: Request, state: str = "", code: str = "", error: str = ""):
        return coros_back(request, state, code, error, sure=False)

    @app.post(coros.CALLBACK_PATH, response_class=HTMLResponse)
    def coros_confirmed(request: Request, state: str = Form(""), code: str = Form("")):
        return coros_back(request, state, code, "", sure=True)

    @app.get("/admin", response_class=HTMLResponse)
    def admin(request: Request):
        account = enligne_admin_code.visitor(request)
        if not isinstance(account, dict):
            return account
        if enligne_admin_code.device(request, account["id"]) is None:
            return enligne_admin_code.ask(request, account)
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

    def my_garmin(account_id: int) -> dict:
        """Sa montre Garmin, ce qu'elle a laissé dans son espace, et s'il garde une clé API, qui lit chez Garmin sans elle."""
        with store.session() as conn:
            row = conn.execute("SELECT * FROM comptes WHERE id = ?", (account_id,)).fetchone()
            watch = garmin.status(conn, row)
        with espaces.using(account_id):
            key = espaces.exists(account_id) and vault.has_key()
        return {**watch, "reste": espaces.left_by(account_id, "garmin"), "cle": key}

    def leave_garmin(request: Request, action, *, erase: bool, key: bool) -> dict:
        """Délier sa montre, ou retirer son accord : ce qui est arrivé reste, sauf ce qu'il demande d'effacer en même temps."""
        account = _need(request)

        def run():
            with store.session() as conn:
                action(conn, account["id"])
            if key and espaces.exists(account["id"]):
                with espaces.using(account["id"]):
                    vault.delete_key()
            if erase:
                _tell_coach(account["id"])
            return my_garmin(account["id"])
        return relay_call(run)

    def _tell_coach(account_id: int) -> None:
        """L'extrait de son coach est parti avec le reste : il se refait tout de suite, avec ce qu'il a encore."""
        if espaces.exists(account_id):
            with espaces.using(account_id), db.session() as space:
                coach.exchange_quietly(space)

    @app.get("/api/en-ligne/moi")
    def me(request: Request) -> dict:
        account = _need(request)
        with store.session() as conn:
            row = conn.execute("SELECT * FROM comptes WHERE id = ?", (account["id"],)).fetchone()
            said = {"compte": store.account_dict(row, conn), "coros": coros.status(conn, row)}
        return {**said, "garmin": my_garmin(account["id"])}

    @app.post("/api/en-ligne/garmin/relier")
    def garmin_link(request: Request, payload: dict | None = Body(None)) -> dict:  # noqa: B008
        account = _need(request)

        def action():
            with store.session() as conn:
                return {"adresse": garmin.authorize_url(conn, account["id"], back=hotes.place((payload or {}).get("retour")))}
        return relay_call(action)

    @app.put("/api/en-ligne/garmin/donnees")
    def garmin_consent(request: Request, payload: dict) -> dict:
        """« Recevoir mes données Garmin ». En le retirant, ``effacer`` et ``cle`` comme pour délier."""
        accepted = payload.get("accepte") is True
        erase, key = (not accepted and payload.get(name) is True for name in ("effacer", "cle"))
        return leave_garmin(request, lambda conn, ident: garmin.set_data_consent(conn, ident, accepted, erase=erase), erase=erase, key=key)

    @app.delete("/api/en-ligne/garmin")
    def garmin_unlink(request: Request, effacer: int = 0, cle: int = 0) -> dict:
        """Délier. ``effacer`` : ce que la montre a laissé quitte aussi Foulée (possible après coup) ; ``cle`` : sa clé API aussi."""
        return leave_garmin(request, lambda conn, ident: garmin.unlink(conn, ident, erase=bool(effacer)), erase=bool(effacer), key=bool(cle))

    # La montre COROS (l'administrateur peut retirer cette fonction : service.FEATURE_PATHS ferme alors ces adresses)
    def coros_action(request: Request, action) -> dict:
        account = _need(request)
        if not service.enabled(service_settings(), coros.FEATURE):
            raise HTTPException(404, "Introuvable.")

        def run():
            with store.session() as conn:
                extra = action(conn, account["id"]) or {}
                row = conn.execute("SELECT * FROM comptes WHERE id = ?", (account["id"],)).fetchone()
                said = {**coros.status(conn, row), **extra}
            return {**said, "reste": espaces.left_by(account["id"], "coros")}
        return relay_call(run)

    @app.get("/api/en-ligne/coros")
    def coros_status(request: Request) -> dict:
        def action(conn, account_id):
            from .coros import sync as coros_sync

            if not espaces.exists(account_id):
                return {}
            with espaces.using(account_id), db.session(readonly=True) as space:
                return coros_sync.told(space)
        return coros_action(request, action)

    @app.post("/api/en-ligne/coros/relier")
    def coros_link(request: Request, payload: dict | None = Body(None)) -> dict:  # noqa: B008
        back, past = hotes.place((payload or {}).get("retour")), (payload or {}).get("historique") is True
        return coros_action(request, lambda conn, account_id: {"adresse": coros.authorize_url(conn, account_id, back=back, past=past)})

    @app.put("/api/en-ligne/coros")
    def coros_options(request: Request, payload: dict = Body(...)) -> dict:  # noqa: B008
        def flag(name: str) -> bool | None:
            return payload[name] if isinstance(payload.get(name), bool) else None
        return coros_action(request, lambda conn, account_id: coros.set_options(
            conn, account_id, main=flag("principale"), coach_allowed=flag("coach_peut_envoyer")))

    @app.delete("/api/en-ligne/coros")
    def coros_unlink(request: Request, effacer: int = 0) -> dict:
        """Délier. ``effacer`` : ses données COROS quittent aussi Foulée (possible après coup, montre déjà déliée)."""
        after = coros_action(request, lambda conn, account_id: coros.unlink(conn, account_id, erase=bool(effacer)))
        if effacer:
            _tell_coach(_need(request)["id"])
        return after

    # Mise en route : « As-tu un coach ? » — son coach, sa demande en attente, ou la liste des coachs (sans les
    # administrateurs) ; le coach accepte la demande dans « Mes élèves »
    @app.get("/api/en-ligne/coachs")
    def coach_choice(request: Request) -> dict:
        account = _need(request)
        with store.session() as conn:
            return store.coach_choice(conn, account["id"])

    @app.post("/api/en-ligne/coachs/demande")
    def ask_coach(request: Request, payload: dict = Body(...)) -> dict:  # noqa: B008
        account = _need(request)
        try:
            coach_id = int(payload.get("coach_id") or 0)
        except (TypeError, ValueError):
            coach_id = 0
        sharing = payload.get("partage")
        with store.session() as conn:
            try:
                store.cancel_coach_request(conn, account["id"])  # une demande à la fois
                target = store.ask_coach(conn, account["id"], coach_id)
            except store.RelayError as exc:
                raise HTTPException(400, str(exc)) from None
            # Ce qu'il partagera, choisi en même temps : gardé ici, rien ne part avant que le coach ait accepté
            accord = club.set_accord(conn, account["id"], sharing) if isinstance(sharing, dict) else None
            conn.commit()
            try:  # le coach est prévenu (ntfy, e-mail) s'il l'a choisi dans ses notifications
                notifs.notify(conn, [target["id"]], "demande", "Foulée : une demande pour ton groupe",
                              f"{account['nom']} demande à rejoindre ton groupe : réponds dans « Mes élèves ».",
                              "Une demande pour rejoindre ton groupe")
            except Exception:  # la demande est faite, la notification n'est qu'un plus
                log.exception("Notification de la demande au coach %s", target["id"])
            log.info("Demande de %s pour rejoindre le coach %s", account["identifiant"], target["id"])
            result = store.coach_choice(conn, account["id"])
        with espaces.using(account["id"]), db.session() as space:
            if accord is None:
                db.delete_meta(space, coach.META_ACCORD)
            else:
                db.set_meta(space, coach.META_ACCORD, json.dumps(accord))
        return result

    @app.post("/api/en-ligne/coachs/relance")
    def remind_coach(request: Request) -> dict:
        """« Relancer » : le coach reçoit la demande une deuxième fois (une fois par jour au plus)."""
        account = _need(request)
        with store.session() as conn:
            try:
                target = store.remind_coach(conn, account["id"])
            except store.RelayError as exc:
                raise HTTPException(400, str(exc)) from None
            notifs.notify(conn, [target["id"]], "demande", "Foulée : une demande attend ta réponse",
                          f"{account['nom']} attend toujours ta réponse pour rejoindre ton groupe : « Mes élèves ».",
                          "Une demande pour rejoindre ton groupe")
            return store.coach_choice(conn, account["id"])

    @app.put("/api/en-ligne/coachs/reponse")
    def coach_answer_seen(request: Request) -> dict:
        """La réponse du coach est lue : elle quitte l'accueil."""
        account = _need(request)
        with store.session() as conn:
            store.seen_answer(conn, account["id"])
            return store.coach_choice(conn, account["id"])

    @app.put("/api/en-ligne/a-completer")
    def hide_reminder(request: Request, payload: dict = Body(...)) -> dict:  # noqa: B008
        """« Ça ne me concerne pas » : un rappel de moins sur l'accueil (« remettre » : il a changé d'avis)."""
        account = _need(request)
        with espaces.using(account["id"]), db.session() as conn:
            try:
                if payload.get("remettre"):
                    enligne_accueil.unhide(conn, str(payload["remettre"]))
                else:
                    enligne_accueil.hide(conn, str(payload.get("masquer") or ""))
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from None
            with store.session() as relay:
                row = relay.execute("SELECT * FROM comptes WHERE id = ?", (account["id"],)).fetchone()
                return {"a_completer": enligne_accueil.todo(relay, row, conn, service_settings())}

    @app.get("/api/en-ligne/qr/{code}.svg")
    def signup_qr(request: Request, code: str) -> Response:
        """Le QR code du lien d'inscription, à montrer ou à imprimer."""
        import io

        import segno

        _need(request)
        code = store.clean_code(code)
        if not code:
            raise HTTPException(404, "Code inconnu.")
        out = io.BytesIO()
        segno.make(f"{origin(request)}/inscription?code={code}", error="m").save(out, kind="svg", scale=8, border=3,
                                                                                 light="#ffffff", xmldecl=False)
        return Response(out.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})

    @app.delete("/api/en-ligne/coachs/demande")
    def cancel_coach_request(request: Request) -> dict:
        account = _need(request)
        with store.session() as conn:
            store.cancel_coach_request(conn, account["id"])
            return store.coach_choice(conn, account["id"])

    @app.put("/api/en-ligne/mise-en-route")
    def onboarding_seen(request: Request, payload: dict | None = Body(None)) -> dict:  # noqa: B008
        """Avec une étape ou une réponse : où il en est, pour reprendre là s'il ferme la page. Sans rien : la mise en route a été
        vue (terminée ou passée), elle ne s'ouvre plus d'elle-même."""
        account = _need(request)
        step = str((payload or {}).get("etape") or "")[:20]
        with espaces.using(account["id"]), db.session() as conn:
            answered = enligne_accueil.answer(conn, payload or {})
            if step:
                db.set_meta(conn, "mise_en_route_etape", step)
            elif not answered:
                db.set_meta(conn, "mise_en_route", store.now())
                db.delete_meta(conn, "mise_en_route_etape")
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

    enligne_admin_api.install(app)
    enligne_admin_code.install(app)
    enligne_drive.install(app)
    enligne_donnees.install(app)
    enligne_depart.install(app, throttle)
    enligne_retours.install(app)
    enligne_push.install(app)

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
        return vitrine.notice_response()

    @app.get("/presentation.pdf")
    def presentation():
        return vitrine.presentation_response()

    vitrine.serve_guides(app)

    # Maintenance : seul l'administrateur entre (la réception Garmin, sur relais., continue)
    @app.middleware("http")
    async def maintenance(request: Request, call_next):
        path = request.url.path
        if (not service_settings()["maintenance"] or path in ("/connexion", "/deconnexion", "/recap/arret")
                or path.startswith(("/static/", "/polices/"))
                or path in ("/manifest.webmanifest", "/sw.js", "/notice.pdf", "/presentation.pdf", *vitrine.GUIDES)):
            return await call_next(request)
        account = account_of(request)
        if account is not None and account.get("admin"):
            return await call_next(request)
        if path.startswith("/api/"):
            return JSONResponse({"detail": maintenance_text(), "maintenance": True}, status_code=503)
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

    def first_coros_sync(account_id: int) -> None:
        """Sa montre COROS vient d'être reliée : ses données arrivent tout de suite, sans attendre la prochaine synchro."""
        entry = espaces.profile(account_id)
        with config.using_profile(entry):
            jobs.get(entry["id"]).start(sources=["coros"])
    coros.on_linked = first_coros_sync
    journal.install()
    app.middleware("http")(journal.watch)   # la dernière posée, donc la première à voir passer : les pannes des autres aussi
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
    gardée, au rythme choisi dans les Réglages de chaque compte. La montre Garmin envoie ses séances d'elle-même : la
    veille ne sert qu'aux montres COROS."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self._slots, self._busy_lock = threading.BoundedSemaphore(PARALLEL_SYNCS), threading.Lock()
        self._busy: set[str] = set()  # les comptes en cours de synchro

    def watch(self) -> list[str]:
        from . import sync

        last_attempt = self.last_attempt.get(self._profile_key())
        if last_attempt and self.clock() - last_attempt < desktop.RETRY_AFTER_FAILURE:
            return []
        return sync.watch_coros(self.clock())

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


def start_server(app: FastAPI, host: str = "127.0.0.1", port: int = 8770, relay=None) -> None:
    """Au lancement du serveur (pas dans les tests) : la synchro automatique, et les appels des espaces au relais par
    la machine elle-même (``relay`` : l'appli du relais, qui s'ouvre aussi par une entrée à part)."""
    global LOOPBACK
    from . import coach, reseau

    LOOPBACK = (_relay_door(relay) if relay else None) or \
        f"http://{'127.0.0.1' if host in ('0.0.0.0', '::', '') else host}:{port}"
    coach.transport = _loopback_transport(coach.transport)
    install_sync_rules()
    reseau.PUBLIC_ONLY = True  # calendriers et serveurs ntfy des membres : jamais une adresse interne
    app.state.synchro_auto.begin()
    from .relais import sauvegarde, supervision

    journal.note("systeme", f"Foulée {__version__} démarre")
    sauvegarde.start_ticker()  # chaque nuit à 4 h 30
    supervision.start_sampler()  # le processeur, la mémoire et le réseau des dernières 24 heures
    enligne_recap.start_ticker()  # le dimanche soir
    enligne_retours.start_ticker()  # les captures des messages réglés depuis un mois
    departs.start_ticker()  # les comptes supprimés depuis sept jours
    threading.Thread(target=_routes_loop, name="parcours-prets", daemon=True).start()
    threading.Thread(target=_reread_once, name="seances-du-mois", daemon=True).start()


def _with_routes() -> list[int]:
    """Les comptes qui ont la page « Parcours » : tous, sauf si l'administrateur l'a retirée."""
    if not service.enabled(service_settings(), "parcours"):
        return []
    with store.session() as conn:
        accounts = [row["id"] for row in conn.execute("SELECT id FROM comptes WHERE actif = 1 ORDER BY id")]
    return [ident for ident in accounts if espaces.exists(ident)]


def prepare_routes(now: datetime | None = None) -> int:
    """« Parcours déjà prêts » : le soir, trois boucles pour la séance du lendemain de chaque membre qui a une zone. Un
    compte après l'autre, et jamais plus d'une recherche à la fois : ceux qui cherchent en ce moment passent avant."""
    from .parcours import moteur, prets, recherches

    day, engine = prets.day_to_prepare(now or datetime.now()), moteur.actuel()
    if day is None or engine is None or not engine.repond():
        return 0
    done = 0
    for ident in _with_routes():
        try:                                         # un espace en défaut ne prive pas les autres de leurs parcours
            with recherches.a_son_tour(), espaces.using(ident), db.session() as conn:
                done += prets.preparer(conn, engine, day)
        except Exception:
            log.exception("Parcours de la veille impossibles pour le compte %s", ident)
    return done


def find_runs() -> int:
    """« Couru le… » : cherche les parcours gardés dans les sorties où personne n'a encore regardé (un parcours tout juste gardé,
    un historique importé). Les nouvelles sorties, elles, se regardent en arrivant. Rend le nombre de comptes servis."""
    from .parcours import passages

    done = 0
    for ident in _with_routes():
        try:
            with espaces.using(ident):
                for turn in range(100):              # par petits bouts : l'espace ne reste jamais longtemps verrouillé
                    with db.session() as conn:
                        if not passages.reste(conn):
                            break
                        passages.update(conn, budget_s=2)
                    done += turn == 0
        except Exception:
            log.exception("Passages introuvables pour le compte %s", ident)
    return done


def reread_sessions(pause: float = 1.0) -> int:
    """Après une mise à jour : les séances du mois, relues comme la nouvelle version sait le faire. La synchro le ferait aussi, mais
    seulement chez qui a donné sa clé Garmin, et des heures plus tard. Un fichier à la fois, avec une pause : l'interface passe
    avant. Rend le nombre de comptes servis."""
    from . import sync
    from .garmin import seances
    from .garmin.client import GarminError

    with store.session() as conn:
        accounts = [row["id"] for row in conn.execute("SELECT id FROM comptes WHERE actif = 1 ORDER BY id")]
    done = 0
    for ident in accounts:
        if not espaces.exists(ident):
            continue
        try:                                         # un espace en défaut ne prive pas les autres de leurs séances
            with espaces.using(ident):
                with db.session() as conn:
                    todo = seances.unread(conn)
                for act in todo:
                    with db.session() as conn:
                        seances.read_file(conn, act)
                    time.sleep(pause)
                with db.session() as conn:           # Garmin n'est appelé que si l'administrateur laisse la synchro automatique
                    ready = service_settings()["synchro_auto"] and sync.key_ready(conn)
                fetched = seances.complete(limit=3 * seances.ORIGINALS) if ready else 0
            done += bool(todo or fetched)
        except GarminError as exc:                   # la clé ou Garmin ne répond pas : la prochaine synchro reprendra
            log.info("Fichiers complets non repris pour le compte %s : %s", ident, exc)
        except Exception:
            log.exception("Séances du mois non relues pour le compte %s", ident)
    if done:
        log.info("Séances du mois relues pour %s compte(s)", done)
    return done


def _reread_once(start: int = 45) -> None:
    time.sleep(start)
    try:
        reread_sessions()
    except Exception:
        log.exception("Séances du mois")


def _routes_loop(every: int = 600, start: int = 20) -> None:
    time.sleep(start)                                # le serveur s'ouvre d'abord : ce rattrapage attend bien un peu
    while True:
        try:
            find_runs()
        except Exception:
            log.exception("Passages sur les parcours")
        time.sleep(every)
        try:
            prepare_routes()
        except Exception:
            log.exception("Parcours de la veille")

