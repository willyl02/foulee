"""Les fichiers de l'interface (JavaScript, styles, polices), gardés par le navigateur jusqu'à la version suivante.

La page d'accueil les demande sous une adresse qui porte leur empreinte (« /static/v-3f9c…/js/app.js ») : le navigateur
les garde un an sans rien redemander, et la moindre modification change l'adresse. Les modules s'importent par chemins
relatifs (« ./format.js ») : ils héritent du préfixe sans qu'on y touche. Demandés sans empreinte, ou avec une ancienne,
ils se revalident à chaque visite, comme avant.
"""
from __future__ import annotations

import hashlib
import re
import time
from pathlib import Path

from fastapi.staticfiles import StaticFiles

from . import config

KEPT = "public, max-age=31536000, immutable"
_PREFIX = re.compile(r"^v-([0-9a-f]{12})/(.+)$")
_IMPORT = re.compile(r"""^\s*(?:import|export)\b[^;"']*?(?:from\s*)?["'](\./[\w./-]+\.js)["']""", re.M)
_CACHE: dict = {"at": None, "mark": "", "modules": ()}


def _files() -> list[Path]:
    root = config.STATIC_DIR
    return sorted(p for part in ("js", "css", "vendor", "fonts") for p in (root / part).rglob("*") if p.is_file())


def _modules(entry: str = "js/app.js") -> tuple[str, ...]:
    """Tout ce que la page charge à partir d'app.js : annoncé d'un coup, au lieu d'être découvert import par import."""
    root, seen, todo = config.STATIC_DIR, [], [entry]
    while todo:
        name = todo.pop(0)
        if name in seen or not (root / name).is_file():
            continue
        seen.append(name)
        folder = name.rsplit("/", 1)[0]
        todo += [f"{folder}/{found[2:]}" for found in _IMPORT.findall((root / name).read_text(encoding="utf-8"))]
    return tuple(seen)


def _current() -> dict:
    # la date et la taille suffisent, et se relisent en 1 ms : un fichier modifié pendant que le serveur tourne (en
    # développement, pendant une mise à jour) change l'empreinte sans relancer
    if _CACHE["at"] is None or time.monotonic() - _CACHE["at"] > 2:
        digest = hashlib.sha256()
        for path in _files():
            stat = path.stat()
            digest.update(f"{path.relative_to(config.STATIC_DIR).as_posix()}|{stat.st_mtime_ns}|{stat.st_size}\n".encode())
        mark = digest.hexdigest()[:12]
        if mark != _CACHE["mark"]:
            _CACHE.update(mark=mark, modules=_modules())
        _CACHE["at"] = time.monotonic()
    return _CACHE


def mark() -> str:
    return _current()["mark"]


def url(path: str) -> str:
    """« /static/js/x.js » → son adresse avec l'empreinte du moment."""
    return path.replace("/static/", f"/static/v-{mark()}/", 1)


def page(name: str = "index.html") -> str:
    """La page de l'interface : ses fichiers avec leur empreinte, et ses modules annoncés."""
    html = (config.STATIC_DIR / name).read_text(encoding="utf-8")
    html = html.replace('"/static/', f'"/static/v-{mark()}/')
    links = "\n".join(f'  <link rel="modulepreload" href="{url("/static/" + m)}">' for m in _current()["modules"])
    return html.replace("</head>", f"{links}\n</head>", 1)


class KeptStatic(StaticFiles):
    """« v-empreinte/chemin » sert « chemin », gardé un an si l'empreinte est celle du moment."""

    async def get_response(self, path: str, scope):
        found = _PREFIX.match(path.replace("\\", "/"))
        response = await super().get_response(found.group(2) if found else path, scope)
        fresh = found and found.group(1) == mark() and response.status_code in (200, 206, 304)
        response.headers["Cache-Control"] = KEPT if fresh else "no-cache"
        return response
