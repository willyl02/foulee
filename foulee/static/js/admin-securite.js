// Page d'administration, rubrique « Sécurité » : où part le code demandé sur un appareil nouveau, et les appareils retenus.
// API : /api/en-ligne/admin/acces (enligne_admin_code.py).
import { listen } from "./logos-marques.js";

const box = document.querySelector("#acces");
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const say = (text, ok) => window.say(text, ok);
const day = (iso) => new Date(iso.replace(" ", "T")).toLocaleDateString("fr-FR", { day: "numeric", month: "long" });

async function call(method, url) {
  const res = await fetch(url, { method, headers: { "X-Foulee": "1" } });
  window.askCode(res);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || res.statusText);
  return listen(data);
}

function paint({ adresse, autre, appareils }) {
  const rows = appareils.map((d) => `<li${d.ici ? " data-here" : ""}><div><b>${esc(d.nom)}</b>${d.ici ? ' <span class="chip good">celui-ci</span>' : ""}
      <span class="hint">du ${esc(day(d.cree_le))} au ${esc(day(d.expire_le))}</span></div>
      <button type="button" class="small" data-forget="${d.id}">Oublier</button></li>`).join("");
  box.innerHTML = `<div class="card"><h2>Le code par e-mail</h2>
      <p>${adresse ? `Sur un nouvel appareil, le code part à <b>${esc(adresse)}</b>, et un e-mail t'y prévient de chaque entrée.`
        : 'Aucune adresse confirmée : sur un nouvel appareil, il te faudra le code de secours. <a href="/#/reglages?section=notifications">Confirmer mon adresse</a>'}</p>
      ${autre ? `<p class="hint">Tes notifications, elles, vont à <b>${esc(autre)}</b>. Changer d'adresse dans les Réglages ne change pas celle des codes :
        quelqu'un qui aurait ton mot de passe n'aurait qu'à y mettre la sienne.</p>
        <div class="actions"><button type="button" class="small" data-address>Envoyer aussi les codes à ${esc(autre)}</button></div>` : ""}
      <p class="hint">L'e-mail n'arrive pas ? <code>sudo foulee relais code-admin</code>, sur le serveur, affiche un code de secours.</p></div>
    <div class="card"><h2>Les appareils retenus</h2>
      <p class="hint">Trente jours chacun. Changer ton mot de passe les oublie tous.</p>
      <ul class="ac-list">${rows}</ul></div>`;
}

box.addEventListener("click", async (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  try {
    if ("address" in b.dataset) {
      paint(await call("PUT", "/api/en-ligne/admin/acces/adresse"));
      say("Les prochains codes partiront à cette adresse.", true);
    } else if (b.dataset.forget) {
      const here = "here" in b.closest("li").dataset;
      paint(await call("DELETE", `/api/en-ligne/admin/acces/appareils/${b.dataset.forget}`));
      say(here ? "C'est fait : cette page redemandera un code dès maintenant." : "C'est fait : il redemandera un code.", true);
    }
  } catch (err) { say(err.message); }
});

call("GET", "/api/en-ligne/admin/acces").then(paint).catch((err) => { box.innerHTML = `<div class="card"><p class="hint">${esc(err.message)}</p></div>`; });
