"""Pièges JavaScript repérés dans l'interface, vérifiés sur tout le code."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).resolve().parent.parent / "foulee" / "static" / "js"


def _handlers(source: str):
    for match in re.finditer(r"async \((e|ev|event)\) => \{", source):
        name, start, depth, i = match.group(1), match.end(), 1, match.end()
        while i < len(source) and depth:
            depth += {"{": 1, "}": -1}.get(source[i], 0)
            i += 1
        yield name, source[start:i], source[:match.start()].count("\n") + 1


def test_no_current_target_after_await():
    """Après un await, event.currentTarget vaut null : le bouton se garde dans une variable avant
    (0.8.3 : « Cannot set properties of null » après « Envoyer à mon coach »)."""
    found = []
    for path in sorted(JS.glob("*.js")):
        for name, body, line in _handlers(path.read_text(encoding="utf-8")):
            first = body.find("await ")
            if first >= 0 and f"{name}.currentTarget" in body[first:]:
                found.append(f"{path.name}:{line}")
    assert not found, "e.currentTarget utilisé après un await : " + ", ".join(found)


def test_no_listener_on_the_page_itself():
    """#page reste d'une page à l'autre : un écouteur posé dessus survit, et agit encore sur ce qu'on a quitté.
    (« Enregistrer » un plan enregistrait aussi celui ouvert avant ; « Supprimer » proposait de supprimer les deux.)"""
    found = [f"{path.name}:{i}" for path in sorted(JS.glob("*.js"))
             for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
             if re.search(r"\bpage\.addEventListener\(", line)]
    assert not found, "écouteur posé sur la page, qui reste : " + ", ".join(found)


def test_an_imported_name_is_not_declared_again():
    """Le même nom deux fois, et l'un cache l'autre sans un mot. Dans l'Atelier, « mark » (souligner un muscle) était devenu
    « tout est enregistré » : passer la souris sur un exercice ôtait la question « Quitter sans garder ta séance ? »."""
    found = []
    for path in sorted(JS.glob("*.js")):
        source = path.read_text(encoding="utf-8")
        clauses = re.findall(r"^import\s+(.*?)\s+from\s", source, re.S | re.M)
        names = {part.split(" as ")[-1].strip() for clause in clauses for inside in re.findall(r"\{(.*?)\}", clause, re.S) for part in inside.split(",")}
        names |= {name for clause in clauses for name in re.findall(r"\*\s+as\s+(\w+)", clause)}
        body = re.sub(r"^import\s+.*?\sfrom\s+[^\n]*", "", source, flags=re.S | re.M)
        found += [f"{path.name} : {name}" for name in sorted(names - {""}) if re.search(rf"\b(?:const|let|function|class)\s+{re.escape(name)}\b", body)]
    assert not found, "importé puis redéclaré : " + ", ".join(found)


def test_students_for_the_watch_are_compared_by_id():
    """Les élèves choisis sont des copies (avec leur VMA) : comparés tels quels, aucun n'avait de montre reliée, et la
    séance du coach n'arrivait jamais sur la montre, sans que rien le dise."""
    assert "watchers.includes(" not in (JS / "coach-proposer.js").read_text(encoding="utf-8")


def test_the_garmin_card_does_not_write_in_the_exercises():
    """« data-garmin » porte l'exercice de Garmin sur chaque ligne de renfo. La carte « Dans ton calendrier Garmin » se cherchait sous
    le même nom : en passant vite de la course au renfo, elle s'écrivait dans le premier exercice."""
    source = (JS / "atelier.js").read_text(encoding="utf-8")
    assert 'data-garmin="${' in source and '$("[data-garmin]")' not in source


def test_foulee_asks_with_its_own_windows():
    """Une question passe par fenetres.js : celles du navigateur (« app.foulee-coach.com indique… ») ne disent ni ce
    qui se passe ni sur quoi on clique. La page d'administration, à part, garde les siennes."""
    found = [f"{path.name}:{i}" for path in sorted(JS.glob("*.js")) if not path.name.startswith("admin-")
             for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
             if re.search(r"window\.(confirm|prompt|alert)\(", line)]
    assert not found, "fenêtre du navigateur : " + ", ".join(found)


def test_a_watch_is_unlinked_in_one_place_only():
    """Délier sa montre effaçait tout, et chaque page posait sa question. Ce qui reste, ce qui s'efface si on le demande : la même
    fenêtre partout (delier.js), et personne d'autre n'appelle ces adresses."""
    found = [f"{path.name}:{i}" for path in sorted(JS.glob("*.js")) if path.name != "delier.js"
             for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
             if re.search(r"api\.del\([`\"']/api/en-ligne/(garmin|coros)|effacer=", line)]
    assert not found, "à passer par delier.js : " + ", ".join(found)


def test_unsaved_work_is_guarded():
    """Un clic dans la colonne de gauche faisait perdre un plan, une séance ou des groupes pas enregistrés, sans un mot :
    ces pages le disent à garde.js, et le routeur demande avant d'ouvrir une autre page."""
    for name in ("atelier.js", "coach-plans.js", "coach-proposer.js", "coach-reglages.js"):
        assert re.search(r"\bguard\(\(\) =>", (JS / name).read_text(encoding="utf-8")), name
    app = (JS / "app.js").read_text(encoding="utf-8")
    assert "if (await mayLeave(e.oldURL)) route();" in app and 'addEventListener("hashchange", route)' not in app


def test_errors_look_like_errors():
    """« toast(texte, true) » ne marque rien : une erreur s'affiche avec { error: true } (en rouge, et plus longtemps)."""
    found = [f"{path.name}:{i}" for path in sorted(JS.glob("*.js")) if not path.name.startswith("admin-")
             for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
             if re.search(r"toast\??\.?\((?:err\.message\)|.*, true\))", line)]
    assert not found, "erreur sans { error: true } : " + ", ".join(found)


def test_displayed_text_is_never_read_back():
    """typographie.js rend insécables les espaces de ce qui s'affiche : l'unité d'un curseur, relue dans son propre
    texte en coupant aux espaces, revenait avec l'ancien chiffre (« 80 80 % »). Une valeur se garde dans data-…"""
    found = [f"{path.name}:{i}" for path in sorted(JS.glob("*.js"))
             for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
             if re.search(r"\b(textContent|innerText)(\.trim\(\))?\.(split|match|replace)\(", line)]
    assert not found, "texte affiché relu : " + ", ".join(found)


def test_a_form_that_redraws_keeps_the_field():
    """Redessiner un formulaire enlève le champ où l'on tape : « 06 » dans une heure de poste, et il fallait recliquer
    pour les minutes ; le nombre de répétitions changé, le champ suivant perdait la main. focus.js y ramène."""
    for name in ("atelier.js", "coach-proposer.js", "settings-notifs.js", "settings-schedule.js"):
        assert "keepFocus(" in (JS / name).read_text(encoding="utf-8"), name
    blocks = (JS / "bloc-editor.js").read_text(encoding="utf-8")
    assert "export function showRest" in blocks and '"repetitions", "genre"' not in (JS / "atelier.js").read_text(encoding="utf-8")


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js absent")
def test_a_double_click_sends_once(tmp_path):
    """« Créer un code d'invitation » cliqué deux fois en faisait deux ; une séance type s'enregistrait en double. La
    même demande, encore en route ou à peine partie, rend la réponse de la première ; refusée, elle se refait."""
    script = tmp_path / "essai.mjs"
    shutil.copy(JS / "logos-marques.js", tmp_path)
    (tmp_path / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    script.write_text((JS / "api.js").read_text(encoding="utf-8") + """
let calls = 0, ok = true;
globalThis.fetch = async () => { calls += 1; await new Promise((r) => setTimeout(r, 20));
  return { ok, status: ok ? 200 : 400, json: async () => (ok ? { n: calls } : { detail: "non" }) }; };
const [a, b] = await Promise.all([post("/x", { v: 1 }), post("/x", { v: 1 })]);
await post("/x", { v: 1 });                                   // juste après la réponse : toujours le même clic
await post("/x", { v: 2 });                                   // autre chose : ça part
const once = calls;
await new Promise((r) => setTimeout(r, 1000));
await post("/x", { v: 1 });                                   // plus tard : une nouvelle demande
const later = calls;
ok = false;
for (let i = 0; i < 2; i += 1) await post("/y", {}).catch(() => 0);   // refusée : elle se refait tout de suite
console.log(JSON.stringify([a.n, b.n, once, later, calls]));
""", encoding="utf-8")
    out = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=30, check=True)
    assert out.stdout.strip() == "[1,1,2,3,5]", out.stdout + out.stderr


def _module(tmp_path, code: str) -> str:
    """Exécute un bout de code qui importe les modules de l'interface (« ./js/… ») ; ce qu'il affiche."""
    shutil.copytree(JS, tmp_path / "js")
    (tmp_path / "package.json").write_text('{"type": "module"}', encoding="utf-8")
    (tmp_path / "essai.js").write_text("""globalThis.document = { addEventListener() {}, documentElement: { dataset: {} }, querySelector: () => null };
globalThis.matchMedia = () => ({ matches: globalThis.telephone || false, addEventListener() {} });
globalThis.location = { hash: "" };
""" + code, encoding="utf-8")
    out = subprocess.run(["node", str(tmp_path / "essai.js")], capture_output=True, text=True, timeout=30)
    assert out.returncode == 0, out.stderr
    return out.stdout.strip()


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js absent")
def test_a_coach_sees_the_next_sessions_first(tmp_path):
    """La fiche d'un élève commençait par les séances proposées il y a deux semaines ; la prochaine était en bas."""
    assert _module(tmp_path, """
const { splitProposals, card } = await import("./js/coach-ui.js");
const list = [["2026-12-20", "manque"], ["2026-12-24", "fait"], ["2026-12-24", "prevu"], ["2026-12-27", "prevu"]]
  .map(([date, statut]) => ({ date, statut }));
const { ahead, behind } = splitProposals(list, "2026-12-24");
console.log(ahead.map((p) => p.date).join(), behind.map((p) => p.date + p.statut).join(), splitProposals(null, "x").ahead.length,
  card("Titre", "corps", { folded: true }).startsWith("<details"), card("Titre", "corps").startsWith("<section"));
""") == "2026-12-24,2026-12-27 2026-12-24fait,2026-12-20manque 0 true true"


def test_my_coach_starts_with_the_sessions_not_a_second_calendar():
    page = (JS / "coach-eleve.js").read_text(encoding="utf-8")
    page = page[page.index("export async function renderMyCoach"):]
    assert page.index("data-coach-view") < page.index('id="co-vu" hidden') < page.index("Séances proposées par")
    # « Envoyer » est aussi sous la séance, pour la course comme pour le renfo
    assert "co-sendbar" in (JS / "coach-proposer.js").read_text(encoding="utf-8")
    assert (JS / "atelier.js").read_text(encoding="utf-8").count("data-pour-send>") == 1


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js absent")
def test_a_coach_without_a_watch_lands_on_his_students(tmp_path):
    """Il ouvrait Foulée sur six choses à compléter puis des tuiles vides, et « Relie ta montre Garmin » le suivait de
    page en page, sans pouvoir se fermer."""
    assert _module(tmp_path, """
const { opensOnStudents } = await import("./js/accueil-en-ligne.js");
const { onlineStrip } = await import("./js/en-ligne.js");
const boot = (role, garmin, plus = {}) => ({ machine: "en_ligne", coach: { role }, en_ligne: { garmin: { disponible: true, ...garmin }, a_completer: [{ id: "montre" }], ...plus } });
console.log(opensOnStudents(boot("coach", {}), true), opensOnStudents(boot("coach", { relie: true }), true),
  opensOnStudents(boot("coach", {}), false), opensOnStudents(boot("eleve", {}), true), opensOnStudents({ coach: { role: "coach" } }, true));
const strip = (b) => onlineStrip(b, true);
console.log(strip(boot("coach", {})).includes('data-todo-hide="montre" title="Fermer'), strip(boot("coach", {}, { a_completer: [], sans_montre: true })) === "",
  strip(boot("solo", { relie: true }, { a_completer: [{ id: "donnees" }] })).includes('data-todo-hide="donnees" title="Fermer'));
""") == "true false false false false\ntrue true true"


def test_the_guided_setup_asks_a_coach_for_his_watch_first():
    page = (JS / "mise-en-route.js").read_text(encoding="utf-8")
    assert "Et toi, quelle montre as-tu ?" in page and "Je n'en relie pas : ouvrir « Mes élèves »" in page
    assert "opensOnStudents(state.boot, noData())" in (JS / "app.js").read_text(encoding="utf-8")


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js absent")
def test_each_service_says_its_state_in_one_line(tmp_path):
    """« Connexions » faisait six écrans sur téléphone, la moitié pour Withings, même sans balance. Une carte par service :
    son état, un bouton, et le reste quand on le touche."""
    out = _module(tmp_path, """
const { serviceState, connectionSections } = await import("./js/settings-connexions.js");
const now = new Date(Date.now() - 5 * 60000 - new Date().getTimezoneOffset() * 60000).toISOString().slice(0, 19);
const boot = (plus = {}) => ({ machine: "en_ligne", connexions: [], calendrier: {}, withings: {}, en_ligne: { compte: { nom: "Léa M.", identifiant: "lea", role: "solo" }, garmin: { disponible: true } }, ...plus });
const watch = (g, last) => boot({ en_ligne: { garmin: { disponible: true, ...g } }, connexions: [{ cle: "garmin", derniere_reussie: last }] });
const say = (id, b) => { const s = serviceState(id, b); console.log(`${id} | ${s.tone} | ${s.action} | ${s.text}`); };
say("montre", boot());
say("montre", watch({ relie: true, donnees: false }));
say("montre", watch({ relie: true, donnees: true }, now));
say("montre", watch({ relie: true, donnees: true }));
say("calendrier", boot());
say("calendrier", boot({ calendrier: { lie: true, coach: true } }));
say("calendrier", boot({ calendrier: { lie: true, a_lien: true, lu_le: now, a_venir: 5 } }));
say("calendrier", boot({ calendrier: { a_lien: true, refus: { depuis: now } } }));
say("calendrier", boot({ calendrier: { lie: true, coros: true, lu_le: now, a_venir: 1 } }));
say("calendrier", boot({ calendrier: { lie: true, coros: true, a_lien: true, lu_le: now, a_venir: 3 } }));
say("withings", boot());
say("withings", boot({ withings: { connecte: true }, connexions: [{ cle: "withings", derniere_reussie: now }] }));
say("withings", boot({ withings: { connecte: true, refus: { depuis: now } } }));
say("cle", boot());
say("cle", boot({ cle: true }));
say("cle", boot({ cle: true, cle_refusee: { depuis: now } }));
const html = connectionSections(boot(), (name) => name !== "withings");
console.log([...html.matchAll(/data-section="([a-z-]+)"/g)].map((m) => m[1]).join(), html.split("data-toggle").length - 1, html.includes("data-panel hidden"));
""").splitlines()
    assert out == [
        "montre | off | Relier | Pas reliée. Une fois reliée, elle envoie tes séances, ton sommeil et ta forme toute seule.",
        "montre | warn | Gérer | Reliée, mais il manque ton accord pour recevoir tes données.",
        "montre | ok | Gérer | Reliée, dernières données il y a 5 min.",
        "montre | ok | Gérer | Reliée. Tes données arrivent à la prochaine synchro de ta montre.",
        "calendrier | off | Relier | Pas relié. Il apporte tes séances programmées et tes courses de Garmin Connect.",
        "calendrier | off | Relier | Pas relié. Les séances de ton coach arrivent sans lui ; il ajoute celles de Garmin Connect.",
        "calendrier | ok | Gérer | Relié, relu il y a 5 min : 5 séances à venir.",
        "calendrier | warn | Gérer | Le lien ne répond plus : la publication a peut-être été annulée.",
        "calendrier | ok | Gérer | Celui de COROS est lu avec ta montre : 1 séance à venir.",
        "calendrier | ok | Gérer | Relié, relu il y a 5 min, en plus de celui de COROS : 3 séances à venir.",
        "withings | off | Relier | Pas relié. Balance, tensiomètre, sommeil : tes mesures rejoignent les autres.",
        "withings | ok | Gérer | Relié, dernière synchro il y a 5 min.",
        "withings | warn | Gérer | Withings n'accepte plus l'accès de Foulée : reconnecte ton compte.",
        "cle | off | Ajouter | Facultative : elle récupère tes anciennes séances, et les allures visées de celles créées dans une autre appli.",
        "cle | ok | Gérer | Enregistrée.",
        "cle | warn | Gérer | Garmin refuse ta clé : remplace-la.",
        "en-ligne,montre,coros,calendrier,cle 4 true",
    ]


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js absent")
def test_sync_button_only_when_there_is_something_to_read(tmp_path):
    """La montre envoie toute seule : sans clé Garmin, ni Withings, ni calendrier à soi, « Synchroniser » ne faisait rien."""
    assert _module(tmp_path, """
const { canSync, lastData } = await import("./js/en-ligne.js");
const on = (plus) => canSync({ machine: "en_ligne", cle: false, withings: { connecte: false }, calendrier: { lie: true, a_lien: false }, ...plus });
console.log(on({}), on({ cle: true }), on({ withings: { connecte: true } }), on({ calendrier: { a_lien: true } }), canSync({ machine: "pc" }));
// « Jamais synchronisé » s'affichait sur l'Accueil de qui n'a que sa montre, alors que ses données arrivaient
const push = { cle: "garmin", pousse: true, derniere_reussie: "2026-12-24 21:00:00" };
console.log(lastData({ synchro: { derniere_reussie: null }, connexions: [push] }), lastData({ synchro: { derniere_reussie: "2026-12-24T09:00:00" }, connexions: [push] }), lastData({}));
""") == "false true true true true\n2026-12-24T21:00:00 2026-12-24T21:00:00 null"


def test_every_tile_wears_the_same_card():
    """Les deux chiffres clés de la page Entraînement n'avaient ni fond ni cadre, juste un trait épais en haut : à côté des autres
    tuiles, on aurait dit un défaut. Le fond, le cadre, l'arrondi et les marges viennent de « .tile », pour toutes."""
    css = re.sub(r"/\*.*?\*/", "", (JS.parent / "css" / "app.css").read_text(encoding="utf-8"), flags=re.S)
    rules = [(one.strip(), body) for sel, body in re.findall(r"([^{}]+)\{([^{}]*)\}", css) for one in sel.split(",")
             if re.search(r"\.tile--\w+(?::[\w-]+(?:\([^()]*\))?)*$", one.strip())]
    assert len(rules) > 20
    apart = [f"{sel} : {prop}" for sel, body in rules
             for prop in re.findall(r"(?:^|;)\s*(background[\w-]*|border[\w-]*|padding[\w-]*|box-shadow|outline)\s*:", body)]
    assert not apart, "tuile habillée autrement que les autres : " + ", ".join(apart)


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js absent")
def test_a_key_figure_and_its_small_curve(tmp_path):
    """Un chiffre clé a le titre des autres tuiles (il ne le redessine pas), et sa courbe relie les jours mesurés : une pesée par
    semaine ne donnait que des points, qui ne se voyaient pas."""
    out = _module(tmp_path, """
const { kpi } = await import("./js/tiles-data.js");
const draw = async (spark, more = {}, h = 1) => {
  const body = {}, said = [];
  const d = { window: "jour", baseline_days: 30, date: "2026-12-14", value: 72, baseline: 73, delta: -1, delta_pct: -1.4, spark: spark.map((v, i) => [`2026-12-${10 + i}`, v]), ...more };
  await kpi.render(body, { metrique: "wi_weight_kg" }, { meta: () => ({ label: "Poids", unit: "kg", fmt: "kg" }), get: async () => d, sub: (t) => said.push(t) }, { h });
  const line = (cls) => (body.innerHTML.match(new RegExp(`${cls}" d="([^"]+)"`)) || [])[1];
  return { html: body.innerHTML, said, line: line("ks-line"), dot: line("ks-dot"), mean: line("ks-ref") };
};
const a = await draw([75, null, 71, null, 72]);
console.log(kpi.ownHead, a.said.join(), a.line, a.dot, a.mean, a.html.includes("kpi--tall"), a.html.includes("Poids</"));
const flat = await draw([54, 54, 54], { value: 54, baseline: 54, delta: 0, delta_pct: 0 }, 2);
console.log(flat.line, flat.html.includes("kpi--tall"), (await draw([null, 71, 72])).html.includes("<svg class=\\"kpi-spark"));
""").splitlines()
    assert out == [
        "undefined au 14 déc. M0.0,3.0L60.0,27.0L120.0,21.0 M120.0,21.0h0 M0,15.0H120 false false",
        "M0.0,15.0L60.0,15.0L120.0,15.0 true false"]


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js absent")
def test_a_planned_session_never_says_plan_without_one(tmp_path):
    """« ton plan » se lisait sous les séances du calendrier Garmin, sans le moindre plan dans Foulée ; et « ta montre l'a à la
    synchro » sous une séance qui n'y était pas."""
    assert _module(tmp_path, """
const { whence, plannedCard } = await import("./js/tiles-jour.js");
console.log(["coach", "plan", "parcours", "garmin", "agenda", undefined].map((origine) => whence({ type: "seance", origine })).join(" / "), "/", whence({ type: "course", origine: "garmin" }));
const card = (p) => plannedCard({ type: "seance", statut: "aujourdhui", titre: "Footing", sport: "course", ...p }, 15, "2026-12-27");
const said = (p) => { const html = card(p); return [html.includes("Ta montre la reçoit"), html.includes("inline-actions"), html.includes("data-watch")].join(); };
console.log(said({ origine: "garmin", sur_montre: true }), said({ origine: "plan" }), said({ origine: "agenda" }), said({ origine: "coach", coach: true, coach_id: 4 }),
  said({ origine: "garmin", sur_montre: true, statut: "fait" }));
console.log(/ton plan/.test(card({ origine: "garmin", sur_montre: true })), card({ origine: "garmin", minutes: 45 }).includes("de ton calendrier Garmin · ≈"));
""").splitlines() == ["de ton coach / de ton plan / ton parcours / de ton calendrier Garmin / de ton agenda /  / ta course",
                      "true,true,false false,false,false false,false,false false,true,true false,false,false", "false true"]


def test_the_coach_pages_say_calendar_rather_than_plan():
    """Le relais ne sait pas si une séance vient d'un plan, de Garmin ou d'un agenda : « son calendrier » est toujours vrai."""
    for name in ("coach-cal.js", "coach-fiche.js"):
        text = (JS / name).read_text(encoding="utf-8")
        assert not re.search(r"""["'>][ts]on plan["'<]""", text), name      # « Son plan <vers sa course> », lui, en est un vrai
        assert "son calendrier" in text


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js absent")
def test_the_session_of_the_day_follows_the_day(tmp_path):
    """En haut de l'Accueil, trois moments : rien de prévu (une ligne, et la prochaine séance), avant, après (le prévu face
    au fait). Seulement ce qui se compare : pas de durée quand le plan n'en donne pas."""
    out = _module(tmp_path, """
const { momentOf, nextText, quietText, face, feelText } = await import("./js/tiles-jour.js");
const F = await import("./js/format.js");
const plan = (statut) => ({ id: 1, statut, titre: "Seuil" });
console.log(momentOf({ prevues: [], faites: [] }), momentOf({ prevues: [plan("aujourdhui")], faites: [] }), momentOf({ prevues: [plan("fait")], faites: [{ id: "a" }] }),
  momentOf({ prevues: [], faites: [{ id: "a" }] }), momentOf({ prevues: [plan("aujourdhui")], faites: [{ id: "a" }] }), momentOf({ prevues: [plan("fait")], faites: [] }));
const text = (n, view) => console.log(nextText(n, view).replace(/<[^>]+>/g, ""));
text({ date: F.isoDate(F.addDays(new Date(), 1)), titre: "Seuil 3 × 10 min", type: "seance", minutes: 65 }, "calendrier");
text({ date: "2099-04-05", titre: "10 km d'<Ici>", type: "course", minutes: null }, "calendrier");
text({ date: "2099-04-05", titre: "Sortie longue 1 h 20", type: "seance", minutes: 80 }, "calendrier");
console.log(nextText({ date: "2099-04-05", titre: "Footing", type: "seance" }, "calendrier").includes('href="#/vue/calendrier?jour=2099-04-05"'),
  nextText({ date: "2099-04-05", titre: "Footing", type: "seance" }).includes("href"), nextText(null) === "");
const quiet = (d, boot) => console.log(quietText(d, boot, "calendrier").replace(/<[^>]+>/g, ""));
quiet({ prochaine: { date: "2099-04-05", titre: "Footing", type: "seance" } }, {});
quiet({}, { calendrier: { lie: true, a_lien: true } });
quiet({}, { coach: { role: "eleve" }, calendrier: {} });
quiet({}, { coach: { role: "solo" }, calendrier: { lie: true, relais: true } });
quiet({}, { coach: { role: "solo" }, calendrier: { lie: true, relais: true, coros: true } });
const show = (a, p) => console.log(face(a, p, 15).map((r) => r.join(" | ")).join(" // "));
const blocs = [{ genre: "echauffement", duree_min: 20 }, { genre: "corps", repetitions: 3, distance_m: 2000, pct_vma: 85 }];
show({ duree_s: 3480, distance_km: 11.8, efforts: { distance_m: 6010, duree_s: 1680, vitesse: 3.571 } }, { minutes: 62, distance_m: 12000, blocs });
show({ duree_s: 3480, distance_km: 11.8, efforts: { distance_m: 6010, duree_s: 1705, vitesse: 3.311 } }, { blocs: [{ genre: "corps", duree_min: 28, pct_vma: 80 }] });
show({ duree_s: 3480, distance_km: 11.8 }, { blocs });
console.log(face({ duree_s: 10 }, null, 15).length);
console.log(feelText({ rpe: 7, note: "jambes lourdes", envoye_le: "x" }, true), "|", feelText({ rpe: 3, envoye_le: "x", a_renvoyer: true }, true), "|",
  feelText({ rpe: 1 }, true), "|", feelText({ note: "n".repeat(80) }, false).length, "|", feelText({ rpe: 2 }, true, true));
""").splitlines()
    assert out == [
        "rien avant apres apres avant apres",
        "Prochaine séance : demain, Seuil 3 × 10 min (≈ 1 h 05).",
        "Prochaine course : dimanche 5 avril, 10 km d&#39;&lt;Ici&gt;.",
        "Prochaine séance : dimanche 5 avril, Sortie longue 1 h 20.",
        "true false true",
        "Rien de prévu aujourd'hui. Prochaine séance : dimanche 5 avril, Footing.",
        "Rien de prévu aujourd'hui, ni dans les trois semaines qui viennent.",
        "Rien de prévu aujourd'hui, ni dans les trois semaines qui viennent.",
        "Rien de prévu aujourd'hui. Relie ton calendrier : ta séance s'affichera ici.",
        "Rien de prévu aujourd'hui, ni dans les trois semaines qui viennent.",   # une COROS : son calendrier vient avec elle
        "Durée | ≈ 1 h 02 | 58 min // Distance | 12,0 km | 11,8 km // Fractions | 3 × 2 km à 4:42 /km | 6,0 km à 4:40 /km",
        "Allure | 28 min à 5:00 /km | 28 min à 5:02 /km",
        "",
        "0",
        "7/10, difficile · « jambes lourdes » · envoyé à ton coach | 3/10, facile · changé depuis l'envoi à ton coach | "
        "1/10, très facile · pas encore envoyé à ton coach | 63 | 2/10, facile · ton coach le voit",
    ]


def test_an_old_link_to_today_opens_the_home_page():
    """La page « Aujourd'hui » a quitté le menu : son adresse, gardée en favori, ouvre l'Accueil."""
    app = (JS / "app.js").read_text(encoding="utf-8")
    assert 'wanted === "aujourdhui"' in app and "#/vue/accueil" in app
