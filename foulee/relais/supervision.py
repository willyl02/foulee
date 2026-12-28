"""La supervision du serveur du relais, pour la page d'administration : la machine (processeur, mémoire, disque,
réseau, température), le relais lui-même, le tunnel Cloudflare et ce que le relais sait de ses voisins (GitHub,
Garmin, e-mails, le moteur des parcours). Tout se lit dans /proc et /sys (Linux) : ailleurs, les valeurs manquent
simplement (None).

Les taux (processeur, réseau) se calculent entre deux lectures : la première attend un quart de seconde. La
vérification « de l'extérieur » (Internet → Cloudflare → tunnel → relais) et la taille des espaces, plus lentes, sont
gardées une minute.

Une mesure toutes les cinq minutes reste vingt-quatre heures (mesures.json, à côté de la base) : les courbes de la page
sont pleines dès qu'on l'ouvre, même juste après une mise à jour.
"""
from __future__ import annotations

import json
import logging
import os
import platform
import shutil
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

from .. import __version__
from . import copies, courriel, garmin_recus, hotes, presence, store

log = logging.getLogger("foulee.relais")

STEP = 300                    # une mesure toutes les cinq minutes…
DAY = 24 * 3600               # …gardée une journée

_LOCK = threading.Lock()
_PREVIOUS: dict = {"cpu": None, "net": None, "at": None}
_SLOW: dict = {}          # nom -> (heure, valeur) : les mesures lentes, gardées une minute
SLOW_SECONDS = 60
CLOUDFLARED_METRICS = range(20241, 20246)   # cloudflared publie /ready sur l'un de ces ports (127.0.0.1)


def _read(path: str) -> str | None:
    try:
        return Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None


def _slow(name: str, compute):
    now = time.monotonic()
    cached = _SLOW.get(name)
    if cached and now - cached[0] < SLOW_SECONDS:
        return cached[1]
    value = compute()
    _SLOW[name] = (now, value)
    return value


# ------------------------------------------------------------------ la machine
def _cpu_times() -> tuple[float, float, float] | None:
    """(total, inactif, volé par l'hyperviseur) depuis le démarrage."""
    text = _read("/proc/stat")
    if not text:
        return None
    fields = [float(v) for v in text.splitlines()[0].split()[1:]]
    fields += [0.0] * (8 - len(fields))
    idle = fields[3] + fields[4]                 # inactif + attente des disques
    return sum(fields[:8]), idle, fields[7]


def _net_bytes() -> tuple[int, int] | None:
    text = _read("/proc/net/dev")
    if not text:
        return None
    rx = tx = 0
    for line in text.splitlines()[2:]:
        name, _, rest = line.partition(":")
        if name.strip() in ("lo", "") or not rest:
            continue
        values = rest.split()
        rx, tx = rx + int(values[0]), tx + int(values[8])
    return rx, tx


def _rates() -> dict:
    """Processeur et réseau : l'écart avec la lecture précédente."""
    with _LOCK:
        cpu, net, at = _cpu_times(), _net_bytes(), time.monotonic()
        prev = dict(_PREVIOUS)
        if prev["cpu"] is None or at - prev["at"] > 600:
            time.sleep(0.25)
            prev = {"cpu": cpu, "net": net, "at": at}
            cpu, net, at = _cpu_times(), _net_bytes(), time.monotonic()
        _PREVIOUS.update(cpu=cpu, net=net, at=at)
    out: dict = {"cpu_pct": None, "steal_pct": None, "rx_bps": None, "tx_bps": None}
    if cpu and prev["cpu"]:
        total = cpu[0] - prev["cpu"][0]
        if total > 0:
            out["cpu_pct"] = round(100 * (1 - (cpu[1] - prev["cpu"][1]) / total), 1)
            out["steal_pct"] = round(100 * (cpu[2] - prev["cpu"][2]) / total, 1)
    elapsed = at - prev["at"]
    if net and prev["net"] and elapsed > 0:
        out["rx_bps"] = round((net[0] - prev["net"][0]) / elapsed)
        out["tx_bps"] = round((net[1] - prev["net"][1]) / elapsed)
    return out


def _meminfo() -> dict:
    values = {}
    for line in (_read("/proc/meminfo") or "").splitlines():
        key, _, rest = line.partition(":")
        if rest.strip():
            values[key] = int(rest.split()[0]) * 1024
    if "MemTotal" not in values:
        return {"total": None, "utilisee": None, "disponible": None, "swap_total": None, "swap_utilisee": None}
    available = values.get("MemAvailable", values.get("MemFree", 0))
    swap = values.get("SwapTotal", 0)
    return {"total": values["MemTotal"], "utilisee": values["MemTotal"] - available, "disponible": available,
            "cache": values.get("Cached", 0) + values.get("Buffers", 0),
            "swap_total": swap, "swap_utilisee": swap - values.get("SwapFree", 0)}


def _disk(path: Path) -> dict | None:
    try:
        usage = shutil.disk_usage(path)
    except OSError:
        return None
    return {"chemin": str(path), "total": usage.total, "utilise": usage.used, "libre": usage.free}


def _temperature() -> float | None:
    best = None
    for zone in Path("/sys/class/thermal").glob("thermal_zone*/temp"):
        try:
            value = int(zone.read_text().strip()) / 1000
        except (OSError, ValueError):
            continue
        best = value if best is None else max(best, value)
    return round(best, 1) if best is not None else None


def _uptime() -> int | None:
    text = _read("/proc/uptime")
    return int(float(text.split()[0])) if text else None


def _os_name() -> str:
    for line in (_read("/etc/os-release") or "").splitlines():
        if line.startswith("PRETTY_NAME="):
            return line.split("=", 1)[1].strip().strip('"')
    return platform.system()


def _process() -> dict:
    status = _read("/proc/self/status") or ""
    rss = next((int(line.split()[1]) * 1024 for line in status.splitlines() if line.startswith("VmRSS:")), None)
    threads = next((int(line.split()[1]) for line in status.splitlines() if line.startswith("Threads:")), None)
    started = None
    stat = _read("/proc/self/stat")
    uptime = _uptime()
    if stat and uptime is not None:
        ticks = os.sysconf("SC_CLK_TCK") if hasattr(os, "sysconf") else 100
        started = max(0, uptime - int(int(stat.rsplit(")", 1)[1].split()[19]) / ticks))
    try:
        fds = len(os.listdir("/proc/self/fd"))
    except OSError:
        fds = None
    return {"memoire": rss, "fils": threads, "depuis_s": started, "fichiers_ouverts": fds, "pid": os.getpid()}


def _folder_size(path: Path) -> tuple[int, int]:
    total = count = 0
    for root, _dirs, files in os.walk(path):
        for name in files:
            try:
                total += (Path(root) / name).stat().st_size
                count += 1
            except OSError:
                pass
    return total, count


def _data() -> dict:
    base = store.db_path().parent
    database = sum((base / f"relais.db{suffix}").stat().st_size
                   for suffix in ("", "-wal") if (base / f"relais.db{suffix}").exists())

    def spaces():
        folder = base / "comptes"
        size, files = _folder_size(folder) if folder.exists() else (0, 0)
        count = len([p for p in folder.iterdir() if p.is_dir()]) if folder.exists() else 0
        backups = _folder_size(base / "sauvegardes")[0] if (base / "sauvegardes").exists() else 0
        return {"espaces": count, "espaces_taille": size, "espaces_fichiers": files, "sauvegardes_taille": backups}
    return {"dossier": str(base), "base_relais": database, **_slow("espaces", spaces)}


def machine() -> dict:
    base = store.db_path().parent
    try:
        load = [round(v, 2) for v in os.getloadavg()]
    except (OSError, AttributeError):        # Windows : pas de charge moyenne
        load = None
    disks = [d for d in (_disk(Path("/")), _disk(base)) if d]
    if len(disks) == 2 and os.stat("/").st_dev == os.stat(base).st_dev:
        disks = disks[:1]               # le dossier des données est sur le disque système
    return {"nom": socket.gethostname(), "systeme": _os_name(), "noyau": platform.release(),
            "architecture": platform.machine(), "coeurs": os.cpu_count(), "charge": load, **_rates(),
            "memoire": _meminfo(), "disques": disks, "temperature": _temperature(), "depuis_s": _uptime(),
            "processus": _process(), "donnees": _data()}


# ------------------------------------------------------------------ les dernières 24 heures
def _measures_path() -> Path:
    return store.db_path().parent / "mesures.json"


def _measures() -> dict:
    try:
        data = json.loads(_measures_path().read_text(encoding="utf-8"))
        return {"points": list(data["points"]), "compteurs": {k: data["compteurs"][k] for k in ("le", "cpu", "net")}}
    except (OSError, ValueError, KeyError, TypeError):
        return {"points": [], "compteurs": None}


def sample(now: int | None = None) -> None:
    """Une mesure de plus : [heure, processeur %, mémoire %, reçu o/s, envoyé o/s]. Processeur et réseau se comptent depuis le
    démarrage de la machine : l'écart avec la mesure d'avant donne la moyenne de ces cinq minutes, même si Foulée a redémarré
    entre les deux."""
    now = int(now or time.time())
    kept = _measures()
    before = kept["compteurs"]
    elapsed = now - before["le"] if before else None
    if elapsed is not None and 0 <= elapsed < 60:
        return
    cpu, net, memory = _cpu_times(), _net_bytes(), _meminfo()
    busy = received = sent = None
    if before and 0 < elapsed <= 3 * STEP:                # après un long arrêt, une moyenne ne dirait plus rien
        old_cpu, old_net = before["cpu"], before["net"]
        if cpu and old_cpu and cpu[0] > old_cpu[0]:       # plus bas : la machine a redémarré, ses compteurs aussi
            busy = round(100 * (1 - (cpu[1] - old_cpu[1]) / (cpu[0] - old_cpu[0])), 1)
            if net and old_net and net[0] >= old_net[0] and net[1] >= old_net[1]:
                received, sent = (round((net[i] - old_net[i]) / elapsed) for i in (0, 1))
    share = round(100 * memory["utilisee"] / memory["total"], 1) if memory.get("total") else None
    points = [p for p in kept["points"] if now - DAY < p[0] < now] + [[now, busy, share, received, sent]]
    path = _measures_path()
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps({"points": points, "compteurs": {"le": now, "cpu": cpu, "net": net}}), encoding="utf-8")
    os.replace(temporary, path)


def history() -> dict:
    return {"pas_s": STEP, "points": _measures()["points"]}


def start_sampler() -> None:
    """Les mesures, en tâche de fond, pendant que le serveur tourne."""
    def loop() -> None:
        while True:
            try:
                presence.sweep()
                sample()
            except Exception:  # le serveur continue quoi qu'il arrive
                log.exception("Mesures du serveur")
            time.sleep(STEP - time.time() % STEP)

    threading.Thread(target=loop, name="mesures", daemon=True).start()


# ------------------------------------------------------------------ Cloudflare
def _service_state(name: str) -> str | None:
    """« active », « inactive », « failed »… ; None si systemctl manque. Sans réponse : le processus est-il là ?"""
    try:
        result = subprocess.run(["systemctl", "is-active", name], capture_output=True, text=True, timeout=3, check=False)
        state = result.stdout.strip()
        if state:
            return state
    except (OSError, subprocess.SubprocessError):
        pass
    for comm in Path("/proc").glob("[0-9]*/comm"):
        try:
            if comm.read_text().strip() == name:
                return "active"
        except OSError:
            continue
    return None


def _tunnel_ready() -> dict | None:
    """Ce que cloudflared dit de lui-même (/ready) : ses connexions au réseau de Cloudflare."""
    for port in CLOUDFLARED_METRICS:
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/ready", timeout=0.6) as response:
                data = json.loads(response.read() or b"{}")
                return {"port": port, "connexions": data.get("readyConnections"), "pret": response.status == 200}
        except urllib.error.HTTPError as exc:     # 503 : en vie, mais sans connexion à Cloudflare
            try:
                data = json.loads(exc.read() or b"{}")
            except ValueError:
                data = {}
            return {"port": port, "connexions": data.get("readyConnections", 0), "pret": False}
        except (OSError, ValueError):
            continue
    return None


def _outside(host: str, path: str) -> dict:
    """Une requête vers l'adresse publique : Internet → Cloudflare → tunnel → relais. Le temps aller-retour."""
    started = time.monotonic()
    request = urllib.request.Request(f"https://{host}{path}", headers={"User-Agent": "Foulee-supervision"})
    try:
        with urllib.request.urlopen(request, timeout=8) as response:
            response.read(2048)
            status = response.status
    except urllib.error.HTTPError as exc:
        status = exc.code
    except (OSError, ValueError) as exc:
        return {"adresse": host, "joignable": False, "erreur": str(getattr(exc, "reason", exc))[:160]}
    return {"adresse": host, "joignable": status < 500, "code": status,
            "delai_ms": round((time.monotonic() - started) * 1000)}


def cloudflare() -> dict:
    domain = hotes.domain()
    checks = []
    if domain:
        checks = _slow("exterieur", lambda: [_outside(f"relais.{domain}", "/api/v1/sante"),
                                             _outside(f"app.{domain}", "/connexion"),
                                             _outside(f"www.{domain}", "/")])
    return {"service": _service_state("cloudflared"), "tunnel": _tunnel_ready(), "domaine": domain,
            "exterieur": checks, "verifie_il_y_a_s": round(time.monotonic() - _SLOW["exterieur"][0])
            if "exterieur" in _SLOW and domain else None}


# ------------------------------------------------------------------ les voisins
def _routes_engine() -> bool | None:
    """BRouter, le programme à part qui calcule les parcours : répond-il ? None : pas installé."""
    from ..parcours import moteur

    engine = moteur.actuel()
    return engine.repond() if engine else None


def neighbours() -> dict:
    update = None
    raw = _read(str(Path(os.environ.get("FOULEE_MAJ") or "/var/lib/foulee/maj") / "etat.json"))
    if raw:
        try:
            update = json.loads(raw)
        except ValueError:
            update = None
    with store.session() as conn:
        last_push = garmin_recus.last_push(conn)
        coros = conn.execute("SELECT COUNT(*) AS relies, COUNT(refus_le) AS refus FROM coros_liens").fetchone()
    sent = copies.ready()
    return {"relais": _service_state("foulee-relais"), "mise_a_jour": update, "garmin_dernier_envoi": last_push,
            "coros": dict(coros),                                        # combien de comptes, et combien à relier de nouveau
            "courriel": courriel.ready(), "parcours": _slow("parcours", _routes_engine), "drive": {"pret": sent, "dernier": (copies.state().get("dernier") or {}).get("le"),
                                                    "nuits_ratees": copies.missed() if sent else 0}}


def snapshot() -> dict:
    return {"machine": machine(), "cloudflare": cloudflare(), "voisins": neighbours(), "heure": store.now(),
            "version": __version__, "presents": presence.now_here()}


def forget() -> None:
    """Les tests : repartir de zéro."""
    _SLOW.clear()
    _PREVIOUS.update(cpu=None, net=None, at=None)
