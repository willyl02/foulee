"""Les captures du chapitre « Parcours » de la notice, sur la carte d'exemple (aucun vrai lieu, aucun vrai coureur).

    uv run --no-project --with osmium --with pillow --with numpy --with scipy python scripts/notice/carte_demo.py CARTE &
    FOULEE_PARCOURS=http://127.0.0.1:17779 uv run python scripts/notice/demo_en_ligne.py DOSSIER_DEMO &
    python3 scripts/notice/captures_parcours.py DOSSIER_DEMO CAPTURES [nom,nom…]

Les boucles proposées changent à chaque recherche : si celle de la grande image est mal placée, relance.
"""

import json

from navigateur import APP, CHROMIUM, ERRORS, FRENCH, ONLY, OUT, context, go, page_of, shot
from playwright.sync_api import sync_playwright

WIDE = {"width": 1500, "height": 1000}


def opened(browser, **options):
    return page_of(context(browser, "camille", **options))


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
    found(page)


def found(page):
    """La recherche lancée, attendre qu'elle finisse."""
    page.wait_for_timeout(700)
    page.wait_for_selector("[data-go]:not([disabled])", state="attached", timeout=60_000)
    page.wait_for_timeout(1500)                     # les carreaux de la carte


def session(page, text):
    """La séance prévue dont le nom contient ``text``."""
    names = page.locator("[data-seance] option").all_inner_texts()
    page.select_option("[data-seance]", index=next(i for i, name in enumerate(names) if text in name))
    page.wait_for_timeout(900)


def panel(page, name, first, last, pad=10):
    """Un morceau du panneau de gauche, d'un bloc à l'autre."""
    if not want(name):
        return
    page.evaluate("s => document.querySelector(s).scrollIntoView({ block: 'start' })", first)
    quiet(page)
    whole, a, b = (page.locator(s).first.bounding_box() for s in (".pc-panneau", first, last))
    clip(page, name, whole["x"], max(whole["y"], a["y"] - pad), whole["x"] + whole["width"] - 2, b["y"] + b["height"] + pad)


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


def pull(page):
    """« Retoucher » : le tracé tiré vers une autre route, sans lâcher. On essaie plusieurs endroits, jusqu'à un détour qui se voit."""
    page.click("[data-retoucher]")
    page.wait_for_timeout(1500)
    size = lambda: float(page.locator(".pc-stats b").first.inner_text().split()[0].replace(",", "."))  # noqa: E731
    # le tracé qui suit la main : s'éloigne-t-il de là où elle est par un autre côté, ou en revient-il ?
    opens = lambda: page.evaluate("""() => { const live = [...document.querySelectorAll('.pc-map .leaflet-overlay-pane path[stroke-width="4"]:not([stroke-dasharray])')].pop();
      const [a, b] = live.getAttribute('d').split('M').filter(Boolean).map((s) => s.split('L').map((q) => q.trim().split(/[ ,]+/).map(Number))); if (!b) return 0;
      const at = (list, left) => { for (let i = 1; i < list.length; i += 1) { const [p, q] = [list[i - 1], list[i]]; const d = Math.hypot(q[0] - p[0], q[1] - p[1]); if (d >= left) return [p[0] + (q[0] - p[0]) * left / d, p[1] + (q[1] - p[1]) * left / d]; left -= d; } return list[list.length - 1]; };
      const [u, v] = [at([...a].reverse(), 40), at(b, 40)]; return Math.hypot(u[0] - v[0], u[1] - v[1]); }""")  # noqa: E731
    before = size()
    for part in (0.3, 0.45, 0.6, 0.75, 0.2, 0.52, 0.38, 0.68, 0.82):
        x, y, dx, dy = page.evaluate("""(part) => { const p = document.querySelector('.pc-map path[stroke-width="26"]'); const n = p.getTotalLength(); const m = p.getScreenCTM();
          const at = (k) => p.getPointAtLength(n * k).matrixTransform(m); const [a, b, c] = [at(part - 0.015), at(part), at(part + 0.015)];
          const size = Math.hypot(c.x - a.x, c.y - a.y) || 1; const free = document.elementFromPoint(b.x, b.y)?.closest('.pc-map');
          return [b.x, b.y, free ? (c.y - a.y) / size : 0, free ? -(c.x - a.x) / size : 0]; }""", part)
        if not dx and not dy:                               # sous la fiche ou sous les outils : la main n'y prend rien
            continue
        for reach in (90, -90, 130, -130):
            page.mouse.move(x, y)
            page.mouse.down()
            page.mouse.move(x + dx * reach, y + dy * reach, steps=14)
            page.wait_for_timeout(700)
            if 0.3 <= size() - before <= 2.2 and opens() > 45:
                return
            page.mouse.up()
            page.wait_for_timeout(900)
            if page.locator("[data-defaire]").is_enabled():     # aucun chemin par là : rien n'a changé
                page.click("[data-defaire]")
            page.wait_for_timeout(500)


def desktop(browser):
    page = opened(browser, **WIDE)
    go(page, APP + "/#/parcours", 5000)
    search(page, "mixte", 9000)
    page.evaluate("document.querySelector('.pc-panneau').scrollTo(0, 0)")
    block(page, "parcours-page", ".pc")
    block(page, "parcours-fiche", ".pc-fiche")

    # le panneau, en morceaux qui se suivent ; la séance choisie n'a pas de durée dans le calendrier
    if want("parcours-reglages", "parcours-options", "parcours-envies", "parcours-recettes"):
        page.set_viewport_size({"width": 1500, "height": 1700})
        page.click(".pc-plus summary")
        page.wait_for_timeout(400)                       # la page retient qu'il est déplié : elle le redessinera ouvert
        session(page, "Endurance fondamentale")
        panel(page, "parcours-reglages", ".pc-titre", ".pc-bloc:has([data-terrain])")
        panel(page, "parcours-options", ".pc-plus", "[data-importer]")
        page.select_option("[data-seance]", index=0)
        page.wait_for_timeout(900)
        panel(page, "parcours-envies", ".pc-bloc:has([data-envie])", ".pc-temps")
        page.click("[data-ouvrir=depart]")
        panel(page, "parcours-recettes", ".pc-titre", ".pc-lieu[data-lieu=depart]")
        page.click("[data-ouvrir=depart]")
        page.click(".pc-plus summary")
        page.set_viewport_size(WIDE)
        page.wait_for_timeout(600)

    # pour une séance : ses efforts sur du plat
    if want("parcours-seance"):
        session(page, "Seuil 3")
        page.locator("[data-go]").scroll_into_view_if_needed()
        page.click("[data-go]")
        found(page)
        block(page, "parcours-seance", ".pc-scene")
        page.select_option("[data-seance]", index=0)

    # une demande que la zone ne permet pas : le message, et ses boutons
    if want("parcours-message"):
        for terrain, distance, share in (("route", 30000, 0), ("route", 34000, 0), ("trail", 6000, 100)):
            search(page, terrain, distance, share=share)
            if page.locator(".pc-constat").count():
                break
        block(page, "parcours-message", ".pc-bas")
    search(page, "mixte", 9000)

    # « Celui-là, mais… »
    if want("parcours-mais"):
        page.click("[data-puces]")
        page.wait_for_timeout(300)
        page.click("[data-mais=plat]")
        found(page)
        page.click("[data-puces]")
        block(page, "parcours-mais", ".pc")
        search(page, "mixte", 9000)

    # ce qu'on croise, et « Explorer »
    if want("parcours-lieu"):
        spot = page.locator(".pc-pt.lieu.vue").first
        spot.click()
        page.wait_for_timeout(900)
        box = page.locator(".leaflet-popup").bounding_box()
        quiet(page)
        clip(page, "parcours-lieu", box["x"] - 150, box["y"] - 60, box["x"] + box["width"] + 150, box["y"] + box["height"] + 90)
        page.evaluate("document.querySelector('.leaflet-popup').remove()")
    if want("parcours-explorer"):
        page.click(".pc-croix")                             # la carte seule : ses passages, et rien par-dessus
        page.set_viewport_size({"width": 1500, "height": 800})
        page.wait_for_timeout(900)
        page.click(".pc-calques [data-explorer]")
        page.wait_for_timeout(900)
        page.click(".pc-map .leaflet-control-zoom-in")
        page.wait_for_timeout(1500)
        block(page, "parcours-explorer", ".pc-scene")
        page.click(".pc-calques [data-explorer]")
        page.set_viewport_size(WIDE)
        page.wait_for_timeout(600)
        search(page, "mixte", 9000)

    # « Ne plus passer ici »
    if want("parcours-eviter"):
        page.evaluate("document.querySelector('.pc-fiche').style.visibility = 'hidden'")
        # la ligne invisible et large posée sur le parcours choisi : c'est elle qu'on touche
        line = page.evaluate("""() => { const p = document.querySelector('.pc-map path[stroke-width="16"]'); const n = p.getTotalLength();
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
        page.set_viewport_size({"width": 1500, "height": 840})
        page.wait_for_timeout(900)
        pull(page)
        box, strip = page.locator(".pc-scene").bounding_box(), page.locator(".pc-bas").bounding_box()
        clip(page, "parcours-tracer", box["x"], box["y"], box["x"] + box["width"], strip["y"] + strip["height"])     # la main tient toujours le tracé
        page.mouse.up()
        page.wait_for_timeout(900)
        page.click("[data-t=quit]")
        page.set_viewport_size(WIDE)
        page.wait_for_timeout(600)

    if want("parcours-mes", "parcours-passages", "parcours-allures"):
        go(page, APP + "/#/parcours/mes", 4000)
        block(page, "parcours-mes", ".pm", pad=14, height=700)
        for name, route, button in (("parcours-passages", "Tour des trois", "[data-passages]"), ("parcours-allures", "Le semi", "[data-allures]")):
            if want(name):
                go(page, APP + "/#/parcours/mes", 2500)
                page.locator(".pm-ouvre").filter(has_text=route).click()
                page.wait_for_selector(button, timeout=20_000)
                page.wait_for_timeout(1500)
                page.click(button)
                page.wait_for_timeout(1200)
                dialog(page, name)
    page.context.close()


def phone(browser):
    if not want("parcours-tel-reglages", "parcours-tel-carte"):
        return
    page = opened(browser, width=390, height=844, scale=2.5, mobile=True)
    go(page, APP + "/#/parcours", 6000)
    quiet(page)
    shot(page, "parcours-tel-carte")
    page.locator("button.pc-resume").tap()
    page.wait_for_timeout(700)
    page.evaluate("window.scrollTo(0, 0)")
    quiet(page)
    shot(page, "parcours-tel-reglages")
    page.context.close()


def ready(browser):
    """« Ma séance du jour », en haut de l'Accueil : les parcours préparés la veille. Celle d'aujourd'hui est déjà courue dans la démo :
    la page reçoit donc la journée de demain."""
    if not want("parcours-prets"):
        return
    page = opened(browser, **WIDE)
    go(page, APP + "/#/parcours", 2500)
    tomorrow = page.evaluate("() => { const d = new Date(); d.setDate(d.getDate() + 1); return d.toLocaleDateString('sv'); }")
    day, found = page.evaluate("""async (day) => [await (await fetch('/api/jour')).json(), await (await fetch(`/api/parcours/prets/${day}`)).json()]""", tomorrow)
    small = [{**{k: p["mesures"][k] for k in ("distance_m", "dplus", "chemin")}, "forme": [q[:2] for q in p["points"]]} for p in found["propositions"]]
    blocks = [{"genre": "echauffement", "nom": "Échauffement", "duree_min": 20, "pct_vma": 65},
              {"genre": "corps", "nom": "Seuil", "repetitions": 3, "duree_min": 10, "pct_vma": 85, "recup_min": 2},
              {"genre": "calme", "nom": "Retour au calme", "duree_min": 10, "pct_vma": 60}]
    session = {"id": 1, "date": tomorrow, "type": "seance", "sport": "course", "coach": False, "origine": "garmin", "sur_montre": True,
               "titre": "Seuil 3 × 10 min", "statut": "aujourdhui", "blocs": blocks, "minutes": 64, "prets": {"cle": found["seance"], "parcours": small}}
    day.update(date=tomorrow, faites=[], prevues=[session], prochaine=None)
    page.context.route("**/api/jour", lambda route: route.fulfill(body=json.dumps(day), content_type="application/json"))
    page.click('#nav [data-id="accueil"]')
    page.wait_for_timeout(3500)
    block(page, "parcours-prets", ".sj-plan", pad=2)
    page.context.close()


def elsewhere(browser):
    """« Ta semaine » et le calendrier, quand un parcours est suivi, ou attaché à la séance."""
    if not want("parcours-calendrier", "parcours-semaine"):
        return
    page = opened(browser, **WIDE)
    if want("parcours-semaine"):
        go(page, APP + "/#/vue/accueil", 4000)
        page.locator(".week-days").scroll_into_view_if_needed()
        block(page, "parcours-semaine", ".week-days", pad=4)
    day = page.evaluate("() => { const d = new Date(); d.setDate(d.getDate() + 3); return d.toLocaleDateString('sv'); }")
    go(page, APP + f"/#/vue/calendrier?jour={day}", 4500)
    box, last = page.locator(".agenda-day").bounding_box(), page.locator(".agenda-day > :last-child").bounding_box()
    block(page, "parcours-calendrier", ".agenda-day", height=last["y"] + last["height"] - box["y"] + 14)
    page.context.close()


with sync_playwright() as p:
    chromium = p.chromium.launch(args=CHROMIUM, env=FRENCH)
    for scene in (desktop, phone, ready, elsewhere):
        try:
            scene(chromium)
        except Exception as exc:  # une scène ratée se voit à la fin, sans priver les autres de leurs captures
            ERRORS.append(f"{scene.__name__} : {exc}")
    chromium.close()

for error in ERRORS[:12]:
    print("ERREUR", str(error)[:600])
