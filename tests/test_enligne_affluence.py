"""Beaucoup de pages d'un coup : les pages qui interrogent le relais ne s'attendent pas les unes les autres."""

import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests
import uvicorn
from test_enligne import COOKIE, login, server  # noqa: F401 (server : la fixture)

from foulee import coach, desktop, enligne

PAGES = 100     # bien plus que les 40 fils d'un serveur


def test_many_pages_at_once_do_not_wait_for_each_other(server, monkeypatch):  # noqa: F811
    client = login(server, "simon")
    token = client.cookies[COOKIE]
    sock = desktop.bind_socket(18770)
    front = uvicorn.Server(uvicorn.Config(server, log_level="warning", proxy_headers=False, lifespan="off"))
    thread = threading.Thread(target=front.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    while not front.started:
        time.sleep(0.02)
    base = f"http://127.0.0.1:{sock.getsockname()[1]}"
    door = enligne._relay_door(server.relay)
    assert door and door != base

    def send(method, url, *, headers, payload):     # sans proxy : tout reste sur la machine
        with requests.Session() as session:
            session.trust_env = False
            res = session.request(method, url, headers=headers, json=payload, timeout=20)
            return res.status_code, res.json()

    monkeypatch.setattr(enligne, "LOOPBACK", door)
    monkeypatch.setattr(coach, "transport", enligne._loopback_transport(send))
    assert client.get("/api/bootstrap").json()["coach"]["role"] == "coach"      # l'espace se relie à sa première page
    together = threading.Barrier(PAGES)

    def page(_):
        with requests.Session() as session:
            session.trust_env = False
            together.wait(30)
            return session.get(f"{base}/api/coach/r/nouveautes", timeout=60,
                               headers={"Host": "app.foulee.test", "Cookie": f"{COOKIE}={token}"}).status_code

    try:
        with ThreadPoolExecutor(PAGES) as pool:
            assert list(pool.map(page, range(PAGES))) == [200] * PAGES
    finally:
        front.should_exit = True
        thread.join(10)
