"""Les captures du guide des montres COROS (docs/guides/guide-coros.html).

    FOULEE_COROS=1 uv run python scripts/notice/demo_en_ligne.py DOSSIER_DEMO &      # avec le faux COROS (demo_coros.py)
    python3 scripts/notice/captures_coros.py DOSSIER_DEMO CAPTURES [nom,nom…]
"""

from datetime import date, timedelta

from navigateur import APP, CHROMIUM, ERRORS, FRENCH, OUT, context, go, page_of, want
from playwright.sync_api import sync_playwright

SENT = ((1, "Seuil 3 × 10 min"), (3, "VMA courte 10 × 400 m"), (6, "Allure semi 3 × 3000 m"))   # dans combien de jours


def clip(page, name, selector, until=None, pad=0):
    """Un bloc de la page, sans message par-dessus ; jusqu'à ``until``, s'il est plus long que ce qu'on montre."""
    if not want(name):
        return
    page.evaluate("document.querySelector('#toasts')?.replaceChildren()")
    page.mouse.move(3, 3)
    page.wait_for_timeout(350)
    page.locator(selector).first.scroll_into_view_if_needed()
    page.wait_for_timeout(250)
    box = page.locator(selector).first.bounding_box()
    if until:
        last = page.locator(until).first.bounding_box()
        box["height"] = last["y"] + last["height"] - box["y"]
    page.screenshot(path=str(OUT / f"{name}.jpg"), type="jpeg", quality=88,
                    clip={"x": box["x"] - pad, "y": box["y"], "width": box["width"] + 2 * pad, "height": box["height"] + pad})
    print("capture", name)


def main(browser):
    def opened(who, **options):
        return page_of(context(browser, who, **{"width": 1180, "height": 1300, "scale": 2, **options}))

    card = '[data-service="coros"]'
    page = opened("hugo")                            # une Garmin, pas encore de COROS
    go(page, APP + "/#/reglages?section=coros", 3000)
    clip(page, "coros-relier", card)
    page = opened("camille")                         # les deux montres
    go(page, APP + "/#/reglages?section=coros", 3000)
    clip(page, "coros-deux", card)
    page = opened("lena")                            # une COROS seulement
    go(page, APP + "/#/reglages?section=coros", 3000)
    clip(page, "coros-carte", card)
    go(page, APP + "/#/vue/accueil", 3500)
    if want("coros-accueil"):
        page.evaluate("window.scrollTo(0, 0)")
        page.wait_for_timeout(300)
        page.screenshot(path=str(OUT / "coros-accueil.jpg"), type="jpeg", quality=88, clip={"x": 0, "y": 0, "width": 1180, "height": 780})
        print("capture coros-accueil")
    clip(page, "coros-forme", ".tile--forme")
    if want("coros-commentaire", "coros-calendrier"):
        go(page, APP + "/#/atelier", 2500)
        page.get_by_role("tab", name="Qualité").click()
        for days, name in SENT:
            page.locator(".at-type", has_text=name).first.click()
            page.wait_for_timeout(700)
            if days == 1:
                clip(page, "coros-commentaire", ".at-garmin")
            page.fill("[data-date]", (date.today() + timedelta(days=days)).isoformat())  # noqa: DTZ011 (le jour local)
            page.dispatch_event("[data-date]", "change")
            page.click("[data-watch]")
            page.wait_for_timeout(1300)
        page.set_viewport_size({"width": 1400, "height": 1100})
        go(page, APP + f"/#/vue/calendrier?jour={date.today() + timedelta(days=1)}", 3000)  # noqa: DTZ011
        clip(page, "coros-calendrier", ".tile--agenda")
    page = opened("sam", width=700)                  # « Quelle montre as-tu ? », la COROS choisie
    go(page, APP + "/#/mise-en-route?seule=montre", 3000)
    page.click('.marques [data-brand="coros"]')
    page.wait_for_timeout(1200)
    clip(page, "coros-marques", ".welcome.mer", until=".welcome.mer [data-link]", pad=20)


with sync_playwright() as p:
    chromium = p.chromium.launch(args=CHROMIUM, env=FRENCH)
    main(chromium)
    chromium.close()
print("erreurs JS :", ERRORS or "aucune")
