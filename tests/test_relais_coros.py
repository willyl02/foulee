"""Les montres COROS, côté envois : une séance de l'Atelier ou du coach dans le calendrier COROS, un parcours, deux montres à la
fois, délier ; et la nouveauté fermée à qui elle n'est pas ouverte."""

from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
from fake_coros import FakeCoros, night
from test_enligne import PASSWORD, account_id, browser, login, server  # noqa: F401
from test_relais_garmin import BLOCKS, FakeGarmin

from foulee import calendrier, coach, db, enligne_compte, sync, views
from foulee.coros import client
from foulee.relais import coros, espaces, garmin, montres, service, store

TODAY = date.today()
SOON, LATER = (TODAY + timedelta(days=2)).isoformat(), (TODAY + timedelta(days=5)).isoformat()
SESSION = {"titre": "Seuil 3 × 10", "sport": "course", "blocs": BLOCKS, "consigne": "Régulier"}


class Group:
    """Simon, coach ; Lucas, son élève ; les montres COROS ouvertes à tous."""

    def __init__(self, app, mine, other):
        self.app, self.coros, self.garmin = app, mine, other
        with store.session() as conn:
            simon = store.find(conn, "simon")["id"]
            self.id = store.create_account(conn, ident="lucas", name="Lucas B.", password=PASSWORD, role="eleve", coach_id=simon)["id"]
            service.update(conn, {"coros": True})
        self.simon, self.lucas = login(app, "simon"), login(app, "lucas")
        self.lucas.get("/api/bootstrap")                              # son espace se crée, relié au relais
        self.simon.get("/api/bootstrap")

    def link(self):
        url = self.lucas.post("/api/en-ligne/coros/relier", json={}).json()["adresse"]
        return self.accept(url)

    def accept(self, url, who=None):
        state, code = self.coros.accept(url)
        page = (who or self.lucas).get("/coros/retour", params={"state": state, "code": code})
        assert page.status_code == 200 and "Compte COROS relié" in page.text and "revenir dans Foulée" in page.text, page.text
        return page.text

    def alone(self, *, link=True):
        """Marie, sans coach : son numéro et son navigateur."""
        with store.session() as conn:
            ident = store.create_account(conn, ident="marie", name="Marie", password=PASSWORD, role="solo")["id"]
        app = login(self.app, "marie")
        app.get("/api/bootstrap")
        if link:
            self.accept(app.post("/api/en-ligne/coros/relier", json={}).json()["adresse"], app)
        return ident, app

    def link_garmin(self):
        url = self.lucas.post("/api/en-ligne/garmin/relier", json={}).json()["adresse"]
        assert "garmin.com" in url
        with store.session() as conn:                                 # le faux Garmin a sa propre adresse de retour : on pose le lien
            conn.execute("INSERT INTO garmin_liens(compte_id, garmin_user, jetons, relie_le, donnees) VALUES (?,?,?,?,1)",
                         (self.id, "garmin-user-1", garmin._seal({"access": "acces-0", "refresh": "renouv-0", "expire": 9e12}), store.now()))

    def propose(self, day=SOON, title="VMA courte", sport="course"):
        res = self.simon.post("/api/coach/r/propositions", json={"eleves": [self.id], "date": day, "titre": title, "sport": sport,
                                                                 "blocs": BLOCKS, "consigne": "Relâché"})
        assert res.status_code == 200, res.text
        return res.json()["propositions"][0]["id"]

    def planned(self):
        return sorted((i["date"], i["course"]["courseName"]) for i in self.coros.schedule.values())


@pytest.fixture
def group(server, monkeypatch):  # noqa: F811
    mine, other = FakeCoros(), FakeGarmin()
    monkeypatch.setattr(client, "transport", mine)
    monkeypatch.setattr(garmin, "transport", other)

    def send(method, url, *, headers, payload):
        path = "/" + url.split("://", 1)[1].split("/", 1)[1]
        response = browser(server, "relais.foulee.test").request(method, path, headers=headers, json=payload)
        return response.status_code, response.json() if response.content else {}

    monkeypatch.setattr(coach, "transport", send)
    ready = Group(server, mine, other)
    monkeypatch.setattr(coros, "on_linked", None)                     # la première synchro partirait dans un fil : chaque test la lance
    return ready


def key(day):
    return day.replace("-", "")


# ------------------------------------------------------------------- l'Atelier
def test_my_own_session_is_corrected_not_doubled(group):
    group.link()
    session = {"titre": "Seuil 3 × 10", "sport": "course", "date": SOON, "blocs": BLOCKS, "id": "seance-abc"}
    first = group.lucas.post("/api/atelier/seance/montre", json={"seance": session, "date": SOON}).json()
    assert first["envoi"]["marque"] == "coros" and first["envoi"]["date"] == SOON and not first["envoi"]["remplace"], first
    assert group.planned() == [(key(SOON), "Foulée Coach - Seuil 3 × 10")]
    # renommée puis renvoyée : la même, corrigée sur place
    again = group.lucas.post("/api/atelier/seance/montre", json={"seance": {**session, "titre": "Seuil long"}, "date": SOON}).json()
    assert again["envoi"]["remplace"] and group.planned() == [(key(SOON), "Foulée Coach - Seuil long")]
    # le même seuil, un autre jour : une séance de plus, comme avec une Garmin
    more = group.lucas.post("/api/atelier/seance/montre", json={"seance": {**session, "titre": "Seuil long"}, "date": LATER}).json()
    assert more["envoi"]["date"] == LATER and not more["envoi"]["remplace"]
    assert group.planned() == [(key(SOON), "Foulée Coach - Seuil long"), (key(LATER), "Foulée Coach - Seuil long")]
    # le calendrier de Foulée les a toutes les deux, une fois chacune, avant comme après la lecture de celui de COROS
    group.coros.nights[TODAY.isoformat()] = night()
    with espaces.using(group.id), db.session() as conn:
        mine = lambda: [(p["date"], p["titre"]) for p in calendrier.plan(conn, TODAY, TODAY + timedelta(days=9)) if p["origine"] == "coros"]  # noqa: E731
        assert mine() == [(SOON, "Seuil long"), (LATER, "Seuil long")]
        assert sync.run(sources=["coros"])["statut"] == "ok"
        assert mine() == [(SOON, "Seuil long"), (LATER, "Seuil long")]


def test_a_session_of_my_plan_moves(group):
    """Une séance de plan n'a qu'une date. COROS ne sait pas la déplacer : l'ancienne dit d'elle-même qu'elle ne compte plus."""
    group.link()
    item = {"titre": "Seuil 3 × 10", "sport": "course", "blocs": BLOCKS, "vma_kmh": 16.0, "cle": "plan-1-2-0"}
    with store.session() as conn:
        account = store.find(conn, "lucas")
        for day in (SOON, LATER):
            assert coros.personal_send(conn, account, {**item, "date": day})["envoi"]["date"] == day
    assert group.planned() == [(key(SOON), "Annulée : Foulée Coach - Seuil 3 × 10"), (key(LATER), "Foulée Coach - Seuil 3 × 10")]
    with espaces.using(group.id):
        assert sync.run(sources=["coros"])["sources"]["coros"]["prevues"] == 0   # celle du plan est dans Foulée par son plan, pas par COROS


def test_what_coros_cannot_take_is_said_plainly(group):
    group.link()
    strength = {"titre": "Gainage", "exercices": [{"nom": "Planche", "series": 3, "reps": "45 s", "recup_s": 30}]}
    res = group.lucas.post("/api/renfo/seance/montre", json={"seance": strength, "date": SOON})
    assert res.status_code == 400 and "séance de renfo" in res.json()["detail"]
    far = (TODAY + timedelta(days=120)).isoformat()
    res = group.lucas.post("/api/atelier/seance/montre", json={"seance": {**SESSION}, "date": far})
    assert res.status_code == 400 and "90 jours" in res.json()["detail"]
    assert group.planned() == []


def test_the_preview_shows_what_coros_will_show(group):
    """« Dans ton calendrier COROS » : le nom et le commentaire tels qu'ils partiront, ou pourquoi la séance ne partira pas."""
    ask = lambda session: group.lucas.post("/api/atelier/apercu", json={"seance": session, "marque": "coros"}).json()  # noqa: E731
    shown = ask(SESSION)
    group.link()
    group.lucas.post("/api/atelier/seance/montre", json={"seance": SESSION, "date": SOON})
    sent, = group.coros.schedule.values()
    assert shown == {"nom": sent["course"]["courseName"], "commentaire": sent["course"]["courseDescription"]}
    assert "natation" in ask({**SESSION, "sport": "natation"})["refus"] and ask({"titre": "Vide", "blocs": []})["nom"] == ""


def test_a_week_of_my_plan_leaves_without_its_strength_session(group, monkeypatch):
    """COROS ne prend pas le renfo : le reste de la semaine part quand même, et Foulée dit laquelle manque."""
    group.link()
    week = {"num": 1, "seances": [{"date": SOON, "titre": "Seuil 3 × 10", "sport": "course", "type": "seuil", "blocs": BLOCKS},
                                  {"date": LATER, "titre": "Gainage", "sport": "renfo", "type": "renfo", "blocs": [],
                                   "renfo": {"exercices": [{"nom": "Planche", "series": 3, "reps": "45 s", "recup_s": 30}]}}]}
    real = coach._authed
    monkeypatch.setattr(coach, "_authed", lambda conn, method, path, payload=None, **more:
                        {"plan": {"semaines": [week], "parametres": {"vma_kmh": 15}}} if "/plans/" in path else real(conn, method, path, payload, **more))
    with espaces.using(group.id), db.session() as conn:
        done = coach.send_my_plan_week(conn, 1, 1, watch=True)
    assert done["montre"] == 1 and len(done["erreurs"]) == 1 and "Gainage" in done["erreurs"][0] and "renfo" in done["erreurs"][0]
    assert group.planned() == [(key(SOON), "Foulée Coach - Seuil 3 × 10")]
    # l'accès retiré : où aller, et chez qui
    group.coros.revoked = True
    with espaces.using(group.id), db.session() as conn:
        again = coach.send_my_plan_week(conn, 1, 1, watch=True)
    assert again["a_relier"] and again["marque"] == "coros" and "coros.com" in again["adresse"]


def test_an_answer_that_never_came_does_not_make_two_sessions(group):
    """COROS a créé la séance, mais sa réponse s'est perdue : Foulée la retrouve au lieu d'en créer une seconde."""
    group.link()
    group.coros.silent.add("createScheduledWorkout")
    res = group.lucas.post("/api/atelier/seance/montre", json={"seance": SESSION, "date": SOON})
    assert res.status_code == 200 and res.json()["envoi"]["date"] == SOON, res.text
    assert len(group.planned()) == 1
    group.coros.silent.clear()
    group.lucas.post("/api/atelier/seance/montre", json={"seance": {**SESSION, "consigne": "Plus souple"}, "date": SOON})
    assert len(group.planned()) == 1
    # et s'il ne répond vraiment pas, on le dit, sans rien noter comme envoyé
    group.coros.down = True
    res = group.lucas.post("/api/atelier/seance/montre", json={"seance": {**SESSION, "titre": "Autre"}, "date": SOON})
    assert res.status_code == 502 and "ne répond pas" in res.json()["detail"]


# --------------------------------------------------------------------- le coach
def test_coach_sends_edits_and_deletes(group):
    ident = group.propose()
    waiting = group.simon.post("/api/coach/montres", json={"propositions": [ident]}).json()
    assert waiting["non_reliees"] == ["Lucas B."] and group.planned() == []
    group.link()
    flags = {e["id"]: e["montre"] for e in group.simon.get("/api/coach/r/groupe").json()["eleves"]}
    assert flags[group.id] == {"relie": True, "coach_peut_envoyer": True, "marque": "coros"}
    assert group.simon.post("/api/coach/montres", json={"propositions": [ident]}).json()["envoyees"] == ["Lucas B."]
    assert group.planned() == [(key(SOON), "Foulée Coach - VMA courte")]
    shown = group.lucas.get("/api/coach/moi").json()
    assert shown["montre"]["marque"] == "coros" and shown["montre"]["relie"]
    assert next(p for p in shown["propositions"] if p["id"] == ident)["montre"]["a_jour"]
    # il la modifie : elle est corrigée chez COROS sans qu'il y pense
    group.simon.put(f"/api/coach/r/propositions/{ident}", json={"date": SOON, "titre": "VMA longue", "sport": "course", "blocs": BLOCKS})
    assert group.planned() == [(key(SOON), "Foulée Coach - VMA longue")]
    # il la supprime : elle reste dans COROS, et dit pourquoi
    group.simon.delete(f"/api/coach/r/propositions/{ident}")
    assert group.planned() == [(key(SOON), "Annulée : Foulée Coach - VMA longue")]
    kept = next(iter(group.coros.schedule.values()))["course"]
    assert "Supprimée par ton coach" in kept["courseDescription"] and "supprime-la" in kept["courseDescription"]
    # l'élève ne veut pas que son coach envoie : respecté
    group.lucas.put("/api/coach/garmin", json={"coach_peut_envoyer": False})
    other = group.propose(title="Footing")
    assert group.simon.post("/api/coach/montres", json={"propositions": [other]}).json()["refusees"] == ["Lucas B."]


def test_a_past_session_is_not_sent_again(group):
    group.link()
    ident = group.propose(day=TODAY.isoformat())
    group.simon.post("/api/coach/montres", json={"propositions": [ident]})
    with store.session() as conn:                                     # deux jours ont passé
        day = (TODAY - timedelta(days=2)).isoformat()
        conn.execute("UPDATE propositions SET date = ? WHERE id = ?", (day, ident))
        conn.execute("UPDATE coros_envois SET date = ?", (day,))
    before = len(group.coros.calls)
    group.simon.put(f"/api/coach/r/propositions/{ident}", json={"date": day, "titre": "VMA (faite)", "sport": "course", "blocs": BLOCKS})
    group.simon.delete(f"/api/coach/r/propositions/{ident}")
    assert len(group.coros.calls) == before


def test_sending_first_links_then_sends(group):
    ident = group.propose()
    with store.session() as conn:                                     # sa montre est une COROS, dont l'accès a été retiré
        conn.execute("INSERT INTO coros_liens(compte_id, jetons, relie_le, refus_le) VALUES (?,?,?,?)", (group.id, "x", store.now(), store.now()))
    res = group.lucas.post(f"/api/coach/seances/{ident}/montre").json()
    assert res["a_relier"] and res["marque"] == "coros" and "mcpeu.coros.com/oauth2/authorize" in res["adresse"]
    assert "VMA courte" in group.accept(res["adresse"]) and group.planned() == [(key(SOON), "Foulée Coach - VMA courte")]


# ------------------------------------------------------------------ deux montres
def test_an_access_given_from_another_browser_is_confirmed(group):
    """Un lien d'accord préparé par un autre et envoyé à un membre : en acceptant, il donnait ses nuits et ses séances au compte de
    l'autre. La page dit à quel compte la montre va être reliée, et attend un oui."""
    url = group.lucas.post("/api/en-ligne/coros/relier", json={}).json()["adresse"]
    state, code = group.coros.accept(url)
    for other in (group.simon, browser(group.app, "app.foulee.test")):        # un autre membre ; un navigateur sans session
        page = other.get("/coros/retour", params={"state": state, "code": code})
        assert page.status_code == 200 and "Lucas B." in page.text and "Oui, c'est mon compte" in page.text
        with store.session() as conn:
            assert coros.link_row(conn, group.id) is None and coros.waiting_for(conn, state)["nom"] == "Lucas B."
    done = browser(group.app, "app.foulee.test").post("/coros/retour", data={"state": state, "code": code})   # son iPhone : Safari, sans session
    assert done.status_code == 200 and "Compte COROS relié" in done.text and "Revenir dans Foulée" not in done.text
    with store.session() as conn:
        assert coros.usable(coros.link_row(conn, group.id)) and coros.waiting_for(conn, state) is None
    again = group.simon.get("/coros/retour", params={"state": state, "code": code})
    assert again.status_code == 400 and "Lien expiré" in again.text and "Lucas" not in again.text


def test_changing_from_garmin_to_coros_keeps_the_past(group):
    group.link_garmin()
    with espaces.using(group.id), db.session() as conn:
        conn.execute("INSERT INTO activities(id, source, source_id, start_local, date, sport, load) VALUES "
                     "('garmin:1', 'garmin', '1', '2026-11-01 10:00:00', '2026-11-01', 'course', 80)")
        db.put_daily(conn, "2026-11-01", {"sleep_s": 27000})
    group.coros.nights[TODAY.isoformat()] = night()
    group.coros.activity(datetime.combine(TODAY - timedelta(days=1), datetime.min.time()) + timedelta(hours=9))
    group.link()
    with espaces.using(group.id):
        sync.run(sources=["coros"])
    boot = group.lucas.get("/api/bootstrap").json()
    assert boot["en_ligne"]["montre"] == "coros" and boot["en_ligne"]["garmin"]["relie"] and boot["en_ligne"]["coros"]["garmin"]
    assert [c["cle"] for c in boot["connexions"]][:2] == ["garmin", "coros"]
    # ses séances partent sur la nouvelle ; il peut en décider autrement
    group.lucas.post("/api/atelier/seance/montre", json={"seance": SESSION, "date": SOON})
    assert len(group.planned()) == 1
    assert group.lucas.put("/api/en-ligne/coros", json={"principale": False}).json()["principale"] is False
    with store.session() as conn:
        assert montres.brand(conn, group.id) == "garmin"
    group.lucas.put("/api/en-ligne/coros", json={"principale": True})
    # il délie Garmin : son passé reste, et compte toujours avec le reste
    group.lucas.delete("/api/en-ligne/garmin")
    with espaces.using(group.id), db.session() as conn:
        assert {r["source"] for r in conn.execute("SELECT DISTINCT source FROM activities")} == {"garmin", "coros"}
    # il le fait effacer : ce qui venait de Garmin s'en va, le reste ne lui appartient pas
    group.lucas.delete("/api/en-ligne/garmin?effacer=1")
    with espaces.using(group.id), db.session() as conn:
        assert [r["source"] for r in conn.execute("SELECT DISTINCT source FROM activities")] == ["coros"]
        assert conn.execute("SELECT COUNT(*) FROM daily WHERE source = 'garmin'").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM daily WHERE source = 'coros' AND metric = 'sleep_s'").fetchone()[0] == 1
        assert enligne_compte.device(conn) == "COROS PACE 3"


def test_unlinking_coros_keeps_or_erases(group):
    group.coros.nights[TODAY.isoformat()] = night()
    group.link()
    with espaces.using(group.id):
        sync.run(sources=["coros"])
    state = group.lucas.get("/api/en-ligne/coros").json()
    assert state["relie"] and state["nuits"] == 1 and state["montre"] == "COROS PACE 3" and not state["charge_melangee"]
    assert group.lucas.delete("/api/en-ligne/coros").json()["relie"] is False and group.coros.revoked
    with espaces.using(group.id), db.session() as conn:
        assert conn.execute("SELECT COUNT(*) FROM daily WHERE source = 'coros'").fetchone()[0]
        assert "coros" not in sync.active_sources()
    group.coros.revoked = False
    group.link()
    group.lucas.delete("/api/en-ligne/coros?effacer=1")
    with espaces.using(group.id), db.session() as conn:
        assert conn.execute("SELECT COUNT(*) FROM daily WHERE source = 'coros'").fetchone()[0] == 0
        assert db.get_meta(conn, "coros_montre") is None


def test_without_a_coach_the_calendar_of_coros_is_enough(group):
    """Ni coach, ni lien iCal : le calendrier de COROS est le sien. La vue arrive avec la montre, la séance de l'Atelier aussitôt envoyée."""
    marie, app = group.alone(link=False)

    def shown():
        return [v["id"] for v in app.get("/api/bootstrap").json()["vues"]]

    def planned():
        seen = app.get("/api/calendrier", params={"start": TODAY.isoformat(), "end": LATER}).json()
        return [(e["date"], e["titre"], e["origine"], e["sur_montre"], len(e["blocs"])) for e in seen["evenements"]]

    assert "calendrier" not in shown() and app.get("/api/bootstrap").json()["calendrier"]["coros"] is False
    group.accept(app.post("/api/en-ligne/coros/relier", json={}).json()["adresse"], app)
    boot = app.get("/api/bootstrap").json()
    assert "calendrier" in shown() and boot["calendrier"]["coros"] is True and boot["calendrier"]["lu_le"] is None
    # la séance de l'Atelier se voit tout de suite, et la lecture du calendrier COROS ne la montre pas une seconde fois
    assert app.post("/api/atelier/seance/montre", json={"seance": SESSION, "date": SOON}).status_code == 200
    assert planned() == [(SOON, "Seuil 3 × 10", "coros", True, len(BLOCKS))]
    with espaces.using(marie):
        sync.run(sources=["coros"])
    assert planned() == [(SOON, "Seuil 3 × 10", "coros", True, len(BLOCKS))]
    status = app.get("/api/calendrier/statut").json()
    assert status["coros"] and status["lu_le"] and status["a_venir"] == 1 and status["vue"] == "calendrier" and not status["masque"]
    assert app.get("/api/semaine", params={"day": SOON}).json()["sources"][-1]["nom"] == "Calendrier COROS"
    # renommée puis renvoyée : la même, corrigée ici comme là-bas ; supprimée dans l'appli COROS, elle quitte Foulée à la lecture suivante
    app.post("/api/atelier/seance/montre", json={"seance": {**SESSION, "id": "a1b2c3d4"}, "date": LATER})
    app.post("/api/atelier/seance/montre", json={"seance": {**SESSION, "id": "a1b2c3d4", "titre": "Seuil long"}, "date": LATER})
    assert [(d, t) for d, t, *_ in planned()] == [(SOON, "Seuil 3 × 10"), (LATER, "Seuil long")]
    group.coros.schedule = {n: s for n, s in group.coros.schedule.items() if s["date"] == key(LATER)}
    with espaces.using(marie):
        sync.run(sources=["coros"])
    assert [(d, t) for d, t, *_ in planned()] == [(LATER, "Seuil long")]
    # une vue retirée à la main ne revient pas à la synchro suivante
    app.delete("/api/views/calendrier")
    with espaces.using(marie):
        sync.run(sources=["coros"])
    assert "calendrier" not in shown()
    # déliée : ce qui venait de COROS et n'est pas encore passé s'en va, et la vue avec
    app.delete("/api/en-ligne/coros")
    boot = app.get("/api/bootstrap").json()
    assert planned() == [] and boot["calendrier"]["coros"] is False and "calendrier" not in shown()


def test_a_watch_linked_before_the_view_gets_it_too(group):
    """Reliée avant que la vue « Calendrier » vienne avec la montre : elle arrive à la synchro suivante, sans rien relier de nouveau."""
    marie, app = group.alone()
    with espaces.using(marie), db.session() as conn:
        views.sync_calendar_view(conn, False)
        db.delete_meta(conn, calendrier.COROS)
        conn.commit()
    boot = app.get("/api/bootstrap").json()
    assert "calendrier" not in [v["id"] for v in boot["vues"]] and not boot["calendrier"]["coros"]
    with espaces.using(marie):
        sync.run(sources=["coros"])
    boot = app.get("/api/bootstrap").json()
    assert "calendrier" in [v["id"] for v in boot["vues"]] and boot["calendrier"]["coros"] and boot["calendrier"]["lu_le"]


def test_my_data_and_the_admin_page_know_the_watch(group):
    """« Télécharger mes données » nomme les fichiers de la montre comme les séances ; l'administration compte les COROS."""
    from fake_garmin import make_fit
    from foulee import enligne_admin, enligne_donnees

    start = datetime.combine(TODAY - timedelta(days=1), datetime.min.time()) + timedelta(hours=9)
    group.coros.activity(start, name="Footing du matin", minutes=20, km=3.8, fit=make_fit(start, minutes=20))
    group.link()
    with espaces.using(group.id):
        sync.run(sources=["coros"])
        with db.session(readonly=True) as conn:
            names = [name for name, _ in enligne_donnees._heavy(conn)]
    assert any(n.endswith("Footing du matin.fit") for n in names) and any("coros" in n for n in names), names
    with store.session() as conn:
        conn.execute("UPDATE comptes SET admin = 1 WHERE identifiant = 'simon'")
    rows = {c["identifiant"]: c for c in group.simon.get("/api/en-ligne/admin").json().get("comptes", [])}
    if rows:                                                          # (la page d'administration demande son code)
        assert rows["lucas"]["coros"] and not rows["lucas"]["garmin"]
    assert "coros_liens" in Path(enligne_admin.__file__).read_text(encoding="utf-8")


def test_deleting_the_account_gives_the_access_back(group):
    group.link()
    with store.session() as conn:
        store.delete_account(conn, group.id)
        assert conn.execute("SELECT COUNT(*) FROM coros_liens").fetchone()[0] == 0
    assert group.coros.revoked and not espaces.exists(group.id)


# ------------------------------------------------------------------ les parcours
ROUTE = {"cle": "p0123456789ab", "nom": "Boucle du plateau", "sport": "trail",
         "points": [[48.0 + i / 1000, 2.0, 100.0 + i] for i in range(12)]}


def test_a_route_goes_to_the_coros_app(group):
    group.link()
    with store.session() as conn:
        sent = montres.send_route(conn, group.id, ROUTE)
        assert sent["envoi"]["marque"] == "coros"
        assert group.coros.routes[0]["name"] == "Boucle du plateau" and group.coros.routes[0]["gpx"].count("<trkpt") == 12
        with pytest.raises(garmin.GarminError, match="déjà dans ton appli COROS"):
            montres.send_route(conn, group.id, ROUTE)
        assert montres.remove_route(conn, group.id, ROUTE["cle"]) == {"ok": True, "reste": True}   # à supprimer là-bas
        assert montres.remove_route(conn, group.id, ROUTE["cle"]) == {"ok": True}


# ------------------------------------------------------------- à qui c'est ouvert
def test_open_to_all_unless_the_club_takes_it_away(group):
    """En test, le réglage disait « admin » ou « testeurs » : une telle valeur, encore en base, ne referme rien."""
    with store.session() as conn:
        conn.execute("UPDATE meta SET value = ? WHERE key = ?", ('{"coros": "testeurs"}', service.KEY))
        assert service.get(conn)["coros"] is True
        service.update(conn, {"coros": False})
    assert group.lucas.post("/api/en-ligne/coros/relier", json={}).status_code in (403, 404)
    boot = group.lucas.get("/api/bootstrap").json()["en_ligne"]
    assert boot["fonctions"]["coros"] is False and boot["nouveautes"] == {} and boot["coros"]["ouvert"] is False
    with store.session() as conn:
        with pytest.raises(coros.CorosRefusal):
            coros.authorize_url(conn, group.id)
        service.update(conn, {"coros": True})
    group.link()
    with espaces.using(group.id):
        assert "coros" in sync.active_sources()
    # refermée : plus de synchro, plus d'envoi, et rien n'est perdu
    with store.session() as conn:
        service.update(conn, {"coros": False})
        assert montres.brand(conn, group.id) is None and coros.link_row(conn, group.id) is not None
    with espaces.using(group.id):
        assert "coros" not in sync.active_sources()


# ------------------------------------------------------------- vérifier du serveur
def test_check_command_says_what_is_read_without_giving_it_away(group):
    from foulee import cli_coros

    said = []
    assert cli_coros.run("tester", None, said.append) == 0 and "app.foulee.test/coros/retour" in " ".join(said)
    assert cli_coros.run("verifier", "lucas", said.append) == 1 and "n'a pas relié" in said[-1]
    group.link()
    for back in range(5):
        day = (TODAY - timedelta(days=back)).isoformat()
        group.coros.nights[day], group.coros.hrv[day] = night(), "HRV Avg: 61 ms"
        group.coros.days[day] = "Steps: 9,000 | Resting HR: 47 bpm | Naps Mood: 3"
    group.coros.activity(datetime.combine(TODAY - timedelta(days=1), datetime.min.time()) + timedelta(hours=9), name="Footing chez Mamie")
    group.coros.device = "1. COROS PACE 9 Ultra"
    group.coros.recovery = "Form today: 71 out of 100, near Rennes 35"     # une tournure que Foulée ne connaît pas
    group.coros.renamed.add("uploadRouteFile")
    said.clear()
    assert cli_coros.run("verifier", "lucas", said.append) == 0
    text = "\n".join(said)
    assert "✓ Séances : 1 lue(s) sur 1" in text and "✓ Nuits : 5 jour(s)" in text and "pas encore utilisés : naps mood" in text
    assert "    Naps Mood: #" in text                                     # la ligne, pour en apprendre la forme
    assert "✗ 1 outil(s) introuvable(s)" in text and "uploadRouteFile (l'envoi d'un parcours)" in text
    assert "! Fichier d'une séance" in text and "! Récupération" in text and "Form today: ## out of ###" in text
    assert "71" not in text and "Mamie" not in text and "acces-" not in text
    assert "Mamie" not in cli_coros.masked("1. Outdoor Run — 2026-12-20\n   Location: Footing chez Mamie\nLabelId: 12 | SportType: 100")
    assert cli_coros.run("relire", "lucas", said.append) == 0
    assert cli_coros.run(None, None, said.append) == 0 and "lucas" in "\n".join(said)


def test_check_command_tells_nothing_yet_from_not_understood(group):
    """Un compte COROS sans montre, tel que le vrai le raconte : rien à corriger dans Foulée, et il ne crie pas au loup."""
    from foulee import cli_coros

    group.link()
    group.coros.device = "No COROS devices found for the last 30 days."
    group.coros.activity(datetime.combine(TODAY - timedelta(days=1), datetime.min.time()) + timedelta(hours=9), name="Footing chez Mamie")
    group.lucas.post("/api/atelier/seance/montre", json={"seance": SESSION, "date": SOON})
    said = []
    assert cli_coros.run("verifier", "lucas", said.append) == 0
    text = "\n".join(said)
    assert "– Montre : aucune sur ce compte" in said and "– Nuits : rien encore" in said and "– VFC : rien encore" in said
    assert "– Journées : rien encore" in said and "✓ Calendrier : 1 séance(s) prévue(s) lue(s) sur 1" in said
    assert "Ça se remplira avec une montre" in text and "Mamie" not in text and "Seuil" not in text
    # une séance du calendrier que Foulée ne lirait pas : montrée, sans son nom
    group.coros.trouble["queryTrainingSchedule"] = "Training Schedule\nTue 29 Dec\nSeuil avec Lucas\nidInPlan: 4\nDistance: 10 km"
    said.clear()
    cli_coros.run("verifier", "lucas", said.append)
    text = "\n".join(said)
    assert "! Calendrier : 0 séance(s) prévue(s) lue(s) sur 1" in said and "Lucas" not in text and "    idInPlan: #" in text


def test_every_tool_foulee_calls_is_watched():
    import re
    from pathlib import Path

    from foulee.coros import OUTILS

    root = Path(coros.__file__).parents[1]
    called = set()
    for name in ("coros/sync.py", "relais/coros.py", "cli_coros.py"):
        called |= set(re.findall(r'(?:\.call|days_of)\(\s*"([A-Za-z]+)"', (root / name).read_text(encoding="utf-8")))
    assert called == set(OUTILS)
