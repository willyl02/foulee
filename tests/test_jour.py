"""« Ma séance du jour » (0.8.2) : verdict en une phrase, créneau selon le poste et la météo, ressenti pour le coach."""

import json
from datetime import date, datetime

from fastapi.testclient import TestClient

from foulee import calendrier, db, jour, reglages, views
from foulee.web import create_app

MORNING = {"debut": "05:00", "fin": "13:00", "nom": "Matin"}


def _hours(rain_until=10, dark_from=18):
    return [{"heure": h, "temp": 9, "ressentie": 7, "pluie_pct": 70 if 7 <= h <= rain_until else 5, "pluie_mm": 0,
             "vent": 10, "code": 61 if 7 <= h <= rain_until else 1, "jour": 8 <= h < dark_from} for h in range(24)]


def test_advice_in_one_sentence():
    hard = [{"blocs": [{"genre": "corps", "pct_vma": 95}]}]
    assert jour.advice("bon", hard)["niveau"] == "feu"
    assert jour.advice("moyen", hard)["texte"].startswith("Fais la séance, mais garde de la marge")
    assert jour.advice("alerte", hard)["titre"] == "Allège la séance" and "footing facile" in jour.advice("alerte", hard)["texte"]
    assert jour.advice("alerte", [])["titre"] == "Journée facile"
    assert jour.advice(None, [])["niveau"] is None


def test_race_day_is_not_a_session_to_postpone():
    """« Allège la séance, ou décale-la à demain » le matin d'une course : non."""
    race = [{"type": "course", "titre": "10 km de la ville"}]
    for verdict in ("bon", "moyen", "alerte", None):
        said = jour.advice(verdict, race)
        assert said["titre"] == "C'est le jour de ta course" and "demain" not in said["texte"] and said["niveau"] != "repos"
    assert jour.advice("bon", race)["niveau"] == "feu" and "prudemment" in jour.advice("alerte", race)["texte"]
    assert jour.advice("bon", [], done=1)["niveau"] == "fait"


def test_best_slot_follows_the_shift_the_rain_and_the_daylight():
    day = date(2026, 11, 21)
    before = datetime(2026, 11, 21, 6, 0)
    # poste du matin (5 h – 13 h) : après, à 14 h (une heure pour rentrer), au sec et de jour
    slot = jour.best_slot(MORNING, _hours(), 50, now=before, day=day)
    assert slot["debut"] == "14:00" and "après ton poste (05:00–13:00)" in slot["raison"]
    assert "sans pluie annoncée" in slot["raison"]
    # repos, mais pluie le matin : l'après-midi
    assert jour.best_slot({"debut": None, "fin": None}, _hours(rain_until=12), 60, now=before, day=day)["debut"] == "13:00"
    # 1 h 30 prévue : deux heures d'affilée
    long = jour.best_slot(MORNING, _hours(), 90, now=before, day=day)
    assert (long["debut"], long["fin"]) == ("14:00", "16:00")
    # le soir même, les heures passées ne comptent plus, et la nuit se dit
    late = jour.best_slot(MORNING, _hours(), 40, now=datetime(2026, 11, 21, 18, 40), day=day)
    assert late["debut"] == "19:00" and "à la frontale" in late["raison"]
    # sans météo : le premier moment libre après le poste
    assert jour.best_slot(MORNING, None, 40, now=before, day=day)["debut"] == "14:00"
    # poste de nuit (21 h – 5 h) : pas de créneau de 20 h à 6 h
    night = jour.best_slot({"debut": "21:00", "fin": "05:00"}, _hours(), 40, now=before, day=day)
    assert 6 <= int(night["debut"][:2]) < 20


def test_weather_is_rounded_cached_and_survives_offline(monkeypatch):
    calls = []

    def forecast(lat, lon):
        calls.append((lat, lon))
        times = [f"2026-11-21T{h:02d}:00" for h in range(24)]
        return {"hourly": {"time": times, "temperature_2m": [9] * 24, "apparent_temperature": [7] * 24,
                           "precipitation_probability": [10] * 24, "precipitation": [0] * 24,
                           "wind_speed_10m": [8] * 24, "weather_code": [1] * 24, "is_day": [1] * 24}}

    monkeypatch.setattr(jour, "_forecast", forecast)
    monkeypatch.setattr(jour, "_place", lambda conn: (49.0, 3.4))
    with db.session() as conn:
        first = jour.weather(conn, date(2026, 11, 21))
        again = jour.weather(conn, date(2026, 11, 21))
    assert len(first["heures"]) == 24 and first == again and calls == [(49.0, 3.4)]  # une heure de cache
    with db.session() as conn:
        db.set_meta(conn, jour.CACHE_KEY, json.dumps({**json.loads(db.get_meta(conn, jour.CACHE_KEY)), "le": "2020-01-01T00:00:00"}))

    def offline(lat, lon):
        raise jour.requests.ConnectionError("hors ligne")

    monkeypatch.setattr(jour, "_forecast", offline)
    with db.session() as conn:
        assert jour.weather(conn, date(2026, 11, 21))["heures"][0]["temp"] == 9  # la dernière lue
    monkeypatch.setattr(jour, "_place", lambda conn: None)
    with db.session() as conn:
        assert jour.weather(conn, date(2026, 11, 21)) is None


def test_day_page_feel_and_coach_text():
    client = TestClient(create_app())
    headers = {"X-Foulee": "1"}
    page = client.get("/api/jour").json()
    assert page["prevues"] == [] and page["faites"] == [] and page["conseil"]["titre"]
    with db.session() as conn:
        conn.execute("INSERT INTO activities(id, source, source_id, date, start_local, sport, name, duration_s, moving_s, "
                     "distance_m, avg_speed, avg_hr) VALUES ('garmin:1', 'garmin', '1', ?, ?, 'course', 'Seuil 3 × 10', "
                     "3420, 3400, 12400, 3.65, 158)", (date.today().isoformat(), f"{date.today().isoformat()} 18:00:00"))
    page = client.get("/api/jour").json()
    (done,) = page["faites"]
    assert done["allure"] == "4:34 /km" and done["fc_moy"] == 158 and done["heure"] == "18:00"
    assert page["conseil"]["niveau"] == "fait"  # la séance faite, on ne dit plus « Vas-y »
    assert jour.advice("moyen", [{"blocs": []}], done=1)["niveau"] == "doucement"  # il en reste une : le conseil de la nuit
    bad = client.put("/api/jour/ressenti/garmin:1", headers=headers, json={"rpe": 12})
    assert bad.status_code == 400
    ok = client.put("/api/jour/ressenti/garmin:1", headers=headers, json={"rpe": 7, "note": "  jambes   lourdes "})
    assert ok.json()["ressenti"] == {"rpe": 7, "note": "jambes lourdes", "envoye_le": None}
    assert client.get("/api/jour").json()["faites"][0]["ressenti"]["rpe"] == 7
    with db.session() as conn:
        text = jour.coach_text(conn, "garmin:1")
    assert text.splitlines() == [f"Séance du {date.today():%d/%m} : Seuil 3 × 10 (12,4 km, 56 min)", "Ressenti : 7/10",
                                 "jambes lourdes"]
    # sans relais : le mot au coach attend qu'on se relie
    assert client.post("/api/jour/ressenti/garmin:1/coach", headers=headers).status_code == 409
    assert client.put("/api/jour/ressenti/inconnue", headers=headers, json={"rpe": 3}).status_code == 400


# ------------------------------------------------------------------ en haut de l'Accueil (décembre 2026)
def _tiles(conn, view_id):
    row = conn.execute("SELECT spec FROM views WHERE id = ?", (view_id,)).fetchone()
    return [t["type"] for t in json.loads(row["spec"])["tuiles"]] if row else None


def _as_before(conn, home=None, today=None):
    """Une base d'avant : l'Accueil sans la séance du jour, et la page « Aujourd'hui » dans le menu."""
    conn.execute("DELETE FROM views")
    db.delete_meta(conn, "vue_jour_accueil")
    db.delete_meta(conn, views.META_DAY_OFFER)
    old = [t for t in views.home_view()["spec"]["tuiles"] if t["type"] != "jour"]
    for position, view in enumerate(({**views.home_view(), "spec": {"tuiles": home or old}},
                                     {**views.today_view(), "spec": {"tuiles": today or views.today_view()["spec"]["tuiles"]}})):
        conn.execute("INSERT INTO views(id, name, icon, position, spec, builtin, updated_at) VALUES (?, ?, ?, ?, ?, 1, '')",
                     (view["id"], view["name"], view["icon"], position, json.dumps(view["spec"])))
    return old


def test_a_new_member_finds_his_session_on_top_of_the_home_page():
    with db.session() as conn:
        assert _tiles(conn, "accueil")[:2] == ["profil", "jour"] and _tiles(conn, "aujourdhui") is None  # sous le bonjour
        assert views.day_offer(conn) is False
    assert "jour" not in {t["type"] for v in views.default_views() if v["id"] != "accueil" for t in v["spec"]["tuiles"]}


def test_an_untouched_home_page_gets_the_session_once():
    """Personne n'y a touché : la séance du jour arrive en haut, et « Aujourd'hui » quitte le menu."""
    with db.session() as conn:
        old = _as_before(conn)
        views.ensure_default_views(conn)
        assert _tiles(conn, "accueil") == ["profil", "jour", *(t["type"] for t in old[1:])]
        assert _tiles(conn, "aujourdhui") is None
        assert views.day_offer(conn) is False
        # il la retire : elle ne revient pas
        conn.execute("UPDATE views SET spec = ? WHERE id = 'accueil'", (json.dumps({"tuiles": old}),))
        views.ensure_default_views(conn)
        assert "jour" not in _tiles(conn, "accueil") and views.day_offer(conn) is False


def test_an_arranged_home_page_is_kept_and_asked_once():
    """Il a déjà arrangé son Accueil : rien ne bouge, Foulée le propose une fois."""
    with db.session() as conn:
        mine = list(reversed([t for t in views.home_view()["spec"]["tuiles"] if t["type"] != "jour"]))
        _as_before(conn, home=mine)
        views.ensure_default_views(conn)
        assert _tiles(conn, "accueil") == [t["type"] for t in mine]
        assert _tiles(conn, "aujourdhui") == ["jour"] and views.day_offer(conn) is True
        views.settle_day(conn, True)
        assert _tiles(conn, "accueil") == ["jour", *(t["type"] for t in mine)]
        assert _tiles(conn, "aujourdhui") is None and views.day_offer(conn) is False
        views.settle_day(conn, True)  # deux fois le même clic : une seule tuile
        assert _tiles(conn, "accueil").count("jour") == 1
        # « Non merci » : tout reste, et la question ne revient pas
        _as_before(conn, home=mine)
        views.ensure_default_views(conn)
        views.settle_day(conn, False)
        views.ensure_default_views(conn)
        assert _tiles(conn, "accueil") == [t["type"] for t in mine]
        assert _tiles(conn, "aujourdhui") == ["jour"] and views.day_offer(conn) is False


def test_a_setting_or_a_title_changed_counts_as_arranged():
    with db.session() as conn:
        for change in ({"titre": "Ma batterie"}, {"params": {"donnee": "vfc", "jour": "aujourdhui"}}):
            home = [t for t in views.home_view()["spec"]["tuiles"] if t["type"] != "jour"]
            next(t for t in home if t["type"] == "journee").update(change)
            _as_before(conn, home=home)
            views.ensure_default_views(conn)
            assert "jour" not in _tiles(conn, "accueil") and views.day_offer(conn) is True, change
            views.settle_day(conn, True)
            assert _tiles(conn, "accueil")[:3] == ["profil", "jour", "forme"]
        # un réglage apparu depuis ne veut pas dire que le membre a touché à la tuile
        home = [t for t in views.home_view()["spec"]["tuiles"] if t["type"] != "jour"]
        del next(t for t in home if t["type"] == "journee")["params"]["jour"]
        _as_before(conn, home=home)
        views.ensure_default_views(conn)
        assert _tiles(conn, "accueil")[1] == "jour"


def test_an_arranged_today_page_stays_in_the_menu():
    with db.session() as conn:
        _as_before(conn, today=[views._tile("jour", 12, 6), views._tile("kpi", 3, 1)])
        views.ensure_default_views(conn)
        assert _tiles(conn, "accueil")[1] == "jour" and _tiles(conn, "aujourdhui") == ["jour", "kpi"]
        # la tuile déjà posée sur l'Accueil par le membre : rien à proposer, la page en double s'en va
        _as_before(conn, home=[views._tile("semaine", 12, 2), views._tile("jour", 12, 6)])
        views.ensure_default_views(conn)
        assert _tiles(conn, "accueil") == ["semaine", "jour"] and _tiles(conn, "aujourdhui") is None
        assert views.day_offer(conn) is False
        # plus d'Accueil du tout : « Aujourd'hui » reste, c'est là qu'il voit sa séance
        _as_before(conn)
        views.delete_view(conn, "accueil")
        views.ensure_default_views(conn)
        assert _tiles(conn, "aujourdhui") == ["jour"] and views.day_offer(conn) is False


def test_the_very_old_today_page_follows_too():
    """La page à huit chiffres d'avant la 0.8.2 devient la séance du jour, puis rejoint l'Accueil."""
    with db.session() as conn:
        _as_before(conn, today=[{"id": f"t{i}", "type": t, "w": 3, "h": 1, "params": {}} for i, t in enumerate(views.OLD_TODAY_TYPES)])
        db.delete_meta(conn, "vue_seance_jour")
        views.ensure_default_views(conn)
        assert _tiles(conn, "accueil")[1] == "jour" and _tiles(conn, "aujourdhui") is None


def test_answering_the_offer_and_restoring_the_views():
    client = TestClient(create_app())
    headers = {"X-Foulee": "1"}
    with db.session() as conn:
        _as_before(conn, home=[views._tile("records", 6, 2)])
        views.ensure_default_views(conn)
    assert client.get("/api/bootstrap").json()["seance_du_jour_a_proposer"] is True
    kept = client.post("/api/views/seance-du-jour", headers=headers, json={"ajouter": True}).json()
    assert [t["type"] for t in kept[0]["spec"]["tuiles"]] == ["jour", "records"] and "aujourdhui" not in {v["id"] for v in kept}
    assert client.get("/api/bootstrap").json()["seance_du_jour_a_proposer"] is False
    # « Rétablir les vues d'origine » : une seule séance du jour, sur l'Accueil
    with db.session() as conn:
        _as_before(conn, home=[views._tile("records", 6, 2)])
        views.ensure_default_views(conn)
    restored = client.post("/api/views/reset", headers=headers).json()
    assert "aujourdhui" not in {v["id"] for v in restored} and [t["type"] for t in restored[0]["spec"]["tuiles"]].count("jour") == 1
    assert client.get("/api/bootstrap").json()["seance_du_jour_a_proposer"] is False


def test_an_old_export_follows_as_well():
    """Des réglages exportés avant : l'Accueil d'origine et « Aujourd'hui » reviennent avec le fichier, et suivent."""
    with db.session() as conn:
        _as_before(conn)
        data = reglages.export(conn, with_photo=False, with_logo=False)
        assert {"accueil", "aujourdhui"} <= {v["id"] for v in data["vues"]}
        views.ensure_default_views(conn)
        reglages.import_(conn, data, parts={"vues"})
    with db.session() as conn:
        assert _tiles(conn, "accueil")[1] == "jour" and _tiles(conn, "aujourdhui") is None


def test_a_guessed_profile_is_not_a_duration(isolated):
    """« 21KM-S8-5-Endurance Fondamentale » ne dit pas combien de temps : pas de « ≈ 50 min » tiré du dessin type."""
    day = date(2026, 12, 24)
    with db.session() as conn:
        for title in ("21KM-S8-5-Endurance Fondamentale", "Footing 1h10"):
            conn.execute(calendrier.INSERT, (day.isoformat(), None, None, 1, title, None, None, "seance", "course", None,
                                             db.now_iso()))
        guessed, written = jour.day_page(conn, db.get_settings(conn), day)["prevues"]
    assert guessed["esquisse_approchee"] is True and guessed["minutes"] is None
    assert written["minutes"] == 70


# ------------------------------------------------------------------ la prochaine séance, et le prévu face au fait
def _plan(conn, day, title, text=None, kind="seance", sport="course"):
    conn.execute(calendrier.INSERT, (day.isoformat(), None, None, 1, title, text, None, kind, sport, None, db.now_iso()))


def test_a_quiet_day_tells_the_next_session():
    day = date(2026, 12, 24)
    with db.session() as conn:
        settings = db.get_settings(conn)
        assert jour.day_page(conn, settings, day)["prochaine"] is None
        _plan(conn, date(2026, 12, 26), "Dentiste", kind="autre", sport=None)
        _plan(conn, date(2026, 12, 29), "Footing 1h10")
        _plan(conn, date(2026, 12, 31), "Footing 40min")
        found = jour.day_page(conn, settings, day)["prochaine"]
        assert (found["date"], found["titre"], found["minutes"], found["type"]) == ("2026-12-29", "Footing 1h10", 70, "seance")
        # une séance aujourd'hui : c'est elle qui compte
        _plan(conn, day, "Footing 50min")
        assert jour.day_page(conn, settings, day)["prochaine"] is None
        # rien dans les trois semaines qui viennent
        assert jour.day_page(conn, settings, date(2026, 12, 1))["prochaine"] is None


def test_a_race_kept_only_among_my_goals_is_still_my_race():
    """Le matin de sa course, l'Accueil disait « Rien de prévu aujourd'hui » à qui ne l'avait notée que dans Foulée, et la veille
    il annonçait le footing d'après. Le calendrier, lui, la montrait."""
    race = date(2026, 12, 27)
    with db.session() as conn:
        settings = db.get_settings(conn)
        settings["objectif"] = {"nom": "10 km du Lac", "date": race.isoformat(), "distance_km": 10, "temps_cible": "45:00"}
        _plan(conn, date(2026, 12, 29), "Footing 1h10")
        found = jour.day_page(conn, settings, date(2026, 12, 26))["prochaine"]
        assert (found["date"], found["titre"], found["type"], found["minutes"]) == ("2026-12-27", "10 km du Lac", "course", None)
        page = jour.day_page(conn, settings, race)
        (mine,) = page["prevues"]
        assert (mine["titre"], mine["type"], mine["objectif"]["temps_cible"]) == ("10 km du Lac", "course", "45:00")
        assert page["conseil"]["titre"] == "C'est le jour de ta course"
        # un footing prévu le même jour ne passe pas devant elle
        _plan(conn, race, "Footing 20min")
        assert jour.day_page(conn, settings, date(2026, 12, 26))["prochaine"]["titre"] == "10 km du Lac"
        assert [p["titre"] for p in jour.day_page(conn, settings, race)["prevues"]] == ["10 km du Lac", "Footing 20min"]
        conn.execute("DELETE FROM calendar_events WHERE title = 'Footing 20min'")
        # la même course, au calendrier aussi : une seule fois
        _plan(conn, race, "10 km du Lac", kind="course")
        (mine,) = jour.day_page(conn, settings, race)["prevues"]
        assert mine["objectif"]["nom"] == "10 km du Lac" and isinstance(mine["id"], int)
        # courue : place à la récup
        _run(conn, race, [(10000, 2680, None)], name="10 km du Lac")
        page = jour.day_page(conn, settings, race)
        assert page["conseil"]["niveau"] == "fait" and page["prevues"][0]["statut"] == "fait"


def _run(conn, day, laps, name="Course à pied", sport="course"):
    seconds, meters = sum(x[1] for x in laps), sum(x[0] for x in laps)
    conn.execute("INSERT INTO activities(id, source, source_id, date, start_local, sport, name, duration_s, moving_s, distance_m, "
                 "avg_speed) VALUES ('garmin:9', 'garmin', '9', ?, ?, ?, ?, ?, ?, ?, ?)",
                 (day.isoformat(), f"{day.isoformat()} 18:00:00", sport, name, seconds, seconds, meters, meters / seconds))
    for i, (m, s, *kind) in enumerate(laps):
        conn.execute("INSERT INTO laps(activity_id, idx, duration_s, elapsed_s, distance_m, avg_speed, intensity) "
                     "VALUES ('garmin:9', ?, ?, ?, ?, ?, ?)", (i, s, s, m, m / s, kind[0] if kind else "active"))


INTERVALS = "20 min échauffement\n3 x 2 km à 85% VMA récup 2 min\n10 min retour au calme"


def test_what_was_planned_beside_what_was_run():
    """« 3 × 2 km à 4:42 » face à « 6 km à 4:40 » : les tours courus à l'allure prévue, sans l'échauffement ni les récups. Quand les
    tours suivent la séance, chaque fraction a sa ligne (etapes.py)."""
    day = date(2026, 12, 24)
    with db.session() as conn:
        db.set_setting(conn, "vma_kmh", 15)
        _plan(conn, day, "Seuil 3 x 2 km", INTERVALS)
        # tours à la montre, sans étiquette : l'allure fait le tri (échauffement à 6:00, fractions à 4:40, récup à 7:00)
        _run(conn, day, [(3300, 1200), (2000, 560), (280, 120), (2000, 560), (280, 120), (2000, 560), (1600, 600)])
        (done,) = jour.day_page(conn, db.get_settings(conn), day)["faites"]
        assert done["prevue"] and done["efforts"] == {"distance_m": 6000, "duree_s": 1680, "vitesse": 3.571} and done["etapes"] is None
        # séance suivie sur la montre : ses étiquettes font foi, même pour une fraction ratée, ou pas faite
        conn.execute("DELETE FROM laps"); conn.execute("DELETE FROM activities")
        _run(conn, day, [(3300, 1200, "warmup"), (2000, 560, "active"), (280, 120, "recovery"), (2000, 720, "active"), (1600, 600, "cooldown")])
        (done,) = jour.day_page(conn, db.get_settings(conn), day)["faites"]
    assert done["efforts"] is None and done["etapes"]["source"] == "seance"
    _, loop, _ = done["etapes"]["groupes"]
    assert loop["fois"] == 3 and [f["vitesse"] for f in loop["etapes"][0]["faits"]] == [3.571, 2.778]
    assert [f["tenu"] for f in loop["etapes"][0]["faits"]] == [True, False] and len(loop["etapes"][1]["faits"]) == 1


def test_only_what_compares_is_compared():
    day = date(2026, 12, 24)
    laps = [(1000, 340), (1000, 342), (1000, 338)]
    with db.session() as conn:
        db.set_setting(conn, "vma_kmh", 15)
        settings = db.get_settings(conn)

        def compared(title, text=None, what="efforts", **run):
            for table in ("laps", "activities", "calendar_events"):
                conn.execute(f"DELETE FROM {table}")
            _plan(conn, day, title, text, sport=run.get("sport", "course"))
            _run(conn, day, run.pop("laps", laps), **run)
            found = jour.day_page(conn, settings, day)["faites"][0]
            return found["efforts"] if what == "efforts" else found["etapes"]["groupes"][0]["etapes"][0]

        # en endurance, on vise entre deux allures : ce n'est pas une fraction
        easy = compared("Footing 17 min à 70% VMA", "17 min à 70% VMA", "etapes")
        assert easy["fourchette"] is True and easy["faits"][0]["duree_s"] == 1020
        # le profil deviné du nom, deux allures différentes, une séance de renfo : rien à comparer
        for title, text, sport in (("Endurance fondamentale", None, "course"), ("Renfo jambes", None, "renfo"),
                                   ("Pyramide", "2 x 1 km à 85% VMA récup 1 min\n4 x 400 m à 100% VMA récup 1 min", "course")):
            assert compared(title, text, sport=sport) is None
            assert jour.day_page(conn, settings, day)["faites"][0]["etapes"] is None
        # un bloc d'un seul tenant, à une allure choisie : oui
        tempo = compared("Tempo 17 min", "17 min à 80% VMA", "etapes", laps=[(1000, 305), (1000, 300), (1000, 301)])
        assert tempo["fourchette"] is False and tempo["faits"] == [{"duree_s": 906, "distance_m": 3000, "vitesse": 3.311, "fc": None, "tenu": True}]
        # aucun tour près de l'allure prévue : on ne fait pas dire à l'échauffement ce qu'il n'est pas
        assert compared("Seuil 3 x 2 km", INTERVALS) is None


def test_a_feeling_changed_after_it_was_sent(monkeypatch):
    """« Envoyé à ton coach » restait affiché après une correction que le coach n'a jamais vue."""
    clock = {"at": "2026-12-24 18:00:00"}
    monkeypatch.setattr(db, "now_iso", lambda: clock["at"])
    with db.session() as conn:
        _run(conn, date(2026, 12, 24), [(3000, 900)])
        assert jour.save_feel(conn, "garmin:9", {"rpe": 6}) == {"rpe": 6, "note": None, "envoye_le": None}
        jour.mark_sent(conn, "garmin:9")
        clock["at"] = "2026-12-24 18:05:00"
        assert jour.save_feel(conn, "garmin:9", {"rpe": 6, "note": " "}) == {  # le même : rien n'a changé
            "rpe": 6, "note": None, "envoye_le": "2026-12-24 18:00:00"}
        assert jour.save_feel(conn, "garmin:9", {"rpe": 8})["a_renvoyer"] is True
        jour.mark_sent(conn, "garmin:9")
        assert "a_renvoyer" not in jour.day_page(conn, db.get_settings(conn), date(2026, 12, 24))["faites"][0]["ressenti"]
