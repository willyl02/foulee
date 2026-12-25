"""« M'avertir sur ce téléphone » (Foulée en ligne, Réglages → Notifications) : l'appareil s'abonne, s'essaie, se retire. L'envoi est
dans relais/push.py ; ce que fait le navigateur, dans static/js/avertir.js et static/sw.js."""

from __future__ import annotations

import sqlite3

from fastapi import Body, FastAPI, HTTPException, Request

from .enligne_admin_code import device_name
from .enligne_compte import _need
from .enligne_pages import origin
from .relais import notifs, push, store

ADDRESS = "/api/en-ligne/push"


def here(conn: sqlite3.Connection, account: dict) -> dict:
    """La clé avec laquelle s'abonner, et la fin de l'adresse déjà connue pour ce navigateur : si la sienne a changé, ou s'il l'a
    perdue, il se réabonne tout seul en ouvrant Foulée."""
    mine = push.devices(conn, account["id"], account["session"])
    return {"cle": push.public_key(), "ici": mine[0]["adresse"][-24:] if mine else None}


def state(conn: sqlite3.Connection, account: dict) -> dict:
    return {**here(conn, account), "appareils": [
        {"id": row["id"], "nom": row["appareil"], "cree_le": row["cree_le"], "vu_le": row["vu_le"], "ici": row["session"] == account["session"]}
        for row in push.devices(conn, account["id"])]}


def install(app: FastAPI) -> None:
    @app.get(ADDRESS)
    def show(request: Request) -> dict:
        account = _need(request)
        with store.session() as conn:
            return state(conn, account)

    @app.post(ADDRESS)
    def subscribe(request: Request, payload: dict = Body(...)) -> dict:  # noqa: B008
        account = _need(request)
        with store.session() as conn:
            try:
                push.subscribe(conn, account["id"], account["session"], payload, name=device_name(request.headers.get("user-agent") or ""),
                               site=origin(request))
            except store.RelayError as exc:
                raise HTTPException(400, str(exc)) from None
            return state(conn, account)

    @app.delete(ADDRESS)
    def leave(request: Request) -> dict:
        account = _need(request)
        with store.session() as conn:
            others = push.forget(conn, account["id"], session=account["session"])
            return {**state(conn, account), "reste": others or 0}

    @app.delete(f"{ADDRESS}/{{device}}")
    def remove(request: Request, device: int) -> dict:
        account = _need(request)
        with store.session() as conn:
            if push.forget(conn, account["id"], device=device) is None:
                raise HTTPException(404, "Cet appareil n'est plus dans la liste.")
            return state(conn, account)

    @app.post(f"{ADDRESS}/essai")
    def trial(request: Request) -> dict:
        account = _need(request)
        with store.session() as conn:
            try:
                notifs.test_device(conn, account["id"], account["session"])
            except store.RelayError as exc:
                raise HTTPException(400, str(exc)) from None
        return {"ok": True}
