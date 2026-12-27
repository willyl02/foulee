"""La notice de Foulée en ligne : ses renvois mènent quelque part, ses tableaux tirés du code se font toujours, et un réglage
ajouté, retiré ou changé dans Foulée l'est aussi dans ses tableaux de réglages."""

import dataclasses
import importlib.util
import inspect
import re
from pathlib import Path

from foulee import db, enligne, objectifs, partenaire, renfo
from foulee.parcours import (
    allure,
    calage,
    demande,
    explorer,
    fraicheur,
    generateur,
    geo,
    importer,
    jugement,
    mes_parcours,
    moteur,
    page,
    passages,
    prets,
    recettes,
    variantes,
    zones,
)

ROOT = Path(__file__).resolve().parents[1]
CHAPTERS = sorted((ROOT / "docs/notice/chapitres").glob("*.html"))
TEXT = {p.name: p.read_text(encoding="utf-8") for p in [ROOT / "docs/notice/notice.html", *CHAPTERS]}


def references():
    spec = importlib.util.spec_from_file_location("references_notice", ROOT / "scripts/notice/references.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_link_of_the_notice_has_a_target():
    ids = [i for text in TEXT.values() for i in re.findall(r'\bid="([^"]+)"', text)]
    assert len(ids) == len(set(ids)), "deux titres portent le même identifiant"
    lost = [(name, link) for name, text in TEXT.items() for link in re.findall(r'href="#([^"]+)"', text) if link not in ids]
    assert not lost
    # « (« Clé Garmin », p. 105) » : un renvoi prend le titre qu'il vise ; ailleurs que sur un titre, il resterait vide
    titled = {i for text in TEXT.values() for i in re.findall(r'<(?:h[1-3]|section)\b[^>]*\bid="([^"]+)"', text)}
    assert not [(name, link) for name, text in TEXT.items() for link in re.findall(r'href="#([^"]+)" data-r></a>', text) if link not in titled]


def test_the_tables_taken_from_the_code_are_all_there():
    ref = references()
    tables = {f.__name__: f() for f in ref.ALL}
    asked = {name for text in TEXT.values() for name in re.findall(r"\{\{REF:(\w+)\}\}", text)}
    assert asked <= set(tables)
    assert all(tables[name] for name in asked)
    # un réglage de tuile dont l'éditeur n'a pas de libellé s'afficherait sous son nom de code
    assert "_" not in re.sub(r"<[^>]+>", "", tables["tuiles"])


def test_the_ready_made_sessions_and_the_toolbox_are_those_of_the_atelier():
    """Une séance toute faite ou un outil de plus ? Ajoute sa ligne dans docs/notice/chapitres/12-atelier-course.html."""
    js = {name: (ROOT / f"foulee/static/js/{name}.js").read_text(encoding="utf-8") for name in ("seances-types", "seance-outils")}
    page = TEXT["12-atelier-course.html"]
    cells = [re.sub(r"<[^>]+>|\s+", " ", c).strip() for c in re.findall(r"<td>(.*?)</td>", page, re.S)]
    sessions = re.findall(r'(?:seance|qualite|allure)\("([^"]+)"', js["seances-types"])
    assert len(sessions) == 28 and "Vingt-huit séances" in page
    assert not [s for s in sessions if s not in cells]
    box = js["seance-outils"].split("export const BOITE", 1)[1].split("const ONLY_ONE", 1)[0]
    tools = re.findall(r'\["[\w-]+", "([^"]+)", "', box)
    assert len(tools) > 15 and not [t for t in tools if not any(t in c for c in cells)]


# ------------------------------------------------------------------ les tableaux de réglages
def rows(attribute: str) -> dict[str, str]:
    """{clé : le texte de sa ligne} : une ligne porte les clés des réglages qu'elle décrit (« data-p », « data-cle »)."""
    out: dict[str, str] = {}
    for text in TEXT.values():
        for keys, row in re.findall(rf'<tr {attribute}="([^"]+)">(.*?)</tr>', text, re.S):
            for key in keys.split():
                out[key] = out.get(key, "") + " " + " ".join(re.sub(r"<[^>]+>", " ", row).split())
    return out


def has(row: str, *values) -> None:
    for value in values:
        assert re.search(rf"(?<![\d,]){re.escape(str(value))}(?![\d,]*\d)", row), f"« {value} » manque dans : {row}"


def test_every_setting_of_parcours_has_its_line_in_the_notice():
    """Un réglage de plus dans « Parcours » ? Ajoute sa ligne au tableau de docs/notice/chapitres/16-parcours.html."""
    # la courbe et les vignes se lisent, « découvrir » est un bouton d'Explorer : rien à régler
    asked = {f.name for f in dataclasses.fields(demande.Demande)} - {"zone", "interdits", "courbe", "vignes", "decouvrir"}
    known = {*page.KEPT, *page.SESSION, *asked, "carte_fond", prets.SETTING, "zone.nom", "zone.contour", "zone.interdits"}
    assert set(rows("data-p")) == known


def test_the_values_of_parcours_in_the_notice_are_those_of_the_code():
    row, source = rows("data-p"), "".join((ROOT / f"foulee/static/js/parcours{name}.js").read_text(encoding="utf-8") for name in ("", "-demande", "-panneau"))
    low, high, step = map(int, re.search(r'data-distance min="(\d+)" max="(\d+)" step="(\d+)"', source).groups())
    has(row["distance_m"], low // 1000, high // 1000, step, round(generateur.NEAR * 100))
    has(row["minutes"], demande.DISTANCES[0] // 1000, demande.DISTANCES[1] // 1000)
    shares = re.findall(r'(?:route|mixte|trail): \["\w+", (0\.\d+)\]', source)
    assert len(shares) == 3
    has(row["terrain"], *(round(float(x) * 100) for x in shares))
    has(row["part_chemin"], *(round(x * 100) for x in (jugement.SOL, jugement.SOME, 1 - jugement.SOME, jugement.NONE)))
    has(row["eviter_grands_axes"], round(jugement.AXES * 100))
    has(row["accepter_doubles"], round(jugement.DOUBLE * 100), round(jugement.DOUBLE_OK * 100))
    has(row["seance"], page.AHEAD_DAYS)
    has(row["avant_min"], calage.WARM_MIN, calage.CALM_MIN)
    has(row["evites"], zones.MAX_AVOIDED)
    panel = (ROOT / "foulee/static/js/parcours-panneau.js").read_text(encoding="utf-8")
    ranges = {name: tuple(map(int, re.search(rf"const .*{name} = \[(\d+), (\d+)\]", panel).groups())) for name in ("PENTE", "RAYON")}
    has(row["pente_max"], ranges["PENTE"][0], ranges["PENTE"][1] - 1, round(geo.SLOPE_OVER))   # le dernier cran : « Libre »
    has(row["rayon_m"], ranges["RAYON"][0], ranges["RAYON"][1] - 1)
    assert demande.PENTES[0] <= ranges["PENTE"][0] and ranges["PENTE"][1] - 1 <= demande.PENTES[1]
    assert demande.RAYONS[0] <= ranges["RAYON"][0] * 1000 and (ranges["RAYON"][1] - 1) * 1000 <= demande.RAYONS[1]
    has(row["zone_id"], zones.MAX_ZONES)
    has(row["zone.contour"], zones.MAX_CORNERS, zones.WIDEST_M // 1000)
    has(row["zone.interdits"], zones.MAX_AREAS)
    limits = re.search(r'data-limites="parcours">(.*?)</table>', TEXT["29-limites.html"], re.S)[1]
    has(limits, zones.MAX_ZONES, zones.MAX_CORNERS, zones.MAX_AREAS, zones.MAX_AVOIDED, mes_parcours.MAX_ROUTES,
        mes_parcours.AHEAD_DAYS // 365, jugement.SIX, variantes.FOUND, recettes.MAX_PLACES, recettes.MAX_RECIPES, prets.KEPT,
        prets.EVENING.start, importer.MAX_FILE // 1_000_000)


def test_the_figures_of_parcours_explained_in_the_notice_are_those_of_the_code():
    plain = {name: " ".join(re.sub(r"<[^>]+>", " ", text).split()) for name, text in TEXT.items()}
    chapter, sums = plain["16-parcours.html"], plain["24-calculs.html"]
    slow = dict(allure.REFERENCE)
    for text in (f"{slow[7]:.2f} à 7 % de montée".replace(".", ","), f"{slow[-7]:.2f} à 7 % de descente".replace(".", ","),
                 f"récupérations se comptent à {calage.JOG} % de VMA", f"à moins de {passages.NEAR_M:.0f} m de {round(passages.COVER * 100)} %",
                 f"plus de {round(passages.EXTRA * 100 - 100)} % de plus que le parcours", f"de plus de {passages.PAUSE_S} secondes",
                 f"suivi sur {explorer.CROSSED_M} m au moins", "carrés de 30 m", f"carrés de {explorer.FINE_M:.0f} m",
                 f"tourner à angle droit vaut {generateur.TURN_ROAD_M} m de détour ({generateur.TURN_M} m en trail)"):
        assert text in sums, text
    assert fraicheur.CELL_M == 30 and round(slow[7] * 100 - 100) == 30
    for text in (f"en suivre au moins {explorer.CROSSED_M} m", f"entre {calage.HILL[0]:.0f} et {calage.HILL[1]:.0f} %, l'idéal autour de {calage.HILL[2]:.0f}",
                 f"à partir de {prets.EVENING.start} h", "en courir 85 % au moins", "30 % de temps en plus à 7 %", "20 de chaque au plus", "jusqu'à cinq variantes",
                 f"un aller-retour fait {moteur.SPUR_M} m au moins dans chaque sens", "en dix minutes au plus"):
        assert text in chapter, text
    assert inspect.signature(enligne._routes_loop).parameters["every"].default == 600
    assert calage.LOOSE == .25 and "d'un quart au plus" in chapter                  # l'échauffement s'ajuste


def test_every_setting_of_foulee_has_its_line_in_the_notice():
    """Un réglage de plus dans Foulée ? Ajoute sa ligne au tableau de docs/notice/chapitres/28-tous-les-reglages.html."""
    installed = {"canal_maj"}                        # version installée seulement : la notice est celle de Foulée en ligne
    known = (set(db.DEFAULT_SETTINGS) - installed - {"renfo"}) | {f"renfo.{key}" for key in renfo.SETTINGS_DEFAULT}
    assert set(rows("data-cle")) == known


def test_the_starting_values_in_the_notice_are_those_of_the_code():
    row, start, gym = rows("data-cle"), db.DEFAULT_SETTINGS, renfo.SETTINGS_DEFAULT
    has(row["zones_allure"], *start["zones_allure_pct_vma"])
    has(row["fractions_seuil_pct_vma"], start["fractions_seuil_pct_vma"])
    has(row["fit_auto_jours"], f"{start['fit_auto_jours'] // 30} mois")
    has(row["synchro_auto"], f"{start['synchro_auto']['garmin'] // 60} heures")
    has(row["objectifs_secondaires"], objectifs.MAX_SECONDARY)
    has(row["sites_externes"], partenaire.MAX_SITES)
    has(row["renfo.objectif_semaine"], gym["objectif_semaine"])
    has(row["renfo.recup_s"], gym["recup_s"])
    has(row["renfo.exclus"], len(renfo.AVOID), renfo.MAX_EXCLUDED, renfo.MAX_FAVORITES)
