"""Construit un PDF à partir d'une page HTML de docs/ et des captures (scripts/notice/captures.py).

    python3 scripts/notice/pdf.py docs/notice/notice.html DOSSIER_CAPTURES foulee/site/notice-foulee-en-ligne.pdf

La page est copiée dans un dossier de travail avec les polices de Foulée et les captures, réduites (1600 pixels de
large au plus, JPEG qualité 80) pour que le PDF reste léger ; « {{DATE} } » y devient le mois en cours.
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

source, captures, target = Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3])
work = Path(tempfile.mkdtemp(prefix="foulee-pdf-"))
shutil.copytree(ROOT / "foulee" / "static" / "fonts", work / "fonts")
(work / "captures").mkdir()
for image in captures.glob("*.jpg"):
    with Image.open(image) as im:
        im = im.convert("RGB")
        if im.width > 1600:
            im = im.resize((1600, round(im.height * 1600 / im.width)), Image.LANCZOS)
        im.save(work / "captures" / image.name, quality=80, optimize=True, progressive=True)
today = date.today()  # noqa: DTZ011 (le jour local)
html = source.read_text(encoding="utf-8").replace("{{DATE}}", f"{MONTHS[today.month - 1].capitalize()} {today.year}")
(work / "page.html").write_text(html, encoding="utf-8")
with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page()
    page.goto((work / "page.html").as_uri())
    page.wait_for_load_state("networkidle")
    page.evaluate("document.fonts.ready")
    target.parent.mkdir(parents=True, exist_ok=True)
    page.pdf(path=str(target), format="A4", print_background=True, prefer_css_page_size=True,
             display_header_footer=True, header_template="<span></span>",
             footer_template='<div style="width:100%;font:8px Barlow,sans-serif;color:#8a9494;padding:0 15mm;'
                             'display:flex;justify-content:space-between"><span>Foulée en ligne</span>'
                             '<span><span class="pageNumber"></span></span></div>')
    browser.close()
shutil.rmtree(work)
print(target, round(target.stat().st_size / 1e6, 1), "Mo")
