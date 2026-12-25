"""« Un bug, une idée ? » dans Foulée en ligne : le membre écrit et joint ses captures, l'administrateur répond de sa page,
le membre lit la réponse. Rien ne passe par GitHub."""

import base64
import io
import re
from datetime import datetime, timedelta
from pathlib import Path

import pytest
from PIL import Image
from test_enligne import ADMIN, PASSWORD, account_id, login
from test_enligne_admin import server  # noqa: F401 (la fixture)
from test_notifications import mails  # noqa: F401 (la fixture)

from foulee import enligne_retours
from foulee.relais import espaces, notifs, store

STATIC = Path(__file__).resolve().parents[1] / "foulee" / "static" / "js"


def picture(size=(60, 40), kind="JPEG", gps=False):
    out, extra = io.BytesIO(), {}
    if gps:
        exif = Image.Exif()
        exif[0x8825] = {1: "N", 2: (48.0, 51.0, 0.0), 3: "E", 4: (2.0, 21.0, 0.0)}
        extra["exif"] = exif
    Image.new("RGB", size, "red").save(out, kind, **extra)
    return f"data:image/{kind.lower()};base64," + base64.b64encode(out.getvalue()).decode()


BUG = {"genre": "bug", "titre": "La synchro s'arrête à 40 %", "message": "Elle s'arrête, et rien ne me dit pourquoi.",
       "infos": "Foulée 0.8.6\nChrome 143"}


def member(server, ident="lea", name="Léa M."):  # noqa: F811
    with store.session() as conn:
        store.create_account(conn, ident=ident, name=name, password=PASSWORD, role="solo")
    client = login(server, ident)
    client.get("/api/bootstrap")
    return client


def confirm(ident):
    with store.session() as conn:
        notifs.signup_email(conn, store.find(conn, ident)["id"], f"{ident}@exemple.fr", verified=True)


def news(client):
    return client.get("/api/bootstrap").json()["en_ligne"]["retours"]


def test_a_member_writes_and_reads_the_answer(server, mails, monkeypatch):  # noqa: F811
    monkeypatch.setattr(store, "local_now", lambda: datetime(2026, 11, 20, 14, 0))  # hors des heures calmes
    lea, admin = member(server), login(server, ADMIN)
    admin.get("/api/bootstrap")
    confirm(ADMIN), confirm("lea")
    sent = lea.post("/api/en-ligne/retours", json={**BUG, "captures": [picture(gps=True), picture(kind="PNG")]})
    assert sent.status_code == 200, sent.text
    mine = sent.json()["retours"]
    assert [(r["genre"], r["titre"], r["statut"], r["reponse"], r["captures"]) for r in mine] == [("bug", BUG["titre"], "recu", None, 2)]
    # l'administrateur est prévenu, sans que le message (peut-être une donnée de santé) passe par sa boîte mail
    text = mails[-1].get_body(("plain",)).get_content()
    assert mails[-1]["To"] == f"{ADMIN}@exemple.fr" and "Léa M." in mails[-1]["Subject"] and BUG["titre"] in text and BUG["message"] not in text
    assert news(admin)["a_lire"] == 1 and "a_lire" not in news(lea)
    seen = admin.get("/api/en-ligne/admin/retours").json()["retours"]
    assert seen[0]["compte"]["nom"] == "Léa M." and seen[0]["message"] == BUG["message"] and seen[0]["infos"] == BUG["infos"]
    # la capture se lit, débarrassée du lieu où la photo a été prise
    shot = admin.get(f"/api/en-ligne/retours/{seen[0]['id']}/captures/1")
    assert shot.headers["content-type"] == "image/jpeg" and shot.headers["x-content-type-options"] == "nosniff"
    assert not Image.open(io.BytesIO(shot.content)).getexif()
    # sa réponse : le membre la voit, une pastille le lui dit jusqu'à ce qu'il l'ait lue
    url = f"/api/en-ligne/admin/retours/{seen[0]['id']}"
    done = admin.put(url, json={"statut": "corrige", "reponse": "C'est réparé, merci !"})
    assert done.status_code == 200, done.text
    assert mails[-1]["To"] == "lea@exemple.fr" and "C'est réparé" not in mails[-1].get_body(("plain",)).get_content()
    assert news(admin)["a_lire"] == 0 and news(lea)["non_lus"] == 1
    mine = lea.get("/api/en-ligne/retours").json()["retours"]
    assert mine[0]["statut"] == "corrige" and mine[0]["reponse"] == "C'est réparé, merci !" and mine[0]["nouveau"] is True
    lea.put("/api/en-ligne/retours/lus", json={})
    assert news(lea)["non_lus"] == 0
    count = len(mails)
    admin.put(url, json={"statut": "corrige", "reponse": "C'est réparé, merci !"})   # rien de neuf : pas de deuxième e-mail
    assert len(mails) == count and news(lea)["non_lus"] == 0


def test_only_the_author_and_the_administrator_read_it(server):  # noqa: F811
    lea, sam = member(server), member(server, "sam", "Sam")
    made = lea.post("/api/en-ligne/retours", json={**BUG, "captures": [picture()]}).json()["retours"][0]
    assert sam.get("/api/en-ligne/retours").json()["retours"] == []
    assert sam.get(f"/api/en-ligne/retours/{made['id']}/captures/1").status_code == 404
    assert sam.delete(f"/api/en-ligne/retours/{made['id']}").status_code == 404
    assert sam.get("/api/en-ligne/admin/retours").status_code == 403
    assert sam.put(f"/api/en-ligne/admin/retours/{made['id']}", json={"statut": "corrige"}).status_code == 403
    assert lea.get(f"/api/en-ligne/retours/{made['id']}/captures/1").status_code == 200
    assert lea.get(f"/api/en-ligne/retours/{made['id']}/captures/2").status_code == 404
    # elle peut l'effacer, avec ses captures
    assert lea.delete(f"/api/en-ligne/retours/{made['id']}").json()["retours"] == []
    assert not list(enligne_retours.folder(account_id("lea")).glob("*"))


@pytest.mark.parametrize("change, word", [
    ({"genre": "autre"}, "bug"), ({"titre": "Oh"}, "titre"), ({"message": "court"}, "message"),
    ({"captures": [picture()] * 6}, "5 captures"), ({"captures": ["data:text/html;base64,PGI+"]}, "image"),
    ({"captures": ["data:image/png;base64," + base64.b64encode(b"<svg onload=alert(1)>").decode()]}, "image"),
])
def test_what_is_refused(server, change, word):  # noqa: F811
    lea = member(server)
    res = lea.post("/api/en-ligne/retours", json={**BUG, **change})
    assert res.status_code == 400 and word in res.json()["detail"], res.text
    assert lea.get("/api/en-ligne/retours").json()["retours"] == []


def test_ten_messages_a_day(server):  # noqa: F811
    lea = member(server)
    codes = [lea.post("/api/en-ligne/retours", json={**BUG, "titre": f"Le bug numéro {n}"}).status_code for n in range(11)]
    assert codes == [200] * 10 + [400]


def test_captures_leave_a_month_after_the_answer_and_with_the_account(server, monkeypatch):  # noqa: F811
    lea, admin = member(server), login(server, ADMIN)
    first, second = (lea.post("/api/en-ligne/retours", json={**BUG, "titre": t, "captures": [picture()]}).json()["retours"][0]["id"]
                     for t in ("Le premier bug", "Le second bug"))
    admin.put(f"/api/en-ligne/admin/retours/{first}", json={"statut": "prevu", "reponse": "On regarde."})
    files = lambda: sorted(p.name for p in enligne_retours.folder(account_id("lea")).glob("*.jpg"))  # noqa: E731
    assert len(files()) == 2 and enligne_retours.purge() == 0
    later = datetime.now() + timedelta(days=31)
    monkeypatch.setattr(store, "local_now", lambda: later)
    assert enligne_retours.purge() == 1 and files() == [f"{second}-1.jpg"]       # celui qui attend encore garde la sienne
    assert {r["id"]: r["captures"] for r in lea.get("/api/en-ligne/retours").json()["retours"]} == {first: 0, second: 1}
    where, who = enligne_retours.folder(account_id("lea")), account_id("lea")
    login(server, ADMIN).delete(f"/api/en-ligne/admin/comptes/{who}")
    assert not where.exists() and not espaces.exists(who)
    with store.session() as conn:
        assert conn.execute("SELECT COUNT(*) FROM retours").fetchone()[0] == 0


def test_a_restored_server_shows_no_broken_captures(server):  # noqa: F811
    """La sauvegarde garde les messages, pas les captures (des données de santé, là pour un mois) : remise en place, elle ne
    montre pas d'images cassées."""
    lea = member(server)
    lea.post("/api/en-ligne/retours", json={**BUG, "captures": [picture()]})
    assert lea.get("/api/en-ligne/retours").json()["retours"][0]["captures"] == 1
    enligne_retours.erase(account_id("lea"))
    assert lea.get("/api/en-ligne/retours").json()["retours"][0]["captures"] == 0


def test_the_online_form_never_leads_to_github():
    page = (STATIC / "feedback-en-ligne.js").read_text(encoding="utf-8")
    assert not re.search(r"github", page, re.I) and "mailto" not in page
    assert "isOnline(state.boot) ? renderOnlineFeedback : renderFeedback" in (STATIC / "app.js").read_text(encoding="utf-8")
