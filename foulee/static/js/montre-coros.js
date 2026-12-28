// La montre COROS du compte : la relier, voir ce qui en arrive, choisir où partent ses séances, la délier (Réglages →
// Connexions). COROS ne prévient pas Foulée d'une nouvelle séance : c'est Foulée qui va voir, d'où « Relire maintenant ».
// Une COROS d'avant sa Garmin se relie aussi, juste pour ses anciennes séances (« historique ») : ce n'est pas sa montre.
import * as api from "./api.js";
import { eraseCoros, leaveCoros, leftHTML } from "./delier.js";
import * as F from "./format.js";
import { icon } from "./icons.js";
import { goLink, whenBack } from "./relier.js";

const PATH = "/api/en-ligne/coros";
const POLL = 2500;  // pendant une lecture, la carte suit où elle en est

const line = (tone, text) => `<p class="computed${tone ? ` ${tone}` : ""}">${icon({ ok: "check", warn: "warning" }[tone] || "info")}<span>${text}</span></p>`;

/** Tant qu'elles sont en test, c'est ici qu'on trouve leur guide : le site n'en parle pas. */
const GUIDE = `<li>${icon("help")}<span><b>C'est en test</b> : <a href="/guide-coros.pdf" target="_blank" rel="noopener">le guide des montres COROS</a> (PDF) dit ce qui marche déjà, et ce qui manque.</span></li>`;

const ACCEPTED = `<button class="btn btn-ghost" type="button" data-refresh hidden>${icon("check")}J'ai accepté chez COROS</button>`;

/** Pas encore reliée, juste pour ses anciennes séances : une COROS d'avant sa Garmin. */
const pastHTML = (c) => `${leftHTML("montre COROS", c.reste)}<p>Relie ton compte COROS : tu te connectes chez COROS, sur son site, tu acceptes, et Foulée se rouvre ici. Il lit deux ans de séances, à compter de la dernière, avec leur trace et leurs courbes, et ne voit jamais ton mot de passe.</p>
    <p class="hint">Rien d'autre ne change : tes prochaines séances partent toujours sur ta Garmin, et ni tes nuits ni ton calendrier COROS ne sont lus. En reliant ton compte, tu acceptes que Foulée reçoive ces séances, fréquence cardiaque comprise : elles ne servent qu'à ton tableau de bord, et à ce que tu choisis de partager avec ton coach.</p>
    <div class="inline-actions"><button class="btn btn-primary" type="button" data-link="historique">${icon("download")}Reprendre mes séances COROS</button>${ACCEPTED}</div>`;

/** … et où en est cette lecture. ``asked`` : dans la mise en route, où il vient de dire que sa montre est une Garmin ; ailleurs, elle
 *  peut redevenir la sienne. */
function pastLinkedHTML(c, followed, asked) {
  const day = (iso) => F.escape(F.dateLong(iso.slice(0, 10), { weekday: false, year: true }));
  const found = c.seances ? `${F.count(c.seances, "séance COROS reprise", "séances COROS reprises")}, depuis le ${day(c.depuis)}` : "";
  return `${c.refus ? line("warn", "<b>COROS n'accepte plus l'accès de Foulée</b>. Relie ton compte de nouveau : ce qui est déjà repris reste.")
    : !c.lue_le && !followed ? line("", `<span data-seen>Foulée cherche tes anciennes séances…</span>`)
      : !c.lue_le ? line("warn", "COROS n'a pas répondu jusqu'au bout. Foulée réessaie tout seul, dans la demi-heure.")
        : line("ok", found ? `${found}.` : "COROS n'a aucune séance pour ce compte.")}
    ${!c.refus && c.lue_le && c.sans_courbes && !c.fini ? line("", `COROS limite le nombre de fichiers par jour : la trace et les courbes ${c.sans_courbes > 1 ? `des ${F.int(c.sans_courbes)} plus anciennes` : "de la plus ancienne"} arrivent au fil des jours, sans rien faire.`) : ""}
    ${mixedHTML(c)}
    <div class="inline-actions coros-acts">${c.refus ? `<button class="btn btn-primary" type="button" data-link="historique">${icon("download")}Relier de nouveau</button>${ACCEPTED}` : ""}
      ${asked ? "" : `<button class="btn" type="button" data-main="1">${icon("watch")}En faire ma montre</button>`}
      <button class="btn btn-ghost" type="button" data-unlink>${icon("close")}Délier mon compte</button></div>
    ${asked ? "" : `<p class="hint">« En faire ma montre » : tes nuits et ton calendrier COROS arrivent aussi, et tes prochaines séances partent dessus.</p>`}`;
}

const mixedHTML = (c) => (c.charge_melangee ? line("", `Garmin et COROS ne comptent pas la charge pareil : ta courbe de forme aurait une marche le jour du changement. Choisis « Le TRIMP de Foulée » dans <a href="#/reglages?section=synchro">Synchro et calculs</a> : tout sera compté de la même façon.`) : "");

function unlinkedHTML(c) {
  return `${leftHTML("montre COROS", c.reste, "La suite reprend dès que tu relies ta montre.")}<p>Relie ton compte COROS une fois : tu te connectes chez COROS, sur son site, tu acceptes, et Foulée se rouvre ici. Il ne voit jamais ton mot de passe.</p>
    <ul class="coros-list">
      <li>${icon("download")}<span><b>Ce qui arrive</b> : tes séances avec leur trace et leurs courbes, ton sommeil, ta VFC, ta récupération et ton calendrier COROS.</span></li>
      <li>${icon("watch")}<span><b>Ce qui part</b> : tes séances de course, de trail et de vélo dans ton calendrier COROS, tes parcours dans ton appli. COROS ne prend pas encore le renfo.</span></li>
      <li>${icon("lock")}<span><b>Pour toi</b> : ce sont des données de santé. Elles ne servent qu'à ton tableau de bord (et à ce que tu choisis de partager avec ton coach), jamais à une IA ni à quelqu'un d'autre. En reliant ta montre, tu acceptes que Foulée les reçoive.</span></li>
      ${GUIDE}
    </ul>
    ${c.garmin ? line("", "<b>Ton historique Garmin reste là.</b> Tes séances COROS s'ajoutent à la suite, et tu peux garder ta Garmin reliée ou la délier.") : ""}
    <div class="inline-actions"><button class="btn btn-primary" type="button" data-link>${icon("watch")}Relier ma montre COROS</button>
      ${c.garmin ? `<button class="btn" type="button" data-link="historique">${icon("download")}Juste reprendre mes anciennes séances</button>` : ""}${ACCEPTED}</div>
    ${c.garmin ? `<p class="hint">Ta COROS, c'était avant ta Garmin ? Choisis le second bouton : Foulée reprend ses séances, et les prochaines partent toujours sur ta Garmin.</p>` : ""}`;
}

function linkedHTML(c, boot) {
  const student = boot.coach?.role === "eleve" || boot.coach?.double;
  const day = (iso) => F.escape(F.dateLong(iso.slice(0, 10), { weekday: false, year: true }));
  const rows = [
    c.montre ? ["Montre", F.escape(c.montre)] : null,
    ["Dernière lecture", `<span data-seen>${c.lue_le ? F.escape(F.relative(c.lue_le)) : "pas encore"}</span>`],
    ["Séances", c.seances ? `${F.int(c.seances)}, depuis le ${day(c.depuis)}` : "aucune pour l'instant"],
    ["Nuits", c.nuits ? F.int(c.nuits) : "aucune pour l'instant"],
  ].filter(Boolean);
  return `${c.refus ? line("warn", `<b>COROS n'accepte plus l'accès de Foulée</b> depuis le ${F.escape(F.dateTime(c.refus))}. Relie ton compte de nouveau : tout ce qui est dans Foulée reste.`)
    : line("ok", `Compte COROS relié${c.relie_le ? ` depuis le ${day(c.relie_le)}` : ""}.`)}
    <dl class="about">${rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("")}</dl>
    ${c.sans_courbes ? line("", `${F.count(c.sans_courbes, "séance")} sans ${c.sans_courbes > 1 ? "leurs" : "ses"} courbes pour l'instant : COROS limite le nombre de fichiers par jour, la suite arrive au fil des synchros.`) : ""}
    ${mixedHTML(c)}
    ${c.garmin ? `<h3 class="coros-h">Où partent mes séances</h3>
      <div class="segmented" role="radiogroup" aria-label="Où partent mes séances">
        <button type="button" role="radio" data-main="1" aria-checked="${c.principale}">Ma COROS</button>
        <button type="button" role="radio" data-main="0" aria-checked="${!c.principale}">Ma Garmin</button></div>
      <p class="hint">Les données des deux montres arrivent, quel que soit ton choix. Une séance courue avec les deux ne compte qu'une fois.</p>` : ""}
    ${student ? `<label class="co-check"><input type="checkbox" data-coach ${c.coach_peut_envoyer ? "checked" : ""}><span>Mon coach peut envoyer ses séances directement sur ma montre</span></label>` : ""}
    <div class="inline-actions coros-acts">
      ${c.refus ? `<button class="btn btn-primary" type="button" data-link>${icon("watch")}Relier de nouveau</button>${ACCEPTED}`
    : `<button class="btn" type="button" data-read>${icon("sync")}Relire maintenant</button>`}
      <button class="btn btn-ghost" type="button" data-unlink>${icon("close")}Délier ma montre</button></div>
    <ul class="coros-list coros-know">
      <li>${icon("download")}<span><b>Après ta séance</b>, ouvre l'appli COROS : la montre lui passe la séance, et Foulée va la chercher dans les 20 minutes, de 6 h à 23 h.</span></li>
      <li>${icon("watch")}<span><b>Avant ta séance</b>, ouvre-la aussi : c'est elle qui met tes séances envoyées sur ta montre.</span></li>
      <li>${icon("trash")}<span><b>Une séance supprimée ici</b> reste chez COROS sous le nom « Annulée : … » : il ne laisse pas Foulée la retirer. Supprime-la dans l'appli COROS.</span></li>
      ${GUIDE}
    </ul>`;
}

/** Le panneau de la carte « Montre COROS ». ``onChange`` relit l'état du compte ; ``startSync`` lance la lecture ; ``retour`` : la page
 *  où COROS ramène, si ce n'est pas celle de l'adresse ; ``historique`` : on ne la relierait que pour ses anciennes séances. */
export function corosPanel(box, boot, { toast, onChange, startSync, retour, historique = false }) {
  let now = boot;
  let linked = false;
  let followed = false;  // la première lecture a été suivie jusqu'au bout : un compte sans séance ne la relance pas sans fin
  let timer = null;
  const reload = async () => { now = (await onChange?.()) || now; await paint(); };
  /** Une lecture est en cours chez COROS (la première, ou celle qu'on vient de demander) : la carte dit où elle en est. */
  const follow = () => {
    clearTimeout(timer);
    const tick = async () => {
      if (!box.isConnected) return;
      let busy = true;
      try {
        const status = await api.get("/api/sync", null, { fresh: true });
        busy = Boolean(status.en_cours || status.job?.en_cours);
        const seen = busy && box.querySelector("[data-seen]");
        if (seen) seen.textContent = status.job?.message || "en cours…";
      } catch { /* sans réseau : on regarde de nouveau dans un instant */ }
      if (busy) { timer = setTimeout(tick, POLL); return; }
      followed = true;
      await reload();
    };
    timer = setTimeout(tick, POLL / 2);
  };
  const paint = async () => {
    let c;
    try { c = await api.get(PATH, null, { fresh: true }); } catch (err) { box.innerHTML = line("warn", F.escape(err.message)); return; }
    if (!box.isConnected) return;
    linked = c.relie;
    box.innerHTML = c.relie ? (c.historique ? pastLinkedHTML(c, followed, historique) : linkedHTML(c, now)) : historique ? pastHTML(c) : unlinkedHTML(c);
    wire(c);
    if (c.relie && !c.refus && !c.lue_le && !followed) follow();  // tout juste reliée : sa première lecture, jusqu'au bout
  };
  const change = async (values, done) => {
    try { await api.put(PATH, values); toast(done); await reload(); } catch (err) { toast(err.message, { error: true }); await paint(); }
  };
  const link = async (button) => {
    button.disabled = true;
    try {
      await goLink("coros", { retour, historique: button.dataset.link === "historique" });
      whenBack(box, async () => { await reload(); return linked; });
    } catch (err) { button.disabled = false; toast(err.message, { error: true }); }
  };
  const wire = (c) => {
    const on = (selector, run, event = "click") => box.querySelectorAll(selector).forEach((el) => el.addEventListener(event, () => run(el)));
    on("[data-link]", link);
    on("[data-refresh]", reload);
    on("[data-read]", async (el) => { el.disabled = true; await startSync?.(["coros"]); follow(); });
    on("[data-main]", (el) => {
      const coros = el.dataset.main === "1";
      if (el.getAttribute("aria-checked") !== "true") change({ principale: coros }, `Tes séances partent maintenant sur ta ${coros ? "COROS" : "Garmin"}.`);
    });
    on("[data-coach]", (el) => change({ coach_peut_envoyer: el.checked },
      el.checked ? "Ton coach peut envoyer ses séances sur ta montre." : "Ton coach ne peut plus envoyer sur ta montre : toi seul le fais."), "change");
    on("[data-unlink]", async () => { if (await leaveCoros(c, toast)) await reload(); });
    on("[data-erase-left]", async () => { if (await eraseCoros(c, toast)) await reload(); });
  };
  paint();
}
