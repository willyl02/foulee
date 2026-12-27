"""Le générateur de parcours (dossier parcours/) : la recherche, les zones, les parcours gardés."""

from __future__ import annotations

import sqlite3
import unicodedata
from datetime import date
from urllib.parse import quote

import requests
from fastapi import Body, HTTPException
from fastapi.responses import Response

from .. import coach, config, db, sync, utilisateurs
from ..garmin import sync as garmin_sync
from ..parcours import (
    adresse,
    alentours,
    allure,
    conditions,
    explorer,
    fraicheur,
    importer,
    mes_parcours,
    moteur,
    page,
    passages,
    prets,
    recettes,
    recherches,
    tracer,
    zones,
)
from ..parcours.demande import NEW
from ..parcours.moteur import MoteurArrete, ParcoursError
from .commun import BUSY_DB, Contexte, coach_call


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


def day_of(raw) -> date:
    try:
        return date.fromisoformat(str(raw))
    except ValueError:
        raise HTTPException(400, "Cette date est illisible.") from None


def gpx_file(trace: moteur.Trace, name: str) -> Response:
    file = mes_parcours.file_name(name, "gpx")
    plain = unicodedata.normalize("NFKD", file).encode("ascii", "ignore").decode()   # pour ce qui ne lit pas filename*
    return Response(mes_parcours.gpx(trace, name), media_type="application/gpx+xml", headers={
        "Content-Disposition": f"attachment; filename=\"{plain}\"; filename*=UTF-8''{quote(file)}"})


def install(ctx: Contexte) -> None:
    app = ctx.app

    def owner() -> str:
        """À qui est la recherche : le profil de la requête (en ligne, l'espace du compte)."""
        return (config.current_profile() or {}).get("id") or utilisateurs.current()["id"]

    @app.get("/api/parcours")
    def parcours_page() -> dict:
        engine = moteur.actuel()

        def action(conn):
            out = page.page(conn)
            return {**out, "prets": prets.liste(conn, out["seances"]), "preparer": db.get_settings(conn).get(prets.SETTING) is not False}
        return {**run(action), "moteur": {"installe": engine is not None, "repond": bool(engine and engine.repond())}}

    # ---------------------------------------------------------------- la recherche
    @app.post("/api/parcours/recherche")
    def parcours_search(payload: dict = Body(...)) -> dict:
        def action(conn):
            # « Celui-là, mais… » part d'un parcours : ses réglages à lui ne remplacent pas ceux de la page
            base = mes_parcours.read_trace(payload["base"]) if payload.get("base") else None
            wanted = page.demande(conn, payload) if base else page.read_request(conn, payload)
            engine = moteur.actuel()
            if engine is None:
                raise MoteurArrete()
            fraicheur.update(conn)
            again = payload.get("encore") is True
            ready = payload.get("pret") if again else None               # « Encore », sur ceux préparés la veille
            seen = prets.traces(conn, day_of(ready.get("jour")), ready.get("seance")) if isinstance(ready, dict) else ()
            known = fraicheur.Carte(conn)
            if payload.get("explorer") is True:          # « Un parcours qui en découvre » : neuf veut dire jamais couru
                explorer.update(conn)
                zone = {"contour": wanted.zone, "interdits": wanted.interdits}
                known = explorer.Carte(conn, zone, alentours.carreaux(wanted.zone))
                wanted.nouveaute, wanted.decouvrir = NEW, True
            recherches.lancer(owner(), wanted, engine, known, encore=again, montres=seen, base=base, mais=str(payload.get("mais") or ""))
        run(action)
        return recherches.etat(owner())

    @app.get("/api/parcours/recherche")
    def parcours_search_state() -> dict:
        return recherches.etat(owner())

    @app.put("/api/parcours/recherche")
    def parcours_search_close(payload: dict = Body(...)) -> dict:
        """« Fermer » les propositions, ou « Les remettre »."""
        recherches.fermer(owner(), payload.get("ferme") is True)
        return recherches.etat(owner())

    @app.get("/api/parcours/adresse")
    def parcours_address(q: str = "", lat: float | None = None, lon: float | None = None) -> list[dict]:
        try:
            return adresse.chercher(q, (lat, lon) if lat is not None and lon is not None else None)
        except (OSError, ValueError, requests.RequestException):
            raise HTTPException(502, "La recherche d'adresse ne répond pas : touche plutôt la carte.") from None

    @app.post("/api/parcours/troncons")
    def parcours_legs(payload: dict = Body(...)) -> dict:
        """Des bouts de tracé à la main : la page n'envoie que ceux qu'un geste a changés."""
        engine = moteur.actuel()
        try:
            return {"troncons": tracer.legs(payload.get("troncons"), engine)}
        except MoteurArrete as exc:
            raise HTTPException(503, str(exc)) from None
        except ParcoursError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.post("/api/parcours/tirer")
    def parcours_pull(payload: dict = Body(...)) -> dict:
        """Le tracé pris par la main et tiré vers une autre route : seul ce qui est près d'elle change."""
        engine = moteur.actuel()
        try:
            return tracer.pull(payload, engine)
        except MoteurArrete as exc:
            raise HTTPException(503, str(exc)) from None
        except ParcoursError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.get("/api/parcours/conditions")
    def parcours_conditions(lat: float | None = None, lon: float | None = None, jour: str = "", heure: int | None = None,
                            minutes: int | None = None) -> dict:
        """Nuit, boue, chasse… pour cette sortie-là : ce que la page propose de cocher."""
        day = day_of(jour) if jour else None
        if (heure is not None and not 0 <= heure <= 23) or (minutes is not None and not 1 <= minutes <= 1440):
            raise HTTPException(400, "Cette heure est illisible.")
        place = (lat, lon) if lat is not None and lon is not None and abs(lat) <= 85 and abs(lon) <= 180 else None
        return run(lambda conn: conditions.conditions(conn, db.get_settings(conn), place, day, heure, minutes))

    @app.get("/api/parcours/prets/{jour}")
    def parcours_ready(jour: str, seance: str = "") -> dict:
        """Les parcours préparés la veille pour la séance de ce jour-là."""
        found = run(lambda conn: prets.ouvrir(conn, day_of(jour), seance), readonly=True)
        if found is None:
            raise HTTPException(404, "Rien n'est prêt pour ce jour-là.")
        return found

    # ---------------------------------------------------------------- les alentours, d'après OpenStreetMap
    def ground(conn, zone_id: str) -> tuple[dict, list]:
        zone = next((z for z in zones.liste(conn) if z["id"] == zone_id), None)
        if zone is None:
            raise HTTPException(404, "Cette zone n'existe plus.")
        return zone, alentours.carreaux(zone["contour"])

    @app.get("/api/parcours/alentours")
    def parcours_around(zone: str) -> dict:
        """L'eau, les toilettes, les points de vue de la zone, et la part de ses chemins déjà courus. La première fois, la lecture
        prend une minute en tâche de fond : la page redemande tant que « attente » est vrai."""
        def action(conn):
            here, tiles = ground(conn, zone)
            alentours.demander(tiles)
            state, seen = alentours.etat(tiles), explorer.update(conn)
            full = state["faits"] == state["total"]
            return {**state, "attente": state["attente"] or (full and not seen), "points": alentours.points(tiles, here["contour"]),
                    "bilan": explorer.bilan(conn, here, tiles) if full and seen else None}
        return run(action)

    @app.get("/api/parcours/explorer")
    def parcours_explore(zone: str) -> dict:
        """Par où je suis passé, sortie par sortie, et les chemins de la zone qui m'attendent. Et combien de sorties n'ont pas leur
        trace ; ``reprise`` : avec ma clé Garmin, la demander est « possible », ou déjà « en_route »."""
        def action(conn):
            missing, days = explorer.sans_trace(conn), int(db.get_settings(conn).get("fit_auto_jours") or 0)
            able = missing and sync.key_ready(conn)
            return {**explorer.carte(conn, *ground(conn, zone)), "sans_trace": missing,
                    "reprise": ("en_route" if days >= garmin_sync.ALWAYS else "possible") if able else None}
        return run(action)

    # ---------------------------------------------------------------- mes lieux, mes recettes
    @app.put("/api/parcours/lieux")
    def parcours_place_save(payload: dict = Body(...)) -> list[dict]:
        return run(lambda conn: recettes.garder_lieu(conn, payload))

    @app.delete("/api/parcours/lieux/{place_id}")
    def parcours_place_delete(place_id: str) -> list[dict]:
        return run(lambda conn: recettes.enlever_lieu(conn, place_id))

    @app.put("/api/parcours/recettes")
    def parcours_recipe_save(payload: dict = Body(...)) -> list[dict]:
        return run(lambda conn: recettes.garder_recette(conn, payload))

    @app.delete("/api/parcours/recettes/{recipe_id}")
    def parcours_recipe_delete(recipe_id: str) -> list[dict]:
        return run(lambda conn: recettes.enlever_recette(conn, recipe_id))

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
        def action(conn):
            item = kept(conn, route_id)
            if item["envoi"]:                        # il quitte aussi la montre ; Garmin muet n'empêche pas de l'effacer ici
                try:
                    coach.garmin_course_remove(conn, route_id)
                except coach.CoachError:
                    pass
            mes_parcours.delete(conn, route_id)
        run(action)
        return {"ok": True}

    @app.get("/api/parcours/mes/{route_id}/passages")
    def parcours_runs(route_id: str) -> dict:
        """Chaque fois que je l'ai couru : le temps, l'allure et le cœur."""
        def action(conn):
            kept(conn, route_id)
            done = passages.update(conn, [route_id], budget_s=8)
            return {"passages": passages.liste(conn, route_id), "complet": done}
        return run(action)

    @app.get("/api/parcours/passages")
    def parcours_runs_all() -> dict:
        """Pour la liste : combien de fois chacun a été couru."""
        def action(conn):
            done = passages.update(conn)
            return {"parcours": passages.resume(conn), "complet": done}
        return run(action)

    # d'ailleurs : un fichier GPX, ou une de mes sorties
    @app.post("/api/parcours/importer")
    def parcours_import(payload: dict = Body(...)) -> dict:
        def action(conn):
            if payload.get("activite"):
                return "sortie", *importer.lire_sortie(conn, payload["activite"])
            return "gpx", *importer.lire_gpx(payload.get("gpx"))
        source, name, points = run(action, readonly=True)
        try:
            trace = importer.reconnaitre(points, moteur.actuel())
        except ParcoursError as exc:
            raise HTTPException(400, str(exc)) from None
        return recherches.montrer(trace, nom=name, source=source)

    @app.post("/api/parcours/allures")
    def parcours_paces(payload: dict = Body(...)) -> list[dict]:
        """Le plan d'allure d'un parcours pour un temps visé, kilomètre par kilomètre."""
        def action(conn):
            seconds = page._number(payload.get("secondes"), 60, 360_000, "Temps visé")
            return allure.splits(mes_parcours.read_trace(payload).points, allure.courbe(conn), seconds)
        return run(action, readonly=True)

    # à une date : attaché à la séance de course de ce jour-là, ou en sortie à part dans le calendrier
    @app.get("/api/parcours/seances")
    def parcours_sessions(jour: str) -> list[dict]:
        return run(lambda conn: mes_parcours.sessions(conn, jour), readonly=True)

    @app.put("/api/parcours/mes/{route_id}/date")
    def parcours_plan(route_id: str, payload: dict = Body(...)) -> dict:
        if payload.get("date"):
            return run(lambda conn: mes_parcours.plan(conn, route_id, payload["date"], payload.get("seance") or None))
        return run(lambda conn: mes_parcours.unplan(conn, route_id))

    # sur la montre, par le relais du club (Courses API de Garmin)
    @app.post("/api/parcours/mes/{route_id}/montre")
    def parcours_watch(route_id: str) -> dict:
        def action(conn):
            item = kept(conn, route_id)
            sent = coach.garmin_course(conn, {
                "cle": item["id"], "nom": item["nom"], "sport": mes_parcours.sport_of(item["mesures"]),
                "points": item["points"], "dplus": item["mesures"]["dplus"], "dmoins": item["mesures"]["dmoins"]})
            if sent.get("envoi"):
                mes_parcours.sent(conn, route_id, sent["envoi"])
            return sent
        return coach_call(action)

    @app.delete("/api/parcours/mes/{route_id}/montre")
    def parcours_unwatch(route_id: str) -> dict:
        def action(conn):
            out = coach.garmin_course_remove(conn, route_id)
            mes_parcours.sent(conn, route_id, None)
            return out
        return coach_call(action)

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
