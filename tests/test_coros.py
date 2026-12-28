"""Les montres COROS, côté données : l'accord et ses jetons, la lecture des réponses, la synchro d'un membre."""

import json
from datetime import date, datetime, timedelta

import pytest
from fake_coros import FakeCoros, night
from fake_garmin import make_fit

from foulee import analysis, calendrier, db, sync
from foulee.coros import client, parse, seance
from foulee.coros import sync as coros_sync
from foulee.relais import coros, espaces, garmin, hotes, service, store
from foulee.workout_fit import WorkoutError

PASSWORD = "un-mot-de-passe-solide"
TODAY = date.today()


def ago(days: int) -> str:
    return (TODAY - timedelta(days=days)).isoformat()


@pytest.fixture
def fake(monkeypatch):
    fake = FakeCoros()
    monkeypatch.setattr(client, "transport", fake)
    return fake


@pytest.fixture
def member(fake):
    """Un compte à qui les montres COROS sont ouvertes, relié, avec son espace."""
    hotes.forget()
    garmin.save_app("11111111-2222-3333-4444-555555555555", "secret-de-test", "relais.foulee.test")
    with store.session() as conn:
        account = store.create_account(conn, ident="lucas", name="Lucas B.", password=PASSWORD, role="solo")["id"]
        service.update(conn, {"coros": "tous"})
    with espaces.using(account), db.session() as conn:
        db.set_setting(conn, "vma_kmh", 16.0)
    link(fake, account)
    yield account
    hotes.forget()


def link(fake, account, **answer):
    with store.session() as conn:
        url = coros.authorize_url(conn, account)
    state, code = fake.accept(url)
    with store.session() as conn:
        return coros.complete(conn, state, answer.get("code", code), answer.get("error"))


def run(account, **options):
    with espaces.using(account):
        return sync.run(sources=["coros"], **options)


# ----------------------------------------------------------------- la lecture
def test_only_known_labels_are_read():
    found = parse.nights(f"Sleep Overview\n====\n{ago(1)}\n{night()}\n{ago(0)}\nSleep Score: 0\nSleep detail is not available yet")
    assert list(found) == [ago(1)]                                    # la nuit pas encore calculée n'est pas une mauvaise nuit
    one = found[ago(1)]
    assert one["sleep_s"] == 27600 and one["sleep_score"] == 82 and one["sleep_awake_s"] == 1200
    assert one["sleep_start_h"] == pytest.approx(23.167, abs=0.01) and one["sleep_end_h"] == pytest.approx(7.167, abs=0.01)
    assert one["sleep_deep_s"] == 5760 and one["sleep_deep_pct"] == 21   # 20 % des huit heures au lit, réveils compris
    assert parse.unknown("sommeil", f"{ago(1)}\nSleep Score: 80\nDream Index: 7") == ["dream index"]
    hrv = parse.hrv(f"{ago(1)}:\nHRV Avg: 64 ms — Below normal\nNormal Range: 66 – 80 ms\nSleep HRV Time Series\n{ago(0)}\nHRV: 12 ms")
    assert hrv == {ago(1): {"hrv_night": 64, "hrv_bl_low": 66, "hrv_bl_high": 80, "hrv_status": 1}}
    assert parse.days(f"--- {ago(1).replace('-', '')} ---\nSteps: 10,532 | Calories: 640 kcal\nResting HR: 49 bpm")[ago(1)]["steps"] == 10532
    assert parse.recovery("Recovery: -1%\nLevel: Unknown") == {}      # -1 : pas de mesure, et surtout pas une récupération nulle
    # un libellé sans valeur n'apprend rien, le nom d'une séance n'est pas un libellé, et « idInPlan » n'est pas toujours un numéro
    assert parse.unknown("journee", "Relaxed: No data\nLow: 12%\nHeart Rate: No data") == ["low"]
    assert parse.unknown("seances", f"1. Seuil : 3 × 10 — {ago(1)}\n   Location: Vitré : le tour\n   Climb: 120 m") == ["climb"]
    assert parse.nothing("No COROS devices found for the last 30 days.") and parse.nothing("Recovery: -1%") and not parse.nothing("Recovery: 88%")


def test_errors_dressed_as_answers_are_recognised():
    assert client.problem("Access token is missing or expired.").access_refused
    assert client.problem("Rate limit exceeded: 50 requests per day").quota
    assert client.problem("The service is temporarily unavailable, please retry.") is not None
    assert client.problem("Recovery: 96%\nLevel: Heavy training allowed") is None
    assert client.problem("No data found for this period.") is None
    assert client.problem("") is None


# ------------------------------------------------------------------- l'accord
def test_link_refresh_and_withdrawal(member, fake):
    with store.session() as conn:
        row = coros.link_row(conn, member)
        assert row is not None and "acces-1" not in row["jetons"]     # chiffré
    assert len(fake.clients) == 1
    link(fake, member)
    assert len(fake.clients) == 1                                     # Foulée ne s'inscrit qu'une fois
    # à quelques jours de sa fin, l'accès se renouvelle ; le nouveau jeton de renouvellement est gardé
    fake.lifetime = 86400
    link(fake, member)
    for expected in (4, 5):
        coros.session(member).call("queryDevices")
        assert fake.generation == expected
    # COROS refuse le jeton d'accès avant l'heure : un neuf, une seule reprise
    fake.lifetime = 30 * 86400
    link(fake, member)
    calls = coros.session(member)
    calls.call("queryDevices")
    fake.generation += 1
    with pytest.raises(client.CorosError) as refused:
        calls.call("queryDevices")
    assert refused.value.access_refused
    with store.session() as conn:
        assert coros.link_row(conn, member)["refus_le"] and not coros.usable(coros.link_row(conn, member))
    # le membre la relie à nouveau : tout repart, et son choix d'avant reste
    assert link(fake, member)["ok"]
    with store.session() as conn:
        assert coros.usable(coros.link_row(conn, member))


def test_return_page_says_what_happened(member, fake):
    assert not link(fake, member, code=None, error="access_denied")["ok"]
    with store.session() as conn:
        assert coros.complete(conn, "inconnu", "code", None)["titre"] == "Lien expiré"
        url = coros.authorize_url(conn, member)
    state, _ = fake.accept(url)
    with store.session() as conn:
        assert not coros.complete(conn, state, "mauvais-code", None)["ok"]
        assert coros.usable(coros.link_row(conn, member))             # l'ancienne liaison n'a pas bougé


def test_a_link_lost_answer_keeps_a_token_still_good(member, fake):
    """COROS ne répond pas au renouvellement, mais l'accès vaut encore un jour : on s'en sert."""
    fake.lifetime = 86400
    link(fake, member)
    fake.down = True
    with store.session() as conn:
        assert coros._access(conn, member) == f"acces-{fake.generation}"
        assert coros.usable(coros.link_row(conn, member))


# ----------------------------------------------------------------- la synchro
def fill(fake):
    start = datetime.combine(TODAY - timedelta(days=1), datetime.min.time()) + timedelta(hours=16)
    fit = make_fit(start, minutes=20)
    first = fake.activity(start, name="Footing du mardi", minutes=20, km=3.84, fit=fit)
    fake.activity(start - timedelta(days=3), sport=402, title="Strength", minutes=45, km=0.21)
    for day in range(0, 20):
        fake.nights[ago(day)] = night(score=70 + day % 9)
        fake.hrv[ago(day)] = f"HRV Avg: {60 + day % 5} ms"
        fake.days[ago(day)] = f"Steps: {8000 + day} | Calories: 500 kcal | Exercise: 40 min\nAverage Stress: 30 | Resting HR: {48 + day % 3} bpm"
    return first


def test_first_sync_brings_everything_most_recent_first(member, fake):
    first = fill(fake)
    state = run(member)
    assert state["statut"] == "ok", state
    assert state["sources"]["coros"]["nuits"] == 20 and state["sources"]["coros"]["seances"] == 2
    with espaces.using(member), db.session() as conn:
        act = conn.execute("SELECT * FROM activities WHERE id = ?", (f"coros:{first}",)).fetchone()
        assert (act["name"], act["sport"], act["has_streams"]) == ("Footing du mardi", "course", 1)
        assert act["max_hr"] and act["lap_count"] and act["trimp"] and act["hr_zones"] and act["load"]   # lus dans le fichier
        assert json.loads(act["extra"])["appareil"] == "COROS PACE 3" and json.loads(act["extra"])["best_1000"] > 200
        assert [r["distance_m"] for r in analysis.records(conn, None, None)["records"]] == [1000, 1609]
        strength = conn.execute("SELECT * FROM activities WHERE sport = 'renfo'").fetchone()
        assert strength["name"] == "Renforcement" and strength["distance_m"] is None
        day = {r["metric"]: r["value"] for r in conn.execute("SELECT metric, value FROM daily WHERE date = ? AND source = 'coros'", (ago(0),))}
        assert day["sleep_s"] == 27600 and day["resting_hr"] == 48 and day["steps"] == 8000 and day["co_recup"] == 88 and day["vo2max"] == 56
        assert day["hrv_night"] == 60 and day["hrv_week"] and day["hrv_bl_low"] and day["hrv_status"] is not None   # calculés par Foulée
        profile = analysis.hr_profile(conn, db.get_settings(conn))
        assert profile["garmin"]["lthr"] == 172                       # le seuil de la montre sert aux zones
        before = len(fake.calls)
        assert db.get_meta(conn, "last_sync")
        signals = {i["metric"]: i["etat"] for i in analysis.day_form(conn, TODAY, db.get_settings(conn))["signaux"]}
        assert signals["co_recup"] == "bon" and "bb_wake" not in signals and signals["hrv_night"]   # la « Forme du jour » d'une COROS
    # la suivante ne redemande que les derniers jours, et aucun fichier déjà lu
    state = run(member)
    asked = [name for name, _ in fake.calls[before:]]
    assert state["sources"]["coros"]["seances"] == 0 and asked.count("querySportRecords") == 1 and asked.count("querySleepOverview") == 1
    assert ("downloadActivityFitFiles", {"labelId": first, "sportType": 100}) not in fake.calls[before:]


def test_records_are_read_in_the_curves():
    """Garmin donne ses meilleurs temps avec chaque séance ; COROS n'en dit rien, et la tuile « Records » restait vide."""
    def streams(paces):                                               # une allure (en s/km) par kilomètre, un relevé toutes les 5 s
        t, dist = [0], [0.0]
        for pace in paces:
            goal = dist[-1] + 1000
            while dist[-1] < goal - 1e-6:
                t.append(t[-1] + 5)
                dist.append(min(goal, dist[-1] + 5000 / pace))
        return {"t": t, "dist": dist}

    best = analysis.best_efforts(streams([300, 300, 240, 300, 300, 300]))
    assert abs(best[1000] - 240) < 3 and abs(best[5000] - 1440) < 6 and set(best) == {1000, 1609, 5000}
    jump = streams([300, 300, 300])
    jump["dist"] = [d + (1500 if i > 90 else 0) for i, d in enumerate(jump["dist"])]     # le GPS a sauté 1,5 km d'un coup
    assert analysis.best_efforts(jump).get(1000, 0) > 290
    holes = streams([300, 300])
    holes["dist"][3] = holes["t"][7] = None
    assert abs(analysis.best_efforts(holes)[1000] - 300) < 3
    assert analysis.best_efforts({}) == analysis.best_efforts({"t": [0, 5], "dist": [None, None]}) == {}


def test_the_same_run_from_another_watch_counts_once(member, fake):
    """Il change de montre : les deux au poignet, ou son historique Garmin importé dans COROS."""
    fill(fake)
    start = datetime.combine(TODAY - timedelta(days=1), datetime.min.time()) + timedelta(hours=17, minutes=1)   # heure de Paris
    with espaces.using(member), db.session() as conn:
        conn.execute("INSERT INTO activities(id, source, source_id, start_local, date, sport, duration_s) VALUES "
                     "('garmin:1', 'garmin', '1', ?, ?, 'course', 1200)", (start.strftime("%Y-%m-%d %H:%M:%S"), ago(1)))
        if start.hour != parse.local((start - timedelta(hours=1)).timestamp()).hour + 1:
            pytest.skip("heure d'été")
    run(member)
    with espaces.using(member), db.session() as conn:
        same = conn.execute("SELECT id FROM activities WHERE date = ?", (ago(1),)).fetchall()
        assert [r["id"] for r in same] == ["garmin:1"]


def test_files_stop_at_the_daily_allowance(member, fake, monkeypatch):
    start = datetime.combine(TODAY - timedelta(days=6), datetime.min.time())
    for hour in range(5):
        fake.activity(start + timedelta(days=hour, hours=10), minutes=20, fit=make_fit(start, minutes=2))
    monkeypatch.setattr(coros_sync, "FILES_PER_DAY", 3)
    assert run(member)["sources"]["coros"]["fichiers"] == 3
    with espaces.using(member), db.session() as conn:
        waiting = conn.execute("SELECT date FROM activities WHERE has_streams = 0 ORDER BY date").fetchall()
        assert [r["date"] for r in waiting] == [ago(6), ago(5)]       # les plus anciennes attendent demain
        assert coros_sync.told(conn)["sans_courbes"] == 2
    assert run(member)["sources"]["coros"]["fichiers"] == 0
    fake.trouble["downloadActivityFitFiles"] = "Rate limit exceeded: 50 requests per day"
    with espaces.using(member), db.session() as conn:
        db.delete_meta(conn, coros_sync.FILES_KEY)
    assert run(member)["statut"] == "ok"                              # une autre appli a tout pris : pas une panne


def test_one_broken_tool_does_not_stop_the_others(member, fake):
    fill(fake)
    fake.renamed.add("querySleepHrv")
    fake.trouble["queryEvoLab"] = "The service is temporarily unavailable."
    state = run(member)
    assert state["statut"] == "partiel" and state["sources"]["coros"]["nuits"] == 20
    assert [e.split(" : ")[0] for e in state["sources"]["coros"]["erreurs"]] == ["VFC", "forme"]
    # l'accès retiré, en revanche, arrête tout et le dit
    fake.revoked = True
    assert run(member)["statut"] == "echec"
    with espaces.using(member), db.session() as conn:
        assert coros_sync.refused(conn)
        assert sync.due_sources(conn) == []
        pill = next(c for c in sync.connections(conn) if c["cle"] == "coros")
        assert pill["etat"] == "ko" and "relie ton compte" in pill["texte"] and pill["reglages"] == "coros"
    fake.revoked = False
    link(fake, member)
    with espaces.using(member), db.session() as conn:
        assert coros_sync.refused(conn) is None


def test_planned_sessions_come_with_their_steps(member, fake):
    blocks = [{"genre": "echauffement", "duree_min": 20, "pct_vma": 65}, {"genre": "corps", "repetitions": 3, "duree_min": 10, "pct_vma": 88, "recup_min": 2}]
    course = seance.build({"titre": "Seuil", "sport": "course", "blocs": blocks}, 16.0)
    day = TODAY + timedelta(days=2)
    fake.schedule["77"] = {"date": day.strftime("%Y%m%d"), "course": {**course, "courseName": "Seuil du plan"}}
    fake.schedule["78"] = {"date": day.strftime("%Y%m%d"), "course": seance.cancelled(course, "Supprimée.")}
    run(member)
    with espaces.using(member), db.session() as conn:
        plan = calendrier.plan(conn, TODAY, TODAY + timedelta(days=7))
        assert [(p["titre"], p["origine"], p["sur_montre"]) for p in plan] == [("Seuil du plan", "coros", True)]   # pas l'annulée
        assert calendrier.source(conn)["nom"] == "Calendrier COROS"
        assert [(b["genre"], b.get("repetitions"), b.get("pct_vma")) for b in plan[0]["blocs"]] == [("echauffement", None, 65), ("corps", 3, 88)]
        calendrier.store(conn, [])                                    # relire un autre calendrier ne l'emporte pas
        assert calendrier.plan(conn, TODAY, TODAY + timedelta(days=7))
    # déplacée dans l'appli COROS : elle change de jour, sans rester à l'ancien
    asked = len([c for c in fake.calls if c[0] == "queryScheduledWorkoutDetails"])
    fake.schedule["77"]["date"] = (day + timedelta(days=1)).strftime("%Y%m%d")
    run(member)
    run(member)
    with espaces.using(member), db.session() as conn:
        assert [p["date"] for p in calendrier.plan(conn, TODAY, TODAY + timedelta(days=7))] == [(day + timedelta(days=1)).isoformat()]
    assert len([c for c in fake.calls if c[0] == "queryScheduledWorkoutDetails"]) == asked + 1   # lue une fois, pas à chaque synchro


def test_a_session_sent_during_the_reading_stays(member, fake, monkeypatch):
    """COROS a déjà répondu quand le membre envoie une séance de l'Atelier : la lecture qui finit ne doit pas l'effacer."""
    item, real = {"titre": "Seuil", "sport": "trail"}, client.CorosSession.call

    def slow(self, tool, **arguments):
        reply = real(self, tool, **arguments)
        if tool == "queryTrainingSchedule":
            monkeypatch.setattr(client.CorosSession, "call", real)
            with espaces.using(member), db.session() as conn:
                coros_sync.place(conn, item, ago(-2), "9")
                conn.commit()
        return reply

    monkeypatch.setattr(client.CorosSession, "call", slow)
    run(member)
    with espaces.using(member), db.session() as conn:
        assert [(p["titre"], p["sport"]) for p in calendrier.plan(conn, TODAY, TODAY + timedelta(days=7))] == [("Seuil", "trail")]
    run(member)
    with espaces.using(member), db.session() as conn:
        assert calendrier.plan(conn, TODAY, TODAY + timedelta(days=7)) == []   # elle n'est pas chez COROS : la suivante le voit


def test_the_same_number_on_another_day_is_another_session(member, fake):
    """Un plan ajouté dans l'appli COROS compte ses séances depuis 1, comme Foulée les siennes : c'est le jour et le numéro qui les distinguent."""
    course = seance.build({"titre": "Footing", "sport": "course", "blocs": [{"genre": "corps", "duree_min": 45, "pct_vma": 65}]}, 16.0)
    with store.session() as conn:
        conn.execute("INSERT INTO coros_envois(compte_id, cle, titre, date, id_in_plan, cours, envoye_le, par) VALUES (?, 'plan-1-1-0', 'Seuil', ?, "
                     "'1', '{}', '', 'eleve')", (member, ago(-1)))
    fake.schedule["1"] = {"date": ago(-3).replace("-", ""), "course": {**course, "courseName": "Plan 10 km : footing"}}
    run(member)
    with espaces.using(member), db.session() as conn:
        assert [(p["date"], p["titre"]) for p in calendrier.plan(conn, TODAY, TODAY + timedelta(days=7))] == [(ago(-3), "Plan 10 km : footing")]


def test_watch_only_asks_when_it_is_worth_it(member, fake):
    fill(fake)
    noon = datetime.combine(TODAY, datetime.min.time()).replace(hour=15).timestamp()
    with espaces.using(member):
        assert sync.watch_coros(noon) == []                           # pas encore de première synchro : elle passe d'abord
    run(member)
    with espaces.using(member):
        assert sync.watch_coros(noon) == []
        fake.activity(datetime.combine(TODAY, datetime.min.time()) + timedelta(hours=7), minutes=30)
        assert sync.watch_coros(noon + 300) == []                     # demandé il y a cinq minutes
        assert sync.watch_coros(noon + 1300) == ["coros"]
        assert sync.watch_coros(noon + 10 * 3600) == []               # la nuit, on dort


def test_answers_can_be_read_again(member, fake):
    fill(fake)
    run(member)
    asked = len(fake.calls)
    with espaces.using(member), db.session() as conn:
        conn.execute("DELETE FROM daily WHERE source = 'coros'")
        assert coros_sync.reread(conn)["sommeil"] == 20
        assert conn.execute("SELECT COUNT(*) FROM daily WHERE source = 'coros' AND metric = 'sleep_s'").fetchone()[0] == 20
    assert len(fake.calls) == asked


# ---------------------------------------------------------------- les séances
def test_sessions_follow_the_rules_of_coros(fake):
    from fake_coros import check_course

    blocks = [{"genre": "echauffement", "duree_min": 20, "pct_vma": 65}, {"genre": "echauffement", "nom": "Gammes", "repetitions": 4, "distance_m": 60},
              {"nom": "VMA", "repetitions": 24, "distance_m": 200, "pct_vma": 105, "recup_min": 0.75},
              {"nom": "Côtes", "repetitions": 6, "duree_min": 1, "zone_fc": 5, "recup_texte": "trot"}, {"genre": "transition"},
              {"genre": "calme", "duree_min": 10}]
    floors = [100.0, 120.0, 140.0, 160.0, 175.0]
    for sport in ("course", "trail", "velo", "marche"):
        course = seance.build({"titre": "Mixte", "sport": sport, "blocs": blocks, "consigne": "Souple"}, 16.0, floors=floors)
        check_course(course)
        assert course["courseName"] == "Foulée Coach - Mixte" and "Souple" in course["courseDescription"]
    assert "mode Trail" in seance.build({"titre": "x", "sport": "trail", "blocs": blocks}, None)["courseDescription"]
    hills = seance.build({"titre": "x", "sport": "trail", "blocs": [{"repetitions": 5, "distance_m": 300, "recup_libre": True}]}, None)
    check_course(hills)
    assert hills["sportType"] == 5                                    # tout en distance : elle reste une séance de trail
    loops = [s["repeats"] for s in seance.build({"titre": "x", "blocs": blocks}, 16.0)["sections"] if s.get("intervalGroup")]
    assert loops == [4, 20, 4, 6]                                     # 24 répétitions : deux boucles, COROS s'arrête à 20
    long = seance.build({"titre": "x" * 200, "blocs": blocks, "consigne": "Bla " * 900}, 16.0)
    check_course(long)
    with pytest.raises(WorkoutError, match="renfo"):
        seance.build({"titre": "Gainage", "sport": "renfo", "blocs": blocks}, None)
    # et retour : le calendrier COROS se dessine comme les autres
    plain = [{"genre": "echauffement", "duree_min": 20.0, "pct_vma": 65}, {"genre": "corps", "duree_min": 10.0, "pct_vma": 88, "repetitions": 3, "recup_min": 2.0}]
    there = seance.build({"titre": "x", "blocs": plain}, 16.0)
    assert seance.blocks_of(there, 16.0) == plain
    assert there["courseDescription"].startswith("Environ 56 min\n")   # 20 + 3 × (10 + 2) : la même durée que celle affichée par COROS
