"""Administration → Sauvegardes → « Copie sur ton Google Drive » : relier le Drive de l'administrateur, recevoir la moitié de clé qui ferme,
envoyer tout de suite, défaire. Le travail est dans relais/copies.py ; la page, dans static/js/admin-drive.js.

Deux choses n'entrent jamais par ici : le secret de l'accès créé chez Google (« sudo foulee relais drive ») et la clé de secours, qui naît
dans le navigateur et n'en sort que vers le rangement de l'administrateur.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import RedirectResponse

from . import enligne_admin_code
from .enligne_compte import _admin
from .enligne_pages import origin
from .relais import cadenas, copies, drive, sauvegarde

log = logging.getLogger("foulee.enligne")

RETURN = "/admin/drive"                     # l'adresse à donner à Google : la changer couperait l'accès de ceux qui l'ont déjà posée
SECTION = "/admin#/sauvegardes"

_SAID: dict[int, dict] = {}                 # ce que la page dira au retour de Google, une fois


def _state(request: Request, account: dict) -> dict:
    known = drive.public()
    said = _SAID.pop(account["id"], None)
    return {"appli": known["client_id"], "projet": known["projet"], "retour": f"{origin(request)}{RETURN}", "relie": known["relie"],
            "compte": known["compte"], "cle": known["cle"], "etat": copies.state(), "nuits_ratees": copies.missed() if copies.ready() else 0,
            "travail": sauvegarde.job(), "garde": copies.KEEP, "prevenu": bool(copies.addresses()), **({"dit": said} if said else {})}


def _first(*, again: bool = False) -> None:
    """La première copie n'attend pas la nuit, ni celle qui avait échoué faute d'accès ; ``again`` : ni celle d'une clé neuve, qui n'ouvre
    pas les copies d'avant."""
    if copies.ready() and (again or copies.state().get("erreur") or not copies.state().get("dernier")):
        try:
            copies.start()
        except sauvegarde.BackupError:      # un autre travail en cours : l'horloge des sauvegardes s'en charge ensuite
            pass


def install(app: FastAPI) -> None:
    @app.get("/api/en-ligne/admin/drive")
    def read(request: Request) -> dict:
        return _state(request, _admin(request))

    @app.get("/api/en-ligne/admin/drive/nuits")
    def nights(request: Request) -> dict:
        """Ce qui est vraiment sur le Drive, demandé à Google."""
        _admin(request)
        try:
            with drive.briefly():
                return {"nuits": [{k: n[k] for k in ("nom", "le", "taille", "cle_actuelle")} for n in copies.nights()],
                        "garde": copies.KEEP, "place": drive.place(), "dossier": drive.folder().get("webViewLink")}
        except drive.DriveError as exc:
            return {"nuits": [], "garde": copies.KEEP, "erreur": {"message": str(exc), "lien": exc.link}}

    @app.put("/api/en-ligne/admin/drive/cle")
    def lock(request: Request, payload: dict) -> dict:
        account = _admin(request)
        before = drive.public()["cle"]
        try:
            copies.use_lock(str(payload.get("verrou") or ""))
        except cadenas.CadenasError as exc:
            raise HTTPException(400, str(exc)) from None
        log.info("Copie sur le Drive : %s clé de secours, par %s", "nouvelle" if before else "première", account["identifiant"])
        _first(again=True)
        return _state(request, account)

    @app.post("/api/en-ligne/admin/drive/relier")
    def begin(request: Request) -> dict:
        account = _admin(request)
        try:
            return {"adresse": drive.authorize(f"{origin(request)}{RETURN}", account["id"])}
        except drive.DriveError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.get(RETURN)
    def back(request: Request, code: str = "", state: str = "", error: str = ""):
        """De retour de Google. Tout message attend la page : cette adresse porte un code, elle ne s'affiche pas."""
        account = enligne_admin_code.visitor(request)
        if not isinstance(account, dict):
            return account
        if enligne_admin_code.device(request, account["id"]) is not None:
            _SAID[account["id"]] = _finish(account, code, state, error)
        return RedirectResponse(SECTION, status_code=303, headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})

    def _finish(account: dict, code: str, state: str, error: str) -> dict:
        if error:
            return {"bon": False, "texte": "Ton Drive n'est pas relié : tu as refusé, ou Google s'est arrêté en route.", "lien": None}
        try:
            with drive.briefly():
                drive.finish(state, code, account["id"])
        except drive.DriveError as exc:
            return {"bon": False, "texte": str(exc), "lien": exc.link}
        log.info("Google Drive relié par %s", account["identifiant"])
        _first()
        return {"bon": True, "texte": "Ton Google Drive est relié.", "lien": None}

    @app.post("/api/en-ligne/admin/drive/envoyer")
    def send(request: Request) -> dict:
        account = _admin(request)
        try:
            copies.start()
        except sauvegarde.BackupError as exc:
            raise HTTPException(400, str(exc)) from None
        return _state(request, account)

    @app.delete("/api/en-ligne/admin/drive")
    def unlink(request: Request) -> dict:
        account = _admin(request)
        with drive.briefly():
            drive.unlink()
        log.info("Google Drive délié par %s", account["identifiant"])
        return _state(request, account)
