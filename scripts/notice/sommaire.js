// Dans la page d'une notice : numéros de chapitre, sommaire et index cliquables, renvois, typographie.
// Appelé par pdf.py (Playwright) : une première fois sans numéros de page, puis avec ceux lus dans le premier PDF.
() => {
  const slug = (text) => text.toLowerCase().normalize("NFD").replace(/[\u0300-\u036f]/g, "").replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
  const el = (tag, cls, html = "") => { const n = document.createElement(tag); if (cls) n.className = cls; n.innerHTML = html; return n; };
  // l'ancre tient en trois chiffres dès le premier passage : poser les numéros ne déplace rien
  const link = (id, html, cls = "") => `<a class="${cls}" href="#${id}">${html}<i class="pg" data-page="${id}">000</i></a>`;
  const label = (h) => { const c = h.cloneNode(true); c.querySelectorAll("small, .n").forEach((x) => x.remove()); return c.innerHTML.trim(); };

  // Espaces insécables du français, partout sauf dans le code
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n = walker.nextNode(); n; n = walker.nextNode()) {
    if (n.parentElement.closest("code, style, script")) continue;
    n.data = n.data.replace(/« /g, "«\u00a0").replace(/ »/g, "\u00a0»").replace(/ ([:;?!%])/g, "\u00a0$1")
      .replace(/(\d) (km|min|h|s|m|kg|ko|Mo|bpm|j|mm|rép|séries|semaines|jours|mois|ans)\b/g, "$1\u00a0$2");
  }

  // Numéros, identifiants uniques, titres
  const used = new Set([...document.querySelectorAll("[id]")].map((n) => n.id));
  const chapters = [...document.querySelectorAll(".chapter[id]")];
  const byId = {};
  chapters.forEach((section, i) => {
    const h1 = section.querySelector("h1");
    h1.id = section.id;
    section.removeAttribute("id");
    h1.prepend(el("span", "n", String(i + 1)));
    const heads = [...section.querySelectorAll("h2")];
    [...heads, ...section.querySelectorAll("h3, [data-ix]")].forEach((h) => {
      if (h.id) return;
      let id = `${h1.id}-${slug(h.textContent).slice(0, 40)}`;
      while (used.has(id)) id += "x";
      used.add(id);
      h.id = id;
    });
    byId[h1.id] = { n: i + 1, title: label(h1), heads, h1, section };
    section.querySelectorAll("h2, h3").forEach((h) => { byId[h.id] = { n: i + 1, title: label(h) }; });
    // la ligne de titres d'un tableau, répétée en haut de la page suivante quand il est coupé
    section.querySelectorAll("table").forEach((table) => {
      const first = table.querySelector("tr");
      if (![...first.children].every((c) => c.tagName === "TH")) return;
      const head = document.createElement("thead");
      head.append(first);
      table.prepend(head);
    });
  });

  // « Dans ce chapitre », sous le titre et l'introduction
  chapters.forEach((section) => {
    const h1 = section.querySelector("h1"), { heads } = byId[h1.id];
    if (heads.length < 3) return;
    // data-detail : un chapitre à tiroirs (Réglages, plans), ses sous-titres aussi
    const shown = section.hasAttribute("data-detail") ? [...section.querySelectorAll("h2, h3")] : heads;
    const box = el("nav", "inchapter", `<b>Dans ce chapitre</b>${shown.map((h) => link(h.id, `<span>${label(h)}</span>`, h.tagName === "H3" ? "sub" : "")).join("")}`);
    const lead = h1.nextElementSibling?.classList.contains("lead") ? h1.nextElementSibling : h1;
    lead.after(box);
  });

  // Le sommaire : parties, chapitres, sections
  const toc = document.querySelector("[data-toc]");
  if (toc) {
    let html = "", part = null;
    chapters.forEach((section) => {
      const c = byId[section.querySelector("h1").id];
      if (section.dataset.part && section.dataset.part !== part) { part = section.dataset.part; html += `<h2 class="part">${part}</h2>`; }
      html += `<div class="toc-ch">${link(c.h1.id, `<b class="n">${c.n}</b><b class="t">${c.title}</b>`, "ch")}${
        [...section.querySelectorAll("h2, h3:not(.card h3)")].map((h) => link(h.id, `<span class="t">${label(h)}</span>`, h.tagName === "H2" ? "sec" : "sub")).join("")}</div>`;
    });
    toc.innerHTML = html;
  }

  // Les renvois : <a href="#id" data-r></a> devient « chapitre 12, p. 48 » ; avec un texte, il est gardé ; data-r="p" ne
  // donne que la page (« p. 48 »), pour la colonne d'un tableau
  document.querySelectorAll("a[data-r]").forEach((a) => {
    const id = a.getAttribute("href").slice(1), target = byId[id];
    if (!target && !document.getElementById(id)) throw new Error(`renvoi perdu : ${id}`);
    if (a.dataset.r === "p") { a.innerHTML = `p.\u00a0<i class="pg" data-page="${id}">000</i>`; return; }
    const text = a.innerHTML.trim();
    const full = document.getElementById(id).tagName === "H1" ? `chapitre\u00a0${target?.n}` : `«\u00a0${target?.title || ""}\u00a0»`;
    a.innerHTML = `${text || full} <small>(p.\u00a0<i class="pg" data-page="${id}">000</i>)</small>`;
  });
  document.querySelectorAll('a[href^="#"]').forEach((a) => {
    if (!document.getElementById(a.getAttribute("href").slice(1))) throw new Error(`lien interne perdu : ${a.getAttribute("href")}`);
  });

  // L'index : data-ix="terme;autre terme" sur n'importe quel élément d'un chapitre
  const index = document.querySelector("[data-index]");
  if (index) {
    const terms = {};
    document.querySelectorAll("[data-ix]").forEach((n) => n.dataset.ix.split(";").map((t) => t.trim()).filter(Boolean)
      .forEach((t) => { (terms[t] ??= []).push(n.id); }));
    const fold = (t) => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
    let letter = "", html = "";
    Object.keys(terms).sort((a, b) => fold(a).localeCompare(fold(b), "fr")).forEach((t) => {
      const first = /[a-z]/.test(fold(t)[0]) ? fold(t)[0].toUpperCase() : "0-9";
      if (first !== letter) { letter = first; html += `<h3>${letter}</h3>`; }
      html += `<p>${t} ${terms[t].map((id) => `<a href="#${id}"><i class="pg" data-page="${id}">000</i></a>`).join(", ")}</p>`;
    });
    index.innerHTML = html;
  }
}
