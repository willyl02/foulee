"""Page d'administration de Foulée en ligne : les réglages du service pour tous (diffusion du club au choix,
inscriptions, validation des comptes, durée des codes, fonctions proposées, synchro automatique, annonce du club,
maintenance) et l'état du serveur."""

from datetime import date, datetime, timedelta

import pytest
from test_enligne import ADMIN, PASSWORD, account_id, browser, login

from foulee import db, enligne, sync, vault
from foulee.enligne import create_online_app
from foulee.relais import espaces, garmin, hotes, notifs, service, store
from foulee.relais.app import create_relay_app
from foulee.vitrine import create_site_app


@pytest.fixture
def server():
    hotes.forget()
    garmin.save_app("11111111-2222-3333-4444-555555555555", "secret-de-test", "relais.foulee.test")
    with store.session() as conn:
        store.create_account(conn, ident=ADMIN, name="William", password=PASSWORD, role="coach", admin=True)
        store.create_account(conn, ident="simon", name="Simon C.", password=PASSWORD, role="coach")
    yield hotes.Dispatch(create_relay_app(), create_online_app, create_site_app)
    hotes.forget()


def admin_set(app, **values):
    res = login(app, ADMIN).put("/api/en-ligne/admin/service", json=values)
    assert res.status_code == 200, res.text
    return res.json()["service"]


def test_settings_are_checked_and_keep_their_defaults():
    with store.session() as conn:
        assert service.get(conn) == service.DEFAULTS
        for bad in ({"codes_jours": 0}, {"codes_jours": "beaucoup"}, {"synchro_min": 5}, {"inscriptions": "oui"},
                    {"diffusion": ["partenaire", "mot_de_passe"]}, {"inconnu": True},
                    {"annonce": {"texte": "x" * 400}}, {"annonce": {"texte": "Séance", "lien": "javascript:alert(1)"}},
                    {"annonce": {"texte": "Séance", "jusqu_au": "demain"}}):
            with pytest.raises(service.ServiceError):
                service.update(conn, bad)
        saved = service.update(conn, {"codes_jours": 14, "diffusion": ["logos", "partenaire"],
                                      "annonce": {"texte": "  Séance   de côtes  ", "lien": "club.example.fr"}})
        assert saved["codes_jours"] == 14 and saved["diffusion"] == ["partenaire", "logos"]
        assert saved["annonce"]["texte"] == "Séance de côtes" and saved["annonce"]["lien"] == "https://club.example.fr"
        assert saved["annonce"]["id"].startswith("a") and saved["inscriptions"] is True
        assert service.update(conn, {"annonce": {"texte": ""}})["annonce"] is None
    old = {"annonce": {"id": "a1", "texte": "Passé", "lien": None, "jusqu_au": "2026-01-31"}}
    assert service.active_announcement(old, date(2026, 2, 1)) is None
    assert service.active_announcement(old, date(2026, 1, 31))["texte"] == "Passé"


def test_admin_page_shows_settings_and_server_state(server):
    assert login(server, "simon").put("/api/en-ligne/admin/service", json={"withings": False}).status_code == 403
    data = login(server, ADMIN).get("/api/en-ligne/admin").json()
    assert data["service"]["diffusion"] == list(service.SHARED) and data["etat"]["comptes"]["total"] == 2
    assert data["etat"]["montres"] == {"reliees": 0, "donnees": 0, "coros": 0} and data["etat"]["version"]
    page = login(server, ADMIN).get("/admin").text
    for word in ("État du serveur", "Annonce du club", "Inscriptions", "Fonctions proposées en ligne",
                 "Synchro automatique", "Maintenance", 'data-part="logos"'):
        assert word in page


def test_club_broadcast_sends_only_what_is_ticked(server):
    admin, simon = login(server, ADMIN), login(server, "simon")
    admin.get("/api/bootstrap")
    simon.get("/api/bootstrap")
    admin.put("/api/settings", json={"partenaire": {"actif": True, "nom": "ACCT en ligne", "adresse": "https://app.clubenligne.fr/acct"},
                                     "club": {"nom": "ACCT Château-Thierry"}})
    res = admin.post("/api/en-ligne/admin/club", json={"quoi": ["partenaire"]})
    assert res.status_code == 200 and res.json()["reglages"] == ["partenaire"]
    settings = simon.get("/api/settings").json()
    assert settings["partenaire"]["nom"] == "ACCT en ligne" and not (settings.get("club") or {}).get("nom")
    assert admin.get("/api/en-ligne/admin").json()["service"]["diffusion"] == ["partenaire"]   # vaut pour les suivants
    assert admin.post("/api/en-ligne/admin/club", json={"quoi": []}).status_code == 400


def test_signups_can_be_closed_and_accounts_validated(server):
    admin = login(server, ADMIN)
    code = admin.post("/api/en-ligne/admin/codes", json={"role": "eleve", "coach_id": account_id("simon")}).json()["code"]
    admin_set(server, inscriptions=False)
    assert "Inscriptions fermées" in browser(server).get("/inscription").text
    relay = browser(server, "relais.foulee.test")
    closed = relay.post("/api/v1/inscription", json={"code": code, "identifiant": "lea", "nom": "Léa",
                                                       "mot_de_passe": PASSWORD})
    assert closed.status_code == 403 and "fermées" in closed.json()["detail"]
    admin_set(server, inscriptions=True, validation=True)
    form = {"code": code, "nom": "Léa", "identifiant": "lea", "email": "lea@exemple.fr", "mot_de_passe": PASSWORD,
            "mot_de_passe2": PASSWORD, "conditions": "1"}
    assert "validé" in browser(server).post("/inscription", data=form).text
    refused = browser(server).post("/connexion", data={"identifiant": "lea", "mot_de_passe": PASSWORD})
    assert refused.status_code == 403 and "validation" in refused.text
    states = {c["identifiant"]: c for c in admin.get("/api/en-ligne/admin").json()["comptes"]}
    assert states["lea"]["a_valider"] and not states["lea"]["actif"]
    assert admin.get("/api/en-ligne/admin").json()["etat"]["comptes"]["a_valider"] == 1
    assert admin.put(f"/api/en-ligne/admin/comptes/{account_id('lea')}", json={"valider": True}).json()["ouvert"]
    login(server, "lea")
    # en plus de l'accord parental : le parent ne suffit pas, puis l'administrateur ouvre
    simon_id = account_id("simon")
    with store.session() as conn:
        code2 = store.create_invitation(conn, simon_id)["code"]
        kid = store.join(conn, code=code2, ident="tom", name="Tom", password=PASSWORD)
        token = store.ask_parent(conn, kid["id"], "parent@example.fr")
        store.parent_accept(conn, token)
        assert conn.execute("SELECT actif FROM comptes WHERE id = ?", (kid["id"],)).fetchone()["actif"] == 0
        assert store.validate(conn, kid["id"]) is True


def test_code_duration_and_who_creates_codes(server):
    admin_set(server, codes_jours=30, coachs_invitent=False)
    made = login(server, ADMIN).post("/api/en-ligne/admin/codes", json={"role": "coach"}).json()
    expiry = datetime.fromisoformat(made["expire_le"])
    assert timedelta(days=29) < expiry - store.local_now().replace(tzinfo=None) <= timedelta(days=30)
    relay = browser(server, "relais.foulee.test")
    token = relay.post("/api/v1/connexion", json={"identifiant": "simon", "mot_de_passe": PASSWORD}).json()["jeton"]
    refused = relay.post("/api/v1/invitations", headers={"Authorization": f"Bearer {token}"})
    assert refused.status_code == 403 and "administrateur" in refused.json()["detail"]
    admin_set(server, coachs_invitent=True)
    assert relay.post("/api/v1/invitations", headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_features_can_be_withdrawn(server, monkeypatch):
    simon = login(server, "simon")
    simon.get("/api/bootstrap")
    with espaces.using(account_id("simon")):
        vault.set_key("GCDC_cle-de-test")
    admin_set(server, withings=False, cle_garmin=False, calendrier=False, parcours=False)
    boot = simon.get("/api/bootstrap").json()
    assert boot["en_ligne"]["fonctions"] == {"cle_garmin": False, "withings": False, "calendrier": False, "claude": True, "parcours": False, "coros": True}
    with espaces.using(account_id("simon")):
        assert not vault.has_key()                                        # la clé ne reste pas sur le serveur
    for path in ("/api/withings", "/api/cle", "/api/calendrier/statut", "/api/parcours"):
        res = simon.get(path)
        assert res.status_code == 403 and "administrateur" in res.json()["detail"], path
    # les synchros du serveur suivent : sources retirées, délai minimal pour tous
    admin_set(server, synchro_min=360)
    enligne.install_sync_rules()
    try:
        assert sync.disabled_sources() == {"garmin", "withings", "calendrier"}
        assert sync.intervals({})["withings"] == 360 and sync.intervals({"synchro_auto": {"withings": 30}})["withings"] == 360
        with espaces.using(account_id("simon")):
            vault.set_key("GCDC_cle-de-test")
            assert sync.active_sources() == ["garmin"] and not sync.can_sync()   # la clé n'est plus utilisée
    finally:
        sync.disabled_sources = sync.interval_floor = None
    admin_set(server, synchro_auto=False)
    auto = enligne.AutoSync(lambda sources: pytest.fail("synchro lancée"), dict, lambda m: None,
                            profiles=lambda: pytest.fail("comptes lus"))
    assert auto.tick() is None


def test_announcement_reaches_everyone(server):
    admin_set(server, annonce={"texte": "Samedi 9 h : côtes au parc", "jusqu_au": "2099-12-31"})
    boot = login(server, "simon").get("/api/bootstrap").json()
    assert boot["en_ligne"]["annonce"]["texte"] == "Samedi 9 h : côtes au parc" and boot["en_ligne"]["maintenance"] is False


def test_maintenance_lets_only_the_admin_in(server):
    simon = login(server, "simon")
    admin_set(server, maintenance=True, message_maintenance="Mise à jour du serveur jusqu'à 22 h.")
    page = simon.get("/")
    assert page.status_code == 503 and "Mise à jour du serveur" in page.text
    api = simon.get("/api/views")
    assert api.status_code == 503 and "22 h" in api.json()["detail"]
    refused = browser(server).post("/connexion", data={"identifiant": "simon", "mot_de_passe": PASSWORD})
    assert refused.status_code == 503 and "22 h" in refused.text
    admin = login(server, ADMIN)
    assert admin.get("/api/views").status_code == 200 and admin.get("/api/bootstrap").json()["en_ligne"]["maintenance"]
    assert browser(server, "relais.foulee.test").get("/api/v1/sante").status_code == 200   # le relais continue
    admin_set(server, maintenance=False)
    assert simon.get("/api/views").status_code == 200


def test_new_account_gets_only_the_shared_parts(server):
    admin = login(server, ADMIN)
    admin.get("/api/bootstrap")
    admin.put("/api/settings", json={"partenaire": {"actif": True, "nom": "ACCT en ligne", "adresse": "https://app.clubenligne.fr/"},
                                     "club": {"nom": "ACCT Château-Thierry"}})
    admin_set(server, diffusion=["club"])
    with store.session() as conn:
        store.create_account(conn, ident="nouveau", name="Nouveau", password=PASSWORD, role="coach")
    newcomer = login(server, "nouveau")
    newcomer.get("/api/bootstrap")                                       # premier passage : les réglages du club arrivent
    settings = newcomer.get("/api/settings").json()
    assert (settings.get("club") or {}).get("nom") == "ACCT Château-Thierry"
    assert (settings.get("partenaire") or {}).get("nom") != "ACCT en ligne"   # pas coché : pas diffusé
    with espaces.using(account_id("nouveau")), db.session(readonly=True) as conn:
        assert db.get_meta(conn, "club_modele")


def test_a_coach_has_a_coach_too(server):
    """« As-tu, toi aussi, un coach ? » : Paul coache Léa et demande Simon. Accepté, il a « Mes élèves » et « Mon coach » ; la page
    d'administration dit ses deux rôles ; il en sort coach, son groupe intact."""
    with store.session() as conn:
        paul = store.create_account(conn, ident="paul", name="Paul B.", password=PASSWORD, role="coach")
        store.create_account(conn, ident="lea", name="Léa", password=PASSWORD, role="eleve", coach_id=paul["id"])
    me = login(server, "paul")

    def kinds():
        with store.session() as conn:
            row = conn.execute("SELECT * FROM comptes WHERE id = ?", (paul["id"],)).fetchone()
            return {e["cle"] for e in notifs.page(conn, row)["evenements"]}

    assert not kinds() & {"seance", "coach_reponse"}
    asked = me.post("/api/en-ligne/coachs/demande", json={"coach_id": account_id("simon"), "partage": {"seances": True}}).json()
    assert asked["demande"]["nom"] == "Simon C."
    assert me.get("/api/bootstrap").json()["coach"]["role"] == "coach"             # tant que Simon n'a pas répondu, rien ne change
    relay = browser(server, "relais.foulee.test")
    token = relay.post("/api/v1/connexion", json={"identifiant": "simon", "mot_de_passe": PASSWORD}).json()["jeton"]
    auth = {"Authorization": f"Bearer {token}"}
    assert [d["identifiant"] for d in relay.get("/api/v1/groupe", headers=auth).json()["demandes"]] == ["paul"]
    assert relay.post(f"/api/v1/demandes/{paul['id']}", headers=auth).json()["accepte"] is True
    boot = me.get("/api/bootstrap").json()
    assert boot["coach"]["role"] == "coach" and boot["coach"]["double"] and boot["coach"]["coach"] == "Simon C."
    assert boot["en_ligne"]["coach"]["reponse"]["accepte"] and "partage" not in {t["id"] for t in boot["en_ligne"]["a_completer"]}
    assert me.get("/api/en-ligne/coachs").json()["mon_coach"]["nom"] == "Simon C."
    assert {"seance", "coach_reponse", "demande", "message"} <= kinds()
    assert paul["id"] in [e["id"] for e in relay.get("/api/v1/eleves", headers=auth).json()["eleves"]]
    # l'administration : coach de Léa, et élève de Simon ; il compte dans les coachs et dans les élèves
    state = login(server, ADMIN).get("/api/en-ligne/admin").json()
    row = next(c for c in state["comptes"] if c["identifiant"] == "paul")
    assert row["role"] == "coach" and row["coach"]["nom"] == "Simon C."
    assert state["etat"]["comptes"]["eleves"] == sum(1 for c in state["comptes"] if c["role"] != "solo" and c.get("coach"))
    # Simon le retire : Paul reste coach, Léa reste son élève, et son accueil lui dit
    relay.delete(f"/api/v1/eleves/{paul['id']}", headers=auth)
    boot = me.get("/api/bootstrap").json()
    assert boot["coach"]["role"] == "coach" and not boot["coach"].get("double") and boot["en_ligne"]["coach"]["reponse"]["retire"]
    with store.session() as conn:
        assert [s["identifiant"] for s in store.students(conn, paul["id"])] == ["lea"]


def test_first_login_asks_for_a_coach_who_accepts_in_his_group(server):
    from foulee import coach

    admin = login(server, ADMIN)
    # un code du club, sans coach : le coureur choisira son coach à la première connexion
    code = admin.post("/api/en-ligne/admin/codes", json={"role": "solo"}).json()["code"]
    with store.session() as conn:
        store.create_account(conn, ident="paul", name="Paul B.", password=PASSWORD, role="coach")
        store.create_account(conn, ident="ancien", name="Ancien", password=PASSWORD, role="coach")
        conn.execute("UPDATE comptes SET actif = 0 WHERE identifiant = 'ancien'")
        lea = store.join(conn, code=code, ident="lea", name="Léa", password=PASSWORD)
    assert lea["role"] == "solo"
    runner = login(server, "lea")
    choice = runner.get("/api/en-ligne/coachs").json()
    # la liste : les coachs ouverts, sans l'administrateur (William) ni les comptes bloqués
    assert [c["nom"] for c in choice["coachs"]] == ["Paul B.", "Simon C."]
    assert choice["mon_coach"] is None and choice["demande"] is None
    assert runner.post("/api/en-ligne/coachs/demande", json={"coach_id": account_id(ADMIN)}).status_code == 400
    asked = runner.post("/api/en-ligne/coachs/demande", json={"coach_id": account_id("simon")}).json()
    assert asked["demande"]["nom"] == "Simon C."
    assert runner.delete("/api/en-ligne/coachs/demande").json()["demande"] is None
    runner.post("/api/en-ligne/coachs/demande", json={"coach_id": account_id("simon")})
    # Simon voit la demande dans « Mes élèves » (par le relais) et l'accepte
    relay = browser(server, "relais.foulee.test")
    token = relay.post("/api/v1/connexion", json={"identifiant": "simon", "mot_de_passe": PASSWORD}).json()["jeton"]
    auth = {"Authorization": f"Bearer {token}"}
    group = relay.get("/api/v1/groupe", headers=auth).json()
    assert [d["identifiant"] for d in group["demandes"]] == ["lea"]
    assert coach.PROXY_PATHS.match(f"demandes/{account_id('lea')}")
    other = relay.post("/api/v1/connexion", json={"identifiant": "paul", "mot_de_passe": PASSWORD}).json()["jeton"]
    assert relay.post(f"/api/v1/demandes/{account_id('lea')}", headers={"Authorization": f"Bearer {other}"}).status_code == 400
    assert relay.post(f"/api/v1/demandes/{account_id('lea')}", headers=auth).json()["accepte"] is True
    choice = runner.get("/api/en-ligne/coachs").json()
    assert choice["mon_coach"]["nom"] == "Simon C." and choice["coachs"] == [] and choice["demande"] is None
    assert runner.post("/api/en-ligne/coachs/demande", json={"coach_id": account_id("paul")}).status_code == 400
    assert relay.get("/api/v1/groupe", headers=auth).json()["demandes"] == []
    # un coach peut avoir un coach, lui aussi : n'importe lequel, sauf lui ; un refus efface la demande
    assert [c["nom"] for c in login(server, "paul").get("/api/en-ligne/coachs").json()["coachs"]] == ["Simon C."]
    with store.session() as conn:
        tom = store.create_account(conn, ident="tom", name="Tom", password=PASSWORD, role="solo")
        store.ask_coach(conn, tom["id"], account_id_in(conn, "simon"))
    assert relay.delete(f"/api/v1/demandes/{tom['id']}", headers=auth).json()["accepte"] is False
    assert login(server, "tom").get("/api/en-ligne/coachs").json()["demande"] is None


def account_id_in(conn, ident):
    return conn.execute("SELECT id FROM comptes WHERE identifiant = ?", (ident,)).fetchone()["id"]


def test_accounts_org_chart_and_server_commands(server):
    page = login(server, ADMIN).get("/admin").text
    assert 'data-tab="org"' in page and 'id="org"' in page and "function paintOrg" in page
    assert "Commandes du serveur" in page and "sudo foulee relais groupes" in page
    assert "{ROOT}" not in page and "scripts/mettre-a-jour-serveur.sh" in page   # le vrai dossier de Foulée
    assert 'className = "to-top"' in page                                    # « revenir en haut »
    # l'organigramme se dessine avec ce que la page reçoit déjà : chaque élève y retrouve son coach
    data = login(server, ADMIN).get("/api/en-ligne/admin").json()
    assert all("identifiant" in c and "role" in c for c in data["comptes"])


def test_ssh_reminder_commands_are_all_explained():
    """Le rappel de la connexion SSH (scripts/motd-relais.sh) ne cite aucune commande absente de la page."""
    import re
    from pathlib import Path

    from foulee.relais import commandes

    motd = (Path(__file__).resolve().parents[1] / "scripts" / "motd-relais.sh").read_text(encoding="utf-8")
    cited = [m.group(1).strip().replace("@ROOT@", "{ROOT}")
             for m in re.finditer(r"^printf '  ((?:sudo |systemctl |journalctl )\S.*?)\s{2,}", motd, re.M)]
    assert len(cited) >= 15
    known = commandes.all_commands()
    assert [c for c in cited if c not in known] == []


def test_each_account_chooses_beta_and_the_admin_sees_it(server):
    simon = login(server, "simon")
    assert simon.get("/api/bootstrap").json()["en_ligne"]["testeur"] is False
    assert simon.put("/api/en-ligne/beta", json={"beta": "oui"}).status_code == 400
    assert simon.put("/api/en-ligne/beta", json={"beta": True}).json() == {"beta": True}
    boot = simon.get("/api/bootstrap").json()["en_ligne"]
    assert boot["testeur"] is True and boot["canal"] in ("beta", "stable") and boot["en_test"] == []
    admin = login(server, ADMIN)
    row = next(c for c in admin.get("/api/en-ligne/admin").json()["comptes"] if c["identifiant"] == "simon")
    assert row["testeur"] is True                       # la colonne « Version » de la liste : bêta
    assert simon.put("/api/en-ligne/beta", json={"beta": False}).json() == {"beta": False}
    assert admin.put("/api/en-ligne/beta", json={"beta": False}).json() == {"beta": True}  # l'administrateur, toujours


def test_server_version_chosen_by_the_admin(server):
    from foulee.relais import store

    admin = login(server, ADMIN)
    assert "Version du serveur" in admin.get("/admin").text
    assert admin.put("/api/en-ligne/admin/service", json={"canal": "nightly"}).status_code == 400
    assert admin.put("/api/en-ligne/admin/service", json={"canal": "stable"}).json()["service"]["canal"] == "stable"
    target = store.db_path().parent / "canal-maj"
    assert target.read_text().strip() == "stable"
    state = admin.get("/api/en-ligne/admin").json()["etat"]
    assert state["canal"] == "stable" and state["canal_choisi"] is True
    admin.put("/api/en-ligne/admin/service", json={"canal": ""})
    assert not target.exists() and admin.get("/api/en-ligne/admin").json()["etat"]["canal_choisi"] is False


def follow_lea(server, monkeypatch):
    """Léa, élève de Simon, avec tout ce qui la lie à lui : partage, séance proposée, conversation, plan de son coach et
    un plan à elle. Renvoie son identifiant et l'en-tête de Simon au relais."""
    from foulee import coach, enligne_accueil
    from foulee.relais import club

    relay = browser(server, "relais.foulee.test")  # l'espace parle au relais, dans le même processus

    def through_relay(method, url, *, headers, payload):
        res = relay.request(method, url, headers=headers, json=payload)
        return res.status_code, res.json()

    monkeypatch.setattr(coach, "transport", through_relay)
    monkeypatch.setattr(enligne_accueil, "SYNC", True)
    with store.session() as conn:
        lea = store.create_account(conn, ident="lea", name="Léa M.", password=PASSWORD, role="eleve",
                                   coach_id=account_id_in(conn, "simon"))["id"]
        simon = account_id_in(conn, "simon")
        club.set_accord(conn, lea, {"seances": True})
        club.create_proposals(conn, simon, {"eleves": [lea], "date": club._today().isoformat(), "titre": "Seuil", "sport": "course",
                                            "blocs": [{"nom": "Seuil", "duree_min": 20, "pct_vma": 88}]})
        conn.execute("INSERT INTO messages(coach_id, fil, auteur_id, texte, cree_le) VALUES (?,?,?,?,?)",
                     (simon, f"eleve-{lea}", simon, "Bravo", store.now()))
        for coach_id in (simon, lea):
            conn.execute("INSERT INTO plans(coach_id, eleve_id, titre, parametres, plan, cree_le, modifie_le) VALUES (?,?,?,?,?,?,?)",
                         (coach_id, lea, "Semi", "{}", '{"semaines": []}', store.now(), store.now()))
    return lea


def opened(app, ident):
    """Connecté, avec l'interface ouverte (c'est elle qui relie l'espace au relais)."""
    client = login(app, ident)
    client.get("/api/bootstrap")
    return client


def left_behind(lea):
    with store.session() as conn:
        count = {t: conn.execute(f"SELECT COUNT(*) AS n FROM {t} WHERE eleve_id = ?", (lea,)).fetchone()["n"]
                 for t in ("accords", "partages", "propositions", "plans")}
        talk = conn.execute("SELECT COUNT(*) AS n FROM messages WHERE fil = ?", (f"eleve-{lea}",)).fetchone()["n"]
    return {**count, "messages": talk}


def note_and_calendar(lea):
    """Dans son espace : un réglage à elle, et la séance de son coach dans son calendrier."""
    from foulee import db

    with espaces.using(lea), db.session() as conn:
        rows = conn.execute("SELECT COUNT(*) AS n FROM calendar_events WHERE uid LIKE 'coach:%'").fetchone()["n"]
        return db.get_settings(conn).get("vma_kmh"), rows


def test_a_removed_student_keeps_the_account_and_the_data(server, monkeypatch):
    lea = follow_lea(server, monkeypatch)
    runner = opened(server, "lea")
    assert runner.get("/api/bootstrap").json()["coach"]["coach"] == "Simon C."
    assert runner.put("/api/settings", json={"vma_kmh": 14.2}).status_code == 200
    assert runner.post("/api/coach/echange").status_code == 200
    assert note_and_calendar(lea) == (14.2, 1)
    simon = opened(server, "simon")
    gone = simon.delete(f"/api/coach/eleves/{lea}")
    assert gone.status_code == 200, gone.text
    assert gone.json()["eleves"] == []
    # son compte, sa session, son espace et son plan restent ; ce qui la liait à Simon est parti
    boot = runner.get("/api/bootstrap").json()
    assert boot["en_ligne"]["compte"]["role"] == "solo" and boot["coach"] is None
    assert note_and_calendar(lea) == (14.2, 0)
    assert left_behind(lea) == {"accords": 0, "partages": 0, "propositions": 0, "plans": 1, "messages": 0}
    # son accueil le lui dit, et elle peut demander un autre coach (ou le même)
    assert boot["en_ligne"]["coach"]["reponse"]["retire"] is True and boot["en_ligne"]["coach"]["reponse"]["nom"] == "Simon C."
    assert "coach" in [x["id"] for x in boot["en_ligne"]["a_completer"]]
    asked = runner.post("/api/en-ligne/coachs/demande", json={"coach_id": account_id("simon")}).json()
    assert asked["demande"]["nom"] == "Simon C." and asked["reponse"] is None


def test_a_student_leaves_the_coach_and_keeps_the_account(server, monkeypatch):
    lea = follow_lea(server, monkeypatch)
    runner = opened(server, "lea")
    runner.put("/api/settings", json={"vma_kmh": 14.2})
    runner.post("/api/coach/echange")
    done = runner.delete("/api/coach/mon-coach")
    assert done.status_code == 200, done.text
    assert done.json()["compte"]["role"] == "solo"
    assert note_and_calendar(lea) == (14.2, 0)
    assert left_behind(lea) == {"accords": 0, "partages": 0, "propositions": 0, "plans": 1, "messages": 0}
    boot = runner.get("/api/bootstrap").json()
    assert boot["en_ligne"]["coach"]["reponse"] is None                       # c'est elle qui part : rien à lui annoncer
    assert runner.delete("/api/coach/mon-coach").status_code == 403           # plus de coach à quitter
    assert opened(server, "simon").delete("/api/coach/mon-coach").status_code == 403


def test_deleting_a_coach_keeps_the_students(server, monkeypatch):
    lea = follow_lea(server, monkeypatch)
    runner = opened(server, "lea")
    runner.put("/api/settings", json={"vma_kmh": 14.2})
    assert login(server, ADMIN).delete(f"/api/en-ligne/admin/comptes/{account_id('simon')}").status_code == 200
    boot = runner.get("/api/bootstrap").json()
    assert boot["en_ligne"]["compte"]["role"] == "solo" and boot["en_ligne"]["coach"]["reponse"]["retire"] is True
    assert note_and_calendar(lea)[0] == 14.2


def test_a_wrong_click_on_coach_is_undone(server, monkeypatch):
    """« Passer coach » cliqué par erreur : « Repasser élève » chez le même coach remet tout comme avant. Il fallait
    supprimer le compte et en refaire un."""
    lea = follow_lea(server, monkeypatch)
    runner, admin = opened(server, "lea"), login(server, ADMIN)
    before = left_behind(lea)
    assert before["propositions"] == 1 and before["messages"] == 1 and before["plans"] == 2
    assert admin.put(f"/api/en-ligne/admin/comptes/{lea}", json={"role": "coach"}).status_code == 200
    assert runner.get("/api/bootstrap").json()["coach"]["role"] == "coach"
    row = next(c for c in admin.get("/api/en-ligne/admin").json()["comptes"] if c["id"] == lea)
    assert row["ancien_coach"] == account_id("simon")  # la fenêtre le propose d'office
    back = admin.put(f"/api/en-ligne/admin/comptes/{lea}", json={"role": "eleve", "coach_id": account_id("simon")})
    assert back.status_code == 200, back.text
    assert left_behind(lea) == before
    boot = runner.get("/api/bootstrap").json()
    assert boot["coach"]["role"] == "eleve" and boot["coach"]["coach"] == "Simon C."
    assert boot["en_ligne"]["coach"]["reponse"]["repasse"] is True and "partage" not in [x["id"] for x in boot["en_ligne"]["a_completer"]]
    runner.post("/api/coach/echange")
    assert note_and_calendar(lea)[1] == 1                 # la séance de Simon revient dans son calendrier


def test_a_coach_who_stops_hands_over_his_students(server, monkeypatch):
    """Un autre coach reprend le groupe : les séances et les plans suivent ; pas les conversations, ni l'accord (c'est
    quelqu'un d'autre qui verra les données)."""
    from foulee.relais import club

    lea = follow_lea(server, monkeypatch)
    runner = opened(server, "lea")
    runner.put("/api/settings", json={"vma_kmh": 14.2})
    runner.put("/api/en-ligne/a-completer", json={"masquer": "partage"})  # écarté pour Simon, pas pour le suivant
    runner.post("/api/coach/echange")
    with store.session() as conn:
        simon = account_id_in(conn, "simon")
        paul = store.create_account(conn, ident="paul", name="Paul D.", password=PASSWORD, role="coach")["id"]
        sam = store.create_account(conn, ident="sam", name="Sam P.", password=PASSWORD, role="solo")["id"]
        store.ask_coach(conn, sam, simon)
        code = store.create_invitation(conn, simon)["code"]
        conn.execute("INSERT INTO messages(coach_id, fil, auteur_id, texte, cree_le) VALUES (?,'groupe',?,?,?)",
                     (simon, lea, "À dimanche", store.now()))
        conn.execute("INSERT INTO eleves_suivi(eleve_id, vma_test, modifie_le) VALUES (?, 15.1, ?)", (lea, store.now()))
        conn.execute("INSERT INTO plans(coach_id, eleve_id, titre, parametres, plan, cree_le, modifie_le, auteur_id) "
                     "VALUES (?,?,'À lui','{}','{\"semaines\": []}',?,?,?)", (simon, simon, store.now(), store.now(), simon))
    admin = login(server, ADMIN)
    url = f"/api/en-ligne/admin/comptes/{simon}"
    for bad in ({}, {"eleves": 9999}, {"eleves": simon}, {"eleves": lea}, {"eleves": paul, "coach_id": simon}, {"eleves": paul, "coach_id": sam}):
        res = admin.put(url, json={"role": "eleve", **bad})
        assert res.status_code == 400, bad
    assert "qui reprend" in admin.put(url, json={"role": "eleve"}).json()["detail"]
    assert store_role("simon") == "coach"                  # un refus ne change rien
    done = admin.put(url, json={"role": "eleve", "coach_id": None, "eleves": paul})
    assert done.status_code == 200, done.text
    assert store_role("simon") == "solo" and store_role("lea") == "eleve"
    # Léa : ses séances et le plan de son coach passent chez Paul ; le reste s'arrête là
    assert left_behind(lea) == {"accords": 0, "partages": 0, "propositions": 1, "plans": 2, "messages": 0}
    with store.session() as conn:
        assert [r["coach_id"] for r in conn.execute("SELECT coach_id FROM propositions WHERE eleve_id = ?", (lea,))] == [paul]
        assert {r["coach_id"] for r in conn.execute("SELECT coach_id FROM plans WHERE eleve_id = ?", (lea,))} == {paul, lea}
        assert conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM eleves_suivi").fetchone()[0] == 0
        assert list(club.students_of(conn, paul)) == [lea] and not club.students_of(conn, simon)
        # le plan que Simon s'était fait reste à lui ; ses codes ne servent plus ; Sam peut demander quelqu'un d'autre
        assert conn.execute("SELECT COUNT(*) FROM plans WHERE eleve_id = ?", (simon,)).fetchone()[0] == 1
        assert conn.execute("SELECT 1 FROM invitations WHERE code = ?", (code,)).fetchone() is None
        assert store.coach_choice(conn, sam)["reponse"]["accepte"] is False
    boot = runner.get("/api/bootstrap").json()
    news = boot["en_ligne"]["coach"]["reponse"]
    assert boot["coach"]["coach"] == "Paul D." and news["nom"] == "Paul D." and news["reprend"] == "Simon C."
    assert "partage" in [x["id"] for x in boot["en_ligne"]["a_completer"]]
    runner.post("/api/coach/echange")
    assert note_and_calendar(lea) == (14.2, 1)             # la séance prévue est toujours dans son calendrier
    assert opened(server, "simon").get("/api/bootstrap").json()["coach"] is None


def test_a_coach_who_stops_can_leave_his_students_free(server, monkeypatch):
    lea = follow_lea(server, monkeypatch)
    admin = login(server, ADMIN)
    simon = account_id("simon")
    assert admin.put(f"/api/en-ligne/admin/comptes/{simon}", json={"role": "eleve", "coach_id": account_id(ADMIN), "eleves": None}).status_code == 200
    assert store_role("simon") == "eleve" and store_role("lea") == "solo" and left_behind(lea)["propositions"] == 0
    # seul un compte coach se « repasse élève », jamais celui de l'administrateur
    assert admin.put(f"/api/en-ligne/admin/comptes/{lea}", json={"role": "eleve", "coach_id": None}).status_code == 400
    with store.session() as conn:
        conn.execute("UPDATE comptes SET role = 'coach', admin = 1 WHERE id = ?", (lea,))
    assert admin.put(f"/api/en-ligne/admin/comptes/{lea}", json={"role": "eleve", "coach_id": None}).status_code == 400
    assert "data-demote" in admin.get("/admin").text


def store_role(ident):
    with store.session() as conn:
        return store.find(conn, ident)["role"]
