// « Fermer » : plus de parcours à l'écran, la carte seule, là où elle est. Un clic par erreur se rattrape quelques secondes ;
// un tracé pas enregistré, lui, ne se perd pas sans question.
import * as api from "./api.js";
import * as F from "./format.js";

const SHOWN = ["manuel", "props", "sel", "constat", "pret", "mais", "decouvre"];  // tout ce qui décrit les parcours montrés

/** En pleine retouche, et déjà changé (parcours-tracer.js). */
const underway = (item) => Boolean(item?.retouche?.canUndo);
/** Ce qu'on perdrait d'un tracé pas enregistré ; vide : rien. */
export const unsaved = (item) => (!item || (item.kept && !item.change && !underway(item)) ? ""
  : item.kept ? `Ce que tu as changé dans « ${item.kept.nom} » sera perdu.`
    : underway(item) ? `Tu n'as pas fini de ${item.points ? "retoucher un parcours : tes changements seront perdus" : "tracer ton parcours : il sera perdu"}.`
      : "Ce tracé n'est pas dans « Mes parcours » : il sera perdu.");
/** Fait à la main et pas enregistré, ou en pleine retouche : du travail, qui ne se perd ni dans une recherche, ni sans qu'on le
 *  dise. */
export const handmade = (item) => underway(item) || (item?.source === "main" && Boolean(unsaved(item)));
/** Ce qu'on perdrait de tous ceux-là. */
export const losses = (list) => (list.length > 1 ? `${list.length} parcours tracés ou retouchés ne sont pas enregistrés : ils seront perdus.` : unsaved(list[0]));

/** ``ctx`` : { S, toast, ask, alive, items, clear, drawMap, redraw, show, frame } de la page. Rend le geste de fermer, et
 *  ``forget`` : la carte montre autre chose, il n'y a plus rien à remettre. */
export function fermer({ S, toast, ask, alive, items, clear, drawMap, redraw, show, frame }) {
  // le serveur garde la dernière recherche pour la page qui se rouvre : fermée, elle ne doit pas revenir
  const tell = (ferme) => api.put("/api/parcours/recherche", { ferme }).catch(() => { /* sans réseau : elle reviendra, rien de perdu */ });
  let back = null;  // « Les remettre », tant que c'est affiché
  const forget = () => { back?.remove(); back = null; };

  async function close() {
    const text = losses([...(unsaved(S.manuel) ? [S.manuel] : []), ...S.props.filter(handmade)]);
    if (text && (!await ask("Fermer sans enregistrer ?", text, "Fermer", "Le garder") || !alive())) return;
    const n = items().length; const from = location.hash;
    const before = Object.fromEntries(SHOWN.map((key) => [key, S[key]]));
    const found = before.props.length > 0 || Boolean(before.constat);
    S.manuel = null; clear(true);
    // « Encore » est en route : ce qu'il rapporte doit encore savoir de quoi il est la suite
    if (S.search) Object.assign(S, { pret: before.pret, mais: before.mais, decouvre: before.decouvre });
    drawMap(); redraw();
    if (from !== "#/parcours") history.replaceState(null, "", "#/parcours");  // ouvert par son adresse, il ne revient pas en rechargeant
    if (S.search) return;
    if (found) tell(true);
    if (!n) return;
    back = toast(`${F.count(n, "parcours fermé")}.`, { geste: [n > 1 ? "Les remettre" : "Le remettre", () => {
      Object.assign(S, before);
      if (found) tell(false);
      history.replaceState(null, "", from);
      show("carte"); drawMap(); redraw(); frame();
    }] });
  }
  return { close, forget };
}
