"""Les images du site (www.), prises au téléphone sur le Foulée de démonstration : la séance du jour, le calendrier et un
parcours. Toujours des comptes fictifs, et la carte d'exemple (carte_demo.py doit tourner).

    python3 scripts/notice/captures_site.py DOSSIER_DEMO foulee/site/images [nom,nom…]

Deux fois la taille où le site les montre, en WebP : elles restent nettes, et la page légère.
"""

import io
from datetime import datetime

from navigateur import APP, CHROMIUM, ERRORS, FRENCH, ONLY, OUT, context, go, home_on, page_of
from PIL import Image
from playwright.sync_api import sync_playwright

PHONE = {"width": 390, "height": 844, "scale": 2, "mobile": True}


def keep(page, name):
    if ONLY and name not in ONLY:
        return
    page.evaluate("document.querySelector('#toasts')?.replaceChildren(); window.scrollTo(0, 0)")
    page.wait_for_timeout(300)
    Image.open(io.BytesIO(page.screenshot())).convert("RGB").save(OUT / f"{name}.webp", quality=84, method=6)
    print("image", name, (OUT / f"{name}.webp").stat().st_size // 1024, "Ko")


with sync_playwright() as p:
    browser = p.chromium.launch(args=CHROMIUM, env=FRENCH)
    page = page_of(context(browser, "camille", **PHONE))
    home_on(page, "matin")
    keep(page, "seance-du-jour")
    page.context.close()
    page = page_of(context(browser, "camille", **PHONE))
    page.clock.set_fixed_time(datetime.now().replace(hour=8, minute=5))  # noqa: DTZ005 (l'heure du navigateur)
    go(page, APP + "/#/vue/calendrier", 5000)
    keep(page, "calendrier")
    page.context.close()
    page = page_of(context(browser, "camille", **PHONE))    # à l'heure vraie : arrêtée, la carte ne finirait pas de s'afficher
    go(page, APP + "/#/parcours", 4500)
    if page.locator("button.pc-resume").is_visible():      # la page rouvre sur la dernière recherche
        page.locator("button.pc-resume").tap()
        page.wait_for_timeout(700)
    # la séance du coach, avec un peu moins de chemin que d'habitude : la zone d'exemple est petite, elle en a peu
    choice = page.locator(".pc-panneau option", has_text="Seuil 3 × 10 min (coach)").first.get_attribute("value")
    page.locator("select[data-seance]").select_option(choice)
    page.wait_for_timeout(1200)
    page.locator("input[data-chemin]").evaluate(
        "(e) => { e.value = 40; e.dispatchEvent(new Event('input', { bubbles: true })); e.dispatchEvent(new Event('change', { bubbles: true })); }")
    page.get_by_text("Proposer des parcours").first.tap()
    page.get_by_text("Parcours 1 sur").first.wait_for(timeout=40000)
    page.wait_for_timeout(6000)
    keep(page, "parcours")
    browser.close()
print("ERREURS:", ERRORS[:10])
