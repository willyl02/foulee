"""Autour d'un parcours : « celui-là, mais… », un tracé venu d'ailleurs (GPX, une de ses sorties), le plan d'allure d'une
course, et chaque fois qu'on l'a couru."""
from __future__ import annotations

import random
from datetime import date, timedelta

import pytest
from faux_moteur import ZONE, FauxMoteur, spot
from test_enligne import login, server  # noqa: F401 — server : le serveur de test
from test_parcours_api import WANTED, admin, engine, search, wait  # noqa: F401 — l'administrateur et le faux moteur

from foulee import analysis, db, enligne, fitfile, reglages
from foulee.parcours import geo, importer, mes_parcours, moteur, page, passages, variantes
from foulee.parcours.demande import Demande
from foulee.parcours.generateur import chercher, commun
from foulee.parcours.moteur import ParcoursError, PasDeChemin, Trace
from foulee.relais import espaces

ASK = {"depart": spot(12, 12), "zone": ZONE, "distance_m": 9000.0}
FAUX = FauxMoteur()
# la plus vallonnée des six : on peut encore la vouloir « plus plate »
BASE = max((p.trace for p in chercher(Demande(**ASK), FAUX, rng=random.Random(4)).propositions), key=lambda t: t.mesures()["dplus"])


def vary(mais, base=BASE, seed=3, **more):
    return variantes.varier(base, mais, Demande(**{**ASK, **more}), FAUX, rng=random.Random(seed))


# ------------------------------------------------------------------ celui-là, mais…
@pytest.mark.parametrize("mais", variantes.MAIS)
def test_the_same_one_but(mais):
    found = vary(mais).propositions
    assert len(found) >= 2 and found[0].trace.points == BASE.points
    old = BASE.mesures()
    for p in found[1:]:
        new, shared = p.trace.mesures(), commun(p.trace, BASE, [BASE.points[0]])    # de là d'où l'on part, pas du point demandé
        assert shared >= variantes.KIN                              # c'est toujours « celui-là »
        if mais == "court":
            assert .79 <= new["distance_m"] / old["distance_m"] <= .91
        elif mais == "long":
            assert 1.08 <= new["distance_m"] / old["distance_m"] <= 1.26
        else:
            assert abs(new["distance_m"] / old["distance_m"] - 1) <= .055
        if mais == "plat":
            assert new["dplus"] < old["dplus"]
        elif mais in ("chemin", "route"):
            assert new[mais] - old[mais] >= .07
        elif mais == "ailleurs":
            assert shared <= .75
        assert all(geo.inside(q, ZONE) for q in p.trace.points)


def test_a_wish_and_its_places_are_kept():
    place = BASE.points[len(BASE.points) // 3][:2]
    for p in vary("court", passages=[place]).propositions[1:]:
        assert min(geo.metres(q, place) for q in p.trace.points) < 200
    assert variantes.demande_pour(Demande(**ASK, nuit=True, cran_dplus=5), BASE, "plat").nuit
    asked = variantes.demande_pour(Demande(**{**ASK, "depart": spot(5, 5)}), BASE, "chemin")
    assert asked.depart == BASE.points[0][:2] and asked.arrivee is None and asked.part_chemin == pytest.approx(BASE.mesures()["chemin"] + .2)


def test_again_shows_others_and_nothing_is_said_plainly():
    d, seen = Demande(**ASK), []
    for turn in range(3):
        out = variantes.varier(BASE, "ailleurs", d, FAUX, rng=random.Random(turn), deja=seen)
        for p in out.propositions[1:]:
            assert all(commun(p.trace, old, [BASE.points[0][:2]]) < variantes.SEEN for old in seen)
            seen.append(p.trace)
    assert len(seen) > 8
    flat = FAUX.relier([spot(4, 6), spot(8, 6), spot(8, 10), spot(4, 10), spot(4, 6)])
    done = vary("plat", base=flat)
    assert done.propositions == [] and done.constat["quoi"] == "fini" and "variante plus plate" in done.constat["texte"]


def test_from_a_route_outside_the_zone_and_from_a_to_b():
    small = [spot(10, 10), spot(12, 10), spot(12, 12), spot(10, 12)]
    assert len(vary("court", zone=small).propositions) >= 2           # un parcours d'ailleurs : la zone du jour ne l'enferme pas
    one_way = FAUX.relier([spot(5, 5), spot(14, 12)])
    for p in variantes.varier(one_way, "long", Demande(**ASK), FAUX, rng=random.Random(2)).propositions[1:]:
        assert geo.metres(p.trace.points[0], one_way.points[0]) < 50 and geo.metres(p.trace.points[-1], one_way.points[-1]) < 50
    with pytest.raises(ParcoursError, match="recharge la page"):
        vary("bleu")


# ------------------------------------------------------------------ un tracé venu d'ailleurs
def gpx(points, name="Ma course", kind="trk"):
    tag, row = ("trkpt", "trkseg") if kind == "trk" else ("rtept", None)
    rows = "".join(f'<{tag} lat="{a}" lon="{b}">' + (f"<ele>{z}</ele>" if z is not None else "") + f"</{tag}>" for a, b, z in points)
    body = f"<{row}>{rows}</{row}>" if row else rows
    return (f'<?xml version="1.0"?>\n<gpx version="1.1" xmlns="http://www.topografix.com/GPX/1/1"><metadata><name>Site</name></metadata>'
            f"<wpt lat=\"1\" lon=\"2\"/><{kind}><name>{name}</name>{body}</{kind}></gpx>")


def wobble(points, seed=1, metres_=3):
    """La même trace, telle qu'une montre l'aurait vue."""
    rng, out, dy, dx = random.Random(seed), [], 0.0, 0.0
    for a, b, z in geo.dense(points, 4):
        dy, dx = .95 * dy + rng.gauss(0, .31 * metres_), .95 * dx + rng.gauss(0, .31 * metres_)
        out.append((round(a + dy / geo.M_LAT, 6), round(b + dx / (geo.M_LAT * .656), 6), z))
    return out


class Precis(FauxMoteur):
    """Comme le vrai moteur, il accroche un point au milieu d'une voie, pas seulement à un carrefour."""

    def _hook(self, point):
        best = None
        for a in self.nodes:
            for b in ((a[0] + 1, a[1]), (a[0], a[1] + 1)):
                if b not in self.nodes or geo.metres(self.nodes[a], point) > 500:
                    continue
                (y1, x1, z1), (y2, x2, z2), k = self.nodes[a], self.nodes[b], .656
                dy, dx = y2 - y1, (x2 - x1) * k
                t = max(0, min(1, ((point[0] - y1) * dy + (point[1] - x1) * k * dx) / (dy * dy + dx * dx)))
                spot_ = (round(y1 + t * dy, 6), round(x1 + t * (x2 - x1), 6), round(z1 + t * (z2 - z1), 1))
                away = geo.metres(spot_, point)
                if best is None or away < best[0]:
                    best = away, spot_, a, b, self.ground(a, b)
        if best is None or best[0] > moteur.FAR_M:
            raise PasDeChemin("depart")
        return best[1:]

    def relier(self, points, **kwargs):
        if self.arrete:
            return super().relier(points, **kwargs)
        (p, a, b, g), (q, c, d, h) = self._hook(points[0]), self._hook(points[-1])
        if {a, b} == {c, d}:
            return Trace([p, q], g, "A")
        ways = []
        for u in (a, b):
            for v in (c, d):
                middle = Trace([self.nodes[u]], "") if u == v else super().relier([self.nodes[u][:2], self.nodes[v][:2]])
                trace = Trace([p, *middle.points, q], g + middle.sol + h, "A" * (len(middle.sol) + 2))
                ways.append((geo.length(trace.points), trace))
        trace = min(ways, key=lambda x: x[0])[1]
        keep = [k for k in range(len(trace.points)) if not k or geo.metres(trace.points[k], trace.points[k - 1]) > .2]
        return Trace([trace.points[k] for k in keep], "".join(trace.sol[k - 1] for k in keep[1:]), "A" * (len(keep) - 1))


PRECIS = Precis()


def test_a_gpx_finds_its_ground_again():
    name, points = importer.lire_gpx("\ufeff" + gpx(wobble(BASE.points)))
    assert name == "Ma course" and len(points) > 500
    found = importer.reconnaitre(points, PRECIS)
    old, new = BASE.mesures(), found.mesures()
    assert new["distance_m"] == pytest.approx(old["distance_m"], rel=.02) and new["inconnu"] < .05
    assert new["chemin"] == pytest.approx(old["chemin"], abs=.04) and new["dplus"] == pytest.approx(old["dplus"], abs=12)
    assert commun(found, BASE, []) > .8 and len(found.sol) == len(found.traits) == len(found.points) - 1
    # une route sans altitude, et une course là où la carte ne connaît rien
    name, points = importer.lire_gpx(gpx([(a, b, None) for a, b, _ in BASE.points], kind="rte"))
    assert points[0][2] is None and importer.reconnaitre(points, PRECIS).mesures()["inconnu"] < .05
    lost = importer.reconnaitre([(48.0 + k * .001, 2.0, 50.0 + k) for k in range(60)], FAUX)
    assert set(lost.sol) == {"i"} and lost.mesures()["distance_m"] == pytest.approx(59 * 111.2, rel=.01)
    assert set(importer.reconnaitre(points, None).sol) == {"i"}                     # sans moteur, le tracé reste
    assert set(importer.reconnaitre(points, FauxMoteur(arrete=True)).sol) == {"i"}


def test_a_there_and_back_is_not_a_mistake():
    out = FAUX.relier([spot(6, 6), spot(12, 6)]).points
    found = importer.reconnaitre(wobble([*out, *out[::-1][1:]]), PRECIS)
    assert found.mesures()["distance_m"] == pytest.approx(2 * geo.length(out), rel=.03)


@pytest.mark.parametrize("text", ["", "bonjour", "<html></html>", '<gpx><trk><trkseg><trkpt lat="1" lon="2"/></trkseg></trk></gpx>', None,
                                  '<!DOCTYPE gpx [<!ENTITY a "b">]><gpx><trk/></gpx>', '<gpx><trk><trkpt lat="x" lon="2"/></trk>',
                                  '<gpx><wpt lat="1" lon="2"/><wpt lat="1.1" lon="2"/></gpx>'])
def test_wrong_files_are_refused(text):
    with pytest.raises(ParcoursError, match="GPX"):
        importer.lire_gpx(text)


def test_too_short_too_long_too_big():
    with pytest.raises(ParcoursError, match="100 m"):
        importer.reconnaitre([(49.0, 3.0, None), (49.0002, 3.0, None)], FAUX)
    with pytest.raises(ParcoursError, match="200 km"):
        importer.reconnaitre([(45.0, 3.0, None), (48.0, 3.0, None)], FAUX)
    with pytest.raises(ParcoursError, match="trop gros"):
        importer.lire_gpx("<gpx>" + " " * importer.MAX_FILE)


# ------------------------------------------------------------------ chaque fois que je l'ai couru
@pytest.fixture()
def conn(isolated):
    with db.session() as c:
        yield c


def outing(conn, ident, day, points, pace=330, heart=150, pauses=(), sport="course"):
    """Une sortie : ce que la montre garde d'un tracé couru à cette allure."""
    marks = geo.resample(points, 1000 / pace)
    clock, now = [], 0
    for k in range(len(marks)):
        clock.append(now)
        now += 1 + (120 if k in pauses else 0)
    size = geo.length(points)
    streams = {"t": clock, "lat": [p[0] for p in marks], "lon": [p[1] for p in marks], "hr": [heart] * len(marks),
               "dist": [min(size, k * 1000 / pace) for k in range(len(marks))]}
    conn.execute("INSERT INTO activities(id, source, source_id, date, start_local, sport, name, distance_m, duration_s, start_lat, start_lon, "
                 "has_streams) VALUES (?, 'garmin', ?, ?, ?, ?, 'Footing', ?, ?, ?, ?, 1)",
                 (ident, ident, day, f"{day} 09:00:00", sport, size, now, *marks[0]))
    conn.execute("INSERT INTO streams VALUES (?, ?)", (ident, fitfile.pack_streams(streams)))


def test_every_time_it_was_run(conn):
    loop, other = BASE.points, chercher(Demande(**ASK), FAUX, rng=random.Random(9)).propositions[2].trace
    kept = mes_parcours.save(conn, {"nom": "Mon tour", "points": loop, "sol": BASE.sol})
    size, half = geo.length(loop), len(loop) // 3
    home = FAUX.relier([spot(9, 12), spot(12, 12)]).points
    outing(conn, "simple", "2026-12-01", loop, pace=330, heart=150, pauses=(700,))
    outing(conn, "envers", "2026-12-03", loop[::-1], pace=320)
    outing(conn, "ailleurs", "2026-12-05", [*loop[half:], *loop[1:half + 1]], pace=340)          # prise d'un autre endroit
    outing(conn, "deux", "2026-12-07", [*loop, *loop[1:]], pace=350)
    outing(conn, "approche", "2026-12-09", [*home, *loop[1:], *home[::-1][1:]], pace=300, heart=160)
    outing(conn, "autre", "2026-12-11", other.points)
    outing(conn, "bout", "2026-12-13", loop[:2 * len(loop) // 3])
    outing(conn, "velo", "2026-12-14", loop, sport="velo")
    assert passages.update(conn) and passages.update(conn)
    rows = passages.liste(conn, kept["id"])
    assert [r["activite"] for r in rows] == ["approche", "deux", "deux", "ailleurs", "envers", "simple"]
    by = {r["activite"]: r for r in rows}
    # le parcours seul : ni la pause, ni l'aller et le retour jusqu'à lui
    assert by["simple"]["secondes"] == pytest.approx(size * .33, rel=.02) and by["simple"]["fc"] == 150
    assert by["approche"]["allure_s"] == pytest.approx(300, abs=6) and by["approche"]["distance_m"] == pytest.approx(size, rel=.03)
    assert by["envers"]["sens"] == -1 and by["simple"]["sens"] == 1
    assert passages.resume(conn)[kept["id"]] == {"nombre": 6, "dernier": "2026-12-09", "meilleur_s": min(r["secondes"] for r in rows)}
    # une sortie de plus ne fait relire qu'elle ; un tracé retouché, tout
    outing(conn, "neuve", "2026-12-20", loop)
    passages.update(conn, [kept["id"]])
    assert len(passages.liste(conn, kept["id"])) == 7
    mes_parcours.save(conn, {"id": kept["id"], "points": other.points, "sol": other.sol})
    assert passages.liste(conn, kept["id"]) == []
    passages.update(conn)
    assert [r["activite"] for r in passages.liste(conn, kept["id"])] == ["autre"]
    mes_parcours.delete(conn, kept["id"])
    assert conn.execute("SELECT COUNT(*) FROM parcours_passages").fetchone()[0] == 0


def test_there_and_back_on_the_same_road_is_run_once(conn):
    """Au bout de la route et retour : chaque repère se voit deux fois, dans les deux sens, et ce n'est qu'une sortie."""
    road = FAUX.relier([spot(4, 10), spot(16, 10)]).points
    kept = mes_parcours.save(conn, {"nom": "Au bout et retour", "points": [*road, *road[::-1][1:]], "sol": "r" * (2 * len(road) - 2)})
    outing(conn, "midi", "2026-11-19", [*road, *road[::-1][1:]], pace=330)
    outing(conn, "aller", "2026-11-18", road)
    passages.update(conn)
    (run,) = passages.liste(conn, kept["id"])
    assert run["activite"] == "midi" and run["secondes"] == pytest.approx(2 * geo.length(road) * .33, rel=.02)


def test_a_detour_on_the_way_is_part_of_the_run(conn):
    """Presque rentré, on refait souvent un pâté de maisons pour arrondir : le temps est celui de toute la sortie, pas celui des neuf
    dixièmes d'avant."""
    loop = BASE.points
    kept = mes_parcours.save(conn, {"nom": "Mon tour", "points": loop, "sol": BASE.sol})
    size = geo.length(loop)

    def with_detour(share, metres):
        at = next(k for k in range(len(loop)) if geo.length(loop[:k + 1]) >= share * size)
        lat, lon = loop[at][:2]
        away = [(lat + k * 20 / 111_195, lon + k * 20 / 73_000) for k in range(1, round(metres / 2 / 28.3) + 1)]    # en biais : hors des rues
        return [p[:2] for p in loop[:at + 1]] + away + away[::-1][1:] + [p[:2] for p in loop[at:]]

    for ident, day, share, metres in (("fin", "2026-11-19", .95, 420), ("milieu", "2026-11-18", .6, 600), ("trop", "2026-11-17", .5, .2 * size)):
        outing(conn, ident, day, with_detour(share, metres), pace=330)
    passages.update(conn)
    runs = {r["activite"]: r for r in passages.liste(conn, kept["id"])}
    assert set(runs) == {"fin", "milieu"}                                       # un cinquième de plus, c'est une autre sortie
    assert runs["fin"]["distance_m"] == pytest.approx(size + 420, rel=.01) and runs["fin"]["secondes"] == pytest.approx((size + 420) * .33, rel=.01)
    assert runs["milieu"]["secondes"] == pytest.approx((size + 600) * .33, rel=.01)


def test_a_run_knows_the_route_it_followed(conn):
    kept = mes_parcours.save(conn, {"nom": "Mon tour", "points": BASE.points, "sol": BASE.sol})
    outing(conn, "midi", "2026-11-19", BASE.points)
    outing(conn, "deux", "2026-11-17", [*BASE.points, *BASE.points[1:]])
    outing(conn, "autre", "2026-11-18", FAUX.relier([spot(4, 10), spot(16, 10)]).points)
    week = date(2026, 11, 16), date(2026, 11, 22)
    assert passages.suivis(conn, *week) == {}                                  # pas encore cherché
    passages.update(conn)
    found = passages.suivis(conn, *week)
    assert set(found) == {"midi", "deux"} and found["midi"]["tours"] == 1 and found["deux"]["tours"] == 2
    assert found["midi"] == {"id": kept["id"], "nom": "Mon tour", "tours": 1, "secondes": passages.liste(conn, kept["id"])[0]["secondes"]}
    assert passages.suivis(conn, date(2026, 10, 1), date(2026, 10, 31)) == {}
    # deux parcours presque pareils : celui qui était prévu ce jour-là
    twin = mes_parcours.save(conn, {"nom": "Le même, à midi", "points": BASE.points, "sol": BASE.sol})
    mes_parcours.plan(conn, twin["id"], "2026-11-19", None, today=date(2026, 11, 15))
    passages.update(conn)
    assert passages.suivis(conn, *week)["midi"]["nom"] == "Le même, à midi"
    # et un espace d'avant les parcours n'en sait rien, sans erreur
    conn.execute("DROP TABLE parcours_passages")
    assert passages.suivis(conn, *week) == {}


def test_a_new_run_is_looked_at_as_it_comes(conn):
    """La montre envoie la sortie : le calendrier peut dire aussitôt quel parcours c'était."""
    kept = mes_parcours.save(conn, {"nom": "Mon tour", "points": BASE.points, "sol": BASE.sol})
    outing(conn, "midi", "2026-11-19", BASE.points)
    streams = fitfile.unpack_streams(conn.execute("SELECT payload FROM streams").fetchone()[0])
    analysis.store_activity_streams(conn, "midi", {"streams": streams}, None, db.get_settings(conn), analysis.hr_profile(conn, db.get_settings(conn)))
    assert [r["activite"] for r in passages.liste(conn, kept["id"])] == ["midi"]
    # relue avec un autre tracé, elle n'y est plus passée
    elsewhere = FAUX.relier([spot(4, 10), spot(16, 10)]).points
    streams.update(lat=[p[0] for p in elsewhere], lon=[p[1] for p in elsewhere], t=list(range(len(elsewhere))), hr=[], dist=[])
    analysis.store_activity_streams(conn, "midi", {"streams": streams}, None, db.get_settings(conn), analysis.hr_profile(conn, db.get_settings(conn)))
    assert passages.liste(conn, kept["id"]) == []


def test_a_long_history_waits_for_the_next_turn(conn):
    kept = mes_parcours.save(conn, {"nom": "Mon tour", "points": BASE.points, "sol": BASE.sol})
    for k in range(4):
        outing(conn, f"a{k}", f"2026-11-1{k}", BASE.points)
    assert passages.update(conn, budget_s=-1) is False and passages.liste(conn, kept["id"]) == []
    assert passages.update(conn) is True and len(passages.liste(conn, kept["id"])) == 4


def test_a_broken_track_is_not_a_run(conn):
    mark = passages.Repere(BASE.points)
    assert passages.reconnaitre(mark, {}) == [] and passages.reconnaitre(mark, {"t": [1], "lat": [1], "lon": [1]}) == []
    holes = {"t": list(range(3000)), "lat": [None] * 3000, "lon": [None] * 3000, "hr": [None] * 3000}
    assert passages.reconnaitre(mark, holes) == []


# ------------------------------------------------------------------ la course
def test_my_race(conn):
    today = date.today()
    race = {"nom": "Semi", "date": (today + timedelta(days=60)).isoformat(), "distance_km": 21.1, "temps_cible": "1:35:00"}
    reglages.apply(conn, {"objectif": race, "objectifs_secondaires": [{"nom": "Passée", "date": "2020-01-01", "distance_km": 10}]})
    (one,) = page.courses(conn, today)
    assert one == {"id": "principal", "nom": "Semi", "date": race["date"], "distance_m": 21100, "secondes": 5700}
    kept = mes_parcours.save(conn, {"nom": "Le semi", "points": BASE.points, "sol": BASE.sol,
                                    "infos": {"source": "gpx", "course": {**one, "note": "x" * 9000}}})
    assert kept["infos"]["course"] == {"id": "principal", "nom": "Semi", "date": race["date"], "secondes": 5700}
    # un temps changé garde le reste ; la course enlevée s'en va
    kept = mes_parcours.save(conn, {"id": kept["id"], "infos": {"course": {**one, "secondes": 5600}}})
    assert kept["infos"] == {"source": "gpx", "course": {"id": "principal", "nom": "Semi", "date": race["date"], "secondes": 5600}}
    assert mes_parcours.save(conn, {"id": kept["id"], "infos": {"course": None}})["infos"] == {"source": "gpx"}


# ------------------------------------------------------------------ par la page
def test_through_the_page(admin, monkeypatch):  # noqa: F811
    first = search(admin)["propositions"][0]
    base = {k: first[k] for k in ("points", "sol", "traits")}
    before = admin.get("/api/parcours").json()["derniere"]
    assert admin.post("/api/parcours/recherche", json={**WANTED, "base": base, "mais": "court"}).status_code == 200
    state = wait(admin)
    assert state["propositions"][0]["origine"] is True and len(state["propositions"]) >= 2
    assert all(p["mesures"]["distance_m"] < first["mesures"]["distance_m"] for p in state["propositions"][1:])
    assert admin.get("/api/parcours").json()["derniere"] == before              # mes réglages, eux, n'ont pas bougé
    assert admin.post("/api/parcours/recherche", json={**WANTED, "base": base, "mais": "?"}).status_code == 400
    assert admin.post("/api/parcours/recherche", json={**WANTED, "base": {"points": []}, "mais": "court"}).status_code == 400

    monkeypatch.setattr(moteur, "actuel", lambda: PRECIS)
    text = gpx(wobble([tuple(p) for p in first["points"]]), name="Course du village")
    found = admin.post("/api/parcours/importer", json={"gpx": text}).json()
    assert found["nom"] == "Course du village" and found["source"] == "gpx" and found["mesures"]["inconnu"] < .05
    assert admin.post("/api/parcours/importer", json={"gpx": "?"}).status_code == 400
    assert admin.post("/api/parcours/importer", json={"activite": "garmin:absente"}).status_code == 400

    plan = admin.post("/api/parcours/allures", json={**{k: found[k] for k in ("points", "sol", "traits")}, "secondes": 2700}).json()
    assert plan[-1]["cumul"] == 2700 and len(plan) == int(found["mesures"]["distance_m"] // 1000) + 1
    assert admin.post("/api/parcours/allures", json={"points": found["points"], "sol": found["sol"], "secondes": 5}).status_code == 400

    kept = admin.post("/api/parcours/mes", json={"nom": "Village", **{k: found[k] for k in ("points", "sol", "traits")}, "infos": {"source": "gpx"}}).json()
    with espaces.using(1), db.session() as c:
        outing(c, "garmin:1", "2026-12-01", [tuple(p) for p in kept["points"]])
    runs = admin.get(f"/api/parcours/mes/{kept['id']}/passages").json()
    assert runs["complet"] and [r["activite"] for r in runs["passages"]] == ["garmin:1"]
    assert admin.get("/api/parcours/passages").json()["parcours"][kept["id"]]["nombre"] == 1
    assert admin.get("/api/parcours/mes/absent/passages").status_code == 404
    # le calendrier, la semaine, la journée et la séance disent quel parcours c'était
    today = date.today()
    with espaces.using(1), db.session() as c:
        outing(c, "garmin:2", today.isoformat(), [tuple(p) for p in kept["points"]])
    assert enligne.find_runs() >= 1 and enligne.find_runs() == 0
    followed = {"id": kept["id"], "nom": kept["nom"], "tours": 1}
    seen = lambda x: {k: (x["parcours"] or {}).get(k) for k in followed}  # noqa: E731
    week = admin.get("/api/semaine").json()
    assert [seen(s) for d in week["jours"] for s in d["seances"]] == [followed]
    assert [seen(s) for s in admin.get("/api/calendrier", params={"start": today.isoformat(), "end": today.isoformat()}).json()["seances"]] == [followed]
    assert [seen(s) for s in admin.get("/api/jour").json()["faites"]] == [followed]
    assert seen(admin.get("/api/activities/garmin:2").json()) == followed
    assert admin.get("/api/parcours").json()["parcours"][0]["passages"] == {"nombre": 2, "dernier": today.isoformat(), "meilleur_s": runs["passages"][0]["secondes"]}
    again = admin.post("/api/parcours/importer", json={"activite": "garmin:1"}).json()
    assert again["source"] == "sortie" and again["nom"] == "Footing du 1/12" and again["mesures"]["chemin"] == pytest.approx(kept["mesures"]["chemin"], abs=.05)
