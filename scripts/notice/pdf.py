"""Construit un PDF à partir d'une page HTML de docs/ et des captures (scripts/notice/captures.py, captures_notice.py).

    python3 scripts/notice/pdf.py docs/notice/notice.html DOSSIER_CAPTURES foulee/site/notice-foulee-en-ligne.pdf
    python3 scripts/notice/pdf.py docs/presentation-acct/presentation.html DOSSIER_CAPTURES \
        foulee/site/presentation-foulee-acct.pdf --sans-pied --largeur=2200

La page est copiée dans un dossier de travail avec les polices et les logos de Foulée, les autres fichiers de son
dossier (un QR code…) et les captures, réduites (1600 pixels de large au plus, « --largeur=N » pour changer, JPEG
qualité 80, « --qualite=N ») pour que le PDF reste léger ; « {{DATE} } » y devient la version de Foulée et le mois en
cours. Le format de page est celui de la page (@page) ; « --sans-pied » retire le pied de page (nom et numéro), pour
une présentation ; « --pied=TEXTE » change le nom du pied de page (« Foulée en ligne » sinon).

La notice a en plus :
- « {{CHAPITRES} } » : les fichiers de chapitres/, mis bout à bout dans l'ordre de leur nom ;
- « {{REF:nom} } » : un tableau tiré du code (scripts/notice/references.py) ;
- « {{FIG:nom|légende|largeur en mm} } » : une capture (la largeur est facultative) ;
- un élément « data-toc » : le sommaire, l'index et les renvois se remplissent tout seuls (sommaire.js), avec le numéro
  de page de chaque titre, lu dans un premier PDF ; chaque page garde un lien « ↑ Sommaire » en pied.
"""

import json
import re
import shutil
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from foulee import __version__  # noqa: E402 (aucune dépendance : le Python du système suffit)
from foulee.francais import spaces  # noqa: E402

MONTHS = ["janvier", "février", "mars", "avril", "mai", "juin", "juillet", "août", "septembre", "octobre", "novembre",
          "décembre"]
UP = "↑ Sommaire"

args = [a for a in sys.argv[1:] if not a.startswith("--")]
flags = dict(a.partition("=")[::2] for a in sys.argv[1:] if a.startswith("--"))
source, captures, target = Path(args[0]), Path(args[1]), Path(args[2])
width, quality = int(flags.get("--largeur") or 1600), int(flags.get("--qualite") or 80)


def figure(match: re.Match) -> str:
    name, _, rest = match[1].partition("|")
    caption, _, size = rest.partition("|")
    if not (captures / f"{name}.jpg").exists():
        sys.exit(f"capture absente : {name}")
    style = f' style="width:{size}mm"' if size else ""
    return (f'<figure><img src="captures/{name}.jpg" alt=""{style}>'
            + (f"<figcaption>{caption}</figcaption>" if caption else "") + "</figure>")


def expand(html: str) -> str:
    """Les chapitres, les tableaux tirés du code, les captures, la date."""
    if "{{CHAPITRES}}" in html:
        parts = sorted((source.parent / "chapitres").glob("*.html"))
        html = html.replace("{{CHAPITRES}}", "\n".join(p.read_text(encoding="utf-8") for p in parts))
    if names := sorted(set(re.findall(r"\{\{REF:(\w+)\}\}", html))):
        out = subprocess.run(["uv", "run", "--frozen", "python", "scripts/notice/references.py", *names], cwd=ROOT, check=True,
                             capture_output=True, text=True).stdout
        tables = json.loads(out)
        html = re.sub(r"\{\{REF:(\w+)\}\}", lambda m: tables[m[1]], html)
    html = re.sub(r"\{\{FIG:([^}]+)\}\}", figure, html)
    today = date.today()  # noqa: DTZ011 (le jour local)
    return html.replace("{{DATE}}", f"Version {__version__}, {MONTHS[today.month - 1]} {today.year}")


def pages_of(pdf: Path) -> dict[str, int]:
    """Le numéro de page de chaque titre visé par un lien."""
    from pypdf import PdfReader
    reader = PdfReader(pdf)
    return {name.lstrip("/"): reader.get_destination_page_number(d) + 1 for name, d in reader.named_destinations.items()}


def link_footer(pdf: Path, page: int, mask: Path) -> None:
    """« ↑ Sommaire », au milieu du pied : Chromium n'y garde pas les liens, on les pose sur chaque page."""
    from pypdf import PdfReader, PdfWriter
    from pypdf.annotations import Link
    from pypdf.generic import Fit
    writer = PdfWriter(clone_from=pdf)
    for n in range(page, len(writer.pages)):
        middle = float(writer.pages[n].mediabox.width) / 2
        writer.add_annotation(n, Link(rect=(middle - 40, 14, middle + 40, 36), target_page_index=page - 1, fit=Fit.fit()))
    writer.pages[0].merge_page(PdfReader(mask).pages[0])  # la couverture se passe de pied de page
    writer.write(pdf)


work = Path(tempfile.mkdtemp(prefix="foulee-pdf-"))
shutil.copytree(ROOT / "foulee" / "static" / "fonts", work / "fonts")
shutil.copytree(ROOT / "foulee" / "static" / "logos", work / "logos")
for extra in source.parent.iterdir():
    if extra.is_file() and extra.suffix != ".html":
        shutil.copy(extra, work / extra.name)
html = expand(source.read_text(encoding="utf-8"))
(work / "captures").mkdir()
for image in captures.glob("*.jpg"):
    if f"captures/{image.name}" not in html:
        continue
    with Image.open(image) as im:
        im = im.convert("RGB")
        if im.width > width:
            im = im.resize((width, round(im.height * width / im.width)), Image.LANCZOS)
        im.save(work / "captures" / image.name, quality=quality, optimize=True, progressive=True)
toc = "data-toc" in html
(work / "page.html").write_text(html if toc else spaces(html), encoding="utf-8")      # avec un sommaire, sommaire.js s'en charge
middle = f'<span style="color:#d3263a">{UP}</span>' if toc else ""
footer = {} if "--sans-pied" in flags else {
    "display_header_footer": True, "header_template": "<span></span>",
    "footer_template": '<div style="width:100%;font:8px Barlow,sans-serif;color:#8a9494;padding:0 15mm;'
                       'display:grid;grid-template-columns:1fr auto 1fr"><span>' + flags.get("--pied", "Foulée en ligne")
                       + f'</span>{middle or "<span></span>"}'
                       '<span style="text-align:right"><span class="pageNumber"></span></span></div>'}
with sync_playwright() as p:
    browser = p.chromium.launch()
    page = browser.new_page()
    page.goto((work / "page.html").as_uri())
    page.wait_for_load_state("networkidle")
    page.evaluate("document.fonts.ready")
    target.parent.mkdir(parents=True, exist_ok=True)

    def build() -> None:
        page.pdf(path=str(target), format="A4", print_background=True, prefer_css_page_size=True, outline=toc, tagged=toc,
                 **footer)
    if toc:
        page.evaluate((Path(__file__).parent / "sommaire.js").read_text(encoding="utf-8"))
        build()
        pages = pages_of(target)
        lost = page.evaluate("(pages) => { const lost = []; document.querySelectorAll('[data-page]').forEach((n) => {"
                             " const p = pages[n.dataset.page]; if (p) n.textContent = p; else lost.push(n.dataset.page); }); return lost; }", pages)
        if lost:
            sys.exit(f"titres sans page : {lost[:10]}")
        build()
        if pages_of(target) != pages:
            sys.exit("les numéros de page ont bougé entre les deux passages")
        color = page.evaluate("getComputedStyle(document.querySelector('.cover')).backgroundColor")
        page.set_content(f'<div style="position:fixed;left:0;right:0;bottom:0;height:14mm;background:{color}"></div>')
        page.pdf(path=str(work / "bandeau.pdf"), format="A4", print_background=True)
        link_footer(target, pages["sommaire"], work / "bandeau.pdf")
    else:
        build()
    browser.close()
shutil.rmtree(work)
print(target, round(target.stat().st_size / 1e6, 1), "Mo")
