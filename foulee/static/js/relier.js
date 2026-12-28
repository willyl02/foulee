// Relier sa montre : on part chez Garmin ou COROS dans ce même onglet, et le serveur ramène à la page quittée (« place »,
// relais/hotes.py). Dans un second onglet, la liaison se finissait dans un Foulée qu'on n'avait pas commencé, loin de son étape.
import * as api from "./api.js";
import { brandOf } from "./marques.js";

/** ``retour`` : la page où revenir. ``historique`` : une COROS d'avant, reliée juste pour ses anciennes séances. */
export async function goLink(cle, { retour = location.hash, historique = false } = {}) {
  const { adresse } = await api.post(`/api/en-ligne/${cle}/relier`, { retour, ...(historique ? { historique } : {}) });
  location.href = adresse;
}

/** « #/mise-en-route?relie=coros » : ce que Foulée vient de relier, et l'adresse sans ce mot. */
export function linkedHere(hash) {
  const found = /^(#\/.*?)[?&]relie=(garmin|coros)$/.exec(hash);
  return found ? { marque: found[2], reste: found[1] } : null;
}

/** De retour : on dit que c'est fait, une fois. Recharger la page ne le redit pas. */
export function tellLinked(toast) {
  const back = linkedHere(location.hash);
  if (!back) return;
  history.replaceState(null, "", back.reste);
  toast(`C'est fait : ton compte ${brandOf(back.marque).nom} est relié.`);
}

/** La page est encore là au retour : « Précédent » du navigateur, ou Foulée posé sur l'écran d'accueil d'un iPhone, qui ouvre
 *  l'autre site par-dessus. ``refresh`` la relit, et rend vrai une fois la liaison faite. Rien ne la réveille ? « J'ai accepté »
 *  (``data-refresh``) apparaît, assez tard pour qu'on ne le voie pas en partant. */
export function whenBack(box, refresh) {
  setTimeout(() => { const again = box.querySelector("[data-refresh]"); if (again) again.hidden = false; }, 4000);
  const signals = [[document, "visibilitychange"], [window, "pageshow"], [window, "focus"]];
  const stop = () => signals.forEach(([where, name]) => where.removeEventListener(name, check));
  const check = async () => {
    if (document.visibilityState !== "visible") return;
    if (!box.isConnected || (await refresh())) stop();
  };
  signals.forEach(([where, name]) => where.addEventListener(name, check));
}
