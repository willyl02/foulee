// Réglages → Coach et élèves : relier ce profil au relais du club, comme coach (il invite ses élèves), comme
// élève (il rejoint son coach avec un code d'invitation), ou sans coach (un compte pour envoyer les séances de
// l'Atelier sur sa montre). Le mot de passe et le jeton de session ne passent que par la machine elle-même (ou
// Tailscale) ; le jeton va dans le coffre, comme la clé Garmin.
import * as api from "./api.js";
import * as F from "./format.js";
import { CHANGE_GARMIN } from "./en-ligne.js";
import { goLink } from "./relier.js";
import { icon } from "./icons.js";
import { leaveGarmin } from "./delier.js";
import { ask } from "./fenetres.js";

const fail = (text) => `<p class="computed warn">${icon("warning")}<span>${F.escape(text)}</span></p>`;

export function coachPageLabel(info) {
  return info?.role === "coach" ? "Mes élèves" : "Mon coach";
}

/** Le panneau, redessiné après chaque action. onChange : la colonne (« Mes élèves » / « Mon coach ») suit. */
export async function coachPanel(box, boot, { toast, onChange }) {
  let info;
  try {
    info = await api.get("/api/coach", null, { fresh: true });
  } catch (err) {
    box.innerHTML = fail(`État de ton compte indisponible : ${err.message}`);
    return;
  }
  const where = boot.machine === "pc" ? "le PC" : "le serveur";
  // Un coach a-t-il demandé à un autre coach de le suivre ? (Foulée en ligne)
  let asked = null;
  let wantsCoach = false;     // « Oui », pas encore de coach choisi
  if (info.en_ligne && info.compte?.role === "coach" && !info.compte.double) {
    asked = (await api.get("/api/en-ligne/coachs", null, { fresh: true }).catch(() => null))?.demande || null;
  }

  const linked = () => {
    const a = info.compte;
    if (a.role === "solo") return soloLinked(a);
    const coach = a.coach?.nom || "?";
    const role = a.role === "coach" ? `Coach${a.admin ? " et administrateur" : ""}` : `Élève ${F.de(coach)}<b>${F.escape(coach)}</b>`;
    return `<p class="computed ok">${icon("check")}<span>${role} : <b>${F.escape(a.nom)}</b> (identifiant <code>${F.escape(a.identifiant)}</code>).</span></p>
      ${a.role === "coach" && !info.en_ligne ? `<div class="co-solo-watch" data-watch-state><p class="hint">Lecture du lien avec Garmin…</p></div>` : ""}
      <div class="inline-actions">
        <a class="btn" href="#/coach">${icon(a.role === "coach" ? "club" : "user")}${coachPageLabel(a)}</a>
        ${a.role === "eleve" ? `<a class="btn btn-ghost" href="#/coach/partage">${icon("edit")}Ce que je partage</a><button class="btn btn-ghost" type="button" data-push>${icon("sync")}Envoyer maintenant</button>` : ""}
        ${info.local ? `<button class="btn btn-ghost" type="button" data-pw>${icon("lock")}Changer le mot de passe</button>` : ""}
        ${info.en_ligne ? "" : `<button class="btn btn-ghost" type="button" data-logout>${icon("power")}Se déconnecter</button>`}
        ${a.role === "eleve" && info.local && !info.en_ligne ? `<button class="btn btn-ghost btn-danger" type="button" data-leave>${icon("trash")}Quitter le groupe</button>` : ""}
        ${a.role === "eleve" && info.en_ligne ? `<button class="btn btn-ghost btn-danger" type="button" data-leave-coach>${icon("close")}Quitter mon coach</button>` : ""}
      </div>
      ${a.role === "eleve" ? sameClub() : ""}
      ${a.role === "coach" ? doubleHat(a) : ""}
      <div data-extra></div>
      <p class="hint" data-status aria-live="polite"></p>`;
  };

  // La double casquette : coach de son groupe, et élève d'un autre coach, sur un seul compte
  const doubleHat = (a) => `<div class="co-double">
      <div class="co-aussi"><div><h3>${icon("user")}As-tu, toi aussi, un coach ?</h3>
        <p class="hint">Si oui, « Mon coach » s'ajoute à « Mes élèves » dans la colonne de gauche. Ton groupe ne change pas, et tes élèves n'en voient rien.</p></div>
        <div class="segmented" role="group" aria-label="As-tu, toi aussi, un coach ?">
          <button type="button" data-aussi="1" aria-pressed="${Boolean(a.double || asked || wantsCoach)}">Oui</button>
          <button type="button" data-aussi="0" aria-pressed="${!(a.double || asked || wantsCoach)}">Non</button></div></div>
      ${a.double
        ? `<p class="computed ok">${icon("check")}<span>Tu es aussi l'élève ${F.de(a.coach?.nom)}<b>${F.escape(a.coach?.nom || "?")}</b>.</span></p>
          <div class="inline-actions"><a class="btn" href="#/moncoach">${icon("user")}Mon coach</a><a class="btn btn-ghost" href="#/moncoach/partage">${icon("edit")}Ce que je partage</a>
          <button class="btn btn-ghost" type="button" data-push>${icon("sync")}Envoyer maintenant</button>
          <button class="btn btn-ghost btn-danger" type="button" data-double-leave>${icon("close")}Quitter le groupe ${F.de(a.coach?.nom || "ton")}${F.escape((a.coach?.nom || "ton coach").split(" ")[0])}</button></div>
          ${sameClub()}`
        : asked ? `<p class="computed">${icon("clock")}<span>Ta demande est partie chez <b>${F.escape(asked.nom)}</b>. Il doit encore l'accepter : ton accueil te dira sa réponse.</span></p>`
          : wantsCoach ? `<div class="inline-actions">${info.en_ligne ? `<a class="btn btn-primary" href="#/mise-en-route?seule=coach">${icon("club")}Choisir mon coach</a>` : ""}
            <button class="btn btn-ghost" type="button" data-double>${icon("lock")}J'ai son code d'invitation</button></div>` : ""}
    </div>`;

  // « Ton coach fait-il partie de ton club ? » : si oui, le logo du club s'affiche sur « Mon coach »
  const sameClub = () => `<div class="co-sameclub">
      <div><b>Ton coach fait-il partie de ton club ?</b>
        <span class="hint">Si oui, le logo de ton club s'affiche sur la page « Mon coach ».${boot.club_logo ? "" : ` Choisis-le d'abord dans <a href="#/reglages?section=club">Réglages → Mon club</a>, rubrique « Fier de ton club ? ».`}</span></div>
      <div class="segmented" role="group" aria-label="Ton coach fait-il partie de ton club ?">
        <button type="button" data-same-club="1" aria-pressed="${Boolean(info.meme_club)}">Oui</button>
        <button type="button" data-same-club="0" aria-pressed="${!info.meme_club}">Non</button>
      </div>
    </div>`;

  // Sans coach : le compte sert à envoyer les séances de l'Atelier sur la montre, rien d'autre
  const soloLinked = (a) => `<p class="computed ok">${icon("check")}<span>Sans coach : <b>${F.escape(a.nom)}</b> (identifiant <code>${F.escape(a.identifiant)}</code>). Les séances de l'Atelier partent dans le calendrier de ta montre, au jour choisi. Rien d'autre n'est partagé.</span></p>
      <div class="co-solo-watch" data-watch-state><p class="hint">Lecture du lien avec Garmin…</p></div>
      <div class="inline-actions">
        <a class="btn" href="#/atelier">${icon("atelier")}Ouvrir l'Atelier</a>
        ${info.en_ligne ? `<a class="btn btn-ghost" href="#/mise-en-route?seule=coach">${icon("club")}Choisir un coach</a>` : ""}
        <button class="btn btn-ghost" type="button" data-attach>${icon("club")}${info.en_ligne ? "J'ai le code d'un coach" : "J'ai maintenant un coach"}</button>
        ${info.local ? `<button class="btn btn-ghost" type="button" data-pw>${icon("lock")}Changer le mot de passe</button>` : ""}
        ${info.en_ligne ? "" : `<button class="btn btn-ghost" type="button" data-logout>${icon("power")}Se déconnecter</button>`}
        ${info.local && !info.en_ligne ? `<button class="btn btn-ghost btn-danger" type="button" data-leave>${icon("trash")}Supprimer mon compte</button>` : ""}
      </div>
      <div data-extra></div>
      <p class="hint" data-status aria-live="polite"></p>`;

  const choose = (mode) => `
    <div class="segmented" role="group" aria-label="Comment te relier">
      <button type="button" data-mode="eleve" aria-pressed="${mode === "eleve"}">J'ai un code d'invitation</button>
      <button type="button" data-mode="solo" aria-pressed="${mode === "solo"}">Sans coach</button>
      <button type="button" data-mode="compte" aria-pressed="${mode === "compte"}">J'ai déjà un compte</button>
    </div>
    <form class="coach-form" data-form novalidate>
      <div class="form-grid">
        <label class="field"><span>Adresse du relais</span><input type="text" name="adresse" autocomplete="off" spellcheck="false" autocapitalize="off" placeholder="relais.mon-club.com" value="${F.escape((info.adresse || (mode === "solo" ? info.relais_defaut || "" : "")).replace(/^https:\/\//, ""))}"></label>
        ${mode === "eleve" ? `<label class="field"><span>Code d'invitation</span><input type="text" name="code" autocomplete="off" spellcheck="false" autocapitalize="characters" placeholder="ABCD-EFGH"></label>` : ""}
        <label class="field"><span>Identifiant</span><input type="text" name="identifiant" autocomplete="username" spellcheck="false" autocapitalize="off" placeholder="${mode !== "compte" ? "à choisir, ex. marie.dupont" : ""}"></label>
        ${mode !== "compte" ? `<label class="field"><span>${mode === "eleve" ? "Nom affiché au coach" : "Ton nom"}</span><input type="text" name="nom" autocomplete="off" placeholder="ex. Marie D." value="${F.escape(boot.profil?.prenom_affiche || "")}"></label>` : ""}
        <label class="field"><span>Mot de passe${mode !== "compte" ? " (10 caractères au moins)" : ""}</span><input type="password" name="mot_de_passe" autocomplete="${mode !== "compte" ? "new-password" : "current-password"}"></label>
        ${mode !== "compte" ? `<label class="field"><span>Encore une fois</span><input type="password" name="encore" autocomplete="new-password"></label>` : ""}
      </div>
      <div class="inline-actions"><button class="btn btn-primary" type="submit">${icon("check")}${mode === "eleve" ? "Rejoindre mon coach" : mode === "solo" ? "Créer mon compte" : "Me connecter"}</button></div>
      <p class="hint" data-status aria-live="polite"></p>
    </form>
    <p class="computed info">${icon("lock")}<span>${mode === "eleve"
      ? "Ton coach te donne l'adresse du relais et un code d'invitation (valable 7 jours, une seule fois). Tu choisis ton identifiant et ton mot de passe : ils serviront si tu réinstalles Foulée. Ensuite, tu choisis ce que tu partages, case par case : rien ne part avant ton accord."
      : mode === "solo"
        ? "Pas de coach ? Un compte sur le relais Foulée suffit pour envoyer les séances de ton Atelier (course ou renfo) dans ton calendrier Garmin Connect, au jour choisi : la première fois, Garmin te demande d'accepter. Rien n'est partagé, personne ne voit tes séances. Le jour où tu as un coach, son code d'invitation fait de ce compte un compte élève."
        : "Les comptes coach sont créés par l'administrateur du relais. Ton mot de passe ne reste pas sur ce PC : Foulée garde seulement un jeton de connexion, dans le coffre, comme ta clé Garmin."}</span></p>`;

  const render = (mode = "eleve") => {
    if (info.relie) {
      box.innerHTML = linked();
      wireLinked();
    } else if (info.en_ligne) {
      box.innerHTML = `<p class="computed">Ton compte se prépare : recharge la page dans un instant.</p>`;
    } else if (!info.local) {
      box.innerHTML = `<p class="computed">Pas encore relié. La connexion au relais se fait depuis ${where} où tourne Foulée, ou par Tailscale : un mot de passe ne doit pas circuler en clair sur le réseau de la maison.</p>`;
    } else {
      box.innerHTML = choose(mode);
      wireForm(mode);
    }
  };

  const wireForm = (mode) => {
    box.querySelectorAll("[data-mode]").forEach((b) => b.addEventListener("click", () => render(b.dataset.mode)));
    const form = box.querySelector("[data-form]");
    const status = form.querySelector("[data-status]");
    form.addEventListener("submit", async (e) => {
      e.preventDefault();
      const v = (name) => form.elements[name]?.value?.trim() || "";
      if (!v("adresse")) { status.textContent = "Indique l'adresse du relais."; return; }
      if (mode !== "compte" && form.elements.mot_de_passe.value !== form.elements.encore.value) {
        status.textContent = "Les deux mots de passe ne sont pas identiques."; return;
      }
      const button = form.querySelector('[type="submit"]');
      button.disabled = true;
      status.textContent = "Connexion au relais…";
      try {
        const body = { adresse: v("adresse"), identifiant: v("identifiant"), mot_de_passe: form.elements.mot_de_passe.value };
        info = mode === "eleve"
          ? await api.post("/api/coach/inscription", { ...body, code: v("code"), nom: v("nom") })
          : mode === "solo" ? await api.post("/api/coach/solo", { ...body, nom: v("nom") })
            : await api.post("/api/coach/connexion", body);
        toast(info.compte.role === "coach" ? "Relié au relais en tant que coach."
          : info.compte.role === "solo" ? "Compte créé : envoie tes séances de l'Atelier sur ta montre."
            : `Bienvenue dans le groupe ${F.de(info.compte.coach?.nom)}${info.compte.coach?.nom || "ton coach"} !`);
        render();
        await onChange?.();
        if (info.compte.role === "eleve" && mode === "eleve") location.hash = "#/coach/partage";
      } catch (err) {
        status.textContent = err.message;
        button.disabled = false;
      }
    });
  };

  const wireLinked = () => {
    const status = box.querySelector("[data-status]");
    const extra = box.querySelector("[data-extra]");
    box.querySelector("[data-push]")?.addEventListener("click", async (e) => {
      const button = e.currentTarget;
      button.disabled = true;
      status.textContent = "Envoi…";
      try {
        const res = await api.post("/api/coach/echange");
        status.textContent = res.envoi ? `Envoyé : ${res.envoi.seances} séance${res.envoi.seances > 1 ? "s" : ""} partagée${res.envoi.seances > 1 ? "s" : ""}, ${res.propositions} séance${res.propositions > 1 ? "s" : ""} proposée${res.propositions > 1 ? "s" : ""} par ton coach.` : "Choisis d'abord ce que tu partages (« Ce que je partage »).";
      } catch (err) { status.textContent = err.message; }
      button.disabled = false;
    });
    box.querySelectorAll("[data-aussi]").forEach((b) => b.addEventListener("click", async () => {
      const yes = b.dataset.aussi === "1";
      if (yes === (b.parentElement.querySelector('[data-aussi="1"]').getAttribute("aria-pressed") === "true")) return;
      if (yes) { wantsCoach = true; render(); return; }
      if (info.compte.double) { box.querySelector("[data-double-leave]").click(); return; }   // la même question que « Quitter le groupe »
      if (asked) {
        try { await api.del("/api/en-ligne/coachs/demande"); toast("Demande annulée."); } catch (err) { status.textContent = err.message; return; }
        asked = null;
        onChange?.();
      }
      wantsCoach = false;
      render();
    }));
    box.querySelector("[data-double]")?.addEventListener("click", () => {
      extra.innerHTML = `<form class="coach-form" data-double-form novalidate>
          <label class="field narrow"><span>Code d'invitation élève de ce coach</span><input type="text" name="code" autocomplete="off" spellcheck="false" autocapitalize="characters" placeholder="ABCD-EFGH"></label>
          <div class="inline-actions"><button class="btn btn-primary" type="submit">${icon("check")}Devenir aussi son élève</button><button class="btn btn-ghost" type="button" data-cancel>Annuler</button></div>
        </form>`;
      const form = extra.querySelector("form");
      form.querySelector("[data-cancel]").addEventListener("click", () => { extra.innerHTML = ""; });
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        try {
          info = await api.post("/api/coach/double", { code: form.elements.code.value.trim() });
          toast(`Tu es aussi l'élève ${F.de(info.compte.coach?.nom)}${info.compte.coach?.nom || "ce coach"} : choisis ce que tu partages.`);
          render();
          await onChange?.();
          location.hash = "#/moncoach/partage";
        } catch (err) { status.textContent = err.message; }
      });
    });
    box.querySelector("[data-double-leave]")?.addEventListener("click", async () => {
      const name = info.compte.coach?.nom || "ton coach";
      if (!(await ask(`Quitter le groupe ${F.de(name)}${name} ? Ce que tu lui partageais et ses séances sont effacés. Ton compte de coach et ton groupe restent.`, "Quitter"))) return;
      try {
        info = await api.del("/api/coach/double");
        toast(`Tu n'es plus l'élève ${F.de(name)}${name}.`);
        wantsCoach = false;
        render();
        onChange?.();
      } catch (err) { status.textContent = err.message; }
    });
    box.querySelectorAll("[data-same-club]").forEach((b) => b.addEventListener("click", async () => {
      const yes = b.dataset.sameClub === "1";
      if (yes === Boolean(info.meme_club)) return;
      try {
        info = await api.put("/api/coach/meme-club", { oui: yes });
        box.querySelectorAll("[data-same-club]").forEach((x) => x.setAttribute("aria-pressed", String((x.dataset.sameClub === "1") === yes)));
        toast(yes ? (boot.club_logo ? "Noté : le logo de ton club s'affiche sur « Mon coach »." : "Noté. Ajoute le logo de ton club dans Réglages → Mon club pour le voir sur « Mon coach ».")
          : "Noté : plus de logo du club sur « Mon coach ».");
        onChange?.();
      } catch (err) { status.textContent = err.message; }
    }));
    box.querySelector("[data-logout]")?.addEventListener("click", async () => {
      if (!(await ask("Se déconnecter ? Tu pourras te reconnecter avec ton identifiant et ton mot de passe.", "Se déconnecter"))) return;
      try {
        info = await api.del("/api/coach");
        render("compte");
        onChange?.();
      } catch (err) { status.textContent = err.message; }
    });
    box.querySelector("[data-leave-coach]")?.addEventListener("click", () => {
      const name = info.compte.coach?.nom || "ton coach";
      extra.innerHTML = `<div class="coach-form">
          <p class="computed warn">${icon("warning")}<span><b>Quitter ${F.escape(name)} ?</b> Il ne voit plus rien de toi. Ses séances, ses plans et votre conversation sont effacés. Ton compte, tes données, ta montre et tes propres plans restent ; les séances déjà dans ton calendrier Garmin aussi.</span></p>
          <div class="inline-actions"><button class="btn btn-danger" type="button" data-leave-ok>${icon("close")}Quitter mon coach</button><button class="btn btn-ghost" type="button" data-cancel>Annuler</button></div>
        </div>`;
      extra.querySelector("[data-cancel]").addEventListener("click", () => { extra.innerHTML = ""; });
      extra.querySelector("[data-leave-ok]").addEventListener("click", async (e) => {
        const button = e.currentTarget;
        button.disabled = true;
        try {
          info = { ...info, ...await api.del("/api/coach/mon-coach") };
          toast(`Tu n'es plus l'élève ${F.de(name)}${name}. Tu peux en choisir un autre quand tu veux.`);
          render();
          onChange?.();
        } catch (err) { status.textContent = err.message; button.disabled = false; }
      });
    });
    box.querySelector("[data-leave]")?.addEventListener("click", () => {
      extra.innerHTML = `<form class="coach-form" data-leave-form novalidate>
          <p class="computed warn">${icon("warning")}<span>${info.compte.role === "solo" ? "Supprimer ton compte l'efface du relais et délie ta montre Garmin. Tes séances de l'Atelier restent dans ton Foulée." : "Quitter le groupe efface ton compte du relais, et tout ce que tu as partagé. Ton coach ne voit plus rien. Tes données restent dans ton Foulée."}</span></p>
          <label class="field narrow"><span>Ton mot de passe, pour confirmer</span><input type="password" name="mot_de_passe" autocomplete="current-password"></label>
          <div class="inline-actions"><button class="btn btn-danger" type="submit">${icon("trash")}${info.compte.role === "solo" ? "Supprimer mon compte" : "Quitter le groupe"}</button><button class="btn btn-ghost" type="button" data-cancel>Annuler</button></div>
        </form>`;
      const form = extra.querySelector("form");
      form.querySelector("[data-cancel]").addEventListener("click", () => { extra.innerHTML = ""; });
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        try {
          const solo = info.compte.role === "solo";
          info = await api.post("/api/coach/quitter", { mot_de_passe: form.elements.mot_de_passe.value });
          toast(solo ? "Ton compte est effacé du relais." : "Tu as quitté le groupe : ton compte est effacé du relais.");
          render();
          onChange?.();
        } catch (err) { status.textContent = err.message; }
      });
    });
    // Compte sans coach, ou coach pour ses propres séances : le lien avec Garmin Connect ; et « J'ai maintenant un coach »
    const watch = box.querySelector("[data-watch-state]");
    const paintWatch = async () => {
      if (!watch) return;
      try {
        const g = await api.get("/api/coach/garmin", null, { fresh: true });
        if (g.marque === "coros") {  // la COROS a sa carte à elle, dans les Connexions
          watch.innerHTML = `<p class="computed ${g.relie ? "ok" : "warn"}">${icon("watch")}<span>${g.relie ? "Montre COROS reliée : tes séances partent dans ton calendrier COROS." : "COROS n'accepte plus l'accès de Foulée."}</span></p>
             <div class="inline-actions"><a class="btn btn-ghost btn-small" href="#/reglages?section=coros">${g.relie ? "Gérer ma montre" : "Relier de nouveau"}</a></div>`;
          return;
        }
        watch.innerHTML = g.relie
          ? `<p class="computed ok">${icon("watch")}<span>Montre Garmin reliée${g.relie_le ? ` depuis le ${F.escape(F.dateLong(g.relie_le.slice(0, 10), { weekday: false }))}` : ""}.</span></p>
             <div class="inline-actions"><button class="btn btn-ghost btn-small" type="button" data-link-garmin="change">${icon("sync")}Changer de compte Garmin</button><button class="btn btn-ghost btn-small" type="button" data-unlink>${icon("close")}Délier ma montre</button></div>`
          : `<p class="computed">${icon("watch")}<span>Ta montre n'est pas encore reliée : la première séance envoyée depuis l'Atelier te le propose, ou relie-la maintenant (chez Garmin, une seule fois).</span></p>
             <div class="inline-actions"><button class="btn btn-small" type="button" data-link-garmin>${icon("watch")}Relier ma montre Garmin</button></div>`;
        watch.querySelector("[data-link-garmin]")?.addEventListener("click", async (e) => {
          const change = e.currentTarget.dataset.linkGarmin === "change";
          if (change && !(await ask(CHANGE_GARMIN, "Changer de compte"))) return;
          try {
            if (info.en_ligne) { await goLink("garmin", { retour: "#/reglages?section=coach" }); return; }
            const res = await api.post("/api/coach/garmin/relier", {});
            window.open(res.adresse, "_blank", "noopener");
            watch.insertAdjacentHTML("beforeend", `<p class="hint">Garmin s'ouvre dans un nouvel onglet : connecte-toi, accepte, puis reviens ici.</p>`);
          } catch (err) { status.textContent = err.message; }
        });
        watch.querySelector("[data-unlink]")?.addEventListener("click", async () => {
          if (info.en_ligne) { if (await leaveGarmin(toast)) { paintWatch(); onChange?.(); } return; }
          if (!(await ask("Délier ta montre Garmin ? Les séances déjà envoyées restent dans ton calendrier Garmin. Pour un autre compte Garmin, choisis plutôt « Changer de compte Garmin ».", "Délier"))) return;
          try { await api.del("/api/coach/garmin"); paintWatch(); } catch (err) { status.textContent = err.message; }
        });
      } catch (err) { watch.innerHTML = `<p class="hint">${F.escape(err.message)}</p>`; }
    };
    paintWatch();
    box.querySelector("[data-attach]")?.addEventListener("click", () => {
      extra.innerHTML = `<form class="coach-form" data-attach-form novalidate>
          <label class="field narrow"><span>Code d'invitation de ton coach</span><input type="text" name="code" autocomplete="off" spellcheck="false" autocapitalize="characters" placeholder="ABCD-EFGH"></label>
          <p class="hint">Ton compte devient un compte élève : même identifiant, même mot de passe, ta montre reste reliée. Ensuite, tu choisis ce que tu partages avec ton coach.</p>
          <div class="inline-actions"><button class="btn btn-primary" type="submit">${icon("check")}Rejoindre mon coach</button><button class="btn btn-ghost" type="button" data-cancel>Annuler</button></div>
        </form>`;
      const form = extra.querySelector("form");
      form.querySelector("[data-cancel]").addEventListener("click", () => { extra.innerHTML = ""; });
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        try {
          info = await api.post("/api/coach/rejoindre", { code: form.elements.code.value.trim() });
          toast(`Bienvenue dans le groupe ${F.de(info.compte.coach?.nom)}${info.compte.coach?.nom || "ton coach"} !`);
          render();
          await onChange?.();
          location.hash = "#/coach/partage";
        } catch (err) { status.textContent = err.message; }
      });
    });
    box.querySelector("[data-pw]")?.addEventListener("click", () => {
      extra.innerHTML = `<form class="coach-form" data-pw-form novalidate><div class="form-grid">
          <label class="field"><span>Mot de passe actuel</span><input type="password" name="actuel" autocomplete="current-password"></label>
          <label class="field"><span>Nouveau (10 caractères au moins)</span><input type="password" name="nouveau" autocomplete="new-password"></label>
          <label class="field"><span>Encore une fois</span><input type="password" name="encore" autocomplete="new-password"></label></div>
          <div class="inline-actions"><button class="btn btn-primary" type="submit">${icon("check")}Changer</button><button class="btn btn-ghost" type="button" data-cancel>Annuler</button></div>
        </form>`;
      const form = extra.querySelector("form");
      form.querySelector("[data-cancel]").addEventListener("click", () => { extra.innerHTML = ""; });
      form.addEventListener("submit", async (e) => {
        e.preventDefault();
        if (form.elements.nouveau.value !== form.elements.encore.value) { status.textContent = "Les deux nouveaux mots de passe ne sont pas identiques."; return; }
        try {
          await api.post("/api/coach/mot-de-passe", { actuel: form.elements.actuel.value, nouveau: form.elements.nouveau.value });
          extra.innerHTML = "";
          toast("Mot de passe changé : tes autres appareils devront se reconnecter.");
        } catch (err) { status.textContent = err.message; }
      });
    });
  };

  render(info.adresse ? "compte" : "eleve");
}

