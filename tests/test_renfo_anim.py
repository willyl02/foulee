"""Les animations des exercices (static/js/renfo-anim.js) : chaque exercice qui en annonce une l'a, et chaque pose
tient debout (membres à la bonne longueur, rien sous le sol ni hors du cadre)."""
import json
import shutil
import subprocess
from pathlib import Path

import pytest

from foulee import renfo_catalogue

ANIM_JS = Path(__file__).resolve().parents[1] / "foulee" / "static" / "js" / "renfo-anim.js"
CHARGES = {"", "halteres", "barre", "kb", "haut", "halteres_haut", "barre_haut", "barre_avant", "elastique", "poulie",
           "medecine", "medecine_haut", "haltere"}

CHECK = """
import { ANIMS, build, timeline, SOL, VIEW } from %s;
const ids = %s;
const problems = [];
const points = (p) => [p.h, p.s, p.head, ...["a", "b"].flatMap((k) => Object.values(p.limbs[k]))];
for (const id of ids) {
  const a = build(id);
  if (!a) { problems.push(`${id} : inconnue`); continue; }
  const line = timeline(a);
  a.poses.forEach((_, i) => { const p = line.keyPose(i); if (p.over > 1) problems.push(`${id} pose ${i} : membre trop court`); });
  for (let k = 0; k < 80; k++) {
    const { pose } = line.at(line.total * k / 80);
    if (points(pose).some(([x, y]) => !(x >= VIEW[0] && x <= VIEW[0] + VIEW[2] && y >= VIEW[1] && y <= VIEW[1] + VIEW[3]))) {
      problems.push(`${id} : hors du cadre`); break;
    }
    const low = Math.max(pose.head[1] + 5.5, ...["a", "b"].flatMap((s) => [pose.limbs[s].toe[1], pose.limbs[s].knee[1], pose.limbs[s].hand[1]]));
    if (a.sol && low > SOL + 1.2) { problems.push(`${id} : sous le sol`); break; }
  }
}
console.log(JSON.stringify({ ids: Object.keys(ANIMS), problems }));
"""


def test_every_recommended_exercise_has_an_animation():
    missing = [e["nom"] for e in renfo_catalogue.catalogue() if e["conseille"] and not e["anim"]]
    assert missing == []


def test_animation_references_exist_in_the_catalogue():
    refs = {r.lower() for e in renfo_catalogue.catalogue() for r in (e["cle"] or "", e["nom"])}
    unknown = [r for rs in renfo_catalogue.ANIMATIONS.values() for r in rs if r.lower() not in refs]
    assert unknown == []
    assert renfo_catalogue.by_key("squat/goblet_squat")["anim"] == "squat:kb"
    assert renfo_catalogue.by_name("Fente arrière")["anim"] == "fente_arriere"


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js absent")
def test_animations_are_drawable(tmp_path):
    ids = sorted(renfo_catalogue.ANIMATIONS)
    assert all(i.partition(":")[2] in CHARGES for i in ids)
    script = tmp_path / "check.mjs"
    script.write_text(CHECK % (json.dumps(ANIM_JS.as_uri()), json.dumps(ids)), encoding="utf-8")
    out = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    result = json.loads(out.stdout)
    assert result["problems"] == []
    # chaque animation dessinée sert à au moins un exercice (sinon : la brancher, ou l'enlever)
    used = {i.partition(":")[0] for i in ids}
    assert set(result["ids"]) == used


JOINTS = """
import { ANIMS, build, timeline } from %s;
const V = (a, b) => [b[0] - a[0], b[1] - a[1]];
const turn = (u, v) => Math.atan2(u[0] * v[1] - u[1] * v[0], u[0] * v[0] + u[1] * v[1]) * 180 / Math.PI;
const problems = new Set();
for (const id of Object.keys(ANIMS)) {
  const a = build(id);
  if (a.vue === "face") continue;
  const line = timeline(a);
  for (let k = 0; k < 80; k++) {
    const { pose: p } = line.at(line.total * k / 80);
    for (const side of ["a", "b"]) {
      const l = p.limbs[side], thigh = V(p.h, l.knee);
      const knee = turn(thigh, V(l.knee, l.ankle));                                      // plié vers l'arrière : positif
      const hip = ((-turn(V(p.s, p.h), thigh) + 480) %% 360) - 120;                       // la cuisse vers la poitrine : positif
      if (knee < -8) problems.add(`${id} : genou à l'envers`);
      if (hip < -35 || hip > 178) problems.add(`${id} : hanche impossible`);
    }
  }
}
console.log(JSON.stringify([...problems]));
"""


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js absent")
def test_joints_bend_like_ours(tmp_path):
    """De profil, un genou ne se plie que vers l'arrière, et la cuisse ne part pas loin derrière le bassin : un sens de genou
    mal choisi (« kb: 1 ») dessinait une jambe impossible."""
    script = tmp_path / "joints.mjs"
    script.write_text(JOINTS % json.dumps(ANIM_JS.as_uri()), encoding="utf-8")
    out = subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=60)
    assert out.returncode == 0, out.stderr
    assert json.loads(out.stdout) == []


DUMP = """
import { build } from %s;
const out = {};
for (const id of %s) {
  const a = build(id);
  out[id] = { obj: (a.objets || []).flatMap((o) => Object.keys(o)).map((k) => k), gros: (a.objets || []).some((o) => o.gros),
              decor: (a.decor || []).flatMap((d) => Object.keys(d)) };
}
console.log(JSON.stringify(out));
"""
SEATED = {"rowing_assis", "tirage_vertical", "papillon", "etirement_ischios_assis", "curl_assis", "curl_assis_alterne",
          "triceps_nuque_assis"}


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js absent")
def test_each_exercise_shows_what_its_name_says(tmp_path):
    """Demande de William : « contrôle bien l'adéquation titre / animation ». Un exercice « avec élastique » montre un
    élastique, « à la poulie » un câble, « sur swiss ball » le ballon, « aux anneaux » les sangles, « incliné » le banc
    incliné… ; ce que le dessin ne sait pas montrer (une rotation du buste vue de profil) n'a pas d'animation."""
    import re
    import unicodedata

    catalogue = renfo_catalogue.catalogue()
    ids = sorted({e["anim"] for e in catalogue if e["anim"]})
    script = tmp_path / "dump.mjs"
    script.write_text(DUMP % (json.dumps(ANIM_JS.as_uri()), json.dumps(ids)), encoding="utf-8")
    drawn = json.loads(subprocess.run(["node", str(script)], capture_output=True, text=True, timeout=60).stdout)
    fold = lambda s: unicodedata.normalize("NFD", s.lower()).encode("ascii", "ignore").decode()
    # (mot du nom, objets tenus qui le montrent, décor qui le montre)
    needs = [(r"elastique", {"elastique", "bande"}, set()), (r"haltere", {"haltere"}, set()), (r"kettlebell", {"kb"}, set()),
             (r"medecine", {"ballon"}, {"medball"}), (r"poulie", {"cable"}, set()),
             (r"a la barre|barre ez|smith", {"disque"}, {"barre", "barres", "plaque"}),
             (r"swiss", {"gros"}, {"swiss"}), (r"bosu", set(), {"bosu"}), (r"rouleau", set(), {"rouleau"}),
             (r"trx|suspension|anneaux", {"sangle"}, set()), (r"rotation|torsion", {"gros"}, set()),
             (r"inclin|declin", {"gros"}, {"incline"})]
    # le banc est dessiné : pompes mains ou pieds sur le banc, rowing aux anneaux les pieds sur le banc
    sloped = {"pompes_inclinees", "pompes_declinees", "rowing_anneaux_pieds"}
    wrong = []
    for e in catalogue:
        if not e["anim"]:
            continue
        name, d = fold(e["nom"]), drawn[e["anim"]]
        shown = set(d["obj"]) | ({"gros"} if d["gros"] else set())
        for pattern, objects, decor in needs:
            if re.search(pattern, name) and not (objects & shown or decor & set(d["decor"])) \
                    and not (pattern.startswith("inclin") and e["anim"].split(":")[0] in sloped):
                wrong.append(f"{e['nom']} ({e['anim']})")
        if re.search(r"\bassis\b", name) and e["anim"].split(":")[0] not in SEATED:
            wrong.append(f"{e['nom']} ({e['anim']})")
    assert wrong == []
