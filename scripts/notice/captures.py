"""Les captures de la notice, prises sur le Foulée en ligne de démonstration (demo_en_ligne.py).

    python3 scripts/notice/captures.py DOSSIER_DEMO DOSSIER_CAPTURES

Chromium (Playwright) avec app.foulee.test, relais.foulee.test et foulee.test menés au serveur de démo ; chaque
capture est un JPEG (qualité 84), à 1,5 fois la taille de l'écran pour rester net dans le PDF.
"""

import json
from datetime import date, timedelta

from navigateur import APP, CHROMIUM, DEMO, ERRORS, FRENCH, ONLY, OUT, SITE, TOKENS, busy_day, context, crop, framed, go, home_on, info, page_of, shot, step
from playwright.sync_api import sync_playwright

with sync_playwright() as p:
    browser = p.chromium.launch(args=CHROMIUM, env=FRENCH)
    # Le site et les pages d'accès
    ctx = context(browser)
    page = page_of(ctx)
    go(page, SITE + "/")
    shot(page, "site-accueil", full=False)
    go(page, APP + "/connexion", 800)
    shot(page, "connexion", clip={"x": 300, "y": 0, "width": 680, "height": 640})
    # l'inscription : le formulaire rempli, puis le code reçu par e-mail
    go(page, APP + f"/inscription?code={info.get('code', 'ABCD-EFGH')}", 800)
    for field, value in (("nom", "Inès Martin"), ("email", "ines.martin@exemple.fr"), ("identifiant", "ines.martin"),
                         ("mot_de_passe", "un-mot-de-passe-de-demo"), ("mot_de_passe2", "un-mot-de-passe-de-demo")):
        page.fill(f'input[name="{field}"]', value)
    page.check('input[name="conditions"]')
    shot(page, "inscription", full=True)
    crop(page, "pas-compte", "label:has([name=nom])")
    shot(page, "inscription-carte", element="main > .card")   # la notice : la carte seule, plus lisible
    if "code" in info:
        page.click("form button.primary")
        page.wait_for_timeout(1200)
        page.fill('input[name="code_email"]', "482 913")
        shot(page, "inscription-code", full=True)
        crop(page, "pas-email", "main > .card")
        shot(page, "inscription-code-carte", element="main > .card")
    ctx.close()

    # La mise en route d'un compte neuf (Sam)
    ctx = context(browser, "sam")
    page = page_of(ctx)
    go(page, APP + "/#/reglages?section=calendrier", 3000)   # un calendrier pas encore relié
    shot(page, "reglages-calendrier")
    go(page, APP + "/#/mise-en-route", 3000)

    def following(wait=2000):
        page.click(".mer-foot [data-next]")
        page.wait_for_timeout(wait)

    step(page, "mer-bienvenue")
    following()
    page.click(".mer-coach >> nth=0")
    page.wait_for_timeout(400)
    step(page, "mer-coach")
    crop(page, "pas-coach", ".mer-body")
    following()                                     # la demande part chez Alex : son accueil et le sien la montrent
    page.click('[data-brand="garmin"]')
    page.wait_for_timeout(1500)
    step(page, "mer-montre")
    crop(page, "pas-montre", ".marques")            # le logo à toucher, et ce qui vient dessous
    page.click("[data-skip]")
    page.wait_for_timeout(1500)
    page.click("[data-vma-help] summary")
    page.fill("[data-vma-time]", "48:30")
    page.click("[data-vma-go]")
    page.wait_for_timeout(900)
    page.select_option('[data-f="sexe"]', "H")
    step(page, "mer-coureur")
    crop(page, "pas-coureur", ".mer-body .form-grid")
    following()
    page.click('[data-uses="1"]')
    page.wait_for_timeout(1200)
    step(page, "mer-calendrier")
    page.click("[data-skip]")
    page.wait_for_timeout(1500)
    page.click('[data-has="1"]')
    page.fill('[data-f="nom"]', "10 km de la ville")
    page.fill('[data-f="date"]', (date.today() + timedelta(days=74)).isoformat())  # noqa: DTZ011 (le jour local)
    page.fill('[data-f="distance_km"]', "10")
    step(page, "mer-objectif")
    following()
    step(page, "mer-fin")
    following(4000)
    shot(page, "accueil-a-completer", clip={"x": 200, "y": 0, "width": 1080, "height": 460})
    for name in ("historique", "horaires"):         # les étapes facultatives, ouvertes depuis « À compléter »
        go(page, APP + f"/#/mise-en-route?seule={name}", 2500)
        step(page, f"mer-{name}")
    ctx.close()

    # Camille : les vues, la séance, l'Atelier, son coach, les Réglages
    ctx = context(browser, "camille", others=("hugo",))
    page = page_of(ctx)
    go(page, APP + "/#/coach/messages", 3000)  # les messages lus : pas de pastille rouge sur les captures
    morning = context(browser, "camille", others=("hugo",))  # à part : l'heure y est celle d'un matin
    home = page_of(morning)
    home_on(home, "matin")
    shot(home, "accueil")
    shot(home, "accueil-complet", full=True)
    home.click("[data-who-toggle]:visible")
    home.wait_for_timeout(400)
    shot(home, "comptes", clip={"x": 820, "y": 0, "width": 460, "height": 360})
    home.keyboard.press("Escape")
    home.click("[data-edit]")
    home.wait_for_timeout(2500)
    shot(home, "modifier-la-vue")
    morning.close()
    go(page, APP + "/#/vue/accueil", 3000)
    views = page.eval_on_selector_all("#nav button.nav-item[data-id]", "els => els.map(e => e.dataset.id)")
    for view_id in views:
        if view_id == "accueil":
            continue
        page.click(f'#nav button.nav-item[data-id="{view_id}"]')
        page.wait_for_timeout(3500)
        shot(page, f"vue-{view_id}")
        if view_id == "seance":  # une vraie course, avec la carte et les courbes : dans la démo, les fractions seules les gardent
            value = page.evaluate("""() => { const o = [...document.querySelectorAll('select option')]
              .find((x) => /Seuil|Fractionné|Allure/.test(x.textContent)); return o ? o.value : null; }""")
            if value:
                page.select_option(f"select:has(option[value='{value}'])", value)
                page.wait_for_timeout(3500)
            shot(page, "vue-seance-course")
            shot(page, "vue-seance-course-complet", full=True)
            value = page.evaluate("""() => { const o = [...document.querySelectorAll('select option')]
              .find((x) => /Variation/.test(x.textContent)) || [...document.querySelectorAll('select option')]
              .find((x) => /×/.test(x.textContent)); return o ? o.value : null; }""")   # celle qui a ses allures visées
            if value:
                page.select_option(f"select:has(option[value='{value}'])", value)
                page.wait_for_timeout(3500)
            card = page.evaluate_handle("""() => { const h = [...document.querySelectorAll('h2, h3, .tile-title, header *')]
              .find((x) => /fraction par fraction/i.test(x.textContent));
              return h ? h.closest('.tile, section, article, .card') : null; }""")
            if card and card.as_element() and (not ONLY or "seance-fractions" in ONLY):
                card.as_element().scroll_into_view_if_needed()
                page.wait_for_timeout(800)
                card.as_element().screenshot(path=str(OUT / "seance-fractions.jpg"), type="jpeg", quality=88)
                print("capture seance-fractions")
    page.mouse.move(640, 4)                         # plus rien de survolé dans le menu
    go(page, APP + "/#/coach", 4000)
    shot(page, "mon-coach")
    cal = page.locator("#co-vu .co-cal").first
    if cal.count() and (not ONLY or "calendrier-coach" in ONLY):
        page.click("[data-coach-view]")
        page.wait_for_timeout(600)
        cal.screenshot(path=str(OUT / "calendrier-coach.jpg"), type="jpeg", quality=88)
        print("capture calendrier-coach")
    for route, name in (("#/coach/messages", "mon-coach-messages"), ("#/coach/partage", "mon-coach-partage")):
        go(page, APP + "/" + route, 3000)
        shot(page, name)
    for route, name, wait in (("#/atelier", "atelier", 3500), ("#/aide", "aide", 2000),
                              ("#/reglages?section=en-ligne", "reglages-connexions", 3000),
                              ("#/reglages?section=profil", "reglages-moi", 3000),
                              ("#/reglages?section=horaires", "reglages-horaires", 3000),
                              ("#/reglages?section=coach", "reglages-coach", 3000),
                              ("#/reglages?section=sites", "reglages-sites", 3000),
                              ("#/reglages?section=partenaire", "reglages-partenaire", 3000),
                              ("#/reglages?section=club", "reglages-club", 3000),
                              ("#/reglages?section=claude-en-ligne", "reglages-claude", 3000),
                              ("#/reglages?section=installer", "reglages-installer", 3000)):
        go(page, APP + "/" + route, wait)
        shot(page, name)
    go(page, APP + "/#/retours", 2500)
    shot(page, "retours", full=True)
    if not ONLY or "recap-dimanche" in ONLY:        # l'e-mail du dimanche, tel qu'une boîte mail le montre
        go(page, APP + "/#/reglages?section=notifications", 2500)
        page.click("[data-recap-test]")
        page.wait_for_timeout(1500)
        mail = ctx.new_page()
        mail.set_viewport_size({"width": 560, "height": 700})
        mail.set_content((DEMO / "dernier-courriel.html").read_text(encoding="utf-8"))
        shot(mail, "recap-dimanche", element="body > div")
        mail.close()
    ctx.close()

    # Alex, la coach : « Mes élèves »
    ctx = context(browser, "alex")
    page = page_of(ctx)
    page.on("dialog", lambda d: d.accept())
    go(page, APP + "/#/coach", 4500)
    shot(page, "coach-demande", element="[data-requests]")
    page.click("[data-refuse]")                    # la capture suffit : le groupe reste celui de la démo
    page.click("dialog[open] [value=ok]")
    page.wait_for_timeout(2500)
    page.evaluate("document.querySelector('#toasts')?.replaceChildren()")
    shot(page, "mes-eleves")
    shot(page, "mes-eleves-complet", full=True)
    go(page, APP + "/#/coach/messages", 3000)
    shot(page, "mes-eleves-messages")
    # Deux élèves en prépa spécifique : la section en haut de la page
    go(page, APP + "/#/coach", 3500)
    while page.locator('[data-prep][aria-pressed="true"]').count() < 2:
        page.click('[data-prep][aria-pressed="false"]')
        page.wait_for_timeout(1500)
    page.mouse.move(5, 5)
    page.wait_for_timeout(400)
    framed(page, "coach-prepa", ".co-prep")
    # Pour le guide du coach : inviter, la fiche d'un élève, proposer une séance (une ou une par groupe), les réglages
    go(page, APP + "/#/coach", 3500)
    page.click("[data-invite-top]")
    page.wait_for_timeout(600)
    shot(page, "coach-inviter", element="[data-invite-card]")
    fiche = page.locator('a[href^="#/coach/eleve/"]').first
    if fiche.count():
        fiche.click()
        page.wait_for_timeout(3500)
        shot(page, "coach-fiche")
    for route, name, wait in (("#/coach/proposer", "coach-proposer", 3500), ("#/coach/reglages", "coach-reglages", 3500)):
        go(page, APP + "/" + route, wait)
        if name == "coach-proposer":                # sans élève choisi, « Les allures de chacun » reste vide
            page.click("[data-all]")
            page.wait_for_timeout(800)
        shot(page, name)
    ctx.close()

    # Pour le guide de l'élève : relier une séance faite à la main, dans le calendrier
    ctx = context(browser, "camille")
    page = page_of(ctx)
    go(page, APP + "/#/vue/calendrier", 3000)
    go(page, APP + f"/#/vue/calendrier?jour={busy_day(page)}", 3000)
    link = page.locator(".agenda-day [data-link]").first
    if link.count():
        link.click()
        page.wait_for_timeout(1200)
        shot(page, "calendrier-relier", element=".agenda-day")
    ctx.close()

    # L'Accueil en grand, en sombre et en clair (la présentation)
    for scheme, name in (("dark", "accueil-hd"), ("light", "accueil-clair")):
        ctx = context(browser, "camille", scale=2)
        if scheme == "light":
            ctx.close()
            ctx = browser.new_context(viewport={"width": 1280, "height": 860}, device_scale_factor=2, color_scheme="light",
                                      locale="fr-FR", timezone_id="Europe/Paris")
            ctx.add_cookies([{"name": "foulee_compte", "value": TOKENS["camille"], "domain": "app.foulee.test", "path": "/"}])
        page = page_of(ctx)
        go(page, APP + "/#/coach/messages", 2500)
        home_on(page, "matin")
        shot(page, name)
        ctx.close()

    # L'organigramme du coach, sur un groupe simulé (seize coureurs fictifs, quatre groupes de VMA) : la démo n'a que
    # trois élèves. Seule la réponse « niveaux » du relais est remplacée ; le reste de la page est le vrai.
    levels = [{"id": 1, "nom": "Groupe 1", "vma_min": 16, "couleur": "rouge"},
              {"id": 2, "nom": "Groupe 2", "vma_min": 14, "vma_max": 16, "couleur": "bleu"},
              {"id": 3, "nom": "Groupe 3", "vma_min": 12, "vma_max": 14, "couleur": "vert"},
              {"id": 4, "nom": "Débutants", "vma_max": 12, "couleur": "jaune"}]
    runners = [("Zoé David", 17.9, "partagee"), ("Nathan Durand", 17.8, "partagee"), ("Chloé Dubois", 16.9, "partagee"),
               ("Louis Moreau", 16.6, "test"), ("Tom Simon", 15.4, "partagee"), ("Lina Morel", 14.6, "test"),
               ("Léa Richard", 13.7, "partagee"), ("Lucas Thomas", 13.7, "partagee"), ("Sarah Michel", 12.7, "partagee"),
               ("Paul Martin", 12.4, "test"), ("Manon Laurent", 12.3, "partagee"), ("Théo Lefebvre", 11.9, "test"),
               ("Emma Petit", 11.7, "partagee"), ("Inès Leroy", 11.3, "partagee"), ("Julie Bernard", 11.3, "partagee"),
               ("Hugo Robert", 11.0, "test")]

    def level_for(vma):
        return next(g for g in levels if (g.get("vma_min") is None or vma >= g["vma_min"])
                    and (g.get("vma_max") is None or vma < g["vma_max"]))

    fake = {"niveaux": levels, "couleurs": [], "eleves": [
        {"id": 900 + i, "nom": n, "actif": True, "vma_kmh": v, "vma_source": src, "niveau": level_for(v),
         "niveau_force": n == "Chloé Dubois"} for i, (n, v, src) in enumerate(runners)]}
    ctx = context(browser, "alex", width=1500, height=1000, scale=2)
    page = page_of(ctx)
    page.route("**/api/coach/r/niveaux*", lambda r: r.fulfill(status=200, content_type="application/json",
                                                              body=json.dumps(fake)))
    go(page, APP + "/#/coach/organigramme", 3500)
    shot(page, "coach-organigramme-regle", element=".oc-ruler-card")
    shot(page, "coach-organigramme-arbre", element=".oc-tree")
    ctx.close()

    # Sur un téléphone
    ctx = context(browser, "camille", width=390, height=844, scale=2.5, mobile=True)
    page = page_of(ctx)
    home_on(page, "matin")
    shot(page, "telephone-accueil")
    page.locator("#tabbar button").last.tap()       # « Menu » : toutes les rubriques, par-dessus la page
    page.wait_for_timeout(700)
    shot(page, "telephone-menu")
    ctx.close()
    browser.close()

    # « M'avertir » n'existe que sur un site sûr (https). La démonstration ne l'est pas : ce navigateur-là fait comme si
    browser = p.chromium.launch(args=[*CHROMIUM, f"--unsafely-treat-insecure-origin-as-secure={APP}"], env=FRENCH, channel="chromium")
    for name, size in (("reglages-notifications", {}), ("telephone-notifications", {"width": 390, "height": 844, "scale": 2.5, "mobile": True})):
        if ONLY and name not in ONLY:
            continue
        ctx = context(browser, "camille", **size)
        ctx.grant_permissions(["notifications"], origin=APP)
        page = page_of(ctx)
        go(page, APP + "/#/reglages?section=notifications", 3500)
        shot(page, name)
        ctx.close()
    browser.close()

print("ERREURS:", ERRORS[:10])
