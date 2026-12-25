"""« Mes élèves », rangés « à voir d'abord » : les cinq raisons de regarder un élève avant les autres, ce qui les fait partir, et
la case « ressenti » du partage."""

import json
import shutil
from datetime import datetime, timedelta

import pytest
from test_enligne import account_id, login
from test_enligne_admin import server  # noqa: F401 (la fixture)
from test_enligne_donnees import fill, pupil
from test_js_pieges import _module
from test_relais_club import join, relay, session, token  # noqa: F401 (relay : la fixture)

from foulee import coach
from foulee.relais import attention, club, store

NOW = datetime(2026, 11, 20, 14, 0)          # un vendredi
TODAY = NOW.date()
SHARED = {"seances": True, "objectif": True, "sante": True, "ressenti": True}
NIGHT = {"sommeil_h": 7.4, "vfc": 60, "fc_repos": 48}


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    time = {"now": NOW}
    monkeypatch.setattr(store, "local_now", lambda: time["now"])
    monkeypatch.setattr(club, "local_now", lambda: time["now"])
    return time


def day(n):
    return TODAY - timedelta(days=n)


def nights(*last, usual=NIGHT, before=20):
    """Des nuits comme d'habitude, puis les dernières, de la plus ancienne à celle de ce matin."""
    count = len(last)
    return [{"date": day(count + k).isoformat(), **usual} for k in range(before, -1, -1)] + \
        [{"date": day(count - 1 - k).isoformat(), **usual, **night} for k, night in enumerate(last)]


@pytest.fixture
def group(relay):  # noqa: F811
    sophie = token(relay, "sophie")

    class Group:
        coach = sophie

        def add(self, ident, name=None, accord=SHARED, **content):
            headers, ident_ = join(relay, sophie, ident, name or ident.capitalize())
            if accord:
                relay.put("/api/v1/partage/accord", headers=headers, json=accord)
                self.share(headers, **content)
            return headers, ident_

        def share(self, headers, **content):
            content = {"seances": [session("garmin:1", day(1))], **content}
            assert relay.put("/api/v1/partage", headers=headers, json=content).status_code == 200

        def cards(self):
            return {c["nom"]: c for c in relay.get("/api/v1/groupe", headers=sophie).json()["eleves"]}

        def reasons(self, name):
            return [r["texte"] for r in self.cards()[name]["raisons"]]

        def order(self):
            seen = [c for c in self.cards().values() if c["a_voir"] is not None]
            return [c["nom"] for c in sorted(seen, key=lambda c: c["a_voir"])]

        def write(self, headers, ident_, text="Ça va ?"):
            assert relay.post(f"/api/v1/fils/eleve-{ident_}", headers=headers, json={"texte": text}).status_code == 200

        def read(self, ident_):
            relay.get(f"/api/v1/fils/eleve-{ident_}", headers=sophie)
    return Group()


def test_someone_who_wrote_comes_first_until_the_coach_reads(group):
    lucas, lucas_id = group.add("lucas")
    group.add("emma")
    assert group.order() == [] and group.reasons("Lucas") == []
    group.write(lucas, lucas_id)
    assert group.reasons("Lucas") == ["T'a écrit : pas encore lu"] and group.order() == ["Lucas"]
    group.read(lucas_id)
    assert group.reasons("Lucas") == [] and group.order() == []


def test_a_very_hard_session(group):
    lucas, _ = group.add("lucas", seances=[session("garmin:2", day(1), effort=9, ressenti="Vidé après le 6e"), session("garmin:1", day(3), effort=3)])
    reason, = group.cards()["Lucas"]["raisons"]
    assert (reason["cle"], reason["texte"], reason["detail"]) == ("dur", "Séance très dure : 9 sur 10", "Vidé après le 6e")
    for last, expected in ((dict(effort=7), []), (dict(effort=8), ["Séance très dure : 8 sur 10"])):
        group.share(lucas, seances=[session("garmin:2", day(1), **last)])
        assert group.reasons("Lucas") == expected
    # un footing sans note le lendemain n'efface pas la séance d'avant ; un footing jugé facile, si
    group.share(lucas, seances=[session("garmin:3", day(0)), session("garmin:2", day(2), effort=9)])
    assert group.reasons("Lucas") == ["Séance très dure : 9 sur 10"]
    group.share(lucas, seances=[session("garmin:3", day(0), effort=3), session("garmin:2", day(2), effort=9)])
    assert group.reasons("Lucas") == []


def test_two_missed_sessions_within_seven_days(group):
    def missed(*days_):
        return [{"date": day(n).isoformat(), "titre": f"Séance {n}", "type": "seance", "sport": "course", "statut": "manque"} for n in days_]

    lucas, _ = group.add("lucas", plan=missed(2))
    assert group.reasons("Lucas") == []
    group.share(lucas, plan=missed(2, 6))
    assert group.reasons("Lucas") == ["2 séances manquées en 7 jours"]
    group.share(lucas, plan=missed(2, 8))                    # la semaine d'avant ne compte plus
    assert group.reasons("Lucas") == []


def test_days_without_a_session(group, relay):  # noqa: F811
    lucas, lucas_id = group.add("lucas", seances=[session("garmin:1", day(4))])
    assert group.reasons("Lucas") == []
    assert relay.put(f"/api/v1/eleves/{lucas_id}/prepa", headers=group.coach, json={"prepa": True}).status_code == 200
    assert group.reasons("Lucas") == ["4 jours sans séance"]           # en prépa spécifique, trois jours suffisent
    relay.put(f"/api/v1/eleves/{lucas_id}/prepa", headers=group.coach, json={"prepa": False})
    group.share(lucas, seances=[session("garmin:1", day(5))])
    assert group.reasons("Lucas") == ["5 jours sans séance"]


def test_nothing_at_all_for_four_weeks(group, clock):
    group.add("lucas", seances=[])
    assert group.reasons("Lucas") == []                       # il vient d'arriver
    clock["now"] = NOW + timedelta(days=9)
    assert group.reasons("Lucas") == ["Aucune séance depuis 4 semaines"]


@pytest.mark.parametrize("last, text", [
    ([{"sommeil_h": 5.5}] * 3, "Nuits courtes, 3 de suite"),
    ([{"sommeil_h": 5.5}] * 5, "Nuits courtes, 5 de suite"),
    ([{"vfc": 50}] * 3, "VFC basse, 3 matins de suite"),
    ([{"fc_repos": 54}] * 3, "FC de repos haute, 3 matins de suite"),
    ([{"sommeil_h": 5.2}, {"vfc": 49}, {"fc_repos": 55}], "Récupération basse, 3 matins de suite"),
    ([{"sommeil_h": 5.5}] * 2, None),
    ([{"sommeil_h": 5.5}, {}, {"sommeil_h": 5.5}, {"sommeil_h": 5.5}], None),
    ([{"sommeil_h": 6.2}] * 3, None),                           # courtes, mais pas tant que ça
    ([{"vfc": 57}] * 3, None),
])
def test_a_low_recovery_three_mornings_in_a_row(last, text):
    found = attention.low_recovery(nights(*last), TODAY)
    assert (found["texte"] if found else None) == text


def test_what_is_usual_for_him_is_not_an_alarm():
    # il dort toujours peu ; ou il n'y a pas encore de quoi parler d'habitude ; ou les mesures datent
    assert attention.low_recovery(nights(*[{"sommeil_h": 5.6}] * 3, usual={**NIGHT, "sommeil_h": 5.8}), TODAY) is None
    assert attention.low_recovery(nights(*[{"vfc": 40}] * 3, before=3), TODAY) is None
    assert attention.low_recovery(nights(*[{"vfc": 40}] * 3), TODAY + timedelta(days=3)) is None
    # ce matin n'est pas encore arrivé : les trois derniers matins sont ceux d'hier
    assert attention.low_recovery(nights(*[{"vfc": 40}] * 3), TODAY + timedelta(days=1))["texte"].startswith("VFC basse")
    assert attention.low_recovery([], TODAY) is None


def test_a_word_from_the_coach_sends_him_back_with_the_others(group, relay, clock):  # noqa: F811
    _, lucas_id = group.add("lucas", seances=[session("garmin:1", day(6))])
    _, emma_id = group.add("emma", seances=[session("garmin:1", day(0), effort=9)])
    assert group.order() == ["Emma", "Lucas"]
    group.write(group.coach, lucas_id, "Tout va bien ?")
    card = group.cards()["Lucas"]
    assert card["a_voir"] is None and card["raisons"][0]["vu"] is True and card["raisons"][0]["texte"] == "6 jours sans séance"
    # un mot écrit avant la séance (18 h) ne compte pas comme une réponse
    group.write(group.coach, emma_id, "Bonne séance ce soir !")
    assert group.order() == ["Emma"]
    clock["now"] = NOW + timedelta(hours=6)
    group.write(group.coach, emma_id, "Bravo, repos demain.")
    assert group.order() == []


def test_the_order_follows_the_reasons(group):
    group.add("absent", seances=[session("garmin:1", day(6))])
    group.add("longtemps", seances=[session("garmin:1", day(20))])
    group.add("fatigue", jours=nights(*[{"vfc": 45}] * 3))
    group.add("dur", seances=[session("garmin:1", day(1), effort=8)])
    group.add("deux", seances=[session("garmin:1", day(1), effort=8)], jours=nights(*[{"vfc": 45}] * 3))
    ecrit, ecrit_id = group.add("ecrit")
    group.add("tranquille")
    group.add("muet", accord=None)
    group.write(ecrit, ecrit_id)
    assert group.order() == ["Ecrit", "Deux", "Dur", "Absent", "Longtemps", "Fatigue"]
    cards = group.cards()
    assert cards["Muet"]["raisons"] == [] and cards["Tranquille"]["a_voir"] is None
    assert cards["Absent"]["alerte"] == "6 jours sans séance"          # les Foulée d'avant lisent encore ce champ


def test_the_feeling_needs_its_own_box(group, relay):  # noqa: F811
    hard = [session("garmin:1", day(1), effort=9, ressenti="Vidé")]
    lucas, lucas_id = group.add("lucas", accord={"seances": True, "objectif": True}, seances=hard)
    sheet = relay.get(f"/api/v1/eleves/{lucas_id}/fiche", headers=group.coach).json()
    assert sheet["accord"]["ressenti"] is False and "effort" not in sheet["seances"][0] and group.reasons("Lucas") == []
    relay.put("/api/v1/partage/accord", headers=lucas, json=SHARED)
    group.share(lucas, seances=hard)
    sheet = relay.get(f"/api/v1/eleves/{lucas_id}/fiche", headers=group.coach).json()
    assert (sheet["seances"][0]["effort"], sheet["seances"][0]["ressenti"]) == (9, "Vidé")
    # une séance déjà partagée : sa note arrive seule, sans renvoyer les quatre semaines
    res = relay.put("/api/v1/partage/ressenti", headers=lucas, json={"cle": "garmin:1", "effort": 6, "ressenti": "Finalement ça va"})
    assert res.json() == {"recu": True} and group.reasons("Lucas") == []
    assert relay.put("/api/v1/partage/ressenti", headers=lucas, json={"cle": "garmin:inconnue", "effort": 6}).json() == {"recu": False}
    relay.put("/api/v1/partage/accord", headers=lucas, json={**SHARED, "ressenti": False})
    with store.session() as conn:
        assert "ça va" not in conn.execute("SELECT contenu FROM partages").fetchone()[0]     # décochée, elle s'efface aussitôt


def test_the_runner_shares_his_feeling(server, monkeypatch):  # noqa: F811
    lea = pupil(server)
    fill()
    sent = []
    monkeypatch.setattr(coach, "transport", lambda method, url, *, headers, payload: sent.append((method, url.split("/api/v1/")[1], payload)) or
                        (200, {"accord": payload} if "accord" in url else {"recu": True, "propositions": []}))
    assert lea.get("/api/jour").json()["partage_ressenti"] is None                  # pas encore d'accord : rien à proposer
    lea.put("/api/coach/accord", json={"seances": True, "objectif": True})
    assert lea.get("/api/jour").json()["partage_ressenti"] is False
    assert not [s for _, path, p in sent if path == "partage" for s in p["seances"] if "effort" in s]
    lea.put("/api/coach/accord", json={"seances": True, "objectif": True, "ressenti": True})
    share = [p for _, path, p in sent if path == "partage"][-1]
    run = next(s for s in share["seances"] if s["cle"] == "garmin:1")
    assert (run["effort"], run["ressenti"]) == (7, "Dur sur la fin")
    sent.clear()
    done = lea.put("/api/jour/ressenti/garmin:1", json={"rpe": 9, "note": "Vidée"})
    assert done.status_code == 200 and lea.get("/api/jour").json()["partage_ressenti"] is True
    assert sent == [("PUT", "partage/ressenti", {"cle": "garmin:1", "effort": 9, "ressenti": "Vidée"})]
    # le relais en panne n'empêche pas de noter sa séance
    monkeypatch.setattr(coach, "transport", lambda *a, **k: (_ for _ in ()).throw(coach.CoachError("injoignable")))
    assert lea.put("/api/jour/ressenti/garmin:1", json={"rpe": 5, "note": ""}).status_code == 200
    assert account_id("lea") and login(server, "lea")


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js absent")
def test_the_page_puts_them_first(tmp_path):
    out = json.loads(_module(tmp_path, """
      globalThis.window = { addEventListener() {} };
      const { sections } = await import("./js/coach-groupe.js");
      const e = (nom, extra = {}) => ({ id: nom, nom, raisons: [], a_voir: null, ...extra });
      const list = [e("Zoé", { niveau: { id: 1 }, vma_kmh: 15 }), e("Alan", { niveau: { id: 1 }, vma_kmh: 13 }), e("Hugo", { a_voir: 2 }),
        e("Camille", { a_voir: 1, prepa: true }), e("Prune", { prepa: true }), e("Bob")];
      const names = (order) => sections(list, order).map((s) => [s.genre, s.eleves.map((x) => x.nom)]);
      console.log(JSON.stringify([names("voir"), names("groupe"), names("nom"), names("autre")]));
    """))
    first, group_, name, unknown = out
    assert first == [["voir", ["Camille", "Hugo"]], ["prepa", ["Prune"]], ["niveau", ["Zoé", "Alan"]], ["reste", ["Bob"]]]
    assert group_ == [["prepa", ["Camille", "Prune"]], ["niveau", ["Zoé", "Alan"]], ["reste", ["Bob", "Hugo"]]]
    assert name == [["prepa", ["Camille", "Prune"]], ["tous", ["Alan", "Bob", "Hugo", "Zoé"]]]
    assert unknown == first                                    # « par VMA », gardé d'avant, n'existe plus
