"""« Parcours », les envies : de nuit, après la pluie, au calme, en forêt, au bord de l'eau, sentiers, pente, rester près, du
neuf ou mes classiques ; ce que la carte dit d'une voie ; et les conditions du jour qui les proposent."""
from __future__ import annotations

import random
import sqlite3
import statistics
from datetime import date, datetime, timedelta

import pytest
from faux_moteur import CENTRE, ZONE, FauxMoteur, spot

from foulee import db, jour
from foulee.parcours import conditions, geo, moteur, voies
from foulee.parcours.demande import Demande, DemandeImpossible
from foulee.parcours.generateur import chercher
from foulee.parcours.moteur import Trace


def ask(engine=None, seed=1, frais=None, **wanted):
    demand = Demande(**{"depart": CENTRE, "zone": ZONE, "distance_m": 9_000, **wanted})
    return chercher(demand, engine or FauxMoteur(), rng=random.Random(seed), frais=frais)


def mean(res, name):
    assert res.propositions
    return statistics.mean(p.mesures[name] for p in res.propositions)


@pytest.fixture(scope="module")
def usual():
    return ask()


# ------------------------------------------------------------------ ce que la carte dit d'une voie
@pytest.mark.parametrize(("way", "node", "yes"), [
    ("highway=residential", "", "eclaire"), ("highway=residential lit=no", "", ""), ("highway=track lit=yes", "", "eclaire boue"),
    ("highway=tertiary maxspeed=50", "", "eclaire"), ("highway=tertiary maxspeed=80", "", "bruit"), ("highway=tertiary", "", ""),
    ("highway=footway footway=sidewalk", "", "eclaire"), ("highway=track", "", "boue"),
    ("highway=track tracktype=grade2", "", ""), ("highway=track tracktype=grade2 surface=ground", "", "boue"),
    ("highway=track surface=compacted", "", ""), ("highway=primary sidewalk=both", "", "eclaire bruit"),
    ("highway=unclassified estimated_noise_class=3", "", "bruit"), ("highway=unclassified estimated_noise_class=1", "", ""),
    ("highway=track surface=gravel estimated_forest_class=5 estimated_river_class=4", "", "bois eau"),
    ("highway=unclassified estimated_forest_class=1", "", ""), ("highway=unclassified", "highway=crossing", "carrefour"),
    ("highway=unclassified", "estimated_crossing_class=5", "carrefour"), ("highway=unclassified", "estimated_crossing_class=0", "carrefour"),
    ("highway=track surface=gravel", "railway=level_crossing", "carrefour")])
def test_traits_of_a_way(way, node, yes):
    flags = voies.read(way, node)[1]
    names = {**voies.NAMES, "carrefour": voies.CARREFOUR}
    assert {name for name, flag in names.items() if flags & flag} == set(yes.split())


def test_the_profile_reads_the_same_tags():
    """Le moteur ne montre que les balises que son profil cite : une balise lue ici et absente là-bas ne viendrait jamais."""
    from pathlib import Path

    profile = (Path(voies.__file__).parent / "foulee.brf").read_text(encoding="utf-8")
    for name in ("lit", "surface", "tracktype", "smoothness", "sac_scale", "trail_visibility", "mtb:scale", "maxspeed", "sidewalk",
                 "footway", "estimated_forest_class", "estimated_river_class", "estimated_noise_class", "estimated_traffic_class"):
        assert f"{name}=" in profile, name
    for name in moteur.EXTRAS:
        assert f"assign {name}_x = 0" in profile
        assert profile.count(f"{name}_x") >= 3, name  # déclarée, décrite, et payée quelque part


def test_a_reversed_route_keeps_its_crossings_in_place():
    # le carrefour est au bout du 1er segment (au point b) ; à l'envers, c'est celui qui arrive en b qui le porte
    a, b, c = (49.0, 3.0, 1.0), (49.001, 3.0, 1.0), (49.003, 3.0, 1.0)
    crossing = voies.LETTERS[voies.CARREFOUR | voies.ECLAIRE]
    trace = Trace([a, b, c], "rc", crossing + voies.LETTERS[voies.BOUE])
    back = trace.inverse()
    assert back.points == [c, b, a] and back.sol == "cr"
    assert [voies.FLAGS[t] for t in back.traits] == [voies.BOUE | voies.CARREFOUR, voies.ECLAIRE]


def test_slopes_are_read_over_150_metres():
    flat_then_hill = [(49.0 + i * 50 / geo.M_LAT, 3.0, 100.0 + max(0, i - 20) * 4) for i in range(41)]    # 1 km plat, 1 km à 8 %
    slopes = geo.slopes(flat_then_hill)
    assert len(slopes) in (39, 40) and slopes[5] == 0 and slopes[-1] == pytest.approx(8, abs=.1)
    assert Trace(flat_then_hill, "r" * 40).pente_max == pytest.approx(8, abs=.1)
    # une bosse de 3 m sur 50 m est un défaut de la carte, pas un mur
    bump = [(49.0 + i * 50 / geo.M_LAT, 3.0, 103.0 if i == 10 else 100.0) for i in range(30)]
    assert max(map(abs, geo.slopes(bump))) <= 2
    assert geo.slopes([(49.0, 3.0, None), (49.01, 3.0, None)]) == []


# ------------------------------------------------------------------ les envies changent les propositions
def test_by_night_lit_streets_first(usual):
    night = ask(nuit=True)
    assert mean(night, "eclaire") > mean(usual, "eclaire") + .25 and mean(night, "bois") < .05
    # la part de chemin ne compte plus : pas de reproche là-dessus
    assert night.constat is None or night.constat["quoi"] != "chemin"


def test_by_night_far_from_the_village_it_says_so():
    dark = ask(nuit=True, depart=spot(16, 10), distance_m=5000)
    assert dark.constat["quoi"] == "envie" and "prends ta frontale" in dark.constat["texte"]


def test_after_the_rain_the_trails_are_firm(usual):
    wet = ask(pluie=True, part_chemin=0.4)
    assert mean(wet, "boue") < .06 < mean(usual, "boue")
    assert mean(wet, "chemin") > .2                      # il reste du chemin, mais du stabilisé

    class Clay(FauxMoteur):  # tous les chemins collent
        def flags(self, a, b, ground):
            return super().flags(a, b, ground) | (voies.BOUE if ground in "cs" else 0)

    stuck = ask(engine=Clay(), pluie=True, part_chemin=0.6)
    assert stuck.constat["quoi"] == "chemin" and "de chemin sans boue" in stuck.constat["texte"]


def test_quiet_woods_and_water(usual):
    assert mean(ask(ambiance=["calme"]), "bruit") <= min(.05, mean(usual, "bruit"))
    assert mean(ask(ambiance=["foret"]), "bois") > mean(usual, "bois") + .15
    assert mean(ask(ambiance=["sans_bois"], depart=spot(12, 10)), "bois") < .03
    assert mean(ask(ambiance=["eau"]), "eau") > mean(usual, "eau") + .1
    with pytest.raises(DemandeImpossible, match="ne vont pas ensemble"):
        ask(ambiance=["foret", "sans_bois"])
    with pytest.raises(DemandeImpossible, match="« De nuit » ne vont pas ensemble"):
        ask(ambiance=["foret"], nuit=True)


def test_smooth_tracks_or_single_trails(usual):
    assert mean(ask(chemins="roulants"), "sentier") < .06 < mean(usual, "sentier")
    assert mean(ask(chemins="sentiers"), "sentier") > mean(usual, "sentier")


def test_no_steeper_than_asked():
    hilly = {"depart": spot(12, 13), "distance_m": 6000}
    free, gentle = ask(**hilly), ask(pente_max=4, **hilly)
    assert mean(gentle, "pente_max") < mean(free, "pente_max")
    assert all(p.mesures["pente_max"] <= 6 for p in gentle.propositions)

    class Hillside(FauxMoteur):  # 10 % vers le nord, partout : aucune boucle n'y échappe
        def __init__(self):
            super().__init__()
            self.nodes = {(i, j): (lat, lon, 100 + 30 * j) for (i, j), (lat, lon, _) in self.nodes.items()}

    wall = ask(engine=Hillside(), pente_max=4)
    assert wall.constat["quoi"] == "pente" and wall.constat["valeur"] > 3 and "La moins raide monte à" in wall.constat["texte"]


def test_never_further_than_asked():
    near = ask(rayon_m=1500, distance_m=7000, accepter_doubles=True)
    assert near.propositions
    assert all(geo.metres(x, CENTRE) <= 1500 for p in near.propositions for x in p.trace.points)
    with pytest.raises(DemandeImpossible, match="à plus de 1,5 km du départ"):
        ask(rayon_m=1500, passages=[spot(17, 10)])
    far = ask(rayon_m=1000, distance_m=20_000)
    assert far.constat["quoi"] == "distance" and far.constat["texte"].startswith("À 1 km au plus de ton départ, je ne trouve pas")


class West:
    """Il n'a jamais couru qu'à l'ouest."""

    def part(self, trace):
        return sum(p[1] >= CENTRE[1] for p in trace.points) / len(trace.points)

    def connu(self, point):
        return point[1] < CENTRE[1]

    def lieux(self):
        return [spot(i, j) for i in range(3, 10) for j in range(3, 18)]


def test_new_ground_or_my_classics():
    fresh = lambda level: statistics.mean(p.fraicheur for p in ask(frais=West(), nouveaute=level).propositions)  # noqa: E731
    classics, balanced, new = fresh(1), fresh(3), fresh(5)
    assert classics < .3 and new > .7 and classics < balanced < new


def test_a_map_without_forests_says_the_wish_is_useless():
    class Bare(FauxMoteur):
        def __init__(self):
            super().__init__()
            self.sait = {"noise"}

        def flags(self, a, b, ground):
            return super().flags(a, b, ground) & ~voies.BOIS

    said = ask(engine=Bare(), ambiance=["foret"]).constat
    assert said["quoi"] == "envie" and "ne dit pas où est la forêt" in said["texte"]


# ------------------------------------------------------------------ les conditions du jour
PARIS = (48.86, 2.35)


def test_the_sun_of_paris():
    rise, dusk = conditions.soleil(*PARIS, date(2026, 12, 24))
    utc = lambda t: (t - t.utcoffset()).strftime("%H:%M")  # noqa: E731  (le fuseau de la machine de test est quelconque)
    assert utc(rise) in ("07:42", "07:43") and utc(dusk) in ("15:57", "15:58")
    assert conditions.soleil(78.0, 15.0, date(2026, 6, 21)) is None


@pytest.fixture()
def conn(tmp_path, monkeypatch):
    base = sqlite3.connect(tmp_path / "base.db")
    base.row_factory = sqlite3.Row
    db.init(base)
    monkeypatch.setattr(jour, "_place", lambda conn: PARIS)
    yield base
    base.close()


def forecast(monkeypatch, rain=0.0, temp=8.0, start=date(2026, 12, 20)):
    days = [start + timedelta(days=k) for k in range(11)]
    stamps = [f"{d.isoformat()}T{h:02d}:00" for d in days for h in range(24)]
    many = lambda value: [value] * len(stamps)  # noqa: E731
    monkeypatch.setattr(jour, "_forecast", lambda lat, lon: {"hourly": {
        "time": stamps, "temperature_2m": many(temp), "apparent_temperature": many(temp), "precipitation_probability": many(0),
        "precipitation": many(rain / 72), "wind_speed_10m": many(5), "weather_code": many(1),
        "is_day": [int(9 <= int(t[11:13]) <= 16) for t in stamps]}})


def advice(conn, **k):
    return {c["cle"]: c["texte"] for c in conditions.conditions(conn, {}, PARIS, **k)["conseils"]}


def test_night_rain_and_hunting(conn, monkeypatch):
    forecast(monkeypatch, rain=14)
    monkeypatch.setattr(conditions, "soleil", lambda lat, lon, day: tuple(
        datetime(day.year, day.month, day.day, h, m).astimezone() for h, m in ((8, 42), (16, 57))))
    said = advice(conn, day=date(2026, 12, 24), hour=18, minutes=60)
    assert said == {"nuit": "il fera nuit (le soleil se couche à 16 h 57)", "pluie": "14 mm de pluie en trois jours"}
    assert "nuit" not in advice(conn, day=date(2026, 12, 24), hour=15, minutes=60)
    assert "encore nuit" in advice(conn, day=date(2026, 12, 24), hour=6, minutes=60)["nuit"]
    assert advice(conn, day=date(2026, 12, 26), hour=11)["sans_bois"] == "week-end de chasse"


def test_a_dry_day_says_nothing(conn, monkeypatch):
    forecast(monkeypatch, rain=2)
    assert advice(conn, day=date(2026, 12, 24), hour=13, minutes=45) == {}


def test_without_the_weather_the_night_is_still_known(conn, monkeypatch):
    def broken(lat, lon):
        raise ValueError("hors ligne")

    monkeypatch.setattr(jour, "_forecast", broken)
    assert "nuit" in advice(conn, day=date(2026, 12, 24), hour=21, minutes=60)


def test_heat_and_drying(conn, monkeypatch):
    forecast(monkeypatch, rain=12, temp=29, start=date(2026, 7, 6))
    said = advice(conn, day=date(2026, 7, 10), hour=14)
    assert said == {"foret": "29 °C : de l'ombre en forêt"}      # 12 mm par 29 °C : c'est sec
