"""« M'avertir sur ce téléphone » : la notification part chiffrée vers le navigateur, s'ouvre au bon endroit, et s'arrête avec la
session de l'appareil. Rien ne sort de la machine de test : le téléphone et son service de notifications sont faux."""

import base64
import json
import os
import shutil
import struct
import subprocess
from datetime import datetime

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from test_enligne import PASSWORD, account_id, browser, login
from test_enligne_admin import server  # noqa: F401 (la fixture)
from test_enligne_donnees import pupil
from test_js_pieges import _module

from foulee import config, reseau
from foulee.relais import club, departs, notifs, push, store

ADDRESS = "/api/en-ligne/push"
node = pytest.mark.skipif(not shutil.which("node"), reason="Node.js absent")


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode()


def unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _derive(salt, secret, info, length):
    return HKDF(algorithm=hashes.SHA256(), length=length, salt=salt, info=info).derive(secret)


class Phone:
    """Un navigateur : son adresse chez Google, sa clé, et de quoi lire ce qui lui arrive (RFC 8291)."""

    def __init__(self, name="a", host="https://fcm.googleapis.com/fcm/send/", private=None, secret=None):
        self.endpoint = host + name * 60
        self.private = private or ec.generate_private_key(ec.SECP256R1())
        self.public = self.private.public_key().public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)
        self.secret = secret or os.urandom(16)

    def subscription(self):
        return {"endpoint": self.endpoint, "keys": {"p256dh": b64(self.public), "auth": b64(self.secret)}}

    def read(self, body: bytes) -> bytes:
        salt, (size, length) = body[:16], struct.unpack("!IB", body[16:21])
        theirs, sealed = body[21:21 + length], body[21 + length:]
        assert size == 4096 and length == 65 and len(sealed) <= size
        shared = self.private.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), theirs))
        key = _derive(self.secret, shared, b"WebPush: info\x00" + self.public + theirs, 32)
        clear = AESGCM(_derive(salt, key, b"Content-Encoding: aes128gcm\x00", 16)).decrypt(
            _derive(salt, key, b"Content-Encoding: nonce\x00", 12), sealed, None)
        text, mark = clear.rstrip(b"\x00")[:-1], clear.rstrip(b"\x00")[-1:]
        assert mark == b"\x02"                              # le seul et dernier morceau
        return text


@pytest.fixture
def post(monkeypatch):
    """Le service de notifications : ce qu'on lui dépose, et ce qu'il répond."""
    box = {"status": 201, "calls": [], "now": datetime(2026, 11, 20, 14, 0)}
    monkeypatch.setattr(notifs, "SYNC", True)
    monkeypatch.setattr(store, "local_now", lambda: box["now"])
    monkeypatch.setattr(club, "local_now", lambda: box["now"])
    monkeypatch.setattr(push, "TRANSPORT", lambda url, headers, body: box["calls"].append((url, headers, body)) or (box["status"], "{}"))
    return box


def seen(box, phone) -> list[dict]:
    """Ce que ce téléphone a reçu, déchiffré."""
    return [json.loads(phone.read(body))["notification"] for url, _, body in box["calls"] if url == phone.endpoint]


def rows(ident=None):
    with store.session() as conn:
        return conn.execute("SELECT * FROM push_abonnements" + (" WHERE compte_id = ?" if ident else ""),
                            (store.find(conn, ident)["id"],) if ident else ()).fetchall()


def session(title="Seuil 3 × 10 min"):
    return {"date": "2026-11-22", "titre": title, "blocs": [{"genre": "corps", "nom": "Seuil", "repetitions": 3, "duree_min": 10, "pct_vma": 88}]}


def propose(coach="simon", student="lea"):
    """Une séance du coach pour son élève ; son numéro."""
    boss, runner = account_id(coach), account_id(student)
    with store.session() as conn:
        return club.create_proposals(conn, boss, {"eleves": [runner], **session()})[0]["id"]


def change(number, title=None, coach="simon"):
    """Le coach la modifie (``title``), ou l'annule."""
    boss = account_id(coach)
    with store.session() as conn:
        club.update_proposal(conn, boss, number, session(title)) if title else club.delete_proposal(conn, boss, number)


def write(ident, thread, text):
    with store.session() as conn:
        club.post(conn, store.find(conn, ident), thread, text)


def choose(ident, **payload):
    """Les réglages des notifications de ce compte ; ce que sa page affiche."""
    with store.session() as conn:
        return notifs.save_settings(conn, store.find(conn, ident), payload)


# ------------------------------------------------------------------ le chiffrement
def test_the_text_is_sealed_as_the_standard_says():
    """L'exemple de la RFC 8291 (annexe A), à l'octet près."""
    sender = ec.derive_private_key(int.from_bytes(unb64("yfWPiYE-n46HLnH0KqZOF1fJJU3MYrct3AELtAQ-oRw"), "big"), ec.SECP256R1())
    reader = ec.derive_private_key(int.from_bytes(unb64("q1dXpw3UpT5VOmu_cf_v6ih07Aems3njxI-JWgLcM94"), "big"), ec.SECP256R1())
    phone = Phone(private=reader, secret=unb64("BTBZMqHH6r4Tts7J_aSIgg"))
    sealed = push.seal(b"When I grow up, I want to be a watermelon", b64(phone.public), b64(phone.secret), private=sender,
                       salt=unb64("DGv6ra1nlYgDCS1FRnbzlw"))
    assert b64(sealed) == ("DGv6ra1nlYgDCS1FRnbzlwAAEABBBP4z9KsN6nGRTbVYI_c7VJSPQTBtkgcy27mlmlMoZIIgDll6e3vCYLocInmYWAmS6TlzAC8wEqKK6PBru3jl7A_yl95bQpu6cVPT"
                           "pK4Mqgkf1CXztLVBSt2Ks3oZwbuwXPXLWyouBWLVWGNWQexSgSxsj_Qulcy4a-fN")
    assert phone.read(sealed) == b"When I grow up, I want to be a watermelon"
    other = Phone()
    assert other.read(push.seal("Séance à 18 h".encode(), b64(other.public), b64(other.secret))).decode() == "Séance à 18 h"


def test_foulee_signs_what_it_sends():
    """La signature (RFC 8292) : pour ce service seulement, moins d'un jour, et vérifiable avec la clé donnée au navigateur."""
    value = push.authorization("https://web.push.apple.com/QGzy/abc")
    token, key = (part.split("=", 1)[1] for part in value.removeprefix("vapid ").split(", "))
    assert key == push.public_key()
    head, claims, signature = token.split(".")
    assert json.loads(unb64(head)) == {"typ": "JWT", "alg": "ES256"}
    said = json.loads(unb64(claims))
    assert said["aud"] == "https://web.push.apple.com" and said["sub"].startswith(("https://", "mailto:"))
    assert 3600 < said["exp"] - datetime.now().timestamp() < 86400
    raw = unb64(signature)
    public = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), unb64(key))
    public.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")), f"{head}.{claims}".encode(),
                  ec.ECDSA(hashes.SHA256()))
    assert push.authorization("https://web.push.apple.com/autre") == value   # Apple : pas plus d'une nouvelle par heure
    assert push.public_key() == key and (config.secrets_dir() / "relais-push-cle.txt").exists()


# ------------------------------------------------------------------ s'abonner, se désabonner
def test_a_phone_subscribes_and_leaves(server, post):  # noqa: F811
    lea, phone = pupil(server), Phone()
    before = lea.get(ADDRESS).json()
    assert before == {"cle": push.public_key(), "ici": None, "appareils": []}
    done = lea.post(ADDRESS, json=phone.subscription(), headers={"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 26_1 like Mac OS X) Version/26.1 Safari/605"})
    assert done.status_code == 200, done.text
    device, = done.json()["appareils"]
    assert device["nom"] == "Safari sur iPhone" and device["ici"] is True and "cle" not in device and "adresse" not in device
    assert done.json()["ici"] == phone.endpoint[-24:] == lea.get("/api/bootstrap").json()["en_ligne"]["push"]["ici"]
    assert len(lea.post(ADDRESS, json=phone.subscription()).json()["appareils"]) == 1   # le même, redit au démarrage suivant
    assert lea.delete(ADDRESS).json() == {"cle": push.public_key(), "ici": None, "appareils": [], "reste": 0}
    assert rows() == [] and browser(server).get(ADDRESS).status_code == 401


def test_only_a_real_push_address_is_kept(server, post, monkeypatch):  # noqa: F811
    lea, phone = pupil(server), Phone()
    good = phone.subscription()
    for wrong in ({}, {"endpoint": good["endpoint"]}, {**good, "endpoint": "http://fcm.googleapis.com/x"}, {**good, "endpoint": "https://" + "a" * 2000},
                  {**good, "keys": {"p256dh": b64(b"\x04" + b"1" * 64), "auth": good["keys"]["auth"]}},   # pas un point de la courbe
                  {**good, "keys": {"p256dh": good["keys"]["p256dh"], "auth": "court"}}, {**good, "keys": "?"}):
        assert lea.post(ADDRESS, json=wrong).status_code == 400, wrong
    monkeypatch.setattr(reseau, "PUBLIC_ONLY", True)
    inside = lea.post(ADDRESS, json={**good, "endpoint": "https://127.0.0.1/interne"})
    assert inside.status_code == 400 and rows() == []


def test_ten_devices_at_most_and_each_can_be_removed(server, post):  # noqa: F811
    lea = pupil(server)
    for letter in "abcdefghijk":
        lea = login(server, "lea")
        lea.post(ADDRESS, json=Phone(letter).subscription())
    kept = lea.get(ADDRESS).json()["appareils"]
    assert len(kept) == 10 and {r["adresse"][-1] for r in rows()} == set("bcdefghijk")
    assert len(lea.delete(f"{ADDRESS}/{kept[0]['id']}").json()["appareils"]) == 9
    assert login(server, "simon").delete(f"{ADDRESS}/{kept[1]['id']}").status_code == 404   # celui d'un autre


def test_my_data_names_the_devices_that_are_warned(server, post):  # noqa: F811
    lea = pupil(server)
    lea.post(ADDRESS, json=Phone().subscription(), headers={"User-Agent": "Mozilla/5.0 (Linux; Android 16) Chrome/140.0 Mobile Safari/537"})
    import io
    import zipfile

    sheet = zipfile.ZipFile(io.BytesIO(lea.get("/api/en-ligne/mes-donnees.zip").content)).read("Mon compte.txt").decode("utf-8-sig")
    assert "Les appareils que Foulée avertit :" in sheet and "- Chrome sur Android, depuis le 2026-11-20" in sheet
    assert "fcm.googleapis.com" not in sheet


# ------------------------------------------------------------------ ce qui arrive sur le téléphone
def test_a_session_and_a_message_reach_the_phone(server, post):  # noqa: F811
    lea, simon = pupil(server), login(server, "simon")
    phone, desk = Phone("a"), Phone("b", "https://updates.push.services.mozilla.com/wpush/v2/")
    lea.post(ADDRESS, json=phone.subscription()), simon.post(ADDRESS, json=desk.subscription())
    me = account_id("lea")
    made = propose()
    first, = seen(post, phone)
    assert first["title"] == "Nouvelle séance de Simon" and first["body"].startswith("Seuil 3 × 10 min, dimanche 22")
    assert first["navigate"] == f"https://app.foulee.test/#/coach?seance={made}&pour=compte-{me}"
    assert json.loads(phone.read(post["calls"][0][2]))["web_push"] == 8030   # un iPhone récent l'affiche sans réveiller Foulée
    url, headers, _ = post["calls"][0]
    assert headers["Content-Encoding"] == "aes128gcm" and int(headers["TTL"]) >= 86400 and headers["Authorization"].startswith("vapid t=")
    assert headers["Urgency"] == "high"
    change(made, "Seuil 4 × 8 min")
    assert seen(post, phone)[-1]["tag"] == first["tag"]                      # la même séance : elle remplace la première
    change(made)
    assert "a annulé une séance" in seen(post, phone)[-1]["title"] and seen(post, phone)[-1]["navigate"].endswith(f"/#/coach?pour=compte-{me}")
    write("lea", f"eleve-{me}", "Je décale à jeudi ?")
    told, = seen(post, desk)
    assert told["title"] == "Message de Léa" and told["body"] == "Je décale à jeudi ?"
    assert told["navigate"] == f"https://app.foulee.test/#/coach/messages?fil=eleve-{me}&pour=compte-{account_id('simon')}"
    choose("simon", detail=False)
    write("lea", f"eleve-{me}", "Un truc à moi")
    assert seen(post, desk)[-1]["title"] == "Foulée" and seen(post, desk)[-1]["body"] == "Nouveau message dans Foulée"
    assert choose("simon")["dernier"]["canal"] == "push"


def test_an_unticked_event_stays_silent(server, post):  # noqa: F811
    lea = pupil(server)
    lea.post(ADDRESS, json=Phone().subscription())
    choose("lea", evenements={"seance": False})
    propose()
    assert post["calls"] == []


def test_the_quiet_hours_are_kept_by_foulee(server, post):  # noqa: F811
    lea, phone = pupil(server), Phone()
    lea.post(ADDRESS, json=phone.subscription())
    me = account_id("lea")
    post["now"] = datetime(2026, 11, 20, 23, 30)
    made = propose()
    change(made, "Seuil 4 × 8 min")
    for text in ("Tu dors ?", "On décale à 10 h", "Bonne nuit"):
        write("simon", f"eleve-{me}", text)
    assert post["calls"] == [] and push.flush_due() == 0
    post["now"] = datetime(2026, 11, 21, 7, 0)
    assert push.flush_due() == 2                                             # la séance, dans son dernier état ; le fil, une fois
    session, talk = seen(post, phone)
    assert session["title"] == "Simon a modifié une séance" and session["body"].startswith("Seuil 4 × 8 min")
    assert talk["title"] == "Message de Simon" and talk["body"] == "Bonne nuit\net 2 autres messages"
    assert push.flush_due() == 0
    # désabonné dans la nuit : rien ne part au matin
    post["now"] = datetime(2026, 11, 21, 23, 0)
    write("simon", f"eleve-{me}", "Encore moi")
    lea.delete(ADDRESS)
    post["now"] = datetime(2026, 11, 22, 7, 1)
    assert push.flush_due() == 0 and len(post["calls"]) == 2


def test_the_trial_goes_to_this_device_only(server, post):  # noqa: F811
    lea = pupil(server)
    other = login(server, "lea")
    phone, desk = Phone("a"), Phone("b")
    lea.post(ADDRESS, json=phone.subscription()), other.post(ADDRESS, json=desk.subscription())
    post["now"] = datetime(2026, 11, 20, 23, 30)                             # même pendant les heures calmes
    assert lea.post(f"{ADDRESS}/essai").json() == {"ok": True}
    assert [n["title"] for n in seen(post, phone)] == ["Foulée : ça marche !"] and seen(post, desk) == []
    assert browser(server).post(f"{ADDRESS}/essai").status_code == 401
    lea.delete(ADDRESS)
    assert lea.post(f"{ADDRESS}/essai").status_code == 400


def test_a_lost_subscription_is_forgotten_a_refusal_is_told(server, post):  # noqa: F811
    lea, phone = pupil(server), Phone()
    lea.post(ADDRESS, json=phone.subscription())
    post["status"] = 500
    lea.post(f"{ADDRESS}/essai")
    last = choose("lea")["dernier"]
    assert last["statut"] == "echec" and "HTTP 500" in last["detail"] and len(rows()) == 1
    post["status"] = 410                                                    # le téléphone a retiré Foulée, ou perdu l'abonnement
    lea.post(f"{ADDRESS}/essai")
    assert rows() == [] and lea.get(ADDRESS).json()["ici"] is None
    assert "rouvre Foulée" in choose("lea")["dernier"]["detail"]


# ------------------------------------------------------------------ l'abonnement suit la session
def test_signing_out_silences_the_device(server, post):  # noqa: F811
    lea, phone = pupil(server), Phone()
    lea.post(ADDRESS, json=phone.subscription())
    lea.get("/deconnexion")
    assert rows() == []


def test_a_new_password_silences_the_other_devices(server, post):  # noqa: F811
    lea, old = pupil(server), login(server, "lea")
    lea.post(ADDRESS, json=Phone("a").subscription()), old.post(ADDRESS, json=Phone("b").subscription())
    with store.session() as conn:
        store.set_password(conn, store.find(conn, "lea")["id"], "un-tout-autre-mot-de-passe", keep=store._fingerprint(lea.cookies["foulee_compte"]))
    assert [r["adresse"][-1] for r in rows()] == ["a"]


def test_a_closed_account_is_silent_at_once(server, post):  # noqa: F811
    lea = pupil(server)
    lea.post(ADDRESS, json=Phone().subscription())
    post["now"] = datetime(2026, 11, 20, 23, 0)
    propose()
    lea.post("/api/en-ligne/compte/supprimer", json={"mot_de_passe": PASSWORD})
    with store.session() as conn:
        assert departs.pending(conn, store.find(conn, "lea")["id"]) and not conn.execute("SELECT 1 FROM push_attente").fetchone()
    post["now"] = datetime(2026, 11, 21, 7, 5)
    assert rows() == [] and push.flush_due() == 0 and post["calls"] == []


def test_two_accounts_on_the_same_phone(server, post):  # noqa: F811
    """Un parent et son enfant, chacun son compte dans le même navigateur : chaque notification dit pour qui elle est."""
    lea, phone = pupil(server), Phone()
    lea.post(ADDRESS, json=phone.subscription())
    lea.post("/connexion", data={"identifiant": "simon", "mot_de_passe": PASSWORD})
    assert lea.get("/api/bootstrap").json()["en_ligne"]["compte"]["identifiant"] == "simon" and lea.get(ADDRESS).json()["ici"] is None
    lea.post(ADDRESS, json=phone.subscription())
    me = account_id("lea")
    propose()
    assert [n["navigate"].split("pour=")[1] for n in seen(post, phone)] == [f"compte-{me}"]
    assert lea.delete(ADDRESS).json()["reste"] == 1                          # l'autre compte s'en sert encore : le navigateur reste abonné


# ------------------------------------------------------------------ dans le navigateur
WORKER = """
const vm = await import("node:vm");
const { readFileSync } = await import("node:fs");
const shown = [], opened = [], handlers = {};
const windows = JSON.parse(process.argv[2]).map((url) => ({ url, focused: 0, went: [], async focus() { this.focused += 1; return this; }, async navigate(to) { this.went.push(to); return this; } }));
const self = { location: { origin: "https://app.foulee.test" }, addEventListener: (name, fn) => { handlers[name] = fn; }, skipWaiting() {},
  clients: { claim() {}, async matchAll() { return windows; }, async openWindow(url) { opened.push(url); } },
  registration: { async showNotification(title, options) { shown.push({ title, ...options }); } } };
vm.runInNewContext(readFileSync(process.argv[3], "utf8"), { self, URL, Response, fetch, console });
const fire = async (name, event) => { let wait; handlers[name]({ ...event, waitUntil: (p) => { wait = p; } }); await wait; };
"""


def _worker(tmp_path, windows: list, code: str):
    script = tmp_path / "sw-essai.mjs"
    script.write_text(WORKER + code, encoding="utf-8")
    out = subprocess.run(["node", str(script), json.dumps(windows), str(config.STATIC_DIR / "sw.js")], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


MESSAGE = {"web_push": 8030, "notification": {"title": "Nouvelle séance de Simon", "body": "Seuil", "tag": "seance-4", "lang": "fr",
                                             "navigate": "https://app.foulee.test/#/coach?seance=4&pour=compte-7"}}


@node
def test_the_worker_shows_what_it_receives(tmp_path):
    out = _worker(tmp_path, [], f"""
await fire("push", {{ data: {{ json: () => ({json.dumps(MESSAGE)}) }} }});
await fire("push", {{ data: {{ json: () => {{ throw new Error("illisible"); }} }} }});
await fire("push", {{ data: null }});
console.log(JSON.stringify(shown));""")
    assert out[0]["title"] == "Nouvelle séance de Simon" and out[0]["body"] == "Seuil" and out[0]["tag"] == "seance-4"
    assert out[0]["badge"].endswith("badge-96.png") and out[0]["data"]["url"].endswith("#/coach?seance=4&pour=compte-7")
    # jamais un message reçu sans rien montrer : un iPhone retirerait l'autorisation
    assert [n["title"] for n in out[1:]] == ["Foulée", "Foulée"]


@node
def test_touching_it_opens_the_right_page(tmp_path):
    click = """
let closed = 0;
await fire("notificationclick", { notification: { close: () => { closed += 1; }, data: { url: "https://app.foulee.test/#/coach?seance=4" } } });
console.log(JSON.stringify({ closed, opened, windows: windows.map((w) => [w.focused, w.went]) }));"""
    away = _worker(tmp_path, [], click)
    assert away == {"closed": 1, "opened": ["https://app.foulee.test/#/coach?seance=4"], "windows": []}
    # Foulée est déjà ouvert : sa fenêtre revient devant ; l'administration, elle, reste où elle est
    here = _worker(tmp_path, ["https://app.foulee.test/admin", "https://app.foulee.test/#/vue/accueil"], click)
    assert here == {"closed": 1, "opened": [], "windows": [[0, []], [1, ["https://app.foulee.test/#/coach?seance=4"]]]}


@node
def test_the_button_says_what_this_device_can_do(tmp_path):
    """Un iPhone doit d'abord avoir Foulée sur son écran d'accueil ; un refus se défait dans ses réglages, pas ici."""
    out = json.loads(_module(tmp_path, """
const { stateOf, sameKey, keyBytes } = await import("./js/avertir.js");
const base = { secure: true, worker: true, push: true, permission: "default", ios: false, installed: false, here: null, wanted: false };
console.log(JSON.stringify([
  stateOf(base), stateOf({ ...base, permission: "denied" }), stateOf({ ...base, permission: "granted", here: "x", wanted: true }),
  stateOf({ ...base, permission: "granted", here: null, wanted: true }),
  stateOf({ ...base, ios: true, push: false }), stateOf({ ...base, ios: true, installed: true }), stateOf({ ...base, push: false }), stateOf({ ...base, secure: false }),
  sameKey(new Uint8Array([1, 2, 250]).buffer, "AQL6"), sameKey(null, "AQL6"), sameKey(new Uint8Array([1, 2]).buffer, "AQL6"), [...keyBytes("_-8")],
]));"""))
    assert out[:8] == ["ask", "blocked", "on", "lost", "install", "ask", "unsupported", "unsupported"]
    assert out[8:] == [True, False, False, [255, 239]]


@node
def test_a_notification_for_another_account_opens_that_account(tmp_path):
    out = json.loads(_module(tmp_path, """
const { forWhom } = await import("./js/avertir.js");
const mine = [{ id: "compte-7", courant: true }, { id: "compte-9" }];
console.log(JSON.stringify([forWhom("#/coach?seance=4&pour=compte-7", mine), forWhom("#/coach?seance=4&pour=compte-9", mine),
  forWhom("#/coach?pour=compte-12", mine), forWhom("#/coach?seance=4", mine)]));"""))
    assert out[0] == {"hash": "#/coach?seance=4", "switchTo": None, "unknown": False}
    assert out[1] == {"hash": "#/coach?seance=4", "switchTo": "compte-9", "unknown": False}
    assert out[2] == {"hash": "#/coach", "switchTo": None, "unknown": True}
    assert out[3] is None
