"""Lire une séance prévue dans son texte : ses blocs, et sa durée seulement quand le texte la donne."""
import pytest

from foulee import esquisse

COURSE = 15.0  # VMA


@pytest.mark.parametrize(("title", "text", "minutes"), [
    ("Footing 50 min", None, 50), ("Sortie longue 1 h 20", None, 80), ("Footing 1h05", None, 65), ("Run 45'", None, 45),
    ("21KM-S3-4-Footing 45 min", None, 45),
    # le titre dit la durée entière ; ce qui suit en fait partie
    ("Sortie longue 1 h 45 avec 3 × 10 min allure semi", None, 105), ("1h dont 3 × 10 min au seuil", None, 60),
    ("Sortie longue 1 h 20", "Allure facile ; boire toutes les 20 min.", 80),
    ("Sortie longue 1 h 30", "Finir par 20 min à allure marathon", 90), ("Footing 50 min avec le club", None, 50),
    # ce qui s'ajoute
    ("EF 1h + 6 lignes droites", None, 60), ("Footing 40 min + 5 x 100 m", None, 43),
    ("Footing 40 min puis 5 x 100 m", None, 43),
    ("Footing de récupération 40 min", None, 40),
    # la séance est décrite d'un bout à l'autre
    ("Échauffement 20 min + 3 × 8 min + 10 min retour au calme", None, 54),
    ("Seuil", "Échauffement 20 min\n2 × 10 min, récup 3 min\nRetour au calme 10 min", 53),
    ("Seuil", "Échauffement 20 min\n3 × 10 min, 2 min 30 de récupération\nRetour au calme 10 min", 65),
    ("Seuil", "Échauffement 20 min\n3 × 10 min\nRécupération 2 min 30\nRetour au calme 10 min", 65),
    ("Endurance fondamentale", "45 min en aisance respiratoire", 45),
    ("Footing", "Départ à 9 h devant le stade. 50 min tranquilles.", 50),
    ("VMA", "Echauffement 20', 10x400m r=1'30, RAC 10'", 60), ("Piste", "Ech 20 min / 8 x 300 m récup 1' / RAC 10 min", 47),
    ("VMA", "Échauffement 20 min, 2 × (10 × 300 m), récup 1 min, retour au calme 10 min", 73),
    ("VMA", "Échauffement 20 min, 10 × 30/30, retour au calme 10 min", 40),
    ("Seuil 3 × 10 min", "Échauffement 20 min + 3 × 80 m. Récup 2 min. Retour au calme 10 min.", 69),
    # dit pour toute la séance, dans le texte
    ("Séance", "Durée : 1 h 15", 75), ("Footing", "Distance : 10 km, durée : 1 h", 60),
    ("Sortie longue", "1 h 30 en endurance, avec 2 × 15 min allure marathon", 90),
    ("Sortie longue", "1 h 30 dont 30 min allure marathon", 90),
    ("Footing", "45 minutes en endurance fondamentale (65-70 % VMA)", 45), ("Fartlek 45 min : 10 x 1 min vite", None, 45),
    ("Footing à 12 km/h 45 min", None, 45), ("Footing 50 min", "Allure 5'30/km, D+ 100 m", 50),
    ("Footing 10 km", None, 62)])
def test_a_whole_session_has_a_duration(title, text, minutes):
    read = esquisse.read(title, text, COURSE)
    assert read.minutes == minutes and not read.guessed


@pytest.mark.parametrize(("title", "text"), [
    # le cœur de la séance seulement
    ("Seuil 3 × 10 min", None), ("Seuil 20 min", None), ("VMA 6 × 800 m", None), ("2 x 20 min allure marathon", None),
    ("5 km allure 10 km", None), ("Test 6 min", None),
    ("Seuil 3 × 3 km", "Échauffement 20 min. Fractions à 85-88 % de VMA, 2 min 30 de récupération trottinée. Retour au calme."),
    # un titre sans chiffre, ou des chiffres qui parlent d'autre chose
    ("21KM-S8-5-Endurance Fondamentale", None), ("21KM-S8-9-Sortie Longue & Active", None), ("Seuil 60", None),
    ("21KM-S6-6-Variation de vitesse", None), ("Endurance fondamentale", "Un gel à 45 min."),
    ("Footing du club", "Rendez-vous à 9 h 30"), ("Footing", "De 9 h à 10 h 30, au stade"), ("Entraînement club 19 h", None),
    ("Footing 9h30", None), ("Footing", "Allure 5'30 au km"),
    # une écriture qu'on ne sait pas lire en entier : mieux vaut se taire
    ("VMA", "Échauffement 20 min, 1'-2'-3'-2'-1', retour au calme 10 min"),
    ("Seuil", "Échauffement 20 min, 3 × (2 km + 1 km), retour au calme 10 min"),
    ("VMA surprise", "Échauffement 20 min. Retour au calme 10 min.")])
def test_otherwise_nothing_is_made_up(title, text):
    read = esquisse.read(title, text, COURSE)
    assert read.minutes is None and read.distance_m is None


def test_a_distance_stays_a_distance():
    assert esquisse.read("Sortie longue 18 km", None, COURSE).distance_m == 18_000
    assert esquisse.read("Footing", "10 km tranquille", COURSE).distance_m == 10_000
    assert esquisse.read("Footing 50 min", None, COURSE).distance_m is None
    # l'allure d'une course ne dit rien d'une nage ou d'une sortie à vélo
    ride = esquisse.read("Vélo 60 km", None, COURSE, running=False)
    assert ride.distance_m == 60_000 and ride.minutes is None
    assert esquisse.read("Vélo 1 h 30", None, COURSE, running=False).minutes == 90


def sizes(read):
    return [(b.get("repetitions", 1), b.get("duree_min") or b.get("distance_m"), b.get("pct_vma")) for b in read.blocks]


def test_the_drawing_shows_the_whole_session():
    """« 1 h 45 avec 3 × 10 min » se dessinait en 3 blocs de 1 h 45, « boire toutes les 20 min » en une séance de 20 min."""
    assert sizes(esquisse.read("Sortie longue 1 h 45 avec 3 × 10 min allure semi", None)) == [(1, 75, 65), (3, 10, 85)]
    assert sizes(esquisse.read("Sortie longue 1 h 30", "Finir par 20 min à allure marathon")) == [(1, 70, 65), (1, 20, 80)]
    assert sizes(esquisse.read("Sortie longue 1 h 20", "Boire toutes les 20 min.")) == [(1, 80, 65)]
    assert sizes(esquisse.read("Footing 40 min puis 5 x 100 m", None)) == [(1, 40, 65), (5, 100, 65)]
    read = esquisse.read("Côtes 8 × 1 min", "Échauffement 20 min. Récupération 1 min 30 en descente. Retour au calme 10 min.")
    assert [b["genre"] for b in read.blocks] == ["echauffement", "corps", "calme"]
    assert read.blocks[1] == {"genre": "corps", "repetitions": 8, "duree_min": 1, "recup_min": 1.5, "pct_vma": 100}


    # la récup d'une ligne ne dit rien de l'allure de l'effort, ni « 200 m » de sa durée
    read = esquisse.read("VMA", "20 min échauffement\n10 x 400 m (récup 200 m)\n10 min calme")
    assert read.blocks[1] == {"genre": "corps", "repetitions": 10, "distance_m": 400, "pct_vma": 100}
    assert sizes(esquisse.read("Trail 400 m D+ 15 km", None)) == [(1, 15000, 65)]


def test_a_name_alone_gives_a_typical_drawing():
    read = esquisse.read("21KM-S8-5-Endurance Fondamentale", None)
    assert read.guessed and len(read.blocks) == 1
    assert esquisse.read("Séance surprise", None) == esquisse.Sketch([])


def test_blocks_written_by_hand():
    warm = {"genre": "echauffement", "duree_min": 20}
    assert esquisse.duration([warm, {"genre": "corps", "repetitions": 2, "duree_min": 10, "recup_min": 3}], COURSE) == 43
    assert esquisse.duration([warm, {"genre": "corps", "distance_m": 5000, "pct_vma": 80}], COURSE) == 45
    assert esquisse.duration([warm, {"genre": "corps", "distance_m": 5000}], COURSE, running=False) is None
    assert esquisse.duration([{"genre": "echauffement", "libre": True}, warm], COURSE) is None   # jusqu'à la touche Lap
    assert esquisse.duration([], COURSE) is None
