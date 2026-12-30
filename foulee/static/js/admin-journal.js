// Page d'administration : « Journal ». Ce qui se passe dans Foulée, le plus récent d'abord (relais/journal.py), relu toutes
// les dix secondes tant que la rubrique est ouverte. Les filtres se font sur le serveur : ils portent sur les sept jours.
const $ = (s) => document.querySelector(s);
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const KINDS = { utilisateur: "Membre", admin: "Admin", connexion: "Connexion", service: "Service", systeme: "Système" };
const LEVELS = { attention: "à surveiller", erreur: "erreur" };
const STEP = 200;

const section = $("#sec-journal"), box = $("#jr-lignes"), more = $("#jr-plus"), status = $("#jr-etat"), search = $("#jr-chercher");
const wish = { genre: "", niveau: "", limite: STEP };
let asked = 0, drawn = "";

const day = (d) => d.toLocaleDateString("fr-FR", { weekday: "long", day: "numeric", month: "long" });

function draw(lines) {
  let last = "", out = "";
  for (const line of lines) {
    const at = new Date(line.t * 1000), today = day(at);
    if (today !== last) { out += `<h3>${esc(today)}</h3>`; last = today; }
    out += `<div class="jr-l ${esc(line.niveau)}"><time>${at.toLocaleTimeString("fr-FR")}</time><b class="jr-g ${esc(line.genre)}">${esc(KINDS[line.genre] || line.genre)}</b>`
      + `<p>${line.qui ? `<b>${esc(line.qui)}</b> ` : ""}${LEVELS[line.niveau] ? `<em>${LEVELS[line.niveau]}</em> ` : ""}${esc(line.texte)}</p></div>`;
  }
  return out || '<p class="hint">Rien à montrer avec ces filtres.</p>';
}

async function load() {
  const turn = ++asked;                          // une réponse lente ne remplace pas celle d'un filtre choisi après
  const query = new URLSearchParams({ genre: wish.genre, niveau: wish.niveau, q: search.value, limite: wish.limite });
  try {
    const res = await fetch(`/api/en-ligne/admin/journal?${query}`, { headers: { "X-Foulee": "1" } });
    window.askCode?.(res);
    const data = await res.json().catch(() => ({}));
    if (turn !== asked) return;
    if (!res.ok) throw new Error(data.detail || "Le journal ne répond pas.");
    const html = draw(data.lignes);
    if (html !== drawn) { box.innerHTML = html; drawn = html; }
    more.hidden = data.lignes.length >= data.total || wish.limite >= 2000;
    status.textContent = `${data.total.toLocaleString("fr-FR")} ligne${data.total > 1 ? "s" : ""} sur 7 jours`;
  } catch (e) {
    if (turn === asked) status.textContent = e.message;
  }
}

section.addEventListener("click", (e) => {
  const button = e.target.closest("[data-jr]");
  if (!button) return;
  wish[button.dataset.jr] = button.dataset.valeur;
  wish.limite = STEP;
  section.querySelectorAll(`[data-jr="${button.dataset.jr}"]`).forEach((b) => b.setAttribute("aria-pressed", String(b === button)));
  load();
});
more.addEventListener("click", () => { wish.limite += STEP; load(); });
let typing;
search.addEventListener("input", () => { clearTimeout(typing); typing = setTimeout(() => { wish.limite = STEP; load(); }, 250); });

const open = () => !section.hidden && !document.hidden;
new MutationObserver(() => { if (open()) load(); }).observe(section, { attributes: true, attributeFilter: ["hidden"] });
setInterval(() => { if (open() && !String(getSelection())) load(); }, 10000);   // pas pendant qu'on copie une ligne
if (open()) load();
