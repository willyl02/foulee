"""Le relais du club vu de l'interface : « Mon coach », « Mes élèves », leurs plans et leurs messages."""

from __future__ import annotations

from datetime import date

from fastapi import Body, HTTPException, Request
from fastapi.responses import Response
from starlette.concurrency import run_in_threadpool

from .. import atelier, calendrier, coach, db, renfo, renfo_catalogue, renfo_seances, renfo_suivi
from .commun import Contexte, coach_call


def install(ctx: Contexte) -> None:
    app, online, require_local = ctx.app, ctx.online, ctx.require_local

    # ------------------------------------------------------- coach et élèves
    # Le relais du club : se connecter range un jeton dans le coffre, donc par la machine elle-même ou Tailscale,
    # comme les autres secrets. Une fois relié, la page « Mes élèves » / « Mon coach » s'ouvre de partout.
    def coach_info(request: Request, conn) -> dict:
        return {**coach.status(conn), "local": bool(request.state.local), "relais_defaut": coach.DEFAULT_RELAY,
                "en_ligne": online is not None}

    @app.get("/api/coach")
    def coach_status(request: Request) -> dict:
        with db.session(readonly=True) as conn:
            return coach_info(request, conn)

    @app.post("/api/coach/connexion")
    def coach_login(request: Request, payload: dict = Body(...)) -> dict:
        require_local(request)
        return coach_call(lambda conn: {**coach.login(conn, str(payload.get("adresse") or ""),
                                                      str(payload.get("identifiant") or ""),
                                                      str(payload.get("mot_de_passe") or "")),
                                        "local": True})

    @app.post("/api/coach/inscription")
    def coach_join(request: Request, payload: dict = Body(...)) -> dict:
        require_local(request)
        return coach_call(lambda conn: {**coach.join(conn, str(payload.get("adresse") or ""),
                                                     code=str(payload.get("code") or ""),
                                                     ident=str(payload.get("identifiant") or ""),
                                                     name=str(payload.get("nom") or ""),
                                                     password=str(payload.get("mot_de_passe") or "")),
                                        "local": True})

    # Mon plan d'entraînement (élève ou compte sans coach) : les plans vivent au relais, avec le coach s'il y en a un
    @app.get("/api/plans/moi")
    def my_plan_data() -> dict:
        return coach_call(coach.my_plan_data)

    @app.post("/api/plans/{plan_id}/semaines/{num}/envoi")
    def my_plan_week(plan_id: int, num: int, payload: dict = Body(default={})) -> dict:
        return coach_call(lambda conn: coach.send_my_plan_week(conn, plan_id, num, bool(payload.get("montre"))))

    @app.post("/api/coach/solo")
    def coach_solo(request: Request, payload: dict = Body(...)) -> dict:
        """Un compte sans coach sur le relais, pour envoyer les séances de l'Atelier sur sa montre."""
        require_local(request)
        return coach_call(lambda conn: {**coach.join_solo(conn, str(payload.get("adresse") or ""),
                                                          ident=str(payload.get("identifiant") or ""),
                                                          name=str(payload.get("nom") or ""),
                                                          password=str(payload.get("mot_de_passe") or "")),
                                        "local": True})

    @app.post("/api/coach/rejoindre")
    def coach_attach(request: Request, payload: dict = Body(...)) -> dict:
        """Le compte sans coach rejoint un coach (code d'invitation) : il devient élève."""
        return coach_call(lambda conn: {**coach.attach(conn, str(payload.get("code") or "")),
                                        "local": bool(request.state.local)})

    @app.post("/api/coach/actualiser")
    def coach_refresh(request: Request) -> dict:
        def run(conn):
            try:
                coach.refresh(conn)
            except coach.CoachError as exc:
                if exc.status != 401:
                    raise
            return coach_info(request, conn)
        return coach_call(run)

    @app.put("/api/coach/meme-club")
    def coach_same_club(request: Request, payload: dict = Body(...)) -> dict:
        return coach_call(lambda conn: {**coach.set_same_club(conn, bool(payload.get("oui"))),
                                        "local": bool(request.state.local)})

    @app.delete("/api/coach")
    def coach_logout(request: Request) -> dict:
        return coach_call(lambda conn: {**coach.logout(conn), "local": bool(request.state.local)})

    @app.post("/api/coach/mot-de-passe")
    def coach_password(request: Request, payload: dict = Body(...)) -> dict:
        require_local(request)
        coach_call(lambda conn: coach.change_password(conn, str(payload.get("actuel") or ""),
                                                      str(payload.get("nouveau") or "")))
        return {"ok": True}

    @app.post("/api/coach/quitter")
    def coach_leave(request: Request, payload: dict = Body(...)) -> dict:
        require_local(request)
        return coach_call(lambda conn: {**coach.leave(conn, str(payload.get("mot_de_passe") or "")),
                                        "local": True})

    @app.delete("/api/coach/mon-coach")
    def coach_leave_mine(request: Request) -> dict:
        """« Quitter mon coach » : le compte reste, sans coach (en ligne ; la version installée a /api/coach/quitter)."""
        require_local(request)
        return coach_call(lambda conn: {**coach.leave_my_coach(conn), "local": True})

    @app.get("/api/coach/groupe")
    def coach_group(request: Request) -> dict:
        """Page « Mes élèves » : les élèves et les codes d'invitation en attente."""
        return coach_call(lambda conn: {"eleves": coach.students(conn), "invitations": coach.invitations(conn)})

    @app.post("/api/coach/invitations")
    def coach_invite(request: Request) -> dict:
        return coach_call(coach.create_invitation)

    @app.delete("/api/coach/invitations/{code}")
    def coach_cancel_invite(code: str, request: Request) -> dict:
        return coach_call(lambda conn: {"invitations": coach.cancel_invitation(conn, code)})

    @app.get("/api/coach/moi")
    def coach_my_page(request: Request) -> dict:
        """Page « Mon coach » de l'élève (relit le relais, envoie l'extrait s'il date)."""
        return coach_call(coach.my_page)

    def fit_response(name: str, data: bytes) -> Response:
        return Response(data, media_type="application/vnd.ant.fit",
                        headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"})

    def placed(conn, item: dict, answer: dict, renfo_session: dict | None = None) -> dict:
        """Envoyée : dans le calendrier de Foulée tout de suite. Pour une COROS, c'est fait en l'envoyant (relais/coros.py)."""
        sent = answer.get("envoi") or {}
        if sent.get("date") and sent.get("marque") != "coros":
            calendrier.place(conn, item, sent["date"], renfo_session)
            conn.commit()
        return answer

    # Mes séances de renfo : composées ici, gardées dans la base du profil, sur la montre ou en .fit
    @app.get("/api/renfo/seances")
    def renfo_sessions() -> dict:
        with db.session(readonly=True) as conn:
            link = coach.status(conn)
            role = (link.get("compte") or {}).get("role") if link.get("relie") else None
            return {"seances": renfo_seances.saved(conn), "bibliotheque": renfo_seances.library(),
                    "montre": role in ("eleve", "solo", "coach")}

    @app.put("/api/renfo/seances")
    def renfo_sessions_save(payload: dict = Body(...)) -> dict:
        try:
            with db.session() as conn:
                return {"seances": renfo_seances.save(conn, payload.get("seances"))}
        except renfo_seances.SessionError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.post("/api/renfo/seance.fit")
    def renfo_session_fit(payload: dict = Body(...)) -> Response:
        from .. import workout_fit

        try:
            item = renfo_seances.to_item(payload.get("seance"))
            return fit_response(workout_fit.file_name(item), workout_fit.build(item, None))
        except (renfo_seances.SessionError, workout_fit.WorkoutError) as exc:
            raise HTTPException(400, str(exc)) from None

    @app.post("/api/renfo/seance/montre")
    def renfo_session_watch(payload: dict = Body(...)) -> dict:
        try:
            item = renfo_seances.to_item(payload.get("seance"), payload.get("date"))
        except renfo_seances.SessionError as exc:
            raise HTTPException(400, str(exc)) from None
        # la clé de la séance gardée : la renvoyer le même jour remplace la précédente, même renommée
        item["cle"] = payload["seance"].get("id")
        return coach_call(lambda conn: placed(conn, item, coach.garmin_personal(conn, item), renfo_seances.clean(payload["seance"])))

    # L'Atelier : mes séances en blocs (course…) et de renfo, les séances toutes faites, l'envoi sur la montre
    @app.get("/api/atelier")
    def atelier_page() -> dict:
        with db.session(readonly=True) as conn:
            settings = db.get_settings(conn)
            link = coach.status(conn)
            role = (link.get("compte") or {}).get("role") if link.get("relie") else None
            conf = renfo.settings_of(settings)
            return {"seances": atelier.saved(conn), "renfo": renfo_seances.saved(conn),
                    "modeles_renfo": renfo_seances.templates(settings), "faites": renfo_seances.done_sessions(conn),
                    "bibliotheque": [{**f, "exercices": [{**e, "materiel_ok": renfo.has_gear(e["nom"], conf["materiel"])}
                                                         for e in f["exercices"]]} for f in renfo_seances.library()],
                    "montre": role in ("eleve", "solo", "coach"), "relie": bool(link.get("relie")), "role": role,
                    "vma": settings.get("vma_kmh"), "renfo_reglages": conf,
                    "date_renfo": atelier.next_day(conf["jours"]), "niveaux": renfo.options()["niveaux"]}

    # Le catalogue d'exercices de l'Atelier (la base de Garmin en français, le matériel, les muscles) et les séances
    # proposées avec le matériel des réglages
    @app.get("/api/renfo/catalogue")
    def renfo_catalogue_page() -> dict:
        with db.session(readonly=True) as conn:
            conf = renfo.settings_of(db.get_settings(conn))
        return {"exercices": renfo_catalogue.public(conf["materiel"]), "materiel_reglage": conf["materiel"],
                "familles": [{"cle": k, "nom": v[0], "chaine": v[1]} for k, v in renfo.CHAIN_FAMILIES.items()],
                "muscles": [{"cle": k, "nom": v} for k, v in renfo.MUSCLES],
                "focus": [{"cle": k, "nom": v[0], "pour": v[1]} for k, v in renfo_catalogue.FOCUS.items()],
                "durees": list(renfo_catalogue.DURATIONS), "options": renfo.options()}

    @app.post("/api/renfo/proposer")
    def renfo_propose(payload: dict = Body(...)) -> dict:
        with db.session(readonly=True) as conn:
            settings = db.get_settings(conn)
        try:
            seed = int(payload.get("graine")) if payload.get("graine") is not None else None
            minutes = int(payload.get("duree") or 20)
        except (TypeError, ValueError):
            raise HTTPException(400, "Durée ou tirage illisible.") from None
        result = renfo_catalogue.suggest(str(payload.get("focus") or "coureur"), minutes, settings, seed,
                                         muscle=payload.get("muscle") or None)
        if not result["exercices"]:
            raise HTTPException(400, "Aucun exercice possible avec ce matériel et ce niveau : coche un peu plus de "
                                     "matériel, ou choisis un autre objectif.")
        return result

    @app.put("/api/atelier/seances")
    def atelier_save(payload: dict = Body(...)) -> dict:
        try:
            with db.session() as conn:
                return {"seances": atelier.save(conn, payload.get("seances"))}
        except atelier.SessionError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.post("/api/atelier/seance.fit")
    def atelier_fit(payload: dict = Body(...)) -> Response:
        from .. import workout_fit

        with db.session(readonly=True) as conn:
            vma = db.get_settings(conn).get("vma_kmh")
        try:
            item = atelier.to_item(payload.get("seance"))
            return fit_response(workout_fit.file_name(item), workout_fit.build(item, vma))
        except (atelier.SessionError, workout_fit.WorkoutError) as exc:
            raise HTTPException(400, str(exc)) from None

    @app.post("/api/atelier/seance/montre")
    def atelier_watch(payload: dict = Body(...)) -> dict:
        try:
            item = atelier.to_item(payload.get("seance"), payload.get("date"))
        except atelier.SessionError as exc:
            raise HTTPException(400, str(exc)) from None
        item["cle"] = payload["seance"].get("id")
        return coach_call(lambda conn: placed(conn, item, coach.garmin_personal(
            conn, {**item, "vma_kmh": db.get_settings(conn).get("vma_kmh")})))

    def coros_preview(item: dict, vma: float | None) -> dict:
        from ..coros import seance
        from ..workout_fit import WorkoutError

        try:
            shown = seance.build(item, vma)
        except WorkoutError as exc:                          # un sport que COROS ne prend pas : le dire avant l'envoi
            return {"nom": "", "commentaire": "", "refus": str(exc)}
        return {"nom": shown["courseName"], "commentaire": shown["courseDescription"]}

    @app.post("/api/atelier/apercu")
    def atelier_preview(payload: dict = Body(...)) -> dict:
        """Le nom et le commentaire qu'aura la séance dans Garmin Connect (ou chez COROS), tels qu'ils partiraient."""
        from .. import garmin_training

        with db.session(readonly=True) as conn:
            vma = db.get_settings(conn).get("vma_kmh")
        try:
            item = atelier.to_item(payload.get("seance"))
            if payload.get("marque") == "coros":
                return coros_preview(item, vma)
            shown = garmin_training.named(item, vma)
        except atelier.SessionError:                         # pas encore finie : rien à montrer
            return {"nom": "", "commentaire": ""}
        return {"nom": shown["workoutName"], "commentaire": shown["description"] or ""}

    @app.post("/api/atelier/renfo/bilan")
    def atelier_renfo_balance(payload: dict = Body(...)) -> dict:
        """L'équilibre avant / arrière et les muscles de la séance de renfo en cours de composition ; pour chaque
        exercice, la dernière fois, le conseil de progression et le record battu ; la récupération des muscles au
        jour choisi ; et ma semaine (séances, carte, semaines d'affilée, records du mois)."""
        session = renfo_seances.as_done(payload.get("seance"))
        try:
            day = date.fromisoformat(str(payload.get("date"))) if payload.get("date") else None
        except ValueError:
            day = None
        with db.session(readonly=True) as conn:
            settings = db.get_settings(conn)
            return {**renfo_seances.composed_balance(session, settings),
                    "historique": renfo_suivi.progression(conn, session, settings),
                    "recuperation": renfo_suivi.recovery(conn, day, session=session),
                    "semaine": renfo_suivi.week(conn, settings=settings)}

    @app.post("/api/renfo/remplacer")
    def renfo_replace(payload: dict = Body(...)) -> dict:
        """Des exercices pour remplacer celui-ci (même mouvement, mêmes muscles, avec mon matériel)."""
        with db.session(readonly=True) as conn:
            settings = db.get_settings(conn)
        return {"exercices": renfo_catalogue.alternatives(str(payload.get("nom") or ""), payload.get("garmin"),
                                                          settings)}

    @app.get("/api/coach/seances/{proposal_id}.fit")
    def coach_workout_fit(proposal_id: int) -> Response:
        """La séance proposée, en fichier d'entraînement pour la montre (élève : avec sa VMA)."""
        return fit_response(*coach_call(lambda conn: coach.workout_file(conn, proposal_id)))

    @app.get("/api/coach/eleves/{student_id}/seances/{proposal_id}.fit")
    def coach_student_workout_fit(student_id: int, proposal_id: int) -> Response:
        """Côté coach : la même séance, avec les allures de cet élève."""
        return fit_response(*coach_call(lambda conn: coach.workout_file(conn, proposal_id, student_id)))

    # Séances sur la montre : le relais les envoie dans le calendrier Garmin Connect (Training API de Garmin)
    @app.get("/api/coach/garmin")
    def coach_garmin_status(request: Request) -> dict:
        return coach_call(coach.garmin_status)

    @app.post("/api/coach/garmin/relier")
    def coach_garmin_link(request: Request) -> dict:
        return coach_call(coach.garmin_link)

    @app.put("/api/coach/garmin")
    def coach_garmin_settings(request: Request, payload: dict = Body(...)) -> dict:
        return coach_call(lambda conn: coach.garmin_settings(conn, bool(payload.get("coach_peut_envoyer"))))

    @app.delete("/api/coach/garmin")
    def coach_garmin_unlink(request: Request) -> dict:
        return coach_call(coach.garmin_unlink)

    @app.post("/api/coach/seances/{proposal_id}/montre")
    def coach_garmin_send(proposal_id: int, request: Request) -> dict:
        """« Envoyer sur ma montre » (élève)."""
        return coach_call(lambda conn: coach.garmin_send(conn, proposal_id))

    @app.post("/api/coach/montres")
    def coach_garmin_send_students(request: Request, payload: dict = Body(...)) -> dict:
        """Côté coach : ces séances proposées, sur la montre de leurs élèves."""
        ids = payload.get("propositions")
        return coach_call(lambda conn: coach.garmin_coach_send(conn, ids if isinstance(ids, list) else []))

    @app.get("/api/coach/accord")
    def coach_accord(request: Request) -> dict:
        def run(conn):
            local = coach.local_accord(conn)
            if local is None and coach.student_side(conn):
                remote = coach.proxy(conn, "GET", "partage/accord").get("accord")
                local = remote
            return {"accord": local, "defaut": coach.ACCORD_DEFAULT, "envoye_le": db.get_meta(conn, coach.META_PUSHED)}
        return coach_call(run)

    @app.put("/api/coach/accord")
    def coach_set_accord(request: Request, payload: dict = Body(...)) -> dict:
        return coach_call(lambda conn: coach.set_accord(conn, payload))

    @app.post("/api/coach/echange")
    def coach_exchange(request: Request) -> dict:
        return coach_call(lambda conn: coach.exchange(conn, force=True))

    @app.api_route("/api/coach/r/{path:path}", methods=["GET", "POST", "PUT", "DELETE"])
    async def coach_proxy(path: str, request: Request) -> dict:
        """Passerelle vers le relais pour les pages coach et élève (Mes élèves, fiches, messages, séances…)."""
        payload = None
        if request.method in ("POST", "PUT"):
            try:
                payload = await request.json()
            except ValueError:
                raise HTTPException(400, "Requête illisible.") from None
        query = dict(request.query_params)
        return await run_in_threadpool(coach_call, lambda conn: coach.proxy(conn, request.method, path, payload, query))

    @app.api_route("/api/coach/re/{path:path}", methods=["GET", "POST", "PUT", "DELETE"])
    async def coach_proxy_student(path: str, request: Request) -> dict:
        """La même passerelle, côté élève : un coach qui a un coach, sur ses pages « Mon coach »."""
        payload = None
        if request.method in ("POST", "PUT"):
            try:
                payload = await request.json()
            except ValueError:
                raise HTTPException(400, "Requête illisible.") from None
        query = dict(request.query_params)
        return await run_in_threadpool(coach_call, lambda conn: coach.proxy(conn, request.method, path, payload, query,
                                                                            student=True))

    @app.post("/api/coach/double")
    def coach_double(payload: dict = Body(...)) -> dict:
        """Un coach rejoint aussi un coach, comme élève (code d'invitation de ce coach)."""
        return coach_call(lambda conn: coach.join_double(conn, str(payload.get("code") or "")))

    @app.delete("/api/coach/double")
    def coach_double_leave() -> dict:
        return coach_call(coach.leave_double)

    @app.delete("/api/coach/eleves/{student_id}")
    def coach_remove_student(student_id: int, request: Request) -> dict:
        return coach_call(lambda conn: {"eleves": coach.remove_student(conn, student_id)})
