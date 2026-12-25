"""Les garde-fous du serveur partagé : une requête de Claude bornée, un refus passager de Garmin, les codes faux de
chacun, les adresses internes."""
import time

import pytest

from foulee import calendrier, db, mcp_server, reseau
from foulee.relais import garmin, notifs, store
from test_relais_garmin import PASSWORD, accept, fake, join, propose, relay, token  # noqa: F401


# ------------------------------------------------------------- requêtes SQL de Claude
def test_sql_question_stops_by_itself(monkeypatch):
    with db.session():
        pass
    monkeypatch.setattr(mcp_server, "SQL_SECONDS", 0.3)
    start = time.monotonic()
    endless = mcp_server.requete_sql("WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c) SELECT count(*) FROM c")
    assert "arrêtée" in endless["erreur"] and time.monotonic() - start < 3
    assert "erreur" in mcp_server.requete_sql("SELECT hex(zeroblob(200000000))")      # valeur géante
    many = "WITH RECURSIVE c(x) AS (SELECT 1 UNION ALL SELECT x+1 FROM c LIMIT 5000) SELECT x{} FROM c"
    wide = mcp_server.requete_sql(many.format(", hex(zeroblob(50000))"), limite=1000)
    assert wide["tronque"] and 0 < len(wide["lignes"]) < 30                           # réponse trop lourde : coupée
    few = mcp_server.requete_sql(many.format(""), limite=10)
    assert few["tronque"] and few["lignes"][-1] == [10]
    assert mcp_server.requete_sql("SELECT 1 AS un") == {"colonnes": ["un"], "lignes": [[1]], "tronque": False}


# ---------------------------------------------------------------- refus de Garmin
def test_passing_refusal_keeps_the_watch_linked(relay, fake, monkeypatch):  # noqa: F811
    sophie = token(relay, "sophie")
    lucas, lucas_id = join(relay, sophie, "lucas", "Lucas B.")
    accept(relay, fake, relay.post("/api/v1/garmin/relier", headers=lucas).json()["adresse"])
    proposal = {"proposition": propose(relay, sophie, lucas_id)}
    real = garmin.transport
    monkeypatch.setattr(garmin, "transport", lambda method, url, **k: (403, "<html>") if "workoutportal" in url
                        else real(method, url, **k))
    refused = relay.post("/api/v1/garmin/envoyer", headers=lucas, json=proposal)
    assert refused.status_code == 502 and "reste reliée" in refused.json()["detail"]
    assert relay.get("/api/v1/garmin", headers=lucas).json()["relie"] is True
    fake.permissions = ["ACTIVITY_EXPORT"]  # l'autorisation des entraînements retirée pour de bon : à relier
    gone = relay.post("/api/v1/garmin/envoyer", headers=lucas, json=proposal).json()
    assert gone["a_relier"] is True and "autorisation" in gone["raison"]
    assert relay.get("/api/v1/garmin", headers=lucas).json()["relie"] is False


# ------------------------------------------------------------------- codes faux
def test_wrong_codes_only_block_their_author(relay):  # noqa: F811
    sophie = token(relay, "sophie")
    with store.session() as conn:
        for ident in ("ana", "ben"):
            store.register_solo(conn, ident=ident, name=ident, password=PASSWORD)
    ana, ben = token(relay, "ana"), token(relay, "ben")
    code = relay.post("/api/v1/invitations", headers=sophie).json()["invitation"]["code"]
    for _ in range(5):
        assert relay.post("/api/v1/moi/rejoindre", headers=ana, json={"code": "XXXX-XXXX"}).status_code == 400
    assert relay.post("/api/v1/moi/rejoindre", headers=ana, json={"code": code}).status_code == 429
    assert relay.post("/api/v1/moi/rejoindre", headers=ben, json={"code": code}).status_code == 200


# -------------------------------------------------------------- adresses internes
@pytest.fixture
def online(monkeypatch):
    names = {"public.test": "93.184.216.34", "piege.test": "10.0.0.5", "mixte.test": "::ffff:127.0.0.1"}
    monkeypatch.setattr(reseau, "PUBLIC_ONLY", True)
    monkeypatch.setattr(reseau.socket, "getaddrinfo",
                        lambda host, *a, **k: [(0, 0, 0, "", (names.get(host, host), 0))])
    return names


def test_internal_addresses_are_refused(online, monkeypatch):
    for url in ("http://127.0.0.1:8770/x", "http://169.254.169.254/opc/v1/", "http://[::1]/", "http://piege.test/a",
                "http://mixte.test/", "http://100.64.0.1/"):
        with pytest.raises(reseau.InternalAddress):
            reseau.check(url)
    reseau.check("https://public.test/agenda.ics")
    with pytest.raises(calendrier.CalendarError, match="adresse interne"):
        calendrier.fetch("http://169.254.169.254/latest")
    with pytest.raises(store.RelayError, match="publique"):
        notifs._server("http://127.0.0.1:20241")
    monkeypatch.setenv("FOULEE_HOTES_INTERNES", "127.0.0.1")  # un ntfy voulu sur la machine, par l'administrateur
    assert notifs._server("http://127.0.0.1:20241") == "http://127.0.0.1:20241"


def test_redirect_to_an_internal_address(online, monkeypatch):
    class Answer:
        def __init__(self, target=None):
            self.headers = {"location": target} if target else {}
            self.is_redirect = bool(target)

        def close(self):
            pass

    seen = []

    def get(url, **kwargs):
        seen.append(url)
        assert kwargs["allow_redirects"] is False
        return Answer({"https://public.test/a": "/b", "https://public.test/b": None,
                       "https://public.test/c": "http://piege.test/"}[url])

    monkeypatch.setattr(reseau.requests, "get", get)
    assert not reseau.get("https://public.test/a").is_redirect and seen == ["https://public.test/a", "https://public.test/b"]
    with pytest.raises(reseau.InternalAddress):
        reseau.get("https://public.test/c")
    assert "http://piege.test/" not in seen


def test_home_install_keeps_its_local_calendar(monkeypatch):
    reseau.check("http://192.168.1.10/agenda.ics")  # chez soi, un agenda du réseau local reste permis


# ------------------------------------------------- renvoyer remplace, « par côté »
def test_sending_again_replaces_the_session_of_the_day(relay, fake):  # noqa: F811
    from datetime import date, timedelta

    from foulee import renfo_seances

    sophie = token(relay, "sophie")
    lucas, _ = join(relay, sophie, "lucas", "Lucas B.")
    accept(relay, fake, relay.post("/api/v1/garmin/relier", headers=lucas).json()["adresse"])
    today, later = date.today().isoformat(), (date.today() + timedelta(days=7)).isoformat()

    def send(title, day, key=None, series=3):
        item = renfo_seances.to_item({"titre": title, "exercices": [{"nom": "Squat", "series": series, "reps": "10"}]}, day)
        return relay.post("/api/v1/garmin/perso", headers=lucas, json={**item, "cle": key}).json()["envoi"]

    def planned():
        return sorted((fake.workouts[s["workoutId"]]["workoutName"].removeprefix("Foulée Coach - "), s["date"]) for s in fake.schedules.values())

    assert send("Ma routine", today)["remplace"] is False
    assert send("Ma routine", today, series=5)["remplace"] is True and len(fake.workouts) == 1
    send("Ma routine", later)                                          # un autre jour : une de plus
    assert planned() == sorted([("Ma routine", today), ("Ma routine", later)])
    assert send("Ma routine", today, "abcdef12")["remplace"] is True   # gardée depuis : la même
    assert send("Force", today, "abcdef12")["remplace"] is True        # renommée : la même
    assert planned() == sorted([("Force", today), ("Ma routine", later)])
    assert send("Force", today, "zzzzzz99")["remplace"] is False       # une autre séance gardée, du même nom
    assert len(fake.workouts) == 3


def test_per_side_exercises_make_one_step_per_side():
    from foulee import garmin_training, renfo_seances, renfo_suivi, workout_fit
    from foulee.relais import club

    assert renfo_seances.split_side("10 par jambe") == ("10", "jambe")
    assert renfo_seances.split_side("8 à 12 par bras") == ("8 à 12", "bras")
    assert renfo_seances.split_side("30 s par cote") == ("30 s", "côté")
    assert renfo_seances.split_side("20 alternés") == ("20 alternés", None)
    session = {"titre": "Côtés", "echauffement": False, "etirements": False, "exercices": [
        {"nom": "Bird dog", "series": 3, "reps": "10 par côté", "recup_s": 45},
        {"nom": "Planche latérale", "series": 2, "reps": "30 s par côté", "recup_s": 30}]}
    item = renfo_seances.to_item(session)
    item["blocs"] = club.clean_blocks(item["blocs"])  # comme au relais
    bird, plank = garmin_training.build(item, None)["segments"][0]["steps"]
    left, right, rest = bird["steps"]
    assert bird["repeatValue"] == 3 and (left["durationType"], left["durationValue"]) == ("REPS", 10)
    assert "côté gauche" in left["description"] and "côté droit" in right["description"]
    assert rest["intensity"] == "REST" and [s["durationValue"] for s in plank["steps"]] == [30, 30, 30]
    orders = [bird["stepOrder"], *[s["stepOrder"] for s in bird["steps"]], plank["stepOrder"]]
    assert orders == [1, 2, 3, 4, 5]
    steps = workout_fit.decode(workout_fit.build(item, None))["workout_step_mesgs"]
    assert [s["duration_type"] for s in steps[:4]] == ["reps", "reps", "time", "repeat_until_steps_cmplt"]
    assert steps[0]["notes"].startswith("côté gauche") and steps[3]["duration_value"] == 0
    # en circuit : les deux côtés, puis la transition
    loop = garmin_training.build({**renfo_seances.to_item({**session, "circuit": {"tours": 2, "repos_s": 60}})}, None)
    assert [s["intensity"] for s in loop["segments"][0]["steps"][0]["steps"]] == [
        "INTERVAL", "INTERVAL", "REST", "INTERVAL", "INTERVAL", "REST"]
    # la montre a compté 6 séries (3 par côté) : c'est bien 3 × 10
    done = [{"date": "2026-12-08", "series": 6, "reps": 10, "duree_s": None, "charge_kg": 8.0}]
    advice = renfo_suivi.advise({"nom": "Fente arrière", "series": 3, "reps": "10 par jambe"}, done)
    assert advice["derniere"]["series"] == 3 and advice["conseil"]["charge_kg"] == 10


# ------------------------------------------------------- synchros en parallèle
def test_a_slow_sync_does_not_hold_the_others(relay, monkeypatch):  # noqa: F811
    import threading

    from foulee import config, enligne

    release, done, running, peak = threading.Event(), [], [0], [0]
    lock = threading.Lock()
    profiles = [{"id": f"compte-{n}", "nom": "x", "dossier": "/nulle/part"} for n in range(1, 7)]
    auto = enligne.AutoSync(lambda s: True, dict, lambda m: None, profiles=lambda: profiles, check_every=1.0)

    def one(entry):
        name = config.current_profile()["id"]
        with lock:
            running[0] += 1
            peak[0] = max(peak[0], running[0])
        if name == "compte-1":
            release.wait(10)
        else:
            time.sleep(0.05)
        with lock:
            running[0] -= 1
            done.append(name)
        return {"compte": name}

    monkeypatch.setattr(auto, "_tick_current", one)
    start = time.monotonic()
    auto.tick()
    assert time.monotonic() - start < 3 and sorted(done) == [f"compte-{n}" for n in range(2, 7)]
    assert 2 <= peak[0] <= enligne.PARALLEL_SYNCS
    auto.tick()                                      # le compte lent passe son tour, les autres repassent
    assert done.count("compte-1") == 0 and done.count("compte-2") == 2
    release.set()


# ---------------------------------------------------- fichiers gardés par le navigateur
def test_interface_files_are_kept_until_they_change(tmp_path, monkeypatch):
    import re
    import shutil

    from fastapi.testclient import TestClient

    from foulee import config, statique, web

    copy = tmp_path / "static"
    shutil.copytree(config.STATIC_DIR, copy)
    monkeypatch.setattr(config, "STATIC_DIR", copy)
    monkeypatch.setattr(statique, "_CACHE", {"at": None, "mark": "", "modules": ()})
    client = TestClient(web.create_app())
    page = client.get("/")
    assert page.headers["cache-control"] == "no-cache" and '"/static/js' not in page.text
    modules = re.findall(r'<link rel="modulepreload" href="(/static/v-[0-9a-f]{12}/js/[\w-]+\.js)">', page.text)
    assert len(modules) > 50 and len(set(modules)) == len(modules)
    app = next(m for m in modules if m.endswith("/js/app.js"))
    kept = client.get(app)
    assert kept.status_code == 200 and "immutable" in kept.headers["cache-control"]
    assert kept.content == client.get("/static/js/app.js").content
    assert client.get("/static/js/app.js").headers["cache-control"] == "no-cache"
    # un fichier change : l'adresse change, l'ancienne n'est plus gardée
    (copy / "js" / "format.js").write_text((copy / "js" / "format.js").read_text() + "\n// changé\n")
    statique._CACHE["at"] = None
    assert app not in client.get("/").text and client.get(app).headers["cache-control"] == "no-cache"


def test_the_tests_never_reach_the_internet():
    import requests

    for url in ("https://wbsapi.withings.net/v2/measure", "https://apis.garmin.com/"):
        with pytest.raises(requests.ConnectionError, match="refusé pendant les tests"):
            requests.get(url, timeout=2)
