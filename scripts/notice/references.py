"""Les tableaux de référence de la notice, tirés du code : les tuiles et leurs réglages, les métriques, les exercices,
le matériel… Rien n'y est recopié à la main : la notice dit toujours ce que fait la version qu'elle accompagne.

    uv run --frozen python scripts/notice/references.py     → un objet JSON {nom: HTML}

pdf.py l'appelle quand une page contient « {{REF:nom}} ».
"""

import json
import re
import sys
from html import escape
from itertools import groupby
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from foulee import analysis, metrics, plan_course, renfo, renfo_catalogue, renfo_seances, views  # noqa: E402

NB = "\u00a0"


def fr(text) -> str:
    """Échappé, avec les espaces insécables du français (« … », : ; ? !)."""
    text = escape(str(text), quote=False)
    text = text.replace("« ", f"«{NB}").replace(" »", f"{NB}»")
    return re.sub(r" ([:;?!%])", NB + r"\1", text)


def option_labels() -> dict:
    """Les libellés des choix d'une tuile, ceux de l'éditeur (static/js/editor.js)."""
    source = (ROOT / "foulee/static/js/editor.js").read_text(encoding="utf-8")
    block = source.split("export const OPTION_LABELS = {", 1)[1].split("\n};", 1)[0]
    out = {}
    for key, body in re.findall(r"^  (\w+): \{(.*)\},?$", block, re.M):
        out[key] = dict(re.findall(r'(\w+): "([^"]*)"', body))
    return out


LABELS = option_labels()
PERIODS = {"herite": "suivre la période de la vue", "180": "6 mois", "365": "1 an", "730": "2 ans"}


def param_text(p: dict) -> str:
    kind, key = p["kind"], p["key"]
    label = p["label"]
    names = LABELS.get(key, {})
    if kind == "select":
        choices = " / ".join((names.get(o, o)[:1].lower() + names.get(o, o)[1:]) if names.get(o, o)[1:2].islower() else names.get(o, o)
                             for o in p["options"])
        return f"<b>{fr(label)}</b> : {fr(choices)}"
    if kind == "multi":
        return f"<b>{fr(label)}</b> (à cocher) : {fr(', '.join(names.get(o, o).lower() for o in p['options']))}"
    if kind == "periode":
        default = PERIODS.get(str(p["default"]), f"{p['default']} jours")
        return f"<b>Période</b> ({fr(default)})"
    if kind == "sport":
        return f"<b>{fr(label)}</b>"
    if kind == "metric":
        return f"<b>{fr(label)}</b> : une métrique au choix"
    if kind == "metrics":
        return f"<b>{fr(label)}</b> : une ou plusieurs"
    if kind == "bool":
        return f"<b>{fr(label)}</b> : oui / non"
    if kind == "number":
        return f"<b>{fr(label)}</b> ({fr(p['default'])})"
    return f"<b>{fr(label)}</b>"


def tuiles() -> str:
    out = []
    for category in views.TILE_CATEGORIES:
        rows = [t for t in views.TILE_TYPES if t["categorie"] == category]
        if not rows:
            continue
        out.append(f'<h2 data-ix="{escape(category)} (tuiles)">{fr(category)}</h2><table class="ref"><tr><th>Tuile</th><th>Ce qu\'elle montre</th>'
                   "<th>Ce qui se règle</th></tr>")
        for t in rows:
            width = round(t["taille"]["w"] / 12 * 100)
            settings = "<br>".join(param_text(p) for p in t["params"]) or "–"
            size = f"{width} % × {t['taille']['h']}"
            out.append(f"<tr><td>{fr(t['label'])}<small>{fr(size)}</small></td><td>{fr(t['description'])}</td><td>{settings}</td></tr>")
        out.append("</table>")
    return "".join(out)


AGG = {"avg": "moyenne", "sum": "somme", "last": "dernière", "max": "maximum", "min": "minimum"}


def metriques() -> str:
    out = []
    listed = [m for m in metrics._METRICS if not m.rounded]
    order = []
    for m in listed:
        if m.category not in order:
            order.append(m.category)
    for category in order:
        rows = [m for m in listed if m.category == category]
        out.append(f'<h3>{fr(category)} <small class="n">{len(rows)}</small></h3><div class="metrics">')
        for m in rows:
            unit = f" <i>{fr(m.unit)}</i>" if m.unit else ""
            better = {"up": " ↑", "down": " ↓"}.get(m.better, "")
            note = f"<small>{fr(m.description)}</small>" if m.description else ""
            out.append(f"<p><b>{fr(m.label)}</b>{unit}{better}{note}</p>")
        out.append("</div>")
    return "".join(out)


def nb_metriques() -> str:
    return str(len([m for m in metrics._METRICS if not m.rounded]))


def conseilles() -> str:
    out = ['<table class="ref"><tr><th>Exercice</th><th>Matériel</th><th>Dosage</th><th>Le geste qui compte</th></tr>']
    for family, exercises in renfo.EXERCISE_LIBRARY.items():
        name, chain = renfo.CHAIN_FAMILIES[family][:2]
        side = {"avant": "devant", "arriere": "derrière"}.get(chain, "")
        out.append(f'<tr class="sub"><td colspan="4">{fr(name)}<small>compte {side}</small></td></tr>')
        out += [f"<tr><td>{fr(n)}</td><td>{fr(m)}</td><td>{fr(d)}</td><td>{fr(c)}</td></tr>" for n, m, d, c in exercises]
    return "".join(out) + "</table>"


def modeles_renfo() -> str:
    out = ['<table class="ref"><tr><th>Séance</th><th>Durée</th><th>Pour quoi</th><th>Exercices</th></tr>']
    for t in renfo_seances.templates():  # la durée, au niveau « intermédiaire » des réglages d'origine
        moves = ", ".join(f"{e['nom']} ({e['reps']})" for e in t["exercices"])
        out.append(f"<tr><td>{fr(t['titre'])}</td><td>{t['duree_min']}{NB}min</td><td>{fr(t['pour'])}</td><td>{fr(moves)}</td></tr>")
    return "".join(out) + "</table>"


def objectifs_renfo() -> str:
    return '<table class="ref">' + "".join(
        f"<tr><td>{fr(name)}</td><td>{fr(why)}</td></tr>" for name, why, _ in renfo_catalogue.FOCUS.values()) + "</table>"


def materiel() -> str:
    return '<table class="ref">' + "".join(
        f"<tr><td>{fr(label)}</td><td>{fr(', '.join(name for _, name in items))}</td></tr>"
        for _, label, items in renfo.GEAR_GROUPS) + "</table>"


def eviter() -> str:
    return '<table class="ref">' + "".join(
        f"<tr><td>{fr(label)}</td><td>{fr(examples)}</td></tr>" for label, examples in renfo.AVOID.values()) + "</table>"


def familles() -> str:
    side = {"avant": "devant", "arriere": "derrière", "mixte": "½ devant, ½ derrière", "neutre": "à part"}
    return ('<table class="ref"><tr><th>Famille de mouvement</th><th>Compte</th><th>Exemples</th></tr>' + "".join(
        f"<tr><td>{fr(name)}</td><td>{side[chain]}</td><td>{fr(examples)}</td></tr>"
        for name, chain, examples, _ in renfo.CHAIN_FAMILIES.values()) + "</table>")


def cibles() -> str:
    def ratio(x):
        return "1 : " + f"{x:g}".replace(".", ",")
    return ('<table class="ref"><tr><th>Cible</th><th>De … à</th><th>Vise</th><th>Pour qui</th></tr>' + "".join(
        f"<tr><td>{fr(name)}</td><td>{ratio(lo)} à {ratio(hi)}</td><td>{ratio(aim)}</td><td>{fr(why)}</td></tr>"
        for name, lo, hi, aim, why, _ in renfo.TARGETS.values()) + "</table>")


def catalogue() -> str:
    """Tous les exercices, famille par famille : le nom, et son niveau (• à •••)."""
    out = []
    order = [*renfo.CHAIN_FAMILIES, None]
    entries = sorted(renfo_catalogue.catalogue(), key=lambda e: (e["mobilite"], order.index(e["famille"]), e["nom"].lower()))
    for (light, family), group in groupby(entries, key=lambda e: (e["mobilite"], e["famille"])):
        rows = list(group)
        if light:
            continue
        name = renfo.CHAIN_FAMILIES[family][0] if family else "Autres (cardio, exercices sans côté)"
        out.append(f'<h3>{fr(name)} <small class="n">{len(rows)}</small></h3><p class="names">'
                   + " ; ".join(f"{'<b>' if e['conseille'] else ''}{fr(e['nom'])}{'</b>' if e['conseille'] else ''}"
                                f"<i>{'•' * e['niveau']}</i>" for e in rows) + ".</p>")
    soft = [e for e in entries if e["mobilite"]]
    out.append(f'<h3>Échauffement, mobilité, étirements <small class="n">{len(soft)}</small></h3><p class="names">'
               + " ; ".join(fr(e["nom"]) for e in soft) + ".</p>")
    return "".join(out)


def nb_exercices() -> str:
    return str(len(renfo_catalogue.catalogue()))


def allures() -> str:
    return ('<table class="ref"><tr><th>Bande</th><th>% de VMA</th><th>À quoi elle sert</th></tr>' + "".join(
        f"<tr><td>{fr(b['nom'])}</td><td>{b['pct'][0]}{f' à {b['pct'][-1]}' if len(b['pct']) > 1 else ''}{NB}%</td><td>{fr(b['usage'])}</td></tr>"
        for b in analysis.VMA_BANDS) + "</table>")


def avantages() -> str:
    return ('<table class="ref"><tr><th>Avantage principal</th><th>Famille</th><th>Ce qu\'il dit</th></tr>' + "".join(
        f"<tr><td>{fr(name)}</td><td>{fr(analysis.TE_FAMILIES[family])}</td><td>{fr(text)}</td></tr>"
        for name, family, text in analysis.TE_BENEFITS.values()) + "</table>")


def plans() -> str:
    rows = []
    for key, d in plan_course.DISTANCES.items():
        lo, advised, hi = d["semaines"]
        weeks, cut = d["affutage"]
        spec = plan_course.SPEC_WEEKS[key]
        rec = plan_course.RECOVERY[key]
        rows.append(f"<tr><td>{d['nom']}</td><td>{advised} ({lo} à {hi})</td><td>{d['allure']}{NB}%</td><td>{d['pic']}{NB}km</td>"
                    f"<td>{d['sl_max']}{NB}km</td><td>{spec[0]} à {spec[1]}</td><td>{weeks} sem., −{cut}{NB}%</td>"
                    f"<td>{rec['repos']} j, puis {len(rec['volumes'])} sem.</td></tr>")
    return ('<table class="ref small"><tr><th>Course</th><th>Semaines</th><th>Allure (VMA)</th><th>Pic, 4 séances</th><th>Sortie longue maxi</th>'
            "<th>Bloc spécifique</th><th>Affûtage</th><th>Récupération</th></tr>" + "".join(rows) + "</table>")


def phases() -> str:
    return '<table class="ref">' + "".join(
        f"<tr><td>{fr(plan_course.PHASES[k])}</td><td>{fr(text)}</td></tr>" for k, text in plan_course.PHASE_GOALS.items()) + "</table>"


def methodes() -> str:
    return '<table class="ref">' + "".join(
        f"<tr><td>{fr(name)}</td><td>{easy}{NB}% facile</td><td>{fr(text)}</td></tr>" for name, easy, text in plan_course.METHODS.values()) + "</table>"


ALL = [tuiles, metriques, nb_metriques, conseilles, modeles_renfo, objectifs_renfo, materiel, eviter, familles, cibles,
       catalogue, nb_exercices, allures, avantages, plans, phases, methodes]

if __name__ == "__main__":
    print(json.dumps({f.__name__: f() for f in ALL}, ensure_ascii=False))
