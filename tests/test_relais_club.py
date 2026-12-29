"""Relais, étapes 2 à 5 : l'accord et l'extrait partagé, les messages, les séances proposées, la vue du coach."""

import json
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from foulee import coach, config, db
from foulee.relais import club, store
from foulee.relais.app import create_relay_app

PASSWORD = "un-mot-de-passe-solide"


@pytest.fixture
def relay(monkeypatch):
    client = TestClient(create_relay_app())

    def send(method, url, *, headers, payload):
        path = url.split("://", 1)[1].split("/", 1)[1]
        response = client.request(method, "/" + path, headers=headers, json=payload)
        return response.status_code, response.json() if response.content else {}

    monkeypatch.setattr(coach, "transport", send)
    with store.session() as conn:
        store.create_account(conn, ident="sophie", name="Sophie R.", password=PASSWORD, role="coach", admin=True)
    return client


def token(client, ident):
    return {"Authorization": "Bearer " + client.post("/api/v1/connexion", json={
        "identifiant": ident, "mot_de_passe": PASSWORD}).json()["jeton"]}


def join(client, coach_headers, ident, name):
    code = client.post("/api/v1/invitations", headers=coach_headers).json()["invitation"]["code"]
    res = client.post("/api/v1/inscription", json={"code": code, "identifiant": ident, "nom": name,
                                                   "mot_de_passe": PASSWORD})
    return {"Authorization": "Bearer " + res.json()["jeton"]}, res.json()["compte"]["id"]


def session(key, day, **extra):
    return {"cle": key, "date": day.isoformat(), "debut": f"{day.isoformat()} 18:00:00", "sport": "course",
            "nom": "Seuil 3 × 10 min", "distance_m": 12400, "duree_s": 3420, "allure": "4:38 /km", "fc_moy": 158,
            "charge": 120, **extra}


def test_share_needs_accord_and_follows_it(relay):
    sophie = token(relay, "sophie")
    lucas, lucas_id = join(relay, sophie, "lucas", "Lucas B.")
    today = club._today()  # la date du relais (heure de Paris), pas celle de la machine de test
    payload = {"seances": [session("garmin:1", today, trace=[[49.0, 3.4], [49.01, 3.41]])],
               "jours": [{"date": today.isoformat(), "sommeil_h": 7.5, "vfc": 61, "poids_kg": 70.2}],
               "profil": {"vma_kmh": 17, "objectif": {"nom": "Semi de Reims", "date": (today + timedelta(days=30))
                                                      .isoformat(), "temps_cible": "1:35:00"}}}
    refused = relay.put("/api/v1/partage", headers=lucas, json=payload)
    assert refused.status_code == 400 and "partages" in refused.json()["detail"]
    relay.put("/api/v1/partage/accord", headers=lucas, json={"seances": True, "objectif": True, "gps": False,
                                                              "sante": True, "poids": False})
    assert relay.put("/api/v1/partage", headers=lucas, json=payload).json()["seances"] == 1
    page = relay.get(f"/api/v1/eleves/{lucas_id}/fiche", headers=sophie).json()
    assert page["seances"][0]["nom"] == "Seuil 3 × 10 min" and page["seances"][0]["trace"] is False
    assert page["jours"] == [{"date": today.isoformat(), "sommeil_h": 7.5, "vfc": 61}]  # pas le poids
    assert page["objectif"]["dans_jours"] == 30
    # Une case décochée efface tout de suite
    relay.put("/api/v1/partage/accord", headers=lucas, json={"seances": False, "objectif": True})
    page = relay.get(f"/api/v1/eleves/{lucas_id}/fiche", headers=sophie).json()
    assert page["seances"] == [] and page["jours"] == []
    with store.session() as conn:
        assert json.loads(conn.execute("SELECT contenu FROM partages").fetchone()[0])["seances"] == []


def test_clean_share_drops_old_and_unknown():
    old = date.today() - timedelta(days=40)
    cleaned = club.clean_share({"seances": [session("garmin:9", old), session("garmin:8", date.today(), pirate="x"),
                                            {"cle": "bad key!", "date": date.today().isoformat()}],
                                "profil": {"vma_kmh": 99}})
    assert [s["cle"] for s in cleaned["seances"]] == ["garmin:8"]
    assert "pirate" not in cleaned["seances"][0] and cleaned["profil"] == {}


def test_messages_threads_and_access(relay):
    sophie = token(relay, "sophie")
    lucas, lucas_id = join(relay, sophie, "lucas", "Lucas B.")
    emma, emma_id = join(relay, sophie, "emma", "Emma L.")
    relay.post(f"/api/v1/fils/eleve-{lucas_id}", headers=lucas, json={"texte": "Dernier bloc dur."})
    relay.post("/api/v1/fils/groupe", headers=sophie, json={"texte": "Sortie longue dimanche 9 h"})
    # Emma ne voit pas la conversation de Lucas
    assert relay.get(f"/api/v1/fils/eleve-{lucas_id}", headers=emma).status_code == 403
    assert relay.post(f"/api/v1/fils/seance-{lucas_id}-garmin:1", headers=emma, json={"texte": "x"}).status_code == 403
    news = relay.get("/api/v1/nouveautes", headers=sophie).json()
    assert news["non_lus"] == 1
    threads = relay.get("/api/v1/fils", headers=sophie).json()["fils"]
    assert threads[0]["fil"] == "groupe"
    lucas_thread = next(t for t in threads if t["fil"] == f"eleve-{lucas_id}")
    assert lucas_thread["titre"] == "Lucas B." and lucas_thread["non_lus"] == 1
    read = relay.get(f"/api/v1/fils/eleve-{lucas_id}", headers=sophie).json()
    assert read["messages"][0]["texte"] == "Dernier bloc dur." and read["messages"][0]["auteur"]["nom"] == "Lucas B."
    assert relay.get("/api/v1/nouveautes", headers=sophie).json()["non_lus"] == 0
    assert relay.get("/api/v1/nouveautes", headers=emma).json()["non_lus"] == 1  # le message du groupe
    # Épingler : le coach seulement
    pinned = relay.get("/api/v1/fils/groupe", headers=emma).json()["messages"][0]["id"]
    assert relay.post(f"/api/v1/messages/{pinned}/epingle", headers=emma, json={}).status_code == 403
    assert relay.post(f"/api/v1/messages/{pinned}/epingle", headers=sophie, json={}).status_code == 200
    assert relay.get("/api/v1/fils/groupe", headers=emma).json()["messages"][0]["epingle"] is True
    # Retirer un élève efface ses conversations
    relay.delete(f"/api/v1/eleves/{lucas_id}", headers=sophie)
    with store.session() as conn:
        assert conn.execute("SELECT COUNT(*) FROM messages WHERE fil LIKE 'eleve-%'").fetchone()[0] == 0


def test_proposals_status_and_overview(relay):
    sophie = token(relay, "sophie")
    lucas, lucas_id = join(relay, sophie, "lucas", "Lucas B.")
    today = club._today()
    blocks = [{"nom": "Échauffement", "duree_min": 20, "pct_vma": 65, "genre": "echauffement"},
              {"nom": "Seuil", "repetitions": 3, "duree_min": 10, "pct_vma": 88, "recup_min": 2}]
    res = relay.post("/api/v1/propositions", headers=sophie, json={
        "eleves": [lucas_id], "date": today.isoformat(), "titre": "Seuil 3 × 10", "sport": "course", "blocs": blocks})
    assert res.status_code == 200, res.text
    bad = relay.post("/api/v1/propositions", headers=sophie, json={"eleves": [999], "date": today.isoformat(),
                                                                   "titre": "x", "blocs": blocks})
    assert bad.status_code == 400
    relay.put("/api/v1/partage/accord", headers=lucas, json={})
    relay.put("/api/v1/partage", headers=lucas, json={"seances": [session("garmin:1", today)]})
    mine = relay.get("/api/v1/moi/coach", headers=lucas).json()
    assert mine["propositions"][0]["statut"] == "fait" and mine["coach"]["nom"] == "Sophie R."
    group = relay.get("/api/v1/groupe", headers=sophie).json()["eleves"][0]
    assert group["derniere_seance"]["nom"] == "Seuil 3 × 10 min"
    assert group["semaine"]["prevues"] == 1 and group["semaine"]["faites"] == 1
    assert len(group["bande"]) == 7
    assert next(d for d in group["bande"] if d["date"] == today.isoformat()) == {
        "date": today.isoformat(), "etat": "fait", "titre": "Seuil 3 × 10 min", "coach": True}
    detail = relay.get(f"/api/v1/eleves/{lucas_id}/seances/garmin:1", headers=sophie).json()
    assert detail["proposition"]["titre"] == "Seuil 3 × 10" and detail["fil"] == f"seance-{lucas_id}-garmin:1"
    relay.post("/api/v1/modeles", headers=sophie, json={"titre": "Seuil 3 × 10", "blocs": blocks})
    assert relay.get("/api/v1/modeles", headers=sophie).json()["modeles"][0]["blocs"][1]["repetitions"] == 3
    assert relay.post("/api/v1/propositions", headers=lucas, json={}).status_code == 403


def test_trace_mask_hides_home():
    lat0, lon0 = 49.0, 3.4
    points = [(lat0 + i * 0.001, lon0) for i in range(30)] + [(lat0 + (29 - i) * 0.001, lon0 + 0.0002)
                                                               for i in range(30)]
    streams = {"lat": [p[0] for p in points], "lon": [p[1] for p in points]}
    masked = coach.trace_points(streams, True)
    assert all(coach._haversine(tuple(p), (lat0, lon0)) > 500 for p in masked)
    assert len(coach.trace_points(streams, False)) == 60


def test_pace_and_block_text():
    assert coach.pace_for(17, 88) == "4:01 /km"
    text = coach.block_text({"nom": "Seuil", "repetitions": 3, "duree_min": 10, "pct_vma": 88, "recup_min": 2}, 17)
    assert text == "Seuil : 3 × 10 min à 88 % VMA (4:01 /km), récup 2 min"


def test_demo_student_end_to_end(relay, monkeypatch):
    """Le profil démo rejoint le coach, partage ses 4 semaines fictives et reçoit la séance proposée."""
    from foulee import demo

    sophie = token(relay, "sophie")
    code = relay.post("/api/v1/invitations", headers=sophie).json()["invitation"]["code"]
    demo.build(days=45, second_profile=False)
    assert config.is_demo()
    with db.session() as conn:
        coach.join(conn, "https://relais.test", code=code, ident="demo.eleve", name="Élève démo", password=PASSWORD)
        result = coach.set_accord(conn, {"seances": True, "objectif": True, "gps": True, "masquer": True})
        assert result["accord"]["gps"] is True and result["echange"]["envoi"]["seances"] > 5
    student = relay.get("/api/v1/groupe", headers=sophie).json()["eleves"][0]
    assert student["nom"] == "Élève démo" and student["seances_28j"] > 5
    assert student["objectif"]["nom"]
    page = relay.get(f"/api/v1/eleves/{student['id']}/fiche", headers=sophie).json()
    assert any(s["trace"] for s in page["seances"])  # tracés partagés, départ et arrivée masqués
    relay.post("/api/v1/propositions", headers=sophie, json={
        "eleves": [student["id"]], "date": (date.today() + timedelta(days=2)).isoformat(), "titre": "Seuil 3 × 10",
        "sport": "course", "blocs": [{"nom": "Seuil", "repetitions": 3, "duree_min": 10, "pct_vma": 88}]})
    with db.session() as conn:
        page = coach.my_page(conn)
        assert page["propositions"][0]["lignes"][0].startswith("Seuil : 3 × 10 min à 88 % VMA")
        rows = conn.execute("SELECT title FROM calendar_events WHERE uid LIKE 'coach:%'").fetchall()
        assert [r[0] for r in rows] == ["Seuil 3 × 10 (coach)"]  # « Mon coach » ouvert : le calendrier suit
        from foulee import calendrier

        assert calendrier.status(conn)["coach"] is True
        coach.exchange(conn)
        planned = calendrier.plan(conn, date.today(), date.today() + timedelta(days=3))
        assert [p["titre"] for p in planned if p["coach"]] == ["Seuil 3 × 10 (coach)"]
        calendrier.store(conn, [])  # relire le calendrier Garmin n'efface pas les séances du coach
        assert conn.execute("SELECT COUNT(*) FROM calendar_events WHERE uid LIKE 'coach:%'").fetchone()[0] == 1
    config.set_demo(False)
    with db.session() as conn:  # le vrai profil n'est relié à rien : le jeton de la démo est à part
        assert not coach.status(conn)["relie"]


def test_proxy_only_known_routes(relay):
    with db.session() as conn:
        for path in ("comptes", "../admin", "eleves/1/fiche/../../comptes", "invitations", "partage"):
            with pytest.raises(coach.CoachError):
                coach.proxy(conn, "GET", path)
        with pytest.raises(coach.CoachError):
            coach.proxy(conn, "PATCH", "groupe")


def test_demo_token_is_kept_apart(monkeypatch):
    from foulee import vault

    real = vault._entry("relais")
    config.set_demo(True)
    try:
        demo_entry = vault._entry("relais")
        assert demo_entry[0] == real[0] + "-demo" and demo_entry[1].endswith("-demo") and demo_entry[2] is None
    finally:
        config.set_demo(False)


def test_relay_clock_follows_the_club(monkeypatch):
    from datetime import datetime, timezone

    monkeypatch.setenv("FOULEE_RELAIS_TZ", "UTC")
    if store._zone() is None:
        pytest.skip("base des fuseaux horaires absente")
    utc = datetime.now(timezone.utc).replace(tzinfo=None)
    assert abs((store.local_now() - utc).total_seconds()) < 5


def test_renfo_proposal_keeps_the_atelier_session(relay):
    """Le coach propose une séance de renfo composée comme dans l'Atelier : l'élève la reçoit exercice par exercice
    (avec le dessin de chacun), la montre ses blocs (exercices de Garmin, tours compris), et le coach la reprend."""
    sophie = token(relay, "sophie")
    lucas, lucas_id = join(relay, sophie, "lucas", "Lucas B.")
    marie, marie_id = join(relay, sophie, "marie", "Marie D.")
    day = (club._today() + timedelta(days=1)).isoformat()
    renfo_session = {"consigne": "Gainé du début à la fin", "echauffement": True, "etirements": False,
                     "circuit": {"tours": 3, "repos_s": 60},
                     "exercices": [{"nom": "Squat goblet", "garmin": "squat/goblet_squat", "series": 3, "reps": "12",
                                    "recup_s": 15, "charge_kg": 12},
                                   {"nom": "Planche", "garmin": "plank/plank", "series": 3, "reps": "30 s", "recup_s": 15}]}
    res = relay.post("/api/v1/propositions", headers=sophie, json={
        "eleves": [lucas_id, marie_id], "date": day, "titre": "Renfo circuit", "sport": "course", "renfo": renfo_session})
    assert res.status_code == 200, res.text
    items = res.json()["propositions"]
    assert len(items) == 2 and {p["sport"] for p in items} == {"renfo"}
    p = items[0]
    assert [e["nom"] for e in p["renfo"]["exercices"]] == ["Squat goblet", "Planche"]
    assert p["renfo"]["exercices"][0]["anim"] and p["renfo"]["circuits"] == [{"tours": 3, "repos_s": 60, "cote_s": 10}]
    assert p["consigne"] == "Gainé du début à la fin"
    blocks = p["blocs"]
    assert blocks[0]["genre"] == "echauffement" and blocks[1]["garmin"] == "squat/goblet_squat"
    assert blocks[1]["charge_kg"] == 12 and blocks[2]["duree_min"] == 0.5 and len(blocks) == 3
    # sur la montre : le tour se répète
    with store.session() as conn:
        row = conn.execute("SELECT * FROM propositions WHERE id = ?", (p["id"],)).fetchone()
        from foulee.relais import garmin
        assert [b.get("boucle") for b in garmin._item(row)["blocs"]] == [None] + [{"no": 0, "tours": 3, "repos_min": 1.0}] * 2
    # l'élève la voit exercice par exercice
    mine = relay.get("/api/v1/moi/coach", headers=lucas).json()
    assert mine["propositions"][0]["renfo"]["exercices"][1]["nom"] == "Planche"
    # le coach la modifie (un exercice de moins)
    edited = relay.put(f"/api/v1/propositions/{p['id']}", headers=sophie, json={
        "date": day, "titre": "Renfo court", "renfo": {**renfo_session, "exercices": renfo_session["exercices"][:1]}})
    assert edited.status_code == 200, edited.text
    assert len(edited.json()["proposition"]["renfo"]["exercices"]) == 1
    empty = relay.post("/api/v1/propositions", headers=sophie, json={
        "eleves": [lucas_id], "date": day, "titre": "Vide", "renfo": {"exercices": []}})
    assert empty.status_code == 400 and "exercice" in empty.json()["detail"]


def test_training_plan_saved_and_sent_week_by_week(relay):
    """Le plan d'entraînement : calculé, enregistré pour un élève, envoyé semaine par semaine (des séances proposées) ;
    recalculé, il garde les semaines déjà envoyées."""
    sophie = token(relay, "sophie")
    lucas, lucas_id = join(relay, sophie, "lucas", "Lucas B.")
    race = (club._today() + timedelta(weeks=12)).isoformat()
    params = {"distance": "10k", "date_course": race, "vma_kmh": 14, "volume_depart_km": 25, "seances": 4,
              "renfo": {"inclus": True, "mode": "seances", "duree_min": 20}}
    preview = relay.post("/api/v1/plans/apercu", headers=sophie, json={"parametres": params})
    assert preview.status_code == 200, preview.text
    assert preview.json()["semaines"][-1]["type"] == "course"
    bad = relay.post("/api/v1/plans/apercu", headers=sophie, json={"parametres": {**params, "vma_kmh": None}})
    assert bad.status_code == 400 and "VMA" in bad.json()["detail"]
    saved = relay.post("/api/v1/plans", headers=sophie, json={"eleve": lucas_id, "parametres": params}).json()["plan"]
    assert saved["eleve_nom"] == "Lucas B." and saved["titre"].startswith("10 km")
    week1 = saved["semaines"][0]
    res = relay.post(f"/api/v1/plans/{saved['id']}/semaines/1/envoi", headers=sophie)
    assert res.status_code == 200, res.text
    ids = res.json()["propositions"]
    assert len(ids) == len(week1["seances"])
    mine = relay.get("/api/v1/moi/coach", headers=lucas).json()["propositions"]
    assert {p["titre"] for p in mine} >= {s["titre"] for s in week1["seances"]}
    assert any(p.get("renfo") for p in mine)  # le renfo du plan, exercice par exercice
    again = relay.post(f"/api/v1/plans/{saved['id']}/semaines/1/envoi", headers=sophie)
    assert again.status_code == 400 and "déjà" in again.json()["detail"]
    # recalculé avec 5 séances : la semaine 1 reste celle envoyée, les autres changent
    edited = relay.put(f"/api/v1/plans/{saved['id']}", headers=sophie,
                       json={"parametres": {**params, "seances": 5}}).json()["plan"]
    assert edited["semaines"][0]["seances"] == week1["seances"] and edited["semaines"][0]["envoi"]
    assert len([s for s in edited["semaines"][1]["seances"] if s["sport"] == "course"]) == 5
    listed = relay.get("/api/v1/plans", headers=sophie).json()["plans"]
    assert listed[0]["envoyees"] == 1 and listed[0]["total"] == len(saved["semaines"])
    assert relay.delete(f"/api/v1/plans/{saved['id']}", headers=sophie).json()["ok"]
    assert relay.get("/api/v1/plans", headers=sophie).json()["plans"] == []


def test_runner_makes_own_plan_and_coach_sees_it(relay):
    """L'élève fait son propre plan : le coach le voit (« fait par l'élève ») et peut l'ajuster ; l'élève voit celui
    de son coach sans le modifier ; envoyer une semaine de son plan ne crée pas de séance proposée."""
    sophie = token(relay, "sophie")
    lucas, lucas_id = join(relay, sophie, "lucas", "Lucas B.")
    race = (club._today() + timedelta(weeks=10)).isoformat()
    params = {"distance": "10k", "date_course": race, "vma_kmh": 14, "volume_depart_km": 25, "seances": 3}
    own = relay.post("/api/v1/plans", headers=lucas, json={"parametres": params, "eleve": 999})
    assert own.status_code == 200, own.text
    own = own.json()["plan"]
    assert own["eleve_id"] == lucas_id and own["par_eleve"] and own["modifiable"]
    seen = relay.get("/api/v1/plans", headers=sophie).json()["plans"]
    assert seen[0]["id"] == own["id"] and seen[0]["par_eleve"]
    tuned = relay.put(f"/api/v1/plans/{own['id']}", headers=sophie, json={"parametres": {**params, "seances": 4}})
    assert tuned.status_code == 200 and tuned.json()["plan"]["par_eleve"]  # toujours le plan de l'élève
    sent = relay.post(f"/api/v1/plans/{own['id']}/semaines/1/envoi", headers=lucas).json()
    assert sent["propositions"] == [] and sent["semaine"]["num"] == 1 and sent["plan"]["semaines"][0]["envoi"]["par"] == "eleve"
    coach_plan = relay.post("/api/v1/plans", headers=sophie, json={"eleve": lucas_id, "parametres": params}).json()["plan"]
    mine = relay.get(f"/api/v1/plans/{coach_plan['id']}", headers=lucas).json()["plan"]
    assert not mine["par_eleve"] and not mine["modifiable"]
    refused = relay.put(f"/api/v1/plans/{coach_plan['id']}", headers=lucas, json={"parametres": params})
    assert refused.status_code == 400 and "coach" in refused.json()["detail"]
    with store.session() as conn:  # un autre coach ne voit rien ; un compte sans coach fait son plan
        store.create_account(conn, ident="marc", name="Marc T.", password=PASSWORD, role="coach")
        store.create_account(conn, ident="zoe", name="Zoé S.", password=PASSWORD, role="solo")
    zoe = token(relay, "zoe")
    solo = relay.post("/api/v1/plans", headers=zoe, json={"parametres": params})
    assert solo.status_code == 200 and solo.json()["plan"]["par_eleve"]
    assert [p["id"] for p in relay.get("/api/v1/plans", headers=zoe).json()["plans"]] == [solo.json()["plan"]["id"]]
    other = token(relay, "marc")
    assert relay.get("/api/v1/plans", headers=other).json()["plans"] == []
    assert relay.get(f"/api/v1/plans/{own['id']}", headers=other).status_code == 400


def test_coach_makes_his_own_plan(relay):
    """Un coach court aussi : son plan à lui, sur son propre compte, à part de ceux de ses élèves (« moi=1 ») ;
    envoyer une de ses semaines ne propose rien à personne."""
    sophie = token(relay, "sophie")
    lucas, lucas_id = join(relay, sophie, "lucas", "Lucas B.")
    race = (club._today() + timedelta(weeks=10)).isoformat()
    params = {"distance": "10k", "date_course": race, "vma_kmh": 16, "volume_depart_km": 40, "seances": 4}
    mine = relay.post("/api/v1/plans", headers=sophie, json={"parametres": params}).json()["plan"]
    sophie_id = relay.get("/api/v1/moi", headers=sophie).json()["compte"]["id"]
    assert mine["eleve_id"] == sophie_id and mine["par_eleve"] and mine["modifiable"]
    theirs = relay.post("/api/v1/plans", headers=sophie, json={"eleve": lucas_id, "parametres": params}).json()["plan"]
    assert [p["id"] for p in relay.get("/api/v1/plans", headers=sophie).json()["plans"]] == [theirs["id"]]
    assert [p["id"] for p in relay.get("/api/v1/plans?moi=1", headers=sophie).json()["plans"]] == [mine["id"]]
    assert relay.get("/api/v1/plans", headers=lucas).json()["plans"][0]["id"] == theirs["id"]  # pas celui du coach
    assert relay.get(f"/api/v1/plans/{mine['id']}", headers=lucas).status_code == 400
    sent = relay.post(f"/api/v1/plans/{mine['id']}/semaines/1/envoi", headers=sophie).json()
    assert sent["propositions"] == [] and sent["plan"]["semaines"][0]["envoi"]["par"] == "eleve"
    assert relay.get("/api/v1/moi/coach", headers=lucas).json()["propositions"] == []
    tuned = relay.put(f"/api/v1/plans/{mine['id']}", headers=sophie, json={"parametres": {**params, "seances": 5}})
    assert tuned.status_code == 200 and tuned.json()["plan"]["eleve_id"] == sophie_id


def test_a_coach_is_also_a_student(relay):
    """Un coach a la double casquette : élève d'un autre coach (son code d'invitation) sur le même compte. Côté élève
    (routes d'élève, ou « casquette=eleve »), il partage et reçoit ses séances ; côté coach, il garde son groupe. Il en
    sort sans perdre son compte, même si l'autre coach part."""
    sophie = token(relay, "sophie")
    lucas, lucas_id = join(relay, sophie, "lucas", "Lucas B.")
    with store.session() as conn:
        store.create_account(conn, ident="marc", name="Marc T.", password=PASSWORD, role="coach")
    marc = token(relay, "marc")
    sophie_id = relay.get("/api/v1/moi", headers=sophie).json()["compte"]["id"]
    assert relay.get("/api/v1/moi/coach", headers=sophie).status_code == 403  # pas encore d'autre coach
    code = relay.post("/api/v1/invitations", headers=marc).json()["invitation"]["code"]
    assert relay.post("/api/v1/moi/double", headers=marc, json={"code": code}).status_code == 400  # son propre code
    own = relay.post("/api/v1/invitations", headers=sophie).json()["invitation"]["code"]
    assert relay.post("/api/v1/moi/double", headers=sophie, json={"code": own}).status_code == 400
    done = relay.post("/api/v1/moi/double", headers=sophie, json={"code": code})
    assert done.status_code == 200, done.text
    me = relay.get("/api/v1/moi", headers=sophie).json()["compte"]
    assert me["role"] == "coach" and me["double"] and me["coach"]["nom"] == "Marc T."
    again = relay.post("/api/v1/invitations", headers=marc).json()["invitation"]["code"]
    assert relay.post("/api/v1/moi/double", headers=sophie, json={"code": again}).status_code == 400  # un coach à la fois
    # côté coach : son groupe, sans elle ; chez Marc : elle, comme une élève
    assert [e["id"] for e in relay.get("/api/v1/eleves", headers=sophie).json()["eleves"]] == [lucas_id]
    assert [e["id"] for e in relay.get("/api/v1/eleves", headers=marc).json()["eleves"]] == [sophie_id]
    # côté élève : son partage arrive chez Marc, la séance de Marc arrive chez elle
    today = club._today()
    relay.put("/api/v1/partage/accord", headers=sophie, json={"seances": True})
    assert relay.put("/api/v1/partage", headers=sophie, json={"seances": [session("garmin:9", today)]}).json()["seances"] == 1
    assert relay.get(f"/api/v1/eleves/{sophie_id}/fiche", headers=marc).json()["seances"][0]["nom"] == "Seuil 3 × 10 min"
    sent = relay.post("/api/v1/propositions", headers=marc, json={
        "eleves": [sophie_id], "date": today.isoformat(), "titre": "Footing", "sport": "course",
        "blocs": [{"nom": "Footing", "duree_min": 45, "pct_vma": 65}]})
    assert sent.status_code == 200, sent.text
    assert [p["titre"] for p in relay.get("/api/v1/moi/coach", headers=sophie).json()["propositions"]] == ["Footing"]
    # les fils : ceux de son groupe côté coach, ceux de Marc côté élève
    relay.post(f"/api/v1/fils/eleve-{sophie_id}", headers=sophie, params={"casquette": "eleve"}, json={"texte": "Bien reçu"})
    coach_side = {f["fil"] for f in relay.get("/api/v1/fils", headers=sophie).json()["fils"]}
    student_side = {f["fil"] for f in relay.get("/api/v1/fils?casquette=eleve", headers=sophie).json()["fils"]}
    assert f"eleve-{lucas_id}" in coach_side and f"eleve-{sophie_id}" not in coach_side
    assert f"eleve-{sophie_id}" in student_side and f"eleve-{lucas_id}" not in student_side
    assert relay.get(f"/api/v1/fils/eleve-{sophie_id}", headers=marc).json()["messages"][-1]["texte"] == "Bien reçu"
    # elle en sort : son compte de coach et son groupe restent, ce qu'elle partageait part
    assert "double" not in relay.delete("/api/v1/moi/double", headers=sophie).json()["compte"]
    assert relay.get("/api/v1/eleves", headers=marc).json()["eleves"] == []
    assert [e["id"] for e in relay.get("/api/v1/eleves", headers=sophie).json()["eleves"]] == [lucas_id]
    # de nouveau élève de Marc, puis Marc retiré du relais : Sophie garde son compte (pas d'effacement en cascade)
    code = relay.post("/api/v1/invitations", headers=marc).json()["invitation"]["code"]
    relay.post("/api/v1/moi/double", headers=sophie, json={"code": code})
    with store.session() as conn:
        store.delete_account(conn, conn.execute("SELECT id FROM comptes WHERE identifiant = 'marc'").fetchone()["id"])
    me = relay.get("/api/v1/moi", headers=sophie).json()["compte"]
    assert me["role"] == "coach" and "double" not in me
    assert [e["id"] for e in relay.get("/api/v1/eleves", headers=sophie).json()["eleves"]] == [lucas_id]
    # un coach retire son élève à double casquette : elle sort du groupe, son compte reste
    with store.session() as conn:
        store.create_account(conn, ident="paul", name="Paul C.", password=PASSWORD, role="coach")
    paul = token(relay, "paul")
    code = relay.post("/api/v1/invitations", headers=paul).json()["invitation"]["code"]
    relay.post("/api/v1/moi/double", headers=sophie, json={"code": code})
    assert relay.delete(f"/api/v1/eleves/{sophie_id}", headers=paul).json()["eleves"] == []
    assert relay.get("/api/v1/moi", headers=sophie).json()["compte"]["role"] == "coach"


def test_double_hat_on_the_local_profile(relay):
    """La double casquette vue de Foulée : le profil relié en coach (l'administrateur) devient aussi élève ; ses
    séances proposées arrivent dans son calendrier, la passerelle côté élève lit les fils de son coach ; il en sort
    sans être délié."""
    with store.session() as conn:
        store.create_account(conn, ident="marc", name="Marc T.", password=PASSWORD, role="coach")
    marc = token(relay, "marc")
    code = relay.post("/api/v1/invitations", headers=marc).json()["invitation"]["code"]
    with db.session() as conn:
        coach.login(conn, "https://relais.test", "sophie", PASSWORD)
        assert not coach.student_side(conn) and "double" not in coach.light(conn)
        info = coach.join_double(conn, code)
        assert info["compte"]["double"] and info["compte"]["coach"]["nom"] == "Marc T."
        assert coach.student_side(conn) and coach.light(conn)["double"] is True
        me = info["compte"]["id"]
    relay.post("/api/v1/propositions", headers=marc, json={
        "eleves": [me], "date": (date.today() + timedelta(days=1)).isoformat(), "titre": "Footing",
        "sport": "course", "blocs": [{"nom": "Footing", "duree_min": 45, "pct_vma": 65}]})
    with db.session() as conn:
        assert coach.exchange(conn)["fait"] is True
        assert [r[0] for r in conn.execute("SELECT title FROM calendar_events WHERE uid LIKE 'coach:%'")] == ["Footing (coach)"]
        coach.proxy(conn, "POST", f"fils/eleve-{me}", {"texte": "Merci"}, student=True)
        assert any(f["fil"] == f"eleve-{me}" for f in coach.proxy(conn, "GET", "fils", student=True)["fils"])
        assert not any(f["fil"] == f"eleve-{me}" for f in coach.proxy(conn, "GET", "fils")["fils"])
        info = coach.leave_double(conn)
        assert info["relie"] and info["compte"]["role"] == "coach" and not info["compte"].get("double")
        assert conn.execute("SELECT COUNT(*) FROM calendar_events WHERE uid LIKE 'coach:%'").fetchone()[0] == 0
        assert coach.exchange(conn)["fait"] is False


def test_student_moves_onto_the_admin_account(relay, monkeypatch, capsys):
    """« foulee relais basculer-eleve » : l'élève passe sur le compte administrateur, qui prend la double casquette ;
    son coach retrouve tout (partage, séances, plans, conversations, lu / non lu) sous le même élève."""
    from foulee import cli

    with store.session() as conn:
        store.create_account(conn, ident="marc", name="Marc T.", password=PASSWORD, role="coach")
    marc = token(relay, "marc")
    old, old_id = join(relay, marc, "sophie.eleve", "Sophie R.")
    today = club._today()
    relay.put("/api/v1/partage/accord", headers=old, json={"seances": True})
    relay.put("/api/v1/partage", headers=old, json={"seances": [session("garmin:5", today)]})
    relay.post("/api/v1/propositions", headers=marc, json={
        "eleves": [old_id], "date": today.isoformat(), "titre": "Footing", "sport": "course",
        "blocs": [{"nom": "Footing", "duree_min": 45, "pct_vma": 65}]})
    params = {"distance": "10k", "date_course": (today + timedelta(weeks=10)).isoformat(), "vma_kmh": 15,
              "volume_depart_km": 30, "seances": 3}
    plan = relay.post("/api/v1/plans", headers=marc, json={"eleve": old_id, "parametres": params}).json()["plan"]
    relay.post(f"/api/v1/fils/eleve-{old_id}", headers=old, json={"texte": "Bonne séance"})
    relay.post(f"/api/v1/fils/seance-{old_id}-garmin:5", headers=marc, json={"texte": "Belle allure"})
    relay.get(f"/api/v1/fils/eleve-{old_id}", headers=marc)  # Marc a lu
    monkeypatch.setattr(cli, "_ask", lambda *a, **k: "oui")
    assert cli.main(["relais", "basculer-eleve", "sophie.eleve", "sophie"]) == 0
    assert "C'est fait" in capsys.readouterr().out
    sophie = token(relay, "sophie")
    me = relay.get("/api/v1/moi", headers=sophie).json()["compte"]
    assert me["double"] and me["coach"]["nom"] == "Marc T."
    new_id = me["id"]
    assert [e["id"] for e in relay.get("/api/v1/eleves", headers=marc).json()["eleves"]] == [new_id]
    fiche = relay.get(f"/api/v1/eleves/{new_id}/fiche", headers=marc).json()
    assert fiche["seances"][0]["nom"] == "Seuil 3 × 10 min"
    assert [p["titre"] for p in relay.get("/api/v1/moi/coach", headers=sophie).json()["propositions"]] == ["Footing"]
    assert relay.get(f"/api/v1/plans/{plan['id']}", headers=marc).json()["plan"]["eleve_id"] == new_id
    fils = {f["fil"]: f for f in relay.get("/api/v1/fils", headers=marc).json()["fils"]}
    assert fils[f"eleve-{new_id}"]["non_lus"] == 0 and f"seance-{new_id}-garmin:5" in fils
    mine = relay.get(f"/api/v1/fils/eleve-{new_id}?casquette=eleve", headers=sophie).json()["messages"]
    assert mine[0]["texte"] == "Bonne séance" and mine[0]["moi"]
    assert relay.get("/api/v1/moi", headers=old).json()["compte"]["role"] == "solo"  # l'ancien compte reste
    assert cli.main(["relais", "basculer-eleve", "sophie.eleve", "sophie"]) == 1    # une seule fois
