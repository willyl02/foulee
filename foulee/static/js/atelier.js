// L'Atelier : je compose mes séances moi-même, avec ou sans coach. Course et sports d'endurance en blocs (comme
// un coach les propose), renfo exercice par exercice ; des séances toutes faites pour partir de quelque chose, mes
// séances gardées (reprendre, modifier, enregistrer sous un autre nom), mes séances de renfo faites à reprendre ;
// et l'envoi sur la montre, à la date choisie (calendrier Garmin Connect ou COROS, par le relais du club) ou en .fit.
// En course, le nom s'écrit d'après les blocs (seance-titre.js) et la boîte à outils les pose d'un clic (seance-outils.js).
// Pour un coach (« Proposer une séance » → Renfo), la même page compose une séance de renfo pour ses élèves : « Pour
// qui » en tête, « Ce que l'élève verra » à droite, la même bibliothèque que pour soi, et « Envoyer à … ».
import * as api from "./api.js";
import { blockForm, clone, readBlock, showRest, SPORTS } from "./bloc-editor.js";
import { avatar, blocksHtml, dayStillAhead, renfoHtml, rpost, rput, totalMinutes, vmaFor, watchSummary } from "./coach-ui.js";
import * as F from "./format.js";
import { icon } from "./icons.js";
import { allMuscles, avoided, drawPicker, entryOf, gearDialog, limitsSummary, loadCatalogue, refOf, RUNNER_MUSCLES } from "./atelier-renfo.js";
import { suggestNames } from "./atelier-suggest.js";
import { BLOC, COTE, deCote, deplacer, MAX_TOURS, minutes as renfoMinutes, morceaux, rang, ranger, series as setsOf, titreBloc, TRANSITION } from "./renfo-blocs.js";
import { assembler, dire, lire, nombre, options as modesReps, modeDe } from "./renfo-reps.js";
import { aideHTML } from "./explique.js";
import { animButton, drawThumbs, installAnimTips, thumbHTML, tipOf } from "./renfo-anim.js";
import { openDialog } from "./editor.js";
import { bodyMap, legend, mark } from "./bodymap.js";
import { gearOk, gearSummary, gearText } from "./renfo-materiel.js";
import { takePending } from "./renfo-seance.js";
import { sketchSVG } from "./sketch.js";
import { beam, headline, targetLabel } from "./tiles-renfo.js";
import { ask, askText, choose } from "./fenetres.js";
import { keepFocus } from "./focus.js";
import { guard, release } from "./garde.js";
import { brandOf, myBrand } from "./marques.js";
import { fleches, historique } from "./seance-historique.js";
import { chooser, naming } from "./seance-nom.js";
import { boite, BRIQUES, ecouter } from "./seance-outils.js";
import { FAMILLES, ligne, liste, trouver } from "./seances-types.js";

const RUN_SPORTS = SPORTS.filter(([k]) => k !== "renfo");
const TABS = [["course", "run", "Course et endurance"], ["renfo", "dumbbell", "Renfo"]];
function download({ blob, name }) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = name;
  document.body.append(link);
  link.click();
  setTimeout(() => { URL.revokeObjectURL(link.href); link.remove(); }, 1000);
}

/** Ce qu'une COROS ne prend pas : aucune application ne peut encore y poser une séance de ces sports. */
const NOT_ON_COROS = { renfo: "de renfo", natation: "de natation", cardio: "de cardio", souplesse: "de souplesse" };

/** Une séance pas encore gardée a déjà son numéro : renvoyée le même jour, corrigée ou renommée, elle remplace la première
 *  chez Garmin (ou COROS) au lieu de s'y ajouter. Gardée, elle le garde. */
const draftId = () => `brouillon-${Math.random().toString(36).slice(2, 10)}`;
/** Une préférence de ce navigateur ; sans mémoire (navigation privée), la valeur d'office. */
const recall = (key, fallback) => { try { return localStorage.getItem(`atelier.${key}`) ?? fallback; } catch { return fallback; } };
const narrow = () => window.matchMedia("(max-width: 900px)").matches;
const remember = (key, value) => { try { localStorage.setItem(`atelier.${key}`, value); } catch { /* tant pis */ } };

const AIDE_REPS = { titre: "Combien, et de quel côté ?",
  texte: `Un nombre (15), ou une fourchette (8 à 12) : fais ce que tu peux entre les deux.

Par jambe, par bras, par côté : une série, ce sont les deux côtés. Ta montre fait 15 à gauche, puis 15 à droite, et la récup vient après les deux.

En secondes : ta montre décompte.` };
const AIDE_COTE = { titre: "Le temps de changer de côté",
  texte: `Entre la jambe gauche et la droite, ou un bras et l'autre : le temps de te replacer. Ta montre décompte, puis lance le deuxième côté.

À 0, elle enchaîne tout de suite.` };
const AIDE_LAP = "La montre attend que tu appuies sur sa touche Lap pour passer à la suite. Touche encore pour revenir à un temps.";

const blankRun = (...blocs) => ({ id: draftId(), titre: "", sport: "course", consigne: "", blocs: clone(blocs) });
const blankRenfo = (conf) => ({ id: draftId(), titre: "", consigne: "", echauffement: conf.echauffement !== false, etirements: conf.etirements !== false, exercices: [], circuits: [], cote_s: COTE });

export async function renderAtelier(page, boot, { toast, params = new URLSearchParams(), pour = null }) {
  installAnimTips();
  page.innerHTML = `<div class="at"><p class="hint">Ouverture de l'Atelier…</p></div>`;
  let data;
  let CAT = null;  // le catalogue d'exercices (renfo), chargé à côté
  try {
    [data, CAT] = await Promise.all([api.get("/api/atelier", null, { fresh: true }), loadCatalogue().catch(() => null)]);
    // en ligne : les séances partagées par mes autres comptes ouverts dans ce navigateur
    data.partagees = boot.en_ligne ? await api.get("/api/en-ligne/atelier/partagees", null, { fresh: true }).catch(() => null) : null;
  } catch (err) {
    page.innerHTML = `<div class="at"><p class="error">${F.escape(err.message)}</p></div>`;
    return;
  }
  const watch = myBrand(boot);
  const pending = pour ? null : takePending();  // une séance proposée par la tuile « exercices pour rééquilibrer »
  let conf = data.renfo_reglages || {};
  const levelSeries = (data.niveaux || []).find((n) => n.cle === conf.niveau)?.series || 3;
  const today = F.isoDate(new Date());
  const tomorrow = F.isoDate(F.addDays(new Date(), 1));
  const S = {
    tab: pour || params.get("onglet") === "renfo" || pending ? "renfo" : "course",
    course: blankRun(BRIQUES.echauffement, BRIQUES.seuil, BRIQUES.calme),
    renfo: blankRenfo(conf),
    famille: recall("famille", FAMILLES[0].cle),  // « Toutes faites » : l'endurance, ou la qualité
    date: { course: tomorrow, renfo: data.date_renfo || today },
    link: null,
    bloc: null,  // le bloc où se rangent les exercices qu'on ajoute (son numéro) ; rien : hors bloc
    xp: { open: false, q: "", muscle: "", famille: "", mine: true, mobilite: false, secondaires: false },  // sélecteur
    prop: { focus: "coureur", duree: 20, graine: 0, faite: false },  // « Une séance pour moi »
    view: "seance",  // la carte de droite : la séance, ma semaine, ou la récupération des muscles
  };
  // Pour des élèves : chacun a son matériel et ses limites, pas les miens (tout le catalogue, rien à éviter)
  const gearOf = () => (pour ? null : conf.materiel ?? null);
  // Le matériel manquant des séances toutes faites, recalculé quand « Mon matériel » change
  const missingOf = (t) => t.exercices.filter((e) => { const x = entryOf(CAT, e); return x && !gearOk(x.materiel, gearOf()); }).map((e) => e.nom);
  // … et les exercices qu'on m'a demandé d'éviter (à remplacer d'un clic sur ⟳)
  const avoidedOf = (t) => (pour ? [] : t.exercices.filter((e) => { const x = entryOf(CAT, e); return x && avoided(x, conf); }).map((e) => e.nom));
  if (data.seances.length) S.course = clone(data.seances[0]);
  const nom = naming(() => S.course);
  nom.adopt(!data.seances.length);
  if (pending?.reprise) {
    // une séance du calendrier qu'on reprend : la même (son identifiant), pour qu'« Enregistrer » la change et qu'un nouvel
    // envoi le même jour prenne sa place sur la montre
    const { reprise, date, ...kept } = pending;
    const mine = data.renfo.find((x) => (kept.id ? x.id === kept.id : x.titre.toLowerCase() === kept.titre.toLowerCase()));
    S.renfo = { ...blankRenfo(conf), ...kept, id: mine?.id || kept.id || draftId() };
    if (date >= today) S.date.renfo = date;
  } else if (pending) S.renfo = { ...blankRenfo(conf), ...pending, id: draftId() };
  else if (data.renfo.length) S.renfo = clone(data.renfo[0]);
  if (!S.renfo.exercices.length && !S.renfo.titre && data.modeles_renfo.length) S.renfo = fromTemplate(data.modeles_renfo[0]);
  // Pour des élèves : qui la reçoit, quel jour ; une séance déjà proposée qu'on modifie
  const who = pour ? { eleves: new Set(pour.eleves || []), date: pour.edit?.date || (/^\d{4}-\d{2}-\d{2}$/.test(params.get("date") || "") ? params.get("date") : tomorrow) } : null;
  if (pour?.edit) S.renfo = { ...blankRenfo(conf), ...clone(pour.edit.renfo), id: draftId(), titre: pour.edit.titre, consigne: pour.edit.consigne || "" };
  if (pour) S.date.renfo = who.date;

  function fromTemplate(t) {
    return { id: draftId(), titre: t.titre, consigne: t.consigne || "", echauffement: t.echauffement !== false, etirements: t.etirements !== false,
      exercices: clone(t.exercices) };
  }

  page.innerHTML = pour ? `<div class="at at-pour">${pour.top}<section class="coach-card at-who" data-who></section>
    <div class="at-grid"><aside class="at-lib" aria-label="Séances" data-lib></aside><section class="at-edit coach-card" data-edit></section><aside class="at-side" aria-label="Aperçu" data-side></aside></div></div>`
    : `<div class="at">
    <header class="at-head">
      <div class="at-title"><h1>${icon("atelier")}Atelier</h1>
        <p>Compose tes séances, de course ou de renfo : garde-les, reprends-les, et envoie-les sur ta montre au jour de ton choix.</p></div>
      <div class="segmented at-tabs" role="tablist" aria-label="Sorte de séance">${TABS.map(([k, ico, label]) => `<button type="button" role="tab" data-tab="${k}" aria-selected="${S.tab === k}">${icon(ico)}${label}</button>`).join("")}</div>
    </header>
    <div class="at-grid">
      <aside class="at-lib" aria-label="Séances" data-lib></aside>
      <section class="at-edit coach-card" data-edit></section>
      <aside class="at-side" aria-label="Aperçu" data-side></aside>
    </div>
  </div>`;
  const $ = (sel) => page.querySelector(sel);

  // ------------------------------------------------------------ bibliothèque (colonne de gauche)
  function drawLib() {
    const course = S.tab === "course";
    const mine = course ? data.seances : data.renfo;
    const current = course ? S.course : S.renfo;
    // renfo : la frise des exercices sous le nom, pour reconnaître une séance sans l'ouvrir
    const frise = (exs) => {
      if (course || !CAT || !exs?.length) return "";
      const shown = exs.slice(0, 8);
      return `<span class="at-frise">${shown.map((x) => thumbHTML(entryOf(CAT, x), { still: true, nom: x.nom })).join("")}${exs.length > shown.length ? `<i>+${exs.length - shown.length}</i>` : ""}</span>`;
    };
    const item = (attrs, ico, title, sub, active, exs = null, why = "") => `<button type="button" class="at-item${active ? " active" : ""}" ${attrs}>
      <span class="co-ico">${ico}</span><span><b>${F.escape(title)}</b>${sub ? `<small>${F.escape(sub)}</small>` : ""}${why ? `<em class="at-pour-quoi">${F.escape(why)}</em>` : ""}${frise(exs)}</span></button>`;
    const labels = CAT?.labels || {};
    const extra = !course && CAT ? `${pour ? "" : `
      <section class="at-box at-gear"><div class="at-box-h"><h2>Mon matériel et mes limites</h2><button type="button" class="btn btn-small btn-ghost" data-gear-edit>${icon("edit")}Modifier</button></div>
        <p class="at-gear-sum">${icon("dumbbell")}<span>${F.escape(gearSummary(gearOf(), labels))}</span></p>
        ${limitsSummary(conf, CAT.options) ? `<p class="at-gear-sum">${icon("warning")}<span>À éviter : ${F.escape(limitsSummary(conf, CAT.options))}</span></p>` : ""}</section>`}
      <section class="at-box at-prop"><div class="at-box-h"><h2>${pour ? "Une séance toute prête" : "Une séance pour moi"}</h2></div>
        <label class="field"><span>Objectif</span><select data-prop-focus>${CAT.focus.map((x) => `<option value="${x.cle}" ${S.prop.focus === x.cle ? "selected" : ""}>${F.escape(x.nom)}</option>`).join("")}</select></label>
        <div class="segmented at-prop-dur" role="radiogroup" aria-label="Durée">${CAT.durees.map((d) => `<button type="button" role="radio" data-pdur="${d}" aria-checked="${S.prop.duree === d}">${d} min</button>`).join("")}</div>
        <button type="button" class="btn btn-primary btn-block" data-propose>${icon("bulb")}${S.prop.faite ? "Une autre proposition" : "Proposer une séance"}</button>
        <p class="hint">${F.escape(CAT.focus.find((x) => x.cle === S.prop.focus)?.pour || "")} ${pour ? "Avec ton matériel et à ton niveau (Réglages → Renfo) : ajuste-la pour tes élèves." : `Avec ${F.escape(gearOf() == null ? "tout le matériel" : gearOf().length ? "ton matériel" : "le poids du corps")}, à ton niveau.`}</p></section>` : "";
    $("[data-lib]").innerHTML = `${extra}
      <section class="at-box"><div class="at-box-h"><h2>Mes séances</h2><button type="button" class="btn btn-small btn-ghost" data-new>${icon("plus")}Nouvelle</button></div>
        ${mine.length ? mine.map((s) => `<div class="at-mine">${course ? ligne(`data-mine="${F.escape(s.id)}"`, s, data.vma, { active: s.id === current.id }) : item(`data-mine="${F.escape(s.id)}"`, icon("dumbbell"), s.titre,
          `${s.exercices.length} exercice${s.exercices.length > 1 ? "s" : ""} · ≈ ${renfoMinutes(s)} min`, s.id === current.id, s.exercices)}<button type="button" class="co-mini at-mine-del" data-drop="${F.escape(s.id)}" title="Supprimer « ${F.escape(s.titre)} »" aria-label="Supprimer « ${F.escape(s.titre)} »">${icon("trash")}</button></div>`).join("")
          : `<p class="hint">Pas encore de séance à toi : pars d'une séance toute faite, ajuste-la, puis « Garder dans mes séances ».</p>`}
      </section>
      ${(data.partagees?.[S.tab] || []).length ? `<section class="at-box"><div class="at-box-h"><h2>Partagées avec moi</h2></div>
        ${data.partagees[S.tab].map((s, i) => (course ? ligne(`data-shared="${i}"`, s, data.vma, { sub: `par ${s.de}` }) : item(`data-shared="${i}"`, icon("dumbbell"), s.titre,
          `par ${s.de} · ${s.exercices.length} exercice${s.exercices.length > 1 ? "s" : ""}`, false, s.exercices))).join("")}
      </section>` : ""}
      <section class="at-box"><div class="at-box-h"><h2>Toutes faites</h2></div>
        <p class="hint">Choisis-en une, ajuste-la, puis garde-la dans tes séances si tu veux la refaire.</p>
        ${course ? liste({ famille: S.famille, vma: data.vma, choisie: S.type, court: narrow() && !S.toutes })
          : data.modeles_renfo.map((t, i) => item(`data-template="${i}"`, icon("dumbbell"), t.titre,
            `≈ ${renfoMinutes(t)} min${(CAT ? missingOf(t) : t.materiel_manquant).length ? " · matériel à prévoir" : ""}${CAT && avoidedOf(t).length ? " · à adapter" : ""}`, false, t.exercices, t.pour)).join("")}
      </section>
      ${!course ? `<section class="at-box"><div class="at-box-h"><h2>D'après une séance faite</h2></div>
        ${data.faites.length ? data.faites.slice(0, 8).map((f, i) => item(`data-done="${i}"`, icon("activity"), f.nom,
          `${F.dateShort(f.date)} · ${f.exercices.length} exercice${f.exercices.length > 1 ? "s" : ""}`, false, f.exercices)).join("")
          : `<p class="hint">Tes séances de renfo enregistrées exercice par exercice par ta montre apparaîtront ici, à reprendre telles quelles.</p>`}
      </section>` : ""}`;
    drawThumbs($("[data-lib]"), { lazy: true });
  }

  // ------------------------------------------------------------ éditeur (colonne du milieu)
  /** L'envoi, en bas du formulaire. Une COROS n'a ni renfo ni fichier à copier par câble : ses boutons ne sont pas là. */
  function sendHTML(course) {
    const coros = watch.cle === "coros";
    const refused = coros && NOT_ON_COROS[course ? S.course.sport : "renfo"];
    const how = refused ? `COROS ne laisse pas encore une application créer une séance ${refused} : garde-la ici, et lance ta montre dans le mode de ton choix.`
      : data.montre ? `Elle arrive dans ton ${watch.agenda} au jour choisi ; ${watch.arrive}.`
        : data.relie ? "Un compte coach n'envoie pas de séance sur sa propre montre : le fichier .fit, à copier dans le dossier GARMIN\\NewFiles de ta montre branchée en USB."
          : `Pour l'envoyer directement dans ton calendrier Garmin, relie ce profil au relais Foulée, même sans coach : <a href="#/reglages?section=coach">Réglages → Coach et élèves → « Sans coach »</a>. Sinon, le fichier .fit, à copier dans le dossier GARMIN\\NewFiles de ta montre branchée en USB.`;
    return `<div class="at-send">
        <label class="field"><span>${refused ? "Date de la séance" : "Date sur la montre"}</span><input type="date" data-date value="${S.date[S.tab]}" min="${today}"></label>
        ${data.montre && !refused ? `<button type="button" class="btn btn-primary" data-watch>${icon("watch")}Envoyer sur ma montre</button>` : ""}
        ${coros ? "" : `<button type="button" class="btn" data-fit>${icon("download")}Fichier .fit</button>`}
      </div>
      <p class="hint at-send-hint">${how}</p>`;
  }

  function actionsHTML(course) {
    const current = course ? S.course : S.renfo;
    const mine = (course ? data.seances : data.renfo).some((s) => s.id === current.id);
    const shared = !pour && boot.en_ligne && (boot.utilisateurs || []).length > 1;
    if (pour) return `<div class="at-actions"><div class="at-save">
        <button type="button" class="btn" data-save>${icon("check")}${mine ? "Enregistrer" : "Garder dans mes séances"}</button>
        ${mine ? `<button type="button" class="btn" data-save-as>${icon("copy")}Enregistrer sous…</button>` : ""}
        <button type="button" class="btn btn-ghost" data-print title="La fiche de la séance, avec les dessins : à imprimer, ou « Enregistrer au format PDF » dans la fenêtre d'impression">${icon("print")}Fiche à imprimer</button>
      </div>
      <p class="hint at-send-hint">« ${mine ? "Enregistrer" : "Garder dans mes séances"} » la range dans ta bibliothèque, la même que pour tes séances à toi (Atelier).</p>
      <div class="at-send co-sendbar"><button type="button" class="btn btn-primary" data-pour-send>${icon("check")}<span data-send-label>${F.escape(sendLabel())}</span></button></div></div>`;
    return `<div class="at-actions">
      ${shared ? `<label class="check at-share"><input type="checkbox" data-f="partage" ${current.partage ? "checked" : ""}> Visible depuis mes autres comptes de ce navigateur
        <small>(${F.escape((boot.utilisateurs || []).filter((u) => !u.courant).map((u) => u.prenom).join(", "))}) : à reprendre, ou à envoyer sur leur montre. Enregistre pour partager.</small></label>` : ""}
      <div class="at-save">
        <button type="button" class="btn btn-primary" data-save>${icon("check")}${mine ? "Enregistrer" : "Garder dans mes séances"}</button>
        ${mine ? `<button type="button" class="btn" data-save-as>${icon("copy")}Enregistrer sous…</button>
          <button type="button" class="btn btn-ghost btn-danger" data-drop>${icon("trash")}Supprimer</button>` : ""}
        ${course ? "" : `<button type="button" class="btn btn-ghost" data-print title="La fiche de la séance, avec les dessins : à imprimer, ou « Enregistrer au format PDF » dans la fenêtre d'impression">${icon("print")}Fiche à imprimer</button>`}
      </div>
      <div data-send>${sendHTML(course)}</div>
      <p class="at-link" data-link ${S.link ? "" : "hidden"}>${S.link || ""}</p>
    </div>`;
  }

  function drawEdit() {
    const course = S.tab === "course";
    const box = $("[data-edit]");
    if (course) {
      const s = S.course;
      box.innerHTML = `<div class="at-edit-h"><h2>${icon("edit")}${data.seances.some((x) => x.id === s.id) ? "Ma séance" : "Nouvelle séance"}</h2>
          ${fleches()}<select data-f="sport" aria-label="Sport" title="Sport">${RUN_SPORTS.map(([k, l]) => `<option value="${k}" ${k === s.sport ? "selected" : ""}>${l}</option>`).join("")}</select></div>
        ${chooser()}
        <div data-boite></div>
        <p class="co-lbl">Déroulé</p><div class="co-bforms" data-blocks></div>
        <div class="inline-actions" style="margin:10px 0 4px"><button type="button" class="btn btn-ghost" data-ajouter>${icon("plus")}Ajouter un bloc</button><span class="muted" data-total></span></div>
        <label class="field"><span>Consigne (facultatif)</span><textarea data-f="consigne" rows="2" maxlength="1500" placeholder="Ce qui compte dans cette séance, en une ou deux phrases.">${F.escape(s.consigne || "")}</textarea></label>
        ${actionsHTML(true)}`;
      nom.attach(box, () => { readRun(); drawSide(); });
      drawBlocks();
    } else {
      const s = S.renfo;
      box.innerHTML = `<div class="at-edit-h"><h2>${icon("dumbbell")}${data.renfo.some((x) => x.id === s.id) ? "Ma séance de renfo" : "Nouvelle séance de renfo"}</h2>${fleches()}</div>
        <label class="field"><span>Nom</span><input type="text" data-f="titre" maxlength="80" value="${F.escape(s.titre)}" placeholder="ex. Renfo arrière"></label>
        <div class="rs-list" data-list></div>
        <div class="rs-add">${CAT ? `<button type="button" class="btn" data-xp-toggle aria-expanded="${S.xp.open}">${icon("plus")}Ajouter un exercice</button>
            <button type="button" class="btn" data-bloc-new title="Des exercices qui s'enchaînent, et le tour recommence">${icon("sync")}Ajouter un bloc</button>
            <span class="hint">${CAT.exercices.length} exercices, de la base de Garmin${watch.cle === "coros" ? "." : " : ta montre les affiche."}</span>`
          : `<select data-add aria-label="Ajouter un exercice"><option value="">Ajouter un exercice…</option>
          ${data.bibliotheque.map((f) => `<optgroup label="${F.escape(`${f.nom} (${f.chaine})`)}">${f.exercices.map((e) => `<option value="${F.escape(e.nom)}">${F.escape(`${e.nom} · ${e.dosage}${e.materiel_ok === false ? " · matériel : " + e.materiel : ""}`)}</option>`).join("")}</optgroup>`).join("")}
          <option value="__libre">Un autre exercice (à écrire)</option></select>
          <button type="button" class="btn" data-bloc-new>${icon("sync")}Ajouter un bloc</button>`}</div>
        <div class="xp" data-xp ${S.xp.open && CAT ? "" : "hidden"}></div>
        <p class="rs-cote" data-cote-hors hidden><input type="number" data-f="cote_s" min="0" max="120" step="5" value="${s.cote_s ?? COTE}" aria-label="Temps pour changer de côté, en secondes"><span></span></p>
        <div class="rs-circuit" data-bloc-aide hidden></div>
        <div class="rs-opts"><label class="check"><input type="checkbox" data-f="echauffement" ${s.echauffement !== false ? "checked" : ""}> Échauffement de 5 min au début</label>
          <label class="check"><input type="checkbox" data-f="etirements" ${s.etirements !== false ? "checked" : ""}> Étirements de 5 min à la fin</label></div>
        <label class="field"><span>Consigne (facultatif)</span><input type="text" data-f="consigne" maxlength="500" value="${F.escape(s.consigne || "")}" placeholder="Ce qui compte, en une phrase"></label>
        ${actionsHTML(false)}`;
      drawRows();
      drawPickerPanel();
    }
    wireEdit();
  }

  // Course : les blocs (formulaire partagé avec « Proposer une séance »)
  function readRun() {
    const s = S.course;
    const box = $("[data-blocks]");
    const old = s.blocs;
    s.blocs = [...box.querySelectorAll("[data-block]")].map((el, i) => readBlock(el, old[i]));
    s.sport = $('[data-f="sport"]').value;
    nom.write();                                               // après le sport : à vélo, un footing n'en est pas un
    s.consigne = $('[data-f="consigne"]').value.trim();
    const share = $('[data-f="partage"]');
    if (share) s.partage = share.checked;
  }
  function drawBlocks() {
    const s = S.course;
    nom.write();
    boite($("[data-boite]"), s.blocs);
    const box = $("[data-blocks]");
    box.innerHTML = s.blocs.map((b, i) => blockForm(b, i, s.blocs.length)).join("");
    box.querySelectorAll("[data-block]").forEach((el) => {
      const i = Number(el.dataset.block);
      el.addEventListener("input", () => { showRest(el); readRun(); drawSide(); });
      el.addEventListener("change", (e) => {
        readRun();
        if (["effort", "genre", "unit", "restunit"].includes(e.target.dataset.k)) {
          if (e.target.dataset.k === "effort" && e.target.value === "vma" && !s.blocs[i].pct_vma) s.blocs[i].pct_vma = 70;
          keepFocus(box, drawBlocks);
        } else drawSide();
      });
      el.querySelector("[data-del]").addEventListener("click", () => { readRun(); s.blocs.splice(i, 1); keepFocus(box, drawBlocks); });
      el.querySelector("[data-dup]").addEventListener("click", () => { readRun(); s.blocs.splice(i + 1, 0, clone(s.blocs[i])); keepFocus(box, drawBlocks); });
      el.querySelectorAll("[data-move]").forEach((btn) => btn.addEventListener("click", () => {
        readRun();
        const j = i + Number(btn.dataset.move);
        [s.blocs[i], s.blocs[j]] = [s.blocs[j], s.blocs[i]];
        keepFocus(box, drawBlocks);
      }));
    });
    drawSide();
  }

  // Renfo : les exercices
  function readRenfo() {
    const s = S.renfo;
    s.titre = $('[data-f="titre"]').value.trim();
    s.consigne = $('[data-f="consigne"]').value.trim();
    s.echauffement = $('[data-f="echauffement"]').checked;
    s.etirements = $('[data-f="etirements"]').checked;
    const share = $('[data-f="partage"]');
    if (share) s.partage = share.checked;
    s.circuits = [...$("[data-list]").querySelectorAll("[data-bloc]")].map((bloc) => ({
      tours: Math.max(2, Math.min(MAX_TOURS, Math.round(Number(bloc.querySelector("[data-b=tours]").value)) || 2)),
      repos_s: Math.max(0, Math.min(600, Math.round(Number(bloc.querySelector("[data-b=repos]").value)) || 0)),
      cote_s: Math.max(0, Math.min(120, Math.round(Number(bloc.querySelector("[data-b=cote]").value)) || 0)),
    }));
    s.cote_s = Math.max(0, Math.min(120, Math.round(Number($('[data-f="cote_s"]').value)) || 0));
    s.exercices = [...$("[data-list]").querySelectorAll("[data-row]")].map((row) => {
      const kg = Number(String(row.querySelector("[data-r=kg]").value).replace(",", "."));
      const e = {
        ...(kg > 0 ? { charge_kg: Math.round(Math.min(kg, 500) * 2) / 2 } : {}),
        nom: row.querySelector("[data-r=nom]").value.trim(),
        series: Math.max(1, Math.min(10, Number(row.querySelector("[data-r=series]").value) || 1)),
        reps: repsOf(row),
        recup_s: Math.max(0, Math.min(600, Number(row.querySelector("[data-r=recup]").value) || 0)),
        ...(row.querySelector("[data-lap]").getAttribute("aria-pressed") === "true" ? { recup_libre: true } : {}),
      };
      // l'exercice de Garmin suit le nom : renommé à la main, il se retrouve par son nouveau nom (ou plus du tout)
      const key = entryOf(CAT, { nom: e.nom, garmin: row.dataset.garmin })?.cle;
      if (key) e.garmin = key;
      const bloc = row.closest("[data-bloc]");
      if (bloc) e.circuit = Number(bloc.dataset.bloc);
      return e;
    }).filter((e) => e.nom);
  }
  /** Le temps pour changer de côté ne se montre que s'il sert : un exercice par jambe, dans ce bloc, ou hors des blocs. */
  function drawCote() {
    const used = (rows) => [...rows].some((row) => deCote({ reps: repsOf(row) }));
    const list = $("[data-list]");
    list.querySelectorAll("[data-bloc]").forEach((bloc) => { bloc.querySelector(".rs-cote").hidden = !used(bloc.querySelectorAll("[data-row]")); });
    const apart = $("[data-cote-hors]");
    apart.hidden = !used(list.querySelectorAll(":scope > [data-row]"));
    apart.querySelector("span").innerHTML = aideHTML(`s pour changer de côté${list.querySelector("[data-bloc]") ? ", hors des blocs" : ""}`, AIDE_COTE);
  }
  const repsOf = (row) => assembler(row.querySelector("[data-r=nb]").value, row.querySelector("[data-r=mode]").value, row.querySelector("[data-r=reste]")?.value || "");
  /** Sous la case : « 15 à gauche, puis 15 à droite », ce qui l'accompagne (« tenir 3 s »), ou ce qui ne va pas. */
  function saidReps(reps) {
    const { texte, attention } = dire(reps);
    const reste = lire(reps)?.reste || "";
    return `${texte ? `<span class="${attention ? "rs-mal" : ""}">${F.escape(texte)}</span>` : ""}${reste ? `<span class="rs-reste"><input type="hidden" data-r="reste" value="${F.escape(reste)}">${F.escape(reste.replace(/^[,;(]\s*|\)$/g, ""))}<button type="button" data-reste-off title="Retirer cette précision" aria-label="Retirer « ${F.escape(reste.replace(/^[,;(]\s*|\)$/g, ""))} »">${icon("close")}</button></span>` : ""}`;
  }
  const repsHTML = (reps) => {
    const x = lire(reps);
    return `<div class="rs-cell rs-c-reps"><small>${aideHTML("Répétitions ou durée", AIDE_REPS)}</small>
      <span class="rs-reps"><input type="text" inputmode="text" data-r="nb" maxlength="40" value="${F.escape(x ? nombre(x) : reps || "")}" placeholder="15" aria-label="Combien (15, ou 8 à 12)"><select data-r="mode" aria-label="Répétitions ou secondes, et de quel côté">${modesReps(reps)}</select></span>
      <span class="rs-dit" data-dit>${saidReps(reps)}</span></div>`;
  };
  /** La place d'une ligne dans la séance : une ligne encore sans nom n'y est pas (readRenfo la laisse de côté). */
  function placeOf(row) {
    return [...$("[data-list]").querySelectorAll("[data-row]")].filter((r) => r.querySelector("[data-r=nom]").value.trim()).indexOf(row);
  }
  /** La séance change de forme (un bloc de plus, un exercice ailleurs) : on lit l'écran, on change, on redessine. */
  function reshape(change) {
    readRenfo();
    const pieces = morceaux(S.renfo);
    change(pieces);
    ranger(S.renfo, pieces);
    drawRows();
  }
  const blocsOf = (pieces) => pieces.filter((p) => p.tours);
  /** La récup d'un exercice qui sort d'un bloc : 15 s suffisaient pour passer au suivant, pas pour souffler entre deux séries. */
  const enSeries = (x) => (x.recup_s === TRANSITION ? conf.recup_s ?? 45 : x.recup_s);
  function drawRows() {
    const s = ranger(S.renfo, morceaux(S.renfo));
    const list = $("[data-list]");
    const restName = (bloc) => (bloc ? "Transition (s)" : "Récup (s)");
    // le nom de chaque case, au-dessus d'elle quand la séance tient sur deux lignes par exercice (écran étroit)
    const cell = (cls, label, field) => `<label class="rs-cell ${cls}"><small>${label}</small>${field}</label>`;
    const head = (bloc) => `<div class="rs-head"><span class="rs-c-name">Exercice</span>${bloc ? "" : `<span class="rs-c-series">Séries</span>`}<span class="rs-c-reps">${aideHTML("Répétitions ou durée", AIDE_REPS)}</span><span class="rs-c-kg">Charge (kg)</span><span class="rs-c-recup">${restName(bloc)}</span></div>`;
    let i = -1;
    // ``last`` : le dernier exercice d'un bloc. Après lui, c'est le repos du tour : sa transition reste gardée, cachée
    const line = (bloc) => (e, k, all) => { i += 1; const last = Boolean(bloc) && k === all.length - 1; const x = entryOf(CAT, e); const lacks = x && !gearOk(x.materiel, gearOf()); return `<div class="rs-row" data-row="${i}" data-garmin="${F.escape(e.garmin || "")}">
        ${thumbHTML(x)}<span class="rs-name"><input type="text" data-r="nom" maxlength="60" value="${F.escape(e.nom)}" aria-label="Exercice" autocomplete="off" role="combobox" aria-expanded="false" aria-controls="rs-suggest" aria-autocomplete="list" placeholder="Écris : squat, élastique, fessiers…">${animButton(x)}</span>
        ${bloc ? `<input type="hidden" data-r="series" value="${e.series}">` : cell("rs-c-series", "Séries", `<input type="number" data-r="series" min="1" max="10" value="${e.series}" aria-label="Séries">`)}
        ${repsHTML(e.reps || "")}
        ${cell("rs-c-kg", "Charge<i> (kg)</i>", `<input type="text" inputmode="decimal" data-r="kg" maxlength="6" value="${e.charge_kg ? String(e.charge_kg).replace(".", ",") : ""}" placeholder="—" aria-label="Charge en kilos">`)}
        <div class="rs-cell rs-c-recup"><small>${last ? "Ensuite" : restName(bloc)}</small>${last ? `<span class="rs-apres">repos du tour</span>` : ""}<span class="rs-rest" ${last ? "hidden" : ""}><input type="number" data-r="recup" min="0" max="600" step="15" value="${e.recup_s ?? conf.recup_s ?? 45}" aria-label="${bloc ? "Transition" : "Récupération"} en secondes" ${e.recup_libre ? `readonly title="Touche ici pour revenir à un temps"` : ""}><button type="button" class="rs-lap" data-lap="${i}" aria-pressed="${Boolean(e.recup_libre)}" data-bulle="${AIDE_LAP}" data-bulle-titre="Jusqu'à la touche Lap">Lap</button></span></div>
        <span class="rs-tools">${lacks ? `<span class="co-mini rs-warn" title="${F.escape(`Matériel : ${gearText(x.materiel, CAT.labels)} — pas dans ton matériel`)}">${icon("warning")}</span>` : ""}${x && avoided(x, conf) ? `<span class="co-mini rs-warn" title="À éviter pour toi (Réglages → Renfo) : ⟳ pour un exercice proche">${icon("info")}</span>` : ""}${x && CAT ? `<button type="button" class="co-mini" data-swap="${i}" title="Remplacer par un exercice proche">${icon("sync")}</button>` : ""}<button type="button" class="co-mini" data-del-row="${i}" title="Retirer">${icon("trash")}</button><button type="button" class="co-mini rs-grip" data-grip="${i}" title="Glisse pour changer l'ordre (ou ↑ ↓ au clavier)" aria-label="Déplacer « ${F.escape(e.nom)} »">${icon("grip")}</button></span>
        <div class="rs-prog" data-prog="${i}" hidden></div>
      </div>`; };
    const pieces = morceaux(s);
    const total = blocsOf(pieces).length;
    if (S.bloc !== null && S.bloc >= total) S.bloc = null;
    let n = -1;
    const card = (p) => { n += 1; return `<section class="rs-bloc${n === S.bloc ? " rs-cible" : ""}" data-bloc="${n}" aria-label="Bloc ${n + 1}">
      <header class="rs-bloc-h"><b>Bloc ${n + 1}</b>
        <span class="rs-bloc-f"><label><input type="number" data-b="tours" min="2" max="${MAX_TOURS}" value="${p.tours}" aria-label="Tours du bloc ${n + 1}"> tours</label>
        <label><input type="number" data-b="repos" min="0" max="600" step="15" value="${p.repos_s}" aria-label="Repos après chaque tour du bloc ${n + 1}, en secondes"> s de repos après chaque tour</label>
        <span class="rs-cote" hidden><input type="number" data-b="cote" min="0" max="120" step="5" value="${p.cote_s ?? COTE}" aria-label="Temps pour changer de côté dans le bloc ${n + 1}, en secondes"><span>${aideHTML("s pour changer de côté", AIDE_COTE)}</span></span></span>
        <span class="rs-bloc-t">${total > 1 || pieces.length > 1 ? `<button type="button" class="co-mini co-flip" data-bloc-move="-1" ${pieces[0] === p ? "disabled" : ""} title="Monter le bloc" aria-label="Monter le bloc ${n + 1}">${icon("chevron")}</button><button type="button" class="co-mini" data-bloc-move="1" ${pieces.at(-1) === p ? "disabled" : ""} title="Descendre le bloc" aria-label="Descendre le bloc ${n + 1}">${icon("chevron")}</button>` : ""}
          <button type="button" class="co-mini" data-bloc-dup title="Dupliquer le bloc" aria-label="Dupliquer le bloc ${n + 1}">${icon("copy")}</button><button type="button" class="co-mini" data-bloc-out title="Défaire le bloc : ses exercices restent, en séries" aria-label="Défaire le bloc ${n + 1}">${icon("layers")}</button><button type="button" class="co-mini" data-bloc-del title="Retirer le bloc et ses exercices" aria-label="Retirer le bloc ${n + 1}">${icon("trash")}</button></span></header>
      ${p.exercices.length ? `${head(p)}${p.exercices.map(line(p)).join("")}` : `<p class="hint">Un bloc vide : ajoute ses exercices, ou glisse-les ici par leur poignée.</p>`}
      <button type="button" class="btn btn-ghost btn-small" data-bloc-add>${icon("plus")}Exercice dans ce bloc</button></section>`; };
    list.innerHTML = pieces.length ? pieces.map((p) => (p.tours ? card(p) : `${head(null)}${p.exercices.map(line(null)).join("")}`)).join("")
      : `<p class="co-empty">Aucun exercice : ajoute-en ci-dessous, fais-toi proposer une séance, ou pars d'une séance toute faite.</p>`;
    const aide = $("[data-bloc-aide]");
    aide.hidden = !pieces.length || total > 0;
    aide.innerHTML = total ? "" : `<p class="hint"><b>Un bloc</b> enchaîne ses exercices, une série chacun, puis le tour recommence : 4 fois, par exemple. Ensuite vient le bloc suivant.</p>
      <button type="button" class="btn btn-ghost btn-small" data-bloc-all>${icon("sync")}Mettre ces exercices dans un bloc</button>`;
    drawCote();
    drawThumbs(list);
    drawSide();
  }

  // ------------------------------------------------------------ renfo : carte du corps et sélecteur d'exercices
  const bm = { html: "" };  // la dernière carte dessinée : redessinée telle quelle pendant le calcul suivant
  const mapEl = () => $("[data-bm]");
  const last = { bilan: null };  // le dernier bilan reçu (muscles, progression, récupération)
  function drawMap(muscles) {
    const box = mapEl();
    if (!box) return;
    if (S.view === "recup") {
      // la fatigue qui reste sur chaque muscle au jour choisi : plus c'est marqué, moins il est prêt
      const rec = last.bilan?.recuperation;
      const scores = Object.fromEntries((rec?.muscles || []).map((m) => [m.cle, m.reste]));
      bm.html = `<div class="bm-recup">${bodyMap(scores, CAT?.muscleNames || {}, { interactive: Boolean(CAT), max: 6 })}</div>
        <div class="bm-legend bm-recup-legend" aria-hidden="true"><span>Frais</span>${[1, 2, 3, 4].map((l) => `<i class="bm-r${l}"></i>`).join("")}<span>Fatigué</span></div>`;
      box.innerHTML = bm.html;
      return;
    }
    if (S.view === "semaine") {
      // la carte qui se remplit au fil de la semaine : un muscle est au plus foncé à partir de 8 séries
      const scores = Object.fromEntries((last.bilan?.semaine?.muscles || []).map((m) => [m.cle, m.series]));
      bm.html = `${bodyMap(scores, CAT?.muscleNames || {}, { interactive: Boolean(CAT), max: WEEK_FULL })}${legend()}`;
      box.innerHTML = bm.html;
      return;
    }
    if (!muscles) muscles = last.bilan?.muscles || [];
    const scores = Object.fromEntries(muscles.map((m) => [m.cle, m.series]));
    const labels = CAT?.muscleNames || Object.fromEntries(muscles.map((m) => [m.cle, m.nom]));
    bm.html = `${bodyMap(scores, labels, { interactive: Boolean(CAT) })}${legend()}
      ${CAT ? `<p class="hint at-bm-hint">Un muscle au clic : les exercices qui le font travailler.</p>` : ""}`;
    box.innerHTML = bm.html;
    if (S.xp.open && S.xp.muscle) mark(box, [S.xp.muscle], "bm-sel");
  }
  // Ma semaine : les semaines d'affilée, l'objectif, et les records du mois (le côté jeu du renfo)
  const WEEK_FULL = 8;
  const plural = (n, word) => `${n} ${word}${n > 1 ? "s" : ""}`;
  function drawWeek(w) {
    const pill = $("[data-streak]");
    if (pill && w) {
      pill.hidden = !w.affilee;
      pill.innerHTML = `${icon("flame")}${w.affilee}`;
      pill.title = `${plural(w.affilee, "semaine")} de renfo d'affilée`;
    }
    const box = $("[data-week]");
    if (!box || !w) return;
    const done = w.seances.length;
    const next = w.cette_semaine ? "" : w.affilee ? ` Une séance cette semaine pour passer à ${w.affilee + 1}.` : " Une séance cette semaine pour lancer ta série.";
    box.innerHTML = `<p class="at-streak-big">${icon("flame")}<span><b>${plural(w.affilee, "semaine")}</b> de renfo d'affilée.${F.escape(next)}</span></p>
      <p class="at-week-goal">Cette semaine : <b>${plural(done, "séance")}</b>${w.objectif ? ` sur ${w.objectif}` : ""}${w.series ? ` · ${w.series} séries` : ""}
        ${w.objectif ? `<span class="at-dots" aria-hidden="true">${Array.from({ length: Math.max(w.objectif, done) }, (_, k) => `<i class="${k < done ? "on" : ""}"></i>`).join("")}</span>` : ""}</p>
      <p class="hint">La carte se remplit au fil de la semaine (depuis lundi) : un muscle est au plus foncé à partir de ${WEEK_FULL} séries.</p>
      <p class="co-lbl" style="margin-top:12px">Tes records du mois</p>
      ${w.records.length ? `<ul class="at-records">${w.records.map((r) => `<li>${icon("trophy")}<span><b>${F.escape(r.nom)}</b> ${F.escape(r.texte)}</span><small>${F.escape(F.dateShort(r.date))}</small></li>`).join("")}</ul>`
        : `<p class="hint">Bats ta charge, tes répétitions ou ta durée sur un exercice : ton record arrivera ici, avec son trophée.</p>`}`;
  }
  const hoursText = (h) => (h < 24 ? `${h} h` : `${Math.round(h / 24 * 2) / 2} j`.replace(".", ","));
  function drawRecovery(rec) {
    const alert = $("[data-alert]");
    if (alert) {
      alert.hidden = !rec?.alerte;
      alert.innerHTML = rec?.alerte ? `${icon("warning")}<span>${F.escape(rec.alerte)}</span>` : "";
    }
    const box = $("[data-recup]");
    if (!box || !rec) return;
    const states = { fatigue: "fatigué", recup: "en récupération", leger: "presque frais" };
    const tired = rec.muscles.filter((m) => m.etat !== "leger").sort((a, b) => b.reste - a.reste);
    const day = F.dateLong(rec.pour.slice(0, 10), { weekday: true });
    box.innerHTML = `<p class="hint">Pour le ${F.escape(day.charAt(0).toLowerCase() + day.slice(1))}${rec.pour.slice(0, 10) === today ? ", maintenant" : ", vers 17 h"} : ce qu'il reste des 72 dernières heures (renfo${rec.course_km ? ` et ${F.dec1(rec.course_km)} km de course` : ""}).</p>
      ${tired.length ? `<ul class="at-recup">${tired.map((m) => `<li class="at-recup-${m.etat}"><b>${F.escape(m.nom)}</b><span>${states[m.etat]}${m.pret_dans_h ? ` · prêt dans ${hoursText(m.pret_dans_h)}` : ""}</span></li>`).join("")}</ul>`
        : `<p class="at-recup-ok">${icon("check")}Tous tes muscles sont frais pour ce jour-là.</p>`}
      ${rec.cle ? `<p class="hint">${icon("calendar")} ${rec.cle.course ? "Course" : "Séance clé"} ${rec.cle.jours === 0 ? "le jour même" : rec.cle.jours === 1 ? "le lendemain" : "dans 2 jours"} : « ${F.escape(rec.cle.titre)} ».</p>` : ""}
      ${rec.seances.length ? `<p class="hint">Renfo pris en compte : ${rec.seances.map((x) => `${F.escape(x.nom)} (${F.dateShort(x.date)}, ${x.series} séries)`).join(", ")}.</p>` : ""}
      <p class="hint">Un repère pour placer tes séances (une série laisse sa trace 72 h), pas une mesure.</p>`;
  }
  // La dernière fois et le conseil de progression, sous chaque exercice
  function drawProgress(list) {
    $("[data-list]")?.querySelectorAll("[data-prog]").forEach((box) => {
      const p = list[placeOf(box.closest("[data-row]"))];
      box.hidden = !p?.conseil;
      if (!p?.conseil) { box.innerHTML = ""; return; }
      const c = p.conseil;
      const can = c.charge_kg || c.reps || c.variante;
      const record = p.record ? `<b class="rs-record">Record battu le ${F.escape(F.dateShort(p.derniere.date))} : ${F.escape(p.record.texte)}.</b> ` : "";
      box.classList.toggle("rs-prog-record", Boolean(p.record));
      box.innerHTML = `${icon(p.record ? "trophy" : "trend")}<span>${record}${F.escape(c.texte)}${p.fois > 1 ? ` <small>(${p.fois} fois${p.meilleure_charge ? `, record ${String(p.meilleure_charge).replace(".", ",")} kg` : ""})</small>` : ""}</span>
        ${can ? `<button type="button" class="btn btn-small btn-ghost" data-apply="${box.dataset.prog}">${c.variante && !c.charge_kg ? "Prendre la variante" : "Appliquer"}</button>` : ""}`;
    });
  }
  function applyAdvice(i) {
    readRenfo();
    const advice = last.bilan?.historique?.[i]?.conseil;
    const e = S.renfo.exercices[i];
    if (!advice || !e) return;
    if (advice.variante && !advice.charge_kg) Object.assign(e, { nom: advice.variante.nom, garmin: advice.variante.garmin, reps: advice.variante.reps });
    else {
      if (advice.charge_kg) e.charge_kg = advice.charge_kg;
      if (advice.reps) e.reps = advice.reps;
    }
    drawRows();
    toast(`« ${e.nom} » ajusté pour progresser.`);
  }
  async function swapExercise(i) {
    readRenfo();
    const e = S.renfo.exercices[i];
    let found;
    try { found = (await api.post("/api/renfo/remplacer", { nom: e.nom, garmin: e.garmin || null })).exercices; } catch (err) { toast(err.message, { error: true }); return; }
    const dialog = openDialog(`<div class="dlg dlg-swap"><div class="dlg-head"><h2>Remplacer « ${F.escape(e.nom)} »</h2>
        <p>Le même mouvement, les mêmes muscles d'abord, avec ton matériel et sans ce que tu évites.</p></div>
      <div class="dlg-body">${found.length ? `<div class="xp-list">${found.map((x, k) => `<button type="button" class="xp-item" data-pick="${k}">${thumbHTML(x)}
          <span class="xp-name">${x.conseille ? `<b class="xp-reco" title="Conseillé pour les coureurs">${icon("run")}</b>` : ""}<b>${F.escape(x.nom)}</b><i class="xp-lvl" title="Niveau ${x.niveau} sur 3">${"●".repeat(x.niveau)}${"○".repeat(3 - x.niveau)}</i>${animButton(x, { inside: true })}${x.plus_dur ? `<em class="xp-tag">plus dur</em>` : x.plus_facile ? `<em class="xp-tag">plus facile</em>` : ""}</span>
          <small>${F.escape(Object.entries(x.muscles).filter(([, w]) => w >= 1).map(([m]) => CAT.muscleNames[m]).join(", "))} · ${F.escape(x.conseille && x.materiel_texte ? x.materiel_texte : gearText(x.materiel, CAT.labels))} · ${Math.round(x.proche * 100)} % des mêmes muscles</small>
          <span class="xp-add" aria-hidden="true">${icon("sync")}</span></button>`).join("")}</div>`
        : `<p class="hint">Pas d'autre exercice de ce mouvement avec ton matériel.</p>`}</div>
      <div class="dlg-foot"><button type="button" class="btn btn-ghost" data-exclude>${icon("close")}Ne plus me proposer « ${F.escape(e.nom)} »</button><span class="rs-spacer"></span><button type="button" class="btn" data-cancel>Annuler</button></div></div>`);
    drawThumbs(dialog, { lazy: true });
    dialog.querySelector("[data-cancel]").addEventListener("click", () => dialog.close());
    dialog.addEventListener("click", (ev) => {
      const pick = ev.target.closest("[data-pick]");
      if (!pick) return;
      const x = found[Number(pick.dataset.pick)];
      Object.assign(e, { nom: x.nom, reps: x.reps, ...(x.cle ? { garmin: x.cle } : {}) });
      if (!x.cle) delete e.garmin;
      delete e.charge_kg;
      dialog.close();
      drawRows();
      toast(`« ${x.nom} » à la place.`);
    });
    dialog.querySelector("[data-exclude]").addEventListener("click", async (ev) => {
      const button = ev.currentTarget;
      button.disabled = true;
      try {
        const exclus = [...new Set([...(conf.exclus || []), entryOf(CAT, e) ? refOf(entryOf(CAT, e)) : e.garmin || e.nom])];
        const res = await api.put("/api/settings", { renfo: { ...conf, exclus } });
        if (res.reglages) boot.reglages = res.reglages;
        conf = { ...conf, ...(res.reglages?.renfo || { exclus }) };
        toast(`« ${e.nom} » ne te sera plus proposé (Réglages → Renfo pour le reprendre).`);
      } catch (err) { toast(err.message, { error: true }); button.disabled = false; }
    });
  }
  // Mes favoris : dans les réglages du renfo (le même ordre partout, sur tous mes appareils)
  async function toggleFavorite(entry, on) {
    const ref = refOf(entry);
    const same = (x) => x.toLowerCase() === ref.toLowerCase() || x.toLowerCase() === entry.nom.toLowerCase();
    const favoris = on ? [...(conf.favoris || []).filter((x) => !same(x)), ref] : (conf.favoris || []).filter((x) => !same(x));
    try {
      const res = await api.put("/api/settings", { renfo: { ...conf, favoris } });
      if (res.reglages) boot.reglages = res.reglages;
      conf = { ...conf, ...(res.reglages?.renfo || { favoris }) };
      toast(on ? `« ${entry.nom} » dans tes favoris.` : `« ${entry.nom} » retiré de tes favoris.`);
      return conf.favoris;
    } catch (err) { toast(err.message, { error: true }); return null; }
  }
  /** Un exercice choisi sous le nom qu'on tape : la ligne devient cet exercice (la charge de l'ancien ne le suit pas). */
  function pickName(row, entry) {
    const before = row.dataset.garmin;
    row.querySelector("[data-r=nom]").value = entry.nom;
    row.dataset.garmin = entry.cle || "";
    const at = placeOf(row);
    const fresh = row.hasAttribute("data-fresh");
    readRenfo();
    const e = S.renfo.exercices[at];
    if (fresh) e.reps = entry.reps || e.reps;
    if (before !== (entry.cle || "")) delete e.charge_kg;
    drawRows();
    $("[data-list]").querySelector(`[data-row="${at}"] [data-r=series], [data-row="${at}"] [data-r=nb]`)?.focus();
  }
  function addExercise(entry) {
    readRenfo();
    const pieces = morceaux(S.renfo);
    const bloc = S.bloc === null ? null : blocsOf(pieces)[S.bloc];
    const rest = bloc ? TRANSITION : conf.recup_s ?? 45;
    const timed = entry && /\bs\b/.test(entry.reps || "");
    // toute la séance est à la touche Lap : le nouvel exercice aussi
    const lap = S.renfo.exercices.length && S.renfo.exercices.every((x) => x.recup_libre) ? { recup_libre: true } : {};
    const added = entry
      ? { nom: entry.nom, series: entry.conseille && entry.series !== 3 ? entry.series : levelSeries, reps: entry.reps,
        recup_s: timed ? Math.min(30, rest) : rest, ...lap, ...(entry.cle ? { garmin: entry.cle } : {}) }
      : { nom: "", series: levelSeries, reps: "12", recup_s: rest, ...lap };
    if (bloc) bloc.exercices.push(added);
    else pieces.push({ exercices: [added] });
    const at = pieces.flatMap((p) => p.exercices).indexOf(added);
    ranger(S.renfo, pieces);
    drawRows();
    const last = $("[data-list]").querySelector(`[data-row="${at}"]`);
    if (!entry) { last?.setAttribute("data-fresh", ""); last?.querySelector("[data-r=nom]")?.focus(); }
    else { last?.classList.add("rs-new"); toast(`« ${entry.nom} » ajouté ${bloc ? `au bloc ${S.bloc + 1}` : "à ta séance"}.`); }
  }
  function drawPickerPanel() {
    const box = $("[data-xp]");
    if (!box || !CAT) return;
    box.hidden = !S.xp.open;
    $("[data-xp-toggle]")?.setAttribute("aria-expanded", String(S.xp.open));
    mark(mapEl(), S.xp.open && S.xp.muscle ? [S.xp.muscle] : [], "bm-sel");
    if (!S.xp.open) return;
    return drawPicker(box, CAT, S.xp, gearOf(), {
      onAdd: addExercise,
      onPreview: (entry) => mark(mapEl(), entry ? allMuscles(entry) : [], "bm-pv"),
      onFilters: () => mark(mapEl(), S.xp.muscle ? [S.xp.muscle] : [], "bm-sel"),
      onClose: () => { S.xp.open = false; drawPickerPanel(); },
      onFavorite: toggleFavorite,
      limits: conf,
    });
  }
  function openPicker(filters = {}) {
    if (!CAT || S.tab !== "renfo") return;
    Object.assign(S.xp, { open: true, q: "", famille: "" }, filters);
    const picker = drawPickerPanel();
    const box = $("[data-xp]");
    box?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    if (!filters.muscle) picker?.focus();
  }
  // La carte du corps (colonne de droite) : un muscle survolé souligne les exercices qui le travaillent ; au clic,
  // le sélecteur s'ouvre sur ce muscle
  const side = $("[data-side]");
  side.addEventListener("click", (e) => {
    const view = e.target.closest("[data-view]");
    if (view) {
      S.view = view.dataset.view;
      side.querySelectorAll("[data-view]").forEach((x) => { const on = x.dataset.view === S.view; x.setAttribute("aria-selected", String(on)); });
      $("[data-recup]").hidden = S.view !== "recup";
      $("[data-week]").hidden = S.view !== "semaine";
      $("[data-balance]").hidden = S.view !== "seance";
      drawMap();
      return;
    }
    const m = e.target.closest("[data-muscle], [data-mfilter]");
    if (!m) return;
    openPicker({ muscle: m.dataset.muscle || m.dataset.mfilter });
  });
  side.addEventListener("mouseover", (e) => {
    if (S.tab !== "renfo" || !CAT) return;
    const m = e.target.closest("[data-muscle]")?.dataset.muscle;
    $("[data-list]")?.querySelectorAll("[data-row]").forEach((row, i) => {
      const x = entryOf(CAT, S.renfo.exercices[i]);
      row.classList.toggle("rs-hl", Boolean(m && x && (x.muscles[m] || 0) > 0));
    });
  });
  side.addEventListener("mouseleave", () => $("[data-list]")?.querySelectorAll(".rs-hl").forEach((r) => r.classList.remove("rs-hl")));

  async function propose(button) {
    if (!(await mayReplace())) return;
    button.disabled = true;
    try {
      const r = await api.post("/api/renfo/proposer", { focus: S.prop.focus, duree: S.prop.duree, graine: Date.now() % 1000003 });
      S.renfo = { ...blankRenfo(conf), titre: r.titre, consigne: r.consigne, exercices: r.exercices, echauffement: r.echauffement, etirements: r.etirements };
      S.prop.faite = true;
      S.link = null;
      drawLib();
      drawEdit();
      settled();
      toast(`${r.exercices.length} exercices proposés : ajuste-les, puis garde la séance si elle te plaît.`);
      if (window.innerWidth < 900) $("[data-edit]").scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (err) {
      toast(err.message, { error: true });
      button.disabled = false;
    }
  }

  // ------------------------------------------------------------ aperçu (colonne de droite)
  /** Le nom et le commentaire que Garmin Connect (ou COROS) montrera, demandés au serveur : c'est lui qui les écrit en envoyant. */
  const garmin = { shown: null, timer: null, asked: 0 };
  function drawGarmin() {
    const box = $("[data-chez-garmin]");
    if (!box) return;
    const show = () => {
      const seen = $("[data-chez-garmin]");
      if (!seen || !garmin.shown) return;
      const { nom: name, commentaire, refus: refused } = garmin.shown;
      seen.innerHTML = refused ? `<p class="hint">${F.escape(refused)}</p>` : name ? `<div class="co-prevcard at-comment"><b>${F.escape(name)}</b><p>${F.escape(commentaire)}</p></div>
        <p class="hint">Son calendrier ne montre que le nom : le détail est dans le commentaire, à l'ouverture de la séance.</p>` : `<p class="hint">Compose ta séance : tu verras ici ce que ${watch.nom} en montrera.</p>`;
    };
    show();
    clearTimeout(garmin.timer);
    const asked = ++garmin.asked;
    garmin.timer = setTimeout(async () => {
      try {
        const answer = await api.post("/api/atelier/apercu", { seance: S.course, ...(watch.cle === "coros" ? { marque: "coros" } : {}) });
        if (asked === garmin.asked) { garmin.shown = answer; show(); }   // une réponse en retard n'efface pas la dernière
      } catch { /* sans réseau : le dernier aperçu reste */ }
    }, garmin.shown ? 300 : 0);
  }
  // « Annuler » et « Rétablir » : la course a son passé, le renfo le sien
  const past = historique({
    fil: () => S.tab,
    lire: () => (S.tab === "course" ? { seance: S.course, type: S.type } : { seance: S.renfo }),
    poser: ({ seance, type }) => {
      if (S.tab === "course") { Object.assign(S, { course: seance, type }); nom.adopt(); } else S.renfo = seance;
      drawLib();
      keepFocus($("[data-edit]"), drawEdit);
    },
  });
  let balanceTimer = null;
  function drawSide() {
    past.noter();
    const side = $("[data-side]");
    if (S.tab === "course") {
      const s = S.course;
      const vma = vmaFor(s.sport, data.vma);
      const t = totalMinutes(s.blocs, vma);
      side.innerHTML = `<section class="coach-card at-preview"><h2>${icon("eye")}Sur ta montre</h2>
        <div class="co-prevcard"><div class="co-prevhead"><b>${F.escape(s.titre || "Nom de la séance")}</b>
          <span>${F.escape([t.minutes ? `≈ ${F.duration(t.minutes * 60, { short: true })}` : "", t.km ? `≈ ${F.dec1(t.km)} km` : ""].filter(Boolean).join(" · "))}</span></div>
          <div class="at-sketch">${sketchSVG(s.blocs, { vma: data.vma, height: 34 })}</div>
          ${blocksHtml(s.blocs, vma)}${s.consigne ? `<p class="co-consigne">« ${F.escape(s.consigne)} »</p>` : ""}</div>
        <p class="hint">${!vmaFor(s.sport, true) ? "Pas d'allure au kilomètre pour ce sport : ta montre rappelle le pourcentage, ou surveille ta zone de FC." : vma ? `Allures calculées sur ta VMA de ${F.dec1(data.vma)} km/h (Réglages → Moi) : sur la montre, une fourchette de ± 3 %.` : "Donne ta VMA dans Réglages → Moi pour voir les allures."}</p></section>
        ${data.montre ? `<section class="coach-card at-garmin"><h2>${icon("calendar")}Dans ton calendrier ${watch.nom}</h2><div data-chez-garmin></div></section>` : ""}`;
      drawGarmin();
      $("[data-total]") && ($("[data-total]").textContent = t.minutes ? `Durée totale : ${F.duration(t.minutes * 60, { short: true })}${t.km ? ` · environ ${F.dec1(t.km)} km` : ""}` : "");
      return;
    }
    const s = S.renfo;
    if (pour) S.view = "seance";
    const chosen = pour ? pour.students.filter((x) => who.eleves.has(x.id)) : [];
    // la séance d'un coup d'œil, exercice par exercice : ce que verra l'élève ; ou, pour soi, ce qui attend, bloc par bloc
    const when = pour ? who.date : S.date.renfo;
    const overview = `<section class="coach-card at-preview" data-deroule><h2>${pour ? `${icon("eye")}Ce que l'élève verra` : `${icon("layers")}Le déroulé`}</h2>
      <div class="co-prevcard"><div class="co-prevhead"><b>${F.escape(s.titre || "Titre de la séance")}</b>
        <span>${F.escape([when ? F.dateLong(when) : "", chosen.length ? `pour ${chosen.length > 2 ? `${chosen.length} élèves` : chosen.map((x) => x.nom).join(" et ")}` : ""].filter(Boolean).join(" · "))}</span></div>
        ${s.exercices.length ? renfoHtml(s, { anim: (e) => entryOf(CAT, e)?.anim, muscles: (e) => entryOf(CAT, e)?.muscles }) : `<p class="co-empty">Ajoute des exercices : ils s'affichent ici${pour ? " comme dans son calendrier" : ", dans l'ordre"}.</p>`}
        ${s.consigne ? `<p class="co-consigne">« ${F.escape(s.consigne)} »</p>` : ""}</div>
      ${pour ? `<p class="hint">Dans son calendrier Foulée, exercice par exercice avec les dessins ; sur sa montre (si elle est reliée), chaque exercice de la base de Garmin, ses répétitions et sa charge.</p>` : ""}</section>`;
    side.innerHTML = `${pour ? overview : ""}<section class="coach-card at-preview"><h2>${icon("balance")}${pour ? "La séance" : "Ta séance"}${pour ? "" : `<span class="at-streak" data-streak hidden></span>`}</h2>
      <p class="at-sum">${s.exercices.length} exercice${s.exercices.length > 1 ? "s" : ""}${s.circuits?.length ? ` en ${s.circuits.length > 1 ? `${s.circuits.length} blocs` : `un bloc × ${s.circuits[0].tours}`}` : ""} · ${setsOf(s)} séries · ≈ ${renfoMinutes(s)} min</p>
      <div class="at-alert" data-alert hidden></div>
      ${CAT && !pour ? `<div class="segmented at-view" role="tablist" aria-label="Carte">${[["seance", "Ta séance"], ["semaine", "Ta semaine"], ["recup", "Récupération"]].map(([k, l]) => `<button type="button" role="tab" data-view="${k}" aria-selected="${S.view === k}">${l}</button>`).join("")}</div>` : ""}
      <div class="at-bm" data-bm>${bm.html || ""}</div>
      <div data-recup ${S.view === "recup" ? "" : "hidden"}></div>
      <div data-week ${S.view === "semaine" ? "" : "hidden"}></div>
      <div data-balance ${S.view === "seance" ? "" : "hidden"}><p class="hint">Calcul de l'équilibre…</p></div></section>${pour ? "" : overview}`;
    clearTimeout(balanceTimer);
    balanceTimer = setTimeout(async () => {
      const box = $("[data-balance]");
      if (!box) return;
      try {
        const r = await api.post("/api/atelier/renfo/bilan", { seance: s, date: S.date.renfo });
        const b = r.equilibre;
        last.bilan = r;
        // ma progression, ma récupération, ma semaine : à moi, pas à mes élèves
        if (!pour) {
          drawProgress(r.historique || []);
          drawRecovery(r.recuperation);
          drawWeek(r.semaine);
        }
        drawMap(S.view === "seance" ? r.muscles : null);
        const worked = new Set(r.muscles.map((m) => m.cle));
        const gaps = RUNNER_MUSCLES.filter((m) => !worked.has(m));
        box.innerHTML = `${b.zone === "vide" ? `<p class="hint">Rien à ranger devant ou derrière pour l'instant.</p>`
          : `${headline(b, { compact: true })}${beam(b, { compact: true, target: r.cible })}<p class="hint">${F.escape(targetLabel(r.cible))} (Réglages → Renfo).</p>`}
          ${s.exercices.length ? `<p class="hint at-poids">${aideHTML("Comment c'est compté", { titre: "Une série ne vaut pas toujours 1", texte: `10 répétitions, ou 30 secondes, sans charge : 1 série.
Plus de répétitions ou plus de charge : elle compte davantage. Moins : elle compte moins.
Par exemple, 20 répétitions valent environ 1,6 série, et une seule répétition, 0,2.`, note: "C'est un repère : Foulée ne sait pas si la dernière répétition était dure." })}</p>` : ""}
          ${r.muscles.length ? `<p class="co-lbl" style="margin-top:12px">Muscles travaillés</p><div class="at-muscles">${r.muscles.sort((a, c) => c.series - a.series).slice(0, 10).map((m) => `<button type="button" data-mfilter="${m.cle}" title="Les exercices pour ce muscle">${F.escape(m.nom)}<small>${String(m.series).replace(".", ",")}</small></button>`).join("")}</div>` : ""}
          ${CAT && s.exercices.length && gaps.length ? `<p class="co-lbl" style="margin-top:12px">À compléter pour un coureur</p><div class="at-muscles at-gaps">${gaps.map((m) => `<button type="button" data-mfilter="${m}" title="Les exercices pour ce muscle">${icon("plus")}${F.escape(CAT.muscleNames[m] || m)}</button>`).join("")}</div>` : ""}`;
      } catch (err) { box.innerHTML = `<p class="hint">${F.escape(err.message)}</p>`; }
    }, 250);
  }

  // ------------------------------------------------------------ pour des élèves (coach) : pour qui, et l'envoi
  function drawWho() {
    if (!pour) return;
    const { students, levels, watchers, edit } = pour;
    const box = $("[data-who]");
    box.innerHTML = `<h2>${icon("club")}Pour qui</h2>
      ${students.length ? `${!edit && levels.length ? `<div class="co-levels-pick"><span>Cocher un groupe :</span>${levels.map((g) => `<button type="button" class="lv-pick lv-${F.escape(g.couleur || "gris")}" data-level-pick="${g.id}">${F.escape(g.nom)}<small>${students.filter((x) => x.niveau?.id === g.id).length}</small></button>`).join("")}</div>` : ""}
        <div class="co-pick">${students.map((x) => `<label class="co-pickone${edit ? " locked" : ""}"><input type="checkbox" value="${x.id}" ${who.eleves.has(x.id) ? "checked" : ""} ${edit ? "disabled" : ""}>
          ${avatar(x.nom, { size: "sm" })}<span>${F.escape(x.nom)}${x.montre?.relie && x.montre.coach_peut_envoyer ? `<i class="co-watchmini" title="Montre reliée">${icon("watch")}</i>` : ""}<small>${x.niveau ? F.escape(x.niveau.nom) : "sans groupe"}</small></span></label>`).join("")}</div>
        <div class="at-who-foot">
          <label class="field"><span>Date de la séance</span><input type="date" data-who-date value="${who.date}"></label>
          ${!edit && students.length > 1 ? `<span class="at-who-all"><button type="button" class="btn btn-ghost btn-small" data-who-all>Tout le groupe</button><button type="button" class="btn btn-ghost btn-small" data-who-none>Personne</button></span>` : ""}
          ${watchers.length && !edit?.montre ? `<label class="co-check"><input type="checkbox" data-to-watch checked><span>${icon("watch")} Envoyer aussi sur leur montre (élèves qui l'ont reliée : ${F.escape(watchers.map((w) => w.nom.split(" ")[0]).join(", "))})</span></label>` : ""}
          ${edit?.montre ? `<p class="hint">${icon("watch")} Déjà sur sa montre : elle y sera remplacée par la version modifiée.</p>` : ""}
        </div>` : `<p class="co-empty">Ton groupe est vide : <a href="#/coach">invite un élève</a> d'abord.</p>`}`;
    const sync = () => {
      box.querySelectorAll(".co-pick input").forEach((c) => { c.checked = who.eleves.has(Number(c.value)); });
      box.querySelectorAll("[data-level-pick]").forEach((btn) => {
        const members = students.filter((x) => x.niveau?.id === Number(btn.dataset.levelPick));
        btn.setAttribute("aria-pressed", String(members.length > 0 && members.every((x) => who.eleves.has(x.id))));
      });
      page.querySelectorAll("[data-send-label]").forEach((el) => { el.textContent = sendLabel(); });
      drawSide();
    };
    box.addEventListener("change", (e) => {
      if (e.target.matches(".co-pick input")) {
        if (e.target.checked) who.eleves.add(Number(e.target.value)); else who.eleves.delete(Number(e.target.value));
        sync();
      } else if (e.target.matches("[data-who-date]")) { who.date = e.target.value; S.date.renfo = who.date; drawSide(); }
    });
    box.addEventListener("click", (e) => {
      const level = e.target.closest("[data-level-pick]");
      if (level) {
        const members = students.filter((x) => x.niveau?.id === Number(level.dataset.levelPick));
        const allIn = members.every((x) => who.eleves.has(x.id));
        members.forEach((x) => (allIn ? who.eleves.delete(x.id) : who.eleves.add(x.id)));
      } else if (e.target.closest("[data-who-all]")) students.forEach((x) => who.eleves.add(x.id));
      else if (e.target.closest("[data-who-none]")) who.eleves.clear();
      else return;
      sync();
    });
    // « Envoyer » est en haut, et sous la séance, qui se redessine : on écoute la page
    page.querySelector(".at-pour").addEventListener("click", (e) => { if (e.target.closest("[data-pour-send]")) sendToStudents(); });
    sync();
  }
  function sendLabel() {
    const chosen = pour.students.filter((x) => who.eleves.has(x.id));
    return pour.edit ? "Enregistrer" : chosen.length > 1 ? `Envoyer à ${chosen.length} élèves` : chosen.length ? `Envoyer à ${chosen[0].nom.split(" ")[0]}` : "Envoyer";
  }
  async function sendToStudents() {
    const busy = (on) => page.querySelectorAll("[data-pour-send]").forEach((btn) => { btn.disabled = on; });
    readRenfo();
    const s = S.renfo;
    const ids = pour.students.filter((x) => who.eleves.has(x.id)).map((x) => x.id);
    if (!ids.length) { toast("Choisis au moins un élève."); return; }
    if (!s.titre) { toast("Donne un titre à la séance."); $('[data-f="titre"]').focus(); return; }
    if (!s.exercices.length) { toast("Ajoute au moins un exercice."); return; }
    if (!who.date) { toast("Choisis la date de la séance."); return; }
    if (!pour.edit && !(await dayStillAhead(who.date))) return;
    const body = { eleves: ids, date: who.date, titre: s.titre, sport: "renfo",
      renfo: { exercices: s.exercices, echauffement: s.echauffement !== false, etirements: s.etirements !== false, circuits: s.circuits || [], cote_s: s.cote_s ?? COTE, consigne: s.consigne || "" } };
    busy(true);
    try {
      let sent = [];
      if (pour.edit) { await rput(`propositions/${pour.edit.id}`, body); sent = [pour.edit.id]; }
      else sent = ((await rpost("propositions", body)).propositions || []).map((p) => p.id);
      const names = pour.students.filter((x) => who.eleves.has(x.id)).map((x) => x.nom.split(" ")[0]);
      let watched = "";
      if ($("[data-to-watch]")?.checked && pour.watchers.some((w) => who.eleves.has(w.id))) {
        try { watched = ` ${watchSummary(await api.post("/api/coach/montres", { propositions: sent }))}`; }
        catch (err) { watched = ` Montres : ${err.message}`; }
      }
      toast((pour.edit ? "Séance modifiée." : `Séance envoyée à ${names.length > 2 ? `${names.length} élèves` : names.join(" et ")} : elle arrive dans ${names.length > 1 ? "leur" : "son"} calendrier.`) + watched);
      release();
      location.hash = ids.length === 1 ? `#/coach/eleve/${ids[0]}` : "#/coach";
    } catch (err) {
      toast(err.message, { error: true });
      busy(false);
    }
  }

  // ------------------------------------------------------------ la fiche à imprimer (ou à garder en PDF)
  // Une page A4 : chaque exercice avec son dessin, son dosage, sa consigne et une case par série à cocher pendant la
  // séance ; la carte des muscles en bas. Elle s'imprime seule (le reste de la page est caché à l'impression).
  function printSheet() {
    readRenfo();
    const s = S.renfo;
    if (!s.exercices.length) { toast("Ajoute au moins un exercice."); return; }
    const kg = (v) => String(v).replace(".", ",");
    let i = -1;
    const cardOf = (rounds) => (e, k, all) => {
      i += 1;
      const x = entryOf(CAT, e);
      const sets = rounds || e.series;
      const muscles = x ? Object.entries(x.muscles).filter(([, w]) => w >= 1).map(([m]) => CAT.muscleNames[m]).join(", ") : "";
      const tip = tipOf(x);
      return `<article class="ps-ex">
        <div class="ps-pic">${thumbHTML(x, { still: true, nom: e.nom })}</div>
        <div class="ps-txt"><h3><span class="ps-n">${i + 1}</span>${F.escape(e.nom)}</h3>
          <p class="ps-dose"><b>${rounds ? F.escape(e.reps || "—") : `${sets} × ${F.escape(e.reps || "—")}`}</b>${e.charge_kg ? ` · ${kg(e.charge_kg)} kg` : ""}${!rounds && s.cote_s && deCote(e) ? ` · ${s.cote_s} s pour changer de côté` : ""}${rounds && k === all.length - 1 ? "" : ` · ${rounds ? "transition" : "récup"} ${e.recup_libre ? "libre (touche Lap)" : `${e.recup_s ?? 45} s`}`}</p>
          ${tip ? `<p class="ps-tip">${F.escape(tip)}</p>` : ""}
          ${muscles ? `<p class="ps-mus">${F.escape(muscles)}</p>` : ""}
          <p class="ps-boxes" aria-label="${sets} ${rounds ? "tours" : "séries"} à cocher">${"<i></i>".repeat(sets)}</p></div>
      </article>`;
    };
    const pieces = morceaux(s).filter((p) => p.exercices.length);
    const loops = blocsOf(pieces);
    const cards = pieces.map((p) => `${p.tours ? `<h2 class="ps-bloc">${F.escape(titreBloc(loops.indexOf(p) + 1, p))}</h2>` : loops.length ? `<h2 class="ps-bloc">En séries</h2>` : ""}${p.exercices.map(cardOf(p.tours)).join("")}`).join("");
    const scores = Object.fromEntries((last.bilan?.muscles || []).map((m) => [m.cle, m.series]));
    const day = S.date.renfo ? F.dateLong(S.date.renfo, { weekday: true }) : "";
    const sheet = document.createElement("div");
    sheet.className = "print-sheet";
    sheet.innerHTML = `<header class="ps-head"><div><h1>${F.escape(s.titre || "Séance de renfo")}</h1>
        <p>${[day && `Pour le ${day.charAt(0).toLowerCase()}${day.slice(1)}`, `${s.exercices.length} exercices`, `${setsOf(s)} séries`, `≈ ${renfoMinutes(s)} min`].filter(Boolean).map(F.escape).join(" · ")}</p></div>
        <span class="ps-brand">${icon("dumbbell")}Foulée</span></header>
      ${s.consigne ? `<p class="ps-consigne">« ${F.escape(s.consigne)} »</p>` : ""}
      <p class="ps-plan">${[s.echauffement !== false ? "Échauffement 5 min" : "", loops.length > 1 ? "Les blocs dans l'ordre : tous les tours de l'un, puis le suivant" : "Les exercices dans l'ordre", s.etirements !== false ? "Étirements 5 min" : ""].filter(Boolean).map(F.escape).join("  →  ")}</p>
      <div class="ps-list">${cards}</div>
      <footer class="ps-foot">${Object.keys(scores).length ? `<div class="ps-map">${bodyMap(scores, CAT?.muscleNames || {})}</div>` : ""}
        <p>Coche une case à chaque série${loops.length ? " (une par tour dans un bloc)" : ""}. Les muscles en couleur : ceux que la séance fait travailler, plus c'est foncé, plus ils travaillent.</p></footer>`;
    document.querySelector(".print-sheet")?.remove();
    document.body.append(sheet);
    drawThumbs(sheet);
    document.body.classList.add("printing");
    const done = () => { document.body.classList.remove("printing"); sheet.remove(); };
    addEventListener("afterprint", done, { once: true });
    window.print();
  }

  // ------------------------------------------------------------ actions
  const current = () => (S.tab === "course" ? S.course : S.renfo);
  const read = () => (S.tab === "course" ? readRun() : readRenfo());

  // Chaque séance telle qu'elle s'est ouverte, a été gardée ou envoyée : au-delà, il y a du travail à perdre
  const opened = {};
  const settled = () => { read(); opened[S.tab] = JSON.stringify(current()); };
  const changed = (tab) => tab in opened && JSON.stringify(tab === "course" ? S.course : S.renfo) !== opened[tab];
  guard(() => {
    if (!$("[data-edit]")?.isConnected) return null;
    read();
    if (!TABS.some(([tab]) => changed(tab))) return null;
    return pour ? { titre: "Quitter sans envoyer la séance ?", texte: "Ce que tu as composé sera perdu." }
      : { titre: "Quitter sans garder ta séance ?", texte: "Tes changements seront perdus. « Garder dans mes séances » les enregistre." };
  });
  /** Une autre séance prend la place de celle qu'on compose : on demande si elle a changé. */
  async function mayReplace() {
    read();
    return !changed(S.tab) || ask("Remplacer la séance en cours ? Tes changements ne sont pas gardés.", "Remplacer");
  }
  const valid = () => {
    read();
    const s = current();
    if (!s.titre) { toast("Donne un nom à ta séance."); $('[data-f="titre"]').focus(); return false; }
    if (S.tab === "renfo" && !s.exercices.length) { toast("Ajoute au moins un exercice."); return false; }
    if (S.tab === "course" && !s.blocs.length) { toast("Ajoute au moins un bloc."); return false; }
    return true;
  };
  async function store(list) {
    if (S.tab === "course") data.seances = (await api.put("/api/atelier/seances", { seances: list })).seances;
    else data.renfo = (await api.put("/api/renfo/seances", { seances: list })).seances;
    return S.tab === "course" ? data.seances : data.renfo;
  }
  async function save(asNew = false) {
    if (!valid()) return;
    const s = current();
    const mine = S.tab === "course" ? data.seances : data.renfo;
    let target = { ...clone(s) };
    if (asNew) {
      const name = await askText("Nom de la nouvelle séance", { value: `${s.titre} (2)` });
      if (!name) return;
      target = { ...target, id: "", titre: name.slice(0, 80) };
      if (target.titre !== s.titre) delete target.titres;        // un nom choisi à la main
    }
    // Renommée : est-ce la même séance sous un autre nom, ou une nouvelle, faite à partir d'elle ? On ne peut pas le deviner.
    const before = asNew ? null : mine.find((x) => x.id === target.id);
    if (before && before.titre !== target.titre) {
      const wish = await choose("Tu as changé le nom de la séance", `Elle s'appelait « ${before.titre} ». Tu peux la remplacer par « ${target.titre} », ou garder les deux.`,
        [["remplacer", "Remplacer l'ancienne"], ["nouvelle", "Garder les deux"]]);
      if (!wish) return;
      if (wish === "nouvelle") target.id = "";
    }
    const same = mine.find((x) => x.titre.toLowerCase() === target.titre.toLowerCase() && x.id !== target.id);
    if (same && !(await ask(`Remplacer « ${same.titre} » ? Tu as déjà une séance de ce nom.`, "Remplacer"))) return;
    if (same) target.id = same.id;
    const known = mine.some((x) => x.id === target.id);
    const list = known ? mine.map((x) => (x.id === target.id ? target : x)) : [...mine, target];
    try {
      const after = await store(list);
      const kept = after.find((x) => x.titre === target.titre) || after.at(-1);
      if (S.tab === "course") { S.course = clone(kept); nom.adopt(); } else S.renfo = clone(kept);
      toast(`« ${kept.titre} » est dans tes séances.`);
      drawLib();
      drawEdit();
      settled();
    } catch (err) { toast(err.message, { error: true }); }
  }
  async function drop(id = current().id) {
    const mine = S.tab === "course" ? data.seances : data.renfo;
    const s = mine.find((x) => x.id === id) || current();
    const open = current().id === s.id;
    if (!(await ask(`Supprimer « ${s.titre} » de tes séances ?`, "Supprimer"))) return;
    try {
      await store(mine.filter((x) => x.id !== s.id));
      if (open) current().id = draftId();
      toast(open ? `« ${s.titre} » supprimée (elle reste à l'écran, tu peux encore la garder).` : `« ${s.titre} » supprimée.`);
      drawLib();
      drawEdit();
    } catch (err) { toast(err.message, { error: true }); }
  }
  async function toWatch(button) {
    if (!valid()) return;
    const s = current();
    const day = $("[data-date]").value || today;
    button.disabled = true;
    try {
      const res = await api.post(S.tab === "course" ? "/api/atelier/seance/montre" : "/api/renfo/seance/montre", { seance: s, date: day });
      if (res.envoi) {
        settled();
        S.link = null;
        const when = F.dateLong(res.envoi.date, { weekday: true }).toLowerCase();
        // « confirme » : Foulée a relu la planification chez Garmin (true), ne l'y a pas trouvée (false), ne sait pas
        if (res.envoi.marque === "coros") toast(`« ${s.titre} » ${res.envoi.remplace ? "remplace celle déjà envoyée" : "est dans ton calendrier COROS"} pour le ${when} : ${watch.geste}.`);
        else if (res.envoi.confirme === false) toast(`Garmin a accepté « ${s.titre} », mais ne la montre pas au ${when}. Recharge ton calendrier Garmin Connect dans une minute ; si elle n'y est pas, renvoie-la.`, { error: true });
        else if (res.envoi.remplace) toast(`« ${s.titre} » remplace celle déjà envoyée pour le ${when} : synchronise ta montre.`);
        else toast(res.envoi.confirme ? `Garmin confirme : « ${s.titre} » est planifiée le ${when}. Synchronise ta montre.`
          : `« ${s.titre} » est envoyée à Garmin pour le ${when} : recharge ton calendrier Garmin Connect, puis synchronise ta montre.`);
      } else if (res.a_relier) {
        const where = brandOf(res);
        S.link = `${icon("watch")}<span>${F.escape(res.raison || `Relie d'abord ton ${where.compte} (une seule fois) :`)} <a href="${F.escape(res.adresse)}" target="_blank" rel="noopener">ouvrir ${where.site}</a>, accepte, puis renvoie la séance.</span>`;
        const link = $("[data-link]");
        link.hidden = false;
        link.innerHTML = S.link;
      }
    } catch (err) { toast(err.message, { error: true }); }
    button.disabled = false;
  }
  async function toFit() {
    if (!valid()) return;
    try {
      download(await api.postForFile(S.tab === "course" ? "/api/atelier/seance.fit" : "/api/renfo/seance.fit", { seance: current() }));
      settled();
      toast("Fichier .fit téléchargé : montre branchée en USB, copie-le dans le dossier GARMIN\\NewFiles.");
    } catch (err) { toast(err.message, { error: true }); }
  }

  function wireSend(box) {
    box.querySelector("[data-watch]")?.addEventListener("click", (e) => toWatch(e.currentTarget));
    box.querySelector("[data-fit]")?.addEventListener("click", toFit);
    box.querySelector("[data-date]")?.addEventListener("change", (e) => { S.date[S.tab] = e.target.value; if (S.tab === "renfo") drawSide(); });
  }

  function wireEdit() {
    const box = $("[data-edit]");
    box.querySelector("[data-save]").addEventListener("click", () => save(false));
    box.querySelector("[data-save-as]")?.addEventListener("click", () => save(true));
    box.querySelector("[data-drop]")?.addEventListener("click", () => drop());
    box.querySelector("[data-print]")?.addEventListener("click", printSheet);
    wireSend(box);
    (S.tab === "course" ? ["consigne"] : ["titre", "consigne"]).forEach((k) => box.querySelector(`[data-f="${k}"]`).addEventListener("input", () => { read(); drawSide(); }));
    if (S.tab === "course") {
      ecouter(box, { blocs: () => { readRun(); return S.course.blocs; }, poser: (blocs) => { S.course.blocs = blocs; drawBlocks(); } });
      box.querySelector('[data-f="sport"]').addEventListener("change", () => {
        readRun();
        const send = box.querySelector("[data-send]");         // une COROS prend la course, pas la natation
        send.innerHTML = sendHTML(true);
        wireSend(send);
        drawSide();
      });
      return;
    }
    const list = box.querySelector("[data-list]");
    list.addEventListener("change", (e) => {
      // la case quittée, ce qu'on y a tapé se range : « 15 jambe » devient 15, et « par jambe » dans le menu
      if (!e.target.matches("[data-r=nb]")) return;
      const row = e.target.closest("[data-row]"), reps = repsOf(row), x = lire(reps);
      e.target.value = x ? nombre(x) : reps;
      if (x) row.querySelector("[data-r=mode]").innerHTML = modesReps(reps);
      drawCote();
    });
    list.addEventListener("input", (e) => {
      const said = e.target.matches("[data-r=nb], [data-r=mode]") && e.target.closest("[data-row]");
      if (said) { said.querySelector("[data-dit]").innerHTML = saidReps(repsOf(said)); drawCote(); }
      readRenfo();
      drawSide();
      // un autre nom : la vignette et le bouton ▷ suivent l'exercice écrit (ou disparaissent s'il n'a pas d'animation)
      const name = e.target.closest("[data-r=nom]");
      if (name) {
        const x = entryOf(CAT, { nom: name.value.trim() });
        const row = name.closest("[data-row]"), thumb = row.querySelector(":scope > .an-thumb");
        if (thumb && (thumb.dataset.anim || "") !== (x?.anim || "")) {
          thumb.insertAdjacentHTML("beforebegin", thumbHTML(x));
          thumb.remove();
          drawThumbs(row);
        }
        name.parentElement.querySelector(".anim-btn")?.remove();
        name.insertAdjacentHTML("afterend", animButton(x));
      }
    });
    list.addEventListener("mouseover", (e) => {
      const row = e.target.closest("[data-row]");
      const x = row && entryOf(CAT, S.renfo.exercices[Number(row.dataset.row)]);
      mark(mapEl(), x ? allMuscles(x) : [], "bm-hl");
    });
    list.addEventListener("mouseleave", () => mark(mapEl(), [], "bm-hl"));
    /** Les prochains exercices iront dans ce bloc (ou hors bloc) : son contour le dit. */
    const aim = (n) => {
      S.bloc = n;
      list.querySelectorAll("[data-bloc]").forEach((bloc) => bloc.classList.toggle("rs-cible", Number(bloc.dataset.bloc) === n));
    };
    const fill = (n) => { aim(n); if (CAT) openPicker({ muscle: "" }); else addExercise(null); };
    box.querySelector("[data-xp-toggle]")?.addEventListener("click", () => {
      if (S.xp.open && S.bloc === null) { S.xp.open = false; drawPickerPanel(); } else { aim(null); openPicker({ muscle: "" }); }
    });
    box.querySelector("[data-bloc-new]").addEventListener("click", () => {
      reshape((pieces) => pieces.push({ ...BLOC, exercices: [] }));
      fill(S.renfo.circuits.length - 1);
    });
    box.querySelector("[data-bloc-aide]").addEventListener("click", (e) => {
      if (!e.target.closest("[data-bloc-all]")) return;
      reshape((pieces) => {
        const all = pieces.flatMap((p) => p.exercices);
        all.forEach((x) => { x.recup_s = Math.min(x.recup_s ?? TRANSITION, TRANSITION); });
        pieces.splice(0, pieces.length, { ...BLOC, exercices: all });
      });
      list.querySelector("[data-b=tours]")?.select();
    });
    list.addEventListener("click", (e) => {
      const tool = e.target.closest("[data-bloc-add], [data-bloc-move], [data-bloc-dup], [data-bloc-out], [data-bloc-del]");
      if (tool) {
        const n = Number(tool.closest("[data-bloc]").dataset.bloc);
        if (tool.dataset.blocAdd !== undefined) { fill(n); return; }
        reshape((pieces) => {
          const at = pieces.indexOf(blocsOf(pieces)[n]);
          const step = Number(tool.dataset.blocMove || 0);
          if (step) [pieces[at], pieces[at + step]] = [pieces[at + step], pieces[at]];
          else if (tool.dataset.blocDup !== undefined) pieces.splice(at + 1, 0, clone(pieces[at]));
          else if (tool.dataset.blocOut !== undefined) pieces[at] = { exercices: pieces[at].exercices.map((x) => ({ ...x, recup_s: enSeries(x) })) };
          else pieces.splice(at, 1);
          S.bloc = null;
        });
        return;
      }
      const del = e.target.closest("[data-del-row]");
      const apply = e.target.closest("[data-apply]");
      const swap = e.target.closest("[data-swap]");
      // la touche Lap choisie, le temps reste là, grisé : le toucher y revient
      const greyed = e.target.closest("[data-r=recup][readonly]");
      const lap = e.target.closest("[data-lap]") || greyed;
      if (e.target.closest("[data-reste-off]")) {
        e.target.closest(".rs-reste").remove();
        readRenfo();
        drawSide();
        return;
      }
      const clicked = apply || lap || swap || del;
      if (!clicked) return;
      const at = placeOf(clicked.closest("[data-row]"));  // -1 : une ligne encore sans nom
      if (lap) {
        readRenfo();
        const x = S.renfo.exercices[at];
        if (!x) return;
        if (x.recup_libre) delete x.recup_libre; else x.recup_libre = true;
        drawRows();
        const back = list.querySelector(greyed ? `[data-row="${at}"] [data-r=recup]` : `[data-lap="${at}"]`);
        back?.focus();
        if (greyed) back?.select();
        return;
      }
      if (apply) { applyAdvice(at); return; }
      if (swap) { swapExercise(at); return; }
      readRenfo();
      if (at >= 0) S.renfo.exercices.splice(at, 1);
      drawRows();
    });
    suggestNames(list, { cat: () => CAT, gear: gearOf, onPick: pickName });
    sortable(list, (row, target) => {
      const from = placeOf(row);
      if (from < 0) return;
      readRenfo();
      const to = deplacer(S.renfo, from, target.step ? rang(S.renfo, from) + (target.step > 0 ? 2 : -1) : target.to, enSeries);
      drawRows();
      list.querySelector(`[data-grip="${to}"]`)?.focus();
    });
    box.querySelector('[data-f="cote_s"]').addEventListener("input", () => { readRenfo(); drawSide(); });
    box.querySelectorAll('[data-f="echauffement"], [data-f="etirements"]').forEach((c) => c.addEventListener("change", () => { readRenfo(); drawSide(); }));
    box.querySelector("[data-add]")?.addEventListener("change", (e) => {
      const value = e.target.value;
      e.target.value = "";
      if (!value) return;
      const found = data.bibliotheque.flatMap((f) => f.exercices).find((x) => x.nom === value);
      addExercise(found ? { ...found, conseille: true } : null);
    });
  }

  // ------------------------------------------------------------ bibliothèque et onglets
  $("[data-lib]").addEventListener("change", (e) => {
    if (e.target.matches("[data-prop-focus]")) { S.prop.focus = e.target.value; S.prop.faite = false; drawLib(); }
  });
  $("[data-lib]").addEventListener("click", async (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.gearEdit !== undefined) {
      gearDialog(CAT, conf, { toast, onSaved: (saved, res) => {
        if (res?.reglages) boot.reglages = res.reglages;  // Réglages → Renfo repart du bon matériel
        conf = { ...conf, ...saved };
        data.renfo_reglages = conf;
        readRenfo();
        drawLib();
        drawRows();
        drawPickerPanel();
        toast(`Enregistré : ${gearSummary(gearOf(), CAT.labels).toLowerCase()}${limitsSummary(conf, CAT.options) ? ` ; à éviter : ${limitsSummary(conf, CAT.options).toLowerCase()}` : ""}.`);
      } });
      return;
    }
    if (b.dataset.pdur) { S.prop.duree = Number(b.dataset.pdur); S.prop.faite = false; drawLib(); return; }
    if (b.dataset.drop) { drop(b.dataset.drop); return; }
    if (b.dataset.propose !== undefined) { propose(b); return; }
    if (b.dataset.toutes !== undefined) { S.toutes = true; drawLib(); return; }
    if (b.dataset.famille) { S.famille = b.dataset.famille; remember("famille", S.famille); drawLib(); $(`[data-famille="${S.famille}"]`).focus(); return; }
    const course = S.tab === "course";
    let next = null;
    let note = "";
    let type = null;
    if (b.dataset.new !== undefined) next = course ? blankRun(BRIQUES.echauffement, BRIQUES.calme) : blankRenfo(conf);
    else if (b.dataset.mine) next = clone((course ? data.seances : data.renfo).find((x) => x.id === b.dataset.mine));
    else if (b.dataset.shared) {
      // une copie : à envoyer sur ma montre telle quelle, ou à garder dans mes séances (l'original reste chez l'autre)
      const { de, partage, ...x } = clone(data.partagees[S.tab][Number(b.dataset.shared)]);
      next = { ...(course ? {} : blankRenfo(conf)), ...x, id: draftId() };
      note = `« ${x.titre} », partagée par ${de} : envoie-la sur ta montre, ou garde-la dans tes séances.`;
    }
    else if (b.dataset.example) {
      const ex = trouver(b.dataset.example);
      next = { ...blankRun(...ex.blocs), titre: ex.titre, sport: ex.sport, consigne: ex.consigne };
      type = ex.titre;
    }
    else if (b.dataset.template) {
      const t = data.modeles_renfo[Number(b.dataset.template)];
      next = fromTemplate(t);
      const missing = CAT ? missingOf(t) : t.materiel_manquant;
      const avoid = CAT ? avoidedOf(t) : [];
      note = missing.length ? `Matériel à prévoir pour : ${missing.join(", ")}. Remplace-les si besoin (bouton ⟳ de chaque exercice).`
        : avoid.length ? `À éviter pour toi : ${avoid.join(", ")}. Le bouton ⟳ propose un exercice proche.` : "";
    } else if (b.dataset.done) {
      const f = data.faites[Number(b.dataset.done)];
      next = { ...blankRenfo(conf), titre: `${f.nom}`.slice(0, 80), exercices: clone(f.exercices) };
      note = `Les exercices de ta séance du ${F.dateLong(f.date, { weekday: false })} : ajuste-les, puis garde-la sous un nom à toi.`;
    }
    if (!next || !(await mayReplace())) return;
    if (course) {
      S.course = next;
      S.type = type;                                           // la séance type à l'écran, dans la liste
      nom.adopt(Boolean(type) || b.dataset.new !== undefined);  // gardée ou partagée, elle vient avec son nom
    } else S.renfo = next;
    S.link = null;
    drawLib();
    drawEdit();
    settled();
    if (note) toast(note);
    if (window.innerWidth < 900) $("[data-edit]").scrollIntoView({ behavior: "smooth", block: "start" });
  });
  page.querySelectorAll("[data-tab]").forEach((btn) => btn.addEventListener("click", () => {
    if (btn.dataset.tab === S.tab) return;
    read();
    S.tab = btn.dataset.tab;
    S.link = null;
    if (S.tab === "renfo" && !S.renfo.exercices.length && data.renfo.length) S.renfo = clone(data.renfo[0]);
    page.querySelectorAll("[data-tab]").forEach((x) => { const on = x.dataset.tab === S.tab; x.setAttribute("aria-selected", String(on)); });
    history.replaceState(null, "", `#/atelier${S.tab === "renfo" ? "?onglet=renfo" : ""}`);
    drawLib();
    drawEdit();
    if (!(S.tab in opened)) settled();
  }));

  past.attacher($("[data-edit]"));
  drawLib();
  drawEdit();
  settled();
  drawWho();
}

/** Glisser une ligne [data-row] par sa poignée [data-grip], entre les blocs [data-bloc] aussi ; ou ↑ ↓ au clavier. onMove(ligne, où)
 *  range la séance : { step } (un cran), ou { to } (la place dans la file de renfo-blocs.js : deplacer). */
function sortable(list, onMove) {
  list.addEventListener("keydown", (e) => {
    const grip = e.target.closest?.("[data-grip]");
    if (!grip || !["ArrowUp", "ArrowDown"].includes(e.key)) return;
    e.preventDefault();
    onMove(grip.closest("[data-row]"), { step: e.key === "ArrowUp" ? -1 : 1 });
  });
  list.addEventListener("pointerdown", (e) => {
    const grip = e.target.closest("[data-grip]");
    if (!grip || e.button > 0) return;
    e.preventDefault();
    const row = grip.closest("[data-row]");
    // la file, de haut en bas : chaque ligne, le début et la fin de chaque bloc, avec la hauteur à passer pour être après.
    // Une ligne encore sans nom n'est pas dans la séance : elle ne compte pas
    const line = [];
    const middle = (el) => { const box = el.getBoundingClientRect(); return box.top + box.height / 2; };
    const add = (el) => { if (el === row || el.querySelector("[data-r=nom]").value.trim()) line.push({ row: el, y: middle(el) }); };
    for (const el of list.children) {
      if (el.matches("[data-row]")) add(el);
      if (!el.matches("[data-bloc]")) continue;
      line.push({ start: el, y: middle(el.querySelector(".rs-bloc-h")) });
      el.querySelectorAll("[data-row]").forEach(add);
      line.push({ end: el, y: el.getBoundingClientRect().bottom });
    }
    const from = line.findIndex((x) => x.row === row);
    let to = from;
    grip.setPointerCapture(e.pointerId);
    row.classList.add("rs-dragging");
    const clear = () => line.forEach((x) => (x.row || x.start || x.end).classList.remove("drop-before", "drop-after", "rs-vise"));
    const move = (ev) => {
      const y = ev.clientY;
      to = line.findIndex((x) => y < x.y);
      if (to < 0) to = line.length;
      clear();
      if (to !== from && to !== from + 1) {
        const inside = line.slice(0, to).findLast((x) => x.start || x.end);
        inside?.start?.classList.add("rs-vise");
        if (line[to]?.row) line[to].row.classList.add("drop-before");
        else if (line[to - 1]?.row) line[to - 1].row.classList.add("drop-after");
      }
      row.style.transform = `translateY(${y - e.clientY}px)`;
    };
    const stop = () => {
      grip.removeEventListener("pointermove", move);
      row.classList.remove("rs-dragging");
      row.style.transform = "";
      clear();
      if (to !== from && to !== from + 1) onMove(row, { to });
    };
    grip.addEventListener("pointermove", move);
    grip.addEventListener("pointerup", stop, { once: true });
    grip.addEventListener("pointercancel", stop, { once: true });
  });
}
