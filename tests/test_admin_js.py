"""La page « Serveur » de l'administration : ce qu'elle dit des mesures (foulee/static/js/admin-etat.js), sans navigateur."""
import re
import shutil

import pytest
from test_js_pieges import JS, _module

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="Node.js absent")

# Un serveur qui va bien, le 26 décembre à 0 h 33 (mesures inventées)
HEALTHY = """
const { bytes, rate, duration, moment, checks, verdict, worst, merge, windowOf, peak, ceiling, trace, hours, nearest } = await import("./js/admin-etat.js");
const now = new Date("2026-12-26T00:33:00");
const good = () => ({ version: "1.2.3",
  machine: { charge: [0.07, 0.15, 0.1], coeurs: 1, memoire: { utilisee: 800, total: 6200 }, disques: [{ utilise: 7, libre: 40 }], processus: { depuis_s: 140 } },
  cloudflare: { service: "active", tunnel: { pret: true, connexions: 4 }, exterieur: [["relais", 44], ["app", 60], ["www", 42]].map(([n, ms]) => ({ adresse: `${n}.exemple.fr`, joignable: true, delai_ms: ms })) },
  voisins: { relais: "active", parcours: true, courriel: true, garmin_dernier_envoi: { le: "2026-12-26 00:21:00", types: ["dailies", "epochs"] },
    mise_a_jour: { statut: "termine", horodatage: new Date("2026-12-26T00:30:12").getTime() / 1000, message: "C'est fait.", precedente: "1.2.2" }, drive: { pret: true, dernier: "2026-12-25 14:18:00", nuits_ratees: 0 } } });
const nightly = { statut: "termine", horodatage: new Date("2026-12-25T04:46:00").getTime() / 1000, message: "Foulée est à jour (version 1.2.3)." };
const say = (d) => { const list = checks(d, now), v = verdict(list); console.log(`${v.level} | ${v.title} | ${v.text}`); return list; };
"""


def test_a_healthy_server_in_one_sentence(tmp_path):
    out = _module(tmp_path, HEALTHY + """
for (const c of say(good())) console.log(`${c.level} ${c.name} : ${c.text}${c.go ? ` → ${c.go}` : ""}`);
const quiet = good(); quiet.voisins.mise_a_jour = nightly;      // la nuit, rien de neuf à installer
console.log(checks(quiet, now).find((c) => c.id === "maj").text);
""").splitlines()
    assert out == [
        "ok | Tout fonctionne | ",
        "ok Relais Foulée : en marche depuis 2 min",
        "ok Cloudflare : les 3 adresses répondent",
        "ok Machine : de la marge partout",
        "ok Données Garmin : reçues cette nuit à 0 h 21",
        "ok Copie sur Google Drive : partie hier à 14 h 18 → sauvegardes",
        "ok Mise à jour : 1.2.3, installée cette nuit à 0 h 30 → beta",
        "ok Moteur des parcours : il répond → commandes",
        "ok E-mails : service d'envoi relié → commandes",
        "1.2.3, vérifiée hier à 4 h 46",
    ]


def test_what_is_broken_comes_first(tmp_path):
    """Une panne se voit sans chercher : le titre la nomme, et ce qui est seulement à surveiller vient après."""
    out = _module(tmp_path, HEALTHY + """
const only = (change) => { const d = good(); change(d); const list = say(d); console.log(list.filter((c) => c.level !== "ok").map((c) => `${c.level} ${c.text}`).join(" ; ")); };
only((d) => { d.cloudflare.exterieur[1] = { adresse: "app.exemple.fr", joignable: false, erreur: "refusé" }; });
only((d) => { d.cloudflare.service = "failed"; d.voisins.relais = "failed"; });
only((d) => { d.voisins.drive.nuits_ratees = 1; });
only((d) => { d.voisins.drive.nuits_ratees = 3; d.machine.disques.push({ chemin: "/donnees", utilise: 90, libre: 10 }); d.machine.charge = [4, 2, 1]; });
only((d) => { d.voisins.mise_a_jour = { statut: "erreur", horodatage: new Date("2026-12-25T04:46:00").getTime() / 1000, message: "Échec." }; });
only((d) => { d.voisins.parcours = false; });
// une nuit sans montre n'est pas une panne ; deux jours, si
only((d) => { d.voisins.garmin_dernier_envoi.le = "2026-12-25 13:00:00"; });
only((d) => { d.voisins.garmin_dernier_envoi.le = "2026-12-25 09:00:00"; });
only((d) => { d.voisins.garmin_dernier_envoi.le = "2026-12-22 09:00:00"; });
""").splitlines()
    assert out == [
        "bad | Un problème à régler | Cloudflare", "bad app.exemple.fr ne répond pas",
        "bad | 2 problèmes à régler | Relais Foulée, Cloudflare", "bad arrêté (failed) ; bad le tunnel est arrêté",
        "warn | Une chose à surveiller | Copie sur Google Drive", "warn la dernière est partie hier à 14 h 18",
        "bad | Un problème à régler | Copie sur Google Drive. À surveiller aussi : Machine",
        "warn disque /donnees plein à 90 %, processeur débordé ; bad la dernière est partie hier à 14 h 18",
        "bad | Un problème à régler | Mise à jour", "bad elle a échoué hier à 4 h 46",
        "bad | Un problème à régler | Moteur des parcours", "bad il ne répond plus",
        "ok | Tout fonctionne | ", "",
        "warn | Une chose à surveiller | Données Garmin", "warn plus rien depuis hier à 9 h 00",
        "bad | Un problème à régler | Données Garmin", "bad plus rien depuis le 22 décembre à 9 h 00",
    ]


def test_a_new_server_has_nothing_to_blame(tmp_path):
    """Rien de relié ni de mesuré (serveur tout neuf, ou ailleurs que sur la VM) : pas d'information n'est pas une panne."""
    out = _module(tmp_path, HEALTHY + """
const list = say({ version: "1.2.3", machine: { charge: null, coeurs: 1, memoire: { total: null }, disques: [], processus: {} }, cloudflare: { service: null, tunnel: null, exterieur: [] },
  voisins: { relais: null, parcours: null, courriel: false, garmin_dernier_envoi: null, mise_a_jour: null, drive: { pret: false, dernier: null, nuits_ratees: 0 } } });
console.log([...new Set(list.map((c) => c.level))].join(), "|", list.map((c) => c.text).join(" ; "));
console.log(worst("ok", "unknown"), worst("ok", "warn", "bad"), worst("unknown"));
""").splitlines()
    assert out == [
        "unknown | Pas encore de mesure | ",
        "unknown | état inconnu ; pas encore vérifié ; pas de mesure ici ; aucune pour l'instant ; pas encore en place ; version 1.2.3 ; pas installé ; pas de service d'envoi",
        "ok bad unknown"]


def test_who_is_using_foulee_right_now(tmp_path):
    """Avant de mettre à jour, l'administrateur voit s'il y a du monde ; une mise à jour remise au lendemain n'est pas une panne."""
    out = _module(tmp_path, HEALTHY + """
const { whoLines } = await import("./js/admin-etat.js");
console.log([undefined, [], [{ nom: "Camille Roux", depuis_s: 4 }, { nom: "Alex Moreau", depuis_s: 200 }]].map((l) => whoLines(l).join(" / ")).join(" | "));
const d = good(); d.voisins.mise_a_jour = { statut: "reportee", horodatage: new Date("2026-12-26T04:57:00").getTime() / 1000, message: "Quelqu'un se servait encore de Foulée." };
console.log(say(d).filter((c) => c.id === "maj").map((c) => `${c.level} ${c.text} (${c.more})`).join());
""").splitlines()
    assert out == [
        "personne d'autre que toi | personne d'autre que toi | Camille Roux, à l'instant / Alex Moreau, il y a 3 min",
        "ok | Tout fonctionne | ",
        "ok 1.2.3, reportée à la nuit prochaine (Quelqu'un se servait encore de Foulée.)"]


def test_sizes_and_durations_read_in_french(tmp_path):
    """« 40.2 Go », « 831.0 Mo » : des points à la place des virgules, et des zéros qui ne disent rien."""
    out = _module(tmp_path, HEALTHY + """
console.log([881, 9240, 11e6, 831e6, 6.2e9, 40.2e9, 999600, 0, null].map(bytes).join(" · ").replace(/\\u00a0|\\u202f/g, " "), "|", rate(946));
console.log([42 * 86400, 90000, 11100, 7200, 140, 20, null].map(duration).join(" · "));
console.log(moment("2026-12-26 07:05:00", new Date("2026-12-26T09:00:00")), "|", moment(new Date("2026-12-20T04:31:00").getTime() / 1000, now));
""").splitlines()
    assert out == ["881 o · 9,2 ko · 11 Mo · 831 Mo · 6,2 Go · 40,2 Go · 1 Mo · 0 o · — | 946 o/s",
                   "42 jours · 1 jour et 1 h · 3 h 05 · 2 h · 2 min · moins d'une minute · —",
                   "aujourd'hui à 7 h 05 | le 20 décembre à 4 h 31"]


def test_the_curve_of_the_day_leaves_holes(tmp_path):
    out = _module(tmp_path, HEALTHY + """
const day = new Date("2026-12-26T12:00:00").getTime() / 1000, step = 300;
const kept = [[day - 3000, 10], [day - 2700, 20], [day - 2400, null], [day - 2100, 30], [day - 1800, 30], [day - 300, 50], [day, 50]];
const t = trace(kept, 1, { from: day - 3000, to: day, top: 100 });
console.log(t.line); console.log(t.area.split("Z").length - 1, t.area.startsWith("M0.00,100L"));
console.log(peak(kept, 1).join() === [day - 300, 50].join(), peak([[1, null]], 1), [0, 3, 940, 12000].map(ceiling).join());
// la page vient de s'ouvrir : deux minutes au moins, 24 heures au plus
console.log(windowOf([], day).map((x) => x - day).join(), windowOf([[day - 7200]], day).map((x) => x - day).join(), windowOf([[day - 999999]], day).map((x) => x - day).join());
console.log(hours(day - 86400, day).map((h) => h.text).join(), "|", hours(day - 7200, day).map((h) => h.text).join(), "|", hours(day - 600, day).length);
console.log(merge([[1], [5]], [[3]]).join(), nearest([[100, 1], [400, 2]], 380).join(), nearest([[100, 1]], 9999));
""").splitlines()
    assert out[0] == "M0.00,90.00L10.00,80.00M30.00,70.00L40.00,70.00M90.00,50.00L100.00,50.00"
    assert out[1:] == ["3 true", "true null 1000,5,1000,20000", "-120,0 -7200,0 -86400,0", "18 h,0 h,6 h | 11 h | 0", "1,3,5 400,2 null"]


def test_every_box_of_the_page_gets_its_value():
    """Les tuiles se dessinent une fois, puis chaque lecture remplit leurs cases (« put ») : une case oubliée resterait à « — »."""
    source = (JS / "admin-serveur.js").read_text(encoding="utf-8")
    cases = set(re.findall(r'\brow\("[^"]+", "([\w-]+)"', source)) | set(re.findall(r'\bkey\("s\d", "[^"]+", "([\w-]+)"\)', source))
    cases |= set(re.findall(r'\bfigure\("([\w-]+)"\)', source)) | set(re.findall(r'data-v="([\w-]+)"', source))
    filled = set(re.findall(r'\bput\("([\w-]+)"', source))
    assert len(cases) > 25 and not cases - filled, cases - filled
