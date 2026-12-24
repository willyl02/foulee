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


def test_foulee_asks_with_its_own_windows():
    """Une question passe par fenetres.js : celles du navigateur (« app.foulee-coach.com indique… ») ne disent ni ce
    qui se passe ni sur quoi on clique. La page d'administration, à part, garde les siennes."""
    found = [f"{path.name}:{i}" for path in sorted(JS.glob("*.js")) if not path.name.startswith("admin-")
             for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
             if re.search(r"window\.(confirm|prompt|alert)\(", line)]
    assert not found, "fenêtre du navigateur : " + ", ".join(found)


def test_unsaved_work_is_guarded():
    """Un clic dans la colonne de gauche faisait perdre un plan, une séance ou des groupes pas enregistrés, sans un mot :
    ces pages le disent à garde.js, et le routeur demande avant d'ouvrir une autre page."""
    for name in ("atelier.js", "coach-plans.js", "coach-proposer.js", "coach-reglages.js"):
        assert re.search(r"\bguard\(\(\) =>", (JS / name).read_text(encoding="utf-8")), name
    app = (JS / "app.js").read_text(encoding="utf-8")
    assert "if (await mayLeave(e.oldURL)) route();" in app and 'addEventListener("hashchange", route)' not in app


def test_errors_look_like_errors():
    """« toast(texte, true) » ne marque rien : une erreur s'affiche avec { error: true } (en rouge, et plus longtemps)."""
    found = [f"{path.name}:{i}" for path in sorted(JS.glob("*.js")) if not path.name.startswith("admin-")
             for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
             if re.search(r"toast\??\.?\((?:err\.message\)|.*, true\))", line)]
    assert not found, "erreur sans { error: true } : " + ", ".join(found)


def test_displayed_text_is_never_read_back():
    """typographie.js rend insécables les espaces de ce qui s'affiche : l'unité d'un curseur, relue dans son propre
    texte en coupant aux espaces, revenait avec l'ancien chiffre (« 80 80 % »). Une valeur se garde dans data-…"""
    found = [f"{path.name}:{i}" for path in sorted(JS.glob("*.js"))
             for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
             if re.search(r"\b(textContent|innerText)(\.trim\(\))?\.(split|match|replace)\(", line)]
    assert not found, "texte affiché relu : " + ", ".join(found)


def test_a_form_that_redraws_keeps_the_field():
    """Redessiner un formulaire enlève le champ où l'on tape : « 06 » dans une heure de poste, et il fallait recliquer
    pour les minutes ; le nombre de répétitions changé, le champ suivant perdait la main. focus.js y ramène."""
    for name in ("atelier.js", "coach-proposer.js", "settings-notifs.js", "settings-schedule.js"):
        assert "keepFocus(" in (JS / name).read_text(encoding="utf-8"), name
    blocks = (JS / "bloc-editor.js").read_text(encoding="utf-8")
    assert "export function showRest" in blocks and '"repetitions", "genre"' not in (JS / "atelier.js").read_text(encoding="utf-8")
