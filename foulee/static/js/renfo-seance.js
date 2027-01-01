// « Ma séance de renfo » : la séance proposée d'après les exercices conseillés pour rééquilibrer, à reprendre dans
// l'Atelier (composer, garder, envoyer sur la montre ou en fichier .fit : voir atelier.js).

import { escape } from "./format.js";
import { icon } from "./icons.js";

const clone = (x) => JSON.parse(JSON.stringify(x));
const blank = () => ({ id: "", titre: "", consigne: "", echauffement: true, etirements: true, exercices: [] });

/** La séance proposée d'après les familles à rééquilibrer : le premier exercice (le plus simple) de chacune. */
export function presetFrom(compenser) {
  const fams = compenser?.familles || [];
  if (!fams.length) return null;
  const side = compenser.cote === "avant" ? "avant" : "arrière";
  return {
    ...blank(),
    titre: `Renfo rééquilibrage ${side}`,
    consigne: "Qualité d'exécution avant le nombre de répétitions.",
    exercices: fams.flatMap((f) => f.exercices.slice(0, 2)).slice(0, 5).map((e) => fromLibrary(e)),
  };
}

function fromLibrary(e) {
  const m = /^\s*(\d+)\s*[×x]\s*(.+)$/.exec(e.dosage || "");
  return { nom: e.nom, series: e.series || (m ? Number(m[1]) : 3), reps: e.reps || (m ? m[2] : ""), recup_s: /\bs$/.test(e.reps || "") ? 30 : 45 };
}

const shown = new Map();     // les séances affichées avec leur bouton, pour retrouver la bonne au clic

/** « Éditer dans l'Atelier », sur une séance de renfo prévue (calendrier, Accueil). Pas sur celle d'un coach : elle est à lui. */
export function editButton(p) {
  if (!p.renfo?.exercices?.length || p.coach || p.coach_id || p.origine === "coach") return "";
  shown.set(String(p.id), p);
  return `<button type="button" class="btn btn-small btn-ghost rs-editer" data-renfo-edit="${escape(String(p.id))}">${icon("edit")}Éditer dans l'Atelier</button>`;
}
if (typeof document !== "undefined") {
  document.addEventListener("click", (e) => {
    const p = shown.get(e.target.closest?.("[data-renfo-edit]")?.dataset.renfoEdit);
    if (!p) return;
    const session = Object.fromEntries(Object.entries(p.renfo).filter(([, v]) => v != null));
    openInAtelier({ ...session, titre: p.titre, date: p.date, reprise: true });
  });
}

let pending = null;

/** Ouvre l'Atelier sur l'onglet Renfo, avec une séance déjà composée (pas encore gardée) ou sur mes séances. */
export function openInAtelier(preset = null) {
  pending = preset ? clone(preset) : null;
  location.hash = "#/atelier?onglet=renfo";
}

/** La séance laissée par openInAtelier (une seule fois). */
export function takePending() {
  const out = pending;
  pending = null;
  return out;
}
