"""Les services reliés à Foulée : Withings, Strava et le calendrier d'entraînement."""

from __future__ import annotations

import secrets
import sqlite3
import threading
import time
from urllib.parse import urlsplit

from fastapi import Body, HTTPException, Request
from fastapi.responses import RedirectResponse

from .. import calendrier, coach, config, db, utilisateurs, views
from .. import sync as sync_module
from ..strava import cache as strava_cache
from ..strava import client as strava_client
from ..strava import vue as strava_vue
from ..strava.client import StravaError
from ..withings import client as withings_client
from ..withings import vue as withings_vue
from ..withings.client import WithingsError
from .commun import BUSY_DB, PENDING_LIFETIME, UNKNOWN_PROFILE, Contexte, require_principal


def install(ctx: Contexte) -> None:
    app, online, jobs, lookup_profile, require_local = (
        ctx.app, ctx.online, ctx.jobs, ctx.lookup_profile, ctx.require_local)

    # ---------------------------------------------------------------- Withings
    # Connexion en trois temps : appli Withings (ClientID, Secret), autorisation chez Withings, retour par la
    # page relais. Les demandes d'autorisation en cours (nonce → profil) vivent le temps d'un quart d'heure.
    withings_pending: dict[str, dict] = {}
    withings_notes: dict[str, dict] = {}  # profil → résultat de la dernière connexion, affiché une fois
    withings_lock = threading.Lock()

    def withings_note(profile_id: str, statut: str, message: str) -> None:
        with withings_lock:
            withings_notes[profile_id] = {"statut": statut, "message": message, "le": time.time()}

    def withings_info(request: Request) -> dict:
        with db.session(readonly=True) as conn:
            info = withings_vue.status(conn)
        with withings_lock:
            note = withings_notes.pop((request.state.profil or {}).get("id"), None) or \
                withings_notes.pop(UNKNOWN_PROFILE, None)
        if note and time.time() - note["le"] < PENDING_LIFETIME:
            info["note"] = note
        info["local"] = bool(request.state.local)
        info["synchro"] = jobs.get().snapshot()
        return info

    @app.get("/api/withings")
    def withings_status(request: Request) -> dict:
        return withings_info(request)

    @app.get("/api/withings/resume")
    def withings_summary() -> dict:
        with db.session(readonly=True) as conn:
            data = withings_vue.summary(conn)
        data["sources"] = [{"cle": "withings", "nom": "Withings", "appareils": []}]
        return data

    @app.put("/api/withings/appli")
    def withings_app(request: Request, payload: dict = Body(...)) -> dict:
        # Le Secret ne transite que par la machine elle-même ou par Tailscale (chiffré)
        require_local(request)
        if config.is_demo():
            raise HTTPException(400, "Inutile en mode démo : les données sont fictives.")
        try:
            client_id = withings_client.clean_credential(payload.get("client_id"), "ClientID")
            secret = withings_client.clean_credential(payload.get("client_secret"), "Secret")
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        if client_id == secret:
            raise HTTPException(400, "Le ClientID et le Secret sont identiques : recopie chacun depuis son propre "
                                     "champ du tableau de bord de Withings.")
        where = withings_client.set_app(client_id, secret)
        with db.session() as conn:
            db.set_meta(conn, "withings_appli_le", db.now_iso())
            conn.commit()
        return {**withings_info(request), "emplacement": where}

    @app.post("/api/withings/connexion")
    def withings_connect(request: Request, payload: dict = Body(default={})) -> dict:
        """Prépare l'autorisation chez Withings : renvoie l'adresse de sa page « Autoriser »."""
        require_local(request)
        if config.is_demo():
            raise HTTPException(400, "Inutile en mode démo : les données sont fictives.")
        app_data = withings_client.load()
        if not (app_data.get("client_id") and app_data.get("client_secret")):
            raise HTTPException(400, "Enregistre d'abord le ClientID et le Secret de ton appli Withings (étape 2).")
        origin = str(payload.get("origine") or "").rstrip("/")
        problem = withings_client.origin_problem(origin, request.headers.get("host"))
        if online is not None and problem and urlsplit(origin).netloc.lower() == str(request.headers.get("host")).lower():
            problem = None  # en ligne : l'appli elle-même (la page relais la connaît, relais/app.py)
        if problem:
            raise HTTPException(400, f"Connexion impossible depuis cette adresse : {problem}.")
        nonce = secrets.token_urlsafe(18)
        now = time.time()
        with withings_lock:
            for key in [k for k, v in withings_pending.items() if now - v["le"] > PENDING_LIFETIME]:
                del withings_pending[key]
            withings_pending[nonce] = {"profil": request.state.profil["id"], "le": now}
        state = withings_client.make_state(nonce, origin)
        return {"url": withings_client.authorize_url(app_data["client_id"], state), "relais": withings_client.relay_url()}

    @app.get("/withings/retour")
    def withings_return(code: str = "", state: str = "", error: str = "") -> RedirectResponse:
        """Retour de Withings (par la page relais) : échange du code, puis retour aux Réglages.

        Le navigateur arrive d'un autre site, la page relais : il n'envoie donc pas le cookie du profil, réservé
        aux requêtes venues de Foulée lui-même (SameSite=Strict). Le profil est celui qui a lancé la connexion,
        retrouvé grâce au « state » : un jeton à usage unique que seul ce navigateur a reçu.
        """

        def back(statut: str, message: str, profile_id: str = UNKNOWN_PROFILE) -> RedirectResponse:
            withings_note(profile_id, statut, message)  # affiché par le panneau Withings des Réglages
            return RedirectResponse(f"/#/reglages?section=withings&withings={statut}", status_code=303)

        try:
            nonce = withings_client.read_state(state)["n"]
        except ValueError:
            return back("erreur", "Withings n'a pas renvoyé les informations attendues : relance la connexion "
                                  "depuis cette page.")
        with withings_lock:
            pending = withings_pending.pop(nonce, None)
        if not pending or time.time() - pending["le"] > PENDING_LIFETIME:
            return back("erreur", "Cette demande de connexion a expiré ou a déjà servi : relance la connexion.")
        profile = lookup_profile(pending["profil"])
        if not profile:
            return back("erreur", "Le profil qui a lancé la connexion n'existe plus.")
        mine = profile["id"]
        if error:
            return back("refus", "Withings n'a pas donné l'accès (bouton « Allow » non cliqué, ou demande annulée) : "
                                 "rien n'a changé. Tu peux relancer la connexion quand tu veux.", mine)
        if not code:
            return back("erreur", "Withings n'a pas renvoyé de code d'autorisation : relance la connexion.", mine)
        with config.using_profile(profile):  # jetons, base, vue et synchro de ce profil
            try:
                withings_client.exchange_code(code)
            except WithingsError as exc:
                return back("erreur", str(exc), mine)
            with db.session() as conn:
                db.set_meta(conn, "withings_connecte_le", db.now_iso())
                db.delete_meta(conn, withings_vue.REFUSED)
                views.sync_withings_view(conn, True, withings_vue.families(conn))
                conn.commit()
            started = jobs.get(mine).start(sources=["withings"])
        return back("connecte", "Compte Withings connecté. " + (
            "Premier import en cours : la vue « Withings » se remplit dans un instant." if started else
            "Une synchro est déjà en cours : tes mesures Withings arriveront avec la suivante."), mine)

    @app.delete("/api/withings")
    def withings_disconnect(request: Request, tout: int = 0) -> dict:
        """Déconnecte Withings (et oublie l'appli si « tout ») : la vue s'en va, les mesures importées restent."""
        require_local(request)
        withings_client.disconnect(forget_app=bool(tout))
        with db.session() as conn:
            views.sync_withings_view(conn, False)
            for key in ("withings_connecte_le", withings_vue.REFUSED, *(("withings_appli_le",) if tout else ())):
                db.delete_meta(conn, key)
            conn.commit()
        return withings_info(request)

    # ------------------------------------------------------------------ Strava
    try:  # au démarrage : rien de Strava au-delà de 48 heures (voir strava/cache.py)
        strava_cache.purge_all()
    except Exception:  # jamais de quoi empêcher l'interface de démarrer
        pass
    # L'appli Strava (Client ID, Client Secret) sert à toute l'installation : le profil principal l'enregistre
    # depuis la machine elle-même ou Tailscale. Chaque profil y connecte ensuite son propre compte Strava.
    strava_pending: dict[str, dict] = {}
    strava_notes: dict[str, dict] = {}  # profil → résultat de la dernière connexion, affiché une fois
    strava_lock = threading.Lock()

    def strava_note(profile_id: str, statut: str, message: str) -> None:
        with strava_lock:
            strava_notes[profile_id] = {"statut": statut, "message": message, "le": time.time()}

    def strava_info(request: Request) -> dict:
        with db.session(readonly=True) as conn:
            info = strava_vue.status(conn)
        with strava_lock:
            note = strava_notes.pop((request.state.profil or {}).get("id"), None) or \
                strava_notes.pop(UNKNOWN_PROFILE, None)
        if note and time.time() - note["le"] < PENDING_LIFETIME:
            info["note"] = note
        host = str(request.headers.get("host") or "").lower()
        info["domaine_rappel"] = host.split("]")[0] + "]" if host.startswith("[") else host.rsplit(":", 1)[0]
        info["local"] = bool(request.state.local)
        info["principal"] = utilisateurs.is_principal(request.state.profil)
        head = utilisateurs.principal()
        info["prenom_principal"] = utilisateurs.card(head)["prenom"] if head else ""
        info["synchro"] = jobs.get().snapshot()
        return info

    @app.get("/api/strava")
    def strava_status(request: Request) -> dict:
        return strava_info(request)

    @app.put("/api/strava/appli")
    def strava_app(request: Request, payload: dict = Body(...)) -> dict:
        # Le Client Secret ne transite que par la machine elle-même ou par Tailscale (chiffré)
        require_local(request)
        require_principal(request)
        if config.is_demo():
            raise HTTPException(400, "Inutile en mode démo : les données sont fictives.")
        try:
            client_id = strava_client.clean_client_id(payload.get("client_id"))
            secret = strava_client.clean_client_secret(payload.get("client_secret"))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        where = strava_client.set_app(client_id, secret)
        return {**strava_info(request), "emplacement": where}

    @app.delete("/api/strava/appli")
    def strava_forget_app(request: Request) -> dict:
        """Oublie l'appli Strava de l'installation (la connexion du profil courant est retirée chez Strava)."""
        require_local(request)
        require_principal(request)
        strava_client.revoke()
        strava_client.forget_tokens()
        strava_cache.forget()
        strava_client.forget_app()
        with db.session() as conn:
            for key in ("strava_connecte_le", strava_vue.REFUSED):
                db.delete_meta(conn, key)
            conn.commit()
        return strava_info(request)

    @app.post("/api/strava/connexion")
    def strava_connect(request: Request, payload: dict = Body(default={})) -> dict:
        """Prépare l'autorisation chez Strava : renvoie l'adresse de sa page « Autoriser »."""
        require_local(request)
        if config.is_demo():
            raise HTTPException(400, "Inutile en mode démo : les données sont fictives.")
        app_data = strava_client.load_app()
        if not (app_data.get("client_id") and app_data.get("client_secret")):
            raise HTTPException(400, "L'appli Strava n'est pas encore enregistrée : c'est l'étape 2, depuis le profil "
                                     "principal.")
        origin = str(payload.get("origine") or "").rstrip("/")
        problem = strava_client.origin_problem(origin, request.headers.get("host"))
        if problem:
            raise HTTPException(400, f"Connexion impossible depuis cette adresse : {problem}.")
        nonce = secrets.token_urlsafe(18)
        now = time.time()
        with strava_lock:
            for key in [k for k, v in strava_pending.items() if now - v["le"] > PENDING_LIFETIME]:
                del strava_pending[key]
            strava_pending[nonce] = {"profil": request.state.profil["id"], "le": now}
        return {"url": strava_client.authorize_url(app_data["client_id"], origin, nonce),
                "domaine": strava_client.callback_domain(origin), "libre": strava_client.callback_free(origin)}

    @app.get("/strava/retour")
    def strava_return(code: str = "", state: str = "", scope: str = "", error: str = "") -> RedirectResponse:
        """Retour de Strava après « Autoriser » : échange du code, puis retour aux Réglages.

        Le navigateur arrive de strava.com : il n'envoie pas le cookie du profil (SameSite=Strict). Le profil est
        celui qui a lancé la connexion, retrouvé grâce au « state » : un jeton à usage unique."""

        def back(statut: str, message: str, profile_id: str = UNKNOWN_PROFILE) -> RedirectResponse:
            strava_note(profile_id, statut, message)  # affiché par le panneau Strava des Réglages
            return RedirectResponse(f"/#/reglages?section=strava&strava={statut}", status_code=303)

        with strava_lock:
            pending = strava_pending.pop(state, None)
        if not pending or time.time() - pending["le"] > PENDING_LIFETIME:
            return back("erreur", "Cette demande de connexion a expiré ou a déjà servi : relance la connexion.")
        profile = lookup_profile(pending["profil"])
        if not profile:
            return back("erreur", "Le profil qui a lancé la connexion n'existe plus.")
        mine = profile["id"]
        if error:
            return back("refus", "Strava n'a pas donné l'accès (« Autoriser » non cliqué, ou demande annulée) : rien "
                                 "n'a changé. Tu peux relancer la connexion quand tu veux.", mine)
        if not code:
            return back("erreur", "Strava n'a pas renvoyé de code d'autorisation : relance la connexion.", mine)
        with config.using_profile(profile):  # jetons, base, cache et synchro de ce profil
            try:
                tokens = strava_client.exchange_code(code)
            except StravaError as exc:
                return back("erreur", str(exc), mine)
            readable, everything = strava_client.granted(tokens.get("scope") or scope)
            if not readable:
                strava_client.revoke()
                strava_client.forget_tokens()
                return back("erreur", "Sur la page de Strava, la case « Voir les données de tes activités » doit rester "
                                      "cochée : sans elle, Foulée ne voit aucune séance. Relance la connexion.", mine)
            with db.session() as conn:
                db.set_meta(conn, "strava_connecte_le", db.now_iso())
                db.delete_meta(conn, strava_vue.REFUSED)
                conn.commit()
            started = jobs.get(mine).start(sources=["strava"])
        message = "Compte Strava connecté. " + (
            "Premier import en cours : tes séances Strava arrivent dans un instant." if started else
            "Une synchro est déjà en cours : tes séances Strava arriveront avec la suivante.")
        if not everything:
            message += " Tes séances « Moi uniquement » restent invisibles (case décochée chez Strava)."
        return back("connecte", message, mine)

    @app.delete("/api/strava")
    def strava_disconnect(request: Request) -> dict:
        """Déconnecte Strava pour ce profil : accès retiré chez Strava, jetons et cache effacés."""
        require_local(request)
        revoked = strava_client.revoke()
        strava_client.forget_tokens()
        strava_cache.forget()
        with db.session() as conn:
            for key in ("strava_connecte_le", strava_vue.REFUSED):
                db.delete_meta(conn, key)
            conn.commit()
        return {**strava_info(request), "revoque": revoked}

    # -------------------------------------------------------------- calendrier
    # Le lien de publication du calendrier donne celui-ci à quiconque le connaît : il arrive par la machine
    # elle-même ou par Tailscale (chiffré), va dans le coffre, et ne repart jamais (au plus sa version masquée).

    def calendar_info(request: Request) -> dict:
        with db.session(readonly=True) as conn:
            info = calendrier.status(conn, with_link=True)
            mine = db.get_meta(conn, "calendrier_vue")
            info["vue"] = mine if mine and conn.execute("SELECT 1 FROM views WHERE id = ?", (mine,)).fetchone() \
                else None
            info["lie_le"] = db.get_meta(conn, "calendrier_lie_le")
        info["local"] = bool(request.state.local)
        return info

    @app.get("/api/calendrier/statut")
    def calendar_status(request: Request) -> dict:
        return calendar_info(request)

    @app.put("/api/calendrier")
    def calendar_link(request: Request, payload: dict = Body(...)) -> dict:
        """Lit le calendrier une première fois, puis range son lien et ajoute la vue « Calendrier »."""
        require_local(request)
        if config.is_demo():
            raise HTTPException(400, "Inutile en mode démo : les données sont fictives.")
        try:
            url = calendrier.clean_url(payload.get("lien"))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        try:
            feed = calendrier.parse_feed(calendrier.fetch(url))
        except calendrier.CalendarError as exc:
            raise HTTPException(400, str(exc)) from None
        where = calendrier.save_url(url)
        try:
            with db.session() as conn:
                db.set_meta(conn, "calendrier_lie_le", db.now_iso())
                views.sync_calendar_view(conn, True)
                conn.commit()
                result = sync_module.refresh_calendar(conn, feed)
        except sqlite3.OperationalError:
            raise HTTPException(503, f"Lien enregistré, mais {BUSY_DB[0].lower()}{BUSY_DB[1:]}") from None
        return {**calendar_info(request), "emplacement": where, "lu": result}

    @app.post("/api/calendrier/actualiser")
    def calendar_refresh(request: Request) -> dict:
        """Relit le calendrier tout de suite (sans attendre la synchro automatique)."""
        if config.is_demo():
            raise HTTPException(400, "Mode démo : le calendrier est fictif, rien à relire.")
        if not calendrier.linked():
            raise HTTPException(400, "Aucun calendrier relié : colle d'abord son lien (Réglages → Calendrier).")
        try:
            with db.session() as conn:
                result = sync_module.refresh_calendar(conn)
        except calendrier.CalendarError as exc:
            raise HTTPException(502, str(exc)) from None
        except sqlite3.OperationalError:
            raise HTTPException(503, BUSY_DB) from None
        return {**calendar_info(request), "lu": result}

    @app.delete("/api/calendrier")
    def calendar_unlink(request: Request) -> dict:
        """Oublie le lien du calendrier : la vue « Calendrier » et les séances prévues s'en vont (les séances faites
        restent, bien sûr)."""
        require_local(request)
        if config.is_demo():
            raise HTTPException(400, "Inutile en mode démo : les données sont fictives.")
        try:
            with db.session() as conn:
                calendrier.forget(conn)
                # la vue reste si le profil est relié au relais (mode coach ou élève)
                views.sync_calendar_view(conn, db.get_meta(conn, coach.META_ACCOUNT) is not None)
                conn.commit()
        except sqlite3.OperationalError:
            raise HTTPException(503, BUSY_DB) from None
        return calendar_info(request)
