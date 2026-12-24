"""Les profils et leurs réglages : la liste des profils et leurs codes, le nom et la photo, l'export et l'import, les
réglages du profil.
"""

from __future__ import annotations

from datetime import date

from fastapi import Body, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from .. import (
    analysis,
    club,
    config,
    db,
    logotheque,
    metrics,
    partenaire,
    profile,
    reglages,
    retours,
    schedule,
    utilisateurs,
)
from .commun import Contexte, _period, _refresh_in_background, require_principal


def install(ctx: Contexte) -> None:
    app, code_throttle = ctx.app, ctx.code_throttle

    # ------------------------------------------------------------- profils
    def remember(response: Response, entry: dict) -> Response:
        """Ce navigateur reste sur ce profil (à redonner après chaque changement de son code)."""
        response.set_cookie(utilisateurs.cookie_name(), utilisateurs.make_cookie(entry), path="/", httponly=True,
                            samesite="strict", max_age=utilisateurs.COOKIE_DAYS * 86400)
        return response

    def myself(request: Request) -> dict:
        if not request.state.profil:
            raise HTTPException(409, "Choisis d'abord ton profil.")
        return utilisateurs.get(request.state.profil["id"]) or request.state.profil

    def check_profile_code(request: Request, entry: dict, code: object) -> None:
        key = f"{request.client.host if request.client else '?'}|{entry['id']}"
        if code_throttle.blocked(key):
            raise HTTPException(429, "Trop d'essais : attends une minute avant de recommencer.")
        if not utilisateurs.check_code(entry, str(code or "")):
            code_throttle.failure(key)
            raise HTTPException(401, "Code incorrect.")
        code_throttle.success(key)

    def users_state(request: Request) -> dict:
        me = request.state.profil
        manager = utilisateurs.is_principal(me) if me else False
        return {"utilisateurs": utilisateurs.cards(me["id"] if me else None, details=manager),
                "courant": me["id"] if me else None, "gestion": manager, "max": utilisateurs.MAX_PROFILES}

    @app.get("/api/utilisateurs")
    def users_list(request: Request) -> dict:
        return users_state(request)

    @app.get("/api/utilisateurs/{profile_id}/photo")
    def user_photo(profile_id: str):
        entry = utilisateurs.get(profile_id)
        if not entry:
            raise HTTPException(404, "Profil introuvable.")
        with config.using_profile(entry):
            path = profile.photo_path()
        if not path.exists():
            raise HTTPException(404, "Pas de photo de profil")
        return FileResponse(path, media_type="image/jpeg",
                            headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"})

    @app.post("/api/utilisateurs/choisir")
    def users_choose(request: Request, payload: dict = Body(...)) -> Response:
        """Passer sur un profil (son code s'il en a un) ; ce navigateur le retient."""
        entry = utilisateurs.get(str(payload.get("id") or ""))
        if not entry:
            raise HTTPException(404, "Profil introuvable.")
        if not (request.state.profil and request.state.profil["id"] == entry["id"]):
            check_profile_code(request, entry, payload.get("code"))
        return remember(JSONResponse({"ok": True, "id": entry["id"]}), entry)

    @app.put("/api/utilisateurs/moi")
    def users_me(request: Request, payload: dict = Body(...)) -> Response:
        """Son propre profil : code (le code actuel est demandé pour le changer) et accès de Claude Desktop."""
        me = myself(request)
        if "code" in payload:
            if me.get("code"):
                check_profile_code(request, me, payload.get("ancien"))
            try:
                me = utilisateurs.set_code(me["id"], payload.get("code") or None)
            except utilisateurs.ProfileError as exc:
                raise HTTPException(400, str(exc)) from exc
        if "claude" in payload:
            me = utilisateurs.set_claude(me["id"], bool(payload["claude"]))
        state = {**users_state(request), "utilisateur": {"id": me["id"], "principal": bool(me.get("principal")),
                                                         "code": bool(me.get("code")),
                                                         "claude": utilisateurs.claude_allowed(me)}}
        return remember(JSONResponse(state), me)

    @app.post("/api/utilisateurs")
    def users_create(request: Request, payload: dict = Body(...)) -> Response:
        require_principal(request)
        try:
            entry = utilisateurs.create(payload.get("prenom"), payload.get("code") or None)
        except utilisateurs.ProfileError as exc:
            raise HTTPException(400, str(exc)) from exc
        # Il faut désormais choisir son profil : le principal reste sur le sien dans ce navigateur
        me = utilisateurs.get(request.state.profil["id"])
        return remember(JSONResponse({**users_state(request), "cree": utilisateurs.card(entry)}), me)

    @app.put("/api/utilisateurs/{profile_id}")
    def users_rename(profile_id: str, request: Request, payload: dict = Body(...)) -> dict:
        require_principal(request)
        try:
            utilisateurs.rename(profile_id, payload.get("prenom"))
        except utilisateurs.ProfileError as exc:
            raise HTTPException(400, str(exc)) from exc
        return users_state(request)

    @app.delete("/api/utilisateurs/{profile_id}/code")
    def users_clear_code(profile_id: str, request: Request) -> Response:
        """Code oublié : le principal l'efface (sans le connaître)."""
        require_principal(request)
        try:
            entry = utilisateurs.set_code(profile_id, None)
        except utilisateurs.ProfileError as exc:
            raise HTTPException(404, str(exc)) from exc
        response = JSONResponse(users_state(request))
        return remember(response, entry) if entry["id"] == request.state.profil["id"] else response

    @app.delete("/api/utilisateurs/{profile_id}")
    def users_delete(profile_id: str, request: Request) -> dict:
        require_principal(request)
        try:
            report = utilisateurs.delete(profile_id)
        except utilisateurs.ProfileError as exc:
            raise HTTPException(400, str(exc)) from exc
        return {**users_state(request), "supprime": report}

    # « Fier de ton club ? » : le logo du club, rangé avec les données du profil
    @app.get("/api/club/logo")
    def get_club_logo():
        path = club.logo_path()
        if not path.exists():
            raise HTTPException(404, "Pas de logo de club")
        return FileResponse(path, media_type="image/png",
                            headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"})

    @app.put("/api/club/logo")
    async def put_club_logo(request: Request) -> dict:
        if int(request.headers.get("content-length") or 0) > club.LOGO_MAX_UPLOAD:
            raise HTTPException(413, "Image trop lourde : 5 Mo au plus.")
        data = await request.body()
        try:
            return club.save_logo(data)
        except club.LogoError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.delete("/api/club/logo")
    def delete_club_logo() -> dict:
        return club.delete_logo()

    # Logothèque : les logos au choix pour le club (Mon club, Accueil, Mon coach) et l'application partenaire,
    # ceux livrés avec Foulée et ceux importés (nommés à l'import)
    @app.get("/api/logos")
    def logos_list() -> dict:
        return logotheque.listing()

    @app.get("/api/logos/{logo_id}/image")
    def logo_image(logo_id: str):
        try:
            path = logotheque.path(logo_id)
        except logotheque.LogoError as exc:
            raise HTTPException(404, str(exc)) from exc
        return FileResponse(path, media_type="image/png",
                            headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"})

    @app.put("/api/logos/import")
    async def logo_import(request: Request, nom: str = "", pour: str = "") -> dict:
        if int(request.headers.get("content-length") or 0) > logotheque.MAX_UPLOAD:
            raise HTTPException(413, "Image trop lourde : 5 Mo au plus.")
        data = await request.body()
        try:
            return logotheque.add(nom, data, use=pour or None)
        except logotheque.LogoError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.put("/api/logos/choix")
    def logo_choice(payload: dict = Body(...)) -> dict:
        """{"club": id | null}, {"partenaire": id | null} ou {"site:s1": id | null} : le logo choisi ;
        {"accueil": bool} : sur l'Accueil."""
        try:
            for use in [*logotheque.USES, *(k for k in payload if logotheque.SITE_USE.fullmatch(str(k)))]:
                if use in payload:
                    logotheque.choose(use, str(payload[use]) if payload[use] else None)
                    if use.startswith("site:"):  # l'ancien logo propre au site s'efface : le menu décide seul
                        partenaire.forget_own_logo(use[5:])
            if "accueil" in payload:
                logotheque.set_home(bool(payload["accueil"]))
        except logotheque.LogoError as exc:
            raise HTTPException(400, str(exc)) from exc
        return logotheque.listing()

    @app.delete("/api/logos/{logo_id}")
    def logo_remove(logo_id: str) -> dict:
        try:
            return logotheque.remove(logo_id)
        except logotheque.LogoError as exc:
            raise HTTPException(400, str(exc)) from exc

    # Sites externes : le logo de chaque site (un PNG, rangé avec les données du profil)
    @app.get("/api/sites/{site_id}/logo")
    def get_site_logo(site_id: str):
        try:
            path = partenaire.logo_path(site_id)
        except partenaire.LogoError as exc:
            raise HTTPException(404, str(exc)) from exc
        if not path.exists():
            raise HTTPException(404, "Pas de logo")
        return FileResponse(path, media_type="image/png",
                            headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"})

    @app.put("/api/sites/{site_id}/logo")
    async def put_site_logo(site_id: str, request: Request) -> dict:
        if int(request.headers.get("content-length") or 0) > partenaire.LOGO_BYTES:
            raise HTTPException(413, "Logo trop lourd : 200 Ko au plus.")
        try:
            return partenaire.save_logo(site_id, await request.body())
        except partenaire.LogoError as exc:
            raise HTTPException(400, str(exc)) from exc

    @app.delete("/api/sites/{site_id}/logo")
    def delete_site_logo(site_id: str) -> dict:
        try:
            return partenaire.delete_logo(site_id)
        except partenaire.LogoError as exc:
            raise HTTPException(404, str(exc)) from exc

    @app.post("/api/club/fiche")
    def club_sheet(payload: dict = Body(...)) -> dict:
        """Lit la fiche « Coordonnées et contacts » copiée depuis la page du club sur athle.fr."""
        text = str(payload.get("texte") or "")
        if len(text) > 20000:
            raise HTTPException(400, "Texte trop long : copie seulement le cadre « Coordonnées et contacts ».")
        found = club.parse_sheet(text)
        return {"champs": found, "trouves": len(found)}

    @app.get("/api/retours")
    def get_feedback_info() -> dict:
        """Où envoyer un retour, et si la page des sujets GitHub s'ouvre pour tout le monde."""
        return {**retours.info(), "visibilite": retours.visibility()}

    @app.get("/api/garmin/champs")
    def get_raw_fields() -> dict:
        with db.session(readonly=True) as conn:
            return {"champs": analysis.raw_fields(conn), "flux": metrics.RAW_KINDS}

    @app.get("/api/horaires")
    def get_schedule(start: str | None = None, end: str | None = None) -> dict:
        a, b = _period(start, end, 28)
        with db.session(readonly=True) as conn:
            settings = db.get_settings(conn)
        plan = schedule.Schedule.of(settings)
        return {"horaires": settings["horaires"], "jours": [plan.day(d) for d in analysis.days_between(a, b)]}

    # ---------------------------------------------------------------- profil
    def _profile_state(request: Request, conn) -> dict:
        settings = db.get_settings(conn)
        return {**(settings.get("profil") or {}), "prenom_affiche": ctx.first_name(request, conn, settings),
                **profile.info(), "garmin": profile.garmin_identity(conn)["photo_url"] is not None}

    @app.get("/api/profil")
    def get_profile(request: Request) -> dict:
        with db.session(readonly=True) as conn:
            return _profile_state(request, conn)

    @app.put("/api/profil")
    def put_profile(request: Request, payload: dict = Body(...)) -> dict:
        with db.session() as conn:
            current = db.get_settings(conn).get("profil") or {}
            reglages.apply(conn, {"profil": {**current, **payload}})
            return _profile_state(request, conn)

    @app.get("/api/profil/photo")
    def get_photo():
        path = profile.photo_path()
        if not path.exists():
            raise HTTPException(404, "Pas de photo de profil")
        return FileResponse(path, media_type="image/jpeg",
                            headers={"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff"})

    @app.put("/api/profil/photo")
    async def put_photo(request: Request) -> dict:
        if int(request.headers.get("content-length") or 0) > profile.MAX_UPLOAD:
            raise HTTPException(413, "Image trop lourde : 8 Mo au plus.")
        data = await request.body()
        try:
            profile.save_photo(data)
        except profile.PhotoError as exc:
            raise HTTPException(400, str(exc)) from exc
        with db.session() as conn:
            return _profile_state(request, conn)

    @app.delete("/api/profil/photo")
    def delete_photo(request: Request) -> dict:
        profile.delete_photo()
        with db.session() as conn:
            current = db.get_settings(conn).get("profil") or {}
            if current.get("logo") == "photo":
                reglages.apply(conn, {"profil": {**current, "logo": "foulee"}})
            return _profile_state(request, conn)

    @app.post("/api/profil/photo/garmin")
    def garmin_photo(request: Request) -> dict:
        if config.is_demo():
            raise HTTPException(400, "Pas de photo Garmin en mode démo.")
        with db.session() as conn:
            try:
                profile.fetch_garmin_photo(conn)
            except profile.PhotoError as exc:
                raise HTTPException(400, str(exc)) from exc
            return _profile_state(request, conn)

    # ------------------------------------------------------- export / import
    @app.get("/api/reglages/export")
    def export_settings(vues: int = 1, photo: int = 1, logo: int = 1) -> JSONResponse:
        with db.session(readonly=True) as conn:
            data = reglages.export(conn, with_views=bool(vues), with_photo=bool(photo), with_logo=bool(logo))
        machine = "pc" if config.is_desktop() else "serveur"
        name = f"foulee-reglages-{machine}-{date.today().isoformat()}.json"
        return JSONResponse(data, headers={"Content-Disposition": f'attachment; filename="{name}"'})

    @app.post("/api/reglages/import")
    def import_settings(payload: dict = Body(...)) -> dict:
        known = ("reglages", "vues", "photo", "logo")
        parts = {p for p in payload.get("parties") or known if p in known}
        with db.session() as conn:
            try:
                report = reglages.import_(conn, payload.get("donnees"), parts=parts)
            except reglages.SettingsError as exc:
                raise HTTPException(400, str(exc)) from exc
        if report["recalcul"]:
            _refresh_in_background()
        return report

    # --------------------------------------------------------------- réglages
    @app.get("/api/settings")
    def get_settings() -> dict:
        with db.session(readonly=True) as conn:
            return db.get_settings(conn)

    @app.put("/api/settings")
    def put_settings(request: Request, payload: dict = Body(...)) -> dict:
        allowed = set(db.DEFAULT_SETTINGS)
        if not utilisateurs.is_principal(request.state.profil):
            allowed.discard("canal_maj")  # réglage de l'installation : seul le principal le change
        changes = {k: v for k, v in payload.items() if k in allowed}
        with db.session() as conn:
            try:
                settings, recalcul = reglages.apply(conn, changes)
            except reglages.SettingsError as exc:
                raise HTTPException(400, str(exc)) from exc
            hrp = analysis.hr_profile(conn, settings)
            planning = schedule.describe(settings["horaires"])
        if recalcul:
            _refresh_in_background()
        return {"reglages": settings, "recalcul": recalcul, "objectif": analysis.objective(settings),
                "profil_fc": hrp, "planning": planning}
