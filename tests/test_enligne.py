"""Foulée en ligne : trois adresses sur le même relais (relais., app., le site), la connexion, l'espace de chaque
compte, ce qui reste fermé, l'inscription avec un code (élève, coach, moins de 15 ans) et l'administration."""

import json
import re

import pytest
from fastapi.testclient import TestClient

from foulee import config, db, enligne_admin_code, web
from foulee.enligne import COOKIE, create_online_app
from foulee.relais import courriel, espaces, garmin, hotes, notifs, store
from foulee.relais.app import create_relay_app
from foulee.vitrine import create_site_app

PASSWORD = "un-mot-de-passe-solide"
ADMIN = "admin.club"

# Les adresses de l'interface ouvertes en ligne : une nouvelle adresse de foulee/api/ doit être classée (ici, ou fermée
# dans web.ONLINE_CLOSED)
OPEN = {
    "GET /api/parcours", "GET /api/parcours/recherche", "POST /api/parcours/recherche", "PUT /api/parcours/recherche", "GET /api/parcours/adresse",
    "PUT /api/parcours/zones", "DELETE /api/parcours/zones/{zone_id}", "POST /api/parcours/evites",
    "DELETE /api/parcours/evites/{place_id}", "POST /api/parcours/mes", "GET /api/parcours/mes/{route_id}",
    "PUT /api/parcours/mes/{route_id}", "DELETE /api/parcours/mes/{route_id}", "GET /api/parcours/mes/{route_id}/gpx",
    "POST /api/parcours/gpx", "POST /api/parcours/troncons", "POST /api/parcours/tirer", "GET /api/parcours/seances",
    "PUT /api/parcours/mes/{route_id}/date", "POST /api/parcours/mes/{route_id}/montre",
    "DELETE /api/parcours/mes/{route_id}/montre", "GET /api/parcours/conditions", "PUT /api/parcours/lieux",
    "DELETE /api/parcours/lieux/{place_id}", "PUT /api/parcours/recettes", "DELETE /api/parcours/recettes/{recipe_id}",
    "GET /api/parcours/prets/{jour}", "GET /api/parcours/passages", "GET /api/parcours/mes/{route_id}/passages",
    "POST /api/parcours/importer", "POST /api/parcours/allures", "GET /api/parcours/alentours", "GET /api/parcours/explorer",
    "DELETE /api/club/logo", "DELETE /api/logos/{logo_id}", "DELETE /api/objectifs/{goal_id}", "DELETE /api/profil/photo",
    "DELETE /api/sites/{site_id}/logo", "DELETE /api/views/{view_id}", "GET /", "GET /api/activities",
    "GET /api/activities/{activity_id}", "GET /api/activities/{activity_id}/streams", "GET /api/allures", "GET /api/allures/estimation",
    "GET /api/atelier", "GET /api/bootstrap", "GET /api/calendar", "GET /api/calendrier", "GET /api/calendrier/statut", "GET /api/calendrier/liens", "PUT /api/calendrier/liens", "DELETE /api/calendrier/liens",
    "DELETE /api/calendrier/evenements/{event_id}",
    "GET /api/club/logo", "GET /api/fast-laps", "GET /api/forme", "GET /api/horaires", "GET /api/jour",
    "GET /api/jour/meteo", "GET /api/journee", "GET /api/kpi", "GET /api/load", "GET /api/logos",
    "GET /api/logos/{logo_id}/image", "GET /api/objectifs", "GET /api/objective", "GET /api/profil",
    "GET /api/profil/photo", "GET /api/records", "GET /api/reglages/export", "GET /api/renfo", "GET /api/renfo/seances", "GET /api/renfo/catalogue", "POST /api/renfo/proposer", "POST /api/renfo/remplacer",
    "GET /api/retours", "GET /api/scatter", "GET /api/semaine", "GET /api/series", "GET /api/settings", "GET /api/shifts",
    "GET /api/sites/{site_id}/logo", "GET /api/views", "GET /api/zones", "GET /api/zones/montre",
    "GET /manifest.webmanifest", "GET /static", "GET /sw.js", "POST /api/atelier/renfo/bilan",
    "POST /api/atelier/seance.fit", "POST /api/club/fiche", "POST /api/objectifs", "POST /api/objectifs/{goal_id}/principal",
    "POST /api/reglages/import", "POST /api/renfo/seance.fit", "POST /api/views", "POST /api/views/reorder",
    "POST /api/views/reset", "POST /api/views/seance-du-jour", "PUT /api/atelier/seances", "PUT /api/club/logo", "PUT /api/jour/ressenti/{activity_id}",
    "PUT /api/logos/choix", "PUT /api/logos/import", "PUT /api/objectifs/{goal_id}", "PUT /api/profil",
    "PUT /api/profil/photo", "PUT /api/renfo/seances", "PUT /api/settings", "PUT /api/sites/{site_id}/logo",
    "PUT /api/views/{view_id}",
    # l'historique avec la clé personnelle (une fois, puis la clé est oubliée) et la photo du compte Garmin
    "GET /api/cle", "PUT /api/cle", "DELETE /api/cle", "GET /api/sync", "POST /api/sync", "POST /api/profil/photo/garmin",
    # Withings et le calendrier, comme dans la version installée (Strava reste réservé à la version installée)
    "GET /api/withings", "GET /api/withings/resume", "PUT /api/withings/appli", "POST /api/withings/connexion",
    "GET /withings/retour", "DELETE /api/withings", "PUT /api/calendrier", "POST /api/calendrier/actualiser",
    "DELETE /api/calendrier",
    # le relais du club : le compte en ligne y est relié d'office (coach, élèves, messages, notifications, montre)
    "GET /api/coach", "POST /api/coach/actualiser", "PUT /api/coach/meme-club", "POST /api/coach/mot-de-passe",
    "POST /api/coach/rejoindre", "GET /api/coach/groupe", "POST /api/coach/invitations",
    "DELETE /api/coach/invitations/{code}", "GET /api/coach/moi", "DELETE /api/coach/eleves/{student_id}", "DELETE /api/coach/mon-coach",
    "GET /api/coach/accord", "PUT /api/coach/accord", "POST /api/coach/echange", "GET /api/coach/r/{path:path}",
    "POST /api/coach/r/{path:path}", "PUT /api/coach/r/{path:path}", "DELETE /api/coach/r/{path:path}",
    "GET /api/coach/re/{path:path}", "POST /api/coach/re/{path:path}", "PUT /api/coach/re/{path:path}",
    "DELETE /api/coach/re/{path:path}", "POST /api/coach/double", "DELETE /api/coach/double",
    "GET /api/coach/seances/{proposal_id}.fit", "GET /api/coach/eleves/{student_id}/seances/{proposal_id}.fit",
    "GET /api/coach/garmin", "POST /api/coach/garmin/relier", "PUT /api/coach/garmin", "DELETE /api/coach/garmin",
    "POST /api/coach/seances/{proposal_id}/montre", "POST /api/coach/montres", "GET /api/notifications/qr.svg",
    "POST /api/atelier/seance/montre", "POST /api/atelier/apercu", "POST /api/renfo/seance/montre", "GET /api/plans/moi",
    "POST /api/plans/{plan_id}/semaines/{num}/envoi", "POST /api/jour/ressenti/{activity_id}/coach",
}


@pytest.fixture
def server(monkeypatch):
    hotes.forget()
    garmin.save_app("11111111-2222-3333-4444-555555555555", "secret-de-test", "relais.foulee.test")
    with store.session() as conn:
        store.create_account(conn, ident=ADMIN, name="William", password=PASSWORD, role="coach", admin=True)
        store.create_account(conn, ident="simon", name="Simon C.", password=PASSWORD, role="coach")
    app = hotes.Dispatch(create_relay_app(), create_online_app, create_site_app)
    yield app
    hotes.forget()


def browser(app, host="app.foulee.test"):
    return TestClient(app, base_url=f"https://{host}", follow_redirects=False)


def admitted(client, ident):
    """Un appareil qui a déjà donné le code de l'administration (test_enligne_admin_code.py)."""
    with store.session() as conn:
        client.cookies.set(enligne_admin_code.COOKIE, enligne_admin_code.remember(conn, store.find(conn, ident)["id"]))


def login(app, ident, password=PASSWORD):
    client = browser(app)
    res = client.post("/connexion", data={"identifiant": ident, "mot_de_passe": password})
    assert res.status_code == 303 and COOKIE in res.cookies, res.text
    client.headers["X-Foulee"] = "1"
    if ident == ADMIN:
        admitted(client, ident)
    return client


def account_id(ident):
    with store.session() as conn:
        return store.find(conn, ident)["id"]


def test_three_addresses_on_one_relay(server):
    assert browser(server, "relais.foulee.test").get("/api/v1/sante").status_code == 200
    home = browser(server, "foulee.test").get("/")
    assert home.status_code == 200 and "Ouvrir Foulée en ligne" in home.text
    assert 'href="https://app.foulee.test"' in home.text and "releases/latest" in home.text
    assert "default-src 'none'" in home.headers["content-security-policy"]
    for path in ("/confidentialite", "/conditions"):
        page = browser(server, "www.foulee.test").get(path)
        assert page.status_code == 200 and "{{" not in page.text and "Garmin" in page.text
        assert "style=" not in page.text
    # la règle de sécurité du site refuse tout style écrit dans la page : une couleur posée là ne se verrait jamais
    assert "style=" not in home.text and "style-src 'self'" in home.headers["content-security-policy"]
    assert home.text.count("Windows") == 1 and home.text.index("Par où passer") < home.text.index("Windows")   # une ligne, tout en bas
    # les images de la page existent, chacune décrite pour qui ne la voit pas
    shown = re.findall(r'<img src="(/images/[^"]+)"[^>]*? alt="([^"]*)"', home.text)
    assert len(shown) == 3 and all(len(text) > 40 for _, text in shown)
    for path, _ in shown:
        picture = browser(server, "www.foulee.test").get(path)
        assert picture.status_code == 200 and picture.headers["content-type"] == "image/webp" and picture.content[8:12] == b"WEBP"
    assert browser(server, "foulee.test").get("/images/../index.html").status_code == 404
    lost = browser(server, "www.foulee.test").get("/nulle-part")
    assert lost.status_code == 404 and "Page introuvable" in lost.text and "/site.css" in lost.text and "{{" not in lost.text
    assert browser(server, "foulee.test").get("/polices/barlow-latin-600-normal.woff2").status_code == 200
    assert browser(server, "foulee.test").get("/polices/../app.css").status_code == 404
    assert browser(server, "foulee.test").get("/logo.svg").headers["content-type"].startswith("image/svg")
    # l'appli sans session : la page de connexion
    res = browser(server).get("/")
    assert res.status_code == 303 and res.headers["location"] == "/connexion"
    assert browser(server).get("/api/bootstrap").json()["connexion"] == "/connexion"
    assert "Connexion" in browser(server).get("/connexion").text


def test_a_page_opened_without_https_moves_to_https(server):
    """Ouverte en http, la page laissait se connecter puis renvoyait à la connexion : le navigateur n'y garde pas la session
    (cookie « Secure »), et le mot de passe partait en clair. Cloudflare dit par où le visiteur est venu."""
    def by(scheme):
        return {"X-Forwarded-Proto": scheme, "CF-Visitor": json.dumps({"scheme": scheme})}

    for host, path in (("app.foulee.test", "/connexion?suite=%2Freglages"), ("foulee.test", "/"),
                       ("www.foulee.test", "/confidentialite"), ("relais.foulee.test", "/api/v1/sante")):
        res = browser(server, host).get(path, headers=by("http"))
        assert res.status_code == 308 and res.headers["location"] == f"https://{host}{path}"
    # le formulaire d'une page restée ouverte en http repart en https : aucune session ne s'ouvre en clair
    res = browser(server).post("/connexion", data={"identifiant": "simon", "mot_de_passe": PASSWORD}, headers=by("http"))
    assert res.status_code == 308 and COOKIE not in res.cookies
    # en https, rien ne bouge, et le navigateur retient de ne plus venir autrement
    res = browser(server).get("/connexion", headers=by("https"))
    assert res.status_code == 200 and res.headers["strict-transport-security"] == "max-age=31536000"
    # jamais de boucle : le tunnel parle http à la machine, seul compte ce que Cloudflare dit du visiteur
    res = browser(server).get("/connexion", headers={"X-Forwarded-Proto": "http", "CF-Visitor": '{"scheme":"https"}'})
    assert res.status_code == 200
    # sans Cloudflare (la machine se parle à elle-même), ni renvoi ni consigne ; une autre adresse n'est renvoyée nulle part
    res = browser(server, "relais.foulee.test").get("/api/v1/sante")
    assert res.status_code == 200 and "strict-transport-security" not in res.headers
    assert browser(server, "ailleurs.test").get("/", headers=by("http")).status_code != 308


def test_login_bootstrap_and_closed_doors(server):
    assert browser(server).post("/connexion", data={"identifiant": "simon", "mot_de_passe": "faux"}).status_code == 401
    simon = login(server, "simon")
    boot = simon.get("/api/bootstrap").json()
    assert boot["machine"] == "en_ligne" and boot["en_ligne"]["compte"]["identifiant"] == "simon"
    assert [u["prenom"] for u in boot["utilisateurs"]] == ["Simon"]   # les comptes ouverts dans ce navigateur
    # « Bonjour Simon », même sans être passé par l'étape de la mise en route où le prénom se choisit
    assert boot["profil"]["prenom_affiche"] == "Simon" and not simon.get("/api/profil").json()["prenom"]
    assert simon.put("/api/profil", json={"prenom": "Sim"}).json()["prenom_affiche"] == "Sim"
    assert simon.put("/api/profil", json={"prenom": ""}).json()["prenom_affiche"] == "Simon"
    assert boot["dossier_donnees"] == "" and boot["en_ligne"]["appareil"] == "Garmin"
    assert simon.get("/api/views").status_code == 200
    assert espaces.exists(account_id("simon"))                  # son espace, créé à la première requête
    for method, path in (("GET", "/api/maj"), ("GET", "/api/strava"), ("GET", "/api/utilisateurs"),
                         ("GET", "/api/dossier"), ("GET", "/api/claude"), ("POST", "/api/coach/connexion"),
                         ("DELETE", "/api/coach"), ("POST", "/api/coach/quitter")):
        assert simon.request(method, path, json={}).status_code == 403, path
    del simon.headers["X-Foulee"]
    assert simon.put("/api/settings", json={}).status_code == 403    # en-tête X-Foulee exigé
    simon.get("/deconnexion")
    assert simon.get("/api/views").status_code == 401


def test_each_account_sees_only_its_space(server):
    from foulee.garmin import officiel

    with espaces.using(account_id("simon")), db.session() as conn:
        officiel.import_records(conn, "activities", [{
            "summaryId": "1", "activityId": 1, "activityType": "RUNNING", "startTimeInSeconds": 1795856400,
            "startTimeOffsetInSeconds": 3600, "durationInSeconds": 1800, "distanceInMeters": 6000,
            "deviceName": "Forerunner 970"}])
    simon, admin = login(server, "simon"), login(server, ADMIN)
    assert len(simon.get("/api/activities", params={"start": "2026-11-01", "end": "2026-11-30"}).json()) == 1
    assert simon.get("/api/bootstrap").json()["en_ligne"]["appareil"] == "Garmin Forerunner 970"
    assert admin.get("/api/activities", params={"start": "2026-11-01", "end": "2026-11-30"}).json() == []


def test_online_routes_are_all_classified():
    app = web.create_app(online=lambda request: None)
    seen = set()
    for route in app.routes:
        path = getattr(route, "path", None)
        for method in sorted(getattr(route, "methods", None) or {"GET"}):
            if path and method != "HEAD" and not web.online_closed(method, path):
                seen.add(f"{method} {path}")
    assert seen == OPEN, "nouvelle adresse dans foulee/api/ : à ouvrir (OPEN) ou fermer (web.ONLINE_CLOSED) en ligne"


def test_admin_codes_signup_and_accounts(server, monkeypatch):
    simon = login(server, "simon")
    assert simon.get("/api/en-ligne/admin").status_code == 403
    assert simon.get("/admin").status_code == 403
    admin = login(server, ADMIN)
    assert "Créer un code" in admin.get("/admin").text
    # un code élève pour le groupe de Simon, un code coach
    res = admin.post("/api/en-ligne/admin/codes", json={"role": "eleve", "coach_id": account_id("simon")})
    student_code = res.json()["code"]
    assert res.json()["lien"] == f"https://app.foulee.test/inscription?code={student_code}"
    coach_code = admin.post("/api/en-ligne/admin/codes", json={"role": "coach"}).json()["code"]
    assert admin.post("/api/en-ligne/admin/codes", json={"role": "eleve", "coach_id": account_id("admin.club") + 99}
                      ).status_code == 400
    state = admin.get("/api/en-ligne/admin").json()
    assert {c["role"] for c in state["codes"]} == {"eleve", "coach"}

    form = {"nom": "Lucas B.", "identifiant": "lucas", "email": "lucas@exemple.fr", "mot_de_passe": PASSWORD,
            "mot_de_passe2": PASSWORD}
    visitor = browser(server)
    assert visitor.post("/inscription", data={**form, "code": student_code, "conditions": "1", "email": "pas-une-adresse"}
                        ).status_code == 400                                     # e-mail obligatoire
    assert visitor.post("/inscription", data={**form, "code": student_code}).status_code == 400   # conditions
    again = visitor.post("/inscription", data={**form, "code": student_code, "conditions": "1", "mot_de_passe2": "autre-chose"})
    assert again.status_code == 400 and 'name="conditions" value="1" checked' in again.text   # déjà accepté : on ne le redemande pas
    res = visitor.post("/inscription", data={**form, "code": student_code, "conditions": "1"})
    assert res.status_code == 303 and COOKIE in res.cookies
    assert res.headers["location"] == "/#/mise-en-route"  # la mise en route, pas les Réglages
    simon_id = account_id("simon")
    with store.session() as conn:
        lucas = store.find(conn, "lucas")
        assert lucas["role"] == "eleve" and lucas["coach_id"] == simon_id
        # relais sans service d'envoi : le compte s'ouvre tout de suite, l'adresse attend d'être confirmée
        assert notifs.settings(conn, lucas["id"])["email"] == {"actif": False, "adresse": "lucas@exemple.fr",
                                                               "verifiee_le": None}
    res = browser(server).post("/inscription", data={**form, "identifiant": "nadia", "nom": "Nadia",
                                                     "code": coach_code, "conditions": "1"})
    assert res.status_code == 303
    with store.session() as conn:
        assert store.find(conn, "nadia")["role"] == "coach"
    assert browser(server).post("/inscription", data={**form, "identifiant": "autre", "code": coach_code,
                                                      "conditions": "1"}).status_code == 400  # usage unique

    # l'administrateur : bloquer, nouveau mot de passe, passer coach, supprimer ; jamais son propre compte
    lucas_id = account_id("lucas")
    assert admin.put(f"/api/en-ligne/admin/comptes/{lucas_id}", json={"actif": False}).status_code == 200
    assert browser(server).post("/connexion", data={"identifiant": "lucas", "mot_de_passe": PASSWORD}).status_code == 403
    admin.put(f"/api/en-ligne/admin/comptes/{lucas_id}", json={"actif": True})
    fresh = admin.post(f"/api/en-ligne/admin/comptes/{lucas_id}/mot-de-passe").json()["mot_de_passe"]
    login(server, "lucas", fresh)
    admin.put(f"/api/en-ligne/admin/comptes/{lucas_id}", json={"role": "coach"})
    with store.session() as conn:
        assert store.find(conn, "lucas")["role"] == "coach" and store.find(conn, "lucas")["coach_id"] is None
    assert admin.delete(f"/api/en-ligne/admin/comptes/{account_id(ADMIN)}").status_code == 400
    assert admin.delete(f"/api/en-ligne/admin/comptes/{lucas_id}").status_code == 200
    with store.session() as conn:
        assert store.find(conn, "lucas") is None


def test_under_15_needs_a_parent(server, monkeypatch):
    sent = []
    monkeypatch.setattr(courriel, "ready", lambda: True)
    monkeypatch.setattr(courriel, "send", lambda to, subject, text, **kw: sent.append((to, text)))
    admin = login(server, ADMIN)
    code = admin.post("/api/en-ligne/admin/codes", json={"role": "eleve", "coach_id": account_id("simon")}).json()["code"]
    form = {"code": code, "nom": "Ruben", "identifiant": "ruben", "email": "ruben@exemple.fr", "mot_de_passe": PASSWORD,
            "mot_de_passe2": PASSWORD, "conditions": "1", "moins15": "1"}
    missing = browser(server).post("/inscription", data=form)                            # e-mail du parent manquant
    assert missing.status_code == 400 and not sent
    # dit à côté de la case, avec les deux issues : en haut de la page, on ne voyait pas de quoi il s'agissait
    assert missing.text.index('id="erreur-age"') > missing.text.index('name="mot_de_passe2"')
    assert "Décoche la case" in missing.text and 'name="parent" value="" required >' in missing.text
    fresh = browser(server).get("/inscription", params={"code": code}).text              # caché : il ne bloque pas l'envoi
    assert 'name="parent" value="" required disabled>' in fresh and 'id="erreur-age"' not in fresh
    res = browser(server).post("/inscription", data={**form, "parent": "parent@exemple.fr"})
    assert res.status_code == 200 and "Vérifie ton e-mail" in res.text                  # d'abord son adresse
    ((to, text),) = sent
    assert to == "ruben@exemple.fr"
    res = browser(server).post("/inscription/verifier", data={"jeton": form_token(res.text), "code_email": pin(text)})
    assert res.status_code == 200 and "Presque fini" in res.text and COOKIE not in res.cookies
    ((to, text),) = sent[1:]
    assert to == "parent@exemple.fr" and "https://app.foulee.test/accord-parent?jeton=" in text
    token = text.split("jeton=")[1].split()[0]
    refused = browser(server).post("/connexion", data={"identifiant": "ruben", "mot_de_passe": PASSWORD})
    assert refused.status_code == 403 and "accord de ton parent" in refused.text
    assert admin.get("/api/en-ligne/admin").json()["comptes"][-1]["parent_en_attente"] in (True, False)
    page = browser(server).get("/accord-parent", params={"jeton": token})
    assert "J'accepte" in page.text and "Ruben" in page.text           # la page seule n'accepte rien
    assert browser(server).post("/connexion", data={"identifiant": "ruben", "mot_de_passe": PASSWORD}).status_code == 403
    done = browser(server).post("/accord-parent", data={"jeton": token})
    assert done.status_code == 200 and "est ouvert" in done.text
    login(server, "ruben")
    assert browser(server).get("/accord-parent", params={"jeton": "inconnu"}).status_code == 404


def form_token(text):
    return re.search(r'name="jeton" value="([^"]+)"', text).group(1)


def pin(text):
    return re.search(r"\b(\d{6})\b", text).group(1)


def test_signup_confirms_the_email_first(server, monkeypatch):
    sent = []
    monkeypatch.setattr(courriel, "ready", lambda: True)
    monkeypatch.setattr(courriel, "send", lambda to, subject, text, **kw: sent.append((to, subject, text)))
    admin = login(server, ADMIN)
    code = admin.post("/api/en-ligne/admin/codes", json={"role": "eleve", "coach_id": account_id("simon")}).json()["code"]
    assert 'name="email"' in browser(server).get("/inscription", params={"code": code}).text
    form = {"code": code, "nom": "Léa M.", "identifiant": "lea", "email": "Lea@Exemple.fr", "mot_de_passe": PASSWORD,
            "mot_de_passe2": PASSWORD, "conditions": "1"}
    taken = browser(server).post("/inscription", data={**form, "identifiant": "simon"})
    assert taken.status_code == 400 and "déjà pris" in taken.text and not sent    # vérifié avant l'envoi du code
    res = browser(server).post("/inscription", data=form)
    assert res.status_code == 200 and "Vérifie ton e-mail" in res.text and COOKIE not in res.cookies
    ((to, subject, text),) = sent
    first, token = pin(text), form_token(res.text)
    assert subject == f"Foulée : ton code {first}" and to.lower() == "lea@exemple.fr"
    with store.session() as conn:                       # rien n'est créé, le code d'inscription reste libre
        assert store.find(conn, "lea") is None
        assert conn.execute("SELECT utilisee_par FROM invitations WHERE code = ?", (code,)).fetchone()[0] is None
        row = conn.execute("SELECT donnees FROM inscriptions_attente").fetchone()
        assert PASSWORD not in row["donnees"] and token not in row["donnees"]   # mot de passe chiffré
    wrong = "000000" if first != "000000" else "111111"
    res = browser(server).post("/inscription/verifier", data={"jeton": token, "code_email": wrong})
    assert res.status_code == 400 and "4 essais restants" in res.text
    # un nouveau code : l'ancien ne vaut plus
    res = browser(server).post("/inscription/renvoyer", data={"jeton": token})
    assert res.status_code == 200 and "Nouveau code envoyé" in res.text
    second = pin(sent[-1][2])
    if second != first:
        assert browser(server).post("/inscription/verifier", data={"jeton": token, "code_email": first}).status_code == 400
    res = browser(server).post("/inscription/verifier", data={"jeton": token, "code_email": f"{second[:3]} {second[3:]}"})
    assert res.status_code == 303 and COOKIE in res.cookies
    with store.session() as conn:
        lea = store.find(conn, "lea")
        assert lea["role"] == "eleve" and store.check_password(PASSWORD, lea["mot_de_passe"])
        email = notifs.settings(conn, lea["id"])["email"]
        assert email["actif"] and email["verifiee_le"] and email["adresse"].lower() == "lea@exemple.fr"
        assert conn.execute("SELECT utilisee_par FROM invitations WHERE code = ?", (code,)).fetchone()[0] == lea["id"]
        assert conn.execute("SELECT COUNT(*) FROM inscriptions_attente").fetchone()[0] == 0
    login(server, "lea")
    again = browser(server).post("/inscription/verifier", data={"jeton": token, "code_email": second})
    assert again.status_code == 410 and "expirée" in again.text
    assert "Connecte-toi" in again.text and 'href="/connexion"' in again.text   # un double-clic : le compte, lui, est créé
    assert "dataset.parti" in browser(server).get("/inscription").text          # … et le formulaire ne part plus deux fois


def test_signup_code_limits(server, monkeypatch):
    sent = []
    monkeypatch.setattr(courriel, "ready", lambda: True)
    monkeypatch.setattr(courriel, "send", lambda to, subject, text, **kw: sent.append(text))
    admin = login(server, ADMIN)
    code = admin.post("/api/en-ligne/admin/codes", json={"role": "solo"}).json()["code"]
    form = {"code": code, "nom": "Tom", "identifiant": "tom", "email": "tom@exemple.fr", "mot_de_passe": PASSWORD,
            "mot_de_passe2": PASSWORD, "conditions": "1"}
    token = form_token(browser(server).post("/inscription", data=form).text)
    good = pin(sent[-1])
    wrong = "000000" if good != "000000" else "111111"
    for left in (4, 3, 2, 1):
        assert f"{left} essai" in browser(server).post("/inscription/verifier",
                                                       data={"jeton": token, "code_email": wrong}).text
    assert "Demande un nouveau code" in browser(server).post("/inscription/verifier",
                                                              data={"jeton": token, "code_email": wrong}).text
    res = browser(server).post("/inscription/verifier", data={"jeton": token, "code_email": good})
    assert res.status_code == 400 and "Trop d&#x27;essais" in res.text   # même le bon code, après cinq essais
    for _ in range(4):                                                      # cinq codes par heure (le premier compte)
        assert browser(server).post("/inscription/renvoyer", data={"jeton": token}).status_code == 200
    assert "Trop de codes" in browser(server).post("/inscription/renvoyer", data={"jeton": token}).text
    # une demande expire au bout de 30 minutes
    with store.session() as conn:
        conn.execute("UPDATE inscriptions_attente SET expire_le = '2000-01-01 00:00:00'")
    res = browser(server).post("/inscription/verifier", data={"jeton": token, "code_email": pin(sent[-1])})
    assert res.status_code == 410
    assert browser(server).post("/inscription/verifier", data={"jeton": "inconnu", "code_email": "123456"}).status_code == 410
    # cinq demandes par heure avec un même code (la première a expiré : elle ne compte plus)
    for n in range(5):
        assert browser(server).post("/inscription", data={**form, "identifiant": f"tom{n}"}).status_code == 200
    assert "Trop d&#x27;inscriptions" in browser(server).post("/inscription", data={**form, "identifiant": "tom9"}).text
    with store.session() as conn:
        conn.execute("DELETE FROM inscriptions_attente")
    # l'e-mail qui ne part pas : rien n'est gardé
    def broken(*args, **kwargs):
        raise courriel.MailError("adresse refusée")
    monkeypatch.setattr(courriel, "send", broken)
    res = browser(server).post("/inscription", data={**form, "identifiant": "tom2"})
    assert res.status_code == 502 and "adresse refusée" in res.text
    with store.session() as conn:
        assert conn.execute("SELECT COUNT(*) FROM inscriptions_attente WHERE expire_le > '2001'").fetchone()[0] == 0


def test_online_garmin_watch(server, monkeypatch):
    simon = login(server, "simon")
    res = simon.post("/api/en-ligne/garmin/relier", json={})
    assert res.json()["adresse"].startswith("https://connect.garmin.com/oauth2Confirm?")
    assert simon.put("/api/en-ligne/garmin/donnees", json={"accepte": True}).status_code == 400   # pas encore reliée
    me = simon.get("/api/en-ligne/moi").json()
    assert me["compte"]["identifiant"] == "simon" and me["garmin"]["relie"] is False


def test_onboarding_flag(server):
    simon = login(server, "simon")
    assert simon.get("/api/bootstrap").json()["en_ligne"]["mise_en_route"] is None
    assert simon.put("/api/en-ligne/mise-en-route", json={}).status_code == 200
    assert simon.get("/api/bootstrap").json()["en_ligne"]["mise_en_route"]


def test_club_settings_reach_every_account(server):
    admin = login(server, ADMIN)
    assert admin.post("/api/en-ligne/admin/club").status_code == 400            # rien à diffuser encore
    partner = {"actif": True, "nom": "Club en ligne", "adresse": "https://app.clubenligne.fr/"}
    assert admin.put("/api/settings", json={"partenaire": partner}).status_code == 200
    logo = espaces.folder(account_id(ADMIN)) / "logos"
    logo.mkdir(parents=True, exist_ok=True)
    (logo / "logos.json").write_text('{"importes": [], "club": null, "partenaire": null, "accueil": true}')
    simon = login(server, "simon")                                     # nouveau compte : réglages du club d'office
    boot = simon.get("/api/bootstrap").json()
    assert boot["partenaire"]["actif"] is True and boot["partenaire"]["adresse"] == "https://app.clubenligne.fr/"
    assert (espaces.folder(account_id("simon")) / "logos" / "logos.json").exists()
    simon.put("/api/settings", json={"partenaire": {**partner, "actif": False}})
    res = admin.post("/api/en-ligne/admin/club").json()                 # diffusé à nouveau
    assert res["comptes"] == 1 and "partenaire" in res["reglages"]
    assert simon.get("/api/bootstrap").json()["partenaire"]["actif"] is True


def test_history_import_keeps_or_forgets_the_key(server, monkeypatch):
    import time

    from foulee import config, profile, vault
    from foulee import sync as sync_module

    simon = login(server, "simon")
    with espaces.using(account_id("simon")):
        vault.set_key("GCDC_cle-de-test")
    seen = {}

    def fake_run(*, since=None, progress=None, **kw):
        seen["profil"] = config.current_profile()["id"]
        return {"sources": {"garmin": {"seances_nouvelles": 3}}}

    monkeypatch.setattr(sync_module, "run", fake_run)
    monkeypatch.setattr(profile, "fetch_garmin_photo", lambda conn: seen.setdefault("photo", True))

    def run(**body):
        assert simon.post("/api/sync", json={"depuis": "2025-01-01", **body}).json()["lance"] is True
        for _ in range(100):
            if not simon.get("/api/sync").json()["job"]["en_cours"]:
                return
            time.sleep(0.05)

    run()                                                             # comme la version installée : la clé reste
    assert seen["profil"] == f"compte-{account_id('simon')}" and seen["photo"] is True
    pills = {p["cle"]: p for p in simon.get("/api/sync").json()["connexions"]}
    assert "garmin" in pills and pills["garmin"]["reglages"] == "montre" and pills["garmin"]["relisible"] is True
    with espaces.using(account_id("simon")):
        assert vault.has_key()
    run(oublier_cle=True)                                             # effacée si le coureur le demande
    with espaces.using(account_id("simon")):
        assert not vault.has_key()
    assert login(server, ADMIN).get("/api/sync").json()["job"]["en_cours"] is False   # chacun sa synchro
    res = simon.post("/api/sync", json={}).json()                     # sans clé ni Withings : le message en ligne
    assert res["lance"] is False and "toutes seules" in res["message"]


def test_online_pills(server):
    simon = login(server, "simon")
    (pill,) = simon.get("/api/bootstrap").json()["connexions"]
    assert pill["cle"] == "garmin" and pill["etat"] == "ko" and "pas encore reliée" in pill["texte"]
    assert pill["relisible"] is False and simon.get("/api/bootstrap").json()["calendrier"]["a_lien"] is False
    simon_id = account_id("simon")
    with store.session() as conn:
        conn.execute("INSERT INTO garmin_liens(compte_id, garmin_user, jetons, relie_le, donnees) VALUES (?,?,?,?,1)",
                     (simon_id, "u-1", "scelle", store.now()))
    (pill,) = simon.get("/api/bootstrap").json()["connexions"]
    assert pill["etat"] == "ok" and "envoie tes données" in pill["texte"]
    # verte, elle ne dit pas « aucune synchro réussie » : c'est Garmin qui envoie, et on sait quand il l'a fait
    assert pill["pousse"] is True and pill["derniere_reussie"] is None
    with store.session() as conn:
        for key, stamp in (("a", "2026-12-23 08:00:00"), ("b", "2026-12-24 07:30:00")):
            conn.execute("INSERT INTO garmin_recus(compte_id, type, cle, jour, contenu, recu_le) VALUES (?,?,?,?,?,?)",
                         (simon_id, "activities", key, stamp[:10], "scelle", stamp))
    (pill,) = simon.get("/api/bootstrap").json()["connexions"]
    assert pill["derniere_reussie"] == "2026-12-24 07:30:00"


def test_withings_relay_page_accepts_the_online_app(server):
    page = browser(server, "relais.foulee.test").get("/withings/").text
    assert 'h === "app.foulee.test"' in page and "__APP_HOTE__" not in page


def test_online_auto_sync_visits_each_space(server, monkeypatch):
    from foulee import config, enligne
    from foulee import sync as sync_module

    login(server, "simon").get("/api/bootstrap")                      # l'espace de Simon existe, pas celui du club
    simon_space = f"compte-{account_id('simon')}"
    assert [p["id"] for p in enligne.sync_profiles()] == [simon_space]
    calls = []

    def due(conn, now=None):
        if config.current_profile()["id"] == "en-panne":
            raise RuntimeError("base illisible")
        return ["calendrier"]

    monkeypatch.setattr(sync_module, "due_sources", due)
    broken = {"id": "en-panne", "nom": "en panne", "dossier": str(espaces.folder(999))}
    auto = enligne.AutoSync(lambda sources: calls.append((config.current_profile()["id"], sources)) or True,
                            lambda: {"resultat": {"statut": "ok"}}, lambda message: None,
                            profiles=lambda: [broken, *enligne.sync_profiles()])
    assert auto.tick() == {"resultat": {"statut": "ok"}}               # l'espace en panne ne bloque pas les autres
    assert calls == [(simon_space, ["calendrier"])]
    assert auto.watch() == []                                         # la montre envoie ses séances d'elle-même
    with store.session() as conn:
        conn.execute("UPDATE comptes SET actif = 0 WHERE identifiant = 'simon'")
    assert enligne.sync_profiles() == []                              # un compte bloqué ne se synchronise plus


def test_online_account_is_linked_to_the_relay_like_a_local_profile(server, monkeypatch):
    from foulee import coach, vault

    relay = browser(server, "relais.foulee.test")

    def send(method, url, *, headers, payload):
        assert url.startswith("https://relais.foulee.test/")
        res = relay.request(method, url[len("https://relais.foulee.test"):], headers=headers, json=payload)
        return res.status_code, res.json() if res.content else {}

    monkeypatch.setattr(coach, "transport", send)
    simon_id = account_id("simon")
    with store.session() as conn:                                     # Simon invite un élève, qui s'inscrit en ligne
        code = store.create_invitation(conn, simon_id)["code"]
        store.join(conn, code=code, ident="lea", name="Léa", password=PASSWORD)
    simon, lea = login(server, "simon"), login(server, "lea")
    boot = simon.get("/api/bootstrap").json()
    assert boot["coach"] == {"role": "coach", "nom": "Simon C.", "coach": None, "meme_club": False}
    assert lea.get("/api/coach").json()["relie"] is False             # relié au chargement de l'interface
    assert lea.get("/api/bootstrap").json()["coach"]["coach"] == "Simon C."
    info = lea.get("/api/coach").json()
    assert info["relie"] and info["adresse"] == "https://relais.foulee.test" and info["en_ligne"] is True
    assert info["compte"]["role"] == "eleve" and info["compte"]["coach"]["nom"] == "Simon C."
    with espaces.using(account_id("lea")):
        assert vault.get_secret("relais")                             # le jeton reste dans le coffre de l'espace
    assert "jeton" not in json.dumps(info)
    group = simon.get("/api/coach/groupe").json()                     # « Mes élèves », par le relais
    assert [s["identifiant"] for s in group["eleves"]] == ["lea"]
    assert lea.get("/api/coach/r/notifications").status_code == 200   # Réglages → Notifications
    assert lea.get("/api/coach/moi").status_code == 200              # « Mon coach »
    # le mot de passe change : ce navigateur et le lien de l'espace restent, les autres sessions se ferment
    other = login(server, "lea")
    res = lea.post("/api/coach/mot-de-passe", json={"actuel": PASSWORD, "nouveau": "un-tout-nouveau-secret"})
    assert res.status_code == 200
    assert lea.get("/api/coach").json()["relie"] and lea.get("/api/coach/moi").status_code == 200
    assert other.get("/api/views").status_code == 401
    assert lea.post("/api/coach/mot-de-passe", json={"actuel": "faux", "nouveau": "x" * 12}).status_code == 400
    # le rôle suit le relais (l'administrateur fait de Léa une coach)
    with store.session() as conn:
        conn.execute("UPDATE comptes SET role = 'coach', coach_id = NULL WHERE identifiant = 'lea'")
    assert lea.get("/api/bootstrap").json()["coach"]["role"] == "coach"


def test_space_calls_to_the_relay_stay_on_the_machine(server, monkeypatch):
    from foulee import enligne

    seen = {}

    def send(method, url, *, headers, payload):
        seen.update(url=url, host=headers.get("Host"))
        return 200, {}

    monkeypatch.setattr(enligne, "LOOPBACK", "http://127.0.0.1:8770")
    enligne._loopback_transport(send)("GET", "https://relais.foulee.test/api/v1/moi", headers={}, payload=None)
    assert seen == {"url": "http://127.0.0.1:8770/api/v1/moi", "host": "relais.foulee.test"}
    enligne._loopback_transport(send)("GET", "https://relais.autre.test/api/v1/moi", headers={}, payload=None)
    assert seen == {"url": "https://relais.autre.test/api/v1/moi", "host": None}


def test_several_accounts_in_one_browser_switch_like_local_profiles(server):
    from foulee.enligne_compte import OTHERS

    family = login(server, "simon")
    res = family.post("/connexion", data={"identifiant": ADMIN, "mot_de_passe": PASSWORD, "ajout": "1"})
    assert res.status_code == 303 and OTHERS in family.cookies          # Simon reste ouvert dans ce navigateur
    boot = family.get("/api/bootstrap").json()
    assert boot["en_ligne"]["compte"]["identifiant"] == ADMIN
    cards = {c["prenom"]: c for c in boot["utilisateurs"]}
    assert set(cards) == {"Simon", "William"} and cards["William"]["courant"] and not cards["Simon"]["courant"]
    # la bascule : sans mot de passe, comme un profil de la version installée
    assert family.post("/api/utilisateurs/choisir", json={"id": cards["Simon"]["id"]}).status_code == 200
    assert family.get("/api/bootstrap").json()["en_ligne"]["compte"]["identifiant"] == "simon"
    assert family.get(f"/api/utilisateurs/{cards['William']['id']}/photo").status_code == 404   # pas de photo
    # un compte qui n'est pas ouvert dans ce navigateur : ni bascule, ni photo
    with store.session() as conn:
        store.create_account(conn, ident="autre", name="Autre", password=PASSWORD, role="coach")
    stranger = f"compte-{account_id('autre')}"
    assert family.post("/api/utilisateurs/choisir", json={"id": stranger}).status_code == 404
    assert family.get(f"/api/utilisateurs/{stranger}/photo").status_code == 404
    assert family.post("/api/utilisateurs/choisir", json={"id": cards["William"]["id"]},
                       headers={"X-Foulee": ""}).status_code == 403   # en-tête exigé (pas de bascule forcée)
    # se reconnecter au même compte ne le double pas
    family.post("/connexion", data={"identifiant": "simon", "mot_de_passe": PASSWORD, "ajout": "1"})
    assert len(family.get("/api/bootstrap").json()["utilisateurs"]) == 2
    # « Déconnexion » ferme le compte affiché ; l'autre prend la suite, puis plus personne
    assert family.get("/deconnexion").headers["location"] == "/#/vue/accueil"
    assert family.get("/api/bootstrap").json()["en_ligne"]["compte"]["identifiant"] == ADMIN
    assert family.get("/deconnexion").headers["location"] == "/connexion"
    assert family.get("/api/views").status_code == 401
    assert "Ajouter un compte" in login(server, "simon").get("/connexion?ajout=1").text


def test_the_notice_downloads_from_the_site_and_the_app(server):
    guides = [f"/guide-{name}.pdf" for name in ("eleve", "coach", "atelier", "parcours", "coros")]
    for host in ("foulee.test", "www.foulee.test", "app.foulee.test"):
        for path in ("/notice.pdf", "/presentation.pdf", *guides):
            res = browser(server, host).get(path)                       # sans compte, même en maintenance
            assert res.status_code == 200 and res.headers["content-type"] == "application/pdf", (host, path)
            assert res.content.startswith(b"%PDF") and "inline" in res.headers["content-disposition"]
    assert "/notice.pdf" in browser(server, "foulee.test").get("/").text
    assert "/presentation.pdf" in browser(server, "foulee.test").get("/").text
    home = browser(server, "foulee.test").get("/").text
    assert all(path in home for path in guides)
    said = {name: re.findall(r"guide-[a-z]+", (config.STATIC_DIR / "js" / name).read_text(encoding="utf-8")) for name in ("faq.js", "montre-coros.js")}
    assert [f"/{name}.pdf" for name in dict.fromkeys(said["faq.js"])] == guides and said["montre-coros.js"] == ["guide-coros"]
    assert "/notice.pdf" in browser(server).get("/connexion").text


def test_domain_read_on_a_freshly_booted_machine(monkeypatch):
    """time.monotonic() part du démarrage : une machine allumée depuis moins d'une minute (GitHub Actions) ne doit pas
    prendre le cache vide pour une lecture récente."""
    monkeypatch.delenv("FOULEE_DOMAINE", raising=False)
    monkeypatch.setattr(hotes.time, "monotonic", lambda: 12.0)
    garmin.save_app("11111111-2222-3333-4444-555555555555", "secret-de-test", "relais.foulee.test")
    hotes.forget()
    assert hotes.domain() == "foulee.test"
    hotes.forget()


def test_forgotten_password_by_email(server, monkeypatch):
    sent = []
    monkeypatch.setattr(courriel, "ready", lambda: True)
    monkeypatch.setattr(courriel, "send", lambda to, subject, text, **kw: sent.append((to, subject, text)))
    assert "Mot de passe oublié" in browser(server).get("/connexion").text
    with store.session() as conn:
        simon = store.find(conn, "simon")["id"]
        notifs.signup_email(conn, simon, "simon@exemple.fr", verified=True)
    old = login(server, "simon")                        # une session ouverte, qui sera fermée
    # un identifiant inconnu, ou un compte sans adresse confirmée : la même page, rien n'est envoyé
    for ident in ("personne", ADMIN):
        res = browser(server).post("/mot-de-passe-oublie", data={"identifiant": ident})
        assert res.status_code == 200 and "Nouveau mot de passe" in res.text
    assert not sent
    res = browser(server).post("/mot-de-passe-oublie", data={"identifiant": "Simon"})
    ((to, subject, text),) = sent
    token, code = form_token(res.text), pin(text)
    assert to == "simon@exemple.fr" and code in subject
    new = "un-tout-nouveau-mot-de-passe"
    form = {"jeton": token, "code_email": code, "mot_de_passe": new, "mot_de_passe2": new}
    assert browser(server).post("/mot-de-passe-oublie/changer", data={**form, "mot_de_passe2": "autre"}).status_code == 400
    assert browser(server).post("/mot-de-passe-oublie/changer", data={**form, "mot_de_passe": "court",
                                                                      "mot_de_passe2": "court"}).status_code == 400
    wrong = "000000" if code != "000000" else "111111"
    res = browser(server).post("/mot-de-passe-oublie/changer", data={**form, "code_email": wrong})
    assert res.status_code == 400 and "4 essais restants" in res.text
    res = browser(server).post("/mot-de-passe-oublie/changer", data=form)
    assert res.status_code == 200 and "C'est fait" in res.text
    assert sent[-1][1] == "Foulée : ton mot de passe a changé"
    assert old.get("/api/en-ligne/boot").status_code in (401, 303)      # l'ancienne session est fermée
    with store.session() as conn:
        assert store.check_password(new, store.find(conn, "simon")["mot_de_passe"])
    again = browser(server).post("/mot-de-passe-oublie/changer", data=form)
    assert again.status_code == 400 and "expiré" in again.text           # le code ne sert qu'une fois
    # cinq codes par heure et par compte, puis plus rien ne part (la page ne change pas)
    count = len(sent)
    for _ in range(6):
        browser(server).post("/mot-de-passe-oublie", data={"identifiant": "simon"})
    assert len(sent) == count + 5


def confirm_address(ident, address, *, verified=True):
    with store.session() as conn:
        notifs.signup_email(conn, store.find(conn, ident)["id"], address, verified=verified)


def test_sign_in_with_the_email_address(server):
    """On oublie son identifiant, pas son adresse : les deux ouvrent le compte, si l'adresse a été confirmée."""
    assert "E-mail ou identifiant" in browser(server).get("/connexion").text
    confirm_address("simon", "Simon@Exemple.fr")
    client = login(server, " simon@exemple.FR ")
    assert client.get("/api/bootstrap").json()["en_ligne"]["compte"]["identifiant"] == "simon"
    # une adresse jamais confirmée ne sert à rien : n'importe qui aurait pu la taper
    confirm_address(ADMIN, "admin@exemple.fr", verified=False)
    res = browser(server).post("/connexion", data={"identifiant": "admin@exemple.fr", "mot_de_passe": PASSWORD})
    assert res.status_code == 401 and "incorrect" in res.text and 'value="admin@exemple.fr"' in res.text
    unknown = browser(server).post("/connexion", data={"identifiant": "personne@exemple.fr", "mot_de_passe": PASSWORD})
    assert unknown.status_code == 401
    # la page ne dit pas si l'adresse est connue : le même message, mot pour mot
    wrong = browser(server).post("/connexion", data={"identifiant": "simon@exemple.fr", "mot_de_passe": "faux"})
    assert re.search(r'class="msg">([^<]*)', unknown.text).group(1) == re.search(r'class="msg">([^<]*)', wrong.text).group(1)
    # le relais aussi (l'ancienne appli du PC)
    relay = browser(server, "relais.foulee.test")
    assert relay.post("/api/v1/connexion", json={"identifiant": "simon@exemple.fr", "mot_de_passe": PASSWORD}).status_code == 200


def test_the_email_address_does_not_give_more_tries(server):
    """Cinq essais faux par compte : passer de l'identifiant à l'adresse n'en redonne pas cinq."""
    confirm_address("simon", "simon@exemple.fr")
    for n in range(5):      # chaque fois d'une autre adresse Internet : c'est le compte qui se protège
        res = browser(server).post("/connexion", data={"identifiant": "simon@exemple.fr", "mot_de_passe": f"faux-{n}"},
                                   headers={"cf-connecting-ip": f"192.0.2.{n}"})
        assert res.status_code == 401
    elsewhere = {"cf-connecting-ip": "192.0.2.99"}
    for ident in ("simon", "simon@exemple.fr"):
        res = browser(server).post("/connexion", data={"identifiant": ident, "mot_de_passe": PASSWORD}, headers=elsewhere)
        assert res.status_code == 429 and COOKIE not in res.cookies


def test_a_parent_and_a_child_share_an_address(server, monkeypatch):
    """La même adresse pour deux comptes : le mot de passe dit lequel, et le mot de passe oublié donne un code à chacun."""
    sent = []
    monkeypatch.setattr(courriel, "ready", lambda: True)
    monkeypatch.setattr(courriel, "send", lambda to, subject, text, **kw: sent.append((to, subject, text)))
    with store.session() as conn:
        store.create_account(conn, ident="lucie", name="Lucie", password="le-mot-de-passe-de-lucie", role="solo")
    for ident in ("simon", "lucie"):
        confirm_address(ident, "famille@exemple.fr")
    for password, ident in ((PASSWORD, "simon"), ("le-mot-de-passe-de-lucie", "lucie")):
        client = login(server, "famille@exemple.fr", password)
        assert client.get("/api/bootstrap").json()["en_ligne"]["compte"]["identifiant"] == ident
    # mot de passe oublié : un seul e-mail, un code par compte, et chaque code ne change que le sien
    page = browser(server).post("/mot-de-passe-oublie", data={"identifiant": "famille@exemple.fr"})
    ((to, subject, text),) = sent
    assert to == "famille@exemple.fr" and not re.search(r"\d{6}", subject)
    codes = {ident: re.search(rf"« {ident} »[^\n]*?(\d{{6}})", text).group(1) for ident in ("simon", "lucie")}
    assert codes["simon"] != codes["lucie"]
    new = "un-tout-nouveau-mot-de-passe"
    form = {"jeton": form_token(page.text), "code_email": codes["lucie"], "mot_de_passe": new, "mot_de_passe2": new}
    res = browser(server).post("/mot-de-passe-oublie/changer", data=form)
    assert res.status_code == 200 and "lucie" in res.text
    login(server, "lucie", new)
    login(server, "simon", PASSWORD)
    # le même mot de passe sur les deux : Foulée ne choisit pas à la place de la personne
    with store.session() as conn:
        store.set_password(conn, store.find(conn, "lucie")["id"], PASSWORD)
    res = browser(server).post("/connexion", data={"identifiant": "famille@exemple.fr", "mot_de_passe": PASSWORD})
    assert res.status_code == 409 and "simon" in res.text and "lucie" in res.text and COOKIE not in res.cookies


def test_forgotten_password_reminds_the_identifier(server, monkeypatch):
    sent = []
    monkeypatch.setattr(courriel, "ready", lambda: True)
    monkeypatch.setattr(courriel, "send", lambda to, subject, text, **kw: sent.append((to, subject, text)))
    confirm_address("simon", "simon@exemple.fr")
    page = browser(server).post("/mot-de-passe-oublie", data={"identifiant": "Simon@exemple.fr"})
    unknown = browser(server).post("/mot-de-passe-oublie", data={"identifiant": "personne@exemple.fr"})
    strip = lambda text: re.sub(r'name="jeton" value="[^"]*"', "", text)            # noqa: E731
    assert strip(page.text) == strip(unknown.text) and len(sent) == 1               # la page ne dit pas si elle est connue
    assert "identifiant : simon" in sent[0][2] and pin(sent[0][2]) in sent[0][1]


def test_signup_suggests_an_identifier(server, monkeypatch):
    """« marie.dupont » d'après le nom, et la suite quand il est pris ; on peut le changer."""
    from foulee.relais.store import ident_from_name

    assert [ident_from_name(n) for n in ("Marie Dupont", "  Zoé  Lefèvre ", "Jean-Luc O'Brien", "Cœur d'Artichaut", "Li", "李")] == \
        ["marie.dupont", "zoe.lefevre", "jean-luc.obrien", "coeur.dartichaut", "", ""]
    assert len(ident_from_name("Un nom vraiment très très long pour un identifiant")) <= 32
    admin = login(server, ADMIN)
    code = admin.post("/api/en-ligne/admin/codes", json={"role": "solo"}).json()["code"]
    page = browser(server).get("/inscription", params={"code": code}).text
    assert "data-propose" in page and "avec ton e-mail" in page
    form = {"code": code, "nom": "Simon", "identifiant": "", "email": "s@exemple.fr", "mot_de_passe": PASSWORD,
            "mot_de_passe2": PASSWORD, "conditions": "1"}
    taken = browser(server).post("/inscription", data={**form, "identifiant": "simon"})
    assert taken.status_code == 400 and "déjà pris" in taken.text and 'value="simon2"' in taken.text
    # laissé vide : Foulée prend celui qu'elle propose, libre
    res = browser(server).post("/inscription", data=form)
    assert res.status_code == 303 and COOKIE in res.cookies
    with store.session() as conn:
        assert store.find(conn, "simon2")["nom"] == "Simon"


def test_club_settings_are_merged_not_replaced(server):
    """« Diffuser » ajoute les sites et les logos du club à ceux de l'élève : rien de ce qu'il avait ne disparaît."""
    import json

    admin, simon = login(server, ADMIN), login(server, "simon")
    club_sites = [{"id": "s1", "nom": "FFA", "adresse": "https://www.athle.fr/"},
                  {"id": "s2", "nom": "Ligue", "adresse": "https://ligue.example.org/"}]
    assert admin.put("/api/settings", json={"sites_externes": club_sites}).status_code == 200
    mine = [{"id": "s1", "nom": "Strava", "adresse": "https://www.strava.com/"},
            {"id": "s2", "nom": "athle", "adresse": "http://athle.fr"}]
    assert simon.put("/api/settings", json={"sites_externes": mine}).status_code == 200
    folder = {who: espaces.folder(account_id(who)) / "logos" for who in (ADMIN, "simon")}
    for who, name in ((ADMIN, "club"), ("simon", "perso")):
        folder[who].mkdir(parents=True, exist_ok=True)
        (folder[who] / "u1.png").write_bytes(name.encode())
    (folder[ADMIN] / "logos.json").write_text(json.dumps({"importes": [{"id": "u1", "nom": "Club", "empreinte": "c"}],
                                                          "club": "u1", "sites": {"s2": "u1"}, "accueil": True}))
    (folder["simon"] / "logos.json").write_text(json.dumps({"importes": [{"id": "u1", "nom": "Moi", "empreinte": "p"}],
                                                            "club": None, "sites": {"s1": "u1"}, "accueil": False}))
    assert admin.post("/api/en-ligne/admin/club", json={"quoi": ["sites_externes", "logos"]}).status_code == 200
    sites = simon.get("/api/settings").json()["sites_externes"]
    assert [(s["id"], s["nom"]) for s in sites] == [("s1", "Strava"), ("s2", "FFA"), ("s3", "Ligue")]
    state = json.loads((folder["simon"] / "logos.json").read_text())
    assert [x["id"] for x in state["importes"]] == ["u1", "u2"]                        # le sien garde sa place
    assert (folder["simon"] / "u1.png").read_bytes() == b"perso" and (folder["simon"] / "u2.png").read_bytes() == b"club"
    assert state["club"] == "u2" and state["sites"] == {"s1": "u1", "s3": "u2"} and state["accueil"] is False


def test_club_settings_choose_what_how_and_to_whom(server):
    """Diffuser : les sites et logos choisis un par un, fusionner ou écraser, à tous ou aux comptes choisis ; le choix
    des sites et logos vaut aussi pour les nouveaux comptes."""
    import json

    admin, simon = login(server, ADMIN), login(server, "simon")
    coach = account_id("simon")
    with store.session() as conn:
        lea = store.create_account(conn, ident="lea", name="Léa", password=PASSWORD, role="eleve", coach_id=coach)["id"]
    club_sites = [{"id": "s1", "nom": "FFA", "adresse": "https://www.athle.fr/"},
                  {"id": "s2", "nom": "Ligue", "adresse": "https://ligue.example.org/"}]
    assert admin.put("/api/settings", json={"sites_externes": club_sites}).status_code == 200
    simon.put("/api/settings", json={"sites_externes": [{"id": "s1", "nom": "Strava", "adresse": "https://www.strava.com/"}]})
    logos = espaces.folder(account_id(ADMIN)) / "logos"
    logos.mkdir(parents=True, exist_ok=True)
    for n in (1, 2):
        (logos / f"u{n}.png").write_bytes(f"club{n}".encode())
    (logos / "logos.json").write_text(json.dumps({"importes": [{"id": "u1", "nom": "Écusson", "empreinte": "a"},
                                                               {"id": "u2", "nom": "Ancien", "empreinte": "b"}],
                                                  "club": "u1", "sites": {"s2": "u2"}, "accueil": True}))
    material = admin.get("/api/en-ligne/admin/club").json()
    assert [s["nom"] for s in material["sites"]] == ["FFA", "Ligue"]
    assert [x["nom"] for x in material["logos"] if not x["integre"]] == ["Écusson", "Ancien"]
    assert {c["identifiant"] for c in material["comptes"]} >= {"simon", "lea"} and material["choix"]["club"] == "u1"
    assert login(server, "simon").get("/api/en-ligne/admin/club").status_code == 403

    def sites_of(who):
        return [s["nom"] for s in login(server, who).get("/api/settings").json().get("sites_externes") or []]

    # Fusion, à Simon seulement, la Ligue seule et l'écusson seul
    res = admin.post("/api/en-ligne/admin/club", json={"quoi": ["sites_externes", "logos"], "sites": ["s2"], "logos": ["u1"],
                                                     "mode": "fusion", "comptes": [account_id("simon")]})
    assert res.status_code == 200 and res.json()["comptes"] == 1
    assert sites_of("simon") == ["Strava", "Ligue"] and "Ligue" not in sites_of("lea")   # Léa : pas choisie
    state = json.loads((espaces.folder(account_id("simon")) / "logos" / "logos.json").read_text())
    assert [x["nom"] for x in state["importes"]] == ["Écusson"] and state["club"] == "u1"
    assert state["sites"] == {}                                  # l'ancien logo de la Ligue n'est pas parti
    # Écraser, à tous, tous les sites
    admin.post("/api/en-ligne/admin/club", json={"quoi": ["sites_externes"], "sites": None, "mode": "ecraser", "comptes": "tous"})
    assert sites_of("simon") == ["FFA", "Ligue"] and sites_of("lea") == ["FFA", "Ligue"]
    assert admin.post("/api/en-ligne/admin/club", json={"mode": "ecraser", "comptes": []}).status_code == 400
    assert admin.post("/api/en-ligne/admin/club", json={"mode": "remplacer"}).status_code == 400
    assert admin.post("/api/en-ligne/admin/club", json={"comptes": [999999]}).status_code == 400
    assert lea


def test_club_settings_can_be_sent_part_by_part_and_taken_back(server):
    """Chaque partie a son « Diffuser » et son « Retirer » : une info du club seule, un site, un logo, l'application
    partenaire ; ce que le compte a ajouté lui-même reste."""
    import json

    admin, simon = login(server, ADMIN), login(server, "simon")
    assert admin.put("/api/settings", json={
        "club": {"actif": True, "numero": "99999", "nom": "Club modèle", "ville": "Quelque-part", "telephone": "01 02 03 04 05"},
        "partenaire": {"actif": True, "nom": "Appli du club", "adresse": "https://appli.example.org/"},
        "sites_externes": [{"id": "s1", "nom": "FFA", "adresse": "https://www.athle.fr/"},
                           {"id": "s2", "nom": "Ligue", "adresse": "https://ligue.example.org/"}]}).status_code == 200
    assert simon.put("/api/settings", json={"club": {"actif": True, "numero": "99999", "nom": "Mon ancien nom", "licence": {"numero": "123"}},
                                     "sites_externes": [{"id": "s1", "nom": "Strava", "adresse": "https://www.strava.com/"}]}).status_code == 200
    champs = {c["id"] for c in admin.get("/api/en-ligne/admin/club").json()["champs"]}
    assert {"nom", "ville", "telephone", "actif"} <= champs and "licence" not in champs
    me = [account_id("simon")]

    def post(**body):
        res = admin.post("/api/en-ligne/admin/club", json={"comptes": me, **body})
        assert res.status_code == 200, res.text
        return res.json()

    def club_of():
        return simon.get("/api/settings").json()["club"]

    post(partie="club", champs=["telephone"])                       # une seule info
    assert club_of()["telephone"] == "01 02 03 04 05" and club_of()["nom"] == "Mon ancien nom"
    post(partie="club", champs=["nom", "ville"], mode="ecraser")
    assert club_of()["nom"] == "Club modèle" and club_of()["telephone"] == "01 02 03 04 05"
    assert post(partie="club", champs=["telephone"], action="retirer")["changes"] == 1
    assert club_of()["telephone"] == "" and club_of()["licence"]["numero"] == "123"
    # les sites : la Ligue part, Strava (à lui) reste
    post(partie="sites_externes", sites=None)
    post(partie="sites_externes", sites=["s2"], action="retirer")
    assert [s["nom"] for s in simon.get("/api/settings").json()["sites_externes"]] == ["Strava", "FFA"]
    # l'application partenaire : diffusée, puis retirée
    post(partie="partenaire")
    assert simon.get("/api/settings").json()["partenaire"]["nom"] == "Appli du club"
    post(partie="partenaire", action="retirer")
    assert (simon.get("/api/settings").json()["partenaire"] or {}).get("nom") != "Appli du club"
    # un logo : diffusé, puis retiré (son fichier aussi)
    logos = espaces.folder(account_id(ADMIN)) / "logos"
    logos.mkdir(parents=True, exist_ok=True)
    (logos / "u1.png").write_bytes(b"club")
    (logos / "logos.json").write_text(json.dumps({"importes": [{"id": "u1", "nom": "Écusson", "empreinte": "e"}], "club": "u1"}))
    post(partie="logos", logos=["u1"])
    theirs = espaces.folder(account_id("simon")) / "logos"
    assert json.loads((theirs / "logos.json").read_text())["club"] == "u1"
    post(partie="logos", logos=["u1"], action="retirer")
    state = json.loads((theirs / "logos.json").read_text())
    assert state["importes"] == [] and "club" not in state and not (theirs / "u1.png").exists()
    assert admin.post("/api/en-ligne/admin/club", json={"partie": "inconnue"}).status_code == 400
    assert admin.post("/api/en-ligne/admin/club", json={"action": "effacer"}).status_code == 400


def test_shared_atelier_sessions_between_accounts_of_one_browser(server):
    from foulee import renfo_seances

    family = login(server, "simon")
    family.post("/connexion", data={"identifiant": ADMIN, "mot_de_passe": PASSWORD, "ajout": "1"})
    # William (le compte ouvert) partage une séance, en garde une pour lui
    session = {"titre": "Ma routine", "exercices": [{"nom": "Squat", "series": 3, "reps": "10"}]}
    res = family.put("/api/renfo/seances", json={"seances": [{**session, "partage": True}, {**session, "titre": "Perso"}]},
                     headers={"X-Foulee": "1"})
    assert [s.get("partage") for s in res.json()["seances"]] == [True, None]
    assert renfo_seances.clean({**session, "partage": "oui"}).get("partage") is None   # seulement un vrai oui
    assert family.get("/api/en-ligne/atelier/partagees").json() == {"course": [], "renfo": []}   # pas les siennes
    # depuis Simon, ouvert dans le même navigateur : la séance partagée, avec qui la partage
    cards = {c["prenom"]: c for c in family.get("/api/bootstrap").json()["utilisateurs"]}
    family.post("/api/utilisateurs/choisir", json={"id": cards["Simon"]["id"]}, headers={"X-Foulee": "1"})
    shared = family.get("/api/en-ligne/atelier/partagees").json()
    assert [(s["titre"], s["de"]) for s in shared["renfo"]] == [("Ma routine", "William")]
    # un navigateur où William n'est pas ouvert ne voit rien
    assert login(server, "simon").get("/api/en-ligne/atelier/partagees").json() == {"course": [], "renfo": []}
