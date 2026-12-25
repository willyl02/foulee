// Réglages → Connexions → Mon compte : emporter ses données, ou supprimer son compte (Foulée en ligne). Les deux se
// proposent au même endroit : avant de partir, on emporte ce qui est à soi.
import * as api from "./api.js";
import * as F from "./format.js";
import { openDialog } from "./fenetres.js";
import { icon } from "./icons.js";

const FILE = "/api/en-ligne/mes-donnees.zip";

/** « 412 séances, 38 jours de mesures et 1 parcours » : ce que le fichier contient, sans les zéros. */
export function contents(d) {
  const parts = [[d.seances, "séance"], [d.jours, "jour de mesures", "jours de mesures"], [d.parcours, "parcours", "parcours"], [d.messages, "message"]]
    .filter(([n]) => n).map(([n, one, many]) => F.count(n, one, many).replace(" ", "\u00a0"));   // « 5 » ne reste pas seul en bout de ligne
  if (!parts.length) return "Pour l'instant, il n'y a que tes réglages et la fiche de ton compte.";
  return `Dedans : ${parts.length > 1 ? `${parts.slice(0, -1).join(", ")} et ${parts.at(-1)}` : parts[0]}, tes réglages et la fiche de ton compte.`;
}

/** « 412 fichiers, jusqu'à 190 Mo » : le .zip sera plus léger, mais mieux vaut le savoir avant, sur un téléphone. */
export const weight = (d) => [d.fichiers ? F.count(d.fichiers, "fichier") : "", d.poids > 1e6 ? `jusqu'à ${F.int(d.poids / 1e6)} Mo` : "moins de 1 Mo"].filter(Boolean).join(", ");

export function downloadData({ toast }) {
  const dialog = openDialog(`<form class="dlg dlg-ask" method="dialog">
    <div class="dlg-head"><h2>Télécharger mes données</h2><p>Un fichier .zip à toi, qui s'ouvre sans Foulée : tes séances et tes mesures en tableaux pour Excel, tes parcours en GPX, tes messages et tes réglages.</p></div>
    <div class="dlg-body"><p data-what class="hint">Lecture de ton compte…</p>
      <label class="check" data-more hidden><input type="checkbox" data-full><span>Avec les fichiers de ma montre et les réponses de Garmin <small class="hint" data-weight></small></span></label>
      <p class="computed info">${icon("lock")}<span>Il contient tes données de santé : garde-le pour toi.</span></p></div>
    <div class="dlg-foot"><button class="btn" value="cancel" type="submit">Annuler</button><a class="btn btn-primary" href="${FILE}" download data-get>${icon("download")}Télécharger</a></div>
  </form>`);
  const get = dialog.querySelector("[data-get]");
  api.get("/api/en-ligne/mes-donnees", null, { fresh: true }).then((d) => {
    dialog.querySelector("[data-what]").textContent = contents(d);
    dialog.querySelector("[data-more]").hidden = !d.poids;
    dialog.querySelector("[data-weight]").textContent = `(${weight(d)})`;
  }).catch((err) => { dialog.querySelector("[data-what]").textContent = err.message; });
  dialog.querySelector("[data-full]").addEventListener("change", (e) => { get.href = e.target.checked ? `${FILE}?complet=1` : FILE; });
  get.addEventListener("click", () => {
    toast("Ton fichier se prépare : il arrive dans tes téléchargements.");
    setTimeout(() => dialog.close(), 300);             // le lien d'abord, la fenêtre ensuite
  });
}

/** Ce qui va se passer, et quand (HTML) : aujourd'hui, le jour où tout s'efface, et d'ici là. */
export function leavingSteps(d) {
  const now = ["Ton compte se ferme, sur tous tes appareils."];
  if (d.coach) now.push(`Foulée prévient ${F.escape(d.coach)}, qui ne voit plus rien de toi.`);
  if (d.eleves) now.push(d.eleves > 1 ? `Foulée prévient tes ${d.eleves} élèves, qui gardent leur compte.` : "Foulée prévient ton élève, qui garde son compte.");
  if (d.claude) now.push("Claude n'y a plus accès.");
  return `<ul class="leave-steps">
    <li><b>Tout de suite</b><span>${now.join(" ")}</span></li>
    <li><b>D'ici au ${F.escape(F.dateIn(d.efface_le))}</b><span>Tu peux changer d'avis : reconnecte-toi, choisis « Le garder », et tu retrouves tout.</span></li>
    <li><b>Ensuite</b><span>Tout s'efface : tes séances, ton sommeil, tes parcours, tes messages, tes réglages et le lien avec ta montre. Ça ne se défait pas.</span></li></ul>`;
}

export async function deleteAccount({ toast }) {
  let d;
  try { d = await api.get("/api/en-ligne/compte/depart", null, { fresh: true }); } catch (err) { toast(err.message, { error: true }); return; }
  if (!d.possible) {
    openDialog(`<form class="dlg dlg-ask" method="dialog"><div class="dlg-head"><h2>Tu ne peux pas supprimer ton compte</h2><p>${F.escape(d.raison)}</p></div>
      <div class="dlg-foot"><button class="btn btn-primary" type="submit">D'accord</button></div></form>`);
    return;
  }
  const dialog = openDialog(`<form class="dlg dlg-ask" novalidate>
    <div class="dlg-head"><h2>Supprimer mon compte ?</h2></div>
    <div class="dlg-body">${leavingSteps(d)}
      <button class="btn btn-small" type="button" data-take autofocus>${icon("download")}Télécharger mes données d'abord</button>
      <label class="field leave-pass"><span>Ton mot de passe, pour confirmer</span><input type="password" name="mot_de_passe" autocomplete="current-password"></label>
      <p class="leave-wrong" role="alert" data-wrong hidden></p></div>
    <div class="dlg-foot"><button class="btn" type="button" data-cancel>Annuler</button><button class="btn btn-danger" type="submit">${icon("trash")}Supprimer mon compte</button></div>
  </form>`);
  const form = dialog.querySelector("form"), wrong = dialog.querySelector("[data-wrong]"), input = form.elements.mot_de_passe;
  const say = (text) => { wrong.textContent = text; wrong.hidden = !text; };
  dialog.querySelector("[data-cancel]").addEventListener("click", () => dialog.close());
  dialog.querySelector("[data-take]").addEventListener("click", () => downloadData({ toast }));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!input.value) { say("Tape ton mot de passe."); input.focus(); return; }
    const button = form.querySelector("[type=submit]");
    button.disabled = true;
    try {
      const done = await api.post("/api/en-ligne/compte/supprimer", { mot_de_passe: input.value });
      dialog.addEventListener("close", () => { location.href = "/deconnexion"; });   // plus rien ne marche derrière cette fenêtre
      form.innerHTML = `<div class="dlg-head"><h2>Ton compte est fermé</h2>
          <p>Tout s'efface le <b>${F.escape(F.dateIn(done.efface_le))}</b>. D'ici là, reconnecte-toi si tu veux le garder.</p>
          <p>${done.courriel ? `Un e-mail te le rappelle, à ${F.escape(done.courriel)}.` : "Note bien la date : sans adresse e-mail confirmée, Foulée ne pourra pas te la rappeler."}</p></div>
        <div class="dlg-foot"><button class="btn btn-primary" type="button" data-leave>Quitter</button></div>`;
      form.querySelector("[data-leave]").addEventListener("click", () => dialog.close());
      form.querySelector("[data-leave]").focus();
    } catch (err) { say(err.message); input.select(); button.disabled = false; }
  });
}
