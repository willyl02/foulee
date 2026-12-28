"""« Quelle montre as-tu ? », puis « As-tu un historique chez l'autre marque à importer ? » : ce que Foulée retient des réponses, et une
montre d'avant reliée juste pour ses anciennes séances. Elle ne devient pas la sienne, et rien ne compte deux fois."""

from datetime import date, datetime, timedelta

import pytest
from fake_coros import night
from fake_garmin import make_fit
from test_enligne import account_id, login, server  # noqa: F401
from test_relais_coros import SESSION, SOON, TODAY, group  # noqa: F401

from foulee import db, sync, vault
from foulee.coros import sync as coros_sync
from foulee.relais import coros, espaces, montres, store


def boot(client):
    return client.get("/api/bootstrap").json()


def items(client):
    return {item["id"]: item for item in boot(client)["en_ligne"]["a_completer"]}


def at(days, hour=9):
    return datetime.combine(TODAY - timedelta(days=days), datetime.min.time()) + timedelta(hours=hour)


def link_past(group):  # noqa: F811
    """Lucas relie sa COROS d'avant, juste pour ses anciennes séances."""
    url = group.lucas.post("/api/en-ligne/coros/relier", json={"retour": "#/mise-en-route", "historique": True}).json()["adresse"]
    state, code = group.coros.accept(url)
    assert group.lucas.get("/coros/retour", params={"state": state, "code": code}).status_code == 303


# ----------------------------------------------------------- ce qu'il a répondu
def test_the_answers_are_kept_and_do_not_end_the_setup(server):  # noqa: F811
    """Gardées sur le serveur : il part relier sa montre chez Garmin ou COROS, et l'étape se rouvre avec sa réponse."""
    simon = login(server, "simon")
    said = lambda: boot(simon)["en_ligne"]["reponses"]  # noqa: E731
    assert said() == {}
    simon.put("/api/en-ligne/mise-en-route", json={"montre": "coros"})
    simon.put("/api/en-ligne/mise-en-route", json={"historique_garmin": "oui"})
    assert said() == {"montre": "coros", "historique_garmin": "oui"} and boot(simon)["en_ligne"]["mise_en_route"] is None
    simon.put("/api/en-ligne/mise-en-route", json={"etape": "historique", "historique_garmin": "non", "montre": "sundial"})
    state = boot(simon)["en_ligne"]
    assert state["reponses"] == {"montre": "coros", "historique_garmin": "non"} and state["mise_en_route_etape"] == "historique"
    simon.put("/api/en-ligne/mise-en-route", json={})
    assert boot(simon)["en_ligne"]["mise_en_route"] and said() == {"montre": "coros", "historique_garmin": "non"}


def test_the_reminders_name_the_right_watch(group):  # noqa: F811
    marie, app = group.alone(link=False)
    assert items(app)["montre"] == {"id": "montre"}
    pills = lambda: [(c["cle"], c["etat"]) for c in boot(app)["connexions"]]  # noqa: E731
    assert pills() == [("garmin", "ko")] and boot(app)["en_ligne"]["appareil"] == "Garmin"
    app.put("/api/en-ligne/mise-en-route", json={"montre": "coros"})
    assert items(app)["montre"] == {"id": "montre", "marque": "coros"} and items(app)["historique"] == {"id": "historique", "marque": "garmin"}
    assert pills() == [("coros", "ko")] and boot(app)["en_ligne"]["appareil"] == "COROS"     # et non une Garmin en rouge, qu'il n'a pas
    group.accept(app.post("/api/en-ligne/coros/relier", json={}).json()["adresse"], app)
    # sa COROS reliée apporte son passé à elle ; reste celui d'une Garmin, si elle en a eu une
    assert "montre" not in items(app) and "calendrier" not in items(app) and items(app)["historique"] == {"id": "historique", "marque": "garmin"}
    app.put("/api/en-ligne/mise-en-route", json={"historique_coros": "non"})                # l'autre marque : une autre question
    assert "historique" in items(app)
    app.put("/api/en-ligne/mise-en-route", json={"historique_garmin": "non"})
    assert "historique" not in items(app)


def test_another_watch_or_none_is_a_real_answer(server):  # noqa: F811
    """« Une autre, ou pas de montre » : ni montre à relier, ni calendrier Garmin, ni clé Garmin. Il en change, et le dit : tout revient ;
    ce qu'il avait écarté lui-même reste écarté."""
    simon, watch = login(server, "simon"), {"montre", "calendrier", "historique"}
    assert watch <= set(items(simon))
    simon.put("/api/en-ligne/mise-en-route", json={"montre": "autre"})
    assert items(simon) == {} and boot(simon)["en_ligne"]["sans_montre"] is True           # un coach sans montre : plus rien
    assert boot(simon)["en_ligne"]["appareil"] == ""                                       # ni « Données : Garmin » sous les titres
    with espaces.using(account_id("simon")), db.session() as conn:                         # sa balance Withings n'y change rien
        conn.execute("INSERT INTO daily(date, metric, value, source) VALUES (date('now'), 'wi_weight_kg', 70, 'withings')")
    assert boot(simon)["en_ligne"]["appareil"] == ""
    simon.put("/api/en-ligne/mise-en-route", json={"montre": "garmin"})
    assert watch <= set(items(simon)) and boot(simon)["en_ligne"]["sans_montre"] is False
    simon.put("/api/en-ligne/a-completer", json={"masquer": "calendrier"})
    simon.put("/api/en-ligne/mise-en-route", json={"montre": "garmin"})
    assert "calendrier" not in items(simon) and "montre" in items(simon)
    simon.put("/api/en-ligne/a-completer", json={"masquer": "montre"})                      # la croix du rappel, puis il se ravise
    simon.put("/api/en-ligne/mise-en-route", json={"montre": "garmin"})
    assert "montre" in items(simon)


# --------------------------------------------------- une COROS d'avant sa Garmin
def test_a_coros_of_the_past_does_not_become_his_watch(group):  # noqa: F811
    """Sa montre est une Garmin. Foulée lit ses séances COROS et leurs fichiers ; ni ses nuits, ni son calendrier, et ses séances
    prévues partent toujours sur sa Garmin."""
    group.link_garmin()
    for back in (300, 200, 4):
        group.coros.activity(at(back), minutes=20, km=3.8, fit=make_fit(at(back), minutes=20))
    group.coros.nights[TODAY.isoformat()] = night()
    link_past(group)
    state = boot(group.lucas)["en_ligne"]
    assert state["montre"] == "garmin" and state["coros"]["relie"] and state["coros"]["historique"] and not state["coros"]["fini"]
    assert state["coros"]["principale"] is False and boot(group.lucas)["calendrier"]["coros"] is False
    with espaces.using(group.id):
        assert "coros" in sync.active_sources() and sync.watch_coros(datetime(2026, 12, 28, 10).timestamp()) == []
        sync.run(sources=["coros"])
        with db.session() as conn:
            assert conn.execute("SELECT COUNT(*) FROM activities WHERE source = 'coros' AND has_streams = 1").fetchone()[0] == 3
            assert conn.execute("SELECT COUNT(*) FROM daily WHERE source = 'coros'").fetchone()[0] == 0
        assert {name for name, _ in group.coros.calls} == {"queryDevices", "querySportRecords", "downloadActivityFitFiles"}
        # tout est là : Foulée ne retourne plus chez COROS
        assert "coros" not in sync.active_sources() and not sync.coros_connected()
    state = boot(group.lucas)
    assert state["en_ligne"]["coros"]["fini"] and "coros" not in [c["cle"] for c in state["connexions"]]
    assert group.lucas.get("/api/en-ligne/coros").json()["seances"] == 3


def test_a_watch_put_away_long_ago_is_still_read(group):  # noqa: F811
    """Rangée depuis trois ans : la lecture s'arrêtait après quatre mois sans rien, et n'aurait jamais trouvé une séance. Elle remonte
    jusqu'à la dernière, puis prend deux ans."""
    group.link_garmin()
    for back in (1100, 1500, 2100):
        group.coros.activity(at(back))
    link_past(group)
    with espaces.using(group.id):
        sync.run(sources=["coros"])
        with db.session() as conn:
            dates = [r["date"] for r in conn.execute("SELECT date FROM activities WHERE source = 'coros' ORDER BY date DESC")]
    assert dates == [at(1100).date().isoformat(), at(1500).date().isoformat()]
    assert len([name for name, _ in group.coros.calls if name == "querySportRecords"]) < 25


def test_a_first_try_that_found_nothing_does_not_count(group):  # noqa: F811
    """Reliée d'abord comme sa montre (quatre mois sans rien : la lecture s'arrête), puis pour son passé : il se lit en entier."""
    group.link_garmin()
    group.coros.activity(at(300))
    group.link()
    with espaces.using(group.id):
        sync.run(sources=["coros"])
    group.lucas.delete("/api/en-ligne/coros")
    group.coros.revoked = False
    link_past(group)
    with espaces.using(group.id):
        sync.run(sources=["coros"])
        with db.session() as conn:
            assert conn.execute("SELECT COUNT(*) FROM activities WHERE source = 'coros'").fetchone()[0] == 1


def test_the_files_come_over_several_days(group):  # noqa: F811
    """COROS donne 50 fichiers par jour : tant qu'il en reste, la lecture continue."""
    group.link_garmin()
    for back in range(3, 9):
        group.coros.activity(at(back), minutes=20, km=3.8, fit=make_fit(at(back), minutes=20))
    link_past(group)
    with espaces.using(group.id), pytest.MonkeyPatch.context() as patch:
        patch.setattr(coros_sync, "FILES_PER_DAY", 4)
        sync.run(sources=["coros"])
        assert "coros" in sync.active_sources() and not boot(group.lucas)["en_ligne"]["coros"]["fini"]
        with db.session() as conn:
            db.delete_meta(conn, coros_sync.FILES_KEY)                 # le lendemain
            conn.commit()
        sync.run(sources=["coros"])
        assert "coros" not in sync.active_sources()


def test_before_any_watch_is_linked_the_question_remains(group):  # noqa: F811
    """Il a repris son passé COROS, mais pas encore relié sa Garmin : Foulée la réclame toujours, et n'envoie rien sur la COROS."""
    marie, app = group.alone(link=False)
    app.put("/api/en-ligne/mise-en-route", json={"montre": "garmin"})
    url = app.post("/api/en-ligne/coros/relier", json={"historique": True}).json()["adresse"]
    group.accept(url, app)
    assert boot(app)["en_ligne"]["montre"] is None and items(app)["montre"] == {"id": "montre", "marque": "garmin"}
    sent = app.post("/api/atelier/seance/montre", json={"seance": SESSION, "date": SOON}).json()
    assert sent["a_relier"] and "garmin.com" in sent["adresse"] and not group.planned()
    with store.session() as conn:
        assert montres.brand(conn, marie) is None and montres.student_flags(conn, marie)["relie"] is False


def test_it_can_become_his_watch_later(group):  # noqa: F811
    """Il ressort sa COROS : tout arrive alors, calendrier et nuits compris, et ses séances partent dessus."""
    group.link_garmin()
    group.coros.nights[TODAY.isoformat()] = night()
    link_past(group)
    with espaces.using(group.id):
        sync.run(sources=["coros"])
    started = []
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(coros, "on_linked", started.append)
        state = group.lucas.put("/api/en-ligne/coros", json={"principale": True}).json()
    assert state["principale"] and not state["historique"] and not state["fini"] and started == [group.id]
    assert boot(group.lucas)["en_ligne"]["montre"] == "coros" and boot(group.lucas)["calendrier"]["coros"] is True
    with espaces.using(group.id):
        sync.run(sources=["coros"])
        with db.session() as conn:
            assert conn.execute("SELECT COUNT(*) FROM daily WHERE source = 'coros' AND metric = 'sleep_s'").fetchone()[0] == 1


def test_linking_again_keeps_what_the_link_is_for(group):  # noqa: F811
    group.link_garmin()
    link_past(group)
    link_past(group)                                                  # l'accès avait expiré : relié de nouveau, pour la même chose
    assert boot(group.lucas)["en_ligne"]["coros"]["historique"]
    group.link()                                                      # « Relier ma montre COROS » : cette fois, c'est la sienne
    state = boot(group.lucas)["en_ligne"]
    assert state["montre"] == "coros" and not state["coros"]["historique"] and state["coros"]["principale"]
    link_past(group)                                                  # déjà sa montre : reprendre son passé ne la déclasse pas
    assert boot(group.lucas)["en_ligne"]["montre"] == "coros"


# --------------------------------------------------- une Garmin d'avant sa COROS
def garmin_run(conn, days):
    """Une séance Garmin ce jour-là, partie quarante secondes après celle de l'autre montre s'il y en a une."""
    day = at(days).date().isoformat()
    other = conn.execute("SELECT start_local FROM activities WHERE date = ?", (day,)).fetchone()
    start = datetime.fromisoformat(other["start_local"] if other else f"{day} 18:00:00") + timedelta(seconds=40)
    conn.execute("INSERT INTO activities(id, source, source_id, start_local, date, sport) VALUES (?, 'garmin', ?, ?, ?, 'course')",
                 (f"garmin:{days}", str(days), start.strftime("%Y-%m-%d %H:%M:%S"), day))


def test_old_garmin_data_always_names_garmin(group):  # noqa: F811
    """Il dit avoir une COROS, ou une autre montre, et ses vues montrent encore ses séances Garmin d'il y a un an : Garmin veut qu'on le dise."""
    with espaces.using(group.id), db.session() as conn:
        garmin_run(conn, 370)
    for said in ("coros", "autre"):
        group.lucas.put("/api/en-ligne/mise-en-route", json={"montre": said})
        assert boot(group.lucas)["en_ligne"]["appareil"] == "Garmin"


def test_an_old_garmin_imported_later_never_counts_twice(group, monkeypatch):  # noqa: F811
    """Il a couru un mois avec les deux montres, il y a longtemps ; son historique Garmin arrive après ses séances COROS."""
    for back in (120, 100, 2):
        group.coros.activity(at(back))
    group.link()
    with espaces.using(group.id):
        sync.run(sources=["coros"])
        with db.session() as conn:
            assert conn.execute("SELECT COUNT(*) FROM activities").fetchone()[0] == 3
        vault.set_key("GCDC_une-cle-de-test")

        def imported(conn, **_):
            garmin_run(conn, 120)
            garmin_run(conn, 90)
            return {"seances_nouvelles": 2}
        monkeypatch.setitem(sync.SOURCES, "garmin", imported)
        sync.run(sources=["garmin"], since=date(2026, 1, 1))
        with db.session() as conn:
            seen = [tuple(r) for r in conn.execute("SELECT source, date FROM activities ORDER BY date")]
    assert seen == [("garmin", at(120).date().isoformat()), ("coros", at(100).date().isoformat()),
                    ("garmin", at(90).date().isoformat()), ("coros", at(2).date().isoformat())]
