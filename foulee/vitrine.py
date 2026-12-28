"""Le site public de Foulée (<domaine> et www.<domaine>) : ce que fait Foulée, en images, les liens vers l'appli en ligne et les
documents, politique de confidentialité et conditions d'utilisation (exigés par Garmin et par la loi).

Les images (foulee/site/images) viennent de la démonstration : scripts/notice/captures_site.py les refait.

Les pages (foulee/site/) ne contiennent ni nom ni adresse : ils viennent de l'environnement du serveur
(FOULEE_RESPONSABLE, FOULEE_HEBERGEUR) et de l'adresse de contact de Foulée (retours.CONTACT_EMAIL).
"""

from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse, HTMLResponse, PlainTextResponse, Response

from . import __version__, config, francais, retours

SITE_DIR = Path(__file__).with_name("site")
UPDATED = "28 décembre 2026"
PAGES = {"/": "index.html", "/confidentialite": "confidentialite.html", "/conditions": "conditions.html"}
LOGO = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 32 32"><rect width="32" height="32" rx="7" fill="#182020"/>'
        '<rect x="8" y="6" width="5.5" height="20" rx="1.2" fill="#fff"/><rect x="8" y="6" width="16.5" height="5.5" '
        'rx="1.2" fill="#fff"/><rect x="8" y="14.5" width="12.5" height="5.5" rx="1.2" fill="#d3263a"/></svg>')
HEADERS = {"Content-Security-Policy": "default-src 'none'; style-src 'self'; img-src 'self'; font-src 'self'; "
                                      "base-uri 'none'; form-action 'none'; frame-ancestors 'none'",
           "Referrer-Policy": "strict-origin-when-cross-origin", "X-Content-Type-Options": "nosniff",
           "Cache-Control": "public, max-age=600"}


def values() -> dict[str, str]:
    from .relais import hotes

    domain = hotes.domain()
    return {
        "{{APP}}": f"https://app.{domain}" if domain else "/",
        "{{CONTACT}}": retours.CONTACT_EMAIL.strip() or "",
        "{{RESPONSABLE}}": os.environ.get("FOULEE_RESPONSABLE", "").strip() or "l'administrateur de Foulée",
        "{{HEBERGEUR}}": os.environ.get("FOULEE_HEBERGEUR", "").strip()
        or "Oracle Cloud Infrastructure (Oracle Corporation), serveur situé dans l'Union européenne",
        "{{MAJ}}": UPDATED,
    }


def render(name: str) -> str:
    text = (SITE_DIR / name).read_text(encoding="utf-8")
    for key, value in values().items():
        text = text.replace(key, value)
    return francais.spaces(text)      # aucun « : » seul en début de ligne, au téléphone surtout


NOTICE = SITE_DIR / "notice-foulee-en-ligne.pdf"
PRESENTATION = SITE_DIR / "presentation-foulee-acct.pdf"
# Les guides (docs/guides, construits par scripts/notice/pdf.py) : adresse publique -> (fichier, nom à l'enregistrement). Celui des
# montres COROS n'a pas de lien sur le site tant qu'elles sont en test : on en donne l'adresse à qui les essaie
GUIDES = {f"/guide-{key}.pdf": (SITE_DIR / f"guide-{key}-foulee-en-ligne.pdf", f"Foulée en ligne, {name}.pdf") for key, name in (
    ("eleve", "guide de l'élève"), ("coach", "guide du coach"), ("atelier", "guide de l'Atelier"), ("parcours", "guide de Parcours"),
    ("coros", "guide des montres COROS"))}


def _pdf(path: Path, name: str) -> FileResponse:
    """Un PDF ouvert dans le navigateur (et enregistré sous un nom clair)."""
    return FileResponse(path, media_type="application/pdf", filename=name, content_disposition_type="inline",
                        headers={"Cache-Control": "public, max-age=3600"})


def notice_response() -> FileResponse:
    """La notice de Foulée en ligne (docs/notice, construite par scripts/notice/pdf.py)."""
    return _pdf(NOTICE, "Notice Foulée en ligne.pdf")


def presentation_response() -> FileResponse:
    """La présentation pour les membres de l'ACCT (docs/presentation-acct, construite par scripts/notice/pdf.py)."""
    return _pdf(PRESENTATION, "Foulée, présentation pour les membres de l'ACCT.pdf")


def serve_guides(app: FastAPI) -> None:
    """Chaque guide à son adresse, sur le site comme dans l'appli."""
    def guide(path: str):
        def answer() -> FileResponse:
            return _pdf(*GUIDES[path])
        return answer

    for path in GUIDES:
        app.get(path)(guide(path))


def create_site_app() -> FastAPI:
    app = FastAPI(title="Foulée", version=__version__, docs_url=None, redoc_url=None, openapi_url=None)

    def page(path: str) -> HTMLResponse:
        return HTMLResponse(render(PAGES[path]), headers=HEADERS)

    @app.get("/", response_class=HTMLResponse)
    def home() -> HTMLResponse:
        return page("/")

    @app.get("/confidentialite", response_class=HTMLResponse)
    def privacy() -> HTMLResponse:
        return page("/confidentialite")

    @app.get("/conditions", response_class=HTMLResponse)
    def terms() -> HTMLResponse:
        return page("/conditions")

    @app.get("/site.css")
    def css() -> FileResponse:
        return FileResponse(SITE_DIR / "site.css", media_type="text/css", headers=HEADERS)

    @app.get("/logo.svg")
    def logo() -> Response:
        return Response(LOGO, media_type="image/svg+xml", headers=HEADERS)

    @app.get("/polices/{name}")
    def font(name: str) -> Response:
        path = config.STATIC_DIR / "fonts" / name
        if "/" in name or not name.endswith(".woff2") or not path.is_file():
            return PlainTextResponse("Introuvable.", status_code=404)
        return FileResponse(path, media_type="font/woff2", headers={**HEADERS, "Cache-Control": "public, max-age=86400"})

    @app.get("/images/{name}")
    def image(name: str) -> Response:
        path = SITE_DIR / "images" / name
        if "/" in name or not name.endswith(".webp") or not path.is_file():
            return PlainTextResponse("Introuvable.", status_code=404)
        return FileResponse(path, media_type="image/webp", headers={**HEADERS, "Cache-Control": "public, max-age=3600"})

    @app.get("/notice.pdf")
    def notice() -> FileResponse:
        return notice_response()

    @app.get("/presentation.pdf")
    def presentation() -> FileResponse:
        return presentation_response()

    serve_guides(app)

    @app.get("/robots.txt", response_class=PlainTextResponse)
    def robots() -> str:
        return "User-agent: *\nAllow: /\n"

    @app.api_route("/{path:path}", methods=["GET", "HEAD", "POST", "PUT", "DELETE", "PATCH"], include_in_schema=False)
    def missing(path: str) -> HTMLResponse:
        return HTMLResponse(render("introuvable.html"), status_code=404, headers=HEADERS)

    return app
