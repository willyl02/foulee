"""Les captures de détail de la notice : l'Atelier (course et renfo), les plans, les tuiles une par une, l'éditeur de
vues, les objectifs, les Réglages.

    python3 scripts/notice/captures_notice.py DOSSIER_DEMO DOSSIER_CAPTURES [nom,nom…]

À lancer après captures.py, sur la même démo : ce script garde des séances dans l'Atelier et fait un plan à Camille.
"""

from navigateur import APP, CHROMIUM, ERRORS, FRENCH, OUT, context, go, home_on, page_of, shot, want
from playwright.sync_api import sync_playwright


def quiet(page):
    """Ni message de passage, ni bulle d'aide, ni survol sur la capture."""
    page.evaluate("document.querySelector('#toasts')?.replaceChildren(); document.querySelector('.to-top')?.remove()")


def part(page, name, selector, *, height=None, pad=0):
    """Un bloc, ou seulement son haut (« height », en pixels de la page)."""
    if not want(name):
        return
    quiet(page)
    el = page.locator(selector).first
    if not el.count():
        print("ABSENT", name, selector)
        return
    if not height:
        el.scroll_into_view_if_needed()
        page.wait_for_timeout(250)
        el.screenshot(path=str(OUT / f"{name}.jpg"), type="jpeg", quality=88)
        print("capture", name)
        return
    box = page.evaluate("""(sel) => { const b = document.querySelector(sel).getBoundingClientRect();
      return {x: b.x + scrollX, y: b.y + scrollY, width: b.width, height: b.height}; }""", selector)
    page.screenshot(path=str(OUT / f"{name}.jpg"), type="jpeg", quality=88, full_page=True,
                    clip={"x": box["x"] - pad, "y": box["y"] - pad, "width": box["width"] + 2 * pad,
                          "height": min(box["height"], height) + 2 * pad})
    print("capture", name)


def together(page, name, *selectors, pad=7):
    """Des blocs voisins sur la même image : un bouton et son info-bulle."""
    if not want(name):
        return
    quiet(page)
    boxes = [page.locator(s).first.bounding_box() for s in selectors]
    left, top = min(b["x"] for b in boxes), min(b["y"] for b in boxes)
    right, bottom = max(b["x"] + b["width"] for b in boxes), max(b["y"] + b["height"] for b in boxes)
    page.screenshot(path=str(OUT / f"{name}.jpg"), type="jpeg", quality=88,
                    clip={"x": left - pad, "y": top - pad, "width": right - left + 2 * pad, "height": bottom - top + 2 * pad})
    print("capture", name)


def tile(page, name, kind, *, height=None):
    """Une tuile de la vue affichée, par son type."""
    part(page, name, f".tile--{kind}", height=height)


def atelier_course(page):
    go(page, APP + "/#/atelier", 4000)
    page.click('[data-lib] [data-famille="qualite"]')
    page.click('[data-lib] [data-example="qualite:0:3"]')  # VMA courte 10 × 400 m
    page.wait_for_timeout(1500)                            # le texte de Garmin attend qu'on ait fini de composer
    page.mouse.move(5, 5)
    quiet(page)
    part(page, "atelier-course", ".at", height=1000)
    part(page, "atelier-course-apercu", ".at-preview")
    part(page, "atelier-envoi", ".at-actions", height=400, pad=14)   # le bas d'une carte : un peu d'air autour du texte
    part(page, "atelier-garmin", ".at-garmin")
    page.click('[data-lib] [data-example="qualite:3:0"]')  # Seuil 3 × 10 min : trois blocs, un de chaque couleur
    page.wait_for_timeout(700)
    page.mouse.move(5, 5)
    part(page, "atelier-course-bloc", ".co-bforms", height=900, pad=10)
    page.click('[data-outil="gammes"]')
    page.click('[data-outil="ld"]')
    page.click('[data-noms="technique"]')
    page.wait_for_timeout(1500)                            # l'éclat du nom qui vient de changer est passé
    page.mouse.move(5, 5)
    part(page, "atelier-boite", "[data-boite]", height=600, pad=14)
    part(page, "atelier-nom", ".sn", height=300, pad=9)
    page.hover('[data-outil="ppg"]')
    page.wait_for_timeout(700)                             # l'info-bulle s'ouvre quand la souris s'arrête
    together(page, "atelier-bulle", ".so-rang:last-child", ".bulle", pad=9)
    page.mouse.move(5, 5)


def atelier_renfo(page):
    go(page, APP + "/#/atelier?onglet=renfo", 4500)
    page.click('[data-lib] [data-template="0"]')
    page.wait_for_timeout(2500)
    page.mouse.move(5, 5)
    quiet(page)
    part(page, "atelier-renfo", ".at", height=1010)
    part(page, "atelier-renfo-exercices", "[data-list]")
    part(page, "atelier-renfo-carte", ".at-side .coach-card")
    part(page, "atelier-renfo-proposer", ".at-prop")
    part(page, "atelier-renfo-toutes-faites", ".at-lib .at-box:has([data-template])")
    for view, name in (("semaine", "atelier-renfo-semaine"), ("recup", "atelier-renfo-recuperation")):
        page.click(f'[data-view="{view}"]')
        page.wait_for_timeout(700)
        part(page, name, ".at-side .coach-card")
    page.click('[data-view="seance"]')
    # le nom d'un exercice, au fil de la frappe
    field = page.locator('[data-row="1"] [data-r="nom"]')
    field.fill("fente")
    field.press("End")
    page.wait_for_timeout(1200)
    if want("atelier-renfo-frappe"):
        quiet(page)
        box = page.locator('[data-row="1"]').bounding_box()
        page.screenshot(path=str(OUT / "atelier-renfo-frappe.jpg"), type="jpeg", quality=88,
                        clip={"x": box["x"], "y": box["y"], "width": box["width"], "height": 390})
        print("capture atelier-renfo-frappe")
    field.press("Escape")
    go(page, APP + "/#/vue/accueil", 1200)
    go(page, APP + "/#/atelier?onglet=renfo", 4000)
    # le catalogue, ouvert sur un muscle : deux favoris d'abord
    page.click('.at-bm [data-muscle="fessiers"]')
    page.wait_for_timeout(1500)
    for _ in range(2):
        page.locator(".xp-list [data-fav]:not(.on)").nth(2).click()
        page.wait_for_timeout(900)
    page.mouse.move(5, 5)
    part(page, "atelier-renfo-catalogue", "[data-xp]", height=760)
    page.click("[data-xclose]")
    # remplacer un exercice
    page.click('[data-swap="1"]')
    page.wait_for_timeout(1800)
    shot(page, "atelier-renfo-remplacer", element="dialog .dlg")
    page.click("dialog [data-cancel]")
    # mon matériel et mes limites
    page.click("[data-gear-edit]")
    page.wait_for_timeout(500)
    page.click('dialog [data-gmode="mine"]')
    for gear in ("halteres", "elastique", "banc"):
        page.check(f'dialog [data-g="{gear}"]')
    page.wait_for_timeout(300)
    shot(page, "atelier-renfo-materiel", element="dialog .dlg")
    page.click("dialog [data-cancel]")
    # l'animation d'un exercice
    page.locator('[data-row="1"] .anim-btn').first.hover()
    page.wait_for_timeout(1800)
    if want("atelier-renfo-animation"):
        quiet(page)
        box = page.locator('[data-row="1"]').bounding_box()
        page.screenshot(path=str(OUT / "atelier-renfo-animation.jpg"), type="jpeg", quality=88,
                        clip={"x": max(0, box["x"] - 10), "y": max(0, box["y"] - 260), "width": 700, "height": 560})
        print("capture atelier-renfo-animation")
    page.mouse.move(5, 5)
    # la fiche à imprimer : la vraie page, en papier
    if want("atelier-renfo-fiche"):
        page.evaluate("window.print = () => {}")
        page.click("[data-print]")
        page.wait_for_timeout(1500)
        page.emulate_media(media="print")
        page.set_viewport_size({"width": 794, "height": 1123})
        page.wait_for_timeout(800)
        page.screenshot(path=str(OUT / "atelier-renfo-fiche.jpg"), type="jpeg", quality=88)
        print("capture atelier-renfo-fiche")
        page.emulate_media(media="screen")
        page.set_viewport_size({"width": 1500, "height": 1000})
        page.wait_for_timeout(600)
    # deux blocs qui s'enchaînent
    if want("atelier-renfo-blocs"):
        page.click("[data-lib] [data-new]")
        page.wait_for_timeout(700)
        for rounds, names in ((4, ("squat", "planche")), (3, ("pont fessier", "bird dog"))):
            page.click("[data-bloc-new]")
            page.wait_for_timeout(800)
            for name in names:
                page.fill("[data-xq]", name)
                page.wait_for_timeout(500)
                page.locator("[data-xlist] .xp-add").first.click()
                page.wait_for_timeout(400)
            page.locator("[data-bloc] [data-b=tours]").last.fill(str(rounds))
        page.click("[data-xclose]")
        page.wait_for_timeout(1500)
        part(page, "atelier-renfo-blocs", "[data-list]")


def plans(page):
    go(page, APP + "/#/plans?nouveau=1", 5000)
    part(page, "plan-objectif", ".pl-form")
    for tab in ("courses", "semaine", "volume", "seances", "renfo"):
        page.click(f'.pl-tab[data-tab="{tab}"]')
        page.wait_for_timeout(500)
        if tab == "courses":
            box = page.locator("[data-race-toggle]").first
            if box.count():
                box.check()
                page.wait_for_timeout(2000)
        if tab == "renfo":
            page.check('[name="renfo_inclus"]')
            page.wait_for_timeout(1200)
        part(page, f"plan-{tab}", ".pl-form")
    page.click("[data-fold]")
    page.wait_for_timeout(600)
    page.click("[data-save]")
    page.wait_for_timeout(3000)
    part(page, "plan-graphique", ".pl-out .coach-card")
    page.locator(".pl-phase").nth(1).click()
    page.wait_for_timeout(700)
    part(page, "plan-bloc", ".pl-block")
    if want("plan-semaines"):
        quiet(page)
        page.evaluate("document.querySelectorAll('.pl-out .coach-card')[1].setAttribute('data-shot', '1')")
        part(page, "plan-semaines", '[data-shot="1"]', height=760)


# Un compte qui a relié son calendrier, le temps d'une capture
RELINKED = """(() => { const real = window.fetch; window.fetch = async (url, options) => {
  const res = await real(url, options);
  if (!String(url).includes("/api/bootstrap")) return res;
  const d = await res.json();
  d.calendrier = { ...d.calendrier, a_lien: true };
  return new Response(JSON.stringify(d), { status: 200, headers: { "Content-Type": "application/json" } });
}; })()"""


def views(page):
    go(page, APP + "/#/vue/accueil", 4500)
    for name, kind in (("tuile-profil", "profil"), ("tuile-forme", "forme"), ("tuile-objectif", "objectif"),
                       ("tuile-semaine", "semaine"), ("tuile-allures", "allures"), ("tuile-journee", "journee"),
                       ("tuile-records", "records")):
        tile(page, name, kind)
    if want("tuile-vameval"):
        page.click('.tile--allures [data-tab="vameval"]')
        page.fill("[data-test]", "14:20")
        page.click("[data-read]")
        page.wait_for_timeout(1500)
        tile(page, "tuile-vameval", "allures")
    if want("connexion-pastille"):
        page.evaluate("scrollTo(0, 0)")
        page.click(".head .conn-pill >> nth=0")
        page.wait_for_timeout(500)
        page.screenshot(path=str(OUT / "connexion-pastille.jpg"), type="jpeg", quality=88,
                        clip={"x": 760, "y": 0, "width": 740, "height": 230})
        print("capture connexion-pastille")
        page.keyboard.press("Escape")

    if want("tuile-jour", "tuile-jour-repos", "tuile-jour-apres"):
        ctx = context(page.context.browser, "camille", width=1500, height=1000)  # à part : l'heure y est arrêtée, et les cartes attendent la leur
        day = page_of(ctx)
        for name, moment, hour in (("tuile-jour", "matin", 8), ("tuile-jour-repos", "repos", 8), ("tuile-jour-apres", "soir", 19)):
            home_on(day, moment, hour)
            tile(day, name, "jour")
        ctx.close()

    go(page, APP + "/#/vue/entrainement", 4500)
    tile(page, "tuile-charge", "charge")
    tile(page, "tuile-zones", "zones")
    tile(page, "tuile-activites", "activites")

    go(page, APP + "/#/vue/calendrier", 4500)
    tile(page, "tuile-a-venir", "a_venir")
    tile(page, "calendrier-mois", "agenda")
    if want("calendrier-annee"):
        page.click('[data-view="annee"]')
        page.wait_for_timeout(2500)
        part(page, "calendrier-annee", ".tile--agenda", height=760)
        page.click('[data-view="mois"]')
        page.wait_for_timeout(1500)

    go(page, APP + "/#/vue/renfo", 5000)
    for name, kind in (("tuile-renfo", "renfo"), ("tuile-renfo-equilibre", "renfo_equilibre"),
                       ("tuile-renfo-conseils", "renfo_conseils"), ("tuile-renfo-exercices", "renfo_exercices")):
        tile(page, name, kind)

    go(page, APP + "/#/vue/recup-postes", 4500)
    for name, kind in (("tuile-postes", "postes"), ("tuile-nuage", "nuage"), ("tuile-calendrier", "calendrier")):
        tile(page, name, kind)

    go(page, APP + "/#/vue/objectifs", 4500)
    tile(page, "tuile-objectifs", "objectifs")
    tile(page, "tuile-fractions", "fractions")
    if want("objectif-fiche"):
        page.click('[data-act="add"], [data-act="add-secondary"], .tile--objectifs [data-act^="add"]')
        page.wait_for_timeout(600)
        page.fill("dialog [name=nom]", "10 km de Reims")
        page.fill("dialog [name=date]", "2027-02-14")
        page.fill("dialog [name=temps]", "42:30")
        page.wait_for_timeout(300)
        shot(page, "objectif-fiche", element="dialog .dlg")
        page.click("dialog [value=cancel]")

    go(page, APP + "/#/vue/withings", 4500)
    tile(page, "tuile-withings", "withings")


def session(page):
    go(page, APP + "/#/vue/seance", 4500)
    pick = """(re) => { const o = [...document.querySelectorAll('#picker option')].find((x) => new RegExp(re).test(x.textContent));
      return o ? o.value : null; }"""
    value = page.evaluate(pick, "Variation")        # celle que la montre a suivie étape par étape, avec ses allures visées
    if value and want("seance-resume"):
        page.select_option("#picker select", value)
        page.wait_for_timeout(5000)
        tile(page, "seance-resume", "seance_resume")
    value = page.evaluate(pick, "Seuil|VMA|Fraction")
    if value:
        page.select_option("#picker select", value)
        page.wait_for_timeout(5000)
    for name, kind in (("seance-effet", "seance_effet"), ("seance-zones", "seance_zones"),
                       ("seance-carte", "seance_carte"), ("seance-courbes", "seance_courbes"),
                       ("seance-mesures", "seance_mesures"), ("seance-tours", "seance_tours")):
        tile(page, name, kind)
    value = page.evaluate(pick, "Renfo jambes")
    if value:
        page.select_option("#picker select", value)
        page.wait_for_timeout(5000)
    tile(page, "seance-renfo", "seance_renfo")
    tile(page, "seance-renfo-mesures", "seance_renfo_mesures")


def compose(page):
    if not want("vue-outils", "ajouter-tuile", "regler-tuile", "choisir-metrique"):
        return
    go(page, APP + "/#/vue/entrainement", 4000)
    page.click("[data-edit]")
    page.wait_for_timeout(2500)
    quiet(page)
    page.screenshot(path=str(OUT / "vue-outils.jpg"), type="jpeg", quality=88, clip={"x": 245, "y": 0, "width": 1255, "height": 560})
    print("capture vue-outils")
    page.click(".view-bar [data-add]")
    page.wait_for_timeout(600)
    shot(page, "ajouter-tuile", element="dialog .dlg")
    page.click('dialog [data-type="serie"]')
    page.wait_for_timeout(700)
    shot(page, "regler-tuile", element="dialog .dlg")
    page.click("dialog [data-metric]")
    page.wait_for_timeout(1800)
    shot(page, "choisir-metrique", element="dialog:last-of-type .dlg")
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    page.click("[data-edit]")


def settings(page):
    for section, name, height in (("coureur", "reglages-coureur", None), ("zones-fc", "reglages-zones-fc", None),
                                  ("zones", "reglages-zones-allure", None), ("renfo", "reglages-renfo", 1500),
                                  ("synchro", "reglages-synchro", None), ("apparence", "reglages-apparence", 900),
                                  ("sauvegarde", "reglages-sauvegarde", None), ("withings", "reglages-withings", 760),
                                  ("horaires", "reglages-horaires-detail", 1100)):
        if not want(name):
            continue
        go(page, APP + "/#/vue/accueil", 300)
        if section == "synchro":     # le rythme ne se règle qu'avec une source à relire : Camille n'a que sa montre
            page = page_of(page.context)
            page.add_init_script(RELINKED)
        go(page, APP + f"/#/reglages?section={section}", 3000)
        part(page, name, f'[data-section="{section}"]', height=height or 2000, pad=10)
    for button, name in (("[data-my-data]", "telecharger-mes-donnees"), ("[data-delete-account]", "supprimer-mon-compte")):
        if want(name):
            go(page, APP + "/#/reglages?section=en-ligne", 3000)
            page.locator(button).first.click()
            page.wait_for_timeout(1800)
            shot(page, name, element="dialog .dlg")
            page.keyboard.press("Escape")
            page.wait_for_timeout(400)
    if want("delier-montre"):                         # la question, la case « Effacer aussi » cochée
        go(page, APP + "/#/reglages?section=montre", 3000)
        page.click("[data-unlink]")
        page.check("dialog [data-erase]")
        page.wait_for_timeout(500)
        shot(page, "delier-montre", element="dialog .dlg")
        page.keyboard.press("Escape")
        page.wait_for_timeout(400)


def coach(browser):
    if not want("coach-par-groupe", "coach-proposer-renfo", "coach-seance", "coach-carte"):
        return
    ctx = context(browser, "alex", width=1500, height=1000)
    page = page_of(ctx)
    go(page, APP + "/#/coach", 4500)
    part(page, "coach-carte", ".co-student")
    go(page, APP + "/#/coach/proposer?type=renfo", 5000)
    part(page, "coach-proposer-renfo", ".at", height=1000)
    go(page, APP + "/#/coach", 3000)
    page.locator(".co-student", has_text="Camille").first.locator('a[href^="#/coach/eleve/"]').first.click()   # la page met d'abord qui en a besoin
    page.wait_for_timeout(3500)
    link = page.locator('a[href*="/seance/"]', has_text="Variation").first    # celle qui a ses fractions et ses allures visées
    if link.count():                                    # par son adresse : plus ancienne, elle est dans une liste repliée
        go(page, f"{APP}/{link.get_attribute('href')}", 4000)
        shot(page, "coach-seance")
    ctx.close()


with sync_playwright() as p:
    browser = p.chromium.launch(args=CHROMIUM, env=FRENCH)
    ctx = context(browser, "camille", width=1500, height=1000)
    page = page_of(ctx)
    page.on("dialog", lambda d: d.accept())
    go(page, APP + "/#/coach/messages", 3000)
    for scene in (atelier_course, atelier_renfo, plans, views, session, compose, settings):
        try:
            scene(page)
        except Exception as exc:  # une scène ratée se voit à la fin, sans priver les autres de leurs captures
            ERRORS.append(f"{scene.__name__} : {exc}")
            page.close()
            page = page_of(ctx)
    go(page, APP + "/#/coach/zones", 3000)
    if want("mes-zones"):
        shot(page, "mes-zones")
    ctx.close()
    coach(browser)
    browser.close()

for error in ERRORS[:12]:
    print("ERREUR", str(error)[:600])
