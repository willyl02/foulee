// La mise en route, du côté de la montre : « Quelle montre as-tu ? » mène chez Garmin ou chez COROS, puis « As-tu un historique chez
// l'autre marque ? » reprend ce qu'on a couru avant d'en changer. On répond en touchant un logo.
import * as api from "./api.js";
import { watchPanel } from "./en-ligne.js";
import * as F from "./format.js";
import { icon } from "./icons.js";
import { brandLogo, brandOf, corosOpen } from "./marques.js";
import { corosPanel } from "./montre-coros.js";
import { keyPanel } from "./system.js";

const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const SINCE = [[182, "6 mois"], [365, "1 an"], [730, "2 ans (conseillé)"], [1825, "5 ans"], ["date", "Depuis une date précise…"]];

/** Sa montre : celle qui est reliée, sinon celle qu'il a dit avoir (« autre » : ni l'une, ni l'autre). */
export const watchOf = (boot) => boot.en_ligne?.montre || boot.en_ligne?.reponses?.montre || null;

/** L'autre marque, où il peut avoir un passé à reprendre ; rien si Foulée ne saurait pas l'y chercher pour lui. */
export function pastBrand(boot, watch = watchOf(boot)) {
  if (watch === "coros") return boot.en_ligne?.fonctions?.cle_garmin === false ? null : "garmin";
  return watch === "garmin" && corosOpen(boot) ? "coros" : null;
}

/** Une carte par marque, avec son logo, et une dernière pour les autres. COROS n'y est que pour ceux à qui elle est ouverte. */
export function brandCards(boot, { chosen = null, other = "Une autre, ou pas de montre" } = {}) {
  const brands = ["garmin", ...(corosOpen(boot) ? ["coros"] : [])];
  return `<div class="marques${brands.length > 1 ? " deux" : ""}" role="group" aria-label="Quelle montre as-tu ?">
    ${brands.map((cle) => `<button type="button" class="marque-carte" data-brand="${cle}" aria-pressed="${chosen === cle}">${brandLogo(cle)}</button>`).join("")}
    <button type="button" class="marque-carte autre" data-brand="autre" aria-pressed="${chosen === "autre"}">${other}</button></div>`;
}

/** « Quelle montre as-tu ? » : la réponse ouvre la liaison qui va avec, juste en dessous. */
export function watchStep(body, { boot, toast, refreshBoot, mine, say, title, retour, seule }) {
  title.textContent = "Quelle montre as-tu ?";
  let brand = mine();
  const paint = () => {
    body.innerHTML = `${brandCards(boot, { chosen: brand })}<div data-watch></div>`;
    const box = body.querySelector("[data-watch]");
    if (brand === "coros") corosPanel(box, boot, { toast, onChange: refreshBoot, retour });
    if (brand === "garmin") {
      box.innerHTML = `<p class="mer-lead">Relie-la une fois : tes séances, ton sommeil et ta forme arriveront ensuite à chaque synchro, sans rien faire.</p>
        <div data-garmin></div>`;
      watchPanel(box.querySelector("[data-garmin]"), { toast, onChange: refreshBoot, guide: true, retour });
    }
    if (brand === "autre") {
      box.innerHTML = `<p class="hint">Foulée lit les montres ${corosOpen(boot) ? "Garmin et COROS" : "Garmin"}. Sans elles, il te reste tout le reste : les séances de ton coach, l'Atelier, les plans et les parcours. Si tu en changes un jour, relie-la dans Réglages → Connexions.</p>`;
    }
    body.querySelectorAll("[data-brand]").forEach((card) => card.addEventListener("click", () => {
      brand = card.dataset.brand;
      say({ montre: brand }).catch((err) => toast(err.message, { error: true }));
      paint();
      body.querySelector("[data-watch]").scrollIntoView({ block: "nearest", behavior: "smooth" });
    }));
  };
  paint();
  return async () => {
    if (!brand) { toast(`Dis quelle montre tu as${seule ? "" : ", ou passe l'étape"}.`); return false; }
    if (brand === "autre") { await refreshBoot?.(); return true; }
    const me = await api.get("/api/en-ligne/moi", null, { fresh: true });
    await refreshBoot?.();
    return me[brand]?.relie && !me[brand].historique ? true : "rien";   // pas reliée : l'étape reste à faire (récapitulatif)
  };
}

/** « Tes anciennes séances ». Dans la mise en route, celles de l'autre marque. Ouverte seule depuis l'accueil (« À compléter »),
 *  celles de sa Garmin d'abord : la liaison n'apporte que ce qui vient après elle. */
export function pastStep(body, ctx) {
  const watch = ctx.mine();
  const other = pastBrand(ctx.boot, watch);
  if (watch === "coros" || !ctx.seule) {
    ctx.title.dataset.sansLogo = "";                 // le grand est juste en dessous
    ctx.title.textContent = `As-tu un historique chez ${brandOf(other).nom} à importer ?`;
    return askPast(body, other, ctx);
  }
  body.innerHTML = `<div data-own></div>${other ? `<h2 class="mer-sub" data-sans-logo>Et chez ${brandOf(other).nom}, as-tu un historique ?</h2><div data-other></div>` : ""}`;
  if (other) askPast(body.querySelector("[data-other]"), other, ctx);
  return garminPast(body.querySelector("[data-own]"), ctx);
}

/** « As-tu un historique chez… ? » : si oui, de quoi le reprendre juste en dessous. */
function askPast(box, brand, { boot, toast, refreshBoot, mine, say, retour, seule }) {
  const { nom } = brandOf(brand);
  const since = brand === "garmin" && boot.reglages?.historique_depuis;   // déjà importé
  const key = `historique_${brand}`;
  let answer = since || (brand === "coros" && boot.en_ligne?.coros?.relie) ? "oui" : boot.en_ligne?.reponses?.[key] || null;
  let done = null;
  const paint = () => {
    done = null;
    box.innerHTML = `<div class="mer-past">${brandLogo(brand)}
        <div><p class="mer-lead">Tu courais avec une ${nom} avant ta ${brandOf(mine()).nom} ? Foulée reprend tes anciennes séances : ta forme, tes records et tes tendances partent de tout ce que tu as couru, pas de zéro.</p>
          <div class="segmented mer-yesno" role="group" aria-label="As-tu un historique chez ${nom} ?">
            <button type="button" data-past="oui" aria-pressed="${answer === "oui"}">Oui, je l'importe</button>
            <button type="button" data-past="non" aria-pressed="${answer === "non"}">Non</button></div></div></div>
      <div data-import></div>
      ${!seule && brand === "coros" && (boot.en_ligne?.a_completer || []).some((item) => item.id === "historique")
    ? `<p class="hint">Et tes séances Garmin d'avant aujourd'hui ? Elles t'attendent sur ton accueil, dans « À compléter » : il faut un ordinateur, une seule fois.</p>` : ""}`;
    const zone = box.querySelector("[data-import]");
    if (answer === "oui" && brand === "coros") corosPanel(zone, boot, { toast, onChange: refreshBoot, retour, historique: true });
    if (answer === "oui" && since) zone.innerHTML = `<p class="computed ok">${icon("check")}<span>Ton historique Garmin est déjà là, depuis le ${F.escape(F.dateLong(since, { weekday: false, year: true }))}.</span></p>`;
    else if (answer === "oui" && brand === "garmin") done = garminPast(zone, { boot, toast }, true);
    box.querySelectorAll("[data-past]").forEach((b) => b.addEventListener("click", () => {
      answer = b.dataset.past;
      say({ [key]: answer }).catch((err) => toast(err.message, { error: true }));
      paint();
    }));
  };
  paint();
  return async () => {
    if (!answer) { toast(`Réponds « Oui » ou « Non »${seule ? "" : ", ou passe l'étape"}.`); return false; }
    if (answer === "non" || since) return true;
    if (done) return done();
    return (await api.get("/api/en-ligne/moi", null, { fresh: true })).coros?.relie ? true : "rien";
  };
}

/** L'historique Garmin, avec la clé API du membre : la liaison officielle ne donne rien d'avant elle. ``before`` : une Garmin
 *  d'avant sa COROS ; sinon, sa montre d'aujourd'hui. */
function garminPast(body, { boot, toast }, before = false) {
  body.innerHTML = `<p class="${before ? "" : "mer-lead"}">${before
    ? "Garmin ne donne tes anciennes séances qu'avec une clé, à créer sur son site. Il faut un ordinateur, une seule fois. Tu es sur ton téléphone ? Passe l'étape : elle t'attendra sur ton accueil."
    : "Garmin n'envoie que ce qui arrive après la liaison de ta montre. Pour nourrir Foulée dès le début, importe ton historique avec ta clé de l'API personnelle de Garmin."}</p>
    <p class="hint">${before
    ? "Garde ta clé pour revoir les courbes de tes anciennes sorties : Foulée va les chercher quand tu en ouvres une. Sinon, tu peux la faire effacer du serveur juste après l'import."
    : "Foulée récupère ton historique et la photo de ton compte Garmin. Garde ta clé si tes séances sont créées dans une autre appli (Campus, Nolio…) : Garmin n'en transmet pas les allures visées, elle les ramène. Sinon, tu peux la faire effacer du serveur juste après l'import : la suite arrive par la liaison de ta montre."}</p>
    <div data-key></div><div data-import></div>`;
  const importBox = body.querySelector("[data-import]");
  const guide = true;  // le pas-à-pas en images, déplié
  let started = false;  // clé enregistrée ou import lancé : l'étape compte comme faite
  let ready = false;
  const paintImport = () => {
    importBox.innerHTML = `<div class="inline-actions">
        <label class="inline-field"><span>Depuis</span><select data-since>${SINCE.map(([v, l]) => `<option value="${v}" ${v === 730 ? "selected" : ""}>${l}</option>`).join("")}</select></label>
        <input type="date" data-since-date hidden aria-label="Date de début" max="${F.isoDate(new Date())}">
        <button class="btn btn-primary" type="button" data-go ${ready ? "" : "disabled"}>${icon("download")}Importer mon historique</button></div>
      <label class="co-check"><input type="checkbox" data-forget><span>Effacer ma clé du serveur après l'import</span></label>
      <p class="hint" data-status>${ready ? "" : "Enregistre d'abord ta clé."}</p>`;
    const select = importBox.querySelector("[data-since]");
    const date = importBox.querySelector("[data-since-date]");
    select.addEventListener("change", () => { date.hidden = select.value !== "date"; });
    importBox.querySelector("[data-go]").addEventListener("click", async () => {
      const status = importBox.querySelector("[data-status]");
      const since = select.value === "date" ? date.value : F.isoDate(F.addDays(new Date(), -Number(select.value)));
      if (!since) { status.textContent = "Choisis une date de début."; return; }
      try {
        const res = await api.post("/api/sync", { depuis: since, oublier_cle: importBox.querySelector("[data-forget]").checked,
          ...(before ? { sources: ["garmin"] } : {}) });   // sa COROS n'a pas à tout relire
        if (!res.lance) { status.textContent = res.message; return; }
        started = true;
      } catch (err) { status.textContent = err.message; return; }
      follow();
    });
  };
  const follow = async () => {
    body.querySelector("[data-key]").innerHTML = "";
    importBox.innerHTML = `<p class="computed" data-msg>Démarrage…</p><div class="progress"><span></span></div>
      <p class="hint">Tu peux continuer : l'import se poursuit sur le serveur.</p>`;
    const msg = importBox.querySelector("[data-msg]");
    const bar = importBox.querySelector(".progress > span");
    for (;;) {
      await sleep(1500);
      if (!importBox.isConnected) return;
      let status;
      try { status = await api.get("/api/sync", null, { fresh: true }); } catch (err) { continue; }
      const job = status.job || {};
      if (job.en_cours) { msg.textContent = job.message || "Import en cours…"; bar.style.width = `${Math.round((job.progression || 0) * 100)}%`; continue; }
      const garmin = job.resultat?.sources?.garmin || {};
      importBox.innerHTML = job.erreur || garmin.erreur
        ? `<p class="computed warn">${icon("warning")}<span>${F.escape(job.erreur || garmin.erreur)}</span></p>`
        : `<p class="computed ok">${icon("check")}<span>Historique importé : ${F.count(garmin.seances_nouvelles || 0, "séance")}.</span></p>`;
      if (job.erreur || garmin.erreur) {
        keyPanel(body.querySelector("[data-key]"), boot, { toast, compact: true, guide, onSaved: (info) => { ready = info.enregistree; paintImport(); } });
        ready = true;
        importBox.insertAdjacentHTML("beforeend", `<div class="inline-actions"><button class="btn" type="button" data-retry>${icon("reset")}Réessayer</button></div>`);
        importBox.querySelector("[data-retry]").addEventListener("click", paintImport);
      }
      return;
    }
  };
  api.get("/api/sync", null, { fresh: true }).then((st) => {
    const running = st.job?.en_cours && (!st.job.sources || st.job.sources.includes("garmin"));   // pas la lecture de sa COROS
    if (running) { follow(); return; }
    keyPanel(body.querySelector("[data-key]"), boot, { toast, compact: true, guide, onSaved: (info) => { ready = info.enregistree; started = started || ready; paintImport(); } });
    paintImport();
  }).catch(() => paintImport());
  return async () => (started ? true : "rien");
}
