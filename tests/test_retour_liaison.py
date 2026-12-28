"""Relier sa montre : on part chez Garmin ou COROS, et on se retrouve à l'endroit de Foulée que l'on avait quitté.

Avant, COROS s'ouvrait dans un second onglet, et son bouton « Revenir dans Foulée » menait toujours à Réglages → Connexions : parti de
la mise en route, on ne retrouvait plus son étape, avec deux Foulée ouverts."""

import re
import shutil
from urllib.parse import parse_qs, urlsplit

import pytest
from test_enligne import account_id, browser, login, server  # noqa: F401
from test_js_pieges import JS, _module
from test_relais_coros import group  # noqa: F401
from test_relais_garmin import SECRET, FakeGarmin

from foulee.relais import coros, garmin, hotes, store

STEP = "#/mise-en-route"


def coros_answer(group, where, *, error=None):  # noqa: F811
    """Lucas part relier sa COROS depuis ``where`` ; ce que Foulée répond quand COROS le renvoie."""
    url = group.lucas.post("/api/en-ligne/coros/relier", json={} if where is None else {"retour": where}).json()["adresse"]
    if error:
        return group.lucas.get("/coros/retour", params={"state": parse_qs(urlsplit(url).query)["state"][0], "error": error})
    state, code = group.coros.accept(url)
    return group.lucas.get("/coros/retour", params={"state": state, "code": code})


@pytest.mark.parametrize(("where", "back"), [
    (STEP, "/#/mise-en-route?relie=coros"),
    ("#/mise-en-route?seule=montre", "/#/mise-en-route?seule=montre&relie=coros"),
    ("#/reglages?section=coros", "/#/reglages?section=coros&relie=coros")])
def test_coros_brings_back_to_the_page_he_left(group, where, back):  # noqa: F811
    res = coros_answer(group, where)
    assert res.status_code == 303 and res.headers["location"] == back
    with store.session() as conn:
        assert coros.usable(coros.link_row(conn, group.id))


def test_after_a_refusal_the_way_back_is_the_same(group):  # noqa: F811
    page = coros_answer(group, STEP, error="access_denied")
    assert page.status_code == 400 and "non relié" in page.text and f'href="/{STEP}"' in page.text
    assert "section=coros" not in page.text


def test_only_a_page_of_foulee_can_be_a_way_back(group):  # noqa: F811
    """L'endroit vient du navigateur : une autre adresse, ou du code glissé dedans, et on revient à l'accueil. C'est le seul onglet de
    Foulée : lui dire de le fermer serait le laisser dehors."""
    for bad in ("https://ailleurs.exemple/", "//ailleurs.exemple", "/deconnexion", '#/x"><script>alert(1)</script>', "#/mise-en-route?a=b\r\nX: y",
                "#/" + "a" * 400, "#//ailleurs.exemple", 12, "", ["#/coach"]):
        assert hotes.place(bad) == "#/", bad
        res = coros_answer(group, bad)
        assert res.status_code == 303 and res.headers["location"] == "/#/?relie=coros"
    # aucun endroit donné : une séance l'attendait dans l'autre onglet, il y retourne
    page = coros_answer(group, None)
    assert hotes.place(None) is None and page.status_code == 200 and "Compte COROS relié" in page.text and "fermer cette page" in page.text
    for good in (STEP, "#/", "#/coach", "#/vue/accueil", "#/mise-en-route?seule=montre", "#/reglages?section=coros"):
        assert hotes.place(good) == good


def test_a_link_gone_stale_still_leads_home(group):  # noqa: F811
    """Vingt minutes chez COROS à chercher son mot de passe : plus d'autre onglet où revenir, il faut un bouton ici."""
    url = group.lucas.post("/api/en-ligne/coros/relier", json={"retour": STEP}).json()["adresse"]
    state, code = group.coros.accept(url)
    with store.session() as conn:
        conn.execute("UPDATE coros_attentes SET cree_le = '2026-01-01 10:00:00'")
    page = group.lucas.get("/coros/retour", params={"state": state, "code": code})
    assert page.status_code == 400 and "Lien expiré" in page.text and 'href="/"' in page.text
    lost = browser(group.app, "app.foulee.test").get("/coros/retour", params={"state": state, "code": code})
    assert lost.status_code == 400 and 'href="/"' not in lost.text                    # personne n'est connecté ici


def garmin_answer(server, monkeypatch, where, *, error=None):  # noqa: F811
    fake = FakeGarmin()
    garmin.save_app("11111111-2222-3333-4444-555555555555", SECRET, "relais.foulee.test")
    monkeypatch.setattr(garmin, "transport", fake)
    url = login(server, "simon").post("/api/en-ligne/garmin/relier", json={} if where is None else {"retour": where}).json()["adresse"]
    asked = parse_qs(urlsplit(url).query)
    fake.codes["code-1"] = asked["code_challenge"][0]
    params = {"state": asked["state"][0], **({"error": error} if error else {"code": "code-1"})}
    return browser(server, "relais.foulee.test").get("/garmin/retour", params=params)


def test_garmin_brings_back_too(server, monkeypatch):  # noqa: F811
    """Garmin revient sur le relais : de là, on repart vers Foulée en ligne, à la même étape."""
    res = garmin_answer(server, monkeypatch, STEP)
    assert res.status_code == 303 and res.headers["location"] == "https://app.foulee.test/#/mise-en-route?relie=garmin"
    with store.session() as conn:
        assert garmin.link_row(conn, account_id("simon")) is not None


def test_garmin_refused_or_asked_from_elsewhere(server, monkeypatch):  # noqa: F811
    page = garmin_answer(server, monkeypatch, STEP, error="access_denied")
    assert page.status_code == 400 and 'href="https://app.foulee.test/#/mise-en-route"' in page.text
    # sans endroit donné (une séance envoyée depuis « Mon coach », la version installée) : la page d'avant, à fermer
    page = garmin_answer(server, monkeypatch, None)
    assert page.status_code == 200 and "Garmin relié</h1>" in page.text and "fermer cette page" in page.text and "app.foulee.test" not in page.text
    # son petit logo est écrit dans la page, qui n'a le droit de rien charger d'autre
    assert 'src="data:image/png;base64,' in page.text and page.headers["content-security-policy"].endswith("img-src data:")


def test_linking_does_not_open_a_second_foulee():
    """Un second onglet, et la liaison finissait dans celui qu'on n'avait pas commencé."""
    for name in ("montre-coros.js", "en-ligne.js"):
        source = (JS / name).read_text(encoding="utf-8")
        assert not re.search(r"window\.open\(", source), name
        assert "goLink(" in source, name


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js absent")
def test_the_good_news_is_said_once(tmp_path):
    """« ?relie=coros » : Foulée dit que c'est fait, et l'enlève de l'adresse. Recharger la page ne le redit pas."""
    assert _module(tmp_path, """
const { linkedHere } = await import("./js/relier.js");
for (const hash of ["#/mise-en-route?relie=coros", "#/mise-en-route?seule=montre&relie=garmin", "#/reglages?section=coros", "#/x?relie=ailleurs", "", "#/?relie=coros"]) {
  const found = linkedHere(hash);
  console.log(found ? `${found.marque} ${found.reste}` : "rien");
}
""").splitlines() == ["coros #/mise-en-route", "garmin #/mise-en-route?seule=montre", "rien", "rien", "rien", "coros #/"]
