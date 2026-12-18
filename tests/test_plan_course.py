"""Le générateur de plan d'entraînement (5 km, 10 km, semi, marathon)."""

from datetime import date, timedelta

import pytest

from foulee import plan_course as pc

TODAY = date(2026, 12, 14)


def plan(**kw):
    params = {"distance": "10k", "date_course": "2027-03-14", "vma_kmh": 14, "volume_depart_km": 25, "seances": 4,
              **kw}
    return pc.generate(params, today=TODAY)


def test_phases_cycles_and_taper():
    out = plan()
    weeks = out["semaines"]
    assert len(weeks) == 12 and weeks[0]["lundi"] == "2026-12-21" and weeks[-1]["lundi"] == "2027-03-08"
    assert [w["type"] for w in weeks][:4] == ["charge", "charge", "charge", "decharge"]  # 3 + 1
    assert weeks[-1]["type"] == "course" and weeks[-2]["type"] == "affutage"
    assert [w["phase"] for w in weeks][0] == "foncier" and weeks[-3]["phase"] == "specifique"
    build = [w["volume_km"] for w in weeks if w["type"] == "charge"]
    # la progression : jamais plus de 10 % (et une marge d'arrondi) d'une semaine de charge à la suivante
    assert all(b <= a * 1.12 for a, b in zip(build, build[1:]))
    deload = weeks[3]["volume_km"]
    assert deload < weeks[2]["volume_km"] * 0.85
    peak = max(build)
    assert weeks[-2]["volume_km"] < peak and weeks[-1]["seances"][-1]["type"] == "course"
    race_day = weeks[-1]["seances"][-1]
    assert race_day["date"] == "2027-03-14" and race_day["titre"] == "Objectif : 10 km"
    # pas de séance la veille de la course
    assert not any(s["date"] == "2027-03-13" for s in weeks[-1]["seances"])


def test_sessions_follow_days_and_spacing():
    out = plan(seances=4, jours=[1, 3, 4, 6], jour_sortie_longue=6)
    week = out["semaines"][5]
    runs = [s for s in week["seances"] if s["sport"] == "course"]
    assert sorted(s["jour"] for s in runs) == [1, 3, 4, 6]
    assert [s["type"] for s in runs if s["jour"] == 6] == ["sortie_longue"]
    quality = [s["jour"] for s in runs if s["type"] == "qualite"]
    assert len(quality) == 2 and 6 not in quality
    longest = max(runs, key=lambda s: s["km"])
    assert longest["type"] == "sortie_longue"
    for s in runs:  # des blocs comme les séances proposées, avec l'allure de chaque bloc
        # les gammes (des éducatifs) n'ont pas d'allure ; tous les autres blocs en ont une
        assert s["blocs"] and all(b["allure"].endswith("/km") for b in s["blocs"] if b["nom"] != "Gammes")
        assert all("pct_vma" in b for b in s["blocs"] if b["nom"] != "Gammes")


def test_polarized_share_and_methods():
    polar = plan(methode="polarise")
    assert polar["resume"]["part_facile"] >= 78
    assert not any("Seuil" in s["titre"] for w in polar["semaines"] for s in w["seances"])
    pyramid = plan(methode="pyramidal", distance="semi", date_course="2027-04-04", volume_depart_km=30)
    assert any(s["titre"].startswith("Seuil") or s["titre"].startswith("Tempo")
               for w in pyramid["semaines"] for s in w["seances"])


def test_goal_time_sets_race_pace():
    out = plan(temps_cible="45:00")
    # 10 km en 45 min = 13,33 km/h, soit 95 % d'une VMA de 14
    assert out["parametres"]["allure_pct"] == pytest.approx(95.2, abs=0.1)
    assert out["resume"]["allure"] == "4:30 /km"
    assert pc.parse_time("3h30") == 12600 and pc.parse_time("1:45:00") == 6300 and pc.parse_time("ça") is None
    with pytest.raises(pc.PlanError, match="VMA"):
        plan(temps_cible="30:00")  # 20 km/h pour une VMA de 14


def test_renfo_sessions_or_reminders():
    out = plan(renfo={"inclus": True, "seances": 2, "mode": "seances", "duree_min": 30, "materiel": "poids"})
    charge = out["semaines"][1]
    renfo = [s for s in charge["seances"] if s["sport"] == "renfo"]
    assert len(renfo) == 2 and all(r["renfo"]["exercices"] for r in renfo)
    assert not any(s["sport"] == "renfo" for s in out["semaines"][-1]["seances"])  # semaine de course : rien
    assert len([s for s in out["semaines"][3]["seances"] if s["sport"] == "renfo"]) == 1  # décharge : une seule
    reminder = plan(renfo={"inclus": True, "mode": "rappel", "duree_min": 20})
    r = next(s for s in reminder["semaines"][1]["seances"] if s["sport"] == "renfo")
    assert "à composer" in r["titre"] and r["blocs"][0]["duree_min"] == 20


def test_marathon_long_runs_and_checks():
    out = pc.generate({"distance": "marathon", "date_course": "2027-04-11", "vma_kmh": 15, "volume_depart_km": 40,
                       "seances": 5}, today=TODAY)
    longs = [s["km"] for w in out["semaines"] for s in w["seances"] if s["type"] == "sortie_longue"]
    assert max(longs) <= 32.5 and max(longs) >= 24
    assert any("avec allure Marathon" in s["titre"] for w in out["semaines"] for s in w["seances"])
    assert len([w for w in out["semaines"] if w["type"] == "affutage"]) == 2  # 3 semaines d'affûtage, course comprise
    with pytest.raises(pc.PlanError, match="3 semaines"):
        pc.generate({"distance": "5k", "date_course": "2026-12-27", "vma_kmh": 14}, today=TODAY)
    with pytest.raises(pc.PlanError, match="distance"):
        pc.generate({"date_course": "2027-03-14", "vma_kmh": 14}, today=TODAY)
    short = pc.generate({"distance": "marathon", "date_course": "2027-02-14", "vma_kmh": 15}, today=TODAY)
    assert short["avertissements"] and "court" in short["avertissements"][0]
    assert pc.distance_key(15) == "10k" and pc.distance_key(30) == "semi" and pc.distance_key(42.2) == "marathon"


def test_too_much_volume_for_the_sessions_is_capped_and_said():
    out = plan(volume_depart_km=75, volume_pic_km=90, seances=4)
    easy = [s["duree_min"] for w in out["semaines"] for s in w["seances"] if s["type"] == "endurance"]
    assert max(easy) <= 80  # 70 min de footing, lignes droites comprises
    assert any("footings seraient trop" in a for a in out["avertissements"])


def test_sessions_moved_by_hand_stay_in_their_week():
    base = plan()
    week = base["semaines"][4]
    quality = next(s for s in week["seances"] if s["type"] == "qualite")
    moved = plan(deplacements=[{"semaine": 5, "de": quality["jour"], "vers": 0, "type": "qualite"},
                               {"semaine": 12, "de": 1, "vers": 6, "type": "qualite"}])  # après la course : refusé
    again = next(s for s in moved["semaines"][4]["seances"] if s["titre"] == quality["titre"])
    assert again["jour"] == 0 and again["date"] == moved["semaines"][4]["lundi"]
    race_week = moved["semaines"][-1]["seances"]
    assert max(s["jour"] for s in race_week if s["type"] != "course") < 6
    assert moved["parametres"]["deplacements"][0] == {"semaine": 5, "de": quality["jour"], "vers": 0, "type": "qualite"}


def test_long_run_stays_the_longest_and_race_pace_is_not_easy():
    # un semi à 4 séances et à volume modeste : les séances de qualité ne mangent pas la sortie longue
    out = pc.generate({"distance": "semi", "date_course": "2027-04-03", "vma_kmh": 16.5, "temps_cible": "1:45:00",
                       "volume_depart_km": 35, "volume_pic_km": 48, "seances": 4}, today=TODAY)
    for w in out["semaines"]:
        if w["type"] != "charge":
            continue
        long_run = next(s for s in w["seances"] if s["type"] == "sortie_longue")
        others = [s["km"] for s in w["seances"] if s["sport"] == "course" and s is not long_run]
        assert long_run["km"] >= max(others), (w["num"], long_run["km"], others)
    # l'allure semi (73 % de VMA ici) compte comme « pas facile » : une semaine qui en a n'est pas à 100 % facile
    for w in out["semaines"]:
        if any(s["titre"].startswith("Allure") for s in w["seances"]):
            assert w["part_facile"] < 100, w["num"]
    # la sortie longue spécifique garde de vrais blocs à l'allure visée, même quand les fractions sont réduites
    spec = [b for w in out["semaines"] for s in w["seances"] if s["type"] == "sortie_longue"
            for b in s["blocs"] if b["nom"].startswith("Allure")]
    assert spec and all(b["duree_min"] >= 10 for b in spec)


def test_small_volume_floor_is_explained_and_sliders_show_their_effect():
    base = {"distance": "semi", "date_course": "2027-04-03", "vma_kmh": 15.2, "seances": 3}
    # 15 → 20 km en 3 séances : les séances les plus courtes font plus que le visé. Par défaut, Foulée retire des
    # séances (et le dit) ; en gardant toutes les séances, il dit le plancher
    small = pc.generate({**base, "volume_depart_km": 15, "volume_pic_km": 20}, today=TODAY)
    assert any("séances au lieu de 3" in a for a in small["avertissements"])
    keep = pc.generate({**base, "volume_depart_km": 15, "volume_pic_km": 20, "priorite": "seances"}, today=TODAY)
    assert any("ne descend pas sous" in a for a in keep["avertissements"])
    assert all(len([s for s in w["seances"] if s["sport"] == "course"]) == 3 for w in keep["semaines"] if w["type"] != "course")
    # et à ce petit volume, la décharge se voit quand même
    soft, hard = (pc.generate({**base, "volume_depart_km": 15, "volume_pic_km": 20, "decharge_reduction": x},
                              today=TODAY)["resume"]["decharge_km"] for x in (15, 45))
    assert hard < soft
    # à un volume où la semaine peut s'alléger, le curseur de décharge change bien la semaine allégée
    mid = {**base, "volume_depart_km": 25, "volume_pic_km": 35}
    light, deep = (pc.generate({**mid, "decharge_reduction": x}, today=TODAY)["resume"] for x in (20, 45))
    assert deep["decharge_km"] < light["decharge_km"] < light["avant_decharge_km"]
    assert not any("ne descend pas sous" in a for a in pc.generate(mid, today=TODAY)["avertissements"])
    # la progression appliquée, sous le plafond quand le pic est proche
    assert 0 < light["progression_pct"] < 10 and not light["progression_plafonnee"]


SEMI = {"distance": "semi", "date_course": "2027-04-03", "vma_kmh": 16.4, "volume_depart_km": 35, "volume_pic_km": 48,
        "seances": 4}


def _quality_sessions(out):
    return [s for w in out["semaines"] for s in w["seances"] if s["type"] == "qualite"]


def test_track_intervals_are_run_by_distance_with_rep_times():
    out = pc.generate({**SEMI, "lieu": "piste"}, today=TODAY)
    fractions = [b for s in _quality_sessions(out) for b in s["blocs"] if b["genre"] == "corps" and b["nom"] != "Côtes"]
    assert fractions and all(b.get("distance_m") and "duree_min" not in b for b in fractions)
    assert all(b["note"].startswith("En ") for b in fractions)  # le temps de chaque répétition
    long_reps = [b for b in fractions if b["nom"] == "Fractions" and b["pct_vma"] == 95]
    assert long_reps and {b["distance_m"] for b in long_reps} <= {600, 800, 1000, 1200}
    # sur route : les mêmes séances au temps
    road = pc.generate(SEMI, today=TODAY)
    assert any(b.get("duree_min") == 3 for s in _quality_sessions(road) for b in s["blocs"] if b["genre"] == "corps")


def test_technical_titles_read_like_a_club_coach():
    out = pc.generate({**SEMI, "titres": "technique"}, today=TODAY)
    q = _quality_sessions(out)[0]
    assert q["titre"].startswith("20' + gammes + 3 LD / ") and q["titre"].endswith(" / 10'")
    footings = [s["titre"] for w in out["semaines"] for s in w["seances"] if s["type"] == "endurance"]
    assert footings and all(" EF" in t for t in footings)
    plain = pc.generate({**SEMI, "gammes": False}, today=TODAY)
    assert not any(b["nom"] == "Gammes" for s in _quality_sessions(plain) for b in s["blocs"])


def test_hills_question():
    kinds = lambda o: [s["titre"] for s in _quality_sessions(o)]  # noqa: E731
    assert not any(t.startswith("Côtes") for t in kinds(pc.generate({**SEMI, "cotes": "non"}, today=TODAY)))
    assert not any(t.startswith("Côtes") for t in kinds(pc.generate({**SEMI, "cotes": False}, today=TODAY)))
    base = kinds(pc.generate({**SEMI, "cotes": "foncier"}, today=TODAY))
    assert any(t.startswith("Côtes 1") or t.startswith("Côtes ") for t in base) and not any("longues" in t for t in base)
    often = kinds(pc.generate({**SEMI, "cotes": "souvent"}, today=TODAY))
    assert any(t.startswith("Côtes longues") for t in often)


def test_recovery_after_the_race():
    without = pc.generate(SEMI, today=TODAY)
    out = pc.generate({**SEMI, "recup_apres": True}, today=TODAY)
    rec = [w for w in out["semaines"] if w["type"] == "recup"]
    assert len(rec) == 2 == out["resume"]["recup_semaines"] and len(out["semaines"]) == len(without["semaines"]) + 2
    race = date.fromisoformat(out["parametres"]["date_course"])
    runs = [s for w in rec for s in w["seances"] if s["sport"] == "course"]
    assert runs and all(s["type"] != "qualite" for s in runs)
    assert min(date.fromisoformat(s["date"]) for s in runs) > race + timedelta(days=4)
    first = rec[0]["seances"]
    assert all(s["duree_min"] <= 30 for s in first if s["sport"] == "course")  # des footings courts pour repartir
    assert rec[-1]["volume_km"] > rec[0]["volume_km"]
    assert out["resume"]["course_semaine_km"] == without["resume"]["course_semaine_km"]
    marathon = pc.generate({**SEMI, "distance": "marathon", "date_course": "2027-04-25", "recup_apres": True}, today=TODAY)
    assert marathon["resume"]["recup_semaines"] == 3


def test_weekly_volume_set_by_hand_with_drift_warnings():
    out = pc.generate(SEMI, today=TODAY)
    w6, w7, w8 = out["semaines"][5:8]  # S8 : une décharge
    assert w8["type"] == "decharge" and not w6["manuel"]
    hand = pc.generate({**SEMI, "volumes": {w7["lundi"]: 60, w8["lundi"]: 60}}, today=TODAY)
    h7, h8 = hand["semaines"][6:8]
    assert h7["manuel"] and h7["volume_vise"] == 60 and h7["volume_calcule"] == w7["volume_calcule"]
    assert h7["volume_km"] > w7["volume_km"] + 10  # le plan suit la main
    assert any("risque de blessure" in a for a in h7["alertes"])
    assert any("pas plus légère" in a for a in h8["alertes"])
    assert any("Réglé à la main" in a for a in hand["avertissements"])
    # vers le bas : la semaine s'allège (moins de séances si besoin), sans alerte de progression
    low = pc.generate({**SEMI, "volumes": {w7["lundi"]: 20}}, today=TODAY)["semaines"][6]
    assert low["volume_km"] < w7["volume_km"] - 10 and low["retirees"] >= 1
    # la semaine de course ne se règle pas à la main (la course y est)
    race = out["semaines"][-1]
    same = pc.generate({**SEMI, "volumes": {race["lundi"]: 80}}, today=TODAY)["semaines"][-1]
    assert not same["manuel"] and same["volume_km"] == race["volume_km"]


def test_blocks_have_their_own_quality_sessions():
    for distance, race in (("10k", "2027-04-25"), ("semi", "2027-04-03"), ("marathon", "2027-04-25")):
        for method in ("polarise", "pyramidal", "seuil"):
            for hills in ("foncier", "non"):
                out = pc.generate({**SEMI, "distance": distance, "date_course": race, "methode": method, "cotes": hills},
                                  today=TODAY)
                by = {b["phase"]: {x["nom"] for x in b["seances"]} for b in out["blocs"]}
                # pas deux fois la même séance dans une semaine de charge
                for w in out["semaines"]:
                    kinds = [s["nature"] for s in w["seances"] if s["type"] == "qualite"]
                    assert len(kinds) == len(set(kinds)), (distance, method, hills, w["num"], kinds)
                # l'allure de course n'arrive qu'en spécifique ; chaque bloc diffère du précédent
                assert "Allure de course" not in by["foncier"] | by["developpement"], (distance, method)
                assert "Allure de course" in by["specifique"]
                assert by["foncier"] != by["developpement"] != by["specifique"]
    # dans un bloc, des variantes : la VMA courte alterne 30/30 et 45/45, la VMA longue s'allonge
    out = pc.generate({**SEMI, "distance": "10k", "date_course": "2027-04-25"}, today=TODAY)
    titles = {s["titre"].split(" × ")[1] for w in out["semaines"] for s in w["seances"] if s.get("nature") in ("vma_courte", "vma_longue")}
    assert {"30/30", "45/45", "3 min", "4 min"} <= titles


def test_renfo_on_the_chosen_days():
    out = pc.generate({**SEMI, "renfo": {"inclus": True, "seances": 2, "jours": [0, 2, 5]}}, today=TODAY)
    assert out["parametres"]["renfo"]["jours"] == [0, 2]  # autant que de séances, au plus
    charge = [w for w in out["semaines"] if w["type"] == "charge"]
    assert all(sorted(s["jour"] for s in w["seances"] if s["type"] == "renfo") == [0, 2] for w in charge)


def test_block_lengths_by_hand_with_advice():
    base = pc.generate(SEMI, today=TODAY)["resume"]
    assert sum(base["blocs_semaines"].values()) == 15 - 2 and not base["blocs_alertes"]
    adv = base["blocs_conseil"]
    assert adv["specifique"] == [4, 6]
    out = pc.generate({**SEMI, "foncier_semaines": 3, "developpement_semaines": 4}, today=TODAY)
    r = out["resume"]
    assert r["blocs_semaines"] == {"foncier": 3, "developpement": 4, "specifique": 6}
    phases = [w["phase"] for w in out["semaines"]]
    assert phases[:3] == ["foncier"] * 3 and phases[3:7] == ["developpement"] * 4 and phases[7:13] == ["specifique"] * 6
    odd = pc.generate({**SEMI, "foncier_semaines": 1, "developpement_semaines": 1}, today=TODAY)
    assert any(a.startswith("Foncier : 1 semaine") for a in odd["resume"]["blocs_alertes"])
    assert any("Spécifique" in a for a in odd["resume"]["blocs_alertes"])
    assert any("durée des blocs" in a for a in odd["avertissements"])


def test_secondary_races_fit_into_the_plan():
    races = [{"nom": "Cross du club", "date": "2027-01-17", "distance_km": 8, "mode": "seance"},
             {"nom": "10 km test", "date": "2027-02-14", "distance_km": 10, "mode": "fond"},
             {"nom": "Trail", "date": "2027-03-14", "distance_km": 18, "mode": "tranquille"},
             {"nom": "Trop tard", "date": "2027-03-31", "distance_km": 5, "mode": "fond"},  # 3 jours avant le jour J
             {"nom": "Trop tôt", "date": "2026-12-01", "distance_km": 5, "mode": "fond"}]
    out = pc.generate({**SEMI, "renfo": {"inclus": True, "seances": 2}, "courses": races}, today=TODAY)
    kept = out["parametres"]["courses"]
    assert [c["nom"] for c in kept] == ["Cross du club", "10 km test", "Trail"]
    test = kept[1]
    assert test["avant"] == "jours" and test["recup_jours"] == 6  # un jour facile par mile couru
    sessions = {s["date"]: s for w in out["semaines"] for s in w["seances"] if s["sport"] == "course"}
    renfo = {s["date"] for w in out["semaines"] for s in w["seances"] if s["type"] == "renfo"}
    for c in kept:
        s = sessions[c["date"]]
        assert s["type"] == "course" and s["km"] == c["distance_km"] and c["date"] not in renfo
    # autour du 10 km à fond : ni fractions ni sortie longue les 3 jours avant et les 6 jours après
    race = date(2027, 2, 14)
    around = [s for d, s in sessions.items() if 1 <= abs((date.fromisoformat(d) - race).days) and
              (-3 <= (date.fromisoformat(d) - race).days <= 6)]
    assert around and all(s["type"] == "endurance" for s in around)
    # le trail couru tranquille tient lieu de sortie longue : pas d'autre sortie longue cette semaine-là
    week = next(w for w in out["semaines"] if w["lundi"] == "2027-03-08")
    assert not [s for s in week["seances"] if s["type"] == "sortie_longue"]
    # sa distance compte dans le volume de la semaine
    assert week["volume_km"] >= 18
    # un 10 km à fond 13 jours avant le semi : Foulée prévient
    late = pc.generate({**SEMI, "courses": [{"nom": "Soissons", "date": "2027-03-21", "distance_km": 10, "mode": "fond"}]},
                       today=TODAY)
    assert any("empiète sur l'affûtage" in a for a in late["avertissements"])
