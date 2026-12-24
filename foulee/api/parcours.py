"""Le générateur de parcours (dossier parcours/) : la recherche, les zones, les parcours gardés."""

from __future__ import annotations

import sqlite3
from urllib.parse import quote

import requests
from fastapi import Body, HTTPException, Request
from fastapi.responses import Response

from .. import config, db, utilisateurs
from ..parcours import adresse, fraicheur, mes_parcours, moteur, page, recherches, zones
from ..parcours.moteur import MoteurArrete, ParcoursError
from .commun import BUSY_DB, Contexte


def run(action, readonly: bool = False):
    try:
        with db.session(readonly=readonly) as conn:
            return action(conn)
    except MoteurArrete as exc:
        raise HTTPException(503, str(exc)) from None
    except recherches.DejaEnCours as exc:
        raise HTTPException(409, str(exc)) from None
    except ParcoursError as exc:
        raise HTTPException(400, str(exc)) from None
    except sqlite3.OperationalError:
        raise HTTPException(503, BUSY_DB) from None


def gpx_file(trace: moteur.Trace, name: str) -> Response:
    file = mes_parcours.file_name(name, "gpx")
    return Response(mes_parcours.gpx(trace, name), media_type="application/gpx+xml", headers={
        "Content-Disposition": f"attachment; filename=\"parcours.gpx\"; filename*=UTF-8''{quote(file, safe=' ')}"})


def install(ctx: Contexte) -> None:
    app = ctx.app

    def owner() -> str:
        """À qui est la recherche : le profil de la requête (en ligne, l'espace du compte)."""
        return (config.current_profile() or {}).get("id") or utilisateurs.current()["id"]

    @app.get("/api/parcours")
    def parcours_page() -> dict:
        engine = moteur.actuel()
        return {**run(page.page), "moteur": {"installe": engine is not None, "repond": bool(engine and engine.repond())}}

    # ---------------------------------------------------------------- la recherche
    @app.post("/api/parcours/recherche")
    def parcours_search(payload: dict = Body(...)) -> dict:
        def action(conn):
            wanted = page.read_request(conn, payload)
            engine = moteur.actuel()
            if engine is None:
                raise MoteurArrete()
            fraicheur.update(conn)
            recherches.lancer(owner(), wanted, engine, fraicheur.Carte(conn), encore=payload.get("encore") is True)
        run(action)
        return recherches.etat(owner())

    @app.get("/api/parcours/recherche")
    def parcours_search_state() -> dict:
        return recherches.etat(owner())

    @app.get("/api/parcours/adresse")
    def parcours_address(q: str = "", lat: float | None = None, lon: float | None = None) -> list[dict]:
        try:
            return adresse.chercher(q, (lat, lon) if lat is not None and lon is not None else None)
        except (OSError, ValueError, requests.RequestException):
            raise HTTPException(502, "La recherche d'adresse ne répond pas : touche plutôt la carte.") from None

    # ---------------------------------------------------------------- zones et endroits à éviter
    @app.put("/api/parcours/zones")
    def parcours_zone_save(payload: dict = Body(...)) -> dict:
        return run(lambda conn: zones.save(conn, payload))

    @app.delete("/api/parcours/zones/{zone_id}")
    def parcours_zone_delete(zone_id: str) -> dict:
        run(lambda conn: zones.delete(conn, zone_id))
        return {"ok": True}

    @app.post("/api/parcours/evites")
    def parcours_avoid(payload: dict = Body(...)) -> dict:
        return run(lambda conn: zones.avoid(conn, payload.get("lat"), payload.get("lon")))

    @app.delete("/api/parcours/evites/{place_id}")
    def parcours_allow(place_id: str) -> dict:
        run(lambda conn: zones.allow(conn, place_id))
        return {"ok": True}

    # ---------------------------------------------------------------- mes parcours
    def kept(conn, route_id: str) -> dict:
        try:
            return mes_parcours.get(conn, route_id)
        except ParcoursError as exc:
            raise HTTPException(404, str(exc)) from None

    @app.post("/api/parcours/mes")
    def parcours_keep(payload: dict = Body(...)) -> dict:
        return run(lambda conn: mes_parcours.save(conn, {k: v for k, v in payload.items() if k != "id"}))

    @app.get("/api/parcours/mes/{route_id}")
    def parcours_kept(route_id: str) -> dict:
        return run(lambda conn: kept(conn, route_id), readonly=True)

    @app.put("/api/parcours/mes/{route_id}")
    def parcours_change(route_id: str, payload: dict = Body(...)) -> dict:
        def action(conn):
            kept(conn, route_id)
            return mes_parcours.save(conn, {**payload, "id": route_id})
        return run(action)

    @app.delete("/api/parcours/mes/{route_id}")
    def parcours_forget(route_id: str) -> dict:
        run(lambda conn: mes_parcours.delete(conn, route_id))
        return {"ok": True}

    @app.get("/api/parcours/mes/{route_id}/gpx")
    def parcours_kept_gpx(route_id: str) -> Response:
        item = run(lambda conn: kept(conn, route_id), readonly=True)
        return gpx_file(moteur.Trace([tuple(p) for p in item["points"]], item["sol"]), item["nom"])

    @app.post("/api/parcours/gpx")
    def parcours_gpx(payload: dict = Body(...)) -> Response:
        """Le GPX d'une proposition ou d'un tracé pas encore gardé."""
        try:
            return gpx_file(mes_parcours.read_trace(payload), str(payload.get("nom") or "Parcours Foulée")[:80])
        except ParcoursError as exc:
            raise HTTPException(400, str(exc)) from None
