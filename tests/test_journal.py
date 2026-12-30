"""Le journal de la page d'administration : qui a fait quoi, sans contenu, sans secret, sept jours au plus."""

import json
import logging
import time

import pytest
from test_enligne import ADMIN, account_id, login
from test_enligne_admin import server  # noqa: F401 — la même installation

from foulee.relais import journal


def lines(app, **query):
    return login(app, ADMIN).get("/api/en-ligne/admin/journal", params=query).json()["lignes"]


def test_the_admin_sees_who_did_what(server):  # noqa: F811
    simon = login(server, "simon")
    assert simon.get("/api/en-ligne/admin/journal").status_code == 403
    assert simon.put("/api/profil", json={"nom": "Simon C."}).status_code == 200
    mine = [x for x in lines(server, genre="utilisateur") if x["qui"] == "Simon C."]
    assert mine and mine[0]["texte"].startswith("modifie son profil") and "Simon C." not in mine[0]["texte"]
    assert any("Connexion en ligne de simon" in x["texte"] for x in lines(server, genre="connexion"))
    # une action d'administration que le code raconte déjà n'est pas dite deux fois
    login(server, ADMIN).put("/api/en-ligne/admin/service", json={"codes_jours": 9})
    done = lines(server, genre="admin")
    assert len(done) == 1 and "Réglages du service" in done[0]["texte"] and done[0]["qui"] == "William"
    assert lines(server, q="introuvable") == [] and lines(server, niveau="alerte") == []
    page = login(server, ADMIN).get("/admin").text
    assert page.index('data-go="commandes"') < page.index('data-go="journal"') and "admin-journal.js" in page


def test_levels_names_and_nothing_secret(server):  # noqa: F811
    ident = account_id("simon")
    logging.getLogger("foulee.relais.garmin").warning("Compte %s refusé pour ana@exemple.fr : https://hote.fr/x?token=abc %s",
                                                      ident, "A" * 40)
    try:
        raise RuntimeError("panne")
    except RuntimeError:
        logging.getLogger("foulee.relais").exception("Copie ratée")
    broken, refused = lines(server, niveau="alerte")
    assert broken["niveau"] == "erreur" and broken["genre"] == "systeme" and "RuntimeError : panne" in broken["texte"]
    assert refused["genre"] == "service" and f"Compte {ident} (Simon C.)" in refused["texte"]
    raw = journal.path().read_text(encoding="utf-8")
    assert "ana@" not in raw and "token" not in raw and "AAAA" not in raw and "Simon C." not in raw
    if journal.os.name == "posix":
        assert journal.path().stat().st_mode & 0o077 == 0


def test_old_lines_go_away(server, monkeypatch):  # noqa: F811
    old = {"t": time.time() - journal.KEEP - 60, "genre": "systeme", "niveau": "info", "texte": "Très vieux", "compte": None}
    journal.path().write_text(json.dumps(old) + "\n{coupé\n", encoding="utf-8")
    assert not [x for x in lines(server) if x["texte"] == "Très vieux"]
    monkeypatch.setitem(journal._CLEANED, "at", 0.0)
    journal.note("systeme", "Récent")
    raw = journal.path().read_text(encoding="utf-8")
    assert "vieux" not in raw and "Récent" in raw


@pytest.mark.parametrize(("method", "where", "said"), [
    ("POST", "/api/atelier/seance/montre", "envoie une séance sur sa montre"),
    ("POST", "/api/atelier/apercu", None), ("DELETE", "/api/withings", "délie un service"),
    ("POST", "/api/coach/r/fils/3", "écrit un message"), ("POST", "/api/coach/r/plans/apercu", None),
    ("DELETE", "/api/parcours/mes/12", "supprime un parcours"), ("DELETE", "/api/calendrier/liens", "modifie son calendrier")])
def test_actions_in_plain_words(method, where, said):
    assert journal.action(method, where) == said
