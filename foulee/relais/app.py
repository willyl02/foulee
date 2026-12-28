"""API du relais (``/api/v1/…``), que les Foulée des coachs et des élèves appellent.

Exposé sur Internet (par un tunnel Cloudflare, en HTTPS) : tout est refusé par défaut, sauf ces quelques
routes, et ``/garmin/push/…`` où Garmin pousse les données des coureurs qui l'ont accepté (garmin_recus.py). Pas de page d'administration en ligne : les comptes coach se créent sur la machine du relais
(``foulee relais coach``). Après 5 mots de passe faux, un identifiant (ou une adresse) attend 15 minutes.
"""

from __future__ import annotations

import ipaddress
import logging
import time
from pathlib import Path

from fastapi import BackgroundTasks, Body, FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from .. import __version__, saisie
from ..francais import day_text, de
from . import API_VERSION, club, departs, garmin, garmin_recus, hotes, montres, notifs, plans, service, store

log = logging.getLogger("foulee.relais")

MAX_FAILURES = 5
LOCK_SECONDS = 15 * 60
MAX_BODY = 64 * 1024
MAX_SHARE = 4 * 1024 * 1024  # l'extrait de 4 semaines d'un élève, tracés GPS compris

WITHINGS_PAGE = (Path(__file__).with_name("withings.html")).read_text(encoding="utf-8")

HOME = """<!doctype html><html lang="fr"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Relais Foulée</title><body style="font-family:system-ui;max-width:36em;margin:4em auto;padding:0 1em;color:#222">
<h1>Relais Foulée</h1><p>Ce relais relie les coachs et leurs élèves qui utilisent Foulée. Il ne s'ouvre pas dans un
navigateur : colle son adresse dans Foulée, Réglages → Coach et élèves.</p></body></html>"""


class Throttle:
    """Mots de passe faux : 5 essais par identifiant et par adresse, puis 15 minutes d'attente."""

    def __init__(self) -> None:
        self._state: dict[str, tuple[int, float]] = {}

    def blocked(self, *keys: str) -> bool:
        stamp = time.time()
        return any(self._state.get(key, (0, 0.0))[1] > stamp for key in keys)

    def failure(self, *keys: str) -> None:
        for key in keys:
            failures, until = self._state.get(key, (0, 0.0))
            failures += 1
            self._state[key] = (0, time.time() + LOCK_SECONDS) if failures >= MAX_FAILURES else (failures, until)
        if len(self._state) > 10000:  # garde-fou mémoire
            self._state.clear()

    def success(self, *keys: str) -> None:
        for key in keys:
            self._state.pop(key, None)


def client_ip(request: Request) -> str:
    """Adresse du visiteur : celle que donne Cloudflare quand la requête arrive par le tunnel (la machine
    elle-même), sinon l'adresse de la connexion. Un visiteur ne peut donc pas l'inventer."""
    host = request.client.host if request.client else ""
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = host in ("testclient", "localhost")
    if loopback:
        return request.headers.get("cf-connecting-ip") or host
    return host


class SignInRefused(Exception):
    """La connexion refusée : le message à montrer, et le code HTTP qui va avec."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status


def sign_in(conn, throttle: Throttle, ip: str, typed: str, password: str):
    """Le compte qu'ouvrent ce mot de passe et ce qu'on a tapé : un identifiant, ou une adresse e-mail confirmée. Les
    essais se comptent aussi par compte : passer par l'adresse n'en redonne pas cinq."""
    typed = (typed or "").strip().lower()[:254]
    keys = (f"ip:{ip}", f"id:{typed}")
    if throttle.blocked(*keys):
        raise SignInRefused(429, "Trop d'essais : réessaie dans 15 minutes.")
    rows = store.candidates(conn, typed)
    own = {row["id"]: f"id:{row['identifiant']}" for row in rows}
    # un compte bloqué par trop d'essais répond comme un mot de passe faux : dire « trop d'essais » à celui qui essaie
    # une adresse lui apprendrait qu'elle est la bonne
    found = store.opened_by([row for row in rows if not throttle.blocked(own[row["id"]])], password)
    if not found:
        throttle.failure(*{*keys, *own.values()})
        raise SignInRefused(401, "E-mail ou mot de passe incorrect. L'e-mail ne marche que si tu l'as confirmé dans "
                                 "Foulée : sinon, tape ton identifiant." if "@" in typed
                            else "Identifiant ou mot de passe incorrect.")
    found = [row for row in found if row["actif"]] or found
    if len(found) > 1:      # un parent et son enfant, même adresse et même mot de passe : à eux de dire lequel
        names = " ou ".join(f"« {row['identifiant']} »" for row in found)
        raise SignInRefused(409, f"Plusieurs comptes ont cette adresse et ce mot de passe : tape l'identifiant, {names}.")
    throttle.success(*keys, own[found[0]["id"]])
    return found[0]


def create_relay_app() -> FastAPI:
    app = FastAPI(title="Relais Foulée", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)
    saisie.answer_plainly(app)
    throttle = Throttle()
    with store.session():
        pass  # crée la base

    @app.middleware("http")
    async def guard(request: Request, call_next):
        length = request.headers.get("content-length")
        path = request.url.path
        limit = (MAX_SHARE if path == "/api/v1/partage" else
                 garmin_recus.MAX_BODY if path.startswith("/garmin/push/") else MAX_BODY)
        if length and length.isdigit() and int(length) > limit:
            return JSONResponse({"detail": "Requête trop volumineuse."}, status_code=413)
        response = await call_next(request)
        response.headers["X-Foulee-Api"] = str(API_VERSION)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    def bearer(request: Request) -> str | None:
        value = request.headers.get("authorization") or ""
        return value[7:].strip() if value.lower().startswith("bearer ") else None

    def current(request: Request, conn, *, role: str | None = None, solo: bool = False):
        """Le compte de la session. Un compte sans coach (« solo ») n'entre que là où ``solo`` l'autorise : son compte,
        son adresse et ses e-mails, et l'envoi de ses séances sur sa montre."""
        found = store.session_account(conn, bearer(request))
        if found is None:
            raise HTTPException(401, "Session expirée ou fermée : reconnecte-toi.")
        account, fingerprint = found
        if store.is_double(account) and (role == "eleve" or request.query_params.get("casquette") == "eleve"):
            # L'administrateur à double casquette, côté élève : la requête le voit en élève de son coach (ses
            # séances proposées, son partage, ses fils). Côté coach (par défaut), il reste le coach de son groupe.
            return store.as_student(account), fingerprint
        if account["role"] == "solo":
            if not solo:
                raise HTTPException(403, "Compte sans coach : il sert à envoyer tes séances sur ta montre. Pour le suivi "
                                         "d'un coach, rejoins-le avec son code d'invitation.")
        elif role and account["role"] != role:
            raise HTTPException(403, "Réservé aux coachs." if role == "coach" else "Réservé aux élèves.")
        return account, fingerprint

    def refuse(exc: store.RelayError) -> HTTPException:
        return HTTPException(400, str(exc))

    @app.get("/", response_class=HTMLResponse)
    def home() -> str:
        return HOME

    # Page relais de Withings : après « Autoriser », Withings envoie le navigateur ici (adresse publique en https,
    # enregistrée dans l'appli Withings de chacun) ; la page le renvoie aussitôt vers son Foulée de la maison, avec le
    # code à usage unique. Elle ne garde rien, n'appelle rien, et le relais ne voit que la requête de la page.
    @app.get("/withings", include_in_schema=False)
    def withings_relay_slash(request: Request) -> RedirectResponse:
        query = request.url.query
        return RedirectResponse("/withings/" + (f"?{query}" if query else ""), status_code=307)

    @app.get("/withings/", response_class=HTMLResponse, include_in_schema=False)
    def withings_relay() -> HTMLResponse:
        from . import hotes

        domain = hotes.domain()
        response = HTMLResponse(WITHINGS_PAGE.replace("__APP_HOTE__", f"app.{domain}" if domain else "-"))
        response.headers["Content-Security-Policy"] = ("default-src 'none'; script-src 'unsafe-inline'; "
                                                       "style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'; "
                                                       "frame-ancestors 'none'")
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.get("/api/v1/sante")
    def health() -> dict:
        # « solo » : le relais ouvre des comptes sans coach (pour envoyer ses séances sur sa montre)
        return {"service": "foulee-relais", "api": API_VERSION, "version": __version__, "solo": store.solo_open()}

    # ------------------------------------------------------------ connexion
    @app.post("/api/v1/connexion")
    def login(request: Request, payload: dict = Body(...)) -> dict:
        with store.session() as conn:
            try:
                account = sign_in(conn, throttle, client_ip(request), str(payload.get("identifiant") or ""),
                                  str(payload.get("mot_de_passe") or ""))
            except SignInRefused as exc:
                raise HTTPException(exc.status, str(exc)) from None
            if not account["actif"]:
                if store.waiting_validation(conn, account["id"]):
                    raise HTTPException(403, "Ton compte attend la validation de l'administrateur du club.")
                leaving = departs.pending(conn, account["id"])
                if leaving:
                    raise HTTPException(403, f"Tu as supprimé ce compte : il s'efface le {day_text(leaving['efface_le'])}. Pour le "
                                             "garder, connecte-toi à Foulée en ligne d'ici là.")
                raise HTTPException(403, "Ce compte est désactivé : vois avec ton coach ou l'administrateur.")
            token = store.open_session(conn, account["id"], payload.get("appareil"))
            fresh = conn.execute("SELECT * FROM comptes WHERE id = ?", (account["id"],)).fetchone()
            log.info("Connexion de %s (%s)", account["identifiant"], account["role"])
            return {"jeton": token, "compte": store.account_dict(fresh, conn)}

    @app.post("/api/v1/inscription")
    def register(request: Request, payload: dict = Body(...)) -> dict:
        keys = (f"ip:{client_ip(request)}",)
        if throttle.blocked(*keys):
            raise HTTPException(429, "Trop d'essais : réessaie dans 15 minutes.")
        with store.session() as conn:
            if not service.get(conn)["inscriptions"]:
                raise HTTPException(403, "Les inscriptions sont fermées pour l'instant : vois avec ton coach ou le club.")
        if payload.get("solo"):  # un compte sans coach, pour envoyer ses séances sur sa montre
            solo_keys = (f"solo:{client_ip(request)}",)
            if throttle.blocked(*solo_keys):
                raise HTTPException(429, "Trop de comptes créés d'ici : réessaie dans 15 minutes.")
            with store.session() as conn:
                try:
                    account = store.register_solo(conn, ident=str(payload.get("identifiant") or ""),
                                                  name=str(payload.get("nom") or ""),
                                                  password=str(payload.get("mot_de_passe") or ""))
                except store.RelayError as exc:
                    raise refuse(exc) from None
                throttle.failure(*solo_keys)  # quelques comptes d'affilée au plus, depuis la même adresse
                token = store.open_session(conn, account["id"], payload.get("appareil"))
                log.info("Inscription sans coach de %s", account["identifiant"])
                return {"jeton": token, "compte": account}
        with store.session() as conn:
            try:
                account = store.join(conn, code=str(payload.get("code") or ""),
                                     ident=str(payload.get("identifiant") or ""),
                                     name=str(payload.get("nom") or ""),
                                     password=str(payload.get("mot_de_passe") or ""))
            except store.RelayError as exc:
                if "invitation" in str(exc):
                    throttle.failure(*keys)  # deviner des codes coûte cher
                raise refuse(exc) from None
            if account.get("a_valider"):
                conn.commit()  # le compte reste créé (le refus qui suit annulerait tout)
                log.info("Inscription de %s : validation de l'administrateur attendue", account["identifiant"])
                raise HTTPException(409, "Compte créé : il attend la validation de l'administrateur du club. "
                                         "Connecte-toi (« J'ai déjà un compte ») une fois qu'il l'aura validé.")
            token = store.open_session(conn, account["id"], payload.get("appareil"))
            log.info("Inscription de %s", account["identifiant"])
            return {"jeton": token, "compte": account}

    @app.post("/api/v1/deconnexion")
    def logout(request: Request) -> dict:
        with store.session() as conn:
            found = store.session_account(conn, bearer(request))
            if found:
                store.close_session(conn, found[1])
        return {"ok": True}

    # ---------------------------------------------------------------- moi
    @app.get("/api/v1/moi")
    def me(request: Request) -> dict:
        with store.session() as conn:
            account, _ = current(request, conn, solo=True)
            return {"compte": store.account_dict(account, conn)}

    @app.post("/api/v1/moi/mot-de-passe")
    def change_password(request: Request, payload: dict = Body(...)) -> dict:
        with store.session() as conn:
            account, fingerprint = current(request, conn, solo=True)
            if not store.check_password(str(payload.get("actuel") or ""), account["mot_de_passe"]):
                raise HTTPException(400, "Mot de passe actuel incorrect.")
            try:
                store.set_password(conn, account["id"], str(payload.get("nouveau") or ""), keep=fingerprint)
            except store.RelayError as exc:
                raise refuse(exc) from None
        return {"ok": True}

    @app.post("/api/v1/moi/quitter")
    def leave(request: Request, payload: dict = Body(...)) -> dict:
        """Un élève quitte son coach (ou un compte sans coach se supprime) : son compte et tout ce qu'il a partagé sont
        effacés du relais."""
        with store.session() as conn:
            account, _ = current(request, conn, role="eleve", solo=True)
            if not store.check_password(str(payload.get("mot_de_passe") or ""), account["mot_de_passe"]):
                raise HTTPException(400, "Mot de passe incorrect.")
            if account["casquette"] if "casquette" in account.keys() else False:
                # double casquette : il quitte seulement le groupe de son coach, son compte de coach reste
                store.leave_coach(conn, account["id"])
                return {"ok": True}
            store.delete_account(conn, account["id"])
            log.info("%s a quitté le relais", account["identifiant"])
        return {"ok": True}

    @app.post("/api/v1/moi/double")
    def join_as_student(request: Request, payload: dict = Body(...)) -> dict:
        """L'administrateur du relais, coach, devient aussi l'élève d'un coach (code d'invitation élève de ce coach) :
        un seul compte, « Mes élèves » et « Mon coach ». Réservé à l'administrateur (débogage, essais)."""
        with store.session() as conn:
            account, _ = current(request, conn, role="coach")
            # par compte, pas par adresse : en ligne, tous les membres arrivent de la machine elle-même
            keys = (f"code:{account['id']}",)
            if throttle.blocked(*keys):
                raise HTTPException(429, "Trop d'essais : réessaie dans 15 minutes.")
            if not account["admin"]:
                raise HTTPException(403, "Réservé à l'administrateur du relais.")
            try:
                done = store.join_as_student(conn, account["id"], str(payload.get("code") or ""))
            except store.RelayError as exc:
                throttle.failure(*keys)
                raise refuse(exc) from None
            return {"compte": done}

    @app.delete("/api/v1/moi/double")
    def leave_as_student(request: Request) -> dict:
        with store.session() as conn:
            account, _ = current(request, conn, role="coach")
            store.leave_coach(conn, account["id"])
            return {"compte": store.account_dict(conn.execute("SELECT * FROM comptes WHERE id = ?",
                                                              (account["id"],)).fetchone(), conn)}

    @app.post("/api/v1/moi/rejoindre")
    def attach(request: Request, payload: dict = Body(...)) -> dict:
        """Un compte sans coach rejoint un coach avec son code d'invitation : il devient élève."""
        with store.session() as conn:
            account, _ = current(request, conn, solo=True)
            # par compte, pas par adresse : en ligne, tous les membres arrivent de la machine elle-même
            keys = (f"code:{account['id']}",)
            if throttle.blocked(*keys):
                raise HTTPException(429, "Trop d'essais : réessaie dans 15 minutes.")
            if account["role"] != "solo":
                raise HTTPException(400, "Ton compte a déjà un coach.")
            try:
                done = store.attach(conn, account["id"], str(payload.get("code") or ""))
            except store.RelayError as exc:
                throttle.failure(*keys)
                raise refuse(exc) from None
            log.info("%s rejoint un coach", account["identifiant"])
            return {"compte": done}

    @app.delete("/api/v1/moi/coach")
    def leave_my_coach(request: Request) -> dict:
        """Un élève quitte son coach et garde son compte (en ligne, son compte est aussi son espace)."""
        with store.session() as conn:
            account, _ = current(request, conn, role="eleve")
            coach_id = account["coach_id"]
            store.leave_coach(conn, account["id"])
            if coach_id:
                notifs.notify(conn, [coach_id], "demande", f"Foulée : {account['nom']} a quitté ton groupe",
                              "Ses séances proposées et votre conversation sont effacées.", "Du nouveau dans ton groupe.")
            log.info("%s a quitté son coach", account["identifiant"])
            return {"compte": store.account_dict(conn.execute("SELECT * FROM comptes WHERE id = ?",
                                                              (account["id"],)).fetchone(), conn)}

    # -------------------------------------------------------------- coach
    @app.get("/api/v1/eleves")
    def list_students(request: Request) -> dict:
        with store.session() as conn:
            account, _ = current(request, conn, role="coach")
            return {"eleves": store.students(conn, account["id"])}

    @app.delete("/api/v1/eleves/{student_id}")
    def remove_student(student_id: int, request: Request) -> dict:
        """Le coach retire un élève de son groupe : l'élève garde son compte et ses données, sans coach."""
        from .. import enligne_accueil

        with store.session() as conn:
            account, _ = current(request, conn, role="coach")
            row = conn.execute("SELECT id, role FROM comptes WHERE id = ? AND role != 'solo' AND coach_id = ?",
                               (student_id, account["id"])).fetchone()
            if row is None:
                raise HTTPException(404, "Élève introuvable dans ton groupe.")
            store.leave_coach(conn, student_id, removed=True)
            notifs.notify(conn, [student_id], "coach_reponse", f"Foulée : tu n'es plus dans le groupe {de(account['nom'])}",
                          "Ton compte et tes données restent. Tu peux choisir un autre coach depuis ton Accueil.",
                          "Du nouveau avec ton coach.")
            store.after_commit(conn, lambda: enligne_accueil.answered(student_id))
            return {"eleves": store.students(conn, account["id"])}

    @app.get("/api/v1/invitations")
    def list_invitations(request: Request) -> dict:
        with store.session() as conn:
            account, _ = current(request, conn, role="coach")
            return {"invitations": store.invitations(conn, account["id"])}

    @app.post("/api/v1/invitations")
    def new_invitation(request: Request) -> dict:
        with store.session() as conn:
            account, _ = current(request, conn, role="coach")
            if not account["admin"] and not service.get(conn)["coachs_invitent"]:
                raise HTTPException(403, "Les codes d'inscription sont créés par l'administrateur du club.")
            try:
                created = store.create_invitation(conn, account["id"])
            except store.RelayError as exc:
                raise refuse(exc) from None
            return {"invitation": created, "invitations": store.invitations(conn, account["id"])}

    @app.delete("/api/v1/invitations/{code}")
    def cancel_invitation(code: str, request: Request) -> dict:
        with store.session() as conn:
            account, _ = current(request, conn, role="coach")
            store.cancel_invitation(conn, account["id"], code)
            return {"invitations": store.invitations(conn, account["id"])}

    # ------------------------------------------------- partage, messages, séances
    def run(request: Request, action, *, role: str | None = None, solo: bool = False):
        """Ouvre la base, vérifie la session (et le rôle), traduit les refus en réponses claires."""
        with store.session() as conn:
            account, _ = current(request, conn, role=role, solo=solo)
            try:
                return action(conn, account)
            except store.RelayError as exc:
                raise refuse(exc) from None
            except PermissionError as exc:
                raise HTTPException(403, str(exc)) from None

    @app.get("/api/v1/partage/accord")
    def get_accord(request: Request) -> dict:
        return run(request, lambda conn, me: {"accord": club.get_accord(conn, me["id"]),
                                              "defaut": club.ACCORD_DEFAULT}, role="eleve")

    @app.put("/api/v1/partage/accord")
    def put_accord(request: Request, payload: dict = Body(...)) -> dict:
        return run(request, lambda conn, me: {"accord": club.set_accord(conn, me["id"], payload)}, role="eleve")

    @app.put("/api/v1/partage")
    def put_share(request: Request, payload: dict = Body(...)) -> dict:
        return run(request, lambda conn, me: club.receive_share(conn, me["id"], payload), role="eleve")

    @app.put("/api/v1/partage/ressenti")
    def put_feel(request: Request, payload: dict = Body(...)) -> dict:
        return run(request, lambda conn, me: club.receive_feel(conn, me["id"], payload), role="eleve")

    @app.get("/api/v1/moi/coach")
    def my_coach(request: Request) -> dict:
        return run(request, lambda conn, me: club.my_page(conn, me), role="eleve")

    @app.get("/api/v1/moi/calendrier")
    def my_calendar(request: Request, debut: str | None = None, fin: str | None = None) -> dict:
        return run(request, lambda conn, me: club.calendar_range(conn, me, None, debut, fin), role="eleve")

    @app.get("/api/v1/eleves/{student_id}/calendrier")
    def student_calendar(student_id: int, request: Request, debut: str | None = None, fin: str | None = None) -> dict:
        return run(request, lambda conn, me: club.calendar_range(conn, me, student_id, debut, fin), role="coach")

    @app.get("/api/v1/moi/seances/{key}")
    def my_session(key: str, request: Request) -> dict:
        return run(request, lambda conn, me: club.student_session(conn, me, me["id"], key), role="eleve")

    @app.get("/api/v1/groupe")
    def group_overview(request: Request) -> dict:
        return run(request, lambda conn, me: {"eleves": club.overview(conn, me),
                                              "invitations": store.invitations(conn, me["id"]),
                                              "demandes": store.coach_requests(conn, me["id"])}, role="coach")

    # Les coureurs qui ont choisi ce coach à leur première connexion (Foulée en ligne) : il accepte ou refuse
    def answer(conn, me, student_id: int, accept: bool) -> dict:
        from .. import enligne_accueil

        done = store.answer_coach_request(conn, me["id"], student_id, accept)
        title, body = ((f"{me['nom']} est maintenant ton coach", "Ses séances arriveront dans « Mon coach » et dans ton "
                        "calendrier.") if accept else
                       (f"{me['nom']} ne peut pas te prendre dans son groupe", "Tu peux choisir un autre coach depuis ton "
                        "Accueil."))
        notifs.notify(conn, [student_id], "coach_reponse", f"Foulée : {title}", body, "Ton coach a répondu à ta demande.")
        store.after_commit(conn, lambda: enligne_accueil.answered(student_id))
        return done

    @app.post("/api/v1/demandes/{student_id}")
    def accept_request(student_id: int, request: Request) -> dict:
        return run(request, lambda conn, me: answer(conn, me, student_id, True), role="coach")

    @app.delete("/api/v1/demandes/{student_id}")
    def refuse_request(student_id: int, request: Request) -> dict:
        return run(request, lambda conn, me: answer(conn, me, student_id, False), role="coach")

    @app.get("/api/v1/eleves/{student_id}/fiche")
    def student_page(student_id: int, request: Request, semaine: str | None = None) -> dict:
        return run(request, lambda conn, me: club.student_page(conn, me, student_id, club.parse_monday(semaine)),
                   role="coach")

    @app.get("/api/v1/eleves/{student_id}/seances/{key}")
    def student_session(student_id: int, key: str, request: Request) -> dict:
        return run(request, lambda conn, me: club.student_session(conn, me, student_id, key), role="coach")

    @app.post("/api/v1/propositions")
    def new_proposals(request: Request, payload: dict = Body(...)) -> dict:
        return run(request, lambda conn, me: {"propositions": club.create_proposals(conn, me["id"], payload)},
                   role="coach")

    @app.put("/api/v1/propositions/{proposal_id}")
    def edit_proposal(proposal_id: int, request: Request, payload: dict = Body(...)) -> dict:
        return run(request, lambda conn, me: {"proposition": club.update_proposal(conn, me["id"], proposal_id,
                                                                                   payload)}, role="coach")

    @app.delete("/api/v1/propositions/{proposal_id}")
    def drop_proposal(proposal_id: int, request: Request) -> dict:
        return run(request, lambda conn, me: {"ok": club.delete_proposal(conn, me["id"], proposal_id)}, role="coach")

    # -------------------------------------------------- plans d'entraînement (coach, élève, compte sans coach)
    @app.get("/api/v1/plans")
    def list_plans(request: Request) -> dict:
        own = request.query_params.get("moi") == "1"  # mes propres plans (un coach court aussi)
        return run(request, lambda conn, me: {"plans": plans.plans_of(conn, me, own)}, solo=True)

    @app.post("/api/v1/plans/apercu")
    def preview_plan(request: Request, payload: dict = Body(...)) -> dict:
        return run(request, lambda conn, me: plans.preview(payload.get("parametres")), solo=True)

    @app.post("/api/v1/plans")
    def new_plan(request: Request, payload: dict = Body(...)) -> dict:
        return run(request, lambda conn, me: {"plan": plans.save(conn, me, payload)}, solo=True)

    @app.get("/api/v1/plans/{plan_id}")
    def get_plan(plan_id: int, request: Request) -> dict:
        return run(request, lambda conn, me: {"plan": plans.get(conn, me, plan_id)}, solo=True)

    @app.put("/api/v1/plans/{plan_id}")
    def edit_plan(plan_id: int, request: Request, payload: dict = Body(...)) -> dict:
        return run(request, lambda conn, me: {"plan": plans.update(conn, me, plan_id, payload)}, solo=True)

    @app.delete("/api/v1/plans/{plan_id}")
    def drop_plan(plan_id: int, request: Request) -> dict:
        return run(request, lambda conn, me: {"ok": plans.delete(conn, me, plan_id)}, solo=True)

    @app.post("/api/v1/plans/{plan_id}/semaines/{num}/envoi")
    def send_plan_week(plan_id: int, num: int, request: Request) -> dict:
        return run(request, lambda conn, me: plans.send_week(conn, me, plan_id, num), solo=True)

    @app.get("/api/v1/modeles")
    def list_templates(request: Request) -> dict:
        return run(request, lambda conn, me: {"modeles": club.templates(conn, me["id"])}, role="coach")

    @app.post("/api/v1/modeles")
    def new_template(request: Request, payload: dict = Body(...)) -> dict:
        return run(request, lambda conn, me: {"modeles": club.save_template(conn, me["id"], payload)}, role="coach")

    @app.put("/api/v1/modeles/{template_id}")
    def edit_template(template_id: int, request: Request, payload: dict = Body(...)) -> dict:
        return run(request, lambda conn, me: {"modeles": club.update_template(conn, me["id"], template_id, payload)},
                   role="coach")

    @app.get("/api/v1/niveaux")
    def get_levels(request: Request) -> dict:
        return run(request, lambda conn, me: club.level_page(conn, me["id"]), role="coach")

    @app.put("/api/v1/niveaux")
    def put_levels(request: Request, payload: dict = Body(...)) -> dict:
        return run(request, lambda conn, me: club.save_levels(conn, me["id"], payload), role="coach")

    @app.put("/api/v1/eleves/{student_id}/niveau")
    def put_student_level(student_id: int, request: Request, payload: dict = Body(...)) -> dict:
        return run(request, lambda conn, me: club.set_student_level(conn, me["id"], student_id, payload), role="coach")

    @app.put("/api/v1/eleves/{student_id}/prepa")
    def put_student_prep(student_id: int, request: Request, payload: dict = Body(...)) -> dict:
        return run(request, lambda conn, me: club.set_prep(conn, me["id"], student_id, payload), role="coach")

    @app.delete("/api/v1/modeles/{template_id}")
    def drop_template(template_id: int, request: Request) -> dict:
        return run(request, lambda conn, me: {"modeles": club.delete_template(conn, me["id"], template_id)},
                   role="coach")

    @app.get("/api/v1/notifications")
    def notification_settings(request: Request) -> dict:
        return run(request, lambda conn, me: notifs.page(conn, me), solo=True)

    @app.put("/api/v1/notifications")
    def notification_save(request: Request, payload: dict = Body(...)) -> dict:
        return run(request, lambda conn, me: notifs.save_settings(conn, me, payload), solo=True)

    @app.post("/api/v1/notifications/essai")
    def notification_test(request: Request, payload: dict | None = Body(None)) -> dict:
        return run(request, lambda conn, me: notifs.test(conn, me, payload), solo=True)

    @app.post("/api/v1/notifications/email/code")
    def notification_email_code(request: Request, payload: dict = Body(...)) -> dict:
        return run(request, lambda conn, me: notifs.email_code(conn, me, payload), solo=True)

    @app.post("/api/v1/notifications/email/verifier")
    def notification_email_verify(request: Request, payload: dict = Body(...)) -> dict:
        return run(request, lambda conn, me: notifs.email_verify(conn, me, payload), solo=True)

    @app.get("/api/v1/fils")
    def list_threads(request: Request) -> dict:
        return run(request, lambda conn, me: {"fils": club.threads(conn, me)})

    @app.get("/api/v1/fils/{thread}")
    def read_thread(thread: str, request: Request, apres: int = 0) -> dict:
        return run(request, lambda conn, me: club.read_thread(conn, me, thread, apres))

    @app.post("/api/v1/fils/{thread}")
    def write(thread: str, request: Request, payload: dict = Body(...)) -> dict:
        return run(request, lambda conn, me: {"message": club.post(conn, me, thread, payload.get("texte"))})

    @app.post("/api/v1/messages/{message_id}/epingle")
    def pin(message_id: int, request: Request, payload: dict = Body(...)) -> dict:
        def action(conn, me):
            club.pin(conn, me, message_id, bool(payload.get("epingle", True)))
            return {"ok": True}
        return run(request, action)

    @app.delete("/api/v1/messages/{message_id}")
    def erase(message_id: int, request: Request) -> dict:
        def action(conn, me):
            club.delete_message(conn, me, message_id)
            return {"ok": True}
        return run(request, action)

    @app.get("/api/v1/nouveautes")
    def news(request: Request) -> dict:
        """Relevé léger, toutes les minutes : non lus et repère des changements."""
        return run(request, lambda conn, me: {"non_lus": club.unread_total(conn, me),
                                              "repere": club.last_activity(conn, me)})

    # ------------------------------ séances sur la montre (Garmin, ou COROS : montres.py)
    def garmin_run(request: Request, action, *, role: str | None = None, solo: bool = False):
        with store.session() as conn:
            account, _ = current(request, conn, role=role, solo=solo)
            try:
                return action(conn, account)
            except garmin.GarminError as exc:
                raise HTTPException(exc.status, str(exc)) from None
            except store.RelayError as exc:
                raise refuse(exc) from None

    @app.get("/api/v1/garmin")
    def garmin_status(request: Request) -> dict:
        return garmin_run(request, lambda conn, me: montres.status(conn, me), solo=True)

    @app.post("/api/v1/garmin/relier")
    def garmin_link(request: Request) -> dict:
        # élève, compte sans coach, ou coach pour sa propre montre (un coach court aussi)
        return garmin_run(request, lambda conn, me: {"adresse": montres.authorize_url(conn, me["id"])}, solo=True)

    @app.post("/api/v1/garmin/envoyer")
    def garmin_send(request: Request, payload: dict = Body(...)) -> dict:
        proposal = payload.get("proposition")
        if not str(proposal).isdigit():
            raise HTTPException(400, "Séance inconnue.")
        return garmin_run(request, lambda conn, me: montres.student_send(conn, me, int(proposal), payload.get("vma_kmh")),
                          role="eleve")

    @app.post("/api/v1/garmin/perso")
    def garmin_personal(request: Request, payload: dict = Body(...)) -> dict:
        """Une séance que je me suis composée (renfo, semaine de mon plan…), sur ma montre : élève, compte sans coach
        ou coach pour lui-même."""
        return garmin_run(request, lambda conn, me: montres.personal_send(conn, me, payload), solo=True)

    @app.post("/api/v1/garmin/parcours")
    def garmin_course(request: Request, payload: dict = Body(...)) -> dict:
        """Un parcours du générateur, dans Garmin Connect et sur la montre (ou dans l'appli COROS)."""
        return garmin_run(request, lambda conn, me: montres.send_route(conn, me["id"], payload), solo=True)

    @app.delete("/api/v1/garmin/parcours/{key}")
    def garmin_course_remove(request: Request, key: str) -> dict:
        return garmin_run(request, lambda conn, me: montres.remove_route(conn, me["id"], key), solo=True)

    @app.put("/api/v1/garmin")
    def garmin_settings(request: Request, payload: dict = Body(...)) -> dict:
        def action(conn, me):
            montres.set_coach_allowed(conn, me["id"], bool(payload.get("coach_peut_envoyer")))
            return montres.status(conn, me)
        return garmin_run(request, action, role="eleve")

    @app.delete("/api/v1/garmin")
    def garmin_unlink(request: Request) -> dict:
        def action(conn, me):
            garmin.unlink(conn, me["id"])
            return garmin.status(conn, me)
        return garmin_run(request, action, solo=True)

    @app.post("/api/v1/garmin/coach")
    def garmin_coach_send(request: Request, payload: dict = Body(...)) -> dict:
        return garmin_run(request, lambda conn, me: montres.coach_send(conn, me, payload.get("propositions") or []),
                          role="coach")

    @app.get(garmin.CALLBACK_PATH, response_class=HTMLResponse)
    def garmin_return(state: str | None = None, code: str | None = None, error: str | None = None):
        """Retour de Garmin dans le navigateur de l'élève (après « Accepter » ou « Refuser »)."""
        with store.session() as conn:
            where, base = garmin.back_of(conn, state), hotes.domain()
            try:
                result = garmin.complete(conn, state, code, error)
            except garmin.GarminError as exc:
                result = {"ok": False, "titre": "Liaison avec Garmin impossible", "texte": str(exc)}
        # Parti de Foulée en ligne : on l'y ramène, à la page qu'il a quittée. Un refus, lui, s'explique d'abord ici
        home = f"https://app.{base}" if where and base else None
        if home and result["ok"]:
            return RedirectResponse(home + hotes.linked(where, "garmin"), status_code=303)
        response = HTMLResponse(garmin.page(result, f"{home}/{where}" if home else None), status_code=200 if result["ok"] else 400)
        response.headers["Content-Security-Policy"] = "default-src 'none'; style-src 'unsafe-inline'; img-src data:"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.put("/api/v1/garmin/donnees")
    def garmin_data_consent(request: Request, payload: dict = Body(...)) -> dict:
        """« Recevoir mes données Garmin » : sans cet accord, rien de ce que Garmin pousse n'est gardé."""
        def action(conn, me):
            garmin.set_data_consent(conn, me["id"], payload.get("accepte") is True)
            return garmin.status(conn, me)
        return garmin_run(request, action, role="eleve", solo=True)

    def garmin_process(data: dict) -> None:
        try:
            garmin_recus.process(data)
        except Exception:  # noqa: BLE001 — après la réponse : rien ne doit remonter, tout doit se voir dans le journal
            log.exception("Données Garmin non traitées")

    @app.post("/garmin/push/{kind}", include_in_schema=False)
    async def garmin_push(kind: str, request: Request, background: BackgroundTasks) -> JSONResponse:
        """Garmin pousse les données des coureurs reliés : 200 tout de suite, le traitement après la réponse
        (Garmin n'attend que 30 secondes, et relance sinon pendant 7 jours). Voir garmin_recus.py."""
        try:
            garmin_recus.check_sender(client_ip(request))
            data = garmin_recus.read_body(kind, await request.body())
        except garmin_recus.PushRefused as exc:
            return JSONResponse({"detail": str(exc)}, status_code=exc.status)
        background.add_task(garmin_process, data)
        return JSONResponse({"ok": True})

    @app.api_route("/{path:path}", methods=["GET", "POST", "PUT", "DELETE", "PATCH"], include_in_schema=False)
    def not_found(path: str) -> JSONResponse:
        return JSONResponse({"detail": "Introuvable."}, status_code=404)

    return app
