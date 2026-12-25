"""Le connecteur Claude de Foulée en ligne : l'OAuth de bout en bout (inscription de Claude, « Autoriser », jetons),
les outils sur l'espace du seul compte du jeton, le connecteur retiré par l'administrateur, la déconnexion depuis les
Réglages ; et la bêta légère (testeurs, nouveautés en test)."""

import base64
import hashlib
import json
import secrets
from urllib.parse import parse_qs, urlsplit

import pytest
from fastapi.testclient import TestClient
from test_enligne import admitted

from foulee import claude_en_ligne, db
from foulee.enligne import COOKIE, create_online_app
from foulee.relais import espaces, garmin, hotes, service, store
from foulee.relais.app import create_relay_app
from foulee.vitrine import create_site_app

PASSWORD = "un-mot-de-passe-solide"
CALLBACK = "https://claude.ai/api/mcp/auth_callback"
MCP = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
       "MCP-Protocol-Version": "2025-06-18"}


@pytest.fixture
def server():
    hotes.forget()
    garmin.save_app("11111111-2222-3333-4444-555555555555", "secret-de-test", "relais.foulee.test")
    with store.session() as conn:
        store.create_account(conn, ident="admin.club", name="William L.", password=PASSWORD, role="coach", admin=True)
        store.create_account(conn, ident="simon", name="Simon C.", password=PASSWORD, role="coach")
    yield hotes.Dispatch(create_relay_app(), create_online_app, create_site_app)
    hotes.forget()


def browser(app):
    return TestClient(app, base_url="https://app.foulee.test", follow_redirects=False)


def login(app, ident):
    client = browser(app)
    res = client.post("/connexion", data={"identifiant": ident, "mot_de_passe": PASSWORD})
    assert res.status_code == 303 and COOKIE in res.cookies, res.text
    client.headers["X-Foulee"] = "1"
    if ident == "admin.club":
        admitted(client, ident)
    return client


def account_id(ident):
    with store.session() as conn:
        return store.find(conn, ident)["id"]


def register(client, uris=(CALLBACK,)):
    return client.post("/register", json={"redirect_uris": list(uris), "token_endpoint_auth_method": "none",
                                          "grant_types": ["authorization_code", "refresh_token"],
                                          "response_types": ["code"], "client_name": "Claude"})


def start(client, client_id):
    """/authorize comme Claude : la page « Autoriser » de Foulée (sa demande) et le vérificateur PKCE."""
    verifier = secrets.token_urlsafe(40)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    res = client.get("/authorize", params={"response_type": "code", "client_id": client_id, "redirect_uri": CALLBACK,
                                           "code_challenge": challenge, "code_challenge_method": "S256",
                                           "state": "etat-claude", "scope": "foulee",
                                           "resource": "https://app.foulee.test/mcp"})
    assert res.status_code == 302, res.text
    target = res.headers["location"]
    assert target.startswith("https://app.foulee.test/claude/autoriser?demande=")
    return target.removeprefix("https://app.foulee.test"), verifier


def connect(app, ident):
    """Le parcours complet d'un membre : Claude s'inscrit, le membre autorise, Claude obtient ses jetons."""
    client = login(app, ident)
    client_id = register(client).json()["client_id"]
    page, verifier = start(client, client_id)
    assert "Autoriser" in client.get(page).text
    demande = parse_qs(urlsplit(page).query)["demande"][0]
    res = client.post("/claude/autoriser", data={"demande": demande, "choix": "oui"})
    back = urlsplit(res.headers["location"])
    assert f"{back.scheme}://{back.netloc}{back.path}" == CALLBACK
    query = parse_qs(back.query)
    assert query["state"] == ["etat-claude"]
    tokens = client.post("/token", data={"grant_type": "authorization_code", "code": query["code"][0],
                                         "redirect_uri": CALLBACK, "client_id": client_id,
                                         "code_verifier": verifier}).json()
    assert tokens["token_type"] == "Bearer" and tokens["expires_in"] == 3600, tokens
    return client, client_id, tokens


def rpc(client, token, method, params=None, ident=1):
    body = {"jsonrpc": "2.0", "id": ident, "method": method, **({"params": params} if params is not None else {})}
    return client.post("/mcp", headers={**MCP, "Authorization": f"Bearer {token}"}, json=body)


def tool(client, token, name, arguments=None):
    res = rpc(client, token, "tools/call", {"name": name, "arguments": arguments or {}})
    assert res.status_code == 200, res.text
    result = res.json()["result"]
    assert not result.get("isError"), result
    return result.get("structuredContent") or json.loads(result["content"][0]["text"])


def test_claude_finds_foulee_and_its_sign_in(server):
    client = browser(server)
    resource = client.get("/.well-known/oauth-protected-resource/mcp").json()
    assert resource["resource"] == "https://app.foulee.test/mcp"
    assert resource["authorization_servers"] == ["https://app.foulee.test"]
    meta = client.get("/.well-known/oauth-authorization-server").json()
    assert meta["registration_endpoint"] == "https://app.foulee.test/register"
    assert meta["code_challenge_methods_supported"] == ["S256"]
    unauthorized = client.post("/mcp", headers=MCP, json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    assert unauthorized.status_code == 401
    assert "resource_metadata=" in unauthorized.headers["www-authenticate"]
    # Seul Claude s'inscrit : claude.ai, claude.com, ou Claude Code sur le poste
    assert register(client).status_code == 201
    assert register(client, ["https://claude.com/api/mcp/auth_callback"]).status_code == 201
    assert register(client, ["http://localhost:3118/callback"]).status_code == 201
    for bad in ("https://evil.example/cb", "http://claude.ai/api/mcp/auth_callback", "http://localhost.evil.example/cb"):
        res = register(client, [bad])
        assert res.status_code == 400 and res.json()["error"] == "invalid_redirect_uri", bad


def test_a_member_authorizes_claude_and_the_tools_read_his_space(server):
    client, _, tokens = connect(server, "admin.club")
    init = rpc(client, tokens["access_token"], "initialize",
               {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "essai", "version": "1"}})
    assert init.status_code == 200
    instructions = init.json()["result"]["instructions"]
    assert instructions.startswith("Foulée en ligne") and "changer_utilisateur" not in instructions
    names = {t["name"] for t in rpc(client, tokens["access_token"], "tools/list").json()["result"]["tools"]}
    assert {"statut", "forme_du_jour", "detail_seance", "requete_sql", "enregistrer_vue"} <= names
    assert not names & {"utilisateurs", "changer_utilisateur", "synchroniser"}   # propres à la version installée
    state = tool(client, tokens["access_token"], "statut")
    assert state["utilisateur"] == "William" and "strava" not in state
    view = tool(client, tokens["access_token"], "enregistrer_vue",
                {"nom": "Vue de Claude", "tuiles": [{"type": "kpi", "w": 3, "h": 1, "params": {"metrique": "sleep_s"}}]})
    assert view["adresse"].startswith("https://app.foulee.test/#/vue/")
    # la vue est bien dans l'espace du compte
    with espaces.using(account_id("admin.club")), db.session(readonly=True) as conn:
        assert conn.execute("SELECT 1 FROM views WHERE id = ?", (view["vue"]["id"],)).fetchone()


def test_claude_knows_the_watch_is_linked(server):
    """Garmin envoie les données tout seul : « Aucune clé API : la synchro est en pause » faisait dire à Claude que rien
    n'arrivait, montre reliée ou non. Le connecteur dit la même chose que la pastille de l'interface."""
    client, _, tokens = connect(server, "simon")
    simon = account_id("simon")
    garmin_state = tool(client, tokens["access_token"], "statut")["connexions"][0]
    assert garmin_state["etat"] == "ko" and "Montre pas encore reliée" in garmin_state["texte"]
    with store.session() as conn:
        conn.execute("INSERT INTO garmin_liens(compte_id, garmin_user, jetons, relie_le, donnees) VALUES (?, 'g-1', 'x', ?, 1)",
                     (simon, store.now()))
        conn.execute("INSERT INTO garmin_recus(compte_id, type, cle, jour, contenu, recu_le) VALUES (?, 'dailies', 'c', "
                     "'2026-12-24', '', '2026-12-24 18:05:00')", (simon,))
    state = tool(client, tokens["access_token"], "statut")
    assert state["connexions"][0]["etat"] == "ok" and "Garmin envoie tes données" in state["connexions"][0]["texte"]
    assert state["synchro"]["derniere_reussie"] == state["connexions"][0]["derniere_reussie"] == "2026-12-24 18:05:00"
    assert "clé" not in json.dumps(state["connexions"], ensure_ascii=False) and "facultative" in state["cle_api_garmin"]


def test_each_token_reads_only_its_own_account(server):
    for ident, name in (("admin.club", "William"), ("simon", "Simon")):
        login(server, ident).get("/api/bootstrap")   # l'espace se crée à la première visite
        with espaces.using(account_id(ident)), db.session() as conn:
            db.set_setting(conn, "profil", {"prenom": name, "logo": "foulee"})
    _, _, mine = connect(server, "admin.club")
    client, _, his = connect(server, "simon")
    assert tool(client, mine["access_token"], "reglages")["profil"]["prenom"] == "William"
    assert tool(client, his["access_token"], "reglages")["profil"]["prenom"] == "Simon"
    rows = tool(client, his["access_token"], "requete_sql", {"sql": "SELECT value FROM settings WHERE key = 'profil'"})
    assert "Simon" in rows["lignes"][0][0] and "William" not in json.dumps(rows)
    refused = tool(client, his["access_token"], "requete_sql", {"sql": "ATTACH DATABASE 'relais.db' AS r"})
    assert "erreur" in refused


def test_open_to_all_and_the_admin_can_withdraw_it(server):
    simon = login(server, "simon")
    boot = simon.get("/api/bootstrap").json()["en_ligne"]
    assert boot["fonctions"]["claude"] is True and "claude" not in boot["nouveautes"]   # proposé à tous, plus « en test »
    client, _, tokens = connect(server, "simon")
    assert tool(client, tokens["access_token"], "statut")["utilisateur"] == "Simon"
    # retiré par l'administrateur : plus aucun jeton n'est accepté, la page « Autoriser » le dit
    admin = login(server, "admin.club")
    assert admin.put("/api/en-ligne/admin/service", json={"claude": False}).json()["service"]["claude"] is False
    assert rpc(client, tokens["access_token"], "tools/list").status_code == 401
    assert simon.get("/api/en-ligne/claude").json()["ouvert"] is False
    page, _ = start(simon, register(simon).json()["client_id"])
    closed = simon.get(page)
    assert closed.status_code == 403 and "retiré le connecteur Claude" in closed.text
    demande = parse_qs(urlsplit(page).query)["demande"][0]
    denied = simon.post("/claude/autoriser", data={"demande": demande, "choix": "oui"})
    assert parse_qs(urlsplit(denied.headers["location"]).query)["error"] == ["access_denied"]
    assert admin.put("/api/en-ligne/admin/service", json={"claude": "tous"}).status_code == 400


def test_light_beta_testers_and_previews(server):
    """La bêta légère : le bouton « Testeur », et une nouveauté en test fermée, réservée aux testeurs (et à
    l'administrateur) ou ouverte à tous."""
    admin = login(server, "admin.club")
    assert admin.put(f"/api/en-ligne/admin/comptes/{account_id('simon')}", json={"testeur": True}).status_code == 200
    simon = next(c for c in admin.get("/api/en-ligne/admin").json()["comptes"] if c["identifiant"] == "simon")
    assert simon["testeur"] is True
    member, tester, chief = {"admin": False}, {"testeur": True}, {"admin": True}
    for level, expected in (("non", (False, False, False)), ("testeurs", (False, True, True)),
                            ("tous", (True, True, True))):
        settings = {"essai": level}
        assert tuple(service.open_to(settings, "essai", who) for who in (member, tester, chief)) == expected, level


def test_tokens_rotate_and_the_member_can_disconnect(server):
    client, client_id, tokens = connect(server, "admin.club")
    renewed = client.post("/token", data={"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"],
                                          "client_id": client_id}).json()
    assert renewed["access_token"] != tokens["access_token"] and renewed["refresh_token"] != tokens["refresh_token"]
    again = client.post("/token", data={"grant_type": "refresh_token", "refresh_token": tokens["refresh_token"],
                                        "client_id": client_id})
    assert again.status_code == 400 and again.json()["error"] == "invalid_grant"    # l'ancien ne sert plus
    assert rpc(client, tokens["access_token"], "tools/list").status_code == 401
    assert rpc(client, renewed["access_token"], "tools/list").status_code == 200
    # Réglages → Claude : la connexion, puis « Déconnecter »
    state = client.get("/api/en-ligne/claude").json()
    assert state["ouvert"] and state["adresse"] == "https://app.foulee.test/mcp"
    assert [c["client"] for c in state["connexions"]] == ["Claude"]
    assert client.delete(f"/api/en-ligne/claude?lot={state['connexions'][0]['lot']}").json()["connexions"] == []
    assert rpc(client, renewed["access_token"], "tools/list").status_code == 401
    # les jetons ne sont gardés qu'en empreinte
    with store.session() as conn:
        assert not conn.execute("SELECT 1 FROM claude_jetons WHERE empreinte = ?", (renewed["access_token"],)).fetchone()


def test_an_authorization_code_serves_once(server):
    client = login(server, "admin.club")
    client_id = register(client).json()["client_id"]
    page, verifier = start(client, client_id)
    demande = parse_qs(urlsplit(page).query)["demande"][0]
    code = parse_qs(urlsplit(client.post("/claude/autoriser", data={"demande": demande, "choix": "oui"})
                             .headers["location"]).query)["code"][0]
    form = {"grant_type": "authorization_code", "code": code, "redirect_uri": CALLBACK, "client_id": client_id,
            "code_verifier": verifier}
    assert client.post("/token", data={**form, "code_verifier": "x" * 50}).status_code == 400   # PKCE
    assert client.post("/token", data=form).status_code == 200
    assert client.post("/token", data=form).status_code == 400
    # la demande est consommée : la page « Autoriser » a expiré
    assert client.get(page).status_code == 410


def test_sign_in_returns_only_to_the_claude_page(server):
    client = browser(server)
    page, _ = start(client, register(client).json()["client_id"])
    res = client.get(page)
    assert res.status_code == 303 and res.headers["location"] == f"/connexion?suite={page}"
    form = client.get(res.headers["location"]).text
    assert f'name="suite" value="{page}"' in form
    after = client.post("/connexion", data={"identifiant": "simon", "mot_de_passe": PASSWORD, "suite": page})
    assert after.headers["location"] == page
    other = browser(server)
    assert 'name="suite"' not in other.get("/connexion?suite=https://evil.example/").text
    after = other.post("/connexion", data={"identifiant": "simon", "mot_de_passe": PASSWORD,
                                           "suite": "//evil.example/claude/autoriser?demande=" + "a" * 20})
    assert after.headers["location"] == "/"


def test_the_consent_form_refuses_other_sites(server):
    client = login(server, "admin.club")
    page, _ = start(client, register(client).json()["client_id"])
    demande = parse_qs(urlsplit(page).query)["demande"][0]
    assert client.get(page).headers["referrer-policy"] == "same-origin"   # le formulaire part avec son origine
    for headers in ({"Origin": "https://evil.example"}, {"Sec-Fetch-Site": "cross-site", "Origin": "null"}):
        res = client.post("/claude/autoriser", data={"demande": demande, "choix": "oui"}, headers=headers)
        assert res.status_code == 403 and "ne vient pas de Foulée" in res.text
    # « Origin: null » d'un navigateur discret, depuis la page même : accepté (Chrome avec « no-referrer »)
    res = client.post("/claude/autoriser", data={"demande": demande, "choix": "oui"},
                      headers={"Origin": "null", "Sec-Fetch-Site": "same-origin"})
    assert res.status_code == 303 and "code=" in res.headers["location"]


def test_admin_page_and_settings_offer_it(server):
    admin = login(server, "admin.club")
    page = admin.get("/admin").text
    assert 'data-svc="claude"' in page and 'data-svc="parcours"' in page   # une fonction, et la nouveauté en test
    assert "data-tester" in page
    assert claude_en_ligne.online_instructions().count("Foulée en ligne") >= 1
