// « Mes élèves » (coach) : le tableau de bord du groupe, les invitations, la gestion des comptes.
import * as api from "./api.js";
import * as F from "./format.js";
import { icon } from "./icons.js";
import { avatar, dayLabel, fail, feeling, prepButton, rdel, rget, rpost, rput, sessionFigures, sportIcon } from "./coach-ui.js";
import { levelChip, levelRange } from "./coach-reglages.js";
import { ask } from "./fenetres.js";

const DOW = ["L", "M", "M", "J", "V", "S", "D"];
const state = { order: null };
const ORDERS = { voir: "à voir d'abord", groupe: "par groupe", nom: "par nom" };
const ORDER_KEY = "foulee-coach-rangement";   // une clé neuve : « à voir d'abord » se présente une fois à tous les coachs

/** Rangement de « Mes élèves » : à voir d'abord, par groupe ou par nom ; retenu dans ce navigateur. */
function readOrder() {
  if (state.order) return state.order;
  try { state.order = localStorage.getItem(ORDER_KEY); } catch (e) { state.order = null; }
  if (!ORDERS[state.order]) state.order = "voir";
  return state.order;
}

const byName = (a, b) => a.nom.localeCompare(b.nom, "fr");
const byVma = (a, b) => (b.vma_kmh || 0) - (a.vma_kmh || 0) || byName(a, b);
const nextRace = (s) => { const race = s.prochain || s.objectif; return race?.dans_jours >= 0 ? race.dans_jours : Infinity; };

/** Les élèves, section par section : ceux à voir d'abord, ceux en prépa spécifique (la course la plus proche en tête), puis les
 *  autres, par groupe de niveau. Personne n'y est deux fois. */
export function sections(list, order) {
  const known = ORDERS[order] ? order : "voir";
  const first = known === "voir" ? list.filter((s) => s.a_voir != null).sort((a, b) => a.a_voir - b.a_voir) : [];
  const left = list.filter((s) => !first.includes(s));
  const prep = left.filter((s) => s.prepa).sort((a, b) => (nextRace(a) === nextRace(b) ? 0 : nextRace(a) - nextRace(b)) || byName(a, b));
  const others = left.filter((s) => !s.prepa);
  const out = [{ genre: "voir", eleves: first }, { genre: "prepa", eleves: prep }];
  if (known === "nom") out.push({ genre: "tous", eleves: others.sort(byName) });
  else {
    const levels = new Map();
    others.sort(byVma).forEach((s) => {
      const key = s.niveau?.id ?? null;
      if (!levels.has(key)) levels.set(key, { genre: key === null ? "reste" : "niveau", niveau: s.niveau, eleves: [] });
      levels.get(key).eleves.push(s);
    });
    out.push(...[...levels.values()].sort((a, b) => (a.genre === "reste") - (b.genre === "reste")));
  }
  return out.filter((section) => section.eleves.length);
}

const REASON_ICON = { message: "chat", dur: "flame", manque: "calendar", absent: "clock", recup: "moon" };

/** Pourquoi cet élève passe devant, une pastille par raison ; pâle quand son coach lui a écrit depuis. */
function reasonChips(s) {
  if (!s.raisons) return s.alerte ? `<span class="co-chip warn">${icon("warning")}${F.escape(s.alerte)}</span>` : "";  // un relais d'avant
  return s.raisons.map((r) => {
    const text = `${icon(REASON_ICON[r.cle] || "warning")}${F.escape(r.texte)}`;
    if (r.cle === "message") return `<a class="co-chip warn" href="#/coach/messages?fil=eleve-${s.id}">${text}</a>`;
    const title = [r.detail ? `« ${r.detail} »` : "", r.vu ? "Tu lui as écrit depuis." : ""].filter(Boolean).join(" ");
    return `<span class="co-chip${r.vu ? "" : " warn"}"${title ? ` title="${F.escape(title)}"` : ""}>${text}</span>`;
  }).join("");
}
const STRIP = { fait: "fait", manque: "manqué", prevu: "prévu", repos: "rien de prévu" };

function countdown(days) {
  if (days == null) return "";
  if (days < 0) return "passée";
  if (days === 0) return "aujourd'hui";
  return `J-${days}`;
}

function strip(days) {
  return `<div class="co-strip" role="img" aria-label="Sa semaine, jour par jour">${days.map((d, i) => `<span class="co-sq is-${d.etat}${d.coach ? " is-coach" : ""}${d.date === F.isoDate(new Date()) ? " today" : ""}"
      title="${F.escape(`${F.dateLong(d.date)} : ${STRIP[d.etat]}${d.titre ? ` · ${d.titre}` : ""}`)}">${DOW[i]}</span>`).join("")}</div>`;
}

// le plan d'entraînement de l'élève : un lien direct (le plus récent qui vise une course à venir, sinon le dernier) ;
// sans plan mais avec un objectif, de quoi lui en faire un
export function pickPlan(plans, sid) {
  const today = F.isoDate(new Date());
  const mine = (plans || []).filter((p) => p.eleve_id === Number(sid));
  return mine.find((p) => (p.date_course || "") >= today) || mine[0] || null;
}
function planChip(plan, s) {
  if (plan) return `<a class="co-plan-link" href="#/coach/plans?id=${plan.id}" title="${F.escape(`Ouvrir son plan « ${plan.titre} » : ${plan.envoyees} semaine${plan.envoyees > 1 ? "s" : ""} envoyée${plan.envoyees > 1 ? "s" : ""} sur ${plan.total}`)}">${icon("chart")}Plan<span>${plan.envoyees}/${plan.total}</span></a>`;
  if (s.objectif && s.accord) return `<a class="co-plan-link ghost" href="#/coach/plans?eleve=${s.id}" title="Lui faire un plan vers son objectif">${icon("plus")}Plan</a>`;
  return "";
}

/** En prépa spécifique : ses séances prévues faites et sa charge, sur 4 semaines. */
function prepFollow(f) {
  if (!f) return "";
  const pct = f.prevues ? Math.round((100 * f.faites) / f.prevues) : null;
  const top = Math.max(1, ...f.semaines.map((w) => w.charge));
  const current = f.semaines.length - 1;
  return `<div class="co-prep-follow">
    <div><small>Prévues faites, 4 semaines</small><b>${f.prevues ? `${f.faites}/${f.prevues}` : "–"}</b>
      ${pct === null ? `<span class="muted">rien de prévu</span>` : `<span class="co-meter" role="img" aria-label="${pct} %"><i style="width:${pct}%"></i></span>`}</div>
    <div><small>Charge par semaine</small><span class="co-bars">${f.semaines.map((w, i) => `<span class="${i === current ? "now" : ""}"
      title="${F.escape(`Semaine du ${F.dateLong(w.lundi, { weekday: false })}${i === current ? " (en cours)" : ""} : ${w.charge ? `charge ${F.int(w.charge)}` : "pas de charge"}, ${w.seances} séance${w.seances > 1 ? "s" : ""}`)}"><i style="height:${Math.round((100 * w.charge) / top)}%"></i><em>${w.charge ? F.int(w.charge) : "–"}</em></span>`).join("")}</span></div>
  </div>`;
}

function card(s, plans) {
  const plan = pickPlan(plans, s.id);
  const last = s.derniere_seance;
  const goal = s.objectif;
  const week = s.semaine || {};
  const waiting = !s.accord;
  const flags = [
    reasonChips(s),
    waiting ? `<span class="co-chip">${icon("lock")}En attente de son accord de partage</span>` : "",
    !s.actif ? `<span class="co-chip red">désactivé</span>` : "",
  ].join("");
  return `<article class="co-student" data-student="${s.id}" style="view-transition-name:co-eleve-${s.id}">
    <header>${avatar(s.nom)}<div class="co-student-name"><a href="#/coach/eleve/${s.id}"><b>${F.escape(s.nom)}</b></a>${levelChip(s.niveau, { small: true })}
      <small>${s.partage_recu_le ? `données reçues ${F.escape(F.relative(s.partage_recu_le))}` : waiting ? "pas encore de partage" : "rien reçu pour l'instant"}</small></div>
      ${s.non_lus ? `<a class="co-badge" href="#/coach/messages?fil=eleve-${s.id}" title="${s.non_lus} message${s.non_lus > 1 ? "s" : ""} non lu${s.non_lus > 1 ? "s" : ""}">${s.non_lus}</a>` : ""}${prepButton(s)}</header>
    ${flags ? `<div class="co-flags">${flags}</div>` : ""}
    <div class="co-last">${last ? `<span class="co-ico">${sportIcon(last.sport)}</span><div><b>${F.escape(last.nom || last.sport_label || "Séance")}</b>
        <span>${F.escape([dayLabel(last.date), sessionFigures(last, { te: false })].filter(Boolean).join(" · "))}</span>${last.effort ? `<span class="co-rpe">Son ressenti : ${F.escape(feeling(last))}</span>` : ""}</div>`
      : `<span class="co-ico">${icon("activity")}</span><div><b class="muted">Aucune séance partagée</b><span>sur les 4 dernières semaines</span></div>`}</div>
    ${s.bande ? strip(s.bande) : ""}
    <dl class="co-facts">
      <div title="Séances faites cette semaine"><dt>Semaine</dt><dd><b>${week.seances || 0}</b></dd></div>
      <div title="Séances prévues (les tiennes et celles de son calendrier) faites cette semaine"><dt>Prévues</dt><dd><b>${week.prevues ? `${week.faites}/${week.prevues}` : "–"}</b></dd></div>
      <div title="Charge d'entraînement des 7 derniers jours"><dt>Charge 7 j</dt><dd><b>${s.charge_7j != null ? F.int(s.charge_7j) : "–"}</b></dd></div>
      <div title="${s.vma_source === "test" ? "VMA de ton test au club" : s.vma_source === "partagee" ? "VMA partagée depuis Foulée" : "VMA inconnue : note-la dans « Groupes et séances types »"}"><dt>VMA${s.vma_source === "test" ? " (test)" : ""}</dt><dd><b>${s.vma_kmh ? F.dec1(s.vma_kmh) : "–"}</b></dd></div>
    </dl>
    <p class="co-goal">${icon("flag")}${goal ? `<span><b>${F.escape(goal.nom)}</b>${goal.temps_cible ? ` · ${F.escape(goal.temps_cible)}` : ""}</span>${goal.dans_jours != null ? `<span class="co-chip blue">${countdown(goal.dans_jours)}</span>` : ""}`
      : `<span class="muted">pas d'objectif partagé</span>`}${planChip(plan, s)}</p>
    ${prepFollow(s.prepa_suivi)}
    ${s.renfo ? `<p class="co-goal co-renfo" title="Renfo des 4 dernières semaines : séries devant : derrière (cible du coureur 1:1 à 1:2)">${icon("balance")}<span>Renfo <b>${F.escape(s.renfo.ratio_texte)}</b></span><span class="eq-pill z-${F.escape(s.renfo.zone)}">${F.escape(s.renfo.verdict)}</span></p>` : ""}
    <div class="co-actions">
      <a class="btn btn-small" href="#/coach/eleve/${s.id}">${icon("user")}Fiche</a>
      <a class="btn btn-small btn-ghost" href="#/coach/messages?fil=eleve-${s.id}">${icon("chat")}Message</a>
      <a class="btn btn-small btn-ghost" href="#/coach/proposer?eleves=${s.id}">${icon("plus")}Proposer</a>
    </div>
  </article>`;
}

function kpis(students) {
  const done = students.reduce((a, s) => a + (s.semaine?.seances || 0), 0);
  const planned = students.reduce((a, s) => a + (s.semaine?.prevues || 0), 0);
  const plannedDone = students.reduce((a, s) => a + (s.semaine?.faites || 0), 0);
  const unread = students.filter((s) => s.non_lus);
  const next = (s) => s.prochain || s.objectif;  // le plus proche de ses objectifs (relais 0.8.1 et plus)
  const races = students.filter((s) => next(s)?.dans_jours >= 0).sort((a, b) => next(a).dans_jours - next(b).dans_jours);
  const watch = students.filter((s) => (s.raisons ? s.a_voir != null : s.alerte)).sort((a, b) => a.a_voir - b.a_voir);
  return `<div class="co-kpis">
    <div class="co-kpi"><small>Séances cette semaine</small><b>${done}</b><span>${planned ? `${plannedDone} sur ${planned} prévues faites` : "rien de prévu"}</span></div>
    <div class="co-kpi"><small>Messages non lus</small><b>${unread.reduce((a, s) => a + s.non_lus, 0)}</b><span>${unread.length ? F.escape(unread.map((s) => s.nom.split(" ")[0]).join(", ")) : "tout est lu"}</span></div>
    <div class="co-kpi"><small>Prochaine course</small><b>${races.length ? countdown(next(races[0]).dans_jours) : "–"}</b><span>${races.length ? F.escape(`${races[0].nom.split(" ")[0]} · ${next(races[0]).nom}`) : "aucun objectif daté"}</span></div>
    <div class="co-kpi${watch.length ? " warn" : ""}"><small>À voir d'abord</small><b>${watch.length}</b><span>${watch.length ? F.escape(watch.map((s) => s.nom.split(" ")[0]).join(", ")) : "personne"}</span></div>
  </div>`;
}

/** Redessine en faisant glisser les cartes vers leur nouvelle place, quand le navigateur sait le faire. */
function slide(draw) {
  if (!document.startViewTransition || matchMedia("(prefers-reduced-motion: reduce)").matches) draw();
  else document.startViewTransition(draw);
}

export async function renderGroup(ctx) {
  const { page, me, host, toast } = ctx;
  page.innerHTML = `${ctx.head(`<h1>Mes élèves</h1>`, `<span class="phone-off">Leurs séances, leur semaine et leur prochaine course, d'un coup d'œil.</span>`,
    `<a class="btn" href="#/coach/messages?fil=groupe">${icon("club")}Fil du groupe</a><button class="btn btn-primary" type="button" data-invite-top>${icon("plus")}Inviter un élève</button>`)}
    ${ctx.tabs("eleves")}
    <div class="co-page wide">
      <div data-requests></div>
      <div data-kpis></div>
      <div class="co-order"><span>Ranger</span><div class="segmented small" role="group" aria-label="Ranger les élèves">
        ${Object.entries(ORDERS).map(([key, label]) => `<button type="button" data-order="${key}">${label}</button>`).join("")}</div>
        <a class="co-order-link" href="#/coach/proposer?mode=groupes" data-per-group hidden>${icon("layers")}Une séance par groupe</a>
        <a class="co-order-link" href="#/coach/reglages">${icon("settings")}Groupes de niveau</a></div>
      <div data-students><p class="computed co-wait">Chargement du groupe…</p></div>
      <section class="coach-card" data-invite-card><h2>${icon("key")}Inviter un élève</h2>
        <p>${ctx.boot?.en_ligne?.site
          ? `Crée un code et donne-le à ton élève : il crée son compte sur <b>${F.escape(ctx.boot.en_ligne.site.replace(/^https?:\/\//, "").replace(/^/, "app."))}/inscription</b> avec ce code, confirme son adresse e-mail, et il arrive directement dans ton groupe ; il choisit ensuite ce qu'il partage avec toi.`
          : `Crée un code et donne-le à ton élève, avec l'adresse du relais (<b>${F.escape(host)}</b>). Dans Foulée, il va dans Réglages → Coach et élèves → «&nbsp;J'ai un code d'invitation&nbsp;», puis choisit ce qu'il partage avec toi.`} Un code sert une seule fois.</p>
        <div class="inline-actions"><button class="btn btn-primary" type="button" data-invite>${icon("plus")}Créer un code d'invitation</button></div>
        <div data-codes></div></section>
      <details class="coach-card co-manage"><summary><h2>${icon("settings")}Gérer les comptes du groupe</h2></summary><div data-accounts></div></details>
    </div>`;

  const studentsBox = page.querySelector("[data-students]");
  page.querySelectorAll("[data-order]").forEach((b) => b.addEventListener("click", () => {
    try { localStorage.setItem(ORDER_KEY, b.dataset.order); } catch (e) { /* rangement du moment seulement */ }
    state.order = b.dataset.order;
    drawStudents(lastList);
  }));
  const codesBox = page.querySelector("[data-codes]");
  const accountsBox = page.querySelector("[data-accounts]");

  let lastList = [];
  let lastPlans = [];
  const drawStudents = (list) => {
    lastList = list;
    page.querySelector("[data-kpis]").innerHTML = list.length ? kpis(list) : "";
    const order = readOrder();
    page.querySelectorAll("[data-order]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.order === order)));
    // Deux groupes de niveau ou plus : une séance différente pour chacun, en un seul envoi
    const perGroup = page.querySelector("[data-per-group]");
    if (perGroup) perGroup.hidden = new Set(list.filter((s) => s.niveau).map((s) => s.niveau.id)).size < 2;
    const shown = sections(list, order), levelled = shown.some((s) => s.genre === "niveau");
    const count = (members) => F.count(members.length, "élève");
    const heads = {
      voir: ({ eleves }) => `<b>${icon("eye")}À voir d'abord</b><span>${count(eleves)} · un mot de ta part, et chacun retrouve sa place</span>`,
      prepa: ({ eleves }) => `<b>${icon("star")}En prépa spécifique</b><span>${count(eleves)} que tu suis de plus près</span>
        ${eleves.length > 1 ? `<a class="btn btn-small btn-ghost" href="#/coach/proposer?eleves=${eleves.map((s) => s.id).join(",")}">${icon("plus")}Proposer à tous</a>` : ""}`,
      niveau: ({ niveau, eleves }) => {
        const vmas = eleves.map((m) => m.vma_kmh).filter(F.isNum);
        return `${levelChip(niveau)}<span>${F.escape(levelRange(niveau))} · ${count(eleves)}${vmas.length ? ` · VMA ${F.dec1(Math.min(...vmas))}–${F.dec1(Math.max(...vmas))}` : ""}</span>
          <a class="btn btn-small btn-ghost" href="#/coach/proposer?groupe=${niveau.id}">${icon("plus")}Proposer au groupe</a>`;
      },
      // des groupes existent : il n'est dans aucun ; sinon, ce sont simplement les autres
      reste: ({ eleves }) => (levelled ? `<b>Sans groupe</b><span>VMA inconnue ou hors des bornes · ${count(eleves)}</span>`
        : shown.length > 1 ? `<b>Les autres élèves</b><span>${count(eleves)}</span>` : ""),
      tous: ({ eleves }) => (shown.length > 1 ? `<b>Les autres élèves</b><span>${count(eleves)}</span>` : ""),
    };
    const FRAME = { voir: "co-first", prepa: "co-prep", niveau: "co-level" };
    const html = shown.map((section) => {
      const head = heads[section.genre](section);
      return `<section class="${FRAME[section.genre] || (levelled ? "co-level" : "")}">${head ? `<header class="co-level-head">${head}</header>` : ""}
        <div class="co-students">${section.eleves.map((m) => card(m, lastPlans)).join("")}</div></section>`;
    }).join("");
    studentsBox.innerHTML = list.length ? html
      : `<div class="co-empty-big">${icon("club")}<b>Personne pour l'instant</b><span>Invite ton premier élève : il te suffit de lui donner un code.</span></div>`;
    studentsBox.querySelectorAll("[data-student]").forEach((el) => el.addEventListener("click", (e) => {
      if (e.target.closest("a, button")) return;
      location.hash = `#/coach/eleve/${el.dataset.student}`;
    }));
    studentsBox.querySelectorAll("[data-prep]").forEach((b) => b.addEventListener("click", async () => {
      const student = list.find((s) => s.id === Number(b.dataset.prep));
      const on = !student.prepa;
      b.disabled = true;
      try {
        await rput(`eleves/${student.id}/prepa`, { prepa: on });
        const group = await rget("groupe");
        slide(() => drawStudents(group.eleves));
        studentsBox.querySelector(`[data-prep="${student.id}"]`)?.focus({ preventScroll: true });
        toast(on ? `${student.nom} est en prépa spécifique, en haut de la page.` : `${student.nom} est de retour avec les autres.`);
      } catch (err) { b.disabled = false; toast(err.message, { error: true }); }
    }));
    accountsBox.innerHTML = list.length ? `<table class="coach-table"><thead><tr><th>Élève</th><th>Identifiant</th><th>Inscrit</th><th>Dernière connexion</th><th></th></tr></thead><tbody>
      ${list.map((s) => `<tr><td><b>${F.escape(s.nom)}</b>${s.actif ? "" : ' <span class="muted">(désactivé)</span>'}</td><td><code>${F.escape(s.identifiant)}</code></td>
        <td>${F.escape(F.dateTime(s.inscrit_le))}</td><td>${F.escape(F.relative(s.derniere_connexion))}</td>
        <td><button class="btn btn-ghost btn-danger btn-small" type="button" data-remove="${s.id}" data-name="${F.escape(s.nom)}">${icon("close")}Retirer</button></td></tr>`).join("")}
      </tbody></table><p class="hint">Retirer un élève : il garde son compte et ses données, sans coach. Ce qu'il partageait, tes séances proposées et vos messages sont effacés. Pour revenir, il lui faudra un nouveau code, ou te choisir de nouveau.</p>`
      : `<p class="computed">Aucun compte élève.</p>`;
    accountsBox.querySelectorAll("[data-remove]").forEach((b) => b.addEventListener("click", async () => {
      if (!(await ask(`Retirer ${b.dataset.name} du groupe ? Son compte et ses données restent. Ce qu'il partageait avec toi, tes séances proposées et vos messages sont effacés. Il sera prévenu.`, "Retirer du groupe"))) return;
      try { await api.del(`/api/coach/eleves/${b.dataset.remove}`); toast("Élève retiré du groupe."); await load(); }
      catch (err) { toast(err.message, { error: true }); }
    }));
  };

  // En ligne, l'invitation est un message prêt à envoyer, avec le lien d'inscription (code rempli) et son QR code
  const online = Boolean(ctx.boot?.en_ligne);
  const invitation = (c) => (online
    ? `Je t'invite dans mon groupe sur Foulée, l'outil d'entraînement du club. Crée ton compte ici : ${window.location.origin}/inscription?code=${c.code}\nLe lien marche une seule fois, jusqu'au ${F.dateLong(c.expire_le.slice(0, 10), { weekday: false })}.`
    : `Relais : ${host}\nCode d'invitation : ${c.code}`);
  const drawCodes = (list, fresh = null) => {
    codesBox.innerHTML = list.length ? `<ul class="coach-codes">${list.map((c) => `<li class="${c.code === fresh ? "fresh" : ""}">
        ${online ? `<img class="coach-qr" src="/api/en-ligne/qr/${F.escape(c.code)}.svg" alt="QR code de l'invitation ${F.escape(c.code)}" width="96" height="96" loading="lazy">` : ""}
        <code class="coach-code">${F.escape(c.code)}</code><span class="muted">valable jusqu'au ${F.escape(F.dateTime(c.expire_le))}</span>
        <button class="btn btn-ghost btn-small" type="button" data-copy="${F.escape(c.code)}">${icon("copy")}${online ? "Copier l'invitation" : "Copier"}</button>
        <button class="btn btn-ghost btn-danger btn-small" type="button" data-cancel="${F.escape(c.code)}">Annuler</button></li>`).join("")}</ul>` : "";
    codesBox.querySelectorAll("[data-copy]").forEach((b) => b.addEventListener("click", async () => {
      const text = invitation(list.find((c) => c.code === b.dataset.copy));
      try { await navigator.clipboard.writeText(text); toast(online ? "Invitation copiée : colle-la dans un message à ton élève." : "Adresse du relais et code copiés."); } catch (e) { toast(b.dataset.copy); }
    }));
    codesBox.querySelectorAll("[data-cancel]").forEach((b) => b.addEventListener("click", async () => {
      try { drawCodes((await api.del(`/api/coach/invitations/${encodeURIComponent(b.dataset.cancel)}`)).invitations); }
      catch (err) { toast(err.message, { error: true }); }
    }));
  };

  const invite = page.querySelector("[data-invite]");
  const createCode = async () => {
    invite.disabled = true;
    try {
      const res = await api.post("/api/coach/invitations");
      drawCodes(res.invitations, res.invitation.code);
    } catch (err) { toast(err.message, { error: true }); }
    invite.disabled = false;
  };
  invite.addEventListener("click", createCode);
  page.querySelector("[data-invite-top]").addEventListener("click", async () => {
    const box = page.querySelector("[data-invite-card]");
    box.scrollIntoView({ behavior: "smooth", block: "center" });
    await createCode();
  });

  // Les coureurs qui ont choisi ce coach à leur première connexion (Foulée en ligne)
  const requestsBox = page.querySelector("[data-requests]");
  const drawRequests = (list = []) => {
    requestsBox.innerHTML = list.length ? `<section class="coach-card co-requests"><h2>${icon("club")}Demandes pour rejoindre ton groupe</h2>
      <ul>${list.map((r) => `<li><span><b>${F.escape(r.nom)}</b> <code>${F.escape(r.identifiant)}</code><small>${F.escape(F.relative(r.le))}</small></span>
        <button class="btn btn-primary btn-small" type="button" data-accept="${r.id}">${icon("check")}Accepter</button>
        <button class="btn btn-ghost btn-small" type="button" data-refuse="${r.id}" data-name="${F.escape(r.nom)}">Refuser</button></li>`).join("")}</ul>
      <p class="hint">Accepté, il rejoint ton groupe, avec ce qu'il a déjà choisi de partager. Refusé, il pourra demander à un autre coach. Foulée le prévient dans les deux cas.</p></section>` : "";
    requestsBox.querySelectorAll("[data-accept]").forEach((b) => b.addEventListener("click", async () => {
      try { const r = await rpost(`demandes/${b.dataset.accept}`); toast(`${r.nom} a rejoint ton groupe.`); await load(); }
      catch (err) { toast(err.message, { error: true }); }
    }));
    requestsBox.querySelectorAll("[data-refuse]").forEach((b) => b.addEventListener("click", async () => {
      if (!(await ask(`Refuser la demande de ${b.dataset.name} ? Il pourra demander à un autre coach.`, "Refuser"))) return;
      try { await rdel(`demandes/${b.dataset.refuse}`); toast("Demande refusée."); await load(); }
      catch (err) { toast(err.message, { error: true }); }
    }));
  };

  async function load() {
    try {
      // les plans, pour le lien sur chaque carte (un relais plus ancien n'en a pas : la carte s'en passe)
      const [group, plans] = await Promise.all([rget("groupe"), rget("plans").catch(() => ({ plans: [] }))]);
      lastPlans = plans.plans || [];
      drawRequests(group.demandes);
      drawStudents(group.eleves);
      drawCodes(group.invitations);
    } catch (err) {
      studentsBox.innerHTML = fail(err.message);
    }
  }
  await load();
  const onNews = () => { if (document.body.contains(studentsBox)) load(); else window.removeEventListener("coach:news", onNews); };
  window.addEventListener("coach:news", onNews);
}
