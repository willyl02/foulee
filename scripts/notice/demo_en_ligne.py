"""Un Foulée en ligne de démonstration, pour les captures de la notice (scripts/notice/captures.py).

Tout est fictif et vit dans des dossiers temporaires : un administrateur, une coach (Alex), trois coureurs de son
groupe (Camille, avec 14 mois de données simulées, Hugo et Léna) et un compte neuf (Sam) pour la mise en route.

    uv run python scripts/notice/demo_en_ligne.py DOSSIER [PORT]

Écrit DOSSIER/comptes.json (les jetons de session, pour les captures) puis sert l'appli sur 127.0.0.1:PORT ; les
adresses app.foulee.test, relais.foulee.test et foulee.test y mènent (« --host-resolver-rules » de Chromium).
"""

import json
import os
import re
import sys
import tempfile
import threading
import time
from datetime import date, timedelta

os.environ["FOULEE_DATA"] = tempfile.mkdtemp(prefix="foulee-notice-")
os.environ["FOULEE_SECRETS"] = tempfile.mkdtemp(prefix="foulee-notice-secrets-")
os.environ["FOULEE_DOMAINE"] = "foulee.test"

import requests
import uvicorn

from foulee import db, demo, enligne_accueil, logotheque, objectifs
from foulee.enligne import create_online_app, start_server
from foulee.relais import courriel, espaces, garmin, hotes, store
from foulee.relais.app import create_relay_app
from foulee.vitrine import create_site_app

OUT = sys.argv[1]
PORT = int(sys.argv[2]) if len(sys.argv) > 2 else 8798
PASSWORD = "un-mot-de-passe-de-demo"
APP = f"http://127.0.0.1:{PORT}"


def fake_send(to, subject, text, **kwargs):
    """Pas de vrai service d'envoi : l'e-mail est écrit dans DOSSIER/courriels.txt (le code de l'inscription)."""
    with open(os.path.join(OUT, "courriels.txt"), "a", encoding="utf-8") as handle:
        handle.write(f"{to}\t{subject}\n")


courriel.ready = lambda: True  # l'inscription demande alors le code reçu par e-mail
courriel.send = fake_send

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
    for ident in ("camille", "hugo", "lena"):
        conn.execute("INSERT INTO garmin_liens(compte_id, garmin_user, jetons, relie_le, donnees, autorisations) "
                     "VALUES (?, ?, 'x', ?, 1, ?)", (runners[ident]["id"], f"g-{ident}", store.now(),
                                                     json.dumps(["ACTIVITY_EXPORT", "HEALTH_EXPORT", "WORKOUT_IMPORT"])))
    tokens = {ident: store.open_session(conn, account["id"], "notice")
              for ident, account in (("admin", admin), ("alex", alex), ("sam", sam), *runners.items())}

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
                    {"nom": "Cross du club", "date": (soon + timedelta(days=33)).isoformat(), "distance_km": 8},
                    {"nom": "10 km de la Saint-Valentin", "date": (soon + timedelta(days=61)).isoformat(), "distance_km": 10},
                    {"nom": "Trail des coteaux", "date": (soon + timedelta(days=89)).isoformat(), "distance_km": 18,
                     "d_plus_m": 450}]))

app = hotes.Dispatch(create_relay_app(), create_online_app, create_site_app)
start_server(app.app_for("app"), "127.0.0.1", PORT)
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


# Les élèves partagent avec leur coach (séances, objectif, forme)
for ident in runners:
    call(ident, "GET", "/api/bootstrap")
    call(ident, "PUT", "/api/coach/accord", json={"seances": True, "objectif": True, "gps": False, "masquer": True,
                                                   "sante": True, "poids": False, "zones": True})
# La coach propose des séances et écrit
alex_bearer = {"Authorization": f"Bearer {tokens['alex']}"}
call("alex", "GET", "/api/bootstrap")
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

with open(os.path.join(OUT, "comptes.json"), "w", encoding="utf-8") as handle:
    json.dump({"port": PORT, "jetons": tokens, "ids": {k: v["id"] for k, v in runners.items()}, "code": signup_code},
              handle)
print("prêt", flush=True)
while True:
    time.sleep(3600)
