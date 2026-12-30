"""L'API de la page d'administration (/api/en-ligne/admin/...) : comptes, codes, réglages du service, supervision,
sauvegardes."""

from __future__ import annotations

import logging
import secrets
import shutil
from datetime import date

from fastapi import FastAPI, HTTPException, Request

from . import enligne_accueil
from .enligne_admin import server_state
from .enligne_club import CLUB_FOLDERS, MODES, apply_club, club_material, club_settings, retire_club
from .enligne_compte import _admin
from .enligne_pages import origin, service_settings
from .francais import day_text, de
from .relais import departs, espaces, notifs, service, store

log = logging.getLogger("foulee.enligne")


def install(app: FastAPI) -> None:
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

    @app.get("/api/en-ligne/admin/supervision/historique")
    def admin_supervision_history(request: Request) -> dict:
        from .relais import supervision

        _admin(request)
        return supervision.history()

    @app.get("/api/en-ligne/admin/journal")
    def admin_journal(request: Request, genre: str = "", niveau: str = "", q: str = "", limite: int = 200) -> dict:
        from .relais import journal

        _admin(request)
        return journal.read(kind=genre, level=niveau, search=q, limit=limite)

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
            coros = {r["compte_id"] for r in conn.execute("SELECT compte_id FROM coros_liens")}
            waiting = {r["compte_id"] for r in conn.execute(
                "SELECT compte_id FROM accords_parentaux WHERE accepte_le IS NULL")}
            leaving = {r["compte_id"]: r["efface_le"][:10] for r in conn.execute("SELECT compte_id, efface_le FROM departs")}
            accounts = []
            for row in conn.execute("SELECT * FROM comptes ORDER BY role, nom COLLATE NOCASE").fetchall():
                item = store.account_dict(row, conn)
                link = links.get(row["id"])
                item.update({"garmin": link is not None, "donnees": bool(link and link["donnees"]), "coros": row["id"] in coros,
                             "parent_en_attente": row["id"] in waiting, "moi": row["id"] == me_["id"],
                             "ancien_coach": store.previous_coach(row), "efface_le": leaving.get(row["id"])})
                accounts.append(item)
            codes = [{"code": r["code"], "role": r["role"], "coach": r["nom"] if r["role"] == "eleve" else None,
                      "expire_le": r["expire_le"], "lien": signup_link(request, r["code"])}
                     for r in conn.execute("""SELECT i.code, i.role, i.expire_le, c.nom FROM invitations i
                                              JOIN comptes c ON c.id = i.coach_id
                                              WHERE i.utilisee_par IS NULL AND i.places IS NULL AND i.expire_le >= ?
                                              ORDER BY i.cree_le DESC""", (store.now(),))]
            general = store.club_code(conn)
        if general:
            general["lien"] = signup_link(request, general["code"])
        return {"comptes": accounts, "codes": codes, "code_general": general, "service": service_settings(), "etat": server_state(),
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

    @app.post("/api/en-ligne/admin/code-general")
    def admin_club_code(request: Request, payload: dict) -> dict:
        """Le code général du club : un lien pour tout le monde, avec un nombre de places et une date de fin."""
        me_ = _admin(request)
        try:
            places, until = int(payload.get("places") or 0), date.fromisoformat(str(payload.get("jusqu_au") or ""))
        except (TypeError, ValueError):
            raise HTTPException(400, "Donne un nombre de places et une date de fin.") from None
        with store.session() as conn:
            try:
                made = store.create_club_code(conn, me_["id"], places, until)
            except store.RelayError as exc:
                raise HTTPException(400, str(exc)) from None
        log.info("Code général du club créé : %s places, jusqu'au %s", places, until)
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

    def demote(conn, row, payload: dict) -> None:
        """« Repasser élève » : qui le suivra (ou personne), et qui reprend ses élèves s'il en avait."""
        def chosen(key: str) -> int | None:
            value = payload.get(key)
            if value is not None and not isinstance(value, int):
                raise HTTPException(400, "Choisis un coach de la liste.")
            return value

        group = conn.execute("SELECT COUNT(*) FROM comptes WHERE coach_id = ? AND role != 'solo'", (row["id"],)).fetchone()[0]
        if row["role"] == "coach" and group and "eleves" not in payload:
            raise HTTPException(400, "Dis d'abord qui reprend ses élèves.")
        try:
            done = store.demote(conn, row["id"], coach_id=chosen("coach_id"), heir_id=chosen("eleves"))
        except store.RelayError as exc:
            raise HTTPException(400, str(exc)) from None
        old, heir = done["nom"], done["repreneur"]
        if done["repris"]:
            notifs.notify(conn, done["repris"], "coach_reponse", f"Foulée : {heir['nom']} est maintenant ton coach",
                          f"Il reprend le groupe {de(old)}. Tes séances prévues restent. Dis-lui ce que tu partages avec lui, "
                          "dans « Mon coach ».", "Du nouveau avec ton coach.")
            count = len(done["repris"])
            notifs.notify(conn, [heir["id"]], "demande", f"Foulée : tu reprends le groupe {de(old)}",
                          f"{count} élève{'s' if count > 1 else ''} de plus dans « Mes élèves ». Chacun te dira d'abord ce qu'il "
                          "partage avec toi.", "Du nouveau dans ton groupe.")
        if done["libres"]:
            notifs.notify(conn, done["libres"], "coach_reponse", f"Foulée : tu n'es plus dans le groupe {de(old)}",
                          "Ton compte et tes données restent. Tu peux choisir un autre coach depuis ton Accueil.",
                          "Du nouveau avec ton coach.")
        for account_id in (row["id"], *done["repris"], *done["libres"]):
            store.after_commit(conn, lambda who=account_id: enligne_accueil.answered(who))

    @app.put("/api/en-ligne/admin/comptes/{account_id}")
    def admin_change(request: Request, account_id: int, payload: dict) -> dict:
        me_ = _admin(request)
        with store.session() as conn:
            row = target(conn, me_, account_id)
            leaving = departs.pending(conn, row["id"])
            if leaving and payload.get("actif") is True:     # son membre l'avait supprimé, et demande à le retrouver
                departs.keep(conn, row["id"])
                return {"ok": True}
            if leaving:
                raise HTTPException(400, f"Ce compte s'efface le {day_text(leaving['efface_le'])}, à la demande de son membre : "
                                         "rouvre-le d'abord.")
            if "actif" in payload:
                store.set_active(conn, row["id"], payload["actif"] is True)
                if payload["actif"] is True:  # rouvrir par l'administrateur vaut aussi pour un accord parental reçu ailleurs
                    conn.execute("UPDATE accords_parentaux SET accepte_le = COALESCE(accepte_le, ?) WHERE compte_id = ?",
                                 (store.now(), row["id"]))
            if "testeur" in payload:
                store.set_tester(conn, row["id"], payload["testeur"] is True)
            if payload.get("role") == "coach" and row["role"] != "coach":
                store.promote(conn, row["id"])
            elif payload.get("role") == "eleve":
                demote(conn, row, payload)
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
