"""Sauvegardes et restauration du relais (page d'administration), et la supervision du serveur."""
import io
import json
import re
import sys
import zipfile

import pytest
from test_enligne import ADMIN, PASSWORD, login
from test_enligne_admin import server  # noqa: F401 — la fixture

from foulee import config, db
from foulee.relais import espaces, sauvegarde, service, store, supervision

SECRET_WORDS = "un-mot-de-passe-solide"


def wait_done(client):
    job = sauvegarde.wait(60)
    assert job["etat"] == "termine", job
    return client.get("/api/en-ligne/admin/sauvegardes").json()


def space_note(account_id, value=None):
    with espaces.using(account_id), db.session() as conn:
        if value is not None:
            db.set_meta(conn, "note_test", value)
        row = conn.execute("SELECT value FROM meta WHERE key = 'note_test'").fetchone()
        return row[0] if row else None


@pytest.fixture
def admin(server):  # noqa: F811
    client = login(server, ADMIN)
    yield client
    sauvegarde.wait(60)


def test_backup_then_partial_and_full_restores(server, admin):  # noqa: F811
    with store.session() as conn:
        simon = store.find(conn, "simon")["id"]
        lea = store.create_account(conn, ident="lea", name="Léa", password=PASSWORD, role="eleve", coach_id=simon)["id"]
    space_note(simon, "simon-avant")
    space_note(lea, "lea-avant")
    secret = config.secrets_dir() / "essai-secret.txt"
    secret.write_text("valeur-avant")

    # Une sauvegarde complète ; les secrets demandent un mot de passe assez long
    everything = ["relais", "reglages", "espaces", "secrets"]
    assert admin.post("/api/en-ligne/admin/sauvegardes", json={"parties": everything, "mot_de_passe": "court"}
                      ).status_code == 400
    assert admin.post("/api/en-ligne/admin/sauvegardes", json={"parties": []}).status_code == 400
    admin.post("/api/en-ligne/admin/sauvegardes", json={"parties": everything, "mot_de_passe": SECRET_WORDS})
    state = wait_done(admin)
    (first,) = state["sauvegardes"]
    assert first["parties"] == everything and first["comptes"] == 3 and first["espaces"] == 2
    assert {m["identifiant"] for m in first["membres"]} == {"simon", "lea"}
    download = admin.get(f"/api/en-ligne/admin/sauvegardes/fichier/{first['nom']}")
    assert download.status_code == 200 and download.headers["content-type"] == "application/zip"
    raw = download.content
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        names = archive.namelist()
        assert "relais/relais.db" in names and "reglages/meta.json" in names and "secrets/secrets.bin" in names
        assert any(n.startswith(f"espaces/compte-{lea}/") for n in names)
        assert b"valeur-avant" not in archive.read("secrets/secrets.bin")       # chiffrés
    assert login(server, "simon").get(f"/api/en-ligne/admin/sauvegardes/fichier/{first['nom']}").status_code == 403
    assert admin.get("/api/en-ligne/admin/sauvegardes/fichier/..%2Frelais.db").status_code in (400, 404)

    # Tout change ensuite
    with store.session() as conn:
        service.update(conn, {"inscriptions": False})
        store.delete_account(conn, lea)
    space_note(simon, "simon-apres")
    secret.write_text("valeur-apres")

    def restore(parts, **extra):
        return admin.post(f"/api/en-ligne/admin/sauvegardes/fichier/{first['nom']}/restaurer",
                          json={"parties": parts, "confirmation": "RESTAURER", **extra})

    assert admin.post(f"/api/en-ligne/admin/sauvegardes/fichier/{first['nom']}/restaurer",
                      json={"parties": ["reglages"]}).status_code == 400              # sans confirmation
    # 1. Les réglages seuls : les comptes ne bougent pas
    assert restore(["reglages"]).status_code == 200
    wait_done(admin)
    with store.session() as conn:
        assert service.get(conn)["inscriptions"] is True and store.find(conn, "lea") is None
        assert service.get(conn)["maintenance"] is False                      # remise comme avant
    # 2. Les secrets : le mauvais mot de passe est refusé tout de suite
    bad = restore(["secrets"], mot_de_passe="pas-le-bon-mot-de-passe")
    assert bad.status_code == 400 and "incorrect" in bad.json()["detail"]
    assert restore(["secrets"], mot_de_passe=SECRET_WORDS).status_code == 200
    wait_done(admin)
    assert secret.read_text() == "valeur-avant"
    # 3. La base du relais : Léa revient
    assert restore(["relais"]).status_code == 200
    wait_done(admin)
    with store.session() as conn:
        assert store.find(conn, "lea")["id"] == lea
    admin = login(server, ADMIN)                                             # sa session date d'avant
    # 4. Un seul espace : celui de Simon, pas celui de Léa
    space_note(lea, "lea-apres")
    assert restore(["espaces"], comptes=[simon]).status_code == 200
    state = wait_done(admin)
    assert space_note(simon) == "simon-avant" and space_note(lea) == "lea-apres"
    assert "1 espace(s)" in state["travail"]["message"]
    # Chaque restauration a laissé une sauvegarde de sécurité
    assert sum("avant-restauration" in b["nom"] for b in state["sauvegardes"]) == 4

    # Une archive envoyée depuis l'ordinateur : gardée si elle est valable
    sent = admin.put("/api/en-ligne/admin/sauvegardes/envoi?nom=ma-copie.zip", content=raw,
                     headers={"X-Foulee": "1", "Content-Type": "application/zip"})
    assert sent.status_code == 200 and sent.json()["recue"].startswith("foulee-sauvegarde-ma-copie")
    junk = admin.put("/api/en-ligne/admin/sauvegardes/envoi?nom=x.zip", content=b"pas une archive",
                     headers={"X-Foulee": "1", "Content-Type": "application/zip"})
    assert junk.status_code == 400
    assert admin.delete(f"/api/en-ligne/admin/sauvegardes/fichier/{sent.json()['recue']}").status_code == 200


def test_partial_backup_and_what_it_can_restore(server, admin):  # noqa: F811
    admin.post("/api/en-ligne/admin/sauvegardes", json={"parties": ["reglages"]})
    (only,) = wait_done(admin)["sauvegardes"]
    assert "partielle" in only["nom"] and only["parties"] == ["reglages"]
    res = admin.post(f"/api/en-ligne/admin/sauvegardes/fichier/{only['nom']}/restaurer",
                     json={"parties": ["relais"], "confirmation": "RESTAURER"})
    assert res.status_code == 400 and "ne contient pas" in res.json()["detail"]


def test_a_newer_backup_is_refused(server, admin):  # noqa: F811
    admin.post("/api/en-ligne/admin/sauvegardes", json={"parties": ["reglages"]})
    (only,) = wait_done(admin)["sauvegardes"]
    path = sauvegarde.path_of(only["nom"])
    with zipfile.ZipFile(path) as archive:
        files = {n: archive.read(n) for n in archive.namelist()}
    manifest = json.loads(files["manifest.json"])
    manifest["foulee"] = "99.0.0"
    files["manifest.json"] = json.dumps(manifest).encode()
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    with pytest.raises(sauvegarde.BackupError, match="plus récent"):
        sauvegarde.restore(only["nom"], ["reglages"])


def test_server_supervision(server, admin, monkeypatch):  # noqa: F811
    supervision.forget()
    seen = []
    monkeypatch.setattr(supervision, "_outside", lambda host, path: seen.append(host) or {"adresse": host, "joignable": True,
                                                                                          "code": 200, "delai_ms": 42})
    data = admin.get("/api/en-ligne/admin/supervision").json()
    machine = data["machine"]
    assert machine["coeurs"] and machine["disques"] and machine["donnees"]["dossier"]
    if sys.platform.startswith("linux"):              # /proc : la VM du relais (ailleurs, ces valeurs manquent)
        assert machine["memoire"]["total"] and machine["processus"]["memoire"]
    assert set(data["cloudflare"]) >= {"service", "tunnel", "exterieur", "domaine"}
    assert seen == ["relais.foulee.test", "app.foulee.test", "www.foulee.test"]           # de l'extérieur
    assert all(c["joignable"] for c in data["cloudflare"]["exterieur"])
    assert set(data["voisins"]) >= {"relais", "mise_a_jour", "garmin_dernier_envoi", "courriel"}
    assert login(server, "simon").get("/api/en-ligne/admin/supervision").status_code == 403


def test_admin_page_has_the_server_map_and_the_backups(server, admin):  # noqa: F811
    page = admin.get("/admin").text
    for piece in ('id="serveur"', 'id="schema"', 'id="supervision"', 'id="sv-pause"', 'id="sauvegardes"', 'id="bk"',
                  'class="adm-rail"', 'data-go="sauvegardes"', 'id="sec-sauvegardes"', 'href="/">', 'id="carte-comptes"', 'id="carte-commandes"'):
        assert piece in page, piece
    # une rubrique par entrée de la colonne, chacune bien refermée
    from foulee.enligne_admin import ADMIN_SECTIONS
    assert page.count('<section class="adm-sec"') == page.count("</section>") == len(ADMIN_SECTIONS)
    for key, _title, _icon in ADMIN_SECTIONS:
        assert f'data-go="{key}"' in page and f'data-sec="{key}"' in page, key
    assert re.search(r'<script type="module" src="/static/v-[0-9a-f]{12}/js/admin-serveur.js">', page)
    assert re.search(r'<link rel="stylesheet" href="/static/v-[0-9a-f]{12}/css/admin-serveur.css">', page)
    script = admin.get("/static/js/admin-serveur.js")
    assert script.status_code == 200 and "javascript" in script.headers["content-type"]
    source = script.text
    # les trois dispositions du schéma (très grand écran, ordinateur, téléphone), la copie sur le Drive
    schema = admin.get("/static/js/admin-schema.js").text
    assert all(f"function {shape}Schema" in schema for shape in ("pano", "wide", "tall"))
    assert "Google Drive" in schema and "Version installée" not in schema and "Proxmox" not in schema
    for route in ("/api/en-ligne/admin/supervision", "/api/en-ligne/admin/supervision/historique", "/api/en-ligne/admin/sauvegardes"):
        assert route in source
    assert admin.get("/static/css/admin-serveur.css").status_code == 200
    # les grosses archives passent par SSH : la carte des commandes l'explique
    assert "/var/lib/foulee/sauvegardes" in page and "Préparer une grosse sauvegarde à récupérer" in page


def test_supervision_needs_no_linux_extras(server, admin, monkeypatch):  # noqa: F811
    """Ailleurs que sur la VM (ou sans systemctl ni cloudflared), les valeurs manquent, rien ne casse."""
    supervision.forget()
    monkeypatch.setattr(supervision, "_read", lambda path: None)
    monkeypatch.setattr(supervision, "_service_state", lambda name: None)
    monkeypatch.setattr(supervision, "_tunnel_ready", lambda: None)
    monkeypatch.setattr(supervision, "_outside", lambda host, path: {"adresse": host, "joignable": False, "erreur": "hors ligne"})
    data = admin.get("/api/en-ligne/admin/supervision").json()
    assert data["machine"]["cpu_pct"] is None and data["machine"]["memoire"]["total"] is None
    assert data["cloudflare"]["service"] is None and data["cloudflare"]["tunnel"] is None
    assert data["voisins"]["mise_a_jour"] is None
    assert not any(c["joignable"] for c in data["cloudflare"]["exterieur"])
    supervision.forget()


def test_nightly_backup_keeps_only_the_last(server, admin):  # noqa: F811
    """Chaque nuit à 4 h 30 : une sauvegarde sans les secrets, qui remplace celle de la veille ; celles faites à la
    main restent. Manquée (serveur éteint), elle est due dès le retour."""
    from datetime import datetime, timedelta

    admin.post("/api/en-ligne/admin/sauvegardes", json={"parties": ["reglages"]})
    (manual,) = wait_done(admin)["sauvegardes"]
    assert sauvegarde.auto_due()  # aucune automatique encore
    sauvegarde.start_auto()
    names = [b["nom"] for b in wait_done(admin)["sauvegardes"]]
    (first,) = [n for n in names if n.endswith("-auto.zip")]
    assert manual["nom"] in names and len(names) == 2
    data = next(b for b in sauvegarde.listing() if b["nom"] == first)
    assert set(data["parties"]) == {"relais", "reglages", "espaces"} and data["origine"] == "auto"
    # faite : plus rien à faire avant le prochain 4 h 30
    now = store.local_now()
    slot = now.replace(hour=4, minute=30, second=0, microsecond=0)
    slot = slot if now < slot else slot + timedelta(days=1)
    assert not sauvegarde.auto_due(now) and not sauvegarde.auto_due(slot - timedelta(minutes=1))
    assert sauvegarde.auto_due(slot) and sauvegarde.auto_due(slot + timedelta(hours=5))
    assert isinstance(now, datetime)
    # la même, téléchargée puis renvoyée, n'est plus « celle de la nuit »
    sent = sauvegarde.receive([sauvegarde.path_of(first).read_bytes()], first)
    sauvegarde.start_auto()
    names = [b["nom"] for b in wait_done(admin)["sauvegardes"]]
    autos = [n for n in names if sauvegarde.AUTO_NAME.search(n)]
    assert len(autos) == 1 and autos != [first] and manual["nom"] in names and sent in names


def test_nightly_backup_without_room_keeps_the_previous(server, admin, monkeypatch):  # noqa: F811
    sauvegarde.start_auto()
    wait_done(admin)
    monkeypatch.setattr(sauvegarde, "estimate", lambda parts: 10 ** 18)
    with pytest.raises(sauvegarde.BackupError, match="Pas assez de place"):
        sauvegarde.start_auto()
    assert len(sauvegarde.listing()) == 1
