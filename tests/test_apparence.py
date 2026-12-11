"""Réglages → Apparence : les styles des thèmes clair et sombre (static/js/apparence.js, reglages.clean_appearance)."""

import re
from pathlib import Path

import pytest

from foulee import db, reglages

JS = (Path(__file__).parents[1] / "foulee" / "static" / "js" / "apparence.js").read_text(encoding="utf-8")


def test_styles_are_the_same_in_the_page_and_on_the_server():
    for theme, styles in reglages.APPEARANCE_STYLES.items():
        block = JS[JS.index(f"  {theme}: ["):]
        block = block[:block.index("\n  ],")]
        assert tuple(re.findall(r'id: "([a-z]+)"', block)) == styles, theme
        assert f'{theme}: "{styles[0]}"' in JS  # le premier est le style de Foulée (app.css)


def test_appearance_is_checked_and_saved():
    with db.session() as conn:
        assert db.get_settings(conn)["apparence"] is None
        value = {"clair": "sable", "sombre": "perso",
                 "perso_sombre": {"page": "#000000", "surface": "#111111", "ink": "#EEEEEE", "accent": "#ff6600"}}
        saved, recompute = reglages.apply(conn, {"apparence": value})
        assert recompute is False
        assert saved["apparence"]["perso_sombre"]["ink"] == "#eeeeee" and saved["apparence"]["clair"] == "sable"
        assert reglages.apply(conn, {"apparence": None})[0]["apparence"] is None
        for wrong in ({"clair": "nuit"}, {"sombre": "perso"}, {"clair": "perso", "perso_clair": {"page": "rouge"}},
                      {"couleur": "#000000"}, "sombre"):
            with pytest.raises(reglages.SettingsError):
                reglages.apply(conn, {"apparence": wrong})
