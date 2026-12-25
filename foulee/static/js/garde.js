// Quitter une page où quelque chose n'est pas enregistré (un plan, une séance en cours) : Foulée demande d'abord. Un clic
// dans la colonne de gauche suffisait à tout perdre, sans un mot. Rien à perdre : on passe sans question.
import { confirm } from "./fenetres.js";

let watch = null;

/** La page qui s'ouvre dit ce qu'on perdrait en la quittant : ``lost()`` rend { titre, texte, ok }, ou rien. */
export function guard(lost) { watch = lost; }

/** Enregistré, envoyé : plus rien à perdre. */
export function release() { watch = null; }

function question() {
  try { return watch?.() || null; } catch { return null; }  // la page a déjà laissé la place : plus rien à y lire
}

/** Avant d'ouvrir une autre page : vrai si on peut y aller. Sinon on reste (l'adresse revient), le temps de répondre. */
export async function mayLeave(from) {
  const at = question();
  if (!at) { watch = null; return true; }
  const next = location.hash;
  history.replaceState(null, "", new URL(from).hash || "#/");
  if (await confirm(at.titre, at.texte, at.ok || "Quitter", "Rester ici")) {
    watch = null;
    location.hash = next;
  }
  return false;
}

// L'onglet qu'on ferme : c'est le navigateur qui demande, avec ses mots à lui
window.addEventListener("beforeunload", (e) => { if (question()) e.preventDefault(); });
