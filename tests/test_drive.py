"""Le Google Drive de l'administrateur (relais/drive.py), face à un faux Google : l'autorisation, l'envoi par morceaux, les pannes."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import pytest
import requests
from faux_google import ID, QUANTUM, SCOPE, SECRET, Answer, Cut, FakeGoogle, refusal

from foulee import config, vault
from foulee.relais import drive

BACK = "https://app.foulee.test/admin/drive"


@pytest.fixture
def google(monkeypatch):
    fake = FakeGoogle()
    monkeypatch.setattr(drive, "transport", fake)
    monkeypatch.setattr(drive, "pause", lambda seconds: None)
    drive.forget_access()
    yield fake
    drive.forget_access()


@pytest.fixture
def linked(google):
    drive.save_app(ID, SECRET)
    back = google.consent(drive.authorize(BACK, 1))
    drive.finish(back["state"], back["code"], 1)
    return google


def cut(method=None, piece=""):
    """Une panne pour le premier appel qui correspond."""
    def fails(called, url):
        return requests.ConnectionError("coupé") if (method in (None, called) and piece in url) else None
    return fails


def test_the_app_is_checked_and_its_secret_never_shown():
    for ident, secret, said in ((ID, "", "manque"), ("abc", SECRET, "identifiant"), (ID, ID, "identifiant"), (SECRET, ID, "identifiant")):
        with pytest.raises(drive.DriveError, match=said):
            drive.save_app(ident, secret)
    drive.save_app(f" {ID}\n", f" {SECRET} ")
    assert drive.public() == {"client_id": ID, "projet": "123456789012", "relie": False, "compte": None, "cle": None}
    assert SECRET not in json.dumps(drive.public())
    assert SECRET in (config.secrets_dir() / "relais-drive.txt").read_text()             # au coffre, avec les autres secrets
    assert (config.secrets_dir() / "relais-drive.txt").stat().st_mode & 0o077 == 0


def test_the_administrator_links_his_drive(google):
    drive.save_app(ID, SECRET)
    url = drive.authorize(BACK, 1)
    asked = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
    assert urlsplit(url).netloc == "accounts.google.com" and asked["redirect_uri"] == BACK
    # rien que les fichiers que Foulée y met, et un accès qui dure (chaque nuit, sans lui)
    assert asked["scope"] == SCOPE and asked["access_type"] == "offline"
    assert asked["prompt"] == "select_account consent"                                   # le compte se choisit : celui qui a créé l'accès
    assert asked["code_challenge_method"] == "S256" and len(asked["state"]) >= 24
    back = google.consent(url)
    drive.finish(back["state"], back["code"], 1)
    assert drive.public()["relie"] and drive.public()["compte"] == "admin@exemple.fr"
    # la même demande ne sert qu'une fois
    with pytest.raises(drive.DriveError, match="plus valable"):
        drive.finish(back["state"], back["code"], 1)


def test_a_link_that_someone_else_started_is_refused(google, monkeypatch):
    drive.save_app(ID, SECRET)
    back = google.consent(drive.authorize(BACK, 1))
    with pytest.raises(drive.DriveError, match="plus valable"):
        drive.finish(back["state"], back["code"], 2)                                     # un autre administrateur
    with pytest.raises(drive.DriveError, match="plus valable"):
        drive.finish("inventé", back["code"], 1)
    back = google.consent(drive.authorize(BACK, 1))
    monkeypatch.setattr(drive, "ASK_SECONDS", -1)
    with pytest.raises(drive.DriveError, match="plus valable"):
        drive.finish(back["state"], back["code"], 1)                                     # trop tard
    assert not drive.public()["relie"]


def test_the_box_must_stay_ticked(google):
    drive.save_app(ID, SECRET)
    back = google.consent(drive.authorize(BACK, 1), scope="openid")
    with pytest.raises(drive.DriveError, match="case"):
        drive.finish(back["state"], back["code"], 1)
    assert not drive.public()["relie"]


def test_another_app_needs_another_link(linked):
    drive.save_app(ID, SECRET)
    assert drive.public()["relie"]                                                       # les mêmes valeurs retapées
    drive.save_app(ID.replace("1234", "9876", 1), SECRET)
    assert not drive.public()["relie"] and drive.public()["compte"] is None


def test_the_drive_api_must_be_switched_on(linked):
    linked.api_on = False
    with pytest.raises(drive.DriveError, match="activée") as refused:
        drive.place()
    assert refused.value.link == "https://console.cloud.google.com/apis/library/drive.googleapis.com?project=123456789012"


def test_a_token_that_ran_out_is_renewed_and_a_removed_one_asks_for_the_link(linked):
    linked.access.clear()                                                                # une heure plus tard
    assert drive.place()["compte"] == "admin@exemple.fr"
    linked.refresh = "autre"                                                             # accès retiré dans son compte Google
    linked.access.clear()
    with pytest.raises(drive.NeedLink, match="Relie"):
        drive.place()
    linked.refresh = None
    vault.set_secret("relais-drive", json.dumps({"client_id": ID, "client_secret": SECRET}))
    with pytest.raises(drive.NeedLink):
        drive.place()


def test_a_wrong_secret_is_said_plainly(linked):
    drive._keep(client_secret="GOCSPX-un-autre")
    linked.access.clear()
    with pytest.raises(drive.DriveError, match="sudo foulee relais drive"):
        drive.place()


def test_the_folder_is_created_once_and_found_again(linked):
    first = drive.folder()
    assert drive.folder()["id"] == first["id"] and first["name"] == "Foulée"
    linked.files[first["id"]]["trashed"] = True                                          # jeté à la corbeille : un autre
    assert drive.folder()["id"] != first["id"]


def big_file(tmp_path, size=drive.CHUNK * 2 + 1234):
    path = tmp_path / "gros.age"
    path.write_bytes(bytes(i * 7 % 256 for i in range(4096)) * (size // 4096) + b"x" * (size % 4096))
    return path


def test_a_backup_leaves_in_pieces(linked, tmp_path):
    path, seen = big_file(tmp_path), []
    sent = drive.upload(path, "nuit.age", drive.folder()["id"], {"foulee": "sauvegarde"}, lambda done, total: seen.append((done, total)))
    (kept,) = linked.backups()
    assert kept["content"] == path.read_bytes() and kept["name"] == "nuit.age" and sent["id"] == kept["id"]
    assert sent["taille"] == path.stat().st_size and len(seen) == 3 and seen[-1] == (sent["taille"], sent["taille"])
    assert [f["id"] for f in drive.files()] == [kept["id"]]


def test_a_cut_line_does_not_start_again_from_zero(linked, tmp_path):
    path, folder = big_file(tmp_path), drive.folder()["id"]
    linked.pannes = [cut("PUT")]                                                         # le premier morceau ne passe pas
    drive.upload(path, "a.age", folder, {"foulee": "sauvegarde"})
    # Google a gardé un morceau, mais sa réponse s'est perdue : on lui demande où il en est
    real, lost = linked._piece, []

    def loses_the_answer(ident, headers, data):
        answer = real(ident, headers, data)
        if data and not lost:
            lost.append(1)
            raise requests.Timeout("rien")
        return answer
    linked._piece = loses_the_answer
    drive.upload(path, "b.age", folder, {"foulee": "sauvegarde"})
    linked._piece = real
    linked.pannes = [lambda m, u: Answer(503) if m == "PUT" else None] * 3               # Google fatigué
    drive.upload(path, "c.age", folder, {"foulee": "sauvegarde"})
    assert [f["content"] == path.read_bytes() for f in linked.backups()] == [True] * 3


def test_google_may_keep_only_the_start_of_a_piece(linked, tmp_path):
    path, folder, real, short = big_file(tmp_path), drive.folder()["id"], linked._piece, []

    def keeps_the_start(ident, headers, data):
        if data and not short:
            short.append(1)
            start, end, size = (int(n) for n in headers["Content-Range"].removeprefix("bytes ").replace("/", "-").split("-"))
            kept = data[:QUANTUM]
            return real(ident, {**headers, "Content-Range": f"bytes {start}-{start + len(kept) - 1}/{size}"}, kept)
        return real(ident, headers, data)
    linked._piece = keeps_the_start
    drive.upload(path, "a.age", folder, {"foulee": "sauvegarde"})                        # la suite repart de là, et le contrôle tombe juste
    assert short and linked.backups()[0]["content"] == path.read_bytes()


def test_the_last_answer_lost_or_empty_still_ends_well(linked, tmp_path):
    path, folder, real, lost = big_file(tmp_path), drive.folder()["id"], linked._piece, []

    def silent_at_the_end(ident, headers, data):
        answer = real(ident, headers, data)
        if answer.status_code == 200 and data:
            lost.append(1)
            raise requests.Timeout("rien")
        return Answer(200) if answer.status_code == 200 else answer                      # « j'ai tout », sans rien de plus
    linked._piece = silent_at_the_end
    sent = drive.upload(path, "a.age", folder, {"foulee": "sauvegarde"})
    assert lost and sent["id"] == linked.backups()[0]["id"] and sent["taille"] == path.stat().st_size


def test_a_code_that_google_no_longer_knows(google):
    drive.save_app(ID, SECRET)
    back = google.consent(drive.authorize(BACK, 1))
    google.codes.clear()
    with pytest.raises(drive.DriveError, match="recommence") as refused:
        drive.finish(back["state"], back["code"], 1)
    assert not isinstance(refused.value, drive.NeedLink) and not drive.public()["relie"]


def test_when_google_stays_down_the_upload_gives_up(linked, tmp_path):
    path, folder = big_file(tmp_path), drive.folder()["id"]
    linked.pannes = [lambda m, u: Answer(503) if m == "PUT" else None] * 50
    with pytest.raises(drive.DriveError, match="ne répond pas"):
        drive.upload(path, "a.age", folder, {"foulee": "sauvegarde"})
    assert linked.backups() == []


def test_google_saying_go_on_without_moving_does_not_last_forever(linked, tmp_path):
    folder, seen = drive.folder()["id"], []

    def stuck(ident, headers, data):
        seen.append(1)
        assert len(seen) < 100, "tourne en rond"
        return Answer(308)
    linked._piece = stuck
    with pytest.raises(drive.DriveError, match="ne répond pas"):
        drive.upload(big_file(tmp_path), "a.age", folder, {"foulee": "sauvegarde"})


def test_in_front_of_the_page_nobody_waits_a_minute(linked, monkeypatch):
    waited = []
    monkeypatch.setattr(drive, "pause", waited.append)
    linked.pannes = [lambda m, u: Answer(503)] * 100
    with pytest.raises(drive.DriveError):
        drive.place()
    assert sum(waited) > 30                                                              # la nuit, il a le temps
    waited.clear()
    with drive.briefly(), pytest.raises(drive.DriveError):
        drive.place()
    assert sum(waited) <= 2
    waited.clear()
    with pytest.raises(drive.DriveError):
        drive.place()
    assert sum(waited) > 30


def test_the_account_is_known_as_soon_as_google_answers(google):
    """L'API pas encore activée : Google donne l'accès, mais pas encore le nom du compte."""
    drive.save_app(ID, SECRET)
    google.api_on = False
    back = google.consent(drive.authorize(BACK, 1))
    with pytest.raises(drive.DriveError, match="activée"):
        drive.finish(back["state"], back["code"], 1)
    assert drive.public()["relie"] and drive.public()["compte"] is None
    google.api_on = True
    drive.place()
    assert drive.public()["compte"] == "admin@exemple.fr"


def test_a_file_damaged_on_the_way_is_not_kept(linked, tmp_path):
    path, folder, real = big_file(tmp_path), drive.folder()["id"], linked._piece
    linked._piece = lambda ident, headers, data: real(ident, headers, data[:-1] + b"?" if data else data)
    with pytest.raises(drive.DriveError, match="abîmée"):
        drive.upload(path, "a.age", folder, {"foulee": "sauvegarde"})
    assert linked.backups() == []


def test_a_full_drive_is_said(linked, tmp_path):
    linked.limit = 1000
    with pytest.raises(drive.DriveError, match="plein"):
        drive.upload(big_file(tmp_path), "a.age", drive.folder()["id"], {"foulee": "sauvegarde"})
    assert drive.place() == {"compte": "admin@exemple.fr", "total": 1000, "libre": 1000}
    linked.limit = None                                                                  # un forfait sans limite
    assert drive.place()["libre"] is None


def test_too_many_requests_wait_a_little(linked):
    linked.pannes = [lambda m, u: refusal(403, "userRateLimitExceeded") if "about" in u else None,
                     lambda m, u: refusal(429, "rateLimitExceeded") if "about" in u else None]
    assert drive.place()["compte"] == "admin@exemple.fr"


def test_a_backup_comes_back(linked, tmp_path):
    path = big_file(tmp_path)
    sent = drive.upload(path, "a.age", drive.folder()["id"], {"foulee": "sauvegarde"})
    back = tmp_path / "revenue.age"
    drive.download(sent["id"], back, sent["taille"])
    assert back.read_bytes() == path.read_bytes()
    # coupée en route : elle reprend où elle en était
    whole = linked.files[sent["id"]]["content"]
    linked.pannes = [lambda m, u: Cut(Answer(200, content=whole), 3 * 1024 * 1024) if m == "GET" and sent["id"] in u else None]
    drive.download(sent["id"], back, sent["taille"])
    assert back.read_bytes() == path.read_bytes()
    drive.delete(sent["id"])
    drive.delete(sent["id"])                                                             # déjà effacée : ce n'est pas une erreur
    with pytest.raises(drive.DriveError, match="n'y est plus"):
        drive.download(sent["id"], back, sent["taille"])


def test_every_page_of_the_list_is_read(linked):
    for i in range(23):
        linked._add({"name": f"nuit-{i}", "appProperties": {"foulee": "sauvegarde"}}, b"x")
    assert len(drive.files()) == 23 and drive.files()[0]["nom"] == "nuit-22"


def test_unlinking_takes_the_access_back_and_keeps_the_rest(linked):
    drive._keep(verrou="age1essai")
    drive.unlink()
    assert linked.refresh is None and not drive.public()["relie"] and drive.public()["cle"] == "age1essai"
    assert drive.settings()["client_secret"] == SECRET


def test_the_same_through_a_real_network(google, tmp_path, monkeypatch):
    """Le faux Google derrière un vrai serveur web, sur la machine : les en-têtes, le « 308 » qui n'est pas une redirection, la question
    sans contenu et la reprise d'un retour coupé passent par le vrai chemin (drive._http)."""
    cuts = {"up": 1, "down": 1}

    class Web(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args):
            pass

        def _serve(self):
            body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            kind = self.headers.get("Content-Type", "")
            data = {k: v[0] for k, v in parse_qs(body.decode()).items()} if "form" in kind else body
            answer = google(self.command, "https:/" + self.path, headers=dict(self.headers), data=data,
                            json=json.loads(body) if "json" in kind else None)
            if self.command == "PUT" and body and cuts["up"]:              # le morceau est arrivé, la réponse se perd
                cuts["up"] -= 1
                self.close_connection = True
                return
            content = json.dumps(answer.json()).encode() if answer._data is not None else answer.content
            self.send_response(answer.status_code)
            for name, value in answer.headers.items():
                self.send_header(name, value.replace("https:/", base) if name == "Location" else value)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            if self.command == "GET" and len(content) > drive.CHUNK and cuts["down"]:
                cuts["down"] -= 1
                self.wfile.write(content[:len(content) // 3])
                self.close_connection = True
                return
            self.wfile.write(content)
        do_GET = do_POST = do_PUT = do_DELETE = _serve

    server = ThreadingHTTPServer(("127.0.0.1", 0), Web)
    base = f"http://127.0.0.1:{server.server_port}"
    threading.Thread(target=server.serve_forever, daemon=True).start()
    for name in ("TOKEN", "REVOKE", "API", "UPLOAD"):
        monkeypatch.setattr(drive, name, getattr(drive, name).replace("https:/", base))
    monkeypatch.setattr(drive, "transport", drive._http)
    try:
        drive.save_app(ID, SECRET)
        back = google.consent(drive.authorize(BACK, 1))
        drive.finish(back["state"], back["code"], 1)
        path = big_file(tmp_path)
        sent = drive.upload(path, "nuit.age", drive.folder()["id"], {"foulee": "sauvegarde"})
        assert google.backups()[0]["content"] == path.read_bytes() and drive.files()[0]["id"] == sent["id"]
        drive.download(sent["id"], tmp_path / "revenue.age", sent["taille"])
        assert (tmp_path / "revenue.age").read_bytes() == path.read_bytes() and cuts == {"up": 0, "down": 0}
        drive.delete(sent["id"])
        assert drive.files() == []
        google.limit = 1000
        with pytest.raises(drive.DriveError, match="plein"):
            drive.upload(path, "nuit.age", drive.folder()["id"], {"foulee": "sauvegarde"})
        drive.unlink()
        assert google.refresh is None
    finally:
        server.shutdown()
        server.server_close()
