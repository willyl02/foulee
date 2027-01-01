// Réglages → Renfo : l'objectif de la semaine, l'équilibre avant / arrière visé (avec ses conseils), le niveau, le
// matériel à disposition, et ce que reprennent les séances composées dans l'Atelier (récup, échauffement, jours).
import { applyBodyColors, BODY_COLORS, bodyMap, legend, pairsOf, steps } from "./bodymap.js";
import * as F from "./format.js";
import { icon } from "./icons.js";
import { gearPicker } from "./renfo-materiel.js";
import { limitsPicker } from "./atelier-renfo.js";

const DAYS = ["L", "M", "M", "J", "V", "S", "D"];
const RESTS = [30, 45, 60, 90, 120];
const ratio = (x) => `1 : ${String(Math.round(x * 100) / 100).replace(".", ",")}`;
const num = (v) => { const n = Number(String(v).replace(",", ".")); return Number.isFinite(n) ? n : null; };

/** La cible choisie, en clair : « 1 : 1 à 1 : 2, vise 1 : 1,5 ». */
export function targetText(t) {
  return `${ratio(t.bas)} à ${ratio(t.haut)}, vise ${ratio(t.vise ?? (t.bas + t.haut) / 2)}`;
}

export function renfoEditor(box, boot) {
  const opts = boot.renfo_options || { cibles: [], niveaux: [], materiel: [], jours: [] };
  const saved = boot.reglages.renfo || {};
  const z = {
    objectif_semaine: saved.objectif_semaine ?? 2,
    cible: saved.cible || "coureur",
    cible_bas: saved.cible_bas ?? 1,
    cible_haut: saved.cible_haut ?? 2,
    niveau: saved.niveau || "intermediaire",
    materiel: Array.isArray(saved.materiel) ? [...saved.materiel] : null,
    recup_s: saved.recup_s ?? 45,
    echauffement: saved.echauffement !== false,
    etirements: saved.etirements !== false,
    jours: Array.isArray(saved.jours) ? [...saved.jours] : [],
    couleurs_carte: saved.couleurs_carte || null,
    eviter: Array.isArray(saved.eviter) ? [...saved.eviter] : [],
    exclus: Array.isArray(saved.exclus) ? [...saved.exclus] : [],
    favoris: Array.isArray(saved.favoris) ? [...saved.favoris] : [],   // gardés tels quels (l'étoile est dans l'Atelier)
  };
  const touched = { any: Boolean(boot.reglages.renfo) };
  const value = () => (touched.any ? {
    ...z, cible_bas: z.cible === "perso" ? z.cible_bas : null, cible_haut: z.cible === "perso" ? z.cible_haut : null,
  } : null);
  const current = () => (z.cible === "perso"
    ? { libelle: "À ma façon", bas: z.cible_bas, haut: z.cible_haut, vise: (z.cible_bas + z.cible_haut) / 2, conseil: "Ta cible à toi, réglée à la main." }
    : opts.cibles.find((c) => c.cle === z.cible) || opts.cibles[0]);

  function render() {
    const t = current();
    const level = opts.niveaux.find((n) => n.cle === z.niveau);
    box.innerHTML = `
      <div class="rr-block">
        <h3>Objectif de la semaine</h3>
        <div class="rr-goal">
          <span class="tt-step rr-step" role="group" aria-label="Séances de renfo par semaine">
            <button type="button" data-goal="-1" aria-label="Une séance de moins" ${z.objectif_semaine <= 0 ? "disabled" : ""}>−</button>
            <b>${z.objectif_semaine || "–"}</b>
            <button type="button" data-goal="1" aria-label="Une séance de plus" ${z.objectif_semaine >= 7 ? "disabled" : ""}>+</button></span>
          <span>${z.objectif_semaine ? `séance${z.objectif_semaine > 1 ? "s" : ""} de renfo par semaine` : "pas d'objectif"}</span>
        </div>
        <p class="hint">La ligne d'objectif de la tuile « Renfo : muscles travaillés ». Pour un coureur, deux séances de 20 à 30 min par semaine suffisent à progresser et à protéger les tendons ; une seule entretient.</p>
      </div>

      <div class="rr-block">
        <h3>Équilibre avant / arrière visé</h3>
        <p class="hint rr-explain">Le rapport compare les séries faites <b>devant</b> (quadriceps, pectoraux, abdos) à celles faites <b>derrière</b> (fessiers, ischios, dos, mollets). « 1 : 1,5 », c'est 1,5 série derrière pour 1 devant. Une série compte selon ses répétitions et sa charge : 10 répétitions ou 30 s sans charge valent 1.</p>
        <div class="zc-choices rr-targets" role="radiogroup" aria-label="Cible avant / arrière">
          ${opts.cibles.map((c) => `<button type="button" role="radio" class="zc-choice" data-target="${c.cle}" aria-checked="${z.cible === c.cle}">
            <span><b>${F.escape(c.libelle)}</b><small class="rr-range">${F.escape(targetText(c))}</small><small>${F.escape(c.conseil)}</small></span></button>`).join("")}
          <button type="button" role="radio" class="zc-choice" data-target="perso" aria-checked="${z.cible === "perso"}">
            <span><b>À ma façon</b><small class="rr-range">${z.cible === "perso" ? F.escape(targetText(current())) : "deux bornes, de 1 : 0,5 à 1 : 4"}</small><small>Une cible donnée par ton kiné ou ton coach, par exemple.</small></span></button>
        </div>
        ${z.cible === "perso" ? `<div class="rr-perso">
          <label class="field"><span>De 1 :</span><input type="text" inputmode="decimal" data-low value="${String(z.cible_bas).replace(".", ",")}" aria-label="Borne basse de la cible"></label>
          <label class="field"><span>à 1 :</span><input type="text" inputmode="decimal" data-high value="${String(z.cible_haut).replace(".", ",")}" aria-label="Borne haute de la cible"></label>
          <span class="hint" data-perso-msg></span></div>` : ""}
        <div class="rr-scale" aria-hidden="true">${scale(t)}</div>
        <ul class="rr-tips">
          <li>${icon("check")}<span>Les exercices de la chaîne postérieure en premier, quand tu es frais : pont fessier, soulevé de terre roumain, rowing.</span></li>
          <li>${icon("check")}<span>Pour corriger un déséquilibre, ajoute des séries du côté en retard plutôt que d'en retirer de l'autre.</span></li>
          <li>${icon("check")}<span>On juge sur 3 ou 4 semaines : une séance seule peut pencher d'un côté sans souci.</span></li>
          <li>${icon("info")}<span>Une douleur, une blessure qui revient ? Règle la cible avec ton kiné ou ton coach.</span></li>
        </ul>
      </div>

      <div class="rr-block">
        <h3>Niveau</h3>
        <div class="segmented rr-levels" role="radiogroup" aria-label="Niveau">${opts.niveaux.map((n) => `<button type="button" role="radio" data-level="${n.cle}" aria-checked="${z.niveau === n.cle}">${F.escape(n.libelle)}</button>`).join("")}</div>
        <p class="hint">${F.escape(level?.texte || "")} Le nombre de séries proposé quand tu ajoutes un exercice dans l'Atelier, et celui des séances toutes faites.</p>
      </div>

      <div class="rr-block">
        <h3>Matériel à disposition</h3>
        <div data-gear-picker></div>
        <p class="hint">Le même choix que « Mon matériel » dans l'Atelier : les exercices conseillés, le catalogue et les séances proposées passent par ce matériel.</p>
      </div>

      <div class="rr-block">
        <h3>À éviter</h3>
        <div data-limits></div>
      </div>

      <div class="rr-block">
        <h3>Couleurs de la carte du corps</h3>
        <div class="zc-choices rr-colors" role="radiogroup" aria-label="Dégradé de la carte du corps">
          ${(opts.couleurs_carte || []).map((c) => `<button type="button" role="radio" class="zc-choice" data-bmc="${c.cle}" aria-checked="${(z.couleurs_carte?.style || "bleu") === c.cle}">
            <span class="rr-grad">${gradient(c.cle)}</span><span><b>${F.escape(c.libelle)}</b></span></button>`).join("")}
        </div>
        ${z.couleurs_carte?.style === "perso" ? `<div class="rr-perso-colors">
          <label class="ap-pick"><input type="color" data-bmc-low value="${z.couleurs_carte.perso[0]}"><span>Peu travaillé</span></label>
          <label class="ap-pick"><input type="color" data-bmc-high value="${z.couleurs_carte.perso[1]}"><span>Beaucoup travaillé</span></label></div>` : ""}
        <div class="rr-bm-preview">${bodyMap(SAMPLE, LABELS)}${legend()}</div>
        <p class="hint">Du muscle peu travaillé au plus travaillé, sur la tuile « Renfo : muscles travaillés » et dans l'Atelier. En thème sombre, le plus travaillé est le plus lumineux.</p>
      </div>

      <div class="rr-block">
        <h3>Mes séances composées</h3>
        <div class="form-grid rr-defaults">
          <label class="field"><span>Récupération entre les séries</span><select data-rest>${RESTS.map((r) => `<option value="${r}" ${z.recup_s === r ? "selected" : ""}>${r} s</option>`).join("")}</select></label>
        </div>
        <div class="rr-checks">
          <label class="check"><input type="checkbox" data-warm ${z.echauffement ? "checked" : ""}>Échauffement de 5 min au début</label>
          <label class="check"><input type="checkbox" data-stretch ${z.etirements ? "checked" : ""}>Étirements de 5 min à la fin</label>
        </div>
        <p class="co-lbl rr-days-lbl">Mes jours de renfo</p>
        <div class="rr-days" role="group" aria-label="Jours de renfo">${DAYS.map((d, i) => `<button type="button" class="rr-day" data-rday="${i + 1}" aria-pressed="${z.jours.includes(i + 1)}" title="${F.escape(opts.jours[i] || "")}">${d}</button>`).join("")}</div>
        <p class="hint">Ce qu'une nouvelle séance de renfo reprend dans l'Atelier ; la date proposée pour l'envoyer sur ta montre est ton prochain jour de renfo.</p>
      </div>`;
  }

  // L'échelle de la tuile « équilibre » : la part des séries faites derrière, la bande de la cible en couleur
  function scale(t) {
    const part = (x) => (x / (1 + x)) * 100;
    const ticks = [[0.5, "1 : 0,5"], [1, "1 : 1"], [2, "1 : 2"], [4, "1 : 4"]];
    return `<div class="rr-bar"><i class="rr-band" style="left:${part(t.bas)}%;width:${part(t.haut) - part(t.bas)}%"></i>
      <i class="rr-aim" style="left:${part(t.vise ?? (t.bas + t.haut) / 2)}%"></i></div>
      <div class="rr-ticks">${ticks.map(([x, l]) => `<span style="left:${part(x)}%">${l}</span>`).join("")}</div>
      <div class="rr-ends"><span>tout devant</span><span>tout derrière</span></div>`;
  }

  const changed = () => { touched.any = true; };
  function mountGear() {
    gearPicker(box.querySelector("[data-gear-picker]"), opts, z.materiel, (gear) => { z.materiel = gear; changed(); });
    limitsPicker(box.querySelector("[data-limits]"), opts, z, (limits) => { z.eviter = limits.eviter; z.exclus = limits.exclus; changed(); });
  }
  box.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.goal) z.objectif_semaine = Math.max(0, Math.min(7, z.objectif_semaine + Number(b.dataset.goal)));
    else if (b.dataset.target) z.cible = b.dataset.target;
    else if (b.dataset.level) z.niveau = b.dataset.level;
    else if (b.dataset.rday) {
      const d = Number(b.dataset.rday);
      z.jours = z.jours.includes(d) ? z.jours.filter((x) => x !== d) : [...z.jours, d].sort();
    } else if (b.dataset.bmc) {
      const style = b.dataset.bmc;
      const pairs = pairsOf(z.couleurs_carte) || BODY_COLORS.rouge;
      z.couleurs_carte = style === "bleu" ? null : style === "perso" ? { style, perso: z.couleurs_carte?.perso || [...pairs.light] } : { style };
      applyBodyColors(z.couleurs_carte);
    } else return;
    changed();
    render();
    mountGear();
  });
  box.addEventListener("change", (e) => {
    const t = e.target;
    if (t.closest("[data-gear-picker], [data-limits]")) return;
    if (t.matches("[data-rest]")) z.recup_s = Number(t.value);
    else if (t.matches("[data-warm]")) z.echauffement = t.checked;
    else if (t.matches("[data-stretch]")) z.etirements = t.checked;
    else return;
    changed();
  });
  box.addEventListener("input", (e) => {
    if (e.target.matches("[data-bmc-low], [data-bmc-high]")) {
      z.couleurs_carte = { style: "perso", perso: [box.querySelector("[data-bmc-low]").value, box.querySelector("[data-bmc-high]").value] };
      applyBodyColors(z.couleurs_carte);
      box.querySelector('[data-bmc="perso"] .rr-grad').innerHTML = gradient("perso");
      changed();
      return;
    }
    if (!e.target.matches("[data-low], [data-high]")) return;
    const low = num(box.querySelector("[data-low]").value);
    const high = num(box.querySelector("[data-high]").value);
    const msg = box.querySelector("[data-perso-msg]");
    if (low == null || high == null || low < 0.5 || high > 4 || low >= high) {
      msg.textContent = "De 1 : 0,5 à 1 : 4, la borne basse avant la haute.";
      return;
    }
    msg.textContent = "";
    z.cible_bas = low;
    z.cible_haut = high;
    changed();
    box.querySelector(".rr-scale").innerHTML = scale(current());
    box.querySelector('[data-target="perso"] .rr-range').textContent = targetText(current());
  });
  // Le dégradé d'un choix, en petits pavés (couleurs du thème affiché)
  function gradient(style) {
    const dark = document.documentElement.dataset.theme === "dark"
      || (!document.documentElement.dataset.theme && matchMedia("(prefers-color-scheme: dark)").matches);
    const pairs = style === "perso" ? pairsOf(z.couleurs_carte?.style === "perso" ? z.couleurs_carte : { style: "rouge" }) : BODY_COLORS[style];
    const colors = pairs ? steps(dark ? pairs.dark : pairs.light) : [1, 2, 3, 4].map((i) => `var(--seq-${i})`);
    return colors.map((c) => `<i style="background:${c}"></i>`).join("");
  }

  render();
  mountGear();
  applyBodyColors(z.couleurs_carte);
  return { value };
}

// L'aperçu de la carte : une séance type, du peu au beaucoup travaillé
const SAMPLE = { fessiers: 6, ischios: 4.5, quadriceps: 3, mollets: 3, tibias: 1, abdos: 2, lombaires: 1.5, epaules: 1, dorsaux: 2.5, obliques: 1 };
const LABELS = { fessiers: "Fessiers", ischios: "Ischio-jambiers", quadriceps: "Quadriceps", mollets: "Mollets", tibias: "Tibias", abdos: "Abdominaux",
  lombaires: "Lombaires", epaules: "Épaules", dorsaux: "Dorsaux", obliques: "Obliques" };
