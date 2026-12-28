"""Les mots de la montre dans l'interface. Une Garmin se synchronise, une COROS reçoit ses séances par son appli : dire l'un pour
l'autre enverrait un membre chercher sa séance au mauvais endroit."""

import re
import shutil

import pytest
from test_js_pieges import JS, _module

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="Node.js absent")


def test_each_brand_has_its_own_words(tmp_path):
    """« marque » n'est dit par le serveur que pour une COROS : tout le reste est une Garmin, comme avant."""
    assert _module(tmp_path, """
const { brandOf, myBrand, corosOpen } = await import("./js/marques.js");
const garmin = brandOf(), coros = brandOf("coros");
console.log(brandOf(null).nom, brandOf({ relie: true }).nom, brandOf({ marque: "coros" }).nom, brandOf("garmin").nom, brandOf("agenda").nom);
console.log(myBrand({}).nom, myBrand({ en_ligne: { montre: null } }).nom, myBrand({ en_ligne: { montre: "coros" } }).nom);
console.log(Object.keys(garmin).sort().join() === Object.keys(coros).sort().join(), Object.values(coros).some((text) => /garmin|synchronise/i.test(text)));
console.log(corosOpen({}), corosOpen({ en_ligne: { fonctions: { coros: false } } }), corosOpen({ en_ligne: { fonctions: { coros: true } } }));
""").splitlines() == ["Garmin Garmin COROS Garmin Garmin", "Garmin Garmin COROS", "true false", "false false true"]


def test_the_session_of_the_day_and_the_coach_name_the_right_watch(tmp_path):
    assert _module(tmp_path, """
const { plannedCard, whence } = await import("./js/tiles-jour.js");
const { brandOf } = await import("./js/marques.js");
const { forDay, watchLine } = await import("./js/coach-ui.js");
const F = await import("./js/format.js");
const card = (p, watch) => plannedCard({ type: "seance", statut: "aujourdhui", titre: "Footing", sport: "course", ...p }, 15, "2026-12-27", watch).replace(/<[^>]+>/g, " ");
console.log(whence({ origine: "coros" }), "/", /quand tu ouvres l'appli COROS/.test(card({ origine: "coros", sur_montre: true })), /à la synchro/.test(card({ origine: "garmin", sur_montre: true })));
// une COROS ne lit pas un fichier copié par câble : pas de bouton qui ne mène à rien
console.log(card({ origine: "coach", coach_id: 4 }, brandOf("coros")).includes(".fit"), card({ origine: "coach", coach_id: 4 }, brandOf("garmin")).includes(".fit"));
console.log(forDay(F.isoDate(new Date())), "/", forDay(F.isoDate(F.addDays(new Date(), 1))), "/", forDay("2099-01-01"));
const line = (montre) => watchLine({ disponible: true, relie: true, coach_peut_envoyer: true, ...montre }, "Léna Durand").replace(/<[^>]+>/g, "").trim();
console.log(line({}));
console.log(/^Montre COROS reliée : .* calendrier COROS, avec ses allures\\. .*Annulée/.test(line({ marque: "coros" })), line({ marque: "coros", relie: false }).includes("COROS de Léna"), line({ marque: "coros", coach_peut_envoyer: false }).startsWith("Montre COROS"));
""").splitlines() == [
        "de ton calendrier COROS / true true", "false true", "pour aujourd'hui / pour demain / pour le jeudi 1er janvier",
        "Montre Garmin reliée : le bouton montre envoie la séance dans son calendrier Garmin, avec ses allures.",
        "true true true"]


def test_the_card_goes_when_the_club_takes_it_away(tmp_path):
    """Proposée à tous, sauf si l'administrateur la retire ; et une COROS reliée suffit pour synchroniser, sans que
    Foulée réclame une Garmin."""
    assert _module(tmp_path, """
const { connectionSections, serviceState } = await import("./js/settings-connexions.js");
const { canSync, onlineStrip } = await import("./js/en-ligne.js");
const boot = (en_ligne) => ({ machine: "en_ligne", connexions: [], en_ligne: { compte: { nom: "Sam", identifiant: "sam", role: "solo" }, garmin: { disponible: true }, a_completer: [{ id: "montre" }], ...en_ligne } });
const shown = (b) => connectionSections(b, (name) => b.en_ligne.fonctions?.[name] !== false).includes("Montre COROS");
console.log(shown(boot({})), shown(boot({ fonctions: { coros: false } })), shown(boot({ fonctions: { coros: true } })));
const linked = boot({ montre: "coros", coros: { relie: true }, fonctions: { coros: true }, a_completer: [] });
console.log(canSync(boot({})), canSync(linked), onlineStrip(linked, false) === "", /COROS arrivent/.test(onlineStrip(linked, true)), /Relie ta montre/.test(onlineStrip(boot({}), false)));
const refused = boot({ montre: "coros", coros: { relie: true, refus: "2026-12-28 10:00:00" }, a_completer: [] });
console.log(serviceState("coros", linked).tone, serviceState("coros", refused).tone, serviceState("coros", boot({})).action, /n'accepte plus/.test(onlineStrip(refused, false)));
""").splitlines() == ["true false true", "false true true true true", "ok warn Relier true"]


def test_the_setup_follows_his_watch(tmp_path):
    """« Quelle montre as-tu ? » décide de la suite : le calendrier de Garmin Connect n'a rien à dire à une COROS, et l'historique à
    reprendre est chez l'autre marque. Fermée à ce compte, la COROS ne se devine nulle part."""
    assert _module(tmp_path, """
const { stepsFor } = await import("./js/mise-en-route.js");
const { pastBrand, watchOf, brandCards } = await import("./js/quelle-montre.js");
const boot = (en_ligne = {}, role = "solo") => ({ coach: { role }, en_ligne: { fonctions: { coros: true }, garmin: {}, reponses: {}, ...en_ligne } });
const say = (...a) => console.log(stepsFor(...a).slice(1, -1).map((s) => s.id).join(" "));
say(boot(), null, true);
say(boot(), null);
say(boot(), "garmin");
say(boot(), "coros");
say(boot({ garmin: { relie: true } }), "coros");
say(boot({}, "coach"), "autre");
say(boot({ fonctions: {} }), "garmin");
say(boot({ fonctions: { coros: true, cle_garmin: false } }), "coros");
console.log(watchOf(boot()), watchOf(boot({ reponses: { montre: "coros" } })), watchOf(boot({ montre: "garmin", reponses: { montre: "coros" } })), pastBrand(boot(), "autre"));
console.log(["garmin", "coros", "autre"].map((x) => brandCards(boot(), { chosen: "coros" }).includes(`data-brand="${x}" aria-pressed="${x === "coros"}"`)).join(), brandCards(boot({ fonctions: {} })).includes("coros"));
""").splitlines() == [
        "coach montre historique coureur calendrier objectif", "coach montre coureur calendrier objectif",
        "coach montre historique coureur calendrier objectif", "coach montre historique coureur objectif",
        "coach montre historique coureur calendrier objectif", "montre coureur objectif", "coach montre coureur calendrier objectif",
        "coach montre coureur objectif", "null coros garmin null", "true,true,true false"]


def test_a_watch_of_the_past_is_said_as_such(tmp_path):
    assert _module(tmp_path, """
const { serviceState } = await import("./js/settings-connexions.js");
const { canSync, onlineStrip } = await import("./js/en-ligne.js");
const boot = (en_ligne) => ({ machine: "en_ligne", connexions: [], en_ligne: { compte: {}, fonctions: { coros: true }, garmin: { disponible: true }, a_completer: [], ...en_ligne } });
const past = (fini) => boot({ coros: { relie: true, historique: true, fini } });
console.log(serviceState("coros", past(false)).text, "/", serviceState("coros", past(true)).text, canSync(past(false)), canSync(past(true)));
const home = (...a_completer) => onlineStrip(boot({ a_completer }), true).replace(/<[^>]+>/g, " ").replace(/\\s+/g, " ");
console.log(["Relie ta montre COROS", "As-tu un historique Garmin ?"].map((t) => home({ id: "montre", marque: "coros" }, { id: "historique", marque: "garmin" }).includes(t)).join());
console.log(["Relie ta montre ", "Récupère tes anciennes séances Garmin"].map((t) => home({ id: "montre" }, { id: "historique" }).includes(t)).join(), home({ id: "montre" }).includes("Relie ta montre Garmin"));
""").splitlines() == ["Reliée pour tes anciennes séances : elles arrivent, les plus récentes d'abord. / Tes anciennes séances sont là. true false",
                      "true,true", "true,true false"]


def test_a_small_logo_once_per_paragraph(tmp_path):
    """Devant la première mention de chaque marque ; ni dans une adresse, ni dans un nom de dossier, ni deux fois au même endroit."""
    assert _module(tmp_path, """
const { cuts } = await import("./js/logos-marques.js");
const say = (text, ...shown) => console.log(JSON.stringify(cuts(text, (name) => shown.includes(name))));
say("Ta Garmin et ta COROS : garde ta Garmin reliée.");
say("Ta Garmin et ta COROS.", "Garmin");
say("connect.garmin.com, le dossier GARMIN\\\\NewFiles, un garminophile, Garmins");
say("« Garmin » ?");
""").splitlines() == ['[[3,"Garmin"],[16,"COROS"]]', '[[16,"COROS"]]', "[]", '[[2,"Garmin"]]']


def test_no_logo_in_what_someone_wrote(tmp_path):
    """Un compte nommé « William (COROS) » portait un logo au milieu de son nom. Un nom, un titre, un message : tels qu'on les a écrits ;
    le nom d'une source ou d'un calendrier vient de Foulée, il garde le sien."""
    assert _module(tmp_path, """
const { cuts, listen, written } = await import("./js/logos-marques.js");
const say = (text) => console.log(cuts(text).map(([, name]) => name).join() || "rien");
listen({ compte: { nom: "Sam (COROS)" }, sources: [{ nom: "COROS" }], calendrier: { nom: "Calendrier COROS" },
  fil: [{ texte: "Salut !\\nMa Garmin est morte" }], label: "Récupération (COROS)" });
say("Bonjour Sam\u00a0(COROS)");
say("Ma Garmin est morte");
say("COROS");
say("Calendrier COROS");
say("Récupération (COROS)");
say("Sam (COROS) : relie ta COROS");                  // dans la même phrase, celui de Foulée garde le sien
written("Test COROS du soir");
say("Test COROS du soir");
""").splitlines() == ["rien", "rien", "COROS", "COROS", "COROS", "COROS", "rien"]


def test_the_logos_are_where_the_styles_look_for_them():
    """Un seul style et une image par marque, la petite et la grande ; chargés par Foulée et par la page d'administration."""
    static = JS.parent
    style = (static / "css" / "marques.css").read_text(encoding="utf-8")
    found = re.findall(r'url\("\.\./(img/marques/[\w-]+\.png)"\)', style)
    assert sorted(found) == ["img/marques/coros-petit.png", "img/marques/garmin-petit.png"]
    for name in (*found, "img/marques/garmin.webp", "img/marques/coros.webp"):
        assert 500 < (static / name).stat().st_size < 20_000, name
    assert "/static/css/marques.css" in (static / "index.html").read_text(encoding="utf-8")
    assert "/static/css/marques.css" in (static.parent / "enligne_admin.py").read_text(encoding="utf-8")
    assert "markBrands(node)" in (JS / "typographie.js").read_text(encoding="utf-8")
