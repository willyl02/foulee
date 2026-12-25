// Garder la main là où l'on écrit. Redessiner un formulaire (box.innerHTML = …) enlève le champ en cours : la frappe
// tombait dans le vide, et la touche Tab repartait du haut de la page. On redessine, puis on revient au même champ,
// reconnu à ses attributs data-… et à ceux du bloc qui l'entoure.
const IGNORED = new Set(["data-cut"]);  // posé au survol (typographie.js), il disparaît avec l'ancien champ

function address(el, box) {
  const parts = [];
  for (let node = el; node && node !== box; node = node.parentElement) {
    const marks = [...node.attributes].filter((a) => a.name.startsWith("data-") && !IGNORED.has(a.name));
    if (marks.length) parts.unshift(marks.map((a) => `[${a.name}="${CSS.escape(a.value)}"]`).join(""));
    else if (node === el) return null;  // rien pour le retrouver
  }
  return parts.join(" ");
}

export function keepFocus(box, draw) {
  const el = box.contains(document.activeElement) ? document.activeElement : null;
  const where = el && address(el, box);
  draw();
  if (!where) return;
  const again = box.querySelector(where);
  again?.focus({ preventScroll: true });
  if (again?.matches("input[type=text], input[type=number]")) again.select();  // comme en arrivant avec Tab
}

/** Après un changement, le navigateur passe au champ suivant : on le laisse faire, puis on redessine autour de lui. */
export const redrawAfter = (box, draw) => setTimeout(() => { if (box.isConnected) keepFocus(box, draw); });
