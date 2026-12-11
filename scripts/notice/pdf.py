"""Construit un PDF à partir d'une page HTML de docs/ et des captures (scripts/notice/captures.py).

    python3 scripts/notice/pdf.py docs/notice/notice.html DOSSIER_CAPTURES foulee/site/notice-foulee-en-ligne.pdf
    python3 scripts/notice/pdf.py docs/presentation-acct/presentation.html DOSSIER_CAPTURES \
        foulee/site/presentation-foulee-acct.pdf --sans-pied --largeur=2200

La page est copiée dans un dossier de travail avec les polices et les logos de Foulée, les autres fichiers de son
dossier (un QR code…) et les captures, réduites (1600 pixels de large au plus, « --largeur=N » pour changer, JPEG
qualité 80) pour que le PDF reste léger ; « {{DATE} } » y devient le mois en cours. Le format de page est celui de la
page (@page) ; « --sans-pied » retire le pied de page (nom et numéro), pour une présentation ; « --pied=TEXTE » change
le nom du pied de page (« Foulée en ligne » sinon).
"""

import shutil
import sys
import tempfile
from datetime import date
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
MONTHS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre",
          "décembre"]

args = [a for a in sys.argv[1:] if not a.startswith("--")]
flags = dict(a.partition("=")[::2] for a in sys.argv[1:] if a.startswith("--"))
source, captures, target = Path(args[0]), Path(args[1]), Path(args[2])
width = int(flags.get("--largeur") or 1600)
work = Path(tempfile.mkdtemp(prefix="foulee-pdf-"))
shutil.copytree(ROOT / "foulee" / "static" / "fonts", work / "fonts")
shutil.copytree(ROOT / "foulee" / "static" / "logos", work / "logos")
for extra in source.parent.iterdir():
    if extra.is_file() and extra.suffix != ".html":
        shutil.copy(extra, work / extra.name)
(work / "captures").mkdir()
for image in captures.glob("*.jpg"):
    with Image.open(image) as im:
        im = im.convert("RGB")
        if im.width > width:
            im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
        im.save(work / "captures" / image.name, quality=80, optimize=True, progressive=True)
today = date.today()  # noqa: DTZ011 (le jour local)
html = source.read_text(encoding="utf-8").replace("{{DATE}}", f"{MONTHS[today.month - 1].capitalize()} {today.year}")
(work / "page.html").write_text(html, encoding="utf-8")
footer = {} if "--sans-pied" in flags else {
    "display_header_footer": True, "header_template": "<span></span>",
    "footer_template": '<div style="width:100%;font:8px Barlow,sans-serif;color:#8a9494;padding:0 15mm;'
                       'display:flex;justify-content:space-between"><span>' + flags.get("--pied", "Foulée en ligne") + '</span>'
                       '<span><span class="pageNumber"></span></span></div>'}
with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page()
    page.goto((work / "page.html").as_uri())
    page.wait_for_load_state("networkidle")
    page.evaluate("document.fonts.ready")
    target.parent.mkdir(parents=True, exist_ok=True)
    page.pdf(path=str(target), format="A4", print_background=True, prefer_css_page_size=True, **footer)
    browser.close()
shutil.rmtree(work)
print(target, round(target.stat().st_size / 1e6, 1), "Mo")
