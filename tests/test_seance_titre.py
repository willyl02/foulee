"""Le nom d'une séance qui s'écrit pendant qu'on la compose (foulee/static/js/seance-titre.js) : classique ou technique."""
import json
import shutil

import pytest
from test_js_pieges import _module

from foulee import esquisse, plan_course

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="Node.js absent")

E = {"genre": "echauffement", "nom": "Échauffement", "duree_min": 20, "pct_vma": 65}
G = {"genre": "echauffement", "nom": "Gammes", "duree_min": 5}
LD = {"genre": "echauffement", "nom": "Lignes droites", "repetitions": 3, "duree_min": 0.33, "pct_vma": 90, "recup_min": 1}
C = {"genre": "calme", "nom": "Retour au calme", "duree_min": 10, "pct_vma": 60}
R3 = {"genre": "transition", "nom": "Récup entre les séries", "duree_min": 3}
LAP = {"genre": "transition", "nom": "Transition", "libre": True}


def corps(nom="", reps=1, **more):
    return {"genre": "corps", "nom": nom, "repetitions": reps, **more}


def ladder(steps, pct_vma, **unit):
    """Des efforts qui montent et redescendent, la moitié du temps en récup : chacun est un bloc."""
    (key, one), = unit.items()
    out = []
    for i, n in enumerate(steps):
        out += [corps(f"{n}", **{key: n * one}, pct_vma=pct_vma), {"genre": "libre", "nom": "Récup", "duree_min": 1.5}][:1 if i == len(steps) - 1 else 2]
    return out


COURTE = corps("30/30", 8, duree_min=0.5, pct_vma=100, recup_min=0.5)

# (les blocs, le nom classique, le nom technique)
CASES = [
    ([corps("Footing", duree_min=45, pct_vma=65)], "Footing 45 min", "45' EF"),
    ([corps("Footing", duree_min=30, pct_vma=60)], "Footing de récupération 30 min", "30' récup"),
    ([corps("Footing", duree_min=45, pct_vma=65), {**LD, "genre": "corps", "repetitions": 6}],
     "Footing 45 min + 6 lignes droites", "45' EF + 6 LD"),
    ([corps("Footing", duree_min=30, pct_vma=65), {**G, "genre": "corps"}, corps("Footing", duree_min=10, pct_vma=65)],
     "Footing 40 min + gammes", "30' EF + gammes + 10' EF"),
    ([corps("Endurance", duree_min=90, pct_vma=65)], "Sortie longue 1 h 30", "SL 1h30 EF"),
    ([corps("Tiers facile", duree_min=15, pct_vma=62), corps("Tiers du milieu", duree_min=15, pct_vma=68), corps("Dernier tiers", duree_min=15, pct_vma=75)],
     "Footing 45 min", "30' EF + 15' EA"),
    ([corps("Endurance", duree_min=70, pct_vma=65), corps("Allure semi", duree_min=20, pct_vma=82), C],
     "Sortie longue 1 h 40 avec 20 min allure semi", "SL 1h10 EF + 20' allure semi / 10'"),
    ([E, corps("Seuil", 3, duree_min=10, pct_vma=88, recup_min=2), C], "Seuil 3 × 10 min", "20' / 3 × 10' seuil r2' / 10'"),
    ([E, G, LD, corps("400 m", 10, distance_m=400, pct_vma=100, recup_min=1.5), C],
     "VMA courte 10 × 400 m", "20' + gammes + 3 LD / 10 × 400 (100 %) r1'30 / 10'"),
    ([E, G, LD, corps("1000 m", 5, distance_m=1000, pct_vma=92, recup_min=2), C],
     "VMA longue 5 × 1000 m", "20' + gammes + 3 LD / 5 × 1000 (92 %) r2' / 10'"),
    ([E, COURTE, C], "VMA courte 8 × 30/30", "20' / 8 × 30/30 (100 %) / 10'"),
    ([E, COURTE, R3, COURTE, C], "VMA courte 2 × (8 × 30/30)", "20' / 2 × (8 × 30/30) 100 % R3' / 10'"),
    ([E, corps("200 m", 10, distance_m=200, pct_vma=105, recup_min=1), R3, corps("200 m", 10, distance_m=200, pct_vma=105, recup_min=1), C],
     "VMA courte 2 × (10 × 200 m)", "20' / 2 × (10 × 200 r1') 105 % R3' / 10'"),
    ([E, corps("Seuil", 4, duree_min=10, pct_vma=88, recup_min=2), R3, corps("Seuil", 4, duree_min=10, pct_vma=88, recup_min=2), R3, COURTE, C],
     "Seuil 2 × (4 × 10 min) + 8 × 30/30", "20' / 2 × (4 × 10' seuil r2') R3' + 8 × 30/30 (100 %) / 10'"),
    ([E, corps("Seuil", duree_min=15, pct_vma=85), R3, corps("Seuil", duree_min=10, pct_vma=88), C], "Seuil 15 min + 10 min", "20' / 15' seuil + R3' + 10' seuil / 10'"),
    ([E, corps("30/15", 12, duree_min=0.5, pct_vma=100, recup_min=0.25), C], "VMA courte 12 × 30/15", "20' / 12 × 30/15 (100 %) / 10'"),
    ([E, corps("1 min", 10, duree_min=1, pct_vma=100, recup_min=1), C], "VMA courte 10 × 1 min", "20' / 10 × 1'/1' (100 %) / 10'"),
    ([E, corps("4 min", 4, duree_min=4, pct_vma=93, recup_min=3), C], "VMA longue 4 × 4 min", "20' / 4 × 4' (93 %) r3' / 10'"),
    ([E, corps("Côtes", 10, duree_min=0.75, recup_min=1.5, recup_texte="descente en trottinant"), C],
     "Côtes 10 × 45 s", "20' / 10 × 45'' côte r descente / 10'"),
    ([E, corps("Fartlek", duree_min=25), C], "Fartlek 25 min", "20' / 25' fartlek / 10'"),
    ([E, corps("Allure 10 km", 3, distance_m=2000, pct_vma=90, recup_min=2), C], "Allure 10 km 3 × 2000 m", "20' / 3 × 2000 allure 10 km r2' / 10'"),
    ([E, corps("Tempo", duree_min=25, pct_vma=82), C], "Tempo 25 min", "20' / 25' tempo / 10'"),
    ([E, corps("Seuil", 2, duree_min=10, pct_vma=88, recup_min=2), COURTE, C], "Seuil 2 × 10 min + 8 × 30/30", "20' / 2 × 10' seuil r2' + 8 × 30/30 (100 %) / 10'"),
    ([E, corps("Effort", 6, duree_min=3, zone_fc=5, recup_libre=True), C], "6 × 3 min en zone 5", "20' / 6 × 3' Z5 r Lap / 10'"),
    # une transition ne se dit qu'entre deux efforts : rejoindre la piste ou se placer au départ n'est pas de l'entraînement
    ([E, LAP, G, LD, LAP, corps("400 m", 10, distance_m=400, pct_vma=100, recup_min=1.5), LAP, C],
     "VMA courte 10 × 400 m", "20' + gammes + 3 LD / 10 × 400 (100 %) r1'30 / 10'"),
    ([E, COURTE, LAP, COURTE, C], "VMA courte 2 × (8 × 30/30)", "20' / 2 × (8 × 30/30) 100 % R Lap / 10'"),
    ([corps("Footing", duree_min=45, pct_vma=65), LAP, {**LD, "genre": "corps", "repetitions": 6}],
     "Footing 45 min + 6 lignes droites", "45' EF + 6 LD"),
    ([E, LAP, *ladder([1, 2, 1], duree_min=1, pct_vma=95), LAP, C], "Pyramide 1-2-1 min", "20' / 1'-2'-1' (95 %) / 10'"),
    ([E, COURTE, {"genre": "libre", "nom": "Récup entre les séries", "duree_min": 3, "pct_vma": 55}, COURTE, C],      # gardée avant
     "VMA courte 2 × (8 × 30/30)", "20' / 2 × (8 × 30/30) 100 % R3' / 10'"),
    ([E, C], "", "20' / 10'"),                                          # pas encore de cœur : pas encore de nom
    ([corps("Footing vallonné", duree_min=50)], "Footing 50 min", "50' EF vallonné"),
    ([corps("Endurance vallonnée", duree_min=120)], "Sortie longue 2 h", "SL 2h00 EF vallonné"),
    # une pyramide : des efforts qui changent, chacun suivi de sa récup
    ([E, *ladder([1, 2, 3, 2, 1], duree_min=1, pct_vma=95), C], "Pyramide 1-2-3-2-1 min", "20' / 1'-2'-3'-2'-1' (95 %) / 10'"),
    ([E, *ladder([200, 400, 600, 400, 200], distance_m=1, pct_vma=95), C], "Pyramide 200-400-600-400-200 m", "20' / 200-400-600-400-200 (95 %) / 10'"),
    ([corps("Course", 8, duree_min=3, pct_vma=62, recup_min=1, recup_texte="marche")], "Course et marche 8 × 3 min", "8 × 3' EF r1' marche"),
    ([E, corps("Ligne à ligne", 10, libre=True, recup_libre=True), C], "10 × ligne à ligne", "20' / 10 × ligne à ligne r Lap / 10'"),
    ([E, corps("", pct_vma=90), C], "", "20' / 10'"),                    # un bloc encore vide ne dit rien
    ([], "", ""),
]


def _names(tmp_path, sessions):
    out = _module(tmp_path, f"""
const {{ classique, technique }} = await import("./js/seance-titre.js");
console.log(JSON.stringify({json.dumps(sessions)}.map((b) => [classique(b), technique(b)])));
""")
    return json.loads(out)


def test_the_name_follows_the_session(tmp_path):
    for (blocks, plain, tech), (got_plain, got_tech) in zip(CASES, _names(tmp_path, [c[0] for c in CASES]), strict=True):
        assert (got_plain, got_tech) == (plain, tech), blocks


def test_a_footing_is_only_said_of_running(tmp_path):
    """À vélo, « Footing 45 min » ou « VMA longue 5 × 3 min » seraient faux : le sport, et ce qu'on y fait."""
    five = corps("3 min", 5, duree_min=3, pct_vma=90, recup_min=2)
    sessions = [("velo", [corps("", duree_min=75, pct_vma=65)]), ("velo", [E, five, C]), ("velo", [E, five, R3, five, C]),
                ("natation", [corps("", 10, distance_m=100, recup_min=0.5)]), ("natation", [corps("", distance_m=1500)]),
                ("marche", [corps("", duree_min=45)]), ("souplesse", [E, C]), ("trail", [corps("", duree_min=45, pct_vma=65)])]
    out = _module(tmp_path, f"""
const {{ classique }} = await import("./js/seance-titre.js");
console.log(JSON.stringify({json.dumps(sessions)}.map(([sport, blocs]) => classique(blocs, sport))));
""")
    assert json.loads(out) == ["Vélo 1 h 15", "Vélo 5 × 3 min", "Vélo 2 × (5 × 3 min)", "Natation 10 × 100 m", "Natation 1,5 km",
                               "Marche 45 min", "", "Footing 45 min"]


def test_the_same_shorthand_as_the_coach_plans(tmp_path):
    """« 20' + gammes + 3 LD / 6 × 1000 (95 %) r2' / 10' » : une séance composée à la main s'écrit comme celle d'un plan."""
    p = {"vma_kmh": 15, "allure_pct": 90, "distance": "10k", "lieu": "route", "gammes": True}
    kinds = ("vma_courte", "vma_longue", "seuil", "tempo", "allure")
    made = [plan_course._quality(kind, p, 1) for kind in kinds]
    assert [t for _, t in _names(tmp_path, [m[1] for m in made])] == [m[3] for m in made]


def test_the_calendar_reads_the_technical_name(tmp_path):
    """Garmin Connect ne rend que le nom : relu dans le calendrier, il redonne la durée de la séance."""
    whole = [E, G, LD, corps("Seuil", 3, duree_min=10, pct_vma=88, recup_min=2), C]
    for blocks, minutes in (([corps("Footing", duree_min=45, pct_vma=65)], 45), ([corps("Endurance", duree_min=90, pct_vma=65)], 90)):
        (_, tech), = _names(tmp_path / str(minutes), [blocks]) if (tmp_path / str(minutes)).mkdir() is None else []
        assert esquisse.read(tech, "").minutes == minutes, tech
    (tmp_path / "x").mkdir()
    (_, tech), = _names(tmp_path / "x", [whole])
    assert [b.get("repetitions") for b in esquisse.read(tech, "").blocks if b.get("repetitions")] == [3], tech


def test_a_long_name_stays_within_the_limit(tmp_path):
    many = [E, G, LD, *[corps("", 10, distance_m=100 * k, pct_vma=100 - k, recup_min=1.5) for k in range(2, 12)], C]
    (plain, tech), = _names(tmp_path, [many])
    assert len(plain) <= 80 and len(tech) <= 80 and tech.startswith("20' + gammes + 3 LD / 10 × 200")
    assert tech.endswith("r1'30…") and plain.endswith("00 m…")          # coupé entre deux efforts


FIELD = """
const { naming } = await import("./js/seance-nom.js");
const B = (nom, more) => ({ genre: "corps", nom, repetitions: 1, ...more });
const ten = () => [B("Seuil", { repetitions: 3, duree_min: 10, pct_vma: 88, recup_min: 2 })];
// le champ du nom et ses deux boutons, réduits à ce que le module en lit
const element = (more = {}) => ({ on: {}, isConnected: true, dataset: {}, value: "", textContent: "", hidden: false, classList: { add() {}, remove() {}, toggle() {} },
  addEventListener(kind, act) { this.on[kind] = act; }, setAttribute() {}, ...more });
const field = element(), tech = element(), hint = element(), modes = ["classique", "technique"].map((noms) => element({ dataset: { noms } }));
const box = { querySelector: (s) => (s.includes("titre") ? field : s.includes("tech") ? tech : hint), querySelectorAll: () => modes };
let S, chosen = [];
globalThis.localStorage = { kept: {}, getItem(k) { return this.kept[k] ?? null; }, setItem(k, v) { this.kept[k] = v; } };
const open = (session, fresh = false) => { S = session; nom.adopt(fresh); nom.attach(box, () => nom.write()); };
const nom = naming(() => S, { onMode: (m) => chosen.push(m) });
const type = (text) => { field.value = text; field.on.input(); };
const see = () => console.log(`${S.titre} | ${field.value} | ${S.titres || "classique"}`);
const change = (n) => { S.blocs[0].repetitions = n; nom.write(); see(); };
"""


def test_the_name_field_follows_until_you_write_yours(tmp_path):
    """« Seuil 3 × 10 min » passé à quatre blocs gardait son nom ; un nom écrit à la main, lui, ne bouge pas."""
    assert _module(tmp_path, FIELD + """
open({ titre: "", blocs: ten() }); see(); change(4);
type("Séance du mardi"); change(5);
type(""); field.on.change(); see();                              // effacé : il suit de nouveau
open({ titre: "Seuil 3 × 10 min", blocs: ten() }); change(6);    // une séance toute faite, puis ajustée
open({ titre: "Sortie longue, fin à l'allure semi", blocs: ten() }); change(2);
""").splitlines() == [
        "Seuil 3 × 10 min | Seuil 3 × 10 min | classique", "Seuil 4 × 10 min | Seuil 4 × 10 min | classique",
        "Séance du mardi | Séance du mardi | classique", "Seuil 5 × 10 min | Seuil 5 × 10 min | classique",
        "Seuil 6 × 10 min | Seuil 6 × 10 min | classique",
        "Sortie longue, fin à l'allure semi | Sortie longue, fin à l'allure semi | classique"]


def test_the_name_follows_the_sport(tmp_path):
    assert _module(tmp_path, FIELD + """
open({ titre: "", sport: "course", blocs: ten() }); see();
S.sport = "velo"; nom.write(); see();
""").splitlines() == ["Seuil 3 × 10 min | Seuil 3 × 10 min | classique", "Vélo 3 × 10 min | Vélo 3 × 10 min | classique"]


def test_the_technical_name_and_back(tmp_path):
    assert _module(tmp_path, FIELD + """
open({ titre: "Séance du mardi", blocs: ten() });
modes[1].on.click(); see(); change(4);
modes[0].on.click(); see();                                      // le nom écrit à la main est revenu
open({ titre: "Seuil 3 × 10 min", blocs: ten() }, true); see();          // le dernier choix : le classique
modes[1].on.click();
open({ titre: "Seuil 3 × 10 min", blocs: ten() }, true); see();          // et maintenant le technique, pour la suivante
modes[0].on.click(); see();
open({ titre: "3 × 10' seuil r2'", blocs: ten() }); change(5);            // un modèle, une séance d'un plan : son nom se reconnaît
modes[0].on.click(); see();
console.log(chosen.join());
""").splitlines() == [
        "3 × 10' seuil r2' | 3 × 10' seuil r2' | technique", "4 × 10' seuil r2' | 4 × 10' seuil r2' | technique",
        "Séance du mardi | Séance du mardi | classique", "Seuil 3 × 10 min | Seuil 3 × 10 min | classique",
        "3 × 10' seuil r2' | 3 × 10' seuil r2' | technique",
        "Seuil 3 × 10 min | Seuil 3 × 10 min | classique", "5 × 10' seuil r2' | 5 × 10' seuil r2' | technique",
        "Seuil 5 × 10 min | Seuil 5 × 10 min | classique", "technique,classique,technique,classique,classique"]
