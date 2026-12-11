// Réglages → Apparence : clair, sombre ou automatique (cet appareil), et le style de chaque thème (le compte).
import * as api from "./api.js";
import * as F from "./format.js";
import { icon } from "./icons.js";
import { DEFAULTS, FIELDS, STYLES, applyAppearance, isHex } from "./apparence.js";

const MODES = [["auto", "Automatique", "Comme l'appareil (clair le jour, sombre la nuit…)"], ["light", "Clair", ""], ["dark", "Sombre", ""]];
const NAMES = { clair: "thème clair", sombre: "thème sombre" };

/** Un petit aperçu d'un style : la page, une carte avec du texte, l'accent. */
function preview(base) {
  return `<span class="ap-prev" aria-hidden="true" style="background:${base.page}">
    <i class="ap-rail" style="background:${base.page}"><b style="background:${base.accent}"></b></i>
    <i class="ap-card" style="background:${base.surface};border-color:color-mix(in srgb, ${base.ink} 14%, ${base.surface})">
      <b style="background:${base.ink}"></b><b style="background:color-mix(in srgb, ${base.ink} 45%, ${base.surface})"></b>
      <b class="ap-bar" style="background:${base.accent}"></b></i></span>`;
}

export function appearancePanel(box, boot, { getTheme, setTheme, onSaved, toast }) {
  const saved = boot.reglages.apparence || {};
  const v = {
    clair: saved.clair || DEFAULTS.clair, sombre: saved.sombre || DEFAULTS.sombre,
    perso_clair: saved.perso_clair || null, perso_sombre: saved.perso_sombre || null,
  };
  const value = () => {
    const out = { clair: v.clair, sombre: v.sombre };
    if (v.perso_clair) out.perso_clair = v.perso_clair;
    if (v.perso_sombre) out.perso_sombre = v.perso_sombre;
    return out.clair === DEFAULTS.clair && out.sombre === DEFAULTS.sombre && !v.perso_clair && !v.perso_sombre ? null : out;
  };
  const baseFor = (theme, id) => (id === "perso" ? v[`perso_${theme}`] : STYLES[theme].find((s) => s.id === id).base);

  const group = (theme) => {
    const perso = v[theme] === "perso";
    const current = v[`perso_${theme}`];
    return `<h3>Style du ${NAMES[theme]}</h3>
      <div class="ap-choices" role="radiogroup" aria-label="Style du ${NAMES[theme]}">
        ${STYLES[theme].map((s) => `<button type="button" role="radio" class="ap-choice" data-theme-of="${theme}" data-style="${s.id}" aria-checked="${v[theme] === s.id}">
          ${preview(s.base)}<span><b>${F.escape(s.label)}</b><small>${F.escape(s.hint)}</small></span></button>`).join("")}
        <button type="button" role="radio" class="ap-choice" data-theme-of="${theme}" data-style="perso" aria-checked="${perso}">
          ${current ? preview(current) : `<span class="ap-prev ap-empty" aria-hidden="true">${icon("edit")}</span>`}
          <span><b>Personnalisé</b><small>Tes quatre couleurs ; Foulée en tire le reste.</small></span></button>
      </div>
      ${perso && current ? `<div class="ap-picks">${FIELDS.map(([k, label]) => `<label class="ap-pick"><input type="color" data-theme-of="${theme}" data-field="${k}" value="${current[k]}">
          <span>${F.escape(label)}</span></label>`).join("")}
        <label class="field ap-from"><span>Repartir d'un style</span><select data-from="${theme}"><option value="">Choisir…</option>
          ${STYLES[theme].map((s) => `<option value="${s.id}">${F.escape(s.label)}</option>`).join("")}</select></label></div>` : ""}`;
  };

  function render() {
    const mode = getTheme();
    box.innerHTML = `<h3>Thème de cet appareil</h3>
      <div class="segmented ap-modes" role="radiogroup" aria-label="Thème de cet appareil">
        ${MODES.map(([id, label]) => `<button type="button" role="radio" data-ap-mode="${id}" aria-pressed="${mode === id}" aria-checked="${mode === id}">${label}</button>`).join("")}
      </div>
      <p class="hint">${mode === "auto" ? `${F.escape(MODES[0][2])}.` : "Aussi avec le bouton ◐ en bas de la colonne."} Ce choix reste propre à cet appareil ; les styles ci-dessous suivent ton compte partout.</p>
      ${group("clair")}
      ${group("sombre")}
      <p class="hint">Le style du thème qui n'est pas affiché se voit dans son aperçu ; choisis « Clair » ou « Sombre » ci-dessus pour le voir en grand.</p>`;
  }

  let timer = null;
  let last = JSON.stringify(value());
  const save = () => {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const now = JSON.stringify(value());
      if (now === last) return;
      try {
        const res = await api.put("/api/settings", { apparence: value() });
        last = now;
        onSaved?.(res);
      } catch (err) { toast(err.message, { error: true }); }
    }, 500);
  };
  const apply = () => { applyAppearance(value()); save(); };

  box.addEventListener("click", (e) => {
    const mode = e.target.closest("[data-ap-mode]");
    if (mode) { setTheme(mode.dataset.apMode); applyAppearance(value()); render(); return; }
    const choice = e.target.closest("[data-style]");
    if (!choice) return;
    const theme = choice.dataset.themeOf;
    const id = choice.dataset.style;
    if (id === v[theme]) return;
    // « Personnalisé » part du style affiché, à retoucher couleur par couleur
    if (id === "perso" && !v[`perso_${theme}`]) v[`perso_${theme}`] = { ...baseFor(theme, v[theme]) };
    v[theme] = id;
    apply();
    render();
  });
  box.addEventListener("input", (e) => {
    const field = e.target.dataset?.field;
    if (!field || !isHex(e.target.value)) return;
    const theme = e.target.dataset.themeOf;
    v[`perso_${theme}`] = { ...v[`perso_${theme}`], [field]: e.target.value.toLowerCase() };
    applyAppearance(value());
    const prev = box.querySelector(`[data-theme-of="${theme}"][data-style="perso"] .ap-prev`);
    if (prev) prev.outerHTML = preview(v[`perso_${theme}`]);
    save();
  });
  box.addEventListener("change", (e) => {
    const theme = e.target.dataset?.from;
    if (!theme || !e.target.value) return;
    v[`perso_${theme}`] = { ...baseFor(theme, e.target.value) };
    apply();
    render();
  });
  render();
}
