"""La notice de Foulée en ligne : ses renvois mènent quelque part, et ses tableaux tirés du code se font toujours."""

import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHAPTERS = sorted((ROOT / "docs/notice/chapitres").glob("*.html"))
TEXT = {p.name: p.read_text(encoding="utf-8") for p in [ROOT / "docs/notice/notice.html", *CHAPTERS]}


def references():
    spec = importlib.util.spec_from_file_location("references_notice", ROOT / "scripts/notice/references.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_link_of_the_notice_has_a_target():
    ids = [i for text in TEXT.values() for i in re.findall(r'\bid="([^"]+)"', text)]
    assert len(ids) == len(set(ids)), "deux titres portent le même identifiant"
    lost = [(name, link) for name, text in TEXT.items() for link in re.findall(r'href="#([^"]+)"', text) if link not in ids]
    assert not lost


def test_the_tables_taken_from_the_code_are_all_there():
    ref = references()
    tables = {f.__name__: f() for f in ref.ALL}
    asked = {name for text in TEXT.values() for name in re.findall(r"\{\{REF:(\w+)\}\}", text)}
    assert asked <= set(tables)
    assert all(tables[name] for name in asked)
    # un réglage de tuile dont l'éditeur n'a pas de libellé s'afficherait sous son nom de code
    assert "_" not in re.sub(r"<[^>]+>", "", tables["tuiles"])
