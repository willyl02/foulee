"""Le catalogue d'exercices de l'Atelier (la base de Garmin en français), le matériel et les séances proposées."""

import pytest
from fastapi.testclient import TestClient

from foulee import renfo, renfo_catalogue as rc, renfo_seances, workout_fit
from foulee.web import create_app


def test_catalogue_is_the_garmin_base_in_french():
    cat = rc.catalogue()
    assert len(cat) > 500
    names = [e["nom"].lower() for e in cat]
    assert len(names) == len(set(names))  # un seul exercice par nom français
    # les conseillés de Foulée d'abord, reliés à leur exercice Garmin quand il existe
    assert all(e["conseille"] for e in cat[:sum(len(v) for v in renfo.EXERCISE_LIBRARY.values())])
    for key in rc.LIBRARY_KEYS.values():
        assert rc.garmin_key_ok(key), key
    assert all(e["muscles"] for e in cat if e["conseille"])
    assert not any(e["cle"] and e["cle"].split("/")[1].startswith("weighted_") for e in cat if not e["conseille"])
    # le matériel ne se perd pas dans la traduction
    assert rc.by_key("banded_exercises/plank")["nom"] == "Planche avec élastique"
    assert rc.fit_ids("squat/goblet_squat")[0] == "squat"


@pytest.mark.parametrize("key, needs", [
    ("push_up/push_up", []),
    ("squat/goblet_squat", [{"halteres", "kettlebell"}]),
    ("pull_up/lat_pulldown", [{"poulie"}]),
    ("pull_up/pull_up", [{"traction", "anneaux"}]),
    ("banded_exercises/row", [{"elastique", "mini_bande"}]),
    ("bench_press/dumbbell_bench_press", [{"halteres"}, {"banc"}]),
    ("hip_raise/hip_raise_with_feet_on_swiss_ball", [{"swiss_ball"}]),
    ("curl/barbell_biceps_curl", [{"barre"}]),
])
def test_gear_is_read_in_the_name(key, needs):
    category, name = key.split("/")
    assert rc.gear_needs(category, name) == needs


def test_gear_choice():
    goblet = rc.by_key("squat/goblet_squat")
    assert rc.fits(goblet, None)                     # pas précisé : tout
    assert not rc.fits(goblet, [])                   # poids du corps
    assert rc.fits(goblet, ["kettlebell"]) and rc.fits(goblet, ["salle"])
    assert renfo.has_gear("Hip thrust", ["box"]) and not renfo.has_gear("Hip thrust", [])
    assert renfo.clean_settings({"materiel": ["poulie", "swiss_ball", "elastique"]})["materiel"] == \
        ["elastique", "swiss_ball", "poulie"]  # dans l'ordre de la liste
    with pytest.raises(ValueError):
        renfo.clean_settings({"materiel": ["tapis-volant"]})


def test_body_map_colours_setting():
    assert renfo.clean_settings({"couleurs_carte": {"style": "chaleur"}})["couleurs_carte"] == {"style": "chaleur"}
    assert renfo.clean_settings({"couleurs_carte": {"style": "bleu"}})["couleurs_carte"] is None  # celui de Foulée
    perso = renfo.clean_settings({"couleurs_carte": {"style": "perso", "perso": ["#FFEEDD", "#112233"]}})
    assert perso["couleurs_carte"] == {"style": "perso", "perso": ["#ffeedd", "#112233"]}
    for wrong in ({"style": "arc-en-ciel"}, {"style": "perso", "perso": ["rouge", "#000000"]}, {"style": "perso"}):
        with pytest.raises(ValueError):
            renfo.clean_settings({"couleurs_carte": wrong})


def test_proposed_session_fits_my_gear_and_level():
    bodyweight = rc.suggest("coureur", 30, {"renfo": {"materiel": []}}, seed=1)
    assert abs(bodyweight["duree_min"] - 30) <= 4 and "30 min" in bodyweight["titre"]
    for e in bodyweight["exercices"]:
        assert rc.fits(rc.by_name(e["nom"]), []), e["nom"]
    # l'arrière d'abord, quand on est frais
    chains = [rc.by_name(e["nom"])["chaine"] for e in bodyweight["exercices"]]
    assert chains[0] == "arriere" and chains == sorted(chains, key=lambda c: c != "arriere")
    # avec du matériel, il sert ; une autre graine, une autre séance
    gear = {"renfo": {"materiel": ["halteres", "elastique", "banc"], "niveau": "confirme"}}
    loaded = rc.suggest("bas", 45, gear, seed=2)
    assert any(rc.by_name(e["nom"])["materiel"] for e in loaded["exercices"])
    assert all(e["series"] == 4 for e in loaded["exercices"])  # confirmé
    assert any(rc.suggest("bas", 45, gear, seed=s)["exercices"] != loaded["exercices"] for s in range(3, 8))
    # pour un muscle : tous les exercices le travaillent en principal
    hams = rc.suggest("coureur", 20, gear, seed=1, muscle="ischios")
    assert hams["exercices"] and all(rc.by_name(e["nom"])["muscles"]["ischios"] >= 1 for e in hams["exercices"])


@pytest.mark.parametrize("level", ["debutant", "intermediaire", "confirme"])
def test_proposed_session_lasts_what_was_asked(level):
    """« 15 min » en donnait 28 : l'échauffement et les étirements (10 min) s'ajoutaient à un nombre fixe d'exercices."""
    conf = {"renfo": {"niveau": level}}
    for minutes in rc.DURATIONS:
        for focus in rc.FOCUS:
            got = rc.suggest(focus, minutes, conf, seed=4)
            assert got["duree_min"] == rc.minutes_of(got) <= minutes + 5, (focus, minutes, got["duree_min"])
            assert rc.FEWEST <= len(got["exercices"]) <= rc.MOST
            if got["duree_min"] >= minutes - 5:
                assert got["titre"].endswith(f"· {minutes} min")
            else:  # le choix d'exercices ne suffit pas (débutant, une heure) : le nom ne promet pas une heure
                assert got["titre"].endswith(f"· {got['duree_min']} min") and "Plus courte" in got["consigne"]
            assert got["etirements"] is (minutes >= rc.SHORT)
            if minutes < rc.SHORT:  # l'essentiel : plus d'exercices, deux séries chacun
                assert {e["series"] for e in got["exercices"]} <= {2, 3} and "Pour tenir en" in got["consigne"]
    assert rc.suggest("coureur", 60, {"renfo": {"niveau": "confirme"}}, seed=1)["duree_min"] >= 55


def test_a_set_counts_both_sides_and_its_rest():
    assert rc.seconds_of({"reps": "15", "series": 3, "recup_s": 45}) == 3 * 40 + 2 * 45 + 30
    assert rc.seconds_of({"reps": "10 par jambe", "series": 3, "recup_s": 45}) == 3 * (80 + rc.SIDE_S) + 2 * 45 + 30
    assert rc.seconds_of({"reps": "30 s par côté", "series": 2, "recup_s": 30}) == 2 * (60 + rc.SIDE_S) + 30 + 30


def test_session_keeps_the_garmin_exercise_for_the_watch_and_the_map():
    session = {"titre": "Test", "exercices": [
        {"nom": "Squat goblet", "series": 3, "reps": "12", "recup_s": 45, "garmin": "squat/goblet_squat"},
        {"nom": "Truc inventé", "series": 2, "reps": "10", "recup_s": 30, "garmin": "squat/pas_un_exercice"}]}
    clean = renfo_seances.clean(session)
    assert clean["exercices"][0]["garmin"] == "squat/goblet_squat" and "garmin" not in clean["exercices"][1]
    steps = workout_fit.decode(workout_fit.build(renfo_seances.to_item(session), None))["workout_step_mesgs"]
    goblet = next(s for s in steps if s.get("wkt_step_name") == "Squat goblet")
    assert goblet["exercise_category"] == "squat" and goblet["duration_type"] == "reps" and goblet["duration_value"] == 12
    # les muscles viennent du catalogue (le squat goblet travaille les adducteurs en secondaire)
    bilan = renfo_seances.composed_balance(session)
    muscles = {m["cle"]: m["series"] for m in bilan["muscles"]}
    assert muscles["quadriceps"] == 3.4 and muscles["adducteurs"] == 1.7     # 3 séries de 12 : un peu plus que 3 de 10


def test_api_catalogue_and_proposal():
    client = TestClient(create_app())
    headers = {"X-Foulee": "1"}
    cat = client.get("/api/renfo/catalogue").json()
    assert len(cat["exercices"]) > 500 and cat["focus"] and cat["durees"] and cat["options"]["groupes_materiel"]
    assert all(e["possible"] for e in cat["exercices"])  # pas de matériel réglé : tout est possible
    client.put("/api/settings", headers=headers, json={"renfo": {"materiel": []}})
    cat = client.get("/api/renfo/catalogue").json()
    assert cat["materiel_reglage"] == [] and not all(e["possible"] for e in cat["exercices"])
    prop = client.post("/api/renfo/proposer", headers=headers, json={"focus": "gainage", "duree": 20, "graine": 4})
    assert prop.status_code == 200 and abs(prop.json()["duree_min"] - 20) <= 4
    assert client.post("/api/renfo/proposer", headers=headers, json={"duree": "beaucoup"}).status_code == 400


def test_tibial_flexion_is_suggested_and_drawn():
    """La flexion tibiale à l'élastique : un exercice conseillé, avec son dessin, que la montre sait afficher."""
    entry = rc.by_name("Flexion tibiale")
    assert entry["conseille"] and entry["famille"] == "releveurs" and entry["anim"] == "flexion_tibiale"
    assert entry["muscles"] == {"tibias": 1.0, "mollets": 0.5}           # l'avant du tibia surtout, le mollet un peu
    chair = rc.by_name("Chaise contre le mur avec poids")
    assert (chair["cle"], chair["anim"], chair["famille"]) == ("squat/weighted_wall_squat", "chaise_poids", "genou")
    assert rc.garmin_key_ok(entry["cle"]) and rc.by_key(entry["cle"]) is entry
    # un exercice sans sa clé Garmin (une séance toute faite) garde son dessin
    (drawn,) = rc.with_anim({"exercices": [{"nom": "Bird dog"}]})["exercices"]
    assert drawn["anim"] == "bird_dog" and drawn["muscles"]


def test_exercises_garmin_does_not_know_borrow_the_nearest():
    """Le mollet statique et le bond sur place n'existent pas chez Garmin : la montre affiche le plus proche, Foulée le bon."""
    static, loaded, hop = (rc.by_name(n) for n in ("Mollet statique sur un step", "Mollet statique sur un step avec poids", "Bond sur place"))
    assert (static["cle"], static["anim"]) == ("calf_raise/single_leg_standing_calf_raise", "mollet_statique")
    assert (loaded["cle"], loaded["anim"]) == ("calf_raise/single_leg_standing_dumbbell_calf_raise", "mollet_statique:haltere")
    assert (hop["cle"], hop["anim"]) == ("plyo/lateral_leap_and_hop", "bond_sur_place") and "sauts" in hop["eviter"]
    assert hop["reps"] == "10 par jambe" and hop["muscles"] == {"mollets": 1.0} and rc.by_key(hop["cle"])["nom"] == "Bonds latéraux"
    old = renfo_seances.to_item({"titre": "Avant", "exercices": [{"nom": hop["nom"], "garmin": "cardio/jump_rope_jog", "reps": "10 par jambe"}]})
    assert next(b for b in old["blocs"] if b["genre"] == "corps")["garmin"] == hop["cle"]       # gardée avec l'ancien rattachement
    # la clé partagée reste à l'élévation des mollets ; le nom dit lequel des deux c'est
    assert rc.by_key(static["cle"])["nom"] == "Élévations des mollets sur une jambe"
    assert rc.by_key(loaded["cle"])["nom"] == "Élévation des mollets debout sur une jambe avec haltères"
    assert rc.entry_of(static["cle"], static["nom"]) is static and rc.entry_of(static["cle"], "Autre")["anim"] == "mollets_une_jambe"
    drawn = rc.with_anim({"exercices": [{"nom": e["nom"], "garmin": e["cle"]} for e in (static, loaded, hop)]})["exercices"]
    assert [e["anim"] for e in drawn] == ["mollet_statique", "mollet_statique:haltere", "bond_sur_place"]
    assert rc.allowed(static, {"exclus": [static["cle"]]}) and not rc.allowed(static, {"exclus": [static["nom"]]})
    # sur la montre : le mouvement de Garmin, 30 s de chaque côté, et la charge
    item = renfo_seances.to_item({"titre": "Test", "exercices": [{"nom": loaded["nom"], "garmin": loaded["cle"], "series": 3,
                                                                  "reps": "30 s par jambe", "charge_kg": 8}]})
    block = next(b for b in item["blocs"] if b["genre"] == "corps")
    assert (block["garmin"], block["duree_min"], block["cote"], block["charge_kg"]) == (loaded["cle"], 0.5, "jambe", 8)
    assert {m["cle"] for m in renfo_seances.composed_balance({"exercices": [{"nom": hop["nom"], "garmin": hop["cle"], "series": 3, "reps": "10 par jambe"}]})["muscles"]} == {"mollets"}
