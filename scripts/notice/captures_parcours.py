"""Les captures du chapitre « Parcours » de la notice, sur la carte d'exemple (aucun vrai lieu, aucun vrai coureur).

    uv run --no-project --with osmium --with pillow --with numpy --with scipy python scripts/notice/carte_demo.py CARTE &
    FOULEE_PARCOURS=http://127.0.0.1:17779 uv run python scripts/notice/demo_en_ligne.py DOSSIER_DEMO &
    python3 scripts/notice/captures_parcours.py DOSSIER_DEMO CAPTURES [nom,nom…]

Les boucles proposées changent à chaque recherche : si celle de la grande image est mal placée, relance.
"""

import urllib.request

from navigateur import APP, CHROMIUM, ERRORS, FRENCH, ONLY, OUT, context, go, page_of, shot
from playwright.sync_api import sync_playwright

TILES = "http://127.0.0.1:8799"
LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))
WIDE = {"width": 1500, "height": 1000}


def tiles(route):
    """Le fond d'OpenStreetMap est remplacé par celui de la carte d'exemple."""
    path = route.request.url.split("tile.openstreetmap.org", 1)[1]
    route.fulfill(body=LOCAL.open(TILES + path).read(), content_type="image/png")


def opened(browser, **options):
    ctx = context(browser, "camille", **options)
    ctx.route("https://tile.openstreetmap.org/**", tiles)
    return page_of(ctx)


def want(*names):
    return not ONLY or any(name in ONLY for name in names)


def quiet(page):
    page.evaluate("document.querySelector('#toasts')?.replaceChildren()")
    page.mouse.move(3, 3)
    page.wait_for_timeout(350)


def slide(page, name, value):
    page.evaluate("""([name, value]) => { const r = document.querySelector(`[data-${name}]`); r.value = value;
      r.dispatchEvent(new Event('input', { bubbles: true })); }""", [name, value])


def search(page, terrain, distance, share=None, climb=3):
    page.click("[data-mode=distance]")
    page.click(f"[data-terrain={terrain}]")
    slide(page, "distance", distance)
    slide(page, "cran", climb)
    if share is not None:
        slide(page, "chemin", share)
    page.locator("[data-go]").scroll_into_view_if_needed()
    page.click("[data-go]")
    page.wait_for_timeout(700)
    page.wait_for_selector("[data-go]:not([disabled])", state="attached", timeout=60_000)
    page.wait_for_timeout(1500)                     # les carreaux de la carte


def clip(page, name, left, top, right, bottom):
    page.screenshot(path=str(OUT / f"{name}.jpg"), type="jpeg", quality=86,
                    clip={"x": left, "y": top, "width": right - left, "height": bottom - top})
    print("capture", name)


def block(page, name, *selectors, pad=0, height=None):
    """Un rectangle qui réunit un ou plusieurs blocs."""
    if not want(name):
        return
    quiet(page)
    boxes = [page.locator(s).first.bounding_box() for s in selectors]
    top, bottom = min(b["y"] for b in boxes), max(b["y"] + b["height"] for b in boxes)
    clip(page, name, min(b["x"] for b in boxes) - pad, top - pad, max(b["x"] + b["width"] for b in boxes) + pad,
         (min(top + height, bottom) if height else bottom) + pad)


def dialog(page, name):
    page.evaluate("document.activeElement?.blur()")
    quiet(page)
    shot(page, name, element="dialog .dlg")


def desktop(browser):
    page = opened(browser, **WIDE)
    go(page, APP + "/#/parcours", 5000)
    search(page, "mixte", 9000)
    block(page, "parcours-page", ".pc")
    block(page, "parcours-fiche", ".pc-fiche")

    # le reste des réglages, avec une séance prévue dont le calendrier ne donne pas la durée
    page.click(".pc-plus summary")
    sessions = page.locator("[data-seance] option").all_inner_texts()
    page.select_option("[data-seance]", index=next(i for i, text in enumerate(sessions) if "Endurance fondamentale" in text))
    page.wait_for_timeout(300)
    if want("parcours-reglages", "parcours-options"):       # le panneau entier, en deux morceaux qui se suivent
        page.set_viewport_size({"width": 1500, "height": 1330})
        page.wait_for_timeout(400)
        page.evaluate("document.querySelector('.pc-panneau').scrollTo(0, 0)")
        quiet(page)
        whole, more = page.locator(".pc-panneau").bounding_box(), page.locator(".pc-plus").bounding_box()
        left, right = whole["x"], whole["x"] + whole["width"] - 2
        clip(page, "parcours-reglages", left, whole["y"], right, more["y"] - 4)
        clip(page, "parcours-options", left, more["y"] - 4, right, page.locator("[data-tracer]").bounding_box()["y"] + 60)
        page.set_viewport_size(WIDE)
        page.wait_for_timeout(600)

    # une demande que la zone ne permet pas : le message, et ses boutons
    page.select_option("[data-seance]", index=0)
    search(page, "trail", 9000, share=100)
    block(page, "parcours-message", ".pc-bas")
    search(page, "mixte", 9000)

    # « Ne plus passer ici »
    if want("parcours-eviter"):
        page.evaluate("document.querySelector('.pc-fiche').style.visibility = 'hidden'")
        line = page.evaluate("""() => { const p = [...document.querySelectorAll('.pc-map path')].at(-1); const n = p.getTotalLength();
          const m = p.getPointAtLength(n * 0.42).matrixTransform(p.getScreenCTM()); return [m.x, m.y]; }""")
        page.mouse.click(*line)
        page.wait_for_timeout(700)
        page.evaluate("document.querySelector('#toasts')?.replaceChildren()")
        page.screenshot(path=str(OUT / "parcours-eviter.jpg"), type="jpeg", quality=86,
                        clip={"x": line[0] - 230, "y": line[1] - 150, "width": 460, "height": 240})
        print("capture parcours-eviter")
        page.keyboard.press("Escape")
        page.evaluate("document.querySelector('.pc-fiche').style.visibility = ''")

    # garder, prévoir, envoyer
    page.click("[data-garder]")
    page.wait_for_timeout(500)
    page.fill("dialog [name=nom]", "La boucle des Bruyères")
    page.fill("dialog [name=note]", "Ombragée l'été, éviter après la pluie")
    page.click("dialog [type=submit]")
    page.wait_for_timeout(1200)
    page.click("[data-date]")
    page.wait_for_timeout(900)
    day = page.evaluate("() => { const d = new Date(); d.setDate(d.getDate() + 2); return d.toLocaleDateString('sv'); }")
    page.fill("dialog [name=date]", day)
    page.wait_for_timeout(900)
    dialog(page, "parcours-date")
    page.click("dialog [data-non]")
    page.wait_for_timeout(300)
    page.click("[data-montre]")
    page.wait_for_timeout(500)
    dialog(page, "parcours-montre")
    page.click("dialog [data-non]")

    # la zone : ses coins, et un secteur à éviter
    if want("parcours-zone"):
        page.click("[data-zone-edit]")
        page.wait_for_timeout(1500)
        box = page.locator(".pc-map").bounding_box()
        page.click(".pc-map .leaflet-control-zoom-in")      # la zone remplit l'image, sous la barre d'outils
        page.wait_for_timeout(900)
        page.mouse.move(box["x"] + 60, box["y"] + box["height"] * 0.5)
        page.mouse.down()
        page.mouse.move(box["x"] + 60, box["y"] + box["height"] * 0.5 + 105, steps=6)
        page.mouse.up()
        page.wait_for_timeout(900)
        page.click("[data-z=avoid]")
        page.mouse.click(box["x"] + box["width"] * 0.68, box["y"] + box["height"] * 0.4)
        page.wait_for_timeout(900)
        block(page, "parcours-zone", ".pc-scene")
        page.click("[data-z=cancel]")
        page.wait_for_timeout(800)

    # retoucher à la main
    if want("parcours-tracer"):
        page.click("[data-retoucher]")
        page.wait_for_timeout(1500)
        block(page, "parcours-tracer", ".pc-scene")
        page.click("[data-t=quit]")

    if want("parcours-mes"):
        go(page, APP + "/#/parcours/mes", 2500)
        block(page, "parcours-mes", ".pm", pad=14, height=700)
    page.context.close()


def phone(browser):
    if not want("parcours-tel-reglages", "parcours-tel-carte"):
        return
    page = opened(browser, width=390, height=844, scale=2.5, mobile=True)
    go(page, APP + "/#/parcours", 6000)
    quiet(page)
    shot(page, "parcours-tel-carte")
    page.locator(".pc-resume").tap()
    page.wait_for_timeout(700)
    page.evaluate("window.scrollTo(0, 0)")
    quiet(page)
    shot(page, "parcours-tel-reglages")
    page.context.close()


def elsewhere(browser):
    """« Aujourd'hui » et le calendrier, quand un parcours est attaché à la séance."""
    if not want("parcours-calendrier"):
        return
    page = opened(browser, **WIDE)
    day = page.evaluate("() => { const d = new Date(); d.setDate(d.getDate() + 3); return d.toLocaleDateString('sv'); }")
    go(page, APP + f"/#/vue/calendrier?jour={day}", 4500)
    box, last = page.locator(".agenda-day").bounding_box(), page.locator(".agenda-day > :last-child").bounding_box()
    block(page, "parcours-calendrier", ".agenda-day", height=last["y"] + last["height"] - box["y"] + 14)
    page.context.close()


with sync_playwright() as p:
    chromium = p.chromium.launch(args=CHROMIUM, env=FRENCH)
    for scene in (desktop, phone, elsewhere):
        try:
            scene(chromium)
        except Exception as exc:  # une scène ratée se voit à la fin, sans priver les autres de leurs captures
            ERRORS.append(f"{scene.__name__} : {exc}")
    chromium.close()

for error in ERRORS[:12]:
    print("ERREUR", str(error)[:600])
