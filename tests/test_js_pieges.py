"""Pièges JavaScript repérés dans l'interface, vérifiés sur tout le code."""

import re
from pathlib import Path

JS = Path(__file__).resolve().parent.parent / "foulee" / "static" / "js"


def _handlers(source: str):
    for match in re.finditer(r"async \((e|ev|event)\) => \{", source):
        name, start, depth, i = match.group(1), match.end(), 1, match.end()
        while i < len(source) and depth:
            depth += {"{": 1, "}": -1}.get(source[i], 0)
            i += 1
        yield name, source[start:i], source[:match.start()].count("\n") + 1


def test_no_current_target_after_await():
    """Après un await, event.currentTarget vaut null : le bouton se garde dans une variable avant
    (0.8.3 : « Cannot set properties of null » après « Envoyer à mon coach »)."""
    found = []
    for path in sorted(JS.glob("*.js")):
        for name, body, line in _handlers(path.read_text(encoding="utf-8")):
            first = body.find("await ")
            if first >= 0 and f"{name}.currentTarget" in body[first:]:
                found.append(f"{path.name}:{line}")
    assert not found, "e.currentTarget utilisé après un await : " + ", ".join(found)


def test_no_listener_on_the_page_itself():
    """#page reste d'une page à l'autre : un écouteur posé dessus survit, et agit encore sur ce qu'on a quitté.
    (« Enregistrer » un plan enregistrait aussi celui ouvert avant ; « Supprimer » proposait de supprimer les deux.)"""
    found = [f"{path.name}:{i}" for path in sorted(JS.glob("*.js"))
             for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
             if re.search(r"\bpage\.addEventListener\(", line)]
    assert not found, "écouteur posé sur la page, qui reste : " + ", ".join(found)


def test_students_for_the_watch_are_compared_by_id():
    """Les élèves choisis sont des copies (avec leur VMA) : comparés tels quels, aucun n'avait de montre reliée, et la
    séance du coach n'arrivait jamais sur la montre, sans que rien le dise."""
    assert "watchers.includes(" not in (JS / "coach-proposer.js").read_text(encoding="utf-8")
