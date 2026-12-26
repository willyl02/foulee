// « Fermer » : plus de parcours à l'écran, la carte seule, là où elle est. Un clic par erreur se rattrape quelques secondes ;
// un tracé pas enregistré, lui, ne se perd pas sans question.
import * as api from "./api.js";
import * as F from "./format.js";

const SHOWN = ["manuel", "props", "sel", "constat", "pret", "mais", "decouvre"];  // tout ce qui décrit les parcours montrés

/** ``ctx`` : { S, toast, ask, alive, items, clear, drawMap, redraw, show, frame } de la page. Rend le geste de fermer, et
 *  ``forget`` : la carte montre autre chose, il n'y a plus rien à remettre. */
export function fermer({ S, toast, ask, alive, items, clear, drawMap, redraw, show, frame }) {
  // le serveur garde la dernière recherche pour la page qui se rouvre : fermée, elle ne doit pas revenir
  const tell = (ferme) => api.put("/api/parcours/recherche", { ferme }).catch(() => { /* sans réseau : elle reviendra, rien de perdu */ });
  let back = null;  // « Les remettre », tant que c'est affiché
  const forget = () => { back?.remove(); back = null; };

  async function close() {
    const mine = S.manuel;
    if (mine && (!mine.kept || mine.change)) {
      const lost = mine.kept ? `Ce que tu as changé dans « ${mine.kept.nom} » sera perdu.` : "Ce tracé n'est pas dans « Mes parcours » : il sera perdu.";
      if (!await ask("Fermer sans enregistrer ?", lost, "Fermer", "Le garder") || !alive()) return;
    }
    const n = items().length; const from = location.hash;
    const before = Object.fromEntries(SHOWN.map((key) => [key, S[key]]));
    const found = before.props.length > 0 || Boolean(before.constat);
    S.manuel = null; clear();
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
