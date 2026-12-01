"""Page d'administration de Foulée en ligne : les réglages du service pour tous (diffusion du club au choix,
inscriptions, validation des comptes, durée des codes, fonctions proposées, synchro automatique, annonce du club,
maintenance) et l'état du serveur."""

from datetime import date, datetime, timedelta

import pytest
from test_enligne import ADMIN, PASSWORD, account_id, browser, login

from foulee import db, enligne, sync, vault
from foulee.enligne import create_online_app
from foulee.relais import espaces, garmin, hotes, service, store
from foulee.relais.app import create_relay_app
from foulee.vitrine import create_site_app


@pytest.fixture
def server():
    hotes.forget()
    garmin.save_app("11111111-2222-3333-4444-555555555555", "secret-de-test", "relais.foulee.test")
    with store.session() as conn:
        store.create_account(conn, ident=ADMIN, name="William", password=PASSWORD, role="coach", admin=True)
        store.create_account(conn, ident="jason", name="Jason C.", password=PASSWORD, role="coach")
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
    assert login(server, "jason").put("/api/en-ligne/admin/service", json={"withings": False}).status_code == 403
    data = login(server, ADMIN).get("/api/en-ligne/admin").json()
    assert data["service"]["diffusion"] == list(service.SHARED) and data["etat"]["comptes"]["total"] == 2
    assert data["etat"]["disque"]["libre"] > 0 and data["etat"]["montres"] == {"reliees": 0, "donnees": 0}
    page = login(server, ADMIN).get("/admin").text
    for word in ("État du serveur", "Annonce du club", "Inscriptions", "Fonctions proposées en ligne",
                 "Synchro automatique", "Maintenance", 'data-part="logos"'):
        assert word in page


def test_club_broadcast_sends_only_what_is_ticked(server):
    admin, jason = login(server, ADMIN), login(server, "jason")
    admin.get("/api/bootstrap")
    jason.get("/api/bootstrap")
    admin.put("/api/settings", json={"partenaire": {"actif": True, "nom": "ACCT en ligne", "adresse": "https://app.clubenligne.fr/acct"},
                                     "club": {"nom": "ACCT Château-Thierry"}})
    res = admin.post("/api/en-ligne/admin/club", json={"quoi": ["partenaire"]})
    assert res.status_code == 200 and res.json()["reglages"] == ["partenaire"]
    settings = jason.get("/api/settings").json()
    assert settings["partenaire"]["nom"] == "ACCT en ligne" and not (settings.get("club") or {}).get("nom")
    assert admin.get("/api/en-ligne/admin").json()["service"]["diffusion"] == ["partenaire"]   # vaut pour les suivants
    assert admin.post("/api/en-ligne/admin/club", json={"quoi": []}).status_code == 400


def test_signups_can_be_closed_and_accounts_validated(server):
    admin = login(server, ADMIN)
    code = admin.post("/api/en-ligne/admin/codes", json={"role": "eleve", "coach_id": account_id("jason")}).json()["code"]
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
    jason_id = account_id("jason")
    with store.session() as conn:
        code2 = store.create_invitation(conn, jason_id)["code"]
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
    token = relay.post("/api/v1/connexion", json={"identifiant": "jason", "mot_de_passe": PASSWORD}).json()["jeton"]
    refused = relay.post("/api/v1/invitations", headers={"Authorization": f"Bearer {token}"})
    assert refused.status_code == 403 and "administrateur" in refused.json()["detail"]
    admin_set(server, coachs_invitent=True)
    assert relay.post("/api/v1/invitations", headers={"Authorization": f"Bearer {token}"}).status_code == 200


def test_features_can_be_withdrawn(server, monkeypatch):
    jason = login(server, "jason")
    jason.get("/api/bootstrap")
    with espaces.using(account_id("jason")):
        vault.set_key("GCDC_cle-de-test")
    admin_set(server, withings=False, cle_garmin=False, calendrier=False)
    boot = jason.get("/api/bootstrap").json()
    assert boot["en_ligne"]["fonctions"] == {"cle_garmin": False, "withings": False, "calendrier": False, "claude": True}
    with espaces.using(account_id("jason")):
        assert not vault.has_key()                                        # la clé ne reste pas sur le serveur
    for path in ("/api/withings", "/api/cle", "/api/calendrier/statut"):
        res = jason.get(path)
        assert res.status_code == 403 and "administrateur" in res.json()["detail"], path
    # les synchros du serveur suivent : sources retirées, délai minimal pour tous
    admin_set(server, synchro_min=360)
    enligne.install_sync_rules()
    try:
        assert sync.disabled_sources() == {"garmin", "withings", "calendrier"}
        assert sync.intervals({})["withings"] == 360 and sync.intervals({"synchro_auto": {"withings": 30}})["withings"] == 360
        with espaces.using(account_id("jason")):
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
    boot = login(server, "jason").get("/api/bootstrap").json()
    assert boot["en_ligne"]["annonce"]["texte"] == "Samedi 9 h : côtes au parc" and boot["en_ligne"]["maintenance"] is False


def test_maintenance_lets_only_the_admin_in(server):
    jason = login(server, "jason")
    admin_set(server, maintenance=True, message_maintenance="Mise à jour du serveur jusqu'à 22 h.")
    page = jason.get("/")
    assert page.status_code == 503 and "Mise à jour du serveur" in page.text
    api = jason.get("/api/views")
    assert api.status_code == 503 and "22 h" in api.json()["detail"]
    refused = browser(server).post("/connexion", data={"identifiant": "jason", "mot_de_passe": PASSWORD})
    assert refused.status_code == 503 and "22 h" in refused.text
    admin = login(server, ADMIN)
    assert admin.get("/api/views").status_code == 200 and admin.get("/api/bootstrap").json()["en_ligne"]["maintenance"]
    assert browser(server, "relais.foulee.test").get("/api/v1/sante").status_code == 200   # le relais continue
    admin_set(server, maintenance=False)
    assert jason.get("/api/views").status_code == 200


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
    assert [c["nom"] for c in choice["coachs"]] == ["Jason C.", "Paul B."]
    assert choice["mon_coach"] is None and choice["demande"] is None
    assert runner.post("/api/en-ligne/coachs/demande", json={"coach_id": account_id(ADMIN)}).status_code == 400
    asked = runner.post("/api/en-ligne/coachs/demande", json={"coach_id": account_id("jason")}).json()
    assert asked["demande"]["nom"] == "Jason C."
    assert runner.delete("/api/en-ligne/coachs/demande").json()["demande"] is None
    runner.post("/api/en-ligne/coachs/demande", json={"coach_id": account_id("jason")})
    # Jason voit la demande dans « Mes élèves » (par le relais) et l'accepte
    relay = browser(server, "relais.foulee.test")
    token = relay.post("/api/v1/connexion", json={"identifiant": "jason", "mot_de_passe": PASSWORD}).json()["jeton"]
    auth = {"Authorization": f"Bearer {token}"}
    group = relay.get("/api/v1/groupe", headers=auth).json()
    assert [d["identifiant"] for d in group["demandes"]] == ["lea"]
    assert coach.PROXY_PATHS.match(f"demandes/{account_id('lea')}")
    other = relay.post("/api/v1/connexion", json={"identifiant": "paul", "mot_de_passe": PASSWORD}).json()["jeton"]
    assert relay.post(f"/api/v1/demandes/{account_id('lea')}", headers={"Authorization": f"Bearer {other}"}).status_code == 400
    assert relay.post(f"/api/v1/demandes/{account_id('lea')}", headers=auth).json()["accepte"] is True
    choice = runner.get("/api/en-ligne/coachs").json()
    assert choice["mon_coach"]["nom"] == "Jason C." and choice["coachs"] == [] and choice["demande"] is None
    assert runner.post("/api/en-ligne/coachs/demande", json={"coach_id": account_id("paul")}).status_code == 400
    assert relay.get("/api/v1/groupe", headers=auth).json()["demandes"] == []
    # un coach n'a pas de coach à choisir ; un refus efface la demande
    assert login(server, "paul").get("/api/en-ligne/coachs").json()["coachs"] == []
    with store.session() as conn:
        tom = store.create_account(conn, ident="tom", name="Tom", password=PASSWORD, role="solo")
        store.ask_coach(conn, tom["id"], account_id_in(conn, "jason"))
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
    jason = login(server, "jason")
    assert jason.get("/api/bootstrap").json()["en_ligne"]["testeur"] is False
    assert jason.put("/api/en-ligne/beta", json={"beta": "oui"}).status_code == 400
    assert jason.put("/api/en-ligne/beta", json={"beta": True}).json() == {"beta": True}
    boot = jason.get("/api/bootstrap").json()["en_ligne"]
    assert boot["testeur"] is True and boot["canal"] in ("beta", "stable") and boot["en_test"] == []
    admin = login(server, ADMIN)
    row = next(c for c in admin.get("/api/en-ligne/admin").json()["comptes"] if c["identifiant"] == "jason")
    assert row["testeur"] is True                       # la colonne « Version » de la liste : bêta
    assert jason.put("/api/en-ligne/beta", json={"beta": False}).json() == {"beta": False}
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
