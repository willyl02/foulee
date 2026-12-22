"""Ce qui touche à l'installation elle-même : la synchro, les pages, l'accès par le réseau, les mises à jour, la clé
Garmin, le dossier des données, Claude Desktop et l'application de bureau (fermé en ligne, sauf la synchro et la clé :
voir web.ONLINE_CLOSED).
"""

from __future__ import annotations

import contextvars
import io
import json
import os
import re
import sys
import threading
import time
from datetime import date, timedelta

import segno
from fastapi import Body, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response

from .. import (
    __version__,
    access,
    claude_desktop,
    coach,
    config,
    datadir,
    db,
    keyinput,
    statique,
    telephone,
    updates,
    utilisateurs,
    vault,
)
from .. import sync as sync_module
from ..garmin.client import KEY_PAGE, GarminError, check_key
from .commun import Contexte, require_principal, update_dir


def install(ctx: Contexte) -> None:
    app, online, jobs, pills, throttle, demo_build, require_local = (
        ctx.app, ctx.online, ctx.jobs, ctx.pills, ctx.throttle, ctx.demo_build, ctx.require_local)

    # ------------------------------------------------------------------ synchro
    @app.post("/api/sync")
    def start_sync(payload: dict = Body(default={})) -> dict:
        if config.is_demo():
            return {"lance": False, "message": "Mode démo : les données sont fictives, pas de synchro."}
        if online is not None and not sync_module.can_sync():
            return {"lance": False, "message": "Tes données Garmin arrivent toutes seules à chaque synchro de ta montre. "
                                               "La synchro manuelle sert à ta clé personnelle Garmin, à Withings et à ton "
                                               "calendrier : branche-les dans Réglages → Connexions."}
        if not sync_module.can_sync():
            return {"lance": False, "message": "Aucune clé API : ajoute-la dans les Réglages (Clé API Garmin), ou "
                                               "connecte Strava (Réglages → Strava)."}
        since = None
        if payload.get("depuis"):
            try:
                since = date.fromisoformat(str(payload["depuis"]))
            except ValueError as exc:
                raise HTTPException(400, "Date de début illisible (AAAA-MM-JJ).") from exc
            if since > date.today():
                raise HTTPException(400, "La date de début est dans le futur.")
        sources = None
        if payload.get("sources") is not None:  # une seule source (pastille du calendrier : « Actualiser »)
            wanted = payload["sources"] if isinstance(payload["sources"], list) else [payload["sources"]]
            sources = [s for s in sync_module.active_sources() if s in wanted]
            if not sources:
                return {"lance": False, "message": "Cette source n'est pas branchée sur ton profil."}
        started = jobs.get().start(since, sources, forget=online is not None and payload.get("oublier_cle") is True)
        return {"lance": started, "message": "Synchro lancée" if started else "Une synchro est déjà en cours"}

    @app.get("/api/sync")
    def sync_status(request: Request) -> dict:
        with db.session(readonly=True) as conn:
            info = sync_module.last_sync_info(conn)
            info["connexions"] = pills(request, sync_module.connections(conn))
        return {"job": jobs.get().snapshot(), **info}

    # ------------------------------------------------------------------ pages
    app.mount("/static", statique.KeptStatic(directory=config.STATIC_DIR), name="static")

    @app.get("/")
    def index() -> HTMLResponse:
        return HTMLResponse(statique.page(), headers={"Cache-Control": "no-cache"})

    # ------------------------------------------------ accès par le réseau local
    @app.get("/connexion")
    def login_page(request: Request):
        if request.state.local:
            return RedirectResponse("/", status_code=303)
        page = "connexion.html" if access.is_enabled() else "reseau-desactive.html"
        return FileResponse(config.STATIC_DIR / page, headers={"Cache-Control": "no-store"})

    @app.post("/api/connexion")
    def login(request: Request, payload: dict = Body(...)) -> JSONResponse:
        if request.state.local:
            return JSONResponse({"ok": True})
        if not access.is_enabled():
            raise HTTPException(403, "Accès depuis le réseau local désactivé.")
        ip = request.client.host if request.client else "?"
        if throttle.blocked(ip):
            raise HTTPException(429, "Trop d'essais : attends une minute avant de recommencer.")
        if not access.check_password(str(payload.get("mot_de_passe") or "")):
            throttle.failure(ip)
            raise HTTPException(401, "Mot de passe incorrect.")
        throttle.success(ip)
        response = JSONResponse({"ok": True})
        response.set_cookie(access.COOKIE, access.make_cookie(), max_age=access.SESSION_DAYS * 86400,
                            httponly=True, samesite="strict", path="/")
        return response

    @app.post("/api/deconnexion")
    def logout() -> JSONResponse:
        response = JSONResponse({"ok": True})
        response.delete_cookie(access.COOKIE, path="/")
        return response

    @app.get("/api/acces-reseau")
    def lan_status(request: Request) -> dict:
        data = access.load()
        listening = access.listening_on_network()
        port = int(os.environ.get("FOULEE_PORT") or config.DEFAULT_PORT)
        return {
            "ecoute": listening, "actif": data is not None,
            "modifie_le": data.get("modifie_le") if data else None,
            "adresses": access.lan_addresses(port) if listening else [],
            "depuis": "local" if request.state.local else "reseau",
            "longueur_min": access.MIN_LENGTH,
        }

    # Foulée sur ton téléphone (PC) : Tailscale relaie l'interface vers tes appareils (voir telephone.py)
    @app.get("/api/telephone")
    def phone_status(request: Request) -> dict:
        require_local(request)
        try:
            return telephone.status()
        except telephone.PhoneError as exc:
            raise HTTPException(503, str(exc)) from exc

    @app.put("/api/telephone")
    def phone_switch(request: Request, payload: dict = Body(...)) -> dict:
        require_local(request)
        require_principal(request)
        try:
            return telephone.enable() if payload.get("actif") else telephone.disable()
        except telephone.PhoneError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.get("/api/telephone/qr.svg")
    def phone_qr(request: Request) -> Response:
        require_local(request)
        name = telephone.allowed_host()
        if not name:
            raise HTTPException(404, "Accès depuis le téléphone pas activé")
        out = io.BytesIO()  # un vrai fichier SVG (avec xmlns), affichable seul dans une balise <img>
        segno.make(f"https://{name}/", error="m").save(out, kind="svg", dark="#15201b", light="#ffffff", border=2, scale=4,
                                                         xmldecl=False)
        return Response(out.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})

    @app.get("/api/notifications/qr.svg")
    def notifications_qr(adresse: str = "") -> Response:
        """Le QR code de l'abonnement ntfy (serveur + sujet), à scanner avec le téléphone."""
        if not re.fullmatch(r"https?://[A-Za-z0-9.-]+(:\d{1,5})?(/[A-Za-z0-9._~-]+)*/foulee-[A-Za-z0-9_-]{8,60}", adresse):
            raise HTTPException(400, "Adresse d'abonnement illisible.")
        out = io.BytesIO()
        segno.make(adresse, error="m").save(out, kind="svg", dark="#15201b", light="#ffffff", border=2, scale=4,
                                            xmldecl=False)
        return Response(out.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})

    @app.put("/api/acces-reseau")
    def lan_enable(request: Request, payload: dict = Body(...)) -> dict:
        require_local(request)
        require_principal(request)
        try:
            access.set_password(str(payload.get("mot_de_passe") or ""))
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from exc
        return lan_status(request)

    @app.delete("/api/acces-reseau")
    def lan_disable(request: Request) -> dict:
        require_local(request)
        require_principal(request)
        access.disable()
        return lan_status(request)

    # ------------------------------------------------------- mises à jour
    # Serveur : l'interface dépose une demande que le service foulee-maj (root) traite, et lit
    # où il en est dans etat.json. PC installé par le .exe : Foulée s'en charge elle-même.
    local_job = updates.LocalJob()

    def update_channel() -> str:
        with config.using_profile(utilisateurs.principal()), db.session(readonly=True) as conn:
            row = conn.execute("SELECT value FROM settings WHERE key = 'canal_maj'").fetchone()
        if row is None:
            # Jamais choisi : une bêta installée continue de suivre les bêtas, sinon canal stable
            try:
                return "beta" if updates.is_prerelease(__version__) else "stable"
            except ValueError:
                return "stable"
        try:
            channel = json.loads(row["value"])
        except ValueError:
            channel = "stable"
        return channel if channel in updates.CHANNELS else "stable"

    @app.get("/api/maj")
    def update_status() -> dict:
        how = updates.mode()
        folder = update_dir()
        state = None
        if how == "serveur" and folder:
            try:
                state = json.loads((folder / "etat.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                state = None
        elif how == "exe":
            state = local_job.snapshot()
        return {
            "mode": how, "disponible": how in ("exe", "serveur"), "version": __version__,
            "canal": update_channel(), "etat": state, "depot": updates.repo(),
            "en_attente": bool(how == "serveur" and folder and (folder / "demande").exists()),
            "jeton_github": bool(vault.get_secret("github")) if how == "exe" else None,
        }

    @app.get("/api/maj/alerte")
    def update_alert(request: Request) -> dict:
        """« Une nouvelle version est disponible ! » : GitHub revérifié toutes les 3 heures au plus."""
        how = updates.mode()
        channel = update_channel()
        info = updates.WATCH.state(channel, lambda: updates.check(channel, vault.get_secret("github")), wait=8)
        principal = utilisateurs.is_principal(request.state.profil)
        out = {"mode": how, "canal": channel, "installee": __version__, "nouvelle": False, "principal": principal,
               "peut_installer": how in ("exe", "serveur") and principal, "verifie_le": (info or {}).get("verifie_le")}
        if info and info.get("ok") and info.get("retard") and info.get("disponible"):
            version = str(info["disponible"])
            try:
                beta = updates.is_prerelease(version)
            except ValueError:
                beta = False
            out.update(nouvelle=True, version=version, beta=beta, nouveautes=list(info.get("nouveautes") or [])[:8],
                       publiee_le=info.get("publiee_le") or None)
        return out

    @app.post("/api/maj")
    def update_request(request: Request, payload: dict = Body(...)) -> dict:
        require_principal(request)
        action = payload.get("action")
        if action not in ("verifier", "installer"):
            raise HTTPException(400, "Action inconnue : « verifier » ou « installer ».")
        how = updates.mode()
        channel = update_channel()
        if how == "serveur":
            folder = update_dir()
            temporary = folder / "demande.tmp"
            temporary.write_text(f"{action}:{channel}", encoding="utf-8")
            os.replace(temporary, folder / "demande")
            return {"ok": True, "action": action, "canal": channel, "horodatage": time.time()}
        if how == "exe":
            try:
                stamp = local_job.start(action, channel)
            except updates.UpdateError as exc:
                raise HTTPException(409, str(exc)) from exc
            return {"ok": True, "action": action, "canal": channel, "horodatage": stamp}
        raise HTTPException(404, "Sur cette installation, la mise à jour se fait avec Mettre-a-jour-Foulee.cmd.")

    @app.put("/api/github-jeton")
    def github_token_set(request: Request, payload: dict = Body(...)) -> dict:
        require_local(request)
        require_principal(request)
        token = "".join(str(payload.get("jeton") or "").split())
        if not token:
            raise HTTPException(400, "Colle le jeton GitHub.")
        try:
            updates.list_releases(token, fallback=False)  # vérifie que GitHub accepte bien ce jeton
        except updates.UpdateError as exc:
            raise HTTPException(400, str(exc)) from exc
        vault.set_secret("github", token)
        return update_status()

    @app.delete("/api/github-jeton")
    def github_token_delete(request: Request) -> dict:
        require_local(request)
        require_principal(request)
        vault.delete_secret("github")
        return update_status()

    # -------------------------------------------------------------- clé Garmin
    def key_info() -> dict:
        with db.session(readonly=True) as conn:
            refused = sync_module.key_refused(conn)
            saved = db.get_meta(conn, "cle_enregistree_le")
        return {"enregistree": vault.has_key(), "enregistree_le": saved, "refus": refused,
                "demo": config.is_demo(), "page_garmin": KEY_PAGE}

    @app.get("/api/cle")
    def key_status() -> dict:
        return key_info()

    @app.put("/api/cle")
    def key_replace(request: Request, payload: dict = Body(...)) -> dict:
        # La clé ne transite que par la machine elle-même ou par Tailscale (chiffré)
        require_local(request)
        if config.is_demo():
            raise HTTPException(400, "Inutile en mode démo : les données sont fictives.")
        key, notes = keyinput.normalize_key(str(payload.get("cle") or ""))
        problem = keyinput.key_problem(key)
        if problem:
            raise HTTPException(400, f"Ce texte ne peut pas être une clé Garmin : {problem}.")
        try:
            info = check_key(key)
        except GarminError as exc:
            if exc.key_rejected:
                detail = f" Réponse de Garmin : « {exc.detail} »." if exc.detail else ""
                raise HTTPException(400, f"Garmin refuse cette clé (HTTP {exc.status}).{detail} Vérifie qu'elle est "
                                         "complète et toujours active sur la page « API personnelle ».") from exc
            raise HTTPException(502, str(exc)) from exc
        where = vault.set_key(key)
        with db.session() as conn:
            db.set_meta(conn, "cle_enregistree_le", db.now_iso())
            db.delete_meta(conn, sync_module.KEY_REFUSED)
            conn.commit()
        return {**key_info(), "emplacement": where, "jeton_expire": info["jeton_expire"],
                "lu": keyinput.describe_key(key), "corrections": notes, "profil_erreur": info.get("profil_erreur")}

    @app.delete("/api/cle")
    def key_forget(request: Request) -> dict:
        require_local(request)
        vault.delete_key()
        return key_info()

    # -------------------------------------------------- dossier des données
    @app.get("/api/dossier")
    def folder_status(anciennes: int = 0) -> dict:
        info = {**datadir.describe(), "choix_fenetre": config.is_desktop()}  # fenêtre « Choisir un dossier »
        if anciennes:
            info["anciennes"] = datadir.previous_installs()
        return info

    @app.post("/api/dossier/examiner")
    def folder_inspect(request: Request, payload: dict = Body(...)) -> dict:
        require_local(request)
        require_principal(request)
        return datadir.inspect(str(payload.get("chemin") or ""))

    @app.post("/api/dossier/parcourir")
    def folder_pick(request: Request, payload: dict = Body(default={})) -> dict:
        require_local(request)
        require_principal(request)
        if not config.is_desktop():
            raise HTTPException(404, "La fenêtre de choix n'existe que sur l'ordinateur (Windows ou Mac).")
        return {"chemin": datadir.pick_folder(payload.get("depart"))}

    @app.put("/api/dossier")
    def folder_change(request: Request, payload: dict = Body(...)) -> dict:
        require_local(request)
        require_principal(request)
        try:
            report = datadir.change(str(payload.get("chemin") or ""), str(payload.get("mode") or ""))
        except datadir.DataDirError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {"rapport": report, "dossier": folder_status()}

    # ------------------------------------------------------------ Claude Desktop
    @app.get("/api/claude")
    def claude_status() -> dict:
        return {**claude_desktop.status(), "possible": sys.platform in ("win32", "darwin")}

    @app.post("/api/claude")
    def claude_connect(request: Request, payload: dict = Body(default={})) -> dict:
        require_local(request)
        require_principal(request)
        if sys.platform not in ("win32", "darwin"):
            raise HTTPException(404, "Claude Desktop se branche depuis le PC où il est installé.")
        if claude_desktop.is_running():
            if not payload.get("fermer"):
                raise HTTPException(409, "Claude Desktop est ouvert : il faut le fermer pendant la modification.")
            claude_desktop.close()
            time.sleep(2)
        report = claude_desktop.write(remove=payload.get("action") == "retirer")
        return {"rapport": report, **claude_status()}

    # ------------------------------------------------- application de bureau
    def app_info() -> dict:
        from .. import desktop

        running = app.state.quit is not None
        return {
            "application": running,
            "systeme": "mac" if sys.platform == "darwin" else "windows" if sys.platform == "win32" else "serveur",
            # (« demarrage_windows » : le nom d'origine du réglage, gardé ; sur Mac, l'ouverture de session)
            "demarrage_windows": desktop.startup_enabled() if running and desktop.startup_supported() else None,
            "synchro_auto_heures": desktop.SYNC_EVERY // 3600 if running else None,  # rythme par défaut
            "fenetre": desktop.window_mode() if running else None,  # « Ouvrir Foulée » : fenêtre à part ou navigateur
            "fenetre_possible": bool(desktop.app_browser()) if running else None,
        }

    @app.get("/api/app")
    def app_status() -> dict:
        return app_info()

    @app.put("/api/app")
    def app_settings(request: Request, payload: dict = Body(...)) -> dict:
        from .. import desktop

        require_local(request)
        require_principal(request)
        if "demarrage_windows" in payload:
            if app.state.quit is None or not desktop.startup_supported():
                raise HTTPException(404, "Réglage propre à l'application (Windows ou Mac).")
            try:
                desktop.set_startup(bool(payload["demarrage_windows"]))
            except OSError as exc:
                raise HTTPException(500, f"Réglage impossible : {exc}") from exc
        if "fenetre" in payload:
            if app.state.quit is None:
                raise HTTPException(404, "Réglage propre à l'application (Windows ou Mac).")
            try:
                desktop.set_window_mode(str(payload["fenetre"]))
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from exc
        return app_info()

    @app.post("/api/app/quitter")
    def app_quit(request: Request) -> dict:
        require_local(request)
        if app.state.quit is None:
            raise HTTPException(404, "Foulée ne tourne pas en application ici.")
        threading.Timer(0.3, app.state.quit).start()  # le temps de répondre
        return {"ok": True}

    @app.get("/api/demo")
    def demo_status() -> dict:
        return {"actif": config.is_demo(), "preparation": demo_build["en_cours"], "erreur": demo_build["erreur"]}

    @app.post("/api/demo")
    def demo_switch(request: Request, payload: dict = Body(...)) -> dict:
        """Découvrir Foulée avec des données fictives, puis revenir à ses vraies données."""
        require_local(request)
        if not payload.get("actif"):  # quitter la démo : depuis n'importe lequel de ses profils
            config.set_demo(False)
            return demo_status()
        require_principal(request)
        if demo_build["en_cours"]:
            return demo_status()
        config.set_demo(True)  # base séparée (foulee-demo.db) : les vraies données ne sont pas touchées
        if config.db_path().exists():
            with db.session(readonly=True) as conn:
                latest = conn.execute("SELECT MAX(date) FROM activities").fetchone()[0] \
                    if db.table_counts(conn).get("activities") else None
            # Prête et récente : on la garde ; vieillie (démo ouverte il y a longtemps), on la refait à la date du jour
            if latest and latest >= (date.today() - timedelta(days=3)).isoformat():
                return demo_status()

        # Un élève fictif relié au relais le reste quand la démo est refaite (le jeton est dans le coffre)
        kept: dict = {}
        if config.db_path().exists():
            with db.session(readonly=True) as conn:
                kept = {k: v for k in coach.KEEP_META if (v := db.get_meta(conn, k)) is not None}

        def build() -> None:
            from .. import demo

            try:
                demo.build()
                if kept:
                    with db.session() as conn:
                        for key, value in kept.items():
                            db.set_meta(conn, key, value)
                        conn.commit()
                demo_build["erreur"] = None
            except Exception as exc:  # affiché dans l'interface
                demo_build["erreur"] = str(exc)
                config.set_demo(False)
            finally:
                demo_build["en_cours"] = False

        demo_build["en_cours"] = True
        context = contextvars.copy_context()
        threading.Thread(target=context.run, args=(build,), name="foulee-demo", daemon=True).start()
        return demo_status()

    # Appli installable sur l'écran d'accueil du téléphone (servie à la racine pour couvrir tout le site)
    @app.get("/manifest.webmanifest")
    def manifest() -> FileResponse:
        return FileResponse(config.STATIC_DIR / "manifest.webmanifest", media_type="application/manifest+json",
                            headers={"Cache-Control": "no-cache"})

    @app.get("/sw.js")
    def service_worker() -> FileResponse:
        return FileResponse(config.STATIC_DIR / "sw.js", media_type="text/javascript",
                            headers={"Cache-Control": "no-cache"})
