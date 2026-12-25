// Les fenêtres de Foulée : une question, un texte à donner, un geste qui efface tout. Les mêmes partout, à la place de
// celles du navigateur (« app.foulee-coach.com indique… »), qui ne disent ni ce qui se passe ni sur quoi on clique.
import { escape } from "./format.js";

/** Une fenêtre au-dessus de la page ; un clic à côté, Échap ou « Précédent » la ferment. */
export function openDialog(inner) {
  const tpl = document.createElement("template");
  tpl.innerHTML = `<dialog>${inner}</dialog>`;
  const dialog = tpl.content.firstElementChild;
  document.body.appendChild(dialog);
  const leave = () => dialog.close();       // « Précédent » sur un téléphone : la fenêtre part avec sa page
  window.addEventListener("hashchange", leave);
  dialog.addEventListener("close", () => { window.removeEventListener("hashchange", leave); dialog.remove(); });
  dialog.addEventListener("click", (e) => { if (e.target === dialog) dialog.close(); });
  dialog.showModal();
  return dialog;
}

/** Une question à deux boutons : vrai si on a choisi ``okLabel``. */
export function confirm(title, text, okLabel = "Confirmer", noLabel = "Annuler") {
  return new Promise((resolve) => {
    const dialog = openDialog(`<form class="dlg dlg-ask" method="dialog">
      <div class="dlg-head"><h2>${escape(title)}</h2>${text ? `<p>${escape(text)}</p>` : ""}</div>
      <div class="dlg-foot"><button class="btn" value="cancel" type="submit">${escape(noLabel)}</button><button class="btn btn-primary" value="ok" type="submit">${escape(okLabel)}</button></div>
    </form>`);
    dialog.addEventListener("close", () => resolve(dialog.returnValue === "ok"));
  });
}

/** La même, écrite d'un trait : « Retirer ce modèle ? Les séances déjà proposées ne changent pas. » La question en
 *  titre, ce qu'elle entraîne dessous. */
export function ask(question, okLabel) {
  const end = question.indexOf("? ");
  return end < 0 ? confirm(question, "", okLabel) : confirm(question.slice(0, end + 1), question.slice(end + 2), okLabel);
}

/** Un texte à donner (le nom d'une copie…) : ce qui est écrit, ou null si on annule. */
export function askText(title, { text = "", value = "", okLabel = "Enregistrer", max = 80 } = {}) {
  return new Promise((resolve) => {
    const dialog = openDialog(`<form class="dlg dlg-ask" method="dialog">
      <div class="dlg-head"><h2>${escape(title)}</h2>${text ? `<p>${escape(text)}</p>` : ""}</div>
      <div class="dlg-body"><input type="text" maxlength="${max}" value="${escape(value)}" aria-label="${escape(title)}" autocomplete="off"></div>
      <div class="dlg-foot"><button class="btn" value="cancel" type="button" data-cancel>Annuler</button><button class="btn btn-primary" value="ok" type="submit">${escape(okLabel)}</button></div>
    </form>`);
    const input = dialog.querySelector("input");
    input.focus();
    input.select();
    dialog.querySelector("[data-cancel]").addEventListener("click", () => dialog.close());
    dialog.addEventListener("close", () => resolve(dialog.returnValue === "ok" && input.value.trim() ? input.value.trim() : null));
  });
}

/** Un geste qui efface tout l'espace en ligne : il faut taper EFFACER, un clic par erreur ne suffit pas. */
export function askErase(question) {
  const end = question.indexOf("? ");
  const [title, rest] = end < 0 ? [question, ""] : [question.slice(0, end + 1), question.slice(end + 2)];
  return new Promise((resolve) => {
    const dialog = openDialog(`<form class="dlg dlg-ask" method="dialog">
      <div class="dlg-head"><h2>${escape(title)}</h2>${rest ? `<p>${escape(rest)}</p>` : ""}</div>
      <div class="dlg-body"><p class="dlg-erase"><b>Tout ton espace Foulée sera effacé</b> : séances, sommeil, vues, réglages, historique. Ça ne se défait pas.</p>
        <label class="field"><span>Pour confirmer, tape EFFACER</span><input type="text" autocomplete="off" autocapitalize="characters" spellcheck="false"></label></div>
      <div class="dlg-foot"><button class="btn" value="cancel" type="button" data-cancel>Annuler</button><button class="btn btn-primary" value="ok" type="submit" disabled>Tout effacer</button></div>
    </form>`);
    const input = dialog.querySelector("input");
    const ok = dialog.querySelector("[value='ok']");
    input.focus();
    input.addEventListener("input", () => { ok.disabled = input.value.trim().toUpperCase() !== "EFFACER"; });
    dialog.querySelector("[data-cancel]").addEventListener("click", () => dialog.close());
    dialog.addEventListener("close", () => resolve(dialog.returnValue === "ok"));
  });
}
