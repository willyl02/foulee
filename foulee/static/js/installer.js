// « Installer Foulée » : l'appli web installée comme une application (Chrome, Edge, téléphone). Elle s'ouvre alors
// dans sa propre fenêtre, sans barre d'adresse, avec son icône sur le bureau, dans le menu Démarrer ou sur l'écran
// d'accueil : comme la version installée, sans rien installer d'autre.
//
// Chrome et Edge annoncent qu'ils peuvent installer la page (« beforeinstallprompt ») : on garde l'annonce pour le
// bouton. Safari (iPhone, Mac) et Firefox ne l'annoncent pas : on dit comment faire à la main.
import { icon } from "./icons.js";

let offer = null;
const listeners = new Set();
const tell = () => listeners.forEach((fn) => { try { fn(); } catch (e) { /* une rubrique fermée */ } });

if (typeof window !== "undefined") {
  window.addEventListener("beforeinstallprompt", (event) => { event.preventDefault(); offer = event; tell(); });
  window.addEventListener("appinstalled", () => { offer = null; tell(); });
}

/** Foulée tourne-t-il déjà dans sa fenêtre d'application ? */
export function installed() {
  return window.matchMedia?.("(display-mode: standalone)").matches || window.matchMedia?.("(display-mode: window-controls-overlay)").matches
    || window.navigator.standalone === true;
}

export function platform() {
  const ua = navigator.userAgent || "";
  const ios = /iPhone|iPad|iPod/.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  if (ios) return "ios";
  if (/Firefox\//.test(ua)) return "firefox";
  if (/Edg\//.test(ua)) return "edge";
  if (/Chrome\//.test(ua) || /Chromium\//.test(ua)) return /Android/.test(ua) ? "android" : "chrome";
  if (/Safari\//.test(ua) && /Macintosh/.test(ua)) return "safari-mac";
  return "autre";
}

const MANUAL = {
  ios: "Dans Safari : bouton <b>Partager</b> (le carré avec une flèche), puis <b>« Sur l'écran d'accueil »</b>.",
  "safari-mac": "Dans Safari : menu <b>Fichier → Ajouter au Dock</b>.",
  firefox: "Firefox n'installe pas les applications web : ouvre cette adresse dans <b>Chrome</b> ou <b>Edge</b>, puis reviens ici.",
  chrome: "Dans Chrome : l'icône d'installation au bout de la barre d'adresse (un écran avec une flèche), ou le menu <b>⋮</b> → <b>« Installer Foulée »</b> (rubrique « Caster, enregistrer et partager »).",
  edge: "Dans Edge : l'icône d'installation au bout de la barre d'adresse, ou le menu <b>…</b> → <b>Applications → « Installer Foulée »</b>.",
  android: "Dans Chrome : menu <b>⋮</b> → <b>« Ajouter à l'écran d'accueil »</b> ou <b>« Installer l'application »</b>.",
  autre: "Ouvre cette adresse dans <b>Chrome</b> ou <b>Edge</b> (ordinateur, Android) ou dans <b>Safari</b> (iPhone) pour l'installer.",
};

/** La rubrique « Installer Foulée » : le bouton (Chrome, Edge), ou comment faire. `compact` : dans la mise en route. */
export function installPanel(box, { toast, compact = false } = {}) {
  const paint = () => {
    if (!box.isConnected) { listeners.delete(paint); return; }
    if (installed()) {
      box.innerHTML = `<p class="computed">${icon("check")}Foulée est installé : tu l'utilises en ce moment dans sa propre fenêtre.</p>`;
      return;
    }
    const where = platform();
    box.innerHTML = `${compact ? "" : `<p class="hint">Foulée s'ouvre alors dans sa propre fenêtre, sans barre d'adresse, avec son icône
        sur le bureau ou dans le menu Démarrer (Windows), dans le Launchpad (Mac) ou sur l'écran d'accueil (téléphone) :
        comme une application, toujours à jour. C'est le navigateur qui l'installe : Chrome ou Edge, celui que tu préfères.</p>`}
      ${offer ? `<div class="inline-actions"><button class="btn btn-primary" type="button" data-install>${icon("download")}Installer Foulée sur cet appareil</button></div>`
        : `<p class="hint">${MANUAL[where]}</p>`}
      ${offer && where === "chrome" ? `<p class="hint">Chrome te propose ensuite de créer un raccourci sur le bureau ; Edge, de l'épingler à la barre des tâches ou au bureau.</p>` : ""}`;
    box.querySelector("[data-install]")?.addEventListener("click", async () => {
      const event = offer;
      if (!event) return;
      offer = null;
      try {
        await event.prompt();
        const choice = await event.userChoice;
        if (choice?.outcome === "accepted") toast?.("Foulée est installé : retrouve-le sur ton bureau ou dans le menu Démarrer.");
      } catch (err) { toast?.("Installation impossible depuis ce bouton : passe par le menu du navigateur.", { error: true }); }
      paint();
    });
  };
  listeners.add(paint);
  paint();
}
