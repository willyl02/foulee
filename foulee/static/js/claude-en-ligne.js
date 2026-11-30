// Foulée en ligne : Réglages → Claude. Le connecteur Claude (claude_en_ligne.py) : comment l'ajouter dans Claude,
// les connexions en cours et le bouton pour les retirer.
import * as api from "./api.js";
import * as F from "./format.js";
import { icon } from "./icons.js";

const when = (iso) => (iso ? new Date(iso.replace(" ", "T")).toLocaleString("fr-FR", { day: "numeric", month: "long", hour: "2-digit", minute: "2-digit" }) : "pas encore");

export function claudeOnlinePanel(box, { toast }) {
  const paint = async () => {
    let info;
    try { info = await api.get("/api/en-ligne/claude", null, { fresh: true }); }
    catch (err) { box.innerHTML = `<p class="computed">${F.escape(err.message)}</p>`; return; }
    const list = info.connexions || [];
    box.innerHTML = `
      ${info.testeur ? `<p class="callout"><b>En test</b> : le connecteur est réservé pour l'instant aux testeurs du club. Tes retours sont les bienvenus (bouton « Un bug, une idée ? »).</p>` : ""}
      <ol class="steps-list">
        <li>Dans Claude (claude.ai, l'appli de bureau ou du téléphone) : <b>Personnaliser → Connecteurs</b> (selon la
          version : Paramètres → Connecteurs), bouton <b>+</b>, puis <b>« Ajouter un connecteur personnalisé »</b>.</li>
        <li>Nom : <b>Foulée</b>. Adresse :
          <span class="copy-line"><code data-url>${F.escape(info.adresse)}</code><button class="btn btn-ghost" type="button" data-copy>${icon("copy")}Copier</button></span></li>
        <li><b>« Se connecter »</b> : Foulée s'ouvre, te demande ton compte si besoin, puis <b>« Autoriser »</b>.</li>
        <li>Dans une conversation, demande par exemple : « Comment s'est passée ma séance d'hier ? » ou « Suis-je
          bien récupéré ce matin ? »</li>
      </ol>
      <p class="hint">Le connecteur passe par ton compte Claude : ajouté une fois, il sert sur claude.ai, l'appli de
        bureau et le téléphone. Avec l'offre gratuite de Claude, un seul connecteur personnalisé est possible ; dans
        une organisation (Team, Enterprise), c'est son propriétaire qui l'ajoute.</p>
      <h3 class="ol-sub">Connexions de Claude à ton compte</h3>
      ${list.length ? `<ul class="claude-links">${list.map((c) => `<li><span>${icon("chat")}<b>${F.escape(c.client)}</b>
          <span class="hint">relié le ${F.escape(when(c.depuis))} · dernière utilisation : ${F.escape(when(c.vu_le))}</span></span>
          <button class="btn btn-ghost" type="button" data-off="${F.escape(c.lot)}">${icon("close")}Déconnecter</button></li>`).join("")}</ul>
        ${list.length > 1 ? `<div class="inline-actions"><button class="btn" type="button" data-off-all>${icon("close")}Tout déconnecter</button></div>` : ""}`
        : `<p class="hint">Aucune pour l'instant.</p>`}
      <p class="hint">Claude ne voit que ton compte : ni les autres membres, ni ton mot de passe, ni ta clé Garmin. Il
        lit tes séances, ta forme, ton sommeil, tes objectifs et tes réglages, et peut créer une vue ou changer un
        réglage quand tu le lui demandes.</p>`;
    box.querySelector("[data-copy]")?.addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(info.adresse); toast("Adresse copiée."); }
      catch (err) { toast("Copie impossible : sélectionne l'adresse à la main.", true); }
    });
    box.querySelectorAll("[data-off]").forEach((b) => b.addEventListener("click", async () => {
      if (!window.confirm("Déconnecter Claude ? Il devra se reconnecter (« Se connecter » dans ses connecteurs) pour lire à nouveau tes données.")) return;
      try { await api.del(`/api/en-ligne/claude?lot=${encodeURIComponent(b.dataset.off)}`); toast("Claude est déconnecté."); paint(); }
      catch (err) { toast(err.message, true); }
    }));
    box.querySelector("[data-off-all]")?.addEventListener("click", async () => {
      if (!window.confirm("Déconnecter toutes les connexions de Claude ?")) return;
      try { await api.del("/api/en-ligne/claude"); toast("Claude est déconnecté."); paint(); }
      catch (err) { toast(err.message, true); }
    });
  };
  paint();
}
