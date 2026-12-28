// Délier une montre : la même question partout. Délier coupe le fil et rien d'autre : une erreur se répare en la reliant. Effacer ce
// qu'elle a laissé se coche à part, tout de suite ou plus tard, et se tape : ça, ça ne se défait pas.
import * as api from "./api.js";
import { openDialog } from "./fenetres.js";
import * as F from "./format.js";
import { icon } from "./icons.js";

const WORD = "EFFACER";
const GARMIN = "/api/en-ligne/garmin", COROS = "/api/en-ligne/coros";

/** « 412 séances depuis le 12 mars 2023 » ; sans séance, « 40 journées ». */
const leftText = (left) => F.escape(left.seances
  ? `${F.count(left.seances, "séance")} depuis le ${F.dateLong(left.depuis, { weekday: false, year: true })}` : F.count(left.jours, "journée"));

/** Ce que la montre a laissé, une fois déliée (ou son accord retiré) : toujours là, et de quoi l'effacer. Vide s'il n'y a rien. */
export const leftHTML = (nom, left, next = "") => (left ? `<div class="watch-left"><p class="computed">${icon("info")}<span><b>Ce qui vient de ta ${nom} est toujours là</b> : ${leftText(left)}.${next ? ` ${next}` : ""}</span></p>
    <button class="btn btn-ghost btn-small" type="button" data-erase-left>${icon("trash")}L'effacer de Foulée</button></div>` : "");

/** ``left`` : ce qu'elle a laissé (rien : rien à effacer) ; ``key`` : il garde une clé API, qui lit chez Garmin sans la montre ;
 *  ``only`` : on vient pour effacer, pas pour délier. Rend { effacer, cle }, ou null si on annule. */
function question({ nom, title, text, ok, left, key = false, only = false }) {
  return new Promise((resolve) => {
    const dialog = openDialog(`<form class="dlg dlg-ask" method="dialog">
      <div class="dlg-head"><h2>${title}</h2>${text ? `<p>${text}</p>` : ""}</div>
      ${left || key ? `<div class="dlg-body">
        ${key && !only ? `<label class="co-check"><input type="checkbox" data-key><span><b>Retirer aussi ma clé API.</b> Sinon, Foulée continue de lire tes données chez Garmin avec elle.</span></label>` : ""}
        ${left && !only ? `<label class="co-check"><input type="checkbox" data-erase><span><b>Effacer aussi ce qui vient de ma ${nom}.</b> Tu pourras aussi le faire plus tard.</span></label>` : ""}
        ${left ? `<div class="dlg-sure" data-sure ${only ? "" : "hidden"}><p class="dlg-erase"><b>${leftText(left)}</b> : tout s'en va, avec les courbes, tes ressentis, tes nuits et tes mesures. Ça ne se défait pas.
          Tes parcours, ton plan, tes objectifs et tes réglages restent.${only && key ? " Ta clé API est retirée aussi : elle ferait tout revenir." : ""}</p>
          <label class="field"><span>Pour confirmer, tape ${WORD}</span><input type="text" autocomplete="off" autocapitalize="characters" spellcheck="false" data-word></label></div>` : ""}</div>` : ""}
      <div class="dlg-foot"><button class="btn" value="cancel" type="button" data-cancel>Annuler</button><button class="btn btn-primary" value="ok" type="submit" data-ok>${ok}</button></div>
    </form>`);
    const $ = (selector) => dialog.querySelector(selector);
    const erase = $("[data-erase]"), keyBox = $("[data-key]"), word = $("[data-word]"), go = $("[data-ok]");
    let keyWanted = false;
    const erasing = () => only || Boolean(erase?.checked);
    const paint = () => { go.disabled = erasing() && word.value.trim().toUpperCase() !== WORD; };
    keyBox?.addEventListener("change", () => { keyWanted = keyBox.checked; });
    erase?.addEventListener("change", () => {
      $("[data-sure]").hidden = !erase.checked;
      go.textContent = erase.checked ? `${ok} et effacer` : ok;
      if (keyBox) { keyBox.disabled = erase.checked; keyBox.checked = erase.checked || keyWanted; }   // gardée, elle ferait tout revenir
      if (erase.checked) word.focus();
      paint();
    });
    word?.addEventListener("input", paint);
    paint();
    $("[data-cancel]").addEventListener("click", () => dialog.close());
    (only ? word : $("[data-cancel]")).focus();        // « Entrée » par réflexe ne délie rien
    dialog.addEventListener("close", () => resolve(dialog.returnValue === "ok" ? { effacer: erasing(), cle: Boolean(keyBox?.checked) } : null));
  });
}

/** Le geste, une fois la question répondue. Vrai s'il est fait. */
async function act(choice, run, toast, done, erased) {
  if (!choice) return false;
  const slow = choice.effacer ? setTimeout(() => toast("J'efface, un instant…"), 800) : 0;   // des années de séances : quelques secondes
  try { await run(choice); } catch (err) { toast(err.message, { error: true }); return false; } finally { clearTimeout(slow); }
  toast(choice.effacer ? erased : done);
  return true;
}

/** Ce que le serveur dit de sa montre Garmin ; rien si Foulée est injoignable (c'est dit, et la question ne s'ouvre pas). */
async function myGarmin(toast) {
  try { return (await api.get("/api/en-ligne/moi", null, { fresh: true })).garmin; } catch (err) { toast(err.message, { error: true }); return null; }
}
const flags = (choice) => `effacer=${Number(choice.effacer)}&cle=${Number(choice.cle)}`;

/** « Délier ma montre Garmin », d'où qu'on la délie. */
export async function leaveGarmin(toast) {
  const g = await myGarmin(toast);
  if (!g) return false;
  return act(await question({ nom: "montre Garmin", ok: "Délier", left: g.reste, key: g.cle, title: "Délier ta montre Garmin ?",
    text: "Garmin n'enverra plus rien à Foulée, et tes séances ne partiront plus sur ta montre. Tout ce qui est déjà dans Foulée y reste, et la suite reprend dès que tu la relies." }),
  (choice) => api.del(`${GARMIN}?${flags(choice)}`), toast, "Montre déliée. Tout ce qui est déjà dans Foulée y reste.", "Montre déliée, et ses données sont effacées.");
}

/** « Recevoir mes données Garmin », décoché. */
export async function stopGarmin(toast) {
  const g = await myGarmin(toast);
  if (!g) return false;
  return act(await question({ nom: "montre Garmin", ok: "Ne plus recevoir", left: g.reste, key: g.cle, title: "Ne plus recevoir tes données Garmin ?",
    text: "Tes prochaines séances et tes nuits n'arriveront plus dans Foulée. Ta montre reste reliée : tu peux toujours y envoyer tes séances. Tout ce qui est déjà dans Foulée y reste." }),
  (choice) => api.put(`${GARMIN}/donnees`, { accepte: false, effacer: choice.effacer, cle: choice.cle }), toast,
  "Réception arrêtée. Tout ce qui est déjà dans Foulée y reste.", "Réception arrêtée, et les données de ta montre sont effacées.");
}

/** Ce qu'elle a laissé, effacé après coup. Une montre encore reliée (il a juste retiré son accord) le reste. */
export async function eraseGarmin(toast) {
  const g = await myGarmin(toast);
  if (!g) return false;
  return act(await question({ nom: "montre Garmin", ok: "Effacer", left: g.reste, key: g.cle, only: true, title: "Effacer ce qui vient de ta montre Garmin ?" }),
    () => (g.relie ? api.put(`${GARMIN}/donnees`, { accepte: false, effacer: true }) : api.del(`${GARMIN}?effacer=1`)), toast, "", "C'est effacé.");
}

/** ``c`` : ce que le serveur dit de sa montre COROS. */
export async function leaveCoros(c, toast) {
  return act(await question({ nom: "montre COROS", ok: "Délier", left: c.reste, title: "Délier ton compte COROS ?",
    text: `${c.historique ? "Foulée ne lira plus rien chez COROS." : "Foulée ne lira plus rien chez COROS et n'y enverra plus de séance. Celles à venir quittent le calendrier de Foulée, et restent dans ton calendrier COROS."} Tout ce qui est déjà dans Foulée y reste.` }),
  (choice) => api.del(`${COROS}?effacer=${Number(choice.effacer)}`), toast, "Compte COROS délié. Tout ce qui est déjà dans Foulée y reste.",
  "Compte COROS délié, et ses données sont effacées.");
}

export async function eraseCoros(c, toast) {
  return act(await question({ nom: "montre COROS", ok: "Effacer", left: c.reste, only: true, title: "Effacer ce qui vient de ta montre COROS ?" }),
    () => api.del(`${COROS}?effacer=1`), toast, "", "C'est effacé.");
}
