"""La version installée n'est plus suivie : l'encadré qui l'annonce et renvoie vers Foulée en ligne."""
from pathlib import Path

APP = Path(__file__).resolve().parent.parent / "foulee" / "static" / "js" / "app.js"


def test_local_version_announces_its_end():
    source = APP.read_text(encoding="utf-8")
    assert "function endOfLife()" in source and 'ONLINE_URL = "https://app.foulee-coach.com"' in source
    assert "n'est plus suivie" in source and "Désinstaller" in source and "corbeille" in source   # Windows et Mac
    # en local seulement : Foulée en ligne passe avant (return), l'encadré vient après
    render = source[source.index("function renderStrip()"):]
    assert render.index("if (isOnline(b))") < render.index("endOfLife() + html")
