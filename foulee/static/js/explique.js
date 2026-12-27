// Un chiffre dont le nom ne parle pas à tout le monde porte un petit « ? » : ce qu'il veut dire, dans une info-bulle (bulles.js),
// à la souris, au clavier ou d'un toucher.
import * as F from "./format.js";
import { icon } from "./icons.js";

/** Le nom d'un chiffre et son « ? ». ``aide`` : { titre, texte, note }. */
export const aideHTML = (nom, { titre, texte, note = "" }) => `<button type="button" class="aide" data-bulle-seule data-bulle="${F.escape(texte)}"
  data-bulle-titre="${F.escape(titre)}" data-bulle-note="${F.escape(note)}" aria-label="${F.escape(nom)} : ce que ça veut dire">${F.escape(nom)}${icon("help")}</button>`;

const ICI = { faible: "ton endurance a tenu", modérée: "la dérive est modérée", marquée: "la dérive est marquée" };

/** Le découplage d'une séance (analysis.decoupling) : ce que c'est, ses repères, et ce qu'on peut en lire cette fois. */
export function decouplage(a) {
  const { derive_pct: drift, lecture } = a.decouplage;
  // des efforts et des récups : une moitié n'a pas le même contenu que l'autre, et le chiffre les mélange
  const varied = (a.tours || []).some((t) => ["rest", "recovery"].includes(t.intensity)) || (a.etapes?.groupes || []).some((g) => g.fois > 1);
  return {
    titre: "Le découplage",
    texte: `Il mesure la dérive cardiaque : ton cœur qui monte peu à peu alors que tu gardes la même ${a.sport === "velo" ? "vitesse" : "allure"}. Foulée compare les deux moitiés de la séance.

Moins de 5 % : ton endurance tient.
De 5 à 10 % : dérive modérée.
Plus de 10 % : dérive marquée (chaleur, soif, fatigue, ou départ trop rapide).`,
    note: varied ? "Ici, n'en tiens pas compte : avec des efforts et des récups, les deux moitiés ne se comparent pas."
      : `Ici, ${drift < 0 ? "ta seconde moitié est même meilleure que la première" : ICI[String(lecture).split(" ")[0]] || "à toi de voir"}. Ce chiffre se lit sur une sortie longue ou un footing régulier, à plat.`,
  };
}
