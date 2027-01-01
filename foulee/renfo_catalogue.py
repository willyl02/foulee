"""Le catalogue d'exercices de renfo de l'Atelier : la base d'exercices de Garmin, en français, avec le matériel
qu'il faut, les muscles travaillés et la famille de mouvement de chacun ; et les propositions de séances faites avec
le matériel qu'on a.

La base vient du profil FIT de Garmin (paquet ``garmin-fit-sdk``, installé avec Foulée) : catégorie et nom de chaque
exercice, ceux que la montre connaît. On n'y garde que ce qui se traduit en français (``renfo._translate``), sans les
variantes « lestées » ni les exercices en fauteuil, et pas le cardio pur (course, vélo, rameur…). Le matériel se lit
dans le nom (« dumbbell », « swiss_ball », « cable »…) et dans la catégorie (« banded_exercises », « suspension »…) ;
les muscles et la famille viennent de renfo.py, comme pour les séances faites. Les exercices conseillés de Foulée
(renfo.EXERCISE_LIBRARY, avec leur consigne et leur dosage) passent en tête, reliés à leur exercice Garmin quand il
existe : c'est ce que la montre affiche.

Un exercice du catalogue :
    {"cle": "hip_raise/single_leg_hip_raise", "nom": "Pont fessier sur une jambe", "categorie": "hip_raise",
     "muscles": {"fessiers": 1.0, "ischios": 0.5}, "famille": "hanche", "chaine": "arriere",
     "materiel": [["banc", "box"]], "niveau": 2, "reps": "10 par jambe", "series": 3,
     "conseille": True, "consigne": "…"}
"""

from __future__ import annotations

import random
import re
from functools import lru_cache
from typing import Any

from . import renfo

# Pas du renfo : on les fait, mais ils n'ont rien à faire dans une séance composée exercice par exercice
SKIP_CATEGORIES = {"run", "bike", "run_indoor", "bike_outdoor", "elliptical", "indoor_bike", "indoor_row",
                   "stair_stepper", "floor_climb", "cardio_sensors", "unknown"}
MOBILITY = {"warm_up", "move", "pose"}  # échauffement, mobilité, étirements : dans le catalogue, à part
# Le nom français ne dit pas le matériel de ces catégories : on le précise
CATEGORY_SUFFIX = {"banded_exercises": "avec élastique", "suspension": "en suspension (TRX)",
                   "sandbag": "au sac lesté", "battle_rope": "aux cordes ondulatoires", "sled": "au traîneau",
                   "tire": "au pneu", "sledge_hammer": "à la masse"}
# Les exercices conseillés de Foulée → leur exercice chez Garmin (ce que la montre affiche), s'il y en a un
LIBRARY_KEYS = {
    "Pont fessier": "hip_raise/hip_raise", "Pont fessier sur une jambe": "hip_raise/single_leg_hip_raise",
    "Soulevé de terre roumain": "deadlift/romanian_deadlift", "Hip thrust": "hip_raise/barbell_hip_thrust_with_bench",
    "Kettlebell swing": "hip_raise/kettlebell_swing", "Rowing inversé": "row/inverted_row",
    "Tirage horizontal à l'élastique": "banded_exercises/row", "Rowing haltère un bras": "row/one_arm_bent_over_row",
    "Oiseau": "lateral_raise/bent_over_lateral_raise", "Face pull": "row/face_pull", "Tractions": "pull_up/pull_up",
    "Bird dog": "warm_up/opposite_arm_and_leg_balance", "Superman": "hyperextension/superman_from_floor",
    "Planche inversée": "plank/lying_reverse_plank", "Extensions lombaires": "hyperextension/spine_extension",
    "Élévations des mollets sur une jambe": "calf_raise/single_leg_standing_calf_raise",
    "Élévations des mollets genoux fléchis": "calf_raise/single_leg_bent_knee_calf_raise",
    "Dips sur une chaise": "triceps_extension/bench_dip",
    "Extension des triceps à l'élastique": "banded_exercises/tricep_extension", "Squat": "squat/squat",
    "Step-up": "squat/step_up", "Chaise contre le mur": "squat/body_weight_wall_squat",
    "Chaise contre le mur avec poids": "squat/weighted_wall_squat", "Planche": "plank/plank",
    "Dead bug": "hip_stability/dead_bug", "Relevés de jambes": "leg_raise/lying_straight_leg_raise",
    "Mountain climbers": "plank/mountain_climber", "Pompes": "push_up/push_up",
    "Développé militaire": "shoulder_press/dumbbell_shoulder_press",
    "Curl biceps": "curl/alternating_dumbbell_biceps_curl",
    "Flexion tibiale": "warm_up/ankle_dorsiflexion_with_band",
    "Bond sur place": "cardio/jump_rope_jog",
    "Mollet statique sur un step": "calf_raise/single_leg_standing_calf_raise",
    "Mollet statique sur un step avec poids": "calf_raise/single_leg_standing_dumbbell_calf_raise",
}
# Sans équivalent chez Garmin : la montre affiche le mouvement le plus proche, qui existe aussi pour lui-même dans le catalogue.
# Sa clé ne suffit donc pas à les reconnaître : c'est leur nom qui le dit (``entry_of``).
SHARED_KEY = {"Mollet statique sur un step", "Mollet statique sur un step avec poids"}
# Niveau des exercices conseillés (1 facile, 2 moyen, 3 exigeant) quand l'ordre de la bibliothèque ne suffit pas
LIBRARY_LEVEL = {"Ischios nordiques": 3, "Tractions": 3, "Squat bulgare": 3, "Hip thrust": 2, "Pompes": 2,
                 "Kettlebell swing": 2, "Chaise contre le mur avec poids": 3,
                 "Mollet statique sur un step avec poids": 3}
# Les muscles de quelques exercices conseillés, quand leur exercice Garmin est rangé dans l'échauffement
LIBRARY_MUSCLES = {"Bond sur place": {"mollets": renfo.P, "quadriceps": renfo.S, "fessiers": renfo.S},
                   "Bird dog": {"lombaires": renfo.P, "fessiers": renfo.S, "abdos": renfo.S},
                   "Ischios nordiques": {"ischios": renfo.P, "fessiers": renfo.S},
                   "Élévations des orteils": {"tibias": renfo.P, "mollets": renfo.S},
                   "Flexion tibiale": {"tibias": renfo.P, "mollets": renfo.S},
                   "Chaise contre le mur": {"quadriceps": renfo.P, "fessiers": renfo.S},
                   "Chaise contre le mur avec poids": {"quadriceps": renfo.P, "fessiers": renfo.S},
                   "Planche inversée": {"fessiers": renfo.P, "lombaires": renfo.S, "ischios": renfo.S}}

# Matériel lu dans le nom de Garmin (encadré de « _ ») : motif → un groupe (l'un des éléments suffit)
NAME_GEAR: list[tuple[str, set[str]]] = [
    (r"_dumbbells?_", {"halteres"}),
    (r"_kettlebell_", {"kettlebell"}),
    (r"_goblet_", {"halteres", "kettlebell"}),
    (r"_ez_bar_", {"barre_ez", "barre"}),
    (r"_barbell_|_bar_good|_landmine_|_zercher_|_plate_", {"barre"}),
    (r"_smith_machine_|_machine_|_leg_press_|_ghd_|_pec_deck_", {"machines"}),
    (r"_cable_|_pulldown_|_pull_down_", {"poulie"}),
    (r"_swiss_ball_|_stability_ball_", {"swiss_ball"}),
    (r"_bosu_", {"bosu"}),
    (r"_medicine_ball_|_med_ball_|_wall_ball_|_slam_", {"medecine_ball"}),
    (r"_foam_roll", {"rouleau"}),
    (r"_ab_wheel_|_wheel_", {"roue"}),
    (r"_sliding_|_slider", {"disques_glissants"}),
    (r"_ring_|_rings_", {"anneaux", "sangles"}),
    (r"_trx_|_suspended_", {"sangles", "anneaux"}),
    (r"_bands?_|_banded_|_resistance_band", {"elastique", "mini_bande"}),
    (r"_sandbag_", {"sac_leste"}),
    (r"_jump_rope|_double_under|_triple_under", {"corde"}),
    (r"_box_|_onto_box_", {"box", "banc"}),
]
CATEGORY_GEAR: dict[str, set[str]] = {
    "banded_exercises": {"elastique", "mini_bande"}, "suspension": {"sangles", "anneaux"}, "sandbag": {"sac_leste"},
    "battle_rope": {"cordes_ondulatoires"}, "sled": {"traineau"}, "tire": {"pneu"}, "sledge_hammer": {"pneu"},
    "ladder": {"echelle"},
}
# Catégories qui demandent une charge quand le nom ne dit pas laquelle (sauf au poids du corps)
LOADED = {"bench_press", "shoulder_press", "curl", "triceps_extension", "lateral_raise", "shrug", "flye", "deadlift",
          "olympic_lift", "carry", "row", "hip_swing"}
BODYWEIGHT = re.compile(r"_body_weight_|_bodyweight_|_inverted_|_towel_|_circles?_|_wall_slide_|_plank|_push_up"
                        r"|_dips?_|_bench_dip|_single_leg_deadlift_|_superman")
HARD = re.compile(r"_pistol_|_nordic_|_muscle_up_|_kipping_|_l_sit_|_handstand|_dragon_|_toes_to_bar_|_hanging_"
                  r"|_overhead_squat_|_turkish_|_clean|_snatch|_jerk_|_depth_jump|_plyometric_|_explosive_"
                  r"|_box_jump|_burpee_pull|_one_arm_push_up|_archer_")
EASY = re.compile(r"_kneeling_|_modified_|_wall_|_assisted_|_supported_|_machine_|_seated_|_lying_|_quadruped_|_clam"
                  r"|_bridge_|^_hip_raise_$|_glute_bridge_|_calf_raises?_$|_dead_?bug_|^_plank_$|^_crunch_$"
                  r"|_cat_|_childs_|_stretch")
PER_LEG = re.compile(r"_single_leg_|_one_leg|_lunge|_split_|_step_up|_bulgarian|_pistol_|_curtsy")
PER_ARM = re.compile(r"_single_arm_|_one_arm_")
TIMED = re.compile(r"plank|_hold_|_static_|_wall_squat|_wall_sit|_isometric_|_hang_|_hollow_|_l_sit_|_carry_"
                   r"|_walk_|_farmers_")


def _profile_names() -> dict[str, list[str]]:
    from garmin_fit_sdk.profile import Profile

    types = Profile["types"]
    return {key[:-len("_exercise_name")]: list(values.values())
            for key, values in types.items() if key.endswith("_exercise_name")}


def garmin_key_ok(key: str) -> bool:
    """« squat/goblet_squat » est-il un exercice de la base de Garmin ?"""
    category, _, name = str(key or "").partition("/")
    return bool(name) and name in _profile_names().get(category, [])


def fit_ids(key: str | None) -> tuple[str, int] | None:
    """« squat/goblet_squat » → (« squat », numéro de l'exercice dans sa catégorie) : ce que le fichier FIT attend."""
    category, _, name = str(key or "").partition("/")
    from garmin_fit_sdk.profile import Profile

    values = Profile["types"].get(f"{category}_exercise_name") or {}
    number = next((int(k) for k, v in values.items() if v == name), None)
    return (category, number) if number is not None else None


def gear_needs(category: str, name: str) -> list[set[str]]:
    """Le matériel d'un exercice de Garmin : des groupes, tous nécessaires, chacun satisfait par l'un de ses
    éléments. Vide : au poids du corps (ou avec ce qu'on trouve chez soi)."""
    padded = f"_{name}_"
    groups: list[set[str]] = []

    def need(keys: set[str]) -> None:
        if not any(keys == g for g in groups):
            groups.append(set(keys))

    if category in CATEGORY_GEAR:
        need(CATEGORY_GEAR[category])
    for pattern, keys in NAME_GEAR:
        if re.search(pattern, padded):
            need(keys)
    if category == "bench_press" and not re.search(r"_floor_|_swiss_ball_|_cable_", padded):
        need({"banc"})
    elif re.search(r"_bench_", padded) and not re.search(r"_bench_dip|_bench_press", padded):
        need({"banc", "box"})
    if category == "pull_up" and not re.search(r"_pulldown_|_pull_down_|_cable_|_pullover_|_suspended_", padded):
        need({"traction", "anneaux"})
    elif re.search(r"_chin_up_|_hanging_|_toes_to_bar_|_muscle_up_", padded):
        need({"traction", "anneaux"})
    if re.search(r"_body_weight_dip_|^_dip_$|_triceps_dip_", padded):
        need({"barres_dips"})
    if category == "leg_curl" and name in ("leg_curl",):
        need({"machines"})
    load_given = any(g & (renfo.LOAD | {"elastique", "poulie", "machines", "barre_ez", "sangles"}) for g in groups)
    if category in LOADED and not load_given and not BODYWEIGHT.search(padded):
        need(set(renfo.LOAD) | {"elastique"})
    return groups


# Ce qui rend un mouvement plus dur que sa version de base (une jambe, pieds surélevés, explosif…)
HARDER = re.compile(r"_single_leg_|_one_leg|_single_arm_|_one_arm_|_decline_|_feet_elevated|_elevated_feet|_diamond_"
                    r"|_clap|_spiderman_|_pike_|_deficit_|_plyo|_jump|_explosive_|_swiss_ball_|_bosu_|_suspended_"
                    r"|_on_sliding|_staggered_|_alternating_.*_on_")


def _level(category: str, name: str) -> int:
    """1 facile, 2 moyen, 3 exigeant : une estimation d'après le nom (assez pour trier et proposer)."""
    padded = f"_{name}_"
    if category == "olympic_lift" or HARD.search(padded):
        return 3
    if EASY.search(padded) and not PER_LEG.search(padded):
        return 1
    return 3 if HARDER.search(padded) and category in ("push_up", "plank", "hip_raise", "squat", "lunge", "pull_up",
                                                           "core", "crunch", "leg_raise", "calf_raise") else 2


def default_dose(category: str, name: str) -> str:
    """Le dosage proposé : « 30 s », « 10 par jambe », « 12 »…"""
    padded = f"_{name}_"
    side = " par côté" if re.search(r"side_plank|_lateral_|_side_", padded) else ""
    if category in ("plank", "pose") or TIMED.search(padded):
        return f"30 s{side}"
    if category in ("cardio", "battle_rope", "ladder"):
        return "30 s"
    if category == "plyo":
        return "8"
    if PER_LEG.search(padded):
        return "10 par jambe"
    if PER_ARM.search(padded):
        return "10 par bras"
    return "12"


# Les mouvements à éviter (renfo.AVOID) : catégorie de Garmin, motif sur le nom de Garmin encadré de « _ », et motif
# sur le nom français (pour les exercices conseillés de Foulée, qui n'ont pas toujours d'exercice Garmin)
AVOID_RULES: dict[str, tuple[set[str], str, str]] = {
    "sauts": ({"plyo", "ladder"}, r"_jump|_hop_|_hops_|_bound|_burpee|_skip|_jacks?_|_jump_rope|_leap|_double_under"
                                  r"|_split_jump|_depth_|_tuck_|_skater", r"saut|bond|burpee|jacks|corde à sauter"),
    "genoux": ({"lunge"}, r"_pistol_|_bulgarian_|_split_squat|_sissy_|_jump_squat|_squat_jump|_curtsy_|_deep_"
                          r"|_step_down|_shrimp_", r"fente|bulgare|pistol|sauté"),
    "dos": ({"deadlift", "olympic_lift", "hip_swing"}, r"_good_morning|_back_squat|_barbell_.*squat|_front_squat"
                                                       r"|_barbell_.*row|_swing|_zercher", r"soulevé|good morning|swing"),
    "epaules": ({"shoulder_press"}, r"_overhead|_push_press|_jerk|_snatch|_military|_handstand|_pull_?ups?_"
                                    r"|_chin_up|_dips?_|_muscle_up|_pike_push", r"développé militaire|dips|traction"),
    "poignets": ({"push_up"}, r"_push_?ups?_|_mountain_climber|_bear_crawl|_burpee|_handstand|_dips?_|_inchworm"
                              r"|_high_plank|_plank_jacks|_walkout", r"pompe|mountain|burpee|dips"),
    "sol": ({"plank", "crunch", "sit_up", "leg_raise", "hip_raise", "pose", "core"},
            r"_lying_|_floor_|_supine_|_prone_|_quadruped|_kneeling_|_bird_dog|_dead_?bug|_superman|_cobra|_bridge"
            r"|_side_plank|_clam|_hollow|_v_up|_russian_twist|_hundred|_nordic|_spine_extension|_back_extension",
            r"planche|pont|crunch|dead bug|bird dog|superman|relevés? de jambes|allongé|au sol|quatre pattes|nordique"
            r"|extensions? lombaires?|criss|pilates|ciseaux|battements|hollow"),
    "rotation": ({"chop"}, r"_russian_twist|_twist|_rotation|_wood_?chop|_windmill|_rotational_",
                 r"rotation|bûcheron|twist|moulin"),
}


def avoid_tags(category: str | None, name: str | None, label: str) -> list[str]:
    """Les mouvements à éviter que fait cet exercice (« genoux », « sol »…)."""
    padded = f"_{name or ''}_"
    low = label.lower()
    standing = re.search(r"_swing|_standing_|_cable_|_band_|_banded_|_hanging_|_pallof", padded)

    def by_category(key: str, cats: set[str]) -> bool:
        # debout, la catégorie ne dit plus rien (le swing de Garmin est rangé avec les ponts fessiers)
        return category in cats and not (key == "sol" and standing)

    return [key for key, (cats, pattern, words) in AVOID_RULES.items()
            if by_category(key, cats) or (name and re.search(pattern, padded)) or re.search(words, low)]


# Les animations de l'interface (static/js/renfo-anim.js) : « mouvement:charge » → les exercices qui la montrent, par
# clé Garmin, ou par nom pour les exercices de la bibliothèque de Foulée qui n'en ont pas. Les plus courants d'abord ;
# un exercice absent d'ici n'a simplement pas de bouton ▷.
ANIMATIONS: dict[str, tuple[str, ...]] = {
    "squat": ("squat/squat", "squat/squats_with_band"),
    "squat:halteres": ("squat/dumbbell_squat",),
    "squat:kb": ("squat/goblet_squat",),
    "squat:barre": ("squat/barbell_back_squat",),
    "squat_saute": ("plyo/jump_squat", "plyo/body_weight_jump_squat"),
    "squat_saute:halteres": ("plyo/dumbbell_jump_squat",),
    "chaise": ("squat/body_weight_wall_squat",),
    "chaise_poids": ("squat/weighted_wall_squat",),
    "fente_avant": ("lunge/lunge", "lunge/walking_lunge"),
    "fente_avant:halteres": ("lunge/dumbbell_lunge", "lunge/walking_dumbbell_lunge"),
    "fente_avant:barre": ("lunge/barbell_lunge", "lunge/walking_barbell_lunge"),
    "fente_arriere": ("Fente arrière",),
    "fente_bulgare": ("Squat bulgare",),
    "fente_laterale": ("lunge/side_lunge",),
    "sdt_roumain": ("deadlift/straight_leg_deadlift",),
    "sdt_roumain:halteres": ("deadlift/romanian_deadlift", "deadlift/dumbbell_straight_leg_deadlift"),
    "sdt_roumain:barre": ("deadlift/barbell_straight_leg_deadlift",),
    "sdt:barre": ("deadlift/barbell_deadlift", "deadlift/wide_grip_barbell_deadlift"),
    "sdt:halteres": ("deadlift/dumbbell_deadlift",),
    "sdt:kb": ("deadlift/kettlebell_deadlift",),
    "sdt_une_jambe:halteres": ("deadlift/single_leg_romanian_deadlift_with_dumbbell",
        "deadlift/one_arm_one_leg_deadlift"),
    "sdt_une_jambe:barre": ("deadlift/single_leg_barbell_straight_leg_deadlift",
        "deadlift/single_leg_barbell_deadlift"),
    "pont": ("hip_raise/hip_raise",),
    "pont_une_jambe": ("hip_raise/single_leg_hip_raise",),
    "hip_thrust:barre": ("hip_raise/barbell_hip_thrust_with_bench",),
    "kb_swing": ("hip_raise/kettlebell_swing",),
    "nordique": ("Ischios nordiques",),
    "rowing_inverse": ("row/inverted_row",),
    "tirage_elastique": ("banded_exercises/row",),
    "rowing_un_bras": ("row/one_arm_bent_over_row",),
    "oiseau": ("lateral_raise/bent_over_lateral_raise",),
    "face_pull": ("row/face_pull",),
    "tractions": ("pull_up/pull_up", "pull_up/chin_up", "pull_up/banded_pull_ups"),
    "releve_genoux_suspendu": ("leg_raise/hanging_knee_raise",),
    "releve_jambes_suspendu": ("leg_raise/hanging_leg_raise",),
    "bird_dog": ("warm_up/opposite_arm_and_leg_balance",),
    "superman": ("hyperextension/superman_from_floor",),
    "planche_inversee": ("plank/lying_reverse_plank",),
    "extensions_lombaires": ("hyperextension/spine_extension",),
    "mollets": ("calf_raise/standing_calf_raise",),
    "mollets:halteres": ("calf_raise/standing_dumbbell_calf_raise",),
    "mollets:barre": ("calf_raise/standing_barbell_calf_raise",),
    "mollet_statique": ("Mollet statique sur un step",),
    "mollet_statique:haltere": ("Mollet statique sur un step avec poids",),
    "bond_sur_place": ("cardio/jump_rope_jog",),
    "mollets_une_jambe": ("calf_raise/single_leg_standing_calf_raise",),
    "mollets_une_jambe:halteres": ("calf_raise/single_leg_standing_dumbbell_calf_raise",),
    "mollets_genoux": ("calf_raise/single_leg_bent_knee_calf_raise",),
    "orteils": ("Élévations des orteils",),
    "dips": ("triceps_extension/bench_dip",),
    "triceps_elastique": ("banded_exercises/tricep_extension",),
    "triceps_nuque": ("triceps_extension/overhead_dumbbell_triceps_extension",),
    "planche": ("plank/plank",),
    "planche_laterale": ("plank/side_plank",),
    "dead_bug": ("hip_stability/dead_bug",),
    "releve_jambes": ("leg_raise/lying_straight_leg_raise",),
    "mountain_climber": ("plank/mountain_climber",),
    "pompes": ("push_up/push_up",),
    "pompes_genoux": ("push_up/kneeling_push_up",),
    "developpe_militaire:halteres": ("shoulder_press/dumbbell_shoulder_press", "shoulder_press/dumbbell_push_press"),
    "developpe_militaire:barre": ("shoulder_press/barbell_shoulder_press", "shoulder_press/barbell_push_press"),
    "curl_alterne:halteres": ("curl/alternating_dumbbell_biceps_curl",),
    "curl:halteres": ("curl/dumbbell_biceps_curl", "curl/dumbbell_hammer_curl"),
    "curl:barre": ("curl/barbell_biceps_curl",),
    "crunch": ("crunch/crunch",),
    "releve_buste": ("sit_up/sit_up", "sit_up/crossed_arms_sit_up"),
    "step_up": ("squat/step_up",),
    "burpee": ("total_body/burpee",),
    "jumping_jacks": ("cardio/jumping_jacks",),
    "elevation_laterale:halteres": ("lateral_raise/dumbbell_lateral_raise",),
    "developpe_couche:halteres": ("bench_press/dumbbell_bench_press",),
    "developpe_couche:barre": ("bench_press/barbell_bench_press",),
    "montees_genoux": ("warm_up/walking_high_knees", "warm_up/marching_in_place"),
    # 40 de plus
    "pont:barre": ("hip_raise/barbell_hip_thrust_on_floor",),
    "fente_bulgare:halteres": ("lunge/dumbbell_bulgarian_split_squat",),
    "fente_bulgare:barre": ("lunge/barbell_bulgarian_split_squat",),
    "squat_fendu:halteres": ("squat/dumbbell_split_squat",),
    "squat_fendu:barre": ("lunge/barbell_split_squat",),
    "good_morning": ("leg_curl/band_good_morning",),
    "good_morning:barre": ("leg_curl/good_morning",),
    "squat_sumo": ("squat/sumo_squat",),
    "sdt_sumo:barre": ("deadlift/sumo_deadlift",),
    "sdt_sumo:kb": ("deadlift/kettlebell_sumo_deadlift",),
    "pistol": ("squat/pistol_squat",),
    "leg_curl_ballon": ("leg_curl/swiss_ball_hip_raise_and_leg_curl",),
    "leg_curl_glisse": ("leg_curl/sliding_leg_curl",),
    "donkey_kick": ("banded_exercises/donkey_kick",),
    "abduction_cote": ("hip_stability/side_lying_leg_raise", "hip_stability/band_side_lying_leg_raise"),
    "box_jump": ("plyo/box_jump", "plyo/high_box_jump"),
    "fente_sautee": ("plyo/alternating_jump_lunge",),
    "fente_sautee:halteres": ("plyo/dumbbell_split_jump",),
    "pas_chasses": ("banded_exercises/lateral_band_walks", "hip_stability/lateral_walks_with_band_at_ankles"),
    "hollow_rock": ("crunch/hollow_rock",),
    "v_up": ("sit_up/v_up",),
    "crunch_velo": ("core/bicycle", "banded_exercises/bicycle_crunch"),
    "crunch_inverse": ("crunch/reverse_crunch", "banded_exercises/reverse_crunch"),
    "battements": ("crunch/flutter_kicks",),
    "planche_bras_leve": ("plank/plank_with_arm_raise",),
    "planche_genou_coude": ("plank/plank_with_knee_to_elbow",),
    "planche_laterale_dyn": ("plank/side_plank_lift",),
    "marche_ours": ("plank/bear_crawl",),
    "walkout": ("warm_up/walkout", "warm_up/walkout_from_push_up_position"),
    "dips_barres": ("triceps_extension/body_weight_dip", "lateral_raise/ring_dip"),
    "pompes_inclinees": ("push_up/incline_push_up",),
    "pompes_declinees": ("push_up/decline_push_up",),
    "rowing_barre:barre": ("row/bent_over_row_with_barbell", "row/barbell_row", "row/reverse_grip_barbell_row"),
    "rowing_barre:halteres": ("row/dumbbell_row",),
    "tirage_vertical": ("pull_up/lat_pulldown", "pull_up/wide_grip_lat_pulldown", "pull_up/close_grip_lat_pulldown"),
    "elevation_frontale": ("banded_exercises/front_raise",),
    "elevation_frontale:halteres": ("shoulder_press/dumbbell_front_raise", "lateral_raise/front_raise"),
    "barre_front:halteres": ("triceps_extension/dumbbell_lying_triceps_extension",
                             "triceps_extension/alternating_dumbbell_lying_triceps_extension"),
    "kickback_triceps": ("banded_exercises/tricep_kickback",),
    "kickback_triceps:halteres": ("triceps_extension/dumbbell_kickback",),
    "marche_fermier": ("carry/farmers_walk",),
    "slam": ("plyo/medicine_ball_slam",),
    "thruster:barre": ("squat/thrusters",),
    "thruster:halteres": ("squat/dumbbell_thrusters",),
    "tirage_menton:barre": ("shrug/barbell_upright_row",),
    "tirage_menton:halteres": ("shrug/dumbbell_upright_row",),
    "roue_abdos": ("core/kneeling_ab_wheel",),
    "cobra": ("hyperextension/cobra", "warm_up/stretch_abs"),
    "etirement_quadriceps": ("warm_up/stretch_quad",),
    "etirement_ischios": ("warm_up/standing_hamstring_stretch",),
    "etirement_ischios_assis": ("warm_up/stretch_hamstring",),
    "etirement_mollets": ("warm_up/stretch_calf",),
    "etirement_psoas": ("warm_up/stretch_lunging_hip_flexor", "warm_up/stretch_hip_flexor_and_quad"),
    "posture_enfant": ("warm_up/stretch_childs_pose",),
    "genou_poitrine": ("warm_up/stretch_lying_knee_to_chest",),
    "balance_jambe": ("warm_up/forward_and_backward_leg_swings",),
}
ANIMATIONS_VARIANTES: dict[str, tuple[str, ...]] = {
    # les variantes (fentes, squats, gainage, échauffement, élastique, abdos, haut du corps) : le même mouvement
    "fente_avant:haut": ("lunge/overhead_lunge", "lunge/lunge_with_arm_reach", "lunge/lunge_with_diagonal_reach",
        "lunge/overhead_lunge_with_rotation"),
    "fente_avant": ("lunge/lunge_matrix", "lunge/diagonal_lunge", "banded_exercises/lunge"),
    "fente_avant:barre": ("lunge/alternating_barbell_forward_lunge", "lunge/barbell_box_lunge"),
    "fente_avant:halteres": ("lunge/alternating_dumbbell_lunge_with_reach", "lunge/dumbbell_box_lunge",
        "lunge/dumbbell_diagonal_lunge", "lunge/dumbbell_lunge_and_rotation", "lunge/offset_dumbbell_lunge",
        "lunge/alternating_dumbbell_lunge"),
    "fente_avant:halteres_haut": ("lunge/overhead_dumbbell_lunge", "lunge/dumbbell_overhead_walking_lunge"),
    "fente_arriere": ("lunge/reverse_box_lunge", "lunge/reverse_lunge_with_reach_back",
        "lunge/reverse_sliding_box_lunge", "lunge/reverse_sliding_lunge", "lunge/runners_lunge_to_balance"),
    "fente_arriere:barre": ("lunge/barbell_reverse_lunge", "lunge/reverse_barbell_box_lunge"),
    "fente_arriere:halteres": ("lunge/reverse_dumbbell_box_lunge", "lunge/reverse_dumbbell_diagonal_lunge",
        "lunge/offset_dumbbell_reverse_lunge", "lunge/dumbbell_reverse_lunge"),
    "fente_arriere:halteres_haut": ("lunge/overhead_dumbbell_reverse_lunge",),
    "fente_croisee": ("lunge/curtsy_lunge", "lunge/drop_lunge"),
    "fente_croisee:barre": ("lunge/barbell_crossover_lunge",),
    "fente_croisee:halteres": ("lunge/dumbbell_crossover_lunge", "lunge/reverse_dumbbell_crossover_lunge"),
    "fente_laterale": ("lunge/barbell_side_lunge", "lunge/dumbbell_side_lunge", "lunge/shifting_side_lunge",
        "lunge/sliding_lateral_lunge", "warm_up/stretch_side_lunge"),
    "fente_bulgare:halteres": ("lunge/back_foot_elevated_dumbbell_split_squat",),
    "fente_bulgare:halteres_haut": ("lunge/dumbbell_overhead_bulgarian_split_squat",),
    "fente_bulgare:haut": ("lunge/overhead_bulgarian_split_squat",),
    "squat_fendu:barre": ("lunge/barbell_front_split_squat", "lunge/elevated_front_foot_barbell_split_squat"),
    "squat_fendu:halteres": ("lunge/front_foot_elevated_dumbbell_split_squat",),
    "squat_fendu:halteres_haut": ("lunge/overhead_dumbbell_split_squat",),
    "squat_fendu:barre_haut": ("lunge/wide_grip_overhead_barbell_split_squat",),
    "squat": ("squat/air_squat", "squat/balancing_squat", "squat/staggered_squat", "squat/prisoner_squat"),
    "squat:barre": ("squat/back_squat_with_body_bar", "squat/back_squats", "squat/barbell_box_squat",
        "squat/barbell_quarter_squat", "squat/barbell_squat_with_heels_raised", "squat/wide_stance_barbell_squat"),
    "squat:barre_avant": ("squat/barbell_front_squat", "squat/crossed_arm_barbell_front_squat",
        "squat/zercher_squat"),
    "squat:halteres": ("squat/dumbbell_front_squat", "squat/suitcase_squats"),
    "squat:kb": ("squat/kettlebell_squat", "squat/medicine_ball_squat", "squat/wide_stance_goblet_squat"),
    "squat:haut": ("squat/overhead_squat",),
    "squat:halteres_haut": ("squat/overhead_dumbbell_squat", "squat/dumbbell_overhead_squat_single_arm"),
    "squat:barre_haut": ("squat/overhead_barbell_squat",),
    "squat_sumo": ("squat/plie_squat", "squat/sumo_squat_with_rotation"),
    "pistol": ("squat/one_legged_squat", "squat/partial_single_leg_squat", "squat/elevated_single_leg_squat",
        "squat/single_leg_bench_squat"),
    "step_up:barre": ("squat/barbell_step_up",),
    "step_up:halteres": ("squat/dumbbell_step_up",),
    "chaise": ("squat/swiss_ball_body_weight_wall_squat",),
    "kb_swing": ("squat/kettlebell_swing_overhead",),
    "thruster": ("squat/wall_ball", "banded_exercises/squat_to_press"),
    "planche_haute": ("plank/straight_arm_plank", "plank/extended_plank", "plank/swiss_ball_plank"),
    "planche_genoux": ("plank/kneeling_plank",),
    "planche_pieds_sureleves": ("plank/elevated_feet_plank", "plank/single_leg_elevated_feet_plank"),
    "planche": ("plank/45_degree_plank", "plank/90_degree_static_hold", "banded_exercises/plank"),
    "planche_jambe_levee": ("plank/swiss_ball_plank_leg_lift", "plank/swiss_ball_plank_leg_lift_and_hold",
        "banded_exercises/high_plank_leg_lifts", "plank/two_point_plank"),
    "mountain_climber": ("plank/cross_body_mountain_climber", "plank/medicine_ball_mountain_climber",
        "plank/mountain_climber_on_sliding_discs", "plank/mountain_climber_with_feet_on_bosu_ball",
        "plank/mountain_climber_with_hands_on_bench", "plank/mountain_climber_with_hands_on_swiss_ball",
        "warm_up/groiners"),
    "planche_genou_coude": ("plank/plank_knee_twist", "plank/plank_with_oblique_crunch", "plank/spiderman_plank"),
    "planche_laterale": ("plank/side_plank_with_elbow_on_bosu_ball", "plank/side_plank_with_feet_on_bench",
        "plank/single_leg_side_plank", "plank/swiss_ball_side_plank", "plank/side_plank_with_leg_lift",
        "plank/kneeling_side_plank_with_leg_lift", "banded_exercises/side_plank_leg_lifts"),
    "planche_laterale_dyn": ("plank/plyometric_side_plank", "plank/side_plank_with_knee_tuck",
        "plank/side_plank_with_knee_circle"),
    "planche_bras_leve": ("plank/straight_arm_plank_with_shoulder_touch",
        "plank/wide_stance_plank_with_diagonal_arm_lift", "push_up/push_up_and_row"),
    "planche_inversee": ("plank/reverse_plank_with_leg_pull",),
    "genou_poitrine_debout": ("warm_up/walking_knee_hugs",),
    "bascule_quatre_pattes": ("warm_up/quadruped_rocking",),
    "balance_laterale": ("warm_up/side_to_side_leg_swings",),
    "jambe_tendue": ("warm_up/walking_high_kicks",),
    "sdt_une_jambe": ("warm_up/inverted_hamstring_stretch",),
    "walkout": ("core/inchworm",),
    "etirement_mollets": ("warm_up/ankle_lunges",),
    "mollets": ("banded_exercises/calf_raises",),
    "curl": ("banded_exercises/curl", "curl/cable_biceps_curl", "curl/cable_hammer_curl"),
    "dead_bug": ("banded_exercises/deadbug",),
    "sdt": ("banded_exercises/deadlift",),
    "face_pull": ("banded_exercises/face_pull",),
    "pont": ("banded_exercises/glute_bridge",),
    "jumping_jacks": ("banded_exercises/jumping_jack",),
    "elevation_laterale": ("banded_exercises/lateral_raise", "banded_exercises/shoulder_abduction"),
    "tirage_vertical": ("banded_exercises/latpull",),
    "pompes": ("banded_exercises/push_ups", "push_up/wide_grip_push_up", "push_up/explosive_push_up",
        "push_up/isometric_explosive_push_up", "push_up/alternating_staggered_push_up", "push_up/one_arm_push_up",
        "push_up/bosu_ball_push_up", "push_up/medicine_ball_push_up", "push_up/close_grip_medicine_ball_push_up",
        "push_up/single_arm_medicine_ball_push_up", "push_up/spiderman_push_up", "push_up/ring_push_up",
        "push_up/suspended_push_up", "push_up/swiss_ball_push_up"),
    "pompes_declinees": ("push_up/push_up_with_feet_on_swiss_ball", "push_up/feet_elevated_side_to_side_push_up"),
    "tirage_menton": ("banded_exercises/upright_row",),
    "elevation_frontale": ("banded_exercises/shoulder_flexion_to_90_degrees",),
    "good_morning": ("banded_exercises/back_extension",),
    "roue_abdos": ("core/barbell_rollout", "core/swiss_ball_rollout"),
    "crunch_velo": ("core/criss_cross", "core/criss_cross_with_ball", "crunch/elbow_to_knee_crunch"),
    "battements": ("core/scissors",),
    "releve_genoux_suspendu": ("core/toes_to_elbows", "crunch/knees_to_elbow"),
    "releve_jambes_suspendu": ("core/hanging_l_sit", "crunch/toes_to_bar"),
    "releve_buste": ("core/roll_up", "crunch/pilates_roll_up_with_ball", "crunch/modified_pilates_roll_up_with_ball",
        "sit_up/alternating_sit_up", "sit_up/kettlebell_sit_up", "sit_up/medicine_ball_sit_up",
        "sit_up/modified_sit_up", "sit_up/negative_sit_up", "sit_up/one_arm_full_sit_up"),
    "v_up": ("core/teaser", "sit_up/bent_knee_v_up", "sit_up/medicine_ball_v_up",
        "sit_up/medicine_ball_alternating_v_up", "sit_up/the_teaser_weighted"),
    "superman": ("core/swimming",),
    "crunch": ("crunch/crossed_arms_crunch", "crunch/mcgill_curl_up", "crunch/pilates_crunch"),
    "crunch_inverse": ("crunch/cross_leg_reverse_crunch", "crunch/incline_reverse_crunch",
        "crunch/reverse_crunch_on_a_bench", "crunch/single_leg_reverse_crunch", "sit_up/reverse_curl_up"),
    "releve_jambes": ("crunch/leg_levers",),
    "curl:halteres": ("curl/dumbbell_biceps_curl_with_static_hold", "curl/incline_dumbbell_biceps_curl",
        "curl/seated_dumbbell_biceps_curl", "curl/seated_reverse_dumbbell_curl",
        "curl/standing_dumbbell_biceps_curl", "curl/cross_body_dumbbell_hammer_curl", "curl/decline_hammer_curl",
        "curl/static_curl"),
    "curl_alterne:halteres": ("curl/alternating_dumbbell_biceps_curl_on_swiss_ball",
        "curl/alternating_incline_dumbbell_biceps_curl", "curl/seated_alternating_dumbbell_biceps_curl"),
    "curl:barre": ("curl/close_grip_ez_bar_biceps_curl", "curl/reverse_ez_bar_curl",
        "curl/reverse_grip_barbell_biceps_curl", "curl/standing_ez_bar_biceps_curl",
        "curl/wide_grip_ez_bar_biceps_curl"),
    "curl:kb": ("curl/kettlebell_biceps_curl",),
    "triceps_nuque": ("curl/swiss_ball_dumbbell_overhead_triceps_extension",
        "triceps_extension/cable_overhead_triceps_extension", "triceps_extension/ez_bar_overhead_triceps_extension",
        "triceps_extension/seated_barbell_overhead_triceps_extension",
        "triceps_extension/seated_dumbbell_overhead_triceps_extension",
        "triceps_extension/seated_ez_bar_overhead_triceps_extension",
        "triceps_extension/single_arm_dumbbell_overhead_triceps_extension",
        "triceps_extension/swiss_ball_ez_bar_overhead_triceps_extension"),
    "rowing_un_bras": ("row/kettlebell_row", "row/single_arm_neutral_grip_dumbbell_row",
        "row/single_arm_neutral_grip_dumbbell_row_and_rotation"),
    "rowing_barre:halteres": ("row/alternating_dumbbell_row", "row/neutral_grip_alternating_dumbbell_row",
        "row/one_legged_dumbbell_row"),
    "rowing_barre:barre": ("row/row",),
    "rowing_inverse": ("row/elevated_feet_inverted_row", "row/inverted_row_with_feet_on_swiss_ball",
        "row/modified_inverted_row", "row/single_arm_inverted_row", "row/suspended_inverted_row",
        "row/decline_ring_row", "row/elevated_ring_row", "row/ring_row", "row/trx_inverted_row"),
    "rowing_assis": ("row/seated_cable_row", "row/wide_grip_seated_cable_row", "row/seated_underhand_grip_cable_row",
        "row/underhand_grip_cable_row"),
    "tirage_elastique": ("row/cable_row_standing", "row/single_arm_cable_row",
        "row/single_arm_cable_row_and_rotation"),
    "developpe_couche:halteres": ("bench_press/decline_dumbbell_bench_press",
        "bench_press/incline_dumbbell_bench_press", "bench_press/neutral_grip_dumbbell_bench_press",
        "bench_press/neutral_grip_dumbbell_incline_bench_press", "bench_press/single_arm_dumbbell_bench_press",
        "bench_press/alternating_dumbbell_chest_press"),
    "developpe_couche:barre": ("bench_press/close_grip_barbell_bench_press",
        "bench_press/incline_barbell_bench_press", "bench_press/incline_smith_machine_bench_press",
        "bench_press/isometric_barbell_bench_press", "bench_press/reverse_grip_barbell_bench_press",
        "bench_press/reverse_grip_incline_bench_press", "bench_press/smith_machine_bench_press",
        "bench_press/wide_grip_barbell_bench_press"),
    "developpe_couche:kb": ("bench_press/kettlebell_chest_press",),
    "barre_front:barre": ("triceps_extension/incline_ez_bar_lying_triceps_extension",
        "triceps_extension/lying_ez_bar_triceps_extension",
        "triceps_extension/swiss_ball_ez_bar_lying_triceps_extension"),
    "barre_front:halteres": ("triceps_extension/static_lying_triceps_extension",
        "triceps_extension/swiss_ball_dumbbell_lying_triceps_extension",
        "triceps_extension/cable_lying_triceps_extension"),
    "triceps_elastique": ("triceps_extension/triceps_pressdown", "triceps_extension/reverse_grip_triceps_pressdown"),
    "kickback_triceps": ("triceps_extension/cable_kickback",),
    "dips": ("triceps_extension/incline_dip", "triceps_extension/single_leg_dip"),
    "dips_barres": ("triceps_extension/suspended_dip",),
}
# Pour le coureur : hanches, arrière de la cuisse, appuis, chevilles, étirements (et leurs variantes)
ANIMATIONS_COUREUR: dict[str, tuple[str, ...]] = {
    "pigeon": ("warm_up/stretch_pigeon_pose",),
    "etirement_fessiers": ("warm_up/glutes_stretch", "warm_up/stretch_lying_piriformis"),
    "etirement_bandelette": ("warm_up/stretch_standing_it_band",),
    "papillon": ("warm_up/stretch_butterfly",),
    "fire_hydrant": ("hip_stability/fire_hydrant_kicks", "banded_exercises/fire_hydrant"),
    "clamshell": ("hip_raise/clams", "banded_exercises/clam_shells"),
    "abduction_debout": ("hip_stability/standing_hip_abduction", "hip_stability/standing_cable_hip_abduction",
        "banded_exercises/leg_abduction"),
    "adduction_debout": ("hip_stability/standing_adduction", "hip_stability/sliding_hip_adduction",
        "banded_exercises/leg_adduction"),
    "extension_hanche_debout": ("hip_stability/standing_rear_leg_raise", "banded_exercises/hip_extension"),
    "extension_hanche_4p": ("hip_stability/quadruped_hip_extension", "leg_raise/quadruped_leg_raise"),
    "leg_curl_ventre": ("leg_curl/leg_curl", "banded_exercises/hamstring_curls"),
    "pont_marche": ("hip_raise/marching_hip_raise", "hip_raise/marching_hip_raise_with_feet_on_a_swiss_ball"),
    "saut_etoile": ("plyo/star_jump_squats",),
    "squat_ecart": ("plyo/squat_jumps_in_and_out", "cardio/squat_jacks"),
    "bonds_lateraux": ("plyo/lateral_leap_and_hop", "plyo/lateral_plyo_squats"),
    "corde": ("cardio/jump_rope",),
    "mobilite_cheville": ("warm_up/ankle_circles", "warm_up/three_way_ankle_mobilization", "warm_up/ankle_stretch",
        "warm_up/ankle_dorsiflexion_with_band"),
    "pont": ("hip_raise/hip_raise_with_feet_on_swiss_ball", "hip_raise/hip_raise_with_head_on_bosu_ball",
        "hip_raise/hip_raise_with_head_on_swiss_ball", "hip_raise/hip_raise_with_knee_squeeze",
        "hip_raise/clam_bridge"),
    "pont_une_jambe": ("hip_raise/single_leg_hip_raise_with_foot_on_bench",
        "hip_raise/single_leg_hip_raise_with_foot_on_bosu_ball",
        "hip_raise/single_leg_hip_raise_with_foot_on_foam_roller",
        "hip_raise/single_leg_hip_raise_with_foot_on_medicine_ball",
        "hip_raise/single_leg_hip_raise_with_head_on_bosu_ball"),
    "leg_curl_ballon": ("hip_raise/single_leg_swiss_ball_hip_raise_and_leg_curl",),
    "abduction_cote": ("hip_raise/leg_lift", "hip_raise/leg_lift_in_external_rotation"),
    "bird_dog": ("hip_stability/quadruped", "hyperextension/kneeling_superman",
        "hyperextension/swiss_ball_opposite_arm_and_leg_lift"),
    "mollets": ("calf_raise/3_way_calf_raise", "calf_raise/donkey_calf_raise"),
    "mollets:halteres": ("calf_raise/3_way_weighted_calf_raise",),
    "mollets_une_jambe": ("calf_raise/3_way_single_leg_calf_raise", "calf_raise/single_leg_donkey_calf_raise"),
    "mollets_une_jambe:halteres": ("calf_raise/3_way_weighted_single_leg_calf_raise",),
    "squat_saute": ("plyo/barbell_jump_squat", "plyo/isometric_explosive_body_weight_jump_squat"),
    "box_jump": ("plyo/squat_jump_onto_box", "plyo/box_jump_overs", "plyo/depth_jump"),
    "pas_chasses": ("plyo/lateral_slide",),
    "fente_sautee": ("cardio/split_jacks",),
    "releve_jambes": ("leg_raise/leg_lowering_drill", "leg_raise/single_leg_lowering_drill",
        "leg_raise/medicine_ball_leg_drops", "leg_raise/kettlebell_leg_raises"),
    "releve_jambes_suspendu": ("leg_raise/hanging_single_leg_raise",),
    "superman": ("hyperextension/back_extension_with_opposite_arm_and_leg_reach",
        "hyperextension/superman_on_swiss_ball"),
    "extensions_lombaires": ("hyperextension/single_leg_back_extension", "hyperextension/static_back_extension",
        "hyperextension/swiss_ball_back_extension", "hyperextension/swiss_ball_hyperextension"),
    "mountain_climber": ("hyperextension/plank_knee_tucks",),
    "releve_genoux_suspendu": ("hyperextension/knee_raises",),
    "fente_avant:haut": ("hyperextension/overhead_lunge_with_medicine_ball",),
    "tirage_elastique": ("hyperextension/one_arm_row_with_band",),
    "leg_curl_glisse": ("leg_curl/single_leg_sliding_leg_curl",),
    "good_morning:barre": ("leg_curl/zercher_good_morning", "leg_curl/single_leg_barbell_good_morning"),
    "kb_swing": ("hip_swing/single_arm_kettlebell_swing", "hip_swing/single_arm_dumbbell_swing",
        "hip_swing/one_arm_swing"),
    "burpee": ("total_body/one_arm_burpee", "total_body/barbell_burpee", "total_body/lateral_barbell_burpee"),
    "genou_poitrine_debout": ("warm_up/walking_leg_cradles",),
}
for _anim, _refs in (*ANIMATIONS_VARIANTES.items(), *ANIMATIONS_COUREUR.items()):
    ANIMATIONS[_anim] = (*ANIMATIONS.get(_anim, ()), *_refs)
# Le contrôle nom / dessin : chaque exercice montre ce que dit son nom. Une variante dont le matériel se dessine
# (élastique, poulie, médecine-ball, un seul haltère, kettlebell, barre, swiss ball, Bosu, rouleau, sangles, banc
# incliné, assis, à un bras, sur une jambe) reçoit son animation et sa charge ; celle que le dessin ne peut pas montrer
# (une rotation du buste, un déplacement de côté, vus de profil) n'a pas d'animation (None) plutôt qu'une fausse.
ANIMATIONS_CORRIGEES: dict[str, str | None] = {
    "triceps_extension/incline_dip": None,
    "hip_stability/band_side_lying_leg_raise": "abduction_cote:elastique",
    "banded_exercises/leg_abduction": "abduction_debout:elastique",
    "hip_stability/standing_cable_hip_abduction": "abduction_debout:poulie",
    "banded_exercises/leg_adduction": "adduction_debout:elastique",
    "triceps_extension/cable_lying_triceps_extension": "barre_front:poulie",
    "banded_exercises/clam_shells": "clamshell:elastique",
    "banded_exercises/reverse_crunch": "crunch_inverse:elastique",
    "banded_exercises/bicycle_crunch": "crunch_velo:elastique",
    "banded_exercises/curl": "curl:elastique",
    "curl/cable_biceps_curl": "curl:poulie",
    "curl/cable_hammer_curl": "curl:poulie",
    "banded_exercises/deadbug": "dead_bug:elastique",
    "banded_exercises/donkey_kick": "donkey_kick:elastique",
    "banded_exercises/front_raise": "elevation_frontale:elastique",
    "banded_exercises/shoulder_flexion_to_90_degrees": "elevation_frontale:elastique",
    "banded_exercises/lateral_raise": "elevation_laterale:elastique",
    "banded_exercises/shoulder_abduction": "elevation_laterale:elastique",
    "banded_exercises/hip_extension": "extension_hanche_debout:elastique",
    "lunge/offset_dumbbell_reverse_lunge": "fente_arriere:haltere",
    "banded_exercises/lunge": "fente_avant:elastique",
    "lunge/offset_dumbbell_lunge": "fente_avant:haltere",
    "hyperextension/overhead_lunge_with_medicine_ball": "fente_avant:medecine_haut",
    "lunge/barbell_side_lunge": "fente_laterale:barre",
    "lunge/dumbbell_side_lunge": "fente_laterale:halteres",
    "banded_exercises/fire_hydrant": "fire_hydrant:elastique",
    "banded_exercises/back_extension": "good_morning:elastique",
    "leg_curl/band_good_morning": "good_morning:elastique",
    "banded_exercises/jumping_jack": "jumping_jacks:elastique",
    "banded_exercises/tricep_kickback": "kickback_triceps:elastique",
    "triceps_extension/cable_kickback": "kickback_triceps:poulie",
    "banded_exercises/hamstring_curls": "leg_curl_ventre:elastique",
    "warm_up/ankle_dorsiflexion_with_band": "flexion_tibiale",
    "banded_exercises/calf_raises": "mollets:elastique",
    "banded_exercises/plank": "planche:elastique",
    "banded_exercises/high_plank_leg_lifts": "planche_jambe_levee:elastique",
    "banded_exercises/side_plank_leg_lifts": "planche_laterale:elastique",
    "banded_exercises/push_ups": "pompes:elastique",
    "banded_exercises/glute_bridge": "pont:elastique",
    "sit_up/kettlebell_sit_up": "releve_buste:kb",
    "sit_up/medicine_ball_sit_up": "releve_buste:medecine",
    "leg_raise/kettlebell_leg_raises": "releve_jambes:kb",
    "leg_raise/medicine_ball_leg_drops": "releve_jambes:medecine",
    "core/barbell_rollout": "roue_abdos:barre",
    "row/kettlebell_row": "rowing_un_bras:kb",
    "banded_exercises/deadlift": "sdt:elastique",
    "deadlift/one_arm_one_leg_deadlift": "sdt_une_jambe:haltere",
    "squat/squats_with_band": "squat:elastique",
    "squat/medicine_ball_squat": "squat:medecine",
    "plyo/barbell_jump_squat": "squat_saute:barre",
    "banded_exercises/squat_to_press": "thruster:elastique",
    "row/cable_row_standing": "tirage_elastique:poulie",
    "banded_exercises/upright_row": "tirage_menton:elastique",
    "banded_exercises/latpull": "tirage_vertical:elastique",
    "pull_up/banded_pull_ups": "tractions:elastique",
    "triceps_extension/reverse_grip_triceps_pressdown": "triceps_elastique:poulie",
    "triceps_extension/triceps_pressdown": "triceps_elastique:poulie",
    "triceps_extension/ez_bar_overhead_triceps_extension": "triceps_nuque:barre",
    "triceps_extension/cable_overhead_triceps_extension": "triceps_nuque:poulie",
    "sit_up/medicine_ball_alternating_v_up": "v_up:medecine",
    "sit_up/medicine_ball_v_up": "v_up:medecine",
    "bench_press/decline_dumbbell_bench_press": "developpe_decline:halteres",
    "bench_press/incline_barbell_bench_press": "developpe_incline:barre",
    "bench_press/incline_dumbbell_bench_press": "developpe_incline:halteres",
    "bench_press/incline_smith_machine_bench_press": "developpe_incline:barre",
    "bench_press/neutral_grip_dumbbell_incline_bench_press": "developpe_incline:halteres",
    "bench_press/reverse_grip_incline_bench_press": "developpe_incline:barre",
    "bench_press/single_arm_dumbbell_bench_press": "developpe_couche_un_bras:haltere",
    "core/swiss_ball_rollout": "rollout_swiss",
    "crunch/incline_reverse_crunch": "crunch_inverse_incline",
    "crunch/reverse_crunch_on_a_bench": "crunch_inverse_banc",
    "crunch/single_leg_reverse_crunch": "crunch_inverse_une_jambe",
    "curl/alternating_dumbbell_biceps_curl_on_swiss_ball": "curl_swiss_alterne:halteres",
    "curl/alternating_incline_dumbbell_biceps_curl": "curl_incline_alterne:halteres",
    "curl/decline_hammer_curl": None,
    "curl/incline_dumbbell_biceps_curl": "curl_incline:halteres",
    "curl/seated_alternating_dumbbell_biceps_curl": "curl_assis_alterne:halteres",
    "curl/seated_dumbbell_biceps_curl": "curl_assis:halteres",
    "curl/seated_reverse_dumbbell_curl": "curl_assis:halteres",
    "curl/swiss_ball_dumbbell_overhead_triceps_extension": "triceps_nuque_swiss",
    "hip_raise/hip_raise_with_feet_on_swiss_ball": "pont_swiss_pieds",
    "hip_raise/hip_raise_with_head_on_bosu_ball": "pont_tete_bosu",
    "hip_raise/hip_raise_with_head_on_swiss_ball": "pont_tete_swiss",
    "hip_raise/leg_lift_in_external_rotation": None,
    "hip_raise/marching_hip_raise_with_feet_on_a_swiss_ball": "pont_swiss_marche",
    "hip_raise/single_leg_hip_raise_with_foot_on_bench": "pont_une_jambe_banc",
    "hip_raise/single_leg_hip_raise_with_foot_on_bosu_ball": "pont_une_jambe_bosu",
    "hip_raise/single_leg_hip_raise_with_foot_on_foam_roller": "pont_une_jambe_rouleau",
    "hip_raise/single_leg_hip_raise_with_foot_on_medicine_ball": "pont_une_jambe_medecine",
    "hip_raise/single_leg_hip_raise_with_head_on_bosu_ball": "pont_une_jambe_tete_bosu",
    "hip_raise/single_leg_swiss_ball_hip_raise_and_leg_curl": "leg_curl_ballon_une_jambe",
    "hip_swing/one_arm_swing": "kb_swing_un_bras",
    "hip_swing/single_arm_dumbbell_swing": "kb_swing_un_bras:haltere",
    "hip_swing/single_arm_kettlebell_swing": "kb_swing_un_bras",
    "hyperextension/one_arm_row_with_band": "tirage_un_bras",
    "hyperextension/single_leg_back_extension": "extension_lombaire_une_jambe",
    "hyperextension/superman_on_swiss_ball": "superman_swiss",
    "hyperextension/swiss_ball_back_extension": "extension_swiss",
    "hyperextension/swiss_ball_hyperextension": "extension_swiss",
    "hyperextension/swiss_ball_opposite_arm_and_leg_lift": "bird_dog_swiss",
    "lateral_raise/ring_dip": "dips_anneaux",
    "leg_curl/single_leg_barbell_good_morning": "good_morning_une_jambe:barre",
    "leg_curl/single_leg_sliding_leg_curl": "leg_curl_glisse_une_jambe",
    "leg_raise/hanging_single_leg_raise": "releve_jambe_suspendu_une",
    "leg_raise/single_leg_lowering_drill": "descente_une_jambe",
    "lunge/barbell_box_lunge": "fente_box:barre",
    "lunge/dumbbell_box_lunge": "fente_box:halteres",
    "lunge/dumbbell_lunge_and_rotation": None,
    "lunge/overhead_lunge_with_rotation": None,
    "lunge/reverse_barbell_box_lunge": "fente_box_inverse:barre",
    "lunge/reverse_box_lunge": "fente_box_inverse",
    "lunge/reverse_dumbbell_box_lunge": "fente_box_inverse:halteres",
    "lunge/reverse_sliding_box_lunge": "fente_box_inverse",
    "plank/medicine_ball_mountain_climber": "mc_medecine",
    "plank/mountain_climber_with_feet_on_bosu_ball": "mc_bosu",
    "plank/mountain_climber_with_hands_on_bench": "mc_banc",
    "plank/mountain_climber_with_hands_on_swiss_ball": "mc_swiss",
    "plank/plank_knee_twist": None,
    "plank/side_plank_with_elbow_on_bosu_ball": "planche_laterale_bosu",
    "plank/side_plank_with_feet_on_bench": "planche_laterale_banc",
    "plank/single_leg_elevated_feet_plank": "planche_pieds_sureleves_une",
    "plank/single_leg_side_plank": "planche_laterale_une_jambe",
    "plank/swiss_ball_plank": "planche_swiss",
    "plank/swiss_ball_plank_leg_lift": "planche_swiss_jambe",
    "plank/swiss_ball_plank_leg_lift_and_hold": "planche_swiss_jambe",
    "plank/swiss_ball_side_plank": "planche_laterale_swiss",
    "push_up/bosu_ball_push_up": "pompe_bosu",
    "push_up/close_grip_medicine_ball_push_up": "pompe_medecine",
    "push_up/feet_elevated_side_to_side_push_up": None,
    "push_up/medicine_ball_push_up": "pompe_medecine",
    "push_up/one_arm_push_up": "pompe_un_bras",
    "push_up/push_up_and_row": "pompe_rowing",
    "push_up/push_up_with_feet_on_swiss_ball": "pompe_pieds_swiss",
    "push_up/ring_push_up": "pompe_sangles",
    "push_up/single_arm_medicine_ball_push_up": "pompe_un_bras_medecine",
    "push_up/suspended_push_up": "pompe_sangles",
    "push_up/swiss_ball_push_up": "pompe_swiss",
    "row/decline_ring_row": "rowing_anneaux_pieds",
    "row/elevated_feet_inverted_row": "rowing_inverse_banc",
    "row/elevated_ring_row": "rowing_anneaux_pieds",
    "row/inverted_row_with_feet_on_swiss_ball": "rowing_inverse_swiss",
    "row/one_legged_dumbbell_row": "rowing_une_jambe:halteres",
    "row/ring_row": "rowing_anneaux",
    "row/single_arm_cable_row": "tirage_un_bras:poulie",
    "row/single_arm_cable_row_and_rotation": None,
    "row/single_arm_inverted_row": "rowing_inverse_un_bras",
    "row/single_arm_neutral_grip_dumbbell_row_and_rotation": None,
    "row/suspended_inverted_row": "rowing_anneaux",
    "row/trx_inverted_row": "rowing_anneaux",
    "sit_up/one_arm_full_sit_up": "releve_buste_un_bras",
    "squat/barbell_box_squat": "box_squat:barre",
    "squat/dumbbell_overhead_squat_single_arm": "squat_un_bras_haut:haltere",
    "squat/single_leg_bench_squat": "pistol_banc",
    "squat/sumo_squat_with_rotation": None,
    "squat/swiss_ball_body_weight_wall_squat": "chaise_swiss",
    "squat/wall_ball": "wall_ball",
    "total_body/barbell_burpee": "burpee_barre",
    "total_body/lateral_barbell_burpee": "burpee_barre",
    "total_body/one_arm_burpee": "burpee_un_bras",
    "triceps_extension/incline_ez_bar_lying_triceps_extension": "barre_front_incline:barre",
    "triceps_extension/seated_barbell_overhead_triceps_extension": "triceps_nuque_assis:barre",
    "triceps_extension/seated_dumbbell_overhead_triceps_extension": "triceps_nuque_assis",
    "triceps_extension/seated_ez_bar_overhead_triceps_extension": "triceps_nuque_assis:barre",
    "triceps_extension/single_leg_dip": "dips_une_jambe",
    "triceps_extension/suspended_dip": "dips_anneaux",
    "triceps_extension/swiss_ball_dumbbell_lying_triceps_extension": "barre_front_swiss:halteres",
    "triceps_extension/swiss_ball_ez_bar_lying_triceps_extension": "barre_front_swiss:barre",
    "triceps_extension/swiss_ball_ez_bar_overhead_triceps_extension": "triceps_nuque_swiss:barre",
}
for _ref, _anim in ANIMATIONS_CORRIGEES.items():
    for _key in list(ANIMATIONS):
        ANIMATIONS[_key] = tuple(r for r in ANIMATIONS[_key] if r.lower() != _ref.lower())
    if _anim:
        ANIMATIONS[_anim] = (*ANIMATIONS.get(_anim, ()), _ref)
ANIMATIONS = {key: refs for key, refs in ANIMATIONS.items() if refs}
ANIM_OF = {ref.lower(): anim for anim, refs in ANIMATIONS.items() for ref in refs}


def anim_of(key: str | None, label: str | None) -> str | None:
    if label in SHARED_KEY:
        return ANIM_OF.get(label.lower())
    return ANIM_OF.get((key or "").lower()) or ANIM_OF.get((label or "").lower())


def _entry(category: str, name: str, label: str) -> dict[str, Any]:
    info = renfo.chain_info(category, name)
    return {"cle": f"{category}/{name}", "nom": label, "categorie": category,
            "muscles": renfo.exercise_muscles(category, name),
            "famille": info["famille"] if info else None, "chaine": info["chaine"] if info else None,
            "materiel": [sorted(g) for g in gear_needs(category, name)], "niveau": _level(category, name),
            "reps": default_dose(category, name), "series": 3, "conseille": False,
            "mobilite": category in renfo.LIGHT, "eviter": avoid_tags(category, name, label),
            "anim": anim_of(f"{category}/{name}", label)}


@lru_cache(maxsize=1)
def catalogue() -> tuple[dict, ...]:
    """Tous les exercices : les conseillés de Foulée d'abord, puis ceux de Garmin (un seul par nom français)."""
    out: list[dict] = []
    names: set[str] = set()
    keys: set[str] = set()
    for family, exercises in renfo.EXERCISE_LIBRARY.items():
        for index, (label, gear_text, dosage, cue) in enumerate(exercises):
            key = LIBRARY_KEYS.get(label)
            category, _, name = (key or "").partition("/")
            muscles = LIBRARY_MUSCLES.get(label) or (renfo.exercise_muscles(category, name) if key
                                                     and category not in renfo.LIGHT else renfo.text_muscles(label))
            series, reps = _dose(dosage)
            out.append({"cle": key, "nom": label, "categorie": category or None, "muscles": dict(muscles),
                        "famille": family, "chaine": renfo.CHAIN_FAMILIES[family][1],
                        "materiel": [sorted(g) for g in renfo.EXERCISE_GEAR.get(label, [])],
                        "materiel_texte": gear_text, "niveau": LIBRARY_LEVEL.get(label, 1 if index == 0 else 2),
                        "reps": reps, "series": series, "conseille": True, "consigne": cue, "mobilite": False,
                        "eviter": avoid_tags(category or None, name or None, label), "anim": anim_of(key, label),
                        "cle_partagee": label in SHARED_KEY})
            names.add(label.lower())
            if key and label not in SHARED_KEY:
                keys.add(key)
    for category, exercise_names in _profile_names().items():
        if category in SKIP_CATEGORIES:
            continue
        for name in exercise_names:
            if name.startswith("weighted_") or "wheelchair" in name or f"{category}/{name}" in keys:
                continue
            label = renfo._translate(name)
            if not label:
                continue
            suffix = CATEGORY_SUFFIX.get(category)
            if suffix and suffix.split()[-1] not in label.lower():
                label = f"{label} {suffix}"
            if label.lower() in names:
                continue
            names.add(label.lower())
            out.append(_entry(category, name, label))
    return tuple(out)


def _dose(dosage: str) -> tuple[int, str]:
    from .renfo_seances import parse_dosage

    return parse_dosage(dosage)


def by_key(key: str | None) -> dict | None:
    if not key:
        return None
    return next((e for e in catalogue() if e["cle"] == key and not e.get("cle_partagee")), None)


def entry_of(key: str | None, label: str | None) -> dict | None:
    """L'exercice d'une ligne de séance : par sa clé Garmin, sinon par son nom. Le nom passe devant quand il désigne un exercice
    de cette même clé : deux exercices peuvent s'afficher pareil sur la montre (``SHARED_KEY``)."""
    named = by_name(label)
    if named and key and named["cle"] == key:
        return named
    return by_key(key) or named


def by_name(label: str | None) -> dict | None:
    low = (label or "").strip().lower()
    return next((e for e in catalogue() if e["nom"].lower() == low), None) if low else None


def fits(entry: dict, gear: list[str] | None) -> bool:
    return renfo.gear_ok([set(g) for g in entry["materiel"]], gear)


def public(gear: list[str] | None = None) -> list[dict]:
    """Le catalogue tel que l'Atelier le reçoit, avec « possible » selon le matériel des réglages."""
    return [{**e, "possible": fits(e, gear)} for e in catalogue()]


def allowed(entry: dict, conf: dict) -> bool:
    """Ni un mouvement à éviter, ni un exercice écarté (Réglages → Renfo)."""
    if set(entry["eviter"]) & set(conf.get("eviter") or []):
        return False
    excluded = {x.lower() for x in conf.get("exclus") or []}
    return not (not entry.get("cle_partagee") and (entry["cle"] or "").lower() in excluded or entry["nom"].lower() in excluded)


def _similarity(a: dict, b: dict) -> float:
    """Les muscles en commun (pondérés), de 0 à 1."""
    keys = set(a["muscles"]) | set(b["muscles"])
    if not keys:
        return 0.0
    shared = sum(min(a["muscles"].get(k, 0), b["muscles"].get(k, 0)) for k in keys)
    total = sum(max(a["muscles"].get(k, 0), b["muscles"].get(k, 0)) for k in keys)
    return shared / total if total else 0.0


def alternatives(label: str, key: str | None, settings: dict | None = None, limit: int = 8,
                 harder: bool = False) -> list[dict]:
    """Des exercices pour remplacer celui-ci : même famille de mouvement, les mêmes muscles d'abord, faisables avec
    son matériel, sans ce qu'on évite ; les conseillés et ceux de son niveau en tête. ``harder`` : seulement des
    variantes plus dures, qui travaillent les mêmes muscles."""
    conf = renfo.settings_of(settings)
    entry = entry_of(key, label)
    if entry is None:
        return []
    level = {"debutant": 1, "intermediaire": 2, "confirme": 3}[conf["niveau"]]
    pool = [e for e in catalogue() if e is not entry and not e["mobilite"] and e["famille"] == entry["famille"]
            and e["nom"].lower() != entry["nom"].lower() and fits(e, conf["materiel"]) and allowed(e, conf)
            and (not harder or (e["niveau"] > entry["niveau"] and _similarity(entry, e) >= 0.5))]
    # une variante plus dure d'un exercice sans matériel : sans matériel aussi, d'abord
    bare = 0.8 if harder and not entry["materiel"] else 0.0
    ranked = sorted(pool, key=lambda e: -(_similarity(entry, e) * 3 + (0.6 if e["conseille"] else 0)
                                          - abs(e["niveau"] - level) * 0.4 + (0.3 if e["materiel"] else 0)
                                          + (bare if not e["materiel"] else 0)))
    out = []
    for e in ranked:
        if len(out) >= limit:
            break
        if not any(_same_move(e, x) for x in out):
            out.append({**e, "proche": round(_similarity(entry, e), 2),
                        "plus_dur": e["niveau"] > entry["niveau"], "plus_facile": e["niveau"] < entry["niveau"]})
    return out


# ------------------------------------------------------------------ proposer une séance
FOCUS: dict[str, tuple[str, str, list[str]]] = {  # clé → (nom, pour quoi, familles dans l'ordre)
    "coureur": ("Renfo du coureur", "L'essentiel pour courir : arrière d'abord, cuisses, mollets, gainage.",
                ["hanche", "genou", "mollets", "lombaires", "abdos", "m:abducteurs", "tirage", "hanche", "releveurs",
                 "genou"]),
    "arriere": ("Chaîne postérieure", "Fessiers, ischios, dos et mollets : ce qui manque souvent aux coureurs.",
                ["hanche", "tirage", "lombaires", "mollets", "hanche", "tirage", "lombaires", "hanche"]),
    "bas": ("Bas du corps", "Cuisses, fessiers, mollets et hanches.",
            ["genou", "hanche", "mollets", "m:abducteurs", "genou", "hanche", "m:adducteurs", "mollets"]),
    "gainage": ("Gainage", "Le tronc, devant, derrière et sur les côtés.",
                ["abdos", "lombaires", "m:obliques", "abdos", "lombaires", "m:obliques", "abdos", "lombaires"]),
    "haut": ("Haut du corps", "Dos, épaules, pectoraux et bras, pour la posture.",
             ["tirage", "poussee", "tirage", "abdos", "triceps", "biceps", "poussee", "tirage"]),
    "complet": ("Corps entier", "Un peu de tout, en équilibre.",
                ["genou", "tirage", "hanche", "poussee", "abdos", "lombaires", "mollets", "m:obliques", "hanche",
                 "tirage"]),
    "pieds": ("Pieds, chevilles et mollets", "Tendon d'Achille, releveurs et équilibre : la prévention.",
              ["mollets", "releveurs", "mollets", "m:abducteurs", "genou", "mollets"]),
}
DURATIONS = (15, 20, 30, 45, 60)
SHORT = 30                 # en dessous, une séance proposée va à l'essentiel : deux séries, et pas d'étirements
FEWEST, MOST = 3, 10       # exercices dans une séance proposée
WARMUP_S = STRETCH_S = 300


def with_anim(session: dict | None) -> dict | None:
    """Une séance de renfo avec le dessin de chaque exercice (vignette, animation) et ses muscles, pour une page qui n'a pas le
    catalogue sous la main."""
    if not session:
        return None
    out = []
    for e in session.get("exercices") or []:
        entry = entry_of(e.get("garmin"), e.get("nom")) or {}      # par son nom seul, quand la clé de Garmin n'a pas suivi
        out.append({**e, "anim": anim_of(e.get("garmin"), e.get("nom")) or entry.get("anim"), "muscles": entry.get("muscles") or {}})
    return {**session, "exercices": out}


SIDE_S = 10   # le temps de passer d'une jambe à l'autre


def seconds_of(exercise: dict, sets: int | None = None) -> int:
    """Le temps d'un exercice : 40 s par série (ou la durée écrite), des deux côtés s'il se fait un côté à la fois, la
    récup entre les séries, et 30 s pour passer au suivant. La même règle que l'Atelier à l'écran (atelier.js)."""
    reps = str(exercise.get("reps") or "")
    held = re.match(r"(\d+)(?:\s*à\s*\d+)?\s*s\b", reps, re.I)
    once = int(held.group(1)) if held else 40
    if re.search(r"par (jambe|côté|bras|pied|main)", reps, re.I):
        once = 2 * once + SIDE_S
    sets = sets or int(exercise.get("series") or 1)
    return sets * once + max(0, sets - 1) * int(exercise.get("recup_s") or 0) + 30


def minutes_of(session: dict) -> int:
    """La durée d'une séance entière, échauffement et étirements compris."""
    total = (WARMUP_S if session.get("echauffement") else 0) + (STRETCH_S if session.get("etirements") else 0)
    return round((total + sum(seconds_of(e) for e in session["exercices"])) / 60)


def suggest(focus: str, minutes: int, settings: dict | None = None, seed: int | None = None,
            muscle: str | None = None) -> dict:
    """Une séance faite avec le matériel des réglages (au poids du corps sans matériel), au niveau des réglages. Elle
    dure ce qu'on a demandé, échauffement et étirements compris.
    ``seed`` change le tirage (« Une autre proposition ») ; ``muscle`` : tous les exercices pour ce muscle."""
    conf = renfo.settings_of(settings)
    gear = conf["materiel"]
    level = {"debutant": 1, "intermediaire": 2, "confirme": 3}[conf["niveau"]]
    series = renfo.LEVELS[conf["niveau"]][1]
    focus = focus if focus in FOCUS else "coureur"
    minutes = min(DURATIONS, key=lambda d: abs(d - int(minutes or 20)))
    warm, stretch = conf["echauffement"], conf["etirements"] and minutes >= SHORT
    # quatre ou cinq exercices en deux séries travaillent tout ce qu'il faut ; deux exercices en quatre séries, non
    cuts = [text for text, cut in (("2 séries par exercice", series > 2), ("sans étirements", conf["etirements"])) if cut]
    if minutes < SHORT:
        series = 2
    budget = minutes * 60 - (WARMUP_S if warm else 0) - (STRETCH_S if stretch else 0)
    rng = random.Random(seed)
    pool = [e for e in catalogue() if not e["mobilite"] and e["famille"] and fits(e, gear) and allowed(e, conf)
            and e["niveau"] <= max(level, 1) + (1 if level >= 2 else 0)]
    if muscle in renfo.MUSCLE_LABELS:
        pool = [e for e in pool if e["muscles"].get(muscle, 0) >= renfo.P]
        title, why = f"Pour les {renfo.MUSCLE_LABELS[muscle].lower()}", "Tous les exercices visent ce muscle."
        order = [None]
    else:
        title, why, order = FOCUS[focus]
    luck = {id(e): rng.random() * 1.5 for e in pool}

    def score(e: dict) -> float:
        value = luck[id(e)]
        if e["conseille"]:
            value += 2.5
        if gear and e["materiel"]:
            value += 1.2  # le matériel déclaré sert à quelque chose
        value -= abs(e["niveau"] - level) * 0.8
        return value

    rest = conf["recup_s"]

    def fill(sets: int) -> tuple[list[dict], int, bool]:
        """Les exercices qui remplissent le temps (dans l'ordre des familles : l'essentiel d'abord), le temps pris, et
        si le temps demandé est rempli."""
        chosen, exercises, total = [], [], 0
        for i in range(MOST + len(order)):
            options = [e for e in pool if _slot_ok(e, order[i % len(order)]) and e not in chosen
                       and not any(_same_move(e, c) for c in chosen)]
            if not options:
                continue
            e = max(options, key=score)
            row = {"nom": e["nom"], "series": sets, "reps": e["reps"],
                   "recup_s": min(30, rest) if re.search(r"\bs\b", e["reps"]) else rest,
                   **({"garmin": e["cle"]} if e["cle"] else {})}
            cost = seconds_of(row)
            if len(exercises) >= FEWEST and total + cost / 2 > budget:
                return exercises, total, True
            if len(exercises) == MOST:
                break
            chosen.append(e)
            exercises.append(row)
            total += cost
        return exercises, total, total >= budget - 120

    exercises, total, full = fill(series)
    while series > 2 and len(exercises) == FEWEST and total > budget + 120:  # trop long avec trois exercices déjà
        series -= 1
        exercises, total, full = fill(series)
    if not full and series < 4:  # plus assez d'exercices différents pour remplir le temps : une série de plus
        exercises, total, full = fill(series + 1)
    # l'arrière d'abord, quand on est frais (Réglages → Renfo, conseils)
    exercises.sort(key=lambda x: 0 if (by_name(x["nom"]) or {}).get("chaine") == "arriere" else 1)
    gear_text = ("au poids du corps" if gear == [] else "avec ton matériel" if gear else "avec tout le matériel")
    out = {"titre": title, "consigne": f"{why} Proposée {gear_text}.", "exercices": exercises, "focus": focus,
           "echauffement": warm, "etirements": stretch}
    real = minutes_of(out)
    if real < minutes - 5:  # le nom dit la vraie durée, pas celle qu'on n'a pas pu tenir
        out["consigne"] += f" Plus courte que {minutes} min : pas assez d'exercices différents pour ce choix."
    elif minutes < SHORT and cuts:
        out["consigne"] += f" Pour tenir en {minutes} min : {', '.join(cuts)}."
    return {**out, "titre": f"{title} · {real if real < minutes - 5 else minutes} min", "duree_min": real}


def _slot_ok(entry: dict, slot: str | None) -> bool:
    """Une place de la séance : une famille (« hanche »), ou un muscle principal (« m:obliques »)."""
    if slot is None:
        return True
    if slot.startswith("m:"):
        return entry["muscles"].get(slot[2:], 0) >= renfo.P
    return entry["famille"] == slot


def _same_move(a: dict, b: dict) -> bool:
    """Deux variantes du même mouvement (« Squat » et « Squat sur swiss ball ») : une seule par séance."""
    first = lambda e: re.split(r"[ ,(]", e["nom"].lower())[0]  # noqa: E731
    return a["famille"] == b["famille"] and first(a) == first(b)
