"""Ce que montrent les tableaux de bord : le démarrage de l'interface, les courbes et les tuiles, les zones, les
objectifs, l'Accueil, « Ma séance du jour », les séances faites et les vues.
"""

from __future__ import annotations

import logging
import sqlite3
import sys
from datetime import date, timedelta
from typing import Any

from fastapi import Body, HTTPException, Request

from .. import (
    __version__,
    analysis,
    calendrier,
    club,
    coach,
    config,
    db,
    jour,
    logotheque,
    metrics,
    objectifs,
    partenaire,
    profile,
    reglages,
    renfo_catalogue,
    renfo_series,
    renfo,
    retours,
    schedule,
    updates,
    utilisateurs,
    vault,
    views,
)
from .. import sync as sync_module
from ..garmin import intraday
from ..garmin.client import GarminError
from ..parcours import passages
from ..strava import cache as strava_cache
from ..strava import client as strava_client
from ..strava import sync as strava_sync
from ..strava import vue as strava_vue
from ..withings import client as withings_client
from ..withings import vue as withings_vue
from .commun import STARTED_AT, Contexte, _day, _metric, _period, coach_call, update_dir


def install(ctx: Contexte) -> None:
    app, online, pills = ctx.app, ctx.online, ctx.pills

    # ------------------------------------------------------------- démarrage
    @app.get("/api/bootstrap")
    def bootstrap(request: Request) -> dict:
        if request.state.profil_requis:  # « Qui es-tu ? » : rien des données de personne
            return {"app": "Foulée", "version": __version__, "demo": config.is_demo(), "profil_requis": True,
                    "utilisateurs": utilisateurs.cards(), "acces": "local" if request.state.local else "reseau",
                    "machine": "pc" if config.is_desktop() else "serveur", "retours": retours.info(),
                    "demarre_le": STARTED_AT}
        me = request.state.profil
        with db.session() as conn:
            if online is not None:
                request.state.compte["prepare"](conn)  # en ligne : les réglages du club, au premier passage
            settings = db.get_settings(conn)
            sites = partenaire.resolve_sites(settings.get("sites_externes"))  # avant la logothèque : ses anciens logos y entrent
            data = {
                "app": "Foulée", "version": __version__, "demo": config.is_demo(),
                "aujourdhui": date.today().isoformat(),
                "metriques": metrics.catalog_json() + views.raw_metrics_in_use(conn), "sports": metrics.SPORTS,
                "tuiles": views.TILE_TYPES, "icones": views.ICONS, "periodes": views.PERIODES,
                "vues": views.list_views(conn), "seance_du_jour_a_proposer": views.day_offer(conn), "reglages": settings,
                "categories_tuiles": views.TILE_CATEGORIES, "categories_metriques": metrics.CATEGORIES,
                "objectif": analysis.objective(settings), "profil_fc": analysis.hr_profile(conn, settings),
                "club": club.summary(settings.get("club")), "club_licences": club.LICENCE_TYPES,
                "club_logo": club.logo_version(),  # repère du logo (pour l'adresse de l'image), ou None
                "logotheque": logotheque.listing(),  # logos au choix (club, application partenaire, sites), case de l'Accueil
                "renfo_options": renfo.options(),  # Réglages → Renfo : cibles, niveaux, matériel, jours
                "partenaire": partenaire.resolve(settings.get("partenaire")),
                "sites_externes": sites,
                "garmin_profil": analysis.garmin_profile(conn),
                "planning": schedule.describe(settings["horaires"]),
                "modeles_horaires": schedule.MODELES,
                "profil": {**(settings.get("profil") or {}), "prenom_affiche": ctx.first_name(request, conn, settings),
                           **profile.info(), "garmin": profile.garmin_identity(conn)["photo_url"] is not None},
                "synchro": sync_module.last_sync_info(conn), "cle": vault.has_key() or config.is_demo(),
                "connexions": pills(request, sync_module.connections(conn)),
                "dossier_donnees": str(config.data_dir()),
                "machine": "pc" if config.is_desktop() else "serveur",
                "acces": "local" if request.state.local else "reseau",
                "installation": updates.mode(),
                "application": app.state.quit is not None,
                "cle_refusee": sync_module.key_refused(conn),
                "withings": {"connecte": withings_client.connected(), "refus": withings_vue.refused(conn)},
                "strava": {"connecte": strava_client.connected() or (config.is_demo() and strava_cache.path().exists()),
                           "appli": strava_client.has_app(), "refus": strava_vue.refused(conn),
                           "seances": strava_sync.counts()["seules"] if strava_cache.path().exists() else 0},
                "calendrier": calendrier.status(conn),  # jamais le lien (secret), même masqué
                "coach": coach.light(conn),  # relais du club : rôle et nom, jamais le jeton
                "demarre_le": STARTED_AT,
                "maj": update_dir() is not None,
                "volumes": db.table_counts(conn),
                "premiere_date": conn.execute("SELECT MIN(date) AS d FROM daily").fetchone()["d"],
                "retours": retours.info(),
                "utilisateur": {"id": me["id"], "principal": bool(me.get("principal")), "code": bool(me.get("code")),
                                "claude": utilisateurs.claude_allowed(me)},
                "utilisateurs": utilisateurs.cards(me["id"]),
                "claude_possible": sys.platform in ("win32", "darwin"),
            }
            if online is not None:  # rien de la machine, ni des autres comptes
                data.update(request.state.compte["boot"](conn))
            return data

    # ------------------------------------------------------------ séries & co
    @app.get("/api/series")
    def get_series(metric: str, start: str | None = None, end: str | None = None, agg: str = "jour",
                   fn: str | None = None, sport: str | None = None, smooth: int = 0) -> dict:
        a, b = _period(start, end)
        sport = None if sport in (None, "", "tous") else sport
        with db.session(readonly=True, strava=True) as conn:
            data = analysis.series(conn, _metric(metric), a, b, agg, None if fn in (None, "", "auto") else fn,
                                   sport, smooth)
            data["sources"] = analysis.sources_for(conn, [metric], a, b, sport)
            return data

    @app.get("/api/kpi")
    def get_kpi(metric: str, as_of: str | None = None, baseline: int = 30, window: str | None = None) -> dict:
        day = analysis.to_date(as_of) if as_of else None
        with db.session(readonly=True, strava=True) as conn:
            data = analysis.kpi(conn, _metric(metric), day, baseline, None if window in (None, "", "auto") else window)
            end = day or date.today()
            data["sources"] = analysis.sources_for(conn, [metric], end - timedelta(days=max(7, baseline)), end)
            return data

    @app.get("/api/load")
    def get_load(start: str | None = None, end: str | None = None) -> dict:
        a, b = _period(start, end)
        with db.session(readonly=True, strava=True) as conn:
            data: dict[str, Any] = {key: analysis.series(conn, key, a, b)["points"]
                                    for key in ("ctl", "atl", "tsb", "acwr", "load_day")}
            data["sources"] = analysis.sources_for(conn, ["ctl"], a, b)
            return data

    @app.get("/api/zones")
    def get_zones(kind: str = "fc", start: str | None = None, end: str | None = None, group: str = "semaine",
                  sport: str | None = None) -> dict:
        a, b = _period(start, end)
        sport = None if sport in (None, "", "tous") else sport
        with db.session(readonly=True, strava=True) as conn:
            settings = db.get_settings(conn)
            data = analysis.zones(conn, kind, a, b, group, sport, settings)
            data["sources"] = analysis.sources_for(conn, [], a, b, sport, activities=True)
            return data

    @app.get("/api/calendar")
    def get_calendar(metric: str, start: str | None = None, end: str | None = None) -> dict:
        a, b = _period(start, end, 180)
        with db.session(readonly=True, strava=True) as conn:
            values = analysis.daily_values(conn, _metric(metric), a, b)
            sources = analysis.sources_for(conn, [metric], a, b)
        meta = metrics.get(metric)
        return {"metric": metric, "label": meta.label, "fmt": meta.fmt, "unit": meta.unit, "better": meta.better,
                "start": a.isoformat(), "end": b.isoformat(), "points": sorted(values.items()), "sources": sources}

    @app.get("/api/scatter")
    def get_scatter(x: str, y: str, start: str | None = None, end: str | None = None, lag: int = 0) -> dict:
        a, b = _period(start, end)
        with db.session(readonly=True, strava=True) as conn:
            data = analysis.scatter(conn, _metric(x), _metric(y), a, b, db.get_settings(conn), lag)
            data["sources"] = analysis.sources_for(conn, [x, y], a, b)
            return data

    @app.get("/api/shifts")
    def get_shifts(metrics_list: str = "", start: str | None = None, end: str | None = None,
                   weekdays: int = 1) -> dict:
        keys = [_metric(k) for k in metrics_list.split(",") if k]
        a, b = _period(start, end, 180)
        with db.session(readonly=True, strava=True) as conn:
            data = analysis.shift_compare(conn, keys, a, b, db.get_settings(conn), bool(weekdays))
            data["sources"] = analysis.sources_for(conn, keys, a, b)
            return data

    @app.get("/api/fast-laps")
    def get_fast_laps(start: str | None = None, end: str | None = None) -> dict:
        a, b = _period(start, end, 120)
        with db.session(readonly=True, strava=True) as conn:
            settings = db.get_settings(conn)
            data = analysis.fast_laps(conn, a, b, settings)
            data["sources"] = analysis.sources_for(conn, [], a, b, "pied", activities=True)
        data["objectif"] = analysis.objective(settings)
        return data

    @app.get("/api/objective")
    def get_objective() -> dict:
        with db.session(readonly=True) as conn:
            settings = db.get_settings(conn)
            data = analysis.objective(settings)
            data["secondaires"] = [g for g in (objectifs.describe(x, settings) for x in
                                               settings.get("objectifs_secondaires") or []) if g]
            return data

    # ----------------------------------------------------------- zones FC
    @app.get("/api/zones/montre")
    def watch_zones() -> dict:
        """Les zones FC de la montre (profil par profil), celles que Foulée utilise, et si le coach les voit."""
        with db.session(readonly=True) as conn:
            settings = db.get_settings(conn)
            hrp = analysis.hr_profile(conn, settings)
            config = settings.get("zones_fc") if isinstance(settings.get("zones_fc"), dict) else {}
            accord = coach.local_accord(conn) or {}
            return {"profils": analysis.garmin_zone_profiles(conn),
                    "foulee": {"methode": hrp["methode"], "profil_garmin": config.get("profil_garmin"),
                               "max": hrp["max"], "repos": hrp["rest"], "source_max": hrp["source_max"],
                               "planchers": hrp["floors"], "bornes": hrp["bornes"]},
                    "partage": {"coach": coach.student_side(conn), "zones": bool(accord.get("zones"))}}

    # ----------------------------------------------------------- objectifs
    @app.get("/api/objectifs")
    def get_goals() -> dict:
        with db.session(readonly=True) as conn:
            return objectifs.overview(conn, db.get_settings(conn))

    def _save_goals(change) -> dict:
        with db.session() as conn:
            try:
                patch = change(db.get_settings(conn))
                settings, _ = reglages.apply(conn, patch)
            except (objectifs.GoalError, reglages.SettingsError) as exc:
                raise HTTPException(400, str(exc)) from exc
            except LookupError as exc:
                raise HTTPException(404, str(exc)) from exc
            return {**objectifs.overview(conn, settings), "objectif": analysis.objective(settings),
                    "reglages": settings}

    @app.post("/api/objectifs")
    def add_goal(payload: dict = Body(...)) -> dict:
        """Nouvel objectif ; {"principal": true} pour en faire l'objectif principal."""
        return _save_goals(lambda s: objectifs.add(s, payload))

    @app.put("/api/objectifs/{goal_id}")
    def update_goal(goal_id: str, payload: dict = Body(...)) -> dict:
        return _save_goals(lambda s: objectifs.update(s, goal_id, payload))

    @app.delete("/api/objectifs/{goal_id}")
    def delete_goal(goal_id: str) -> dict:
        return _save_goals(lambda s: objectifs.remove(s, goal_id))

    @app.post("/api/objectifs/{goal_id}/principal")
    def promote_goal(goal_id: str) -> dict:
        return _save_goals(lambda s: objectifs.promote(s, goal_id))

    # -------------------------------------------------------------- accueil
    @app.get("/api/forme")
    def get_form(day: str | None = None) -> dict:
        when = _day(day) or date.today()
        with db.session(readonly=True, strava=True) as conn:
            data = analysis.day_form(conn, when, db.get_settings(conn))
            keys = [i.get("metric") for i in data.get("items") or data.get("signaux") or [] if isinstance(i, dict)]
            data["sources"] = analysis.sources_for(conn, [k for k in keys if k], when - timedelta(days=30), when)
            return data

    @app.get("/api/semaine")
    def get_week(day: str | None = None) -> dict:
        when = _day(day) or date.today()
        with db.session(readonly=True, strava=True) as conn:
            data = analysis.week_summary(conn, when, db.get_settings(conn))
            monday = when - timedelta(days=when.weekday())
            routes = passages.suivis(conn, monday, monday + timedelta(days=6))
            for one in data["jours"]:
                for run in one["seances"]:
                    run["parcours"] = routes.get(run["id"])
            data["sources"] = analysis.sources_for(conn, [], monday - timedelta(days=7), monday + timedelta(days=6),
                                                   activities=True)
            if data.get("plan"):
                data["sources"].append(calendrier.source(conn))
            return data

    @app.get("/api/calendrier")
    def get_planned(start: str | None = None, end: str | None = None) -> dict:
        """Calendrier d'entraînement sur une période : séances prévues et courses (avec leur état : fait, manqué,
        à venir), séances faites, bilan et prochaine course."""
        a, b = _period(start, end, 42)
        if (b - a).days > 400:
            raise HTTPException(400, "Période trop longue pour le calendrier (400 jours au plus).")
        with db.session(readonly=True, strava=True) as conn:
            rows, routes = analysis.fetch_activities(conn, a, b), passages.suivis(conn, a, b)
            settings = db.get_settings(conn)
            planned = objectifs.with_goals(conn, settings, calendrier.plan(conn, a, b, activities=rows), a, b)
            planned = [{**p, "renfo": renfo_catalogue.with_anim(p["renfo"])} if p.get("renfo") else p for p in planned]
            data = {
                **calendrier.status(conn), "debut": analysis.iso(a), "fin": analysis.iso(b),
                "evenements": planned, "bilan": calendrier.tally(planned),
                "seances": [{"id": r["id"], "date": r["date"], "heure": (r["start_local"] or "")[11:16] or None,
                             "sport": r["sport"], "sport_label": metrics.SPORTS.get(r["sport"], r["sport"]),
                             "nom": r["name"], "distance_km": round((r["distance_m"] or 0) / 1000, 1),
                             "duree": metrics.fmt_duration(r["duration_s"]), "d_plus": round(r["elev_gain_m"] or 0),
                             "source": r["source"], "parcours": routes.get(r["id"])} for r in rows],
                "sources": analysis.sources_for(conn, [], a, b, activities=True),
            }
            # la prochaine course : du calendrier, ou un objectif qui n'y est pas (à date égale, le calendrier a l'heure)
            data["prochaine_course"] = min((r for r in (data["prochaine_course"], objectifs.next_goal(settings)) if r),
                                           key=lambda r: r["date"], default=None)
            if data["lie"] or any(isinstance(p["id"], int) for p in planned):
                data["sources"].append(calendrier.source(conn))
            return data

    # ------------------------------------------- relier une séance faite au calendrier, à la main
    @app.get("/api/calendrier/liens")
    def get_calendar_links(seance: str) -> dict:
        """Les événements prévus autour de la séance faite (veille, jour, lendemain) et ceux qu'elle sert déjà."""
        with db.session() as conn:
            try:
                return calendrier.link_choices(conn, seance)
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from None

    def _share_links(conn) -> None:
        """Le coach voit le changement tout de suite, plutôt qu'à la prochaine synchro (au mieux : sans relais, rien)."""
        try:
            coach.exchange(conn)
        except Exception:  # noqa: BLE001 — le lien reste fait ; il partira avec la prochaine synchro
            logging.getLogger("foulee.web").info("Liens du calendrier : envoi au coach reporté", exc_info=True)

    @app.put("/api/calendrier/liens")
    def put_calendar_links(seance: str, payload: dict = Body(...)) -> dict:
        """Relie la séance faite aux événements cochés (un ou plusieurs) ; ceux que l'automatique lui donnait et
        qui ne sont plus cochés s'en détachent."""
        ids = payload.get("evenements")
        if not isinstance(ids, list) or not all(isinstance(i, int) for i in ids):
            raise HTTPException(400, "Liste d'événements illisible.")
        with db.session() as conn:
            try:
                linked = calendrier.set_links(conn, seance, ids)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from None
            conn.commit()
            _share_links(conn)
            return {"relies": linked, **calendrier.link_choices(conn, seance)}

    @app.delete("/api/calendrier/liens")
    def delete_calendar_links(seance: str) -> dict:
        """La séance revient à l'appariement automatique."""
        with db.session() as conn:
            calendrier.reset_links(conn, seance)
            conn.commit()
            _share_links(conn)
            try:
                return calendrier.link_choices(conn, seance)
            except ValueError as exc:
                raise HTTPException(404, str(exc)) from None

    @app.delete("/api/calendrier/evenements/{event_id}")
    def delete_missed_event(event_id: int) -> dict:
        """Retire du calendrier une séance manquée qui n'est plus prévue (annulée ou déplacée dans Garmin)."""
        with db.session() as conn:
            try:
                removed = calendrier.remove_missed(conn, event_id)
            except ValueError as exc:
                raise HTTPException(400, str(exc)) from None
            conn.commit()
            _share_links(conn)
            return {"retiree": removed}

    # ------------------------------------------------------- ma séance du jour
    @app.get("/api/jour")
    def get_today(day: str | None = None) -> dict:
        with db.session(readonly=True, strava=True) as conn:
            return {**jour.day_page(conn, db.get_settings(conn), _day(day) or date.today()),
                    "partage_ressenti": coach.shares_feeling(conn)}

    @app.get("/api/jour/meteo")
    def get_today_weather(day: str | None = None) -> dict:
        with db.session(strava=True) as conn:  # écriture : la prévision est gardée une heure
            return jour.weather_page(conn, db.get_settings(conn), _day(day) or date.today())

    @app.put("/api/jour/ressenti/{activity_id}")
    def put_feel(activity_id: str, payload: dict = Body(...)) -> dict:
        try:
            with db.session() as conn:
                feel = jour.save_feel(conn, activity_id, payload)
                conn.commit()                    # noté, quoi qu'il arrive ensuite chez son coach
                coach.share_feel(conn, activity_id)
                return {"ressenti": feel}
        except jour.DayError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.post("/api/jour/ressenti/{activity_id}/coach")
    def feel_to_coach(activity_id: str) -> dict:
        """Le ressenti de la séance, en message au coach (fil privé de l'élève)."""
        def action(conn):
            link = coach.status(conn)
            me = link.get("compte") or {}
            if not coach.student_side(conn) or not me.get("id"):
                raise coach.CoachError("Relie d'abord ton profil à ton coach (Réglages → Coach et élèves).", 409)
            coach.proxy(conn, "POST", f"fils/eleve-{int(me['id'])}", {"texte": jour.coach_text(conn, activity_id)},
                        student=True)
            jour.mark_sent(conn, activity_id)
            return {"envoye": True}
        try:
            return coach_call(action)
        except jour.DayError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.get("/api/allures")
    def get_paces(comparer: float | None = None, test: str | None = None) -> dict:
        with db.session(readonly=True) as conn:
            settings = db.get_settings(conn)
        data = analysis.paces_table(settings, comparer, test or None)
        if test and not data["test"]:
            raise HTTPException(400, "Temps du test illisible : de 2:00 à 59:59 (minutes:secondes).")
        return data

    @app.get("/api/allures/estimation")
    def get_vma_estimate(distance: float, temps: str) -> dict:
        """« Je ne connais pas ma VMA » : une valeur approchée, d'après un temps récent sur 5 ou 10 km."""
        seconds = analysis.parse_hms(f"{temps}:00" if temps.strip().isdigit() else temps)  # « 52 » : des minutes
        vma = analysis.estimate_vma(distance, seconds) if seconds else None
        if vma is None:
            low, high = analysis.VMA_RACES.get(distance, (12, 120))
            raise HTTPException(400, f"Donne ton temps en minutes et secondes, entre {low}:00 et {high}:00 "
                                     f"(par exemple {'24:30' if distance == 5 else '51:00'}).")
        return {"vma": vma}

    @app.get("/api/records")
    def get_records(start: str | None = None, end: str | None = None, sport: str | None = "pied") -> dict:
        with db.session(readonly=True) as conn:  # ceux que Garmin a mesurés, ou lus dans les courbes des séances COROS
            data = analysis.records(conn, _day(start), _day(end), None if sport in (None, "", "tous") else sport)
            seen = {r["source"] for r in conn.execute("SELECT DISTINCT source FROM activities WHERE extra LIKE '%best_%'")} or {"garmin"}
        data["sources"] = [{"cle": k, "nom": name, "appareils": []} for k, name in analysis.SOURCE_NAMES.items() if k in seen]
        return data

    @app.get("/api/renfo")
    def get_renfo(start: str | None = None, end: str | None = None, semaines: int = 12) -> dict:
        """Bilan du renfo sur la période : séances, muscles travaillés, exercices et leur progression."""
        a, b = _period(start, end, 30)
        with db.session(readonly=True, strava=True) as conn:
            data = renfo.period(conn, a, b, max(4, min(int(semaines), 52)), db.get_settings(conn))
            data["sources"] = analysis.sources_for(conn, [], a, b, ",".join(renfo.SPORTS), activities=True)
            return data

    @app.get("/api/journee")
    def get_day_detail(donnee: str = "body_battery", day: str | None = None) -> dict:
        if donnee not in intraday.KINDS:
            raise HTTPException(400, f"Donnée inconnue : {donnee}")
        with db.session() as conn:  # écriture : la réponse de Garmin est gardée pour la prochaine fois
            data = intraday.day_detail(conn, donnee, _day(day) or date.today())
        data["sources"] = [{"cle": "garmin", "nom": "Garmin", "appareils": []}]
        return data

    # ---------------------------------------------------------------- séances
    @app.get("/api/activities")
    def get_activities(start: str | None = None, end: str | None = None, sport: str | None = None,
                       search: str | None = None, limit: int = 50, offset: int = 0) -> list[dict]:
        a = analysis.to_date(start) if start else None
        b = analysis.to_date(end) if end else None
        with db.session(readonly=True, strava=True) as conn:
            return analysis.activities_list(conn, a, b, None if sport in (None, "", "tous") else sport, search,
                                            min(limit, 500), offset)

    @app.get("/api/activities/{activity_id}")
    def get_activity(activity_id: str, fetch: int = 1) -> dict:
        status = strava_status = None
        if activity_id.startswith("strava:"):
            # Séance Strava : son détail et ses courbes, demandés à Strava s'ils manquent (gardés 48 heures)
            strava_status = strava_sync.ensure_detail(activity_id) if fetch else None
        else:
            with db.session() as conn:
                row = conn.execute("SELECT has_streams FROM activities WHERE id = ?", (activity_id,)).fetchone()
                if not row:
                    raise HTTPException(404, "Séance introuvable")
                if fetch and row["has_streams"] == 0 and vault.has_key() and not config.is_demo():
                    from ..garmin.sync import ensure_streams

                    try:
                        status = ensure_streams(conn, activity_id)
                    except GarminError as exc:
                        status = f"téléchargement impossible : {exc}"
                try:  # séries de renfo d'un fichier reçu avant qu'on sache les lire
                    renfo_series.backfill(conn, activity_id)
                except sqlite3.OperationalError:  # base occupée : la prochaine synchro s'en charge
                    conn.rollback()
        with db.session(readonly=True, strava=True) as conn:
            detail = analysis.activity_detail(conn, activity_id, db.get_settings(conn))
            if detail is None:
                raise HTTPException(404, "Séance introuvable (une séance Strava n'est gardée que 48 heures après "
                                         "sa dernière synchro)." if activity_id.startswith("strava:") else
                                    "Séance introuvable")
            strava_vue.annotate(conn, detail)
            detail["parcours"] = passages.suivis(conn, date.min, date.max, activity_id).get(activity_id)
            detail["sources"] = [{"cle": detail["source"], "nom": analysis.SOURCE_NAMES.get(detail["source"], ""),
                                  "appareils": [detail["appareil"]] if detail.get("appareil") else []}]
        detail["telechargement"] = status
        detail["strava_message"] = strava_status
        return detail

    @app.get("/api/activities/{activity_id}/streams")
    def get_streams(activity_id: str, max_points: int = 1500) -> dict:
        with db.session(readonly=True, strava=True) as conn:
            data = analysis.activity_streams(conn, activity_id, max(100, min(max_points, 6000)))
        if data is None and activity_id.startswith("strava:"):
            data = strava_sync.polyline_streams(activity_id)  # le tracé résumé de Strava, sans aucun appel
        if data is None:
            raise HTTPException(404, "Pas de courbes pour cette séance")
        return data

    # ------------------------------------------------------------------ vues
    @app.get("/api/views")
    def get_views() -> list[dict]:
        with db.session(readonly=True) as conn:
            return views.list_views(conn)

    @app.post("/api/views")
    def create_view(payload: dict = Body(...)) -> dict:
        with db.session() as conn:
            view_id = payload.get("id") or views.slugify(payload.get("name", "vue"))
            base, n = view_id, 2
            while conn.execute("SELECT 1 FROM views WHERE id = ?", (view_id,)).fetchone():
                view_id, n = f"{base}-{n}", n + 1
            return views.save_view(conn, view_id, payload.get("name", "Nouvelle vue"), payload.get("spec") or {},
                                   payload.get("icon"))

    @app.put("/api/views/{view_id}")
    def update_view(view_id: str, payload: dict = Body(...)) -> dict:
        with db.session() as conn:
            return views.save_view(conn, view_id, payload.get("name", "Vue"), payload.get("spec") or {},
                                   payload.get("icon"))

    @app.delete("/api/views/{view_id}")
    def remove_view(view_id: str) -> dict:
        with db.session() as conn:
            return {"supprimee": views.delete_view(conn, view_id)}

    @app.post("/api/views/reorder")
    def reorder(payload: dict = Body(...)) -> dict:
        with db.session() as conn:
            views.reorder_views(conn, [str(i) for i in payload.get("ids", [])])
            return {"ok": True}

    @app.post("/api/views/seance-du-jour")
    def answer_day_offer(payload: dict = Body(...)) -> list[dict]:
        """« Ajouter ta séance du jour en haut de ton Accueil ? » : oui ou non, la question ne revient pas."""
        with db.session() as conn:
            views.settle_day(conn, payload.get("ajouter") is True)
            return views.list_views(conn)

    @app.post("/api/views/reset")
    def reset_views() -> list[dict]:
        with db.session() as conn:
            views.reset_default_views(conn)
            return views.list_views(conn)
