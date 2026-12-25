// Tutoriels en images : les étapes à gauche, la capture annotée de l'étape choisie à droite (repères rouges
// numérotés), « Précédent / Suivant » sous l'image, et l'image en grand au clic. Les captures viennent de Garmin
// Connect (static/img/tuto) ; les données personnelles y sont masquées.
import * as F from "./format.js";
import { icon } from "./icons.js";

const IMG = "/static/img/tuto/";
export const KEY_PAGE = "https://connect.garmin.com/app/settings/personalApiToken";

/** La clé de l'API personnelle de Garmin : de Garmin Connect jusqu'au champ de Foulée. */
export const KEY_STEPS = [
  { img: "cle-1-menu.png", titre: "Ouvre les paramètres de Garmin Connect",
    texte: `Sur un ordinateur, connecte-toi à <a href="https://connect.garmin.com/" target="_blank" rel="noopener">connect.garmin.com</a>. Clique sur ta photo, en haut à droite <span class="tuto-n">1</span>, puis sur « Paramètres » <span class="tuto-n">2</span>.` },
  { img: "cle-2-parametres.png", titre: "Choisis « Clé API personnelle »",
    texte: `Dans la liste des paramètres, clique sur « Clé API personnelle » <span class="tuto-n">3</span>. Raccourci : <a href="${KEY_PAGE}" target="_blank" rel="noopener">ouvrir directement cette page</a>.` },
  { img: "cle-3-creer.png", titre: "Crée une clé",
    texte: `Clique sur « Créer une clé » <span class="tuto-n">4</span>.` },
  { img: "cle-4-conditions.png", titre: "Accepte les conditions de Garmin",
    texte: `Garmin rappelle que la clé est à toi seul : ne la donne à personne. Clique sur « Accepter » <span class="tuto-n">5</span>.` },
  { img: "cle-5-duree.png", titre: "Choisis sa durée",
    texte: `Prends « 1 an » <span class="tuto-n">6</span> : tu n'auras pas à revenir avant longtemps. Puis « Créer » <span class="tuto-n">7</span>.` },
  { img: "cle-6-copier.png", titre: "Copie la clé",
    texte: `Clique sur « Copier » <span class="tuto-n">8</span> : Garmin ne la montrera plus jamais. Reviens ici et colle-la dans le champ juste en dessous (Ctrl+V), puis « Tester et enregistrer ».` },
  { img: "cle-7-active.png", titre: "C'est fait",
    texte: `Chez Garmin, ta clé est « Actif ». Pour en changer un jour : « Supprimer », puis crée-en une nouvelle (l'ancienne cesse aussitôt de marcher) et colle-la dans Foulée.` },
];

/** La liaison de la montre (API officielle de Garmin) : les pages que Garmin ouvre. */
export const WATCH_STEPS = [
  { img: "montre-1-partage.png", titre: "Laisse tout activé",
    texte: `Après « Relier ma montre Garmin », Garmin ouvre sa page (connecte-toi si besoin). Laisse tous les interrupteurs activés <span class="tuto-n">1</span> : tes séances et ta santé arrivent dans Foulée, et les séances de l'Atelier ou de ton coach partent sur ta montre. Puis « Save » <span class="tuto-n">2</span>.<br><span class="hint">« Unverified app » : normal, Foulée est l'outil du club, pas une appli du commerce vérifiée par Garmin.</span>` },
  { img: "montre-2-accepter.png", titre: "Accepte",
    texte: `Garmin te demande si tu acceptes de partager tes données avec Foulée : « Accepter » <span class="tuto-n">3</span>.` },
  { img: "montre-3-relie.png", titre: "Reviens dans Foulée",
    texte: `Cette page confirme la liaison : ferme-la et reviens sur l'onglet de Foulée, la suite s'affiche toute seule.` },
];

/** Le lien de publication du calendrier Garmin Connect. */
export const CALENDAR_PAGE = "https://connect.garmin.com/app/calendar";
export const CALENDAR_STEPS = [
  { img: "cal-1-menu.png", titre: "Publie ton calendrier",
    texte: `Sur un ordinateur, ouvre <a href="${CALENDAR_PAGE}" target="_blank" rel="noopener">ton calendrier Garmin Connect</a>. Clique sur les trois points <span class="tuto-n">1</span>, puis sur « Publier le calendrier » <span class="tuto-n">2</span>.` },
  { img: "cal-2-lien.png", titre: "Copie l'adresse",
    texte: `Garmin affiche l'adresse de ton calendrier <span class="tuto-n">3</span>. Copie-la en entier (clic dans le cadre, Ctrl+A puis Ctrl+C), reviens ici et colle-la dans le champ juste en dessous.` },
];

/** Le tutoriel (HTML) ; ``open`` : déplié d'office (mise en route), sinon replié sous son titre. Le texte d'une étape
 *  reste hors de son bouton : dans un bouton, Firefox n'ouvre pas les liens. */
export function tutorial(steps, { title, open = true } = {}) {
  return `<details class="tuto" ${open ? "open" : ""} data-tuto>
    <summary>${icon("info")}<span>${F.escape(title)}</span><small>${steps.length} étapes en images</small></summary>
    <div class="tuto-grid">
      <ol class="tuto-steps">${steps.map((s, i) => `<li><div class="tuto-step${i === 0 ? " now" : ""}" data-tuto-step="${i}">
        <span class="tuto-num">${i + 1}</span><span><button type="button" class="tuto-title" aria-current="${i === 0}">${F.escape(s.titre)}</button><span class="tuto-text">${s.texte}</span></span></div></li>`).join("")}</ol>
      <figure class="tuto-fig">
        <button type="button" class="tuto-zoom" data-tuto-zoom title="Voir en grand"><img data-img src="${IMG}${steps[0].img}" alt="${F.escape(steps[0].titre)}" loading="lazy"></button>
        <figcaption><button class="btn btn-ghost icon-btn" type="button" data-tuto-prev aria-label="Étape précédente" disabled>${icon("left")}</button>
          <span data-count>1 / ${steps.length}</span>
          <button class="btn btn-ghost icon-btn" type="button" data-tuto-next aria-label="Étape suivante">${icon("right")}</button></figcaption>
      </figure>
    </div></details>`;
}

/** Branche les tutoriels d'un bloc : choix de l'étape, précédent / suivant, image en grand. */
export function wireTutorials(root, steps) {
  root.querySelectorAll("[data-tuto]").forEach((box) => {
    let current = 0;
    const img = box.querySelector("[data-img]");
    const go = (i) => {
      current = Math.max(0, Math.min(steps.length - 1, i));
      img.src = IMG + steps[current].img;
      img.alt = steps[current].titre;
      box.querySelectorAll("[data-tuto-step]").forEach((b) => {
        const on = Number(b.dataset.tutoStep) === current;
        b.classList.toggle("now", on);
        b.querySelector(".tuto-title").setAttribute("aria-current", String(on));
      });
      box.querySelector("[data-count]").textContent = `${current + 1} / ${steps.length}`;
      box.querySelector("[data-tuto-prev]").disabled = current === 0;
      box.querySelector("[data-tuto-next]").disabled = current === steps.length - 1;
    };
    box.addEventListener("click", (e) => {
      if (e.target.closest("a")) return;  // les liens des étapes s'ouvrent normalement
      const step = e.target.closest("[data-tuto-step]");
      if (step) go(Number(step.dataset.tutoStep));
      if (e.target.closest("[data-tuto-prev]")) go(current - 1);
      if (e.target.closest("[data-tuto-next]")) go(current + 1);
      if (e.target.closest("[data-tuto-zoom]")) zoom(steps[current]);
    });
  });
}

function zoom(step) {
  const dialog = document.createElement("dialog");
  dialog.className = "tuto-big";
  dialog.innerHTML = `<form method="dialog"><button class="btn btn-ghost icon-btn" aria-label="Fermer">${icon("close")}</button></form>
    <img src="${IMG}${step.img}" alt="${F.escape(step.titre)}"><p>${F.escape(step.titre)}</p>`;
  document.body.appendChild(dialog);
  dialog.addEventListener("close", () => dialog.remove());
  dialog.addEventListener("click", (e) => { if (e.target === dialog) dialog.close(); });
  dialog.showModal();
}
