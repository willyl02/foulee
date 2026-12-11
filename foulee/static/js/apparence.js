// Apparence : un style pour le thème clair, un pour le thème sombre (prédéfinis ou personnalisés).
// Réglage « apparence » du compte (il suit sur tous les appareils) :
//   {clair: "papier" | … | "perso", sombre: "nuit" | … | "perso",
//    perso_clair: {page, surface, ink, accent}, perso_sombre: {page, surface, ink, accent}}
// Un style ne donne que quatre couleurs (fond, cartes, texte, accent) : les autres jetons de la feuille de style
// (traits, textes secondaires, boutons…) en sont tirés, pour que chaque style reste lisible. Le style par défaut de
// chaque thème est celui de app.css : rien n'est posé sur la racine. Le choix clair / sombre / automatique reste
// propre à chaque appareil (bouton de la colonne, et ici).

export const STYLES = {
  clair: [
    { id: "papier", label: "Papier", hint: "Le thème de Foulée : papier frais, balise rouge.",
      base: { page: "#f2f5f3", surface: "#fcfdfc", ink: "#15201b", accent: "#d3263a" } },
    { id: "sable", label: "Sable", hint: "Tons chauds, crème et terre cuite.",
      base: { page: "#f3eee5", surface: "#fffdf8", ink: "#2b2118", accent: "#c2410c" } },
    { id: "ciel", label: "Ciel", hint: "Bleu clair et frais.",
      base: { page: "#edf2f8", surface: "#fbfdff", ink: "#14213a", accent: "#2563c9" } },
    { id: "contraste", label: "Contraste", hint: "Blanc et noir francs, pour le plein soleil.",
      base: { page: "#ececec", surface: "#ffffff", ink: "#000000", accent: "#c8102e" } },
    { id: "acct", label: "ACCT", hint: "Les couleurs du club : blanc, gris et rouge cramoisi.",
      base: { page: "#f5eff0", surface: "#fffdfd", ink: "#2a1519", accent: "#b81f3c" } },
  ],
  sombre: [
    { id: "nuit", label: "Nuit", hint: "Le thème de Foulée, pour les levers à 4 h.",
      base: { page: "#101614", surface: "#182020", ink: "#e8eeeb", accent: "#d3263a" } },
    { id: "ardoise", label: "Ardoise", hint: "Gris bleuté, accent bleu.",
      base: { page: "#11151c", surface: "#1a202b", ink: "#e6eaf2", accent: "#4f8ef7" } },
    { id: "encre", label: "Encre", hint: "Noir profond : économe sur les écrans OLED.",
      base: { page: "#000000", surface: "#101010", ink: "#f2f2f2", accent: "#e5384c" } },
    { id: "braise", label: "Braise", hint: "Brun chaud, accent orangé.",
      base: { page: "#17120e", surface: "#221b15", ink: "#f0e8df", accent: "#e07a3a" } },
    { id: "acct", label: "ACCT", hint: "Les couleurs du club, de nuit : bordeaux profond, rouge cramoisi.",
      base: { page: "#150b0e", surface: "#22131a", ink: "#f3e9eb", accent: "#e0405a" } },
  ],
};
export const DEFAULTS = { clair: "papier", sombre: "nuit" };
export const FIELDS = [
  ["page", "Fond de la page"], ["surface", "Cartes et tuiles"], ["ink", "Texte"], ["accent", "Accent (balise, rubrique active)"],
];
const TOKENS = ["--page", "--surface", "--surface-2", "--ink", "--ink-2", "--muted", "--hair", "--base", "--btn-ink",
  "--btn-text", "--band", "--gr-red"];
const CACHE = "foulee-apparence-jetons";  // les jetons calculés, relus par index.html avant le premier dessin

// ------------------------------------------------------------------ couleurs
const rgb = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
const hex = (c) => `#${c.map((v) => Math.round(Math.max(0, Math.min(255, v))).toString(16).padStart(2, "0")).join("")}`;
/** a vers b, de t (0 = a, 1 = b). */
const mix = (a, b, t) => { const x = rgb(a), y = rgb(b); return hex(x.map((v, i) => v + (y[i] - v) * t)); };
export const isHex = (c) => /^#[0-9a-f]{6}$/i.test(String(c || ""));

/** Les jetons de la feuille de style tirés des quatre couleurs d'un style. */
export function tokens(base, dark) {
  const { page, surface, ink, accent } = base;
  const [r, g, b] = rgb(ink);
  return {
    "--page": page, "--surface": surface,
    "--surface-2": dark ? mix(surface, ink, 0.05) : mix(surface, page, 0.6),
    "--ink": ink, "--ink-2": mix(ink, surface, dark ? 0.27 : 0.3), "--muted": mix(ink, surface, dark ? 0.45 : 0.48),
    "--hair": mix(ink, surface, dark ? 0.86 : 0.87), "--base": mix(ink, surface, dark ? 0.78 : 0.76),
    "--btn-ink": ink, "--btn-text": dark ? page : surface,
    "--band": `rgba(${r}, ${g}, ${b}, ${dark ? 0.06 : 0.055})`, "--gr-red": accent,
  };
}

/** Les quatre couleurs du style choisi pour un thème (« clair » ou « sombre »), ou null pour celui de app.css. */
export function baseOf(value, theme) {
  const id = value?.[theme] || DEFAULTS[theme];
  if (id === "perso") {
    const perso = value?.[`perso_${theme}`];
    if (perso && FIELDS.every(([k]) => isHex(perso[k]))) return perso;
    return null;
  }
  if (id === DEFAULTS[theme]) return null;
  return STYLES[theme].find((s) => s.id === id)?.base || null;
}

export function isDark() {
  const forced = document.documentElement.dataset.theme;
  return forced ? forced === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
}

/** Pose les jetons du style du thème affiché (ou les retire : style de Foulée). À rappeler quand le thème change. */
export function applyAppearance(value) {
  const root = document.documentElement;
  const dark = isDark();
  const base = baseOf(value, dark ? "sombre" : "clair");
  const set = base ? tokens(base, dark) : null;
  TOKENS.forEach((t) => (set ? root.style.setProperty(t, set[t]) : root.style.removeProperty(t)));
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.content = set ? set["--surface"] : "#182020";
  try {
    const light = baseOf(value, "clair"), night = baseOf(value, "sombre");
    if (light || night) {
      localStorage.setItem(CACHE, JSON.stringify({ light: light && tokens(light, false), dark: night && tokens(night, true) }));
    } else localStorage.removeItem(CACHE);
  } catch (e) { /* stockage indisponible : un éclair aux couleurs de Foulée au chargement, sans plus */ }
}
