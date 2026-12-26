"""« Parcours », la séance : le temps juste d'après ses propres côtes, le plan d'allure, et des efforts qui tombent sur du plat
(ou sur une vraie montée)."""
from __future__ import annotations

import random
import sqlite3
import statistics
from datetime import date, timedelta

import pytest
from faux_moteur import ZONE, FauxMoteur, spot

from foulee import db, fitfile
from foulee.parcours import allure, calage, geo, voies
from foulee.parcours.demande import Demande
from foulee.parcours.generateur import chercher
from foulee.parcours.moteur import Trace

TODAY = date(2026, 12, 24)


def north(slopes, step=50.0, sol="r", cross=()):
    """Un tracé tout droit : une pente (%) par pas de 50 m."""
    points, level = [(49.0, 3.0, 100.0)], 100.0
    for k, slope in enumerate(slopes, 1):
        level += slope * step / 100
        points.append((49.0 + k * step / geo.M_LAT, 3.0, round(level, 2)))
    traits = "".join(voies.LETTERS[voies.CARREFOUR if k in cross else 0] for k in range(len(slopes)))
    return Trace(points, sol * len(slopes), traits)


# ------------------------------------------------------------------ le temps juste
def test_the_slope_changes_the_time():
    curve = allure.REFERENCE
    assert allure.facteur(curve, 0) == 1 and allure.facteur(curve, 3) == pytest.approx(1.10)
    assert allure.facteur(curve, -40) == 1.03 and allure.facteur(curve, 40) == 2.60
    flat, hill = north([0] * 40), north([0] * 10 + [8] * 10 + [-8] * 10 + [0] * 10)
    assert allure.equivalent(flat, curve) == pytest.approx(2000, abs=2)
    assert allure.equivalent(hill, curve) > 2080                # ce qu'on perd à monter ne se rattrape pas en descendant
    unknown = Trace([(49.0, 3.0, None), (49.01, 3.0, None)], "r")
    assert allure.equivalent(unknown, curve) == pytest.approx(1112, abs=2)


def test_a_pace_plan_adds_up_and_slows_uphill():
    trace = north([0] * 20 + [6] * 20 + [-6] * 20 + [0] * 5)     # 3,25 km
    plan = allure.splits(trace.points, allure.REFERENCE, 16 * 60)
    assert [round(x["km"], 2) for x in plan] == [1, 2, 3, 3.25]
    assert sum(x["secondes"] for x in plan) == pytest.approx(960, abs=1) and plan[-1]["cumul"] == 960
    flat, up, down, last = (x["allure_s"] for x in plan)
    assert up > flat > down and abs(last - flat) < 12
    assert plan[1]["plus"] == pytest.approx(60, abs=6) and plan[2]["moins"] == pytest.approx(60, abs=6)


def run(paces, slope_of, noise=0.0):
    """Une sortie enregistrée à la seconde : une allure (s/km) et une pente par tranche de 200 m."""
    t, dist, alt, now, level = [], [], [], 0.0, 100.0
    rng = random.Random(4)
    for k, pace in enumerate(paces):
        for _ in range(round(pace / 5)):                         # 200 m
            t.append(now)
            dist.append(k * 200 + len(t) * 0)
            alt.append(level)
            now += 1
    # la distance et l'altitude, recalculées au fil des secondes
    run_m, out_d, out_z = 0.0, [], []
    for k, pace in enumerate(paces):
        speed = 1000 / pace * (1 + rng.uniform(-noise, noise))
        for _ in range(round(pace / 5)):
            run_m += speed
            level += speed * slope_of[k] / 100
            out_d.append(run_m)
            out_z.append(level)
    return {"t": t, "dist": out_d, "alt": out_z}


def test_reads_my_own_hills():
    slopes = [0] * 8 + [7] * 4 + [0] * 4 + [-7] * 4 + [0] * 8
    paces = [300 if s == 0 else 435 if s > 0 else 290 for s in slopes]          # 5:00 à plat, 7:15 en montée, 4:50 en descente
    found = allure.read(run(paces, slopes, .02))
    assert statistics.median(found[7]) == pytest.approx(1.45, abs=.08)
    assert statistics.median(found[-7]) == pytest.approx(0.97, abs=.05)
    # un fractionné ne dit rien de la pente
    assert allure.read(run([240 if k % 2 else 420 for k in range(28)], slopes)) == {}
    assert allure.read({"t": [], "dist": [], "alt": []}) == {} and allure.read({}) == {}


@pytest.fixture()
def conn(tmp_path):
    base = sqlite3.connect(tmp_path / "base.db")
    base.row_factory = sqlite3.Row
    db.init(base)
    yield base
    base.close()


def outing(conn, ident, day, streams, sport="course"):
    conn.execute("INSERT INTO activities(id, source, source_id, date, start_local, sport, name, distance_m, duration_s, has_streams) "
                 "VALUES (?, 'garmin', ?, ?, ?, ?, 'Footing', 6000, 1800, 1)", (ident, ident, day, f"{day} 09:00:00", sport))
    conn.execute("INSERT INTO streams VALUES (?, ?)", (ident, fitfile.pack_streams(streams)))


def test_my_curve_leaves_the_reference_little_by_little(conn):
    assert allure.courbe(conn) == [(p, f) for p, f in allure.REFERENCE]
    slopes = [0] * 8 + [7] * 4 + [0] * 4 + [-7] * 4 + [0] * 8
    slow_uphill = run([300 if s == 0 else 540 if s > 0 else 290 for s in slopes], slopes)       # 9:00 en montée
    outing(conn, "a", "2026-12-01", slow_uphill)
    assert allure.update(conn, TODAY) == 1 and allure.update(conn, TODAY) == 0
    once = dict(allure.courbe(conn))[7]
    for k in range(6):
        outing(conn, f"b{k}", f"2026-11-{10 + k}", slow_uphill)
    allure.update(conn, TODAY)
    curve = dict(allure.courbe(conn))
    assert 1.30 < once < curve[7] <= 1.8 and curve[0] == 1 and curve[10] >= curve[7] > curve[4]
    # plus d'un an : oubliées
    allure.update(conn, TODAY + timedelta(days=400))
    assert conn.execute("SELECT COUNT(*) FROM parcours_pentes").fetchone()[0] == 0


def test_an_hour_means_an_hour_even_uphill():
    demand = {"depart": spot(13, 13), "zone": ZONE, "distance_m": 8000.0, "cran_dplus": 5}
    steep = [(p, 1 + max(0, p) * .12) for p in allure.SLOPES]                   # quelqu'un que les côtes ralentissent beaucoup
    timed = chercher(Demande(**demand, allure_s=330, courbe=steep), FauxMoteur(), rng=random.Random(2))
    assert timed.propositions
    for p in timed.propositions:
        assert abs(allure.equivalent(p.trace, steep) / 8000 - 1) <= .05
        assert p.mesures["distance_m"] < 8000                    # moins de kilomètres : la montée prend le reste du temps
    said = chercher(Demande(**{**demand, "zone": [spot(9, 9), spot(15, 9), spot(15, 15), spot(9, 15)], "distance_m": 40_000.0},
                            allure_s=330, courbe=steep), FauxMoteur(), rng=random.Random(2)).constat
    assert said["quoi"] == "temps" and "de 3 h 40" in said["texte"] and said["valeur"] < 220


# ------------------------------------------------------------------ les blocs, en mètres
WARM = {"genre": "echauffement", "duree_min": 20, "pct_vma": 65}
CALM = {"genre": "calme", "duree_min": 10, "pct_vma": 60}
TEMPO = {"genre": "corps", "repetitions": 3, "duree_min": 10, "pct_vma": 85, "recup_min": 3}


def test_the_session_in_metres():
    s = calage.seance("Seuil", [WARM, TEMPO, CALM], vma=15.0)                   # 250 m/min à 100 %
    assert s.avant == pytest.approx(20 * 250 * .65) and s.apres == pytest.approx(10 * 250 * .60) and s.complete and not s.cote
    assert len(s.efforts) == 3 and s.efforts[0] == (0, 2125) and s.efforts[1][0] == pytest.approx(2125 + 3 * 250 * .55, abs=1)
    assert s.longueur == pytest.approx(3 * 2125 + 2 * 412.5, abs=2) and s.total == pytest.approx(s.avant + s.longueur + s.apres)
    assert s.texte == "3 × 10 min"


def test_a_transition_is_walked_not_run():
    """Rejoindre la piste avant les efforts, souffler entre deux : le parcours les compte comme une récup, pas comme un effort."""
    lap, rest = {"genre": "transition", "libre": True}, {"genre": "transition", "duree_min": 3}
    once = {"genre": "corps", "duree_min": 10, "pct_vma": 85}
    s = calage.seance("Seuil", [WARM, lap, once, rest, once, CALM], vma=15.0)
    assert s.avant == pytest.approx((20 * .65 + 1.5 * .55) * 250) and s.apres == pytest.approx(10 * 250 * .60) and s.complete
    assert [round(b - a) for a, b in s.efforts] == [2125, 2125] and s.efforts[1][0] == pytest.approx(2125 + 412.5, abs=1)
    assert s.texte == "10 min + 10 min"


def test_a_session_without_its_warm_up_says_so():
    s = calage.seance("VMA 10 x 300 m", [{"genre": "corps", "repetitions": 10, "distance_m": 300, "pct_vma": 100, "recup_min": 1}], vma=15.0)
    assert not s.complete and s.avant == pytest.approx(calage.WARM_MIN * 250 * .68) and s.texte == "10 × 300 m"
    longer = calage.seance("VMA 10 x 300 m", [{"genre": "corps", "repetitions": 10, "distance_m": 300, "pct_vma": 100, "recup_min": 1}],
                           vma=15.0, avant_min=30, apres_min=0)
    assert longer.avant == pytest.approx(30 * 250 * .68) and longer.apres == 0


def test_an_easy_run_has_nothing_to_place():
    assert calage.seance("Footing", [{"genre": "corps", "duree_min": 50, "pct_vma": 65}], vma=15.0) is None
    assert calage.seance("Repos", [], vma=15.0) is None and calage.seance("?", None) is None


def test_easy_running_before_and_after_is_the_warm_up_and_the_calm():
    s = calage.seance("Sortie", [{"genre": "corps", "duree_min": 30, "pct_vma": 65}, {**TEMPO, "repetitions": 1},
                                 {"genre": "corps", "duree_min": 15, "pct_vma": 65}], vma=15.0)
    assert s.avant == pytest.approx(30 * 250 * .65) and s.apres == pytest.approx(15 * 250 * .65, rel=.02) and s.complete


# ------------------------------------------------------------------ où ils tombent
def test_the_efforts_go_where_it_is_flat():
    s = calage.seance("Seuil", [{**WARM, "duree_min": 8}, {**TEMPO, "repetitions": 2, "duree_min": 3, "recup_min": 1}, CALM], vma=15.0)
    # 1,2 km vallonné, 2 km plats, puis des bosses
    trace = north([5, -5] * 0 + [6] * 12 + [-6] * 12 + [0] * 40 + [5] * 16 + [-5] * 16)
    placed = calage.placer(trace, s)
    assert placed["sens"] == 1 and placed["pente"] < .7 and placed["carrefours"] == 0
    assert 1050 <= placed["blocs"][0][0] <= 1700 and placed["blocs"][-1][1] <= 3250
    # la même, à l'envers : les blocs repassent sur le plat, donc la boucle se court dans l'autre sens
    turned = calage.placer(north([5] * 16 + [-5] * 16 + [0] * 40 + [6] * 12 + [-6] * 12), s)
    assert turned["sens"] == -1 and turned["pente"] < .7


def test_a_crossing_is_worse_than_a_slight_slope():
    s = calage.seance("Seuil", [{**WARM, "duree_min": 5}, {**TEMPO, "repetitions": 1, "duree_min": 4}, {**CALM, "duree_min": 3}], vma=15.0)
    trace = north([0] * 60, cross={18, 22, 26})
    placed = calage.placer(trace, s)
    assert placed["carrefours"] <= 1


def test_a_hill_session_finds_its_hill():
    s = calage.seance("Côtes 8 x 1 min", [WARM, {"genre": "corps", "repetitions": 8, "duree_min": 1, "pct_vma": 95, "recup_min": 1.5}, CALM], vma=15.0)
    assert s.cote and s.total == pytest.approx(s.avant + s.apres)                # les montées se courent sur place
    trace = north([0] * 50 + [2] * 6 + [7] * 7 + [-6] * 8 + [0] * 20)
    placed = calage.placer(trace, s)
    assert placed["cote"] and placed["montees"] == 8 and 5.5 <= placed["pente"] <= 7.5
    assert 2600 <= placed["blocs"][0][0] <= 2900 and placed["sens"] == 1
    assert calage.placer(north([0] * 100), s) is None                          # pas de côte


def test_loops_are_chosen_for_the_session():
    s = calage.seance("Seuil", [{**WARM, "duree_min": 10}, {**TEMPO, "duree_min": 5, "recup_min": 2}, CALM], vma=15.0)
    ask = lambda **k: chercher(Demande(depart=spot(12, 12), zone=ZONE, distance_m=round(s.total), **k), FauxMoteur(),  # noqa: E731
                               rng=random.Random(5)).propositions
    made, free = ask(seance=s), ask()
    slope = lambda trace: calage.placer(trace, s)["note"]  # noqa: E731
    assert made and statistics.mean(p.calage["note"] for p in made) < statistics.mean(slope(p.trace) for p in free)
    for p in made:
        assert p.calage["blocs"][-1][1] <= p.mesures["distance_m"] and p.trace.points[0] == p.trace.points[-1]
        # le sens choisi est celui du tracé rendu : les blocs s'y relisent à l'endroit
        again = calage.placer(p.trace, s)
        assert again["note"] <= p.calage["note"] + .15
