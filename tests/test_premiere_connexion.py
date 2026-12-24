"""La première connexion d'un élève : le code général du club et celui d'un coach, la demande au coach et sa réponse,
« À compléter » sur l'accueil, et rien d'inventé tant qu'il n'a rien dit (VMA, horaires)."""

from datetime import date, timedelta

import pytest
from test_enligne import ADMIN, PASSWORD, account_id, browser, login
from test_enligne_admin import server  # noqa: F401 (la fixture)

from foulee import analysis, coach, db, schedule
from foulee.relais import club, espaces, store

FORM = {"mot_de_passe": PASSWORD, "mot_de_passe2": PASSWORD, "conditions": "1"}


def signup(app, code, ident, name):
    res = browser(app).post("/inscription", data={**FORM, "code": code, "identifiant": ident, "nom": name,
                                                  "email": f"{ident}@exemple.fr"})
    return res


def boot(client):
    return client.get("/api/bootstrap").json()


def todo(client):
    return [item["id"] for item in boot(client)["en_ligne"]["a_completer"]]


def bearer(app, ident):
    relay = browser(app, "relais.foulee.test")
    token = relay.post("/api/v1/connexion", json={"identifiant": ident, "mot_de_passe": PASSWORD}).json()["jeton"]
    return relay, {"Authorization": f"Bearer {token}"}


def test_nothing_is_made_up_before_he_answers():
    with db.session() as conn:
        settings = db.get_settings(conn)
        assert settings["vma_kmh"] is None and settings["horaires"]["actif"] is False
        assert analysis.pace_bounds(settings) is None
        goal = analysis.objective({**settings, "objectif": {"nom": "10 km", "distance_km": 10, "temps_cible": "50:00"}})
        assert goal["allure_cible"] == "5:00 /km" and goal["pct_vma"] is None
        today = date.today()
        assert analysis.fast_laps(conn, today, today, settings)["sans_vma"] is True
        assert analysis.zones(conn, "allure", today, today, "total", None, settings)["sans_vma"] is True
        # qui a réglé ses anciens « postes » les garde
        db.set_setting(conn, "postes", {"actif": True, "impaires": "soir", "paires": "matin", "jours_ouvres": True})
        assert schedule.effective(db.get_settings(conn))["actif"] is True


@pytest.mark.parametrize(("distance", "temps", "low", "high"), [
    (5, 20 * 60, 15.7, 16.5), (10, 40 * 60, 16.5, 17.3), (10, 60 * 60, 11.3, 12.0), (5, 30 * 60, 10.7, 11.4)])
def test_vma_from_a_recent_race(distance, temps, low, high):
    assert low <= analysis.estimate_vma(distance, temps) <= high


def test_vma_estimate_refuses_nonsense(server):  # noqa: F811
    simon = login(server, "simon")
    ask = lambda **q: simon.get("/api/allures/estimation", params=q)  # noqa: E731
    assert ask(distance=10, temps="51:00").json() == ask(distance=10, temps="51").json()  # « 51 » : des minutes
    for bad in ({"distance": 10, "temps": "abc"}, {"distance": 5, "temps": "5:00"}, {"distance": 42, "temps": "3:00:00"}):
        assert ask(**bad).status_code == 400


def test_the_club_code_serves_many_then_stops(server):  # noqa: F811
    admin = login(server, ADMIN)
    until = (date.today() + timedelta(days=30)).isoformat()
    assert login(server, "simon").post("/api/en-ligne/admin/code-general",
                                       json={"places": 2, "jusqu_au": until}).status_code == 403   # l'administrateur seul
    for bad in ({"places": 1, "jusqu_au": until}, {"places": 50, "jusqu_au": "2020-01-01"}, {"places": 50}):
        assert admin.post("/api/en-ligne/admin/code-general", json=bad).status_code == 400
    made = admin.post("/api/en-ligne/admin/code-general", json={"places": 2, "jusqu_au": until}).json()
    assert made["lien"].endswith(f"/inscription?code={made['code']}") and made["ouvert"]
    qr = admin.get(f"/api/en-ligne/qr/{made['code']}.svg")
    assert qr.headers["content-type"].startswith("image/svg") and b"<svg" in qr.content
    assert browser(server).get(f"/api/en-ligne/qr/{made['code']}.svg").status_code == 401
    page = browser(server).get("/inscription", params={"code": made["code"]}).text
    assert "Le club t'invite" in page and "Tu choisiras ton coach" in page

    assert signup(server, made["code"], "lea", "Léa").status_code == 303
    assert signup(server, made["code"], "tom", "Tom").status_code == 303
    full = signup(server, made["code"], "zoe", "Zoé")
    assert full.status_code == 400 and "places" in full.text
    state = admin.get("/api/en-ligne/admin").json()
    assert state["code_general"]["utilisations"] == 2 and state["code_general"]["ouvert"] is False
    assert state["codes"] == []                               # il a sa carte à lui, pas la liste des codes à usage unique
    assert "lea" in {c["identifiant"] for c in state["comptes"]}

    admin.delete(f"/api/en-ligne/admin/comptes/{account_id('tom')}")          # un compte supprimé rend sa place
    general = admin.get("/api/en-ligne/admin").json()["code_general"]
    assert general["utilisations"] == 1 and general["ouvert"] is True
    assert signup(server, made["code"], "tom2", "Tom").status_code == 303

    new = admin.post("/api/en-ligne/admin/code-general", json={"places": 5, "jusqu_au": until}).json()
    assert signup(server, made["code"], "zoe", "Zoé").status_code == 400   # l'ancien est remplacé
    admin.delete(f"/api/en-ligne/admin/codes/{new['code']}")
    assert signup(server, new["code"], "zoe", "Zoé").status_code == 400    # arrêté
    assert admin.get("/api/en-ligne/admin").json()["code_general"] is None


def test_accounts_opened_before_the_count_are_found(server):  # noqa: F811
    """La première version comptait les inscriptions sans retenir qui : à la mise à jour, on les retrouve."""
    admin_id, simon_id = account_id(ADMIN), account_id("simon")
    with store.session() as conn:
        code = store.create_club_code(conn, admin_id, 10, date.today() + timedelta(days=5))["code"]
        store.join(conn, code=code, ident="lea", name="Léa", password=PASSWORD)
        store.join(conn, code=store.create_invitation(conn, simon_id)["code"], ident="tom", name="Tom", password=PASSWORD)
        conn.execute("ALTER TABLE comptes DROP COLUMN code_general")
    store._COLUMNS_READY.clear()
    with store.session() as conn:
        assert store.club_code(conn)["utilisations"] == 1
        assert store.find(conn, "lea")["code_general"] == code and store.find(conn, "tom")["code_general"] is None


def test_a_coach_code_says_who_invites(server):  # noqa: F811
    simon_id, admin_id = account_id("simon"), account_id(ADMIN)
    with store.session() as conn:
        code = store.create_invitation(conn, simon_id)["code"]
        store.create_invitation(conn, admin_id, "solo")
        assert store.invitations(conn, admin_id) == []   # « Mes élèves » : seulement les codes de son groupe
    assert "Simon C." in browser(server).get("/inscription", params={"code": code}).text
    assert signup(server, code, "lea", "Léa").status_code == 303
    dead = browser(server).get("/inscription", params={"code": code})
    assert dead.status_code == 400 and "déjà utilisé" in dead.text   # dit tout de suite, pas après tout le formulaire
    lea = login(server, "lea")
    assert lea.get("/api/en-ligne/coachs").json()["mon_coach"]["nom"] == "Simon C."
    items = todo(lea)
    assert "partage" in items and "coach" not in items


def test_the_request_waits_then_the_answer_shows(server):  # noqa: F811
    with store.session() as conn:
        store.create_account(conn, ident="paul", name="Paul B.", password=PASSWORD, role="coach")
        store.create_account(conn, ident="lea", name="Léa", password=PASSWORD, role="solo")
    lea = login(server, "lea")
    assert todo(lea)[0] == "coach"
    sharing = {"seances": True, "objectif": False, "sante": True}
    lea.post("/api/en-ligne/coachs/demande", json={"coach_id": account_id("simon"), "partage": sharing})
    state = boot(lea)["en_ligne"]["coach"]
    assert state["demande"]["nom"] == "Simon C." and state["demande"]["relancable"] is False
    assert "coach" not in todo(lea)
    assert lea.post("/api/en-ligne/coachs/relance").status_code == 400      # pas le jour même
    with store.session() as conn:
        assert club.get_accord(conn, store.find(conn, "lea")["id"])["sante"] is True
        conn.execute("UPDATE comptes SET coach_demande_le = '2026-01-01 10:00:00' WHERE identifiant = 'lea'")
    assert lea.post("/api/en-ligne/coachs/relance").json()["demande"]["relancable"] is False
    assert lea.post("/api/en-ligne/coachs/relance").status_code == 400      # une par jour

    relay, simon = bearer(server, "simon")
    assert relay.delete(f"/api/v1/demandes/{account_id('lea')}", headers=simon).status_code == 200
    answer = boot(lea)["en_ligne"]["coach"]
    assert answer["reponse"]["accepte"] is False and answer["reponse"]["nom"] == "Simon C." and answer["demande"] is None
    with store.session() as conn:  # ce qu'elle comptait partager valait pour ce coach-là
        assert club.get_accord(conn, store.find(conn, "lea")["id"]) is None

    lea.post("/api/en-ligne/coachs/demande", json={"coach_id": account_id("paul"), "partage": sharing})
    assert boot(lea)["en_ligne"]["coach"]["reponse"] is None
    relay, paul = bearer(server, "paul")
    relay.post(f"/api/v1/demandes/{account_id('lea')}", headers=paul)
    assert boot(lea)["en_ligne"]["coach"]["reponse"]["accepte"] is True and "partage" not in todo(lea)
    with store.session() as conn:
        assert club.get_accord(conn, store.find(conn, "lea")["id"])["objectif"] is False
    lea.put("/api/en-ligne/coachs/reponse", json={})
    assert boot(lea)["en_ligne"]["coach"]["reponse"] is None


def test_an_old_request_cannot_take_him_from_his_coach(server):  # noqa: F811
    with store.session() as conn:
        store.create_account(conn, ident="paul", name="Paul B.", password=PASSWORD, role="coach")
        store.create_account(conn, ident="lea", name="Léa", password=PASSWORD, role="solo")
        lea, paul, simon = (store.find(conn, name)["id"] for name in ("lea", "paul", "simon"))
        store.ask_coach(conn, lea, simon)
        club.set_accord(conn, lea, {"sante": True})
        store.attach(conn, lea, store.create_invitation(conn, paul)["code"])
        assert store.coach_requests(conn, simon) == []
        assert club.get_accord(conn, lea) is None
        # même si une trace de la demande restait
        conn.execute("UPDATE comptes SET coach_demande = ? WHERE id = ?", (simon, lea))
        with pytest.raises(store.RelayError):
            store.answer_coach_request(conn, simon, lea, True)
        assert store.find(conn, "lea")["coach_id"] == paul


def test_reminders_go_when_done_or_dismissed(server):  # noqa: F811
    with store.session() as conn:
        store.create_account(conn, ident="lea", name="Léa", password=PASSWORD, role="solo")
    lea = login(server, "lea")
    assert todo(lea) == ["coach", "montre", "vma", "calendrier", "objectif", "historique", "horaires"]
    left = lea.put("/api/en-ligne/a-completer", json={"masquer": "calendrier"}).json()["a_completer"]
    assert "calendrier" not in [item["id"] for item in left] and "calendrier" not in todo(lea)
    assert lea.put("/api/en-ligne/a-completer", json={"masquer": "inconnu"}).status_code == 400
    lea.put("/api/settings", json={"vma_kmh": 14.2, "horaires": schedule.preset("bureau")})
    lea.post("/api/objectifs", json={"nom": "10 km", "date": None, "distance_km": 10, "principal": True})
    assert todo(lea) == ["coach", "montre", "historique"]
    # 16, l'ancienne valeur par défaut : on demande une fois si c'est bien la sienne
    lea.put("/api/settings", json={"vma_kmh": 16})
    assert {"id": "vma", "a_confirmer": 16.0} in boot(lea)["en_ligne"]["a_completer"]
    lea.put("/api/en-ligne/a-completer", json={"masquer": "vma"})
    assert "vma" not in todo(lea)


def link_watch(ident, donnees=1):
    with store.session() as conn:
        conn.execute("INSERT INTO garmin_liens(compte_id, garmin_user, jetons, relie_le, donnees) VALUES (?, 'g-1', 'x', ?, ?)",
                     (store.find(conn, ident)["id"], store.now(), donnees))


def test_a_coach_without_a_watch_is_left_in_peace(server):  # noqa: F811
    """« As-tu une montre Garmin ? — Non » : rien à compléter pour lui, plus de bandeau ni de pastille rouge. Le jour où
    il en relie une, tout revient de lui-même."""
    simon = login(server, "simon")
    assert "montre" in todo(simon) and boot(simon)["en_ligne"]["sans_montre"] is False
    simon.put("/api/en-ligne/a-completer", json={"masquer": "montre"})
    state = boot(simon)["en_ligne"]
    assert state["a_completer"] == [] and state["sans_montre"] is True
    # il relance la mise en route et répond « Oui » : les rappels se remettent
    simon.put("/api/en-ligne/a-completer", json={"remettre": "montre"})
    assert "montre" in todo(simon) and boot(simon)["en_ligne"]["sans_montre"] is False
    simon.put("/api/en-ligne/a-completer", json={"masquer": "montre"})
    link_watch("simon")
    assert "vma" in todo(simon) and boot(simon)["en_ligne"]["sans_montre"] is False


def test_the_watch_reminder_closes_for_good(server):  # noqa: F811
    """Fermé dans la liste, « Relie ta montre » revenait en bandeau, en haut de chaque page. Et une montre reliée sans
    l'accord pour ses données n'est plus « à relier » : c'est l'accord qui manque."""
    with store.session() as conn:
        store.create_account(conn, ident="lea", name="Léa", password=PASSWORD, role="solo")
    lea = login(server, "lea")
    lea.put("/api/en-ligne/a-completer", json={"masquer": "montre"})
    assert boot(lea)["en_ligne"]["sans_montre"] is True and "vma" in todo(lea) and "montre" not in todo(lea)
    link_watch("lea", donnees=0)
    assert todo(lea)[:2] == ["coach", "donnees"] and boot(lea)["en_ligne"]["sans_montre"] is False
    lea.put("/api/en-ligne/a-completer", json={"masquer": "donnees"})
    assert not {"montre", "donnees"} & set(todo(lea))


def test_the_guided_setup_resumes_where_he_stopped(server):  # noqa: F811
    simon = login(server, "simon")
    simon.put("/api/en-ligne/mise-en-route", json={"etape": "coureur"})
    state = boot(simon)["en_ligne"]
    assert state["mise_en_route"] is None and state["mise_en_route_etape"] == "coureur"
    simon.put("/api/en-ligne/mise-en-route", json={})
    state = boot(simon)["en_ligne"]
    assert state["mise_en_route"] and state["mise_en_route_etape"] is None


def test_sharing_follows_as_soon_as_the_coach_accepts(server, monkeypatch):  # noqa: F811
    """Sans attendre que l'élève rouvre Foulée : son espace devient celui d'un élève, et l'extrait part."""
    sent = []
    monkeypatch.setattr(coach, "exchange_quietly", lambda conn: sent.append(coach.role(conn)))
    with store.session() as conn:
        store.create_account(conn, ident="lea", name="Léa", password=PASSWORD, role="solo")
    lea = login(server, "lea")
    boot(lea)
    lea.post("/api/en-ligne/coachs/demande", json={"coach_id": account_id("simon"), "partage": {"seances": True}})
    with espaces.using(account_id("lea")), db.session() as conn:
        assert coach.role(conn) == "solo" and coach.local_accord(conn)["seances"] is True
    relay, simon = bearer(server, "simon")
    relay.post(f"/api/v1/demandes/{account_id('lea')}", headers=simon)
    assert sent == ["eleve"]
