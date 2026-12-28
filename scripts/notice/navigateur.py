"""Ce que partagent les scripts de captures : Chromium mené au Foulée de démonstration (demo_en_ligne.py), et les
façons de prendre une capture (JPEG, à 1,5 fois la taille de l'écran pour rester net dans le PDF).

Les scripts se lancent avec DOSSIER_DEMO DOSSIER_CAPTURES [nom,nom…] : seulement ces captures-là, si on les nomme.
"""

import json
import os
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

DEMO, OUT = Path(sys.argv[1]), Path(sys.argv[2])
ONLY = set(sys.argv[3].split(",")) if len(sys.argv) > 3 else None
OUT.mkdir(parents=True, exist_ok=True)
info = json.loads((DEMO / "comptes.json").read_text(encoding="utf-8"))
PORT, TOKENS = info["port"], info["jetons"]
APP, SITE = f"http://app.foulee.test:{PORT}", f"http://foulee.test:{PORT}"
ERRORS = []
CHROMIUM = ["--host-resolver-rules=MAP foulee.test 127.0.0.1, MAP *.foulee.test 127.0.0.1", "--no-proxy-server"]
FRENCH = {**os.environ, "LANGUAGE": "fr", "LANG": "fr_FR.UTF-8"}  # les champs de date et d'heure en français
ANDROID = ("Mozilla/5.0 (Linux; Android 15; Pixel 8) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/140.0.0.0 Mobile "
           "Safari/537.36")
TILES = "http://127.0.0.1:8799"
LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def want(*names):
    """Faut-il aller jusqu'à cette page ? Oui si l'une de ces captures est demandée."""
    return not ONLY or any(name in ONLY for name in names)


def tiles(route):
    """Le fond d'OpenStreetMap est remplacé par celui de la carte d'exemple (carte_demo.py), s'il tourne."""
    try:
        path = route.request.url.split("tile.openstreetmap.org", 1)[1]
        route.fulfill(body=LOCAL.open(TILES + path).read(), content_type="image/png")
    except OSError:
        route.abort()


def context(browser, who=None, *, width=1280, height=860, scale=1.5, others=(), mobile=False):
    options = {"viewport": {"width": width, "height": height}, "device_scale_factor": scale, "color_scheme": "dark",
               "locale": "fr-FR", "timezone_id": "Europe/Paris"}
    if mobile:      # avec le nom d'un vrai téléphone : Foulée écrit « sur ce téléphone », et non « sur cet ordinateur »
        options.update(is_mobile=True, has_touch=True, user_agent=ANDROID)
    ctx = browser.new_context(**options)
    # « Revenir en haut de la page » apparaît quand la capture fait défiler : il couvrirait le coin de l'image
    ctx.add_init_script("""const s = new CSSStyleSheet(); s.replaceSync(".to-top { display: none !important; }");
      document.adoptedStyleSheets = [...document.adoptedStyleSheets, s];""")
    ctx.route("https://tile.openstreetmap.org/**", tiles)
    cookies = []
    if who:
        cookies.append({"name": "foulee_compte", "value": TOKENS[who], "domain": "app.foulee.test", "path": "/"})
        if who == "admin":   # un appareil déjà admis dans l'administration : pas de code à taper
            cookies.append({"name": "foulee_admin", "value": info["appareil_admin"], "domain": "app.foulee.test", "path": "/"})
    if others:
        cookies.append({"name": "foulee_autres", "value": ".".join(TOKENS[o] for o in others),
                        "domain": "app.foulee.test", "path": "/"})
    if cookies:
        ctx.add_cookies(cookies)
    return ctx


def page_of(ctx):
    page = ctx.new_page()
    page.on("pageerror", lambda e: ERRORS.append(str(e)))
    return page


def shot(page, name, *, full=False, clip=None, element=None):
    if ONLY and name not in ONLY:
        return
    path = OUT / f"{name}.jpg"
    if element:
        page.locator(element).first.screenshot(path=str(path), type="jpeg", quality=84)
    else:
        page.screenshot(path=str(path), type="jpeg", quality=84, full_page=full, clip=clip)
    print("capture", name)


def crop(page, name, selector, *, width=470, ratio=2.3):
    """Le haut d'un bloc, au format des vignettes de la présentation (« Ton compte, pas à pas »)."""
    if ONLY and name not in ONLY:
        return
    page.evaluate("window.scrollTo(0, 0)")
    box = page.locator(selector).first.bounding_box()
    width = min(width, box["width"])
    page.screenshot(path=str(OUT / f"{name}.jpg"), type="jpeg", quality=88,
                    clip={"x": box["x"] - 8, "y": box["y"] - 6, "width": width + 16, "height": (width + 16) / ratio})
    print("capture", name)


def framed(page, name, selector, pad=14):
    """Un bloc avec un peu d'air autour."""
    if ONLY and name not in ONLY:
        return
    page.evaluate("document.querySelector('#toasts')?.replaceChildren(); window.scrollTo(0, 0)")  # aucun message par-dessus
    box = page.locator(selector).first.bounding_box()
    page.screenshot(path=str(OUT / f"{name}.jpg"), type="jpeg", quality=88, full_page=True,
                    clip={"x": box["x"] - pad, "y": box["y"] - pad, "width": box["width"] + 2 * pad,
                          "height": box["height"] + 2 * pad})
    print("capture", name)


def step(page, name):
    """Une étape de la mise en route, sans la colonne de gauche ni message de passage."""
    framed(page, name, ".welcome.mer", 22)


def go(page, url, wait=2600):
    page.goto(url)
    page.wait_for_timeout(250)
    leave = page.locator("dialog[open] .dlg-ask [value=ok]")
    if leave.count():  # « Quitter sans enregistrer ? » : la capture suivante attend, on quitte
        leave.first.click()
    page.wait_for_timeout(max(0, wait - 250))


def busy_day(page, watched=False):
    """Le dernier jour où Camille a couru ce qui était prévu : la démo n'a pas une séance tous les jours. ``watched`` : celui de
    la séance que sa montre a suivie étape par étape (demo_en_ligne.py, « Variation d'allures ») ; sinon une séance à répétitions,
    qui a quelque chose à montrer (le lundi, la dernière est la sortie longue du dimanche : un seul bloc)."""
    return page.evaluate("""async (watched) => {
      for (let back = 0; back < 21; back += 1) {
        const at = new Date(); at.setDate(at.getDate() - back);
        const iso = at.toLocaleDateString("sv");
        const d = await (await fetch(`/api/jour?day=${iso}`)).json();
        if (d.faites.some((a) => a.prevue && (a.etapes?.source === "montre") === watched)
          && (watched || d.prevues.some((p) => (p.blocs || []).some((b) => b.repetitions > 1)))) return iso;
      }
      return null; }""", watched)


# « Ma séance du jour », dans ses trois moments : la réponse du serveur, celle du dernier jour de séance (la démo n'en a pas
# tous les jours), est arrangée dans la page. Le créneau dépend de l'heure où l'on capture : celui d'un matin, hors du poste.
DAY = """([moment, jour]) => { const real = window.fetch; window.fetch = async (url, options) => {
  const found = String(url).match(/\\/api\\/jour(\\/meteo)?(\\?|$)/);
  if (!found) return real(url, options);
  const d = await (await real(found[1] ? url : `/api/jour?day=${jour}`, options)).json();
  const today = new Date(), later = new Date(today); later.setDate(today.getDate() + 2);
  const next = { date: later.toLocaleDateString("sv"), titre: "Seuil 3 × 10 min", type: "seance", sport: "course", minutes: 64 };
  if (!found[1]) {                                  // la date et le poste, eux, sont ceux d'aujourd'hui
    d.date = today.toLocaleDateString("sv");
    d.poste = (await (await real("/api/jour", options)).json()).poste;
  }
  if (found[1]) {
    const late = [...document.querySelectorAll(".tile--jour .tile-sub")].some((s) => /1[2-9]:00–/.test(s.textContent));
    d.creneau = late ? { debut: "11:00", fin: "12:00", raison: "avant ton poste, sans pluie annoncée, de jour" }
      : { debut: "15:00", fin: "16:00", raison: "après ton poste, sans pluie annoncée, de jour" };
  } else if (moment === "matin") {
    d.faites = []; d.prochaine = null; d.prevues.forEach((p) => { p.statut = "a_venir"; p.seance_id = null; });
    d.conseil = { niveau: "doucement", titre: "Vas-y, sans forcer", texte: "Fais la séance, mais garde de la marge sur les allures et écoute tes sensations." };
  } else if (moment === "repos") {
    d.faites = []; d.prevues = []; d.prochaine = next;
  } else {  // le soir : la course seule, la seconde séance du jour répète les mêmes blocs
    d.faites = d.faites.filter((a) => a.prevue); d.prochaine = next;
    d.conseil.titre = "C'est fait, bravo";
  }
  return new Response(JSON.stringify(d), { status: 200, headers: { "Content-Type": "application/json" } });
}; }"""


def home_on(page, moment, hour=8):
    """L'Accueil, avec « Ma séance du jour » un « matin » de séance, un jour de « repos », ou le « soir »."""
    page.goto("about:blank")                        # la page d'avant répondait peut-être à la place du serveur
    go(page, APP + "/#/vue/objectifs", 2000)
    session = busy_day(page, watched=moment == "soir")
    page.goto("about:blank")
    page.clock.set_fixed_time(datetime.now().replace(hour=hour, minute=5))  # noqa: DTZ005 (l'heure du navigateur)
    go(page, APP + "/#/vue/objectifs", 2500)
    page.evaluate(DAY, [moment, session])
    page.evaluate("location.hash = '#/vue/accueil'")
    page.wait_for_timeout(4500)
