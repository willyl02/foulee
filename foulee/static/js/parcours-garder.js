// Ce qu'on fait d'un parcours qui plaît : le garder sous un nom, lui donner une date, l'envoyer sur la montre.
import * as api from "./api.js";
import { openDialog } from "./editor.js";
import * as F from "./format.js";
import { icon } from "./icons.js";
import { brandOf } from "./marques.js";
import { km, metres } from "./parcours-outils.js";

/** ``ctx`` : { S, data, marque, toast, say, redraw } de la page ; ``marque`` : la montre où il part (marques.js). */
export function garder(ctx) {
  const { S, data, toast, say } = ctx;

  const body = (item) => ({ points: item.points, sol: item.sol, traits: item.traits || "", infos: { source: item.source || "recherche", ...(item.calage ? { blocs: item.calage } : {}), ...(item.course ? { course: item.course } : {}) } });
  const wasKept = (item, kept) => {
    if (item.kept && item.change) item.passages = undefined;  // un autre tracé : ses passages se recomptent
    item.kept = kept; item.change = false;
    data.parcours = [kept, ...data.parcours.filter((p) => p.id !== kept.id)];
    ctx.redraw();
    return kept;
  };

  /** Le parcours gardé, en demandant son nom la première fois ; null si on renonce. */
  function save(item, { again = false, title = "Enregistrer ce parcours" } = {}) {
    if (item.kept && item.change) return api.put(`/api/parcours/mes/${item.kept.id}`, body(item)).then((k) => { toast("Changements enregistrés."); return wasKept(item, k); }).catch((err) => { say(err); return null; });
    if (item.kept && !again) return Promise.resolve(item.kept);
    const k = item.kept;
    const loop = metres(item.points[0], item.points[item.points.length - 1]) < 100;
    return new Promise((ok) => {
      const dlg = openDialog(`<form class="dlg" method="dialog"><div class="dlg-head"><h2>${k ? "Ce parcours" : title}</h2></div><div class="dlg-body">
        <label class="field"><span>Nom</span><input type="text" name="nom" maxlength="80" required value="${F.escape(k?.nom || item.nom || `${loop ? "Boucle" : "Parcours"} de ${km(item.mesures.distance_m)}`)}"></label>
        <label class="field"><span>Note (facultatif)</span><textarea name="note" rows="2" maxlength="1000" placeholder="Boueux l'hiver, fontaine au km 6…">${F.escape(k?.note || "")}</textarea></label>
        <label class="check"><input type="checkbox" name="favori" ${k?.favori ? "checked" : ""}>Dans mes favoris</label></div>
        <div class="dlg-foot"><button type="button" class="btn" data-non>Annuler</button><button type="submit" class="btn btn-primary">Enregistrer</button></div></form>`);
      let kept = null;
      dlg.querySelector("[data-non]").onclick = () => dlg.close();
      dlg.querySelector("input[name=nom]").select();
      dlg.querySelector("form").addEventListener("submit", async (e) => {
        e.preventDefault();
        const form = new FormData(e.target);
        const values = { nom: form.get("nom"), note: form.get("note"), favori: form.get("favori") === "on" };
        try {
          kept = k ? await api.put(`/api/parcours/mes/${k.id}`, values) : await api.post("/api/parcours/mes", { ...values, ...body(item) });
          wasKept(item, kept); dlg.close(); toast("Enregistré dans tes parcours.", { lien: ["#/parcours/mes", "Voir"] });
        } catch (err) { say(err); }
      });
      dlg.addEventListener("close", () => ok(kept));
    });
  }

  async function star(item) {
    try { wasKept(item, await api.put(`/api/parcours/mes/${item.kept.id}`, { favori: !item.kept.favori })); } catch (err) { say(err); }
  }

  async function plan(item) {
    const kept = await save(item, { title: "Garde-le d'abord sous un nom" });
    if (!kept) return;
    const today = F.isoDate(new Date());
    const wanted = data.seances[S.seance];  // choisie dans les réglages : c'est pour elle
    const dlg = openDialog(`<form class="dlg" method="dialog"><div class="dlg-head"><h2>Quand le cours-tu ?</h2><p>« ${F.escape(kept.nom)} » ira dans ton calendrier Foulée.</p></div><div class="dlg-body">
      <label class="field"><span>Jour</span><input type="date" name="date" required min="${today}" value="${kept.date_prevue && kept.date_prevue >= today ? kept.date_prevue : wanted?.date || F.isoDate(F.addDays(new Date(), 1))}"></label><div data-seances></div></div>
      <div class="dlg-foot">${kept.date_prevue ? `<button type="button" class="btn btn-danger" data-retirer>Retirer la date</button>` : ""}<button type="button" class="btn" data-non>Annuler</button><button type="submit" class="btn btn-primary">Prévoir</button></div></form>`);
    const day = dlg.querySelector("[name=date]"); const box = dlg.querySelector("[data-seances]");
    const sessions = async () => {
      if (!day.value) return;
      const asked = day.value;
      const list = await api.get("/api/parcours/seances", { jour: asked }).catch(() => []);
      if (asked !== day.value) return;
      box.innerHTML = list.length ? `<div class="field"><span>Ce jour-là, tu as déjà</span>
        ${list.map((s, i) => `<label class="check"><input type="radio" name="seance" value="${F.escape(s.cle)}" ${(kept.seance ? kept.seance === s.cle : wanted?.date === asked ? wanted.cle === s.cle : i === 0) ? "checked" : ""}>L'attacher à « ${F.escape(s.titre)} »</label>`).join("")}
        <label class="check"><input type="radio" name="seance" value="">En faire une sortie à part</label></div>` : "";
    };
    day.addEventListener("change", sessions); sessions();
    dlg.querySelector("[data-non]").onclick = () => dlg.close();
    const send = async (values, text) => { try { wasKept(item, await api.put(`/api/parcours/mes/${kept.id}/date`, values)); dlg.close(); toast(text); } catch (err) { say(err); } };
    dlg.querySelector("[data-retirer]")?.addEventListener("click", () => send({ date: null }, "Date retirée."));
    dlg.querySelector("form").addEventListener("submit", (e) => {
      e.preventDefault();
      send({ date: day.value, seance: new FormData(e.target).get("seance") || null }, `Prévu ${F.dateLong(day.value).toLowerCase()}.`);
    });
  }

  function download(item) {
    api.postForFile("/api/parcours/gpx", { ...body(item), nom: item.kept?.nom || item.nom || `Boucle de ${km(item.mesures.distance_m)}` }).then(({ blob, name }) => {
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob); link.download = name; document.body.append(link); link.click();
      setTimeout(() => { URL.revokeObjectURL(link.href); link.remove(); }, 1000);
    }).catch(say);
  }

  function watch(item) {
    const sent = item.kept?.envoi;
    const brand = ctx.marque || brandOf();
    const again = brand.cle === "coros" ? "Déjà envoyé : il est dans ton appli COROS. Pour le remplacer, supprime-le d'abord là-bas." : "Déjà envoyé : le renvoyer remplace celui de ta montre.";
    const dlg = openDialog(`<div class="dlg"><div class="dlg-head"><h2>Vers la montre</h2><p>${sent ? again : brand.parcours}</p></div>
      <div class="dlg-body" data-corps><button type="button" class="btn btn-primary btn-block" data-envoyer>${icon("watch")}${sent ? "Renvoyer" : "Envoyer"} ${brand.cle === "coros" ? "vers l'appli COROS" : "sur ma montre"}</button>
      <button type="button" class="btn btn-block" data-gpx style="margin-top:8px">${icon("download")}Télécharger le fichier GPX</button><p class="hint" style="margin-top:10px">Le GPX s'importe dans ${brand.cle === "coros" ? "l'appli COROS" : "Garmin Connect (Entraînement → Parcours)"} ou dans une autre appli.</p></div>
      <div class="dlg-foot"><button type="button" class="btn" data-non>Fermer</button></div></div>`);
    dlg.querySelector("[data-non]").onclick = () => dlg.close();
    dlg.querySelector("[data-gpx]").onclick = () => download(item);
    const go = dlg.querySelector("[data-envoyer]");
    go.onclick = async () => {
      const kept = item.kept && !item.change ? item.kept : await save(item, { title: "Garde-le d'abord sous un nom" });
      if (!kept) return;
      go.disabled = true; go.textContent = "Envoi…";
      try {
        const res = await api.post(`/api/parcours/mes/${kept.id}/montre`);
        if (res.a_relier) {
          dlg.querySelector("[data-corps]").innerHTML = `<p>${F.escape(res.raison || `Relie d'abord ta montre : ${brandOf(res).nom} te demande ton accord, puis tu reviens ici.`)}</p><a class="btn btn-primary btn-block" href="${F.escape(res.adresse)}">Ouvrir la page de ${brandOf(res).nom}</a><p class="hint">Au retour, rouvre ce parcours et envoie-le.</p>`;
          return;
        }
        wasKept(item, { ...kept, envoi: res.envoi }); dlg.close();
        toast(brandOf(res.envoi).parcoursEnvoye);
      } catch (err) { say(err); go.disabled = false; go.textContent = "Réessayer"; }
    };
  }

  return { body, save, star, plan, watch, kept: wasKept };
}
