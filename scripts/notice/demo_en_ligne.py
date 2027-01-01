"""Un Foulée en ligne de démonstration, pour les captures de la notice (scripts/notice/captures.py).

Tout est fictif et vit dans des dossiers temporaires : un administrateur, une coach (Alex), trois coureurs de son
groupe (Camille, avec 14 mois de données simulées, Hugo et Léna) et un compte neuf (Sam) pour la mise en route.

    uv run python scripts/notice/demo_en_ligne.py DOSSIER [PORT]

Écrit DOSSIER/comptes.json (les jetons de session, et celui d'un appareil déjà admis dans l'administration) puis sert l'appli sur 127.0.0.1:PORT ; les
adresses app.foulee.test, relais.foulee.test et foulee.test y mènent (« --host-resolver-rules » de Chromium).

Avec FOULEE_PARCOURS=http://127.0.0.1:17779 (carte_demo.py doit tourner), la page « Parcours » s'ouvre à tous, et Camille
habite et court à Saint-Aubin, le village inventé de la carte d'exemple. Avec FOULEE_COROS=1, des montres COROS (demo_coros.py).
"""

import bisect
import itertools
import json
import os
import random
import re
import sys
import tempfile
import threading
import time
from datetime import date, datetime, timedelta, timezone

os.environ["FOULEE_DATA"] = tempfile.mkdtemp(prefix="foulee-notice-")
os.environ["FOULEE_SECRETS"] = tempfile.mkdtemp(prefix="foulee-notice-secrets-")
os.environ["FOULEE_DOMAINE"] = "foulee.test"
if os.environ.get("FOULEE_PARCOURS"):
    os.environ.setdefault("FOULEE_OVERPASS", "http://127.0.0.1:8799/api/interpreter")   # carte_demo.py, là aussi

import requests
import uvicorn
from fit_demo import loop, step, workout_file

from foulee import db, demo, enligne_accueil, enligne_admin_code, jour, logotheque, objectifs
from foulee.enligne import create_online_app, start_server
from foulee.relais import courriel, espaces, garmin, hotes, notifs, store
from foulee.relais.app import create_relay_app
from foulee.vitrine import create_site_app
from foulee.withings import vue as withings_vue

OUT = sys.argv[1]
os.makedirs(OUT, exist_ok=True)
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 8798
PASSWORD = "un-mot-de-passe-de-demo"
APP = f"http://127.0.0.1:{PORT}"


def fake_send(to, subject, text, **kwargs):
    """Pas de vrai service d'envoi : l'e-mail est écrit dans DOSSIER/courriels.txt (le code de l'inscription), et le
    dernier, tel qu'une boîte mail le montre, dans DOSSIER/dernier-courriel.html."""
    with open(os.path.join(OUT, "courriels.txt"), "a", encoding="utf-8") as handle:
        handle.write(f"{to}\t{subject}\n")
    message = courriel.build({"nom": courriel.DEFAULT_NAME, "expediteur": "notifications@foulee.test"}, to, subject, text, **kwargs)
    with open(os.path.join(OUT, "dernier-courriel.html"), "w", encoding="utf-8") as handle:
        handle.write(message.get_body(("html",)).get_content())


courriel.ready = lambda: True  # l'inscription demande alors le code reçu par e-mail
courriel.send = fake_send
jour.weather = lambda conn, day: {**jour._demo_weather(day), "source": "Open-Meteo"}  # noqa: SLF001 (la météo du mode démo)
jour.rain_before = lambda conn, day, hour, days=3: 14.0   # il a plu : « Parcours » propose des chemins sans boue

real_summary = withings_vue.summary


def withings_summary(conn):
    """Les mesures de la démo sont simulées, sans compte Withings : la tuile, elle, montre celle d'un compte relié."""
    out = real_summary(conn)
    if out.get("corps"):
        out["etat"] = {**out["etat"], "connecte": True, "derniere_synchro": out["etat"]["derniere_synchro"] or db.now_iso()}
    return out


withings_vue.summary = withings_summary

garmin.save_app("11111111-2222-3333-4444-555555555555", "secret-de-demo", "relais.foulee.test")
with store.session() as conn:
    admin = store.create_account(conn, ident="admin", name="Administrateur du club", password=PASSWORD, role="coach",
                                 admin=True)
    alex = store.create_account(conn, ident="alex", name="Alex Moreau", password=PASSWORD, role="coach")
    runners = {}
    for ident, name in (("camille", "Camille Roux"), ("hugo", "Hugo Petit"), ("lena", "Léna Durand")):
        code = store.create_invitation(conn, alex["id"])["code"]
        runners[ident] = store.join(conn, code=code, ident=ident, name=name, password=PASSWORD)
    sam = store.create_account(conn, ident="sam", name="Sam Laurent", password=PASSWORD, role="solo")
    signup_code = store.create_invitation(conn, alex["id"])["code"]  # l'inscription des captures
    for account in (admin, alex, *runners.values()):  # une adresse confirmée, comme après une vraie inscription
        notifs.signup_email(conn, account["id"], f"{account['identifiant']}@exemple.fr", verified=True)
    # « Un bug, une idée ? » : un message de Camille, et sa réponse (déjà lue : pas d'annonce sur l'Accueil)
    conn.execute("INSERT INTO retours(compte_id, genre, titre, message, statut, reponse, cree_le, repondu_le, lu_le) "
                 "VALUES (?, 'idee', ?, ?, 'prevu', ?, ?, ?, ?)",
                 (runners["camille"]["id"], "Une tuile pour l'usure de mes chaussures",
                  "J'ai trois paires, et je note leurs kilomètres dans un carnet. Une tuile ferait mieux que moi !",
                  "Bonne idée, elle est sur la liste. Merci, Camille !", store.now(), store.now(), store.now()))
    for ident in ("camille", "hugo", "lena"):
        conn.execute("INSERT INTO garmin_liens(compte_id, garmin_user, jetons, relie_le, donnees, autorisations) "
                     "VALUES (?, ?, 'x', ?, 1, ?)", (runners[ident]["id"], f"g-{ident}", store.now(),
                                                     json.dumps(["ACTIVITY_EXPORT", "HEALTH_EXPORT", "WORKOUT_IMPORT"])))
        conn.execute("INSERT INTO garmin_recus(compte_id, type, cle, jour, contenu, recu_le) VALUES (?, 'demo', 'demo', ?, '', ?)",
                     (runners[ident]["id"], date.today().isoformat(), store.now()))   # la montre vient de se synchroniser
    tokens = {ident: store.open_session(conn, account["id"], "notice")
              for ident, account in (("admin", admin), ("alex", alex), ("sam", sam), *runners.items())}
    admin_device = enligne_admin_code.remember(conn, admin["id"], "Chrome sur Windows")

HOME = (50.01745, 11.50285)  # Saint-Aubin, le village inventé de carte_demo.py
if os.environ.get("FOULEE_PARCOURS"):
    demo.BASE_LAT, demo.BASE_LON = HOME
# Les espaces : Camille a 14 mois de montre, de Withings et de calendrier ; Hugo et Léna quelques mois
for ident, days, seed, vma in (("camille", 430, 7, 15.2), ("hugo", 150, 11, 16.4), ("lena", 150, 13, 13.8)):
    account = runners[ident]
    with espaces.using(account["id"]):
        # en pleine préparation de semi : fractionné, seuil et sortie longue ces dernières semaines
        demo._build_profile(days, seed, race_ago=48, prep_ago=26)
        if ident == "camille":
            demo._build_withings(days, seed)
            demo._build_calendar(seed)
        logotheque.choose("club", "acct-1904")
        with db.session() as conn:
            db.set_setting(conn, "profil", {"prenom": account["nom"].split()[0]})
            db.set_setting(conn, "vma_kmh", vma)
            # l'application du club dans la colonne, comme chez les membres
            db.set_setting(conn, "partenaire", {"actif": True, "nom": "Club en ligne", "adresse": "https://app.clubenligne.fr/"})
            db.set_meta(conn, "mise_en_route", "vu")
            db.set_meta(conn, enligne_accueil.META_HIDDEN, json.dumps(list(enligne_accueil.TODO)))  # un accueil installé
            db.set_meta(conn, "club_modele", store.now())
            if ident == "camille":  # des courses avant le semi, à intégrer (ou non) dans son plan
                soon = date.today()  # noqa: DTZ011 (le jour local)
                db.set_setting(conn, "objectifs_secondaires", objectifs.clean_secondaries([
                    {"nom": "Cross du club", "date": demo.sunday(soon + timedelta(days=30)).isoformat(), "distance_km": 8},
                    {"nom": "10 km de la Saint-Valentin", "date": demo.sunday(soon + timedelta(days=58)).isoformat(), "distance_km": 10},
                    {"nom": "Trail des coteaux", "date": demo.sunday(soon + timedelta(days=86)).isoformat(), "distance_km": 18,
                     "d_plus_m": 450}]))

app = hotes.Dispatch(create_relay_app(), create_online_app, create_site_app)
start_server(app.app_for("app"), "127.0.0.1", PORT, app.relay)
server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))
threading.Thread(target=server.run, daemon=True).start()
while not server.started:
    time.sleep(0.2)


def call(who: str, method: str, path: str, host: str = "app.foulee.test", **kwargs):
    headers = {"Host": host, "X-Foulee": "1", **kwargs.pop("headers", {})}
    session = requests.Session()
    session.trust_env = False  # 127.0.0.1 : sans proxy
    res = session.request(method, APP + path, headers=headers, cookies={"foulee_compte": tokens[who]}, timeout=120, **kwargs)
    res.raise_for_status()
    return res.json() if res.content else {}


# Ce que Hugo a pensé de sa dernière séance, et ses trois dernières nuits : « Mes élèves » le met « à voir d'abord »
with espaces.using(runners["hugo"]["id"]), db.session() as conn:
    last = conn.execute("SELECT id FROM activities ORDER BY start_local DESC LIMIT 1").fetchone()["id"]
    conn.execute("INSERT INTO ressentis(activity_id, rpe, note, modifie_le) VALUES (?, 9, 'Vidé dès le deuxième bloc.', ?)", (last, db.now_iso()))
    for back, hours in enumerate((5.2, 5.6, 5.3)):
        night = (date.today() - timedelta(days=back)).isoformat()  # noqa: DTZ011
        db.put_daily(conn, night, {"sleep_s": round(hours * 3600)})
# Les élèves partagent avec leur coach (séances, ressenti, objectif, forme)
for ident in runners:
    call(ident, "GET", "/api/bootstrap")
    call(ident, "PUT", "/api/coach/accord", json={"seances": True, "ressenti": True, "objectif": True, "gps": False,
                                                   "masquer": True, "sante": True, "poids": False, "zones": True})
# La coach propose des séances et écrit
alex_bearer = {"Authorization": f"Bearer {tokens['alex']}"}
call("alex", "GET", "/api/bootstrap")
call("alex", "PUT", "/api/en-ligne/a-completer", json={"masquer": "montre"})  # elle a répondu « Non » : pas de montre Garmin
today = date.today()  # noqa: DTZ011 (le jour local)
ids = [runners[i]["id"] for i in ("camille", "hugo", "lena")]
for offset, payload in ((1, {"titre": "Seuil 3 × 10 min", "sport": "course", "consigne": "Régulier, sans finir à bloc.",
                             "blocs": [{"genre": "echauffement", "duree_min": 20, "pct_vma": 65},
                                       {"genre": "corps", "nom": "Seuil", "repetitions": 3, "duree_min": 10,
                                        "pct_vma": 88, "recup_min": 2, "recup_texte": "trot"},
                                       {"genre": "calme", "duree_min": 10}]}),
                        (3, {"titre": "Footing + lignes droites", "sport": "course", "consigne": "Facile, en aisance.",
                             "blocs": [{"genre": "corps", "duree_min": 45, "pct_vma": 65},
                                       {"genre": "corps", "nom": "Lignes droites", "repetitions": 6, "distance_m": 100,
                                        "pct_vma": 100, "recup_min": 1}]}),
                        (5, {"titre": "Sortie longue", "sport": "course", "consigne": "Au feeling, boire régulièrement.",
                             "blocs": [{"genre": "corps", "duree_min": 80, "pct_vma": 68}]})):
    call("alex", "POST", "/api/v1/propositions", host="relais.foulee.test", headers=alex_bearer,
         json={"eleves": ids, "date": (today + timedelta(days=offset)).isoformat(), **payload})
for ident, text in (("camille", "Belle séance de seuil hier, les allures étaient pile dans la cible. On garde ce rythme."),):
    call("alex", "POST", f"/api/v1/fils/eleve-{runners[ident]['id']}", host="relais.foulee.test", headers=alex_bearer,
         json={"texte": text})
call("alex", "POST", "/api/v1/fils/groupe", host="relais.foulee.test", headers=alex_bearer,
     json={"texte": "Sortie longue dimanche 9 h au parc, départ du parking du stade."})
camille_bearer = {"Authorization": f"Bearer {tokens['camille']}"}
call("camille", "POST", f"/api/v1/fils/eleve-{runners['camille']['id']}", host="relais.foulee.test",
     headers=camille_bearer, json={"texte": "Merci ! Les jambes tournaient bien, je serai là dimanche."})
# Les séances que la coach avait proposées à Camille ces trois dernières semaines, et qu'elle a faites : le calendrier
# les montre en vert, avec leur esquisse (la montre nomme la séance comme celle envoyée)
WARM, COOL = {"genre": "echauffement", "duree_min": 15, "pct_vma": 65}, {"genre": "calme", "duree_min": 10}


def blocks_for(name: str) -> list[dict]:
    if m := re.match(r"Fractionné (\d+) × (\d+) m", name):
        return [WARM, {"genre": "corps", "nom": "VMA", "repetitions": int(m[1]), "distance_m": int(m[2]),
                       "pct_vma": 100, "recup_min": 2 if int(m[2]) > 500 else 1}, COOL]
    if m := re.match(r"Seuil (\d+) × (\d+) km", name):
        return [WARM, {"genre": "corps", "nom": "Seuil", "repetitions": int(m[1]), "distance_m": int(m[2]) * 1000,
                       "pct_vma": 88, "recup_min": 2}, COOL]
    if name.startswith("Côtes"):
        return [WARM, {"genre": "corps", "nom": "Côtes", "repetitions": 8, "duree_min": 1, "pct_vma": 90,
                       "recup_min": 1}, COOL]
    if name.startswith(("Sortie longue", "Trail")):
        return [{"genre": "corps", "duree_min": 90, "pct_vma": 68}]
    return [{"genre": "corps", "duree_min": 45, "pct_vma": 65}]


with espaces.using(runners["camille"]["id"]), db.session(readonly=True) as conn:
    done = conn.execute("SELECT date, name FROM activities WHERE date >= ? AND date < ? AND sport IN "
                        "('course', 'trail') ORDER BY date", ((today - timedelta(days=24)).isoformat(),
                                                             today.isoformat())).fetchall()
for row in done:
    call("alex", "POST", "/api/v1/propositions", host="relais.foulee.test", headers=alex_bearer,
         json={"eleves": [runners["camille"]["id"]], "date": row["date"], "titre": row["name"] or "Footing",
               "sport": "course", "blocs": blocks_for(row["name"] or "")})
for ident in runners:
    call(ident, "POST", "/api/coach/echange")


def seed_routes(account_id: int) -> None:
    """« Parcours » : une année de sorties sur les chemins de la carte d'exemple, une séance prévue sans durée, et des
    parcours gardés."""
    from foulee import calendrier, fitfile
    from foulee.parcours import allure, geo, mes_parcours, page, passages, prets, recettes, zones
    from foulee.parcours.generateur import Demande, chercher
    from foulee.parcours.moteur import actuel

    zone = [(50.0425, 11.475), (50.0425, 11.520), (50.034, 11.541), (50.012, 11.546), (49.996, 11.531), (49.990, 11.505), (49.997, 11.474),
            (50.015, 11.466)]
    tours = []
    for k, (size, share) in enumerate(((7000, .4), (9500, .6), (12000, .5), (8000, 0))):
        tours.append(chercher(Demande(depart=HOME, zone=zone, distance_m=size, part_chemin=share), actuel(),
                              rng=random.Random(k)).propositions)
    small, usual, long_one, tarmac = (tour[0] for tour in tours)
    found, kept_tracks = [route for tour in tours for route in tour], []
    with espaces.using(account_id), db.session() as conn:
        # les fractions des dernières semaines gardent leurs courbes, posées sur une boucle de la carte ; le reste s'efface
        loop = geo.dense(tours[2][1].trace.points, 3)
        sizes = [0.0, *itertools.accumulate(geo.metres(a, b) for a, b in zip(loop, loop[1:]))]
        height = geo.filled([p[2] for p in loop])
        for ident, blob in conn.execute("SELECT s.activity_id, s.payload FROM streams s JOIN activities a ON a.id = s.activity_id WHERE a.date >= ? "
                                        "AND a.sport = 'course' AND (a.name LIKE 'Seuil%' OR a.name LIKE 'Fractionné%' OR a.name LIKE 'Allure%')",
                                        ((today - timedelta(days=26)).isoformat(),)).fetchall():
            track = fitfile.unpack_streams(blob)
            turns = max(1, round(track["dist"][-1] / sizes[-1]))
            where = [bisect.bisect_left(sizes, d / track["dist"][-1] * turns * sizes[-1] % sizes[-1]) for d in track["dist"]]
            track.update(lat=[round(loop[k][0], 6) for k in where], lon=[round(loop[k][1], 6) for k in where], alt=[round(height[k], 1) for k in where])
            conn.execute("UPDATE streams SET payload = ? WHERE activity_id = ?", (fitfile.pack_streams(track), ident))
            conn.execute("UPDATE activities SET start_lat = ?, start_lon = ? WHERE id = ?", (*loop[0][:2], ident))
            kept_tracks.append(ident)
        marks = ",".join("?" * len(kept_tracks))
        conn.execute(f"DELETE FROM streams WHERE activity_id NOT IN ({marks}) AND activity_id IN (SELECT id FROM activities WHERE sport IN ('course','trail','marche'))", kept_tracks)
        conn.execute(f"UPDATE activities SET has_streams = 0, start_lat = NULL, start_lon = NULL WHERE id NOT IN ({marks}) AND sport IN ('course','trail','marche')", kept_tracks)

        def recorded(trace, seconds, heart):
            """Ce que la montre en aurait gardé, une mesure par seconde : plus lent dans les montées, le cœur qui suit."""
            rng, points, run = random.Random(round(seconds)), geo.dense(trace.points, 3), 0.0
            levels = geo.filled([p[2] for p in points])
            steps = [(geo.metres(a, b), allure.facteur(allure.REFERENCE, (y - z) / max(1.0, geo.metres(a, b)) * 100))
                     for a, b, z, y in zip(points, points[1:], levels, levels[1:])]
            unit, out, clock, tick = seconds / sum(size * slow for size, slow in steps), {k: [] for k in ("t", "lat", "lon", "alt", "dist", "hr", "spd")}, 0.0, 0
            for point, level, (size, slow) in zip(points, levels, steps):
                while tick <= clock:
                    for key, value in zip(out, (tick, round(point[0], 6), round(point[1], 6), round(level, 1), round(run, 1),
                                                round(heart - 12 * 2.7 ** (-tick / 240) + 9 * (slow - 1) + rng.uniform(-1, 1)), round(1 / (unit * slow), 2))):
                        out[key].append(value)
                    tick += 1
                run += size
                clock += size * slow * unit
            return out

        def outing(ident, day, name, trace, metres_, seconds, heart=146):
            points = trace.points
            conn.execute("INSERT OR REPLACE INTO activities(id, source, source_id, date, start_local, sport, name, distance_m, duration_s, "
                         "moving_s, avg_speed, start_lat, start_lon, has_streams) VALUES (?,'garmin',?,?,?,'course',?,?,?,?,?,?,?,1)",
                         (f"garmin:{ident}", ident, day.isoformat(), f"{day} 09:00:00", name, metres_, seconds, seconds,
                          metres_ / seconds, points[0][0], points[0][1]))
            conn.execute("INSERT OR REPLACE INTO streams VALUES (?,?)", (f"garmin:{ident}", fitfile.pack_streams(recorded(trace, seconds, heart))))

        for n in range(34):                                # une sortie sur cinq sur « son » tour : « Mes passages » a de quoi montrer
            route = usual if n % 5 == 1 else found[(n * 5) % len(found)]
            size = route.mesures["distance_m"]
            outing(f"p{n}", today - timedelta(days=4 + 9 * n), "Footing", route.trace, size, size * (0.318 + 0.0009 * n + 0.004 * (n % 3)),
                   heart=143 + n // 4 + n % 3)
        outing("ef", today - timedelta(days=7), "Endurance fondamentale", small.trace, 45 * 60 / 0.325, 45 * 60)
        # le dernier footing prévu, lui, a suivi un parcours gardé : « Ta semaine » et le calendrier le disent
        footing = conn.execute("SELECT source_id, date FROM activities WHERE name = 'Footing' AND source_id NOT LIKE 'p%' AND date <= ? "
                               "ORDER BY date DESC LIMIT 1", (today.isoformat(),)).fetchone()
        outing(footing["source_id"], date.fromisoformat(footing["date"]), "Footing", usual.trace, usual.mesures["distance_m"],
               usual.mesures["distance_m"] * 0.317, heart=142)
        conn.execute("DELETE FROM calendar_events WHERE date BETWEEN ? AND ? AND uid NOT LIKE 'coach:%'",
                     ((today + timedelta(days=2)).isoformat(), (today + timedelta(days=4)).isoformat()))
        conn.execute(calendrier.INSERT, ((today + timedelta(days=2)).isoformat(), None, None, 1, "Endurance fondamentale", None, None,
                                         "seance", "course", "20261201T080000Z-1799999999@demo", db.now_iso()))
        kept = [mes_parcours.save(conn, {"nom": name, "note": note, "favori": star, "points": route.trace.points, "sol": route.trace.sol})
                for route, name, note, star in ((usual, "Tour des trois étangs", "Boueux l'hiver, fontaine au km 6", True),
                                                (small, "Le petit tour du soir", "", False),
                                                (long_one, "Par la crête et les Bruyères", "La plus belle vue, à garder pour le dimanche", True),
                                                (tarmac, "Tout route, pour les jours de pluie", "", False))]
        mes_parcours.sent(conn, kept[0]["id"], {"envoye_le": store.now()})
        day = (today + timedelta(days=3)).isoformat()      # la séance de la coach, ce jour-là : le parcours s'y attache
        mes_parcours.plan(conn, kept[2]["id"], day, next((x["cle"] for x in mes_parcours.sessions(conn, day)), None))
        # le parcours de son semi, importé, avec le temps qu'elle vise ; des départs et des réglages gardés sous un nom
        found = chercher(Demande(depart=HOME, zone=zone, distance_m=21_100, part_chemin=0.2, accepter_doubles=True), actuel(), rng=random.Random(4))
        race = min((p.trace for p in found.propositions), key=lambda t: abs(geo.length(t.points) - 21_100))
        goal = page.courses(conn, today)[0]
        mes_parcours.save(conn, {"nom": "Le semi d'avril", "points": race.points, "sol": race.sol, "traits": race.traits,
                                 "infos": {"source": "gpx", "course": goal}})
        passages.update(conn, budget_s=120)                # comme le serveur : quel parcours chaque sortie a-t-elle suivi ?
        for name, (lat, lon) in (("Maison", HOME), ("Le stade", (50.0216, 11.5007))):
            recettes.garder_lieu(conn, {"nom": name, "lat": lat, "lon": lon})
        for name, wanted in (("Footing du mardi", {"distance_m": 8000, "terrain": "mixte", "part_chemin": 0.5}),
                             ("Côtes en forêt", {"distance_m": 10_000, "terrain": "trail", "part_chemin": 0.8, "cran_dplus": 5, "ambiance": ["foret"]})):
            recettes.garder_recette(conn, {"nom": name, "reglages": wanted})
        home = zones.save(conn, {"nom": "Autour de Saint-Aubin", "contour": [list(p) for p in zone], "depart": list(HOME)})
        page.read_request(conn, {"zone": home, "zone_id": home["id"], "depart": list(HOME), "depart_nom": "Départ habituel",
                                 "distance_m": 10_000, "part_chemin": 0.5, "terrain": "mixte"})
        for ahead in (0, 1):                               # « Parcours déjà prêts », comme le serveur les cherche la veille au soir
            prets.preparer(conn, actuel(), today + timedelta(days=ahead), random.Random(5))


def followed_session(account_id: int) -> None:
    """Une séance que la montre a suivie étape par étape, avec ses allures visées : « prévu, fait », et l'analyse en couleurs.
    Elle prend le dernier jour où Camille n'avait rien fait ni rien de prévu, sans déranger les autres."""
    from foulee import calendrier
    from foulee.garmin import officiel

    name, easy = "Variation d'allures", ("6:10", "5:40")
    steps = [step("warmup", 900, *easy), step("active", 90, "4:08", "3:44", "VMA"), step("active", 180, "4:41", "4:17", "Seuil"),
             step("active", 240, "5:01", "4:37", "Tempo"), step("rest", 180, *easy), loop(1, 4), step("cooldown", 600, *easy)]
    runs = [(0, 900, "5:52", 128)]
    for vma, seuil, tempo in (("3:52", "4:26", "4:46"), ("3:48", "4:33", "4:41"), ("3:57", "4:45", "4:52"), ("4:12", "4:36", "4:58")):
        runs += [(1, 90, vma, 172), (2, 180, seuil, 169), (3, 240, tempo, 160), (4, 180, "5:58", 124)]
    with espaces.using(account_id), db.session() as conn:
        taken = {row[0] for row in conn.execute("SELECT date FROM activities UNION SELECT date FROM calendar_events")}
        day = next(d for d in ((today - timedelta(days=back)).isoformat() for back in range(1, 21)) if d not in taken)
        start = datetime.fromisoformat(f"{day}T18:12:00").astimezone(timezone.utc)
        content, total = workout_file(start, name, steps, [*runs, (6, 600, "5:55", 130)])
        conn.execute("INSERT INTO activities(id, source, source_id, start_local, date, sport, name, distance_m, duration_s, moving_s, avg_speed, avg_hr, "
                     "max_hr, avg_cadence, te_aerobic, te_anaerobic, garmin_load) VALUES ('garmin:variation', 'garmin', 'variation', ?, ?, 'course', "
                     "?, ?, ?, ?, ?, ?, 174, 172, 3.6, 2.4, 141)", (f"{day} 18:12:00", day, name, total["distance_m"], total["duree_s"],
                                                                     total["duree_s"], total["distance_m"] / total["duree_s"], total["fc"]))
        conn.execute(calendrier.INSERT, (day, None, None, 1, name, None, None, "seance", "course", "demo-variation@demo", db.now_iso()))
        officiel.store_fit(conn, "variation", content)


if os.environ.get("FOULEE_PARCOURS"):
    seed_routes(runners["camille"]["id"])
followed_session(runners["camille"]["id"])
call("camille", "POST", "/api/coach/echange")              # sa coach la voit aussi
if os.environ.get("FOULEE_COROS"):
    from demo_coros import brancher
    brancher({name: account["id"] for name, account in runners.items()})
with open(os.path.join(OUT, "comptes.json"), "w", encoding="utf-8") as handle:
    json.dump({"port": PORT, "jetons": tokens, "appareil_admin": admin_device, "ids": {k: v["id"] for k, v in runners.items()},
               "code": signup_code}, handle)
print("prêt", flush=True)
while True:
    time.sleep(3600)
