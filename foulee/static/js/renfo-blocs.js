// Les blocs d'une séance de renfo : des exercices qui s'enchaînent, une série chacun, et le tour recommence ; puis le bloc suivant.
// La séance garde ses exercices en une seule liste (« circuit » : le numéro du bloc de chacun) et ses blocs à côté (« circuits » :
// les tours, le repos après chaque tour). Ici, on passe de cette liste à ce qu'on voit à l'écran, et retour. Sans page ni réseau.

/** Le temps de passer d'une jambe à l'autre (en secondes), un bloc tout neuf, et la transition entre deux de ses exercices. */
export const COTE = 10;
export const BLOC = { tours: 3, repos_s: 60, cote_s: COTE };
export const TRANSITION = 15;
export const MAX_TOURS = 10;

/** La séance, morceau par morceau, dans l'ordre : un bloc ({tours, repos_s, cote_s, exercices}) ou des exercices hors bloc ({exercices}).
 *  Un bloc encore vide est là aussi : on vient de l'ajouter. Une séance gardée avant les blocs n'avait qu'un « circuit », de tous
 *  ses exercices. */
export function morceaux(s) {
  const old = !s.circuits && s.circuit?.tours ? s.circuit : null;
  const blocs = old ? [old] : s.circuits || [];
  const out = [];
  let shown = 0, inside, piece = null;
  const vides = (until) => { for (; shown < until; shown += 1) out.push({ ...blocs[shown], exercices: [] }); };
  for (const e of s.exercices || []) {
    const n = old ? 0 : blocs[e.circuit] ? e.circuit : null;
    if (!piece || n !== inside) {
      if (n !== null) vides(n);
      out.push(piece = { ...(n !== null ? blocs[n] : {}), exercices: [] });
      if (n !== null) shown = Math.max(shown, n + 1);
      inside = n;
    }
    piece.exercices.push(e);
  }
  vides(blocs.length);
  return out;
}

/** Le retour : range la séance d'après ses morceaux. Les blocs se renumérotent dans l'ordre où on les voit. */
export function ranger(s, pieces) {
  const circuits = [], exercices = [];
  for (const { tours, repos_s, cote_s, exercices: list } of pieces) {
    if (tours) circuits.push({ tours, repos_s, cote_s: cote_s ?? COTE });
    for (const { circuit, ...e } of list) exercices.push(tours ? { ...e, circuit: circuits.length - 1 } : e);
  }
  delete s.circuit;
  return Object.assign(s, { exercices, circuits });
}

/** Déplacer un exercice. La séance se lit comme une file : les exercices, et de part et d'autre de chaque bloc, son début et sa
 *  fin. Passer un début fait entrer dans le bloc, passer sa fin en fait sortir. ``to`` : la place visée dans cette file, comptée
 *  avant le déplacement. ``enSeries(exercice)`` : sa récup, s'il sort d'un bloc. Rend le nouveau numéro de l'exercice. */
export function deplacer(s, from, to, enSeries = (x) => x.recup_s) {
  const line = [];
  for (const piece of morceaux(s)) line.push(...(piece.tours ? [{ debut: piece }, ...piece.exercices, { fin: true }] : piece.exercices));
  const at = line.indexOf((s.exercices || [])[from]);
  if (at < 0) return from;
  const [moved] = line.splice(at, 1);
  line.splice(Math.max(0, to > at ? to - 1 : to), 0, moved);
  const pieces = [];
  let piece = null;
  for (const x of line) {
    if (x.debut) pieces.push(piece = { ...x.debut, exercices: [] });
    else if (x.fin) piece = null;
    else {
      if (!piece) pieces.push(piece = { exercices: [] });
      if (x === moved && Boolean(piece.tours) !== Number.isInteger(x.circuit)) {
        x.recup_s = piece.tours ? Math.min(x.recup_s ?? TRANSITION, TRANSITION) : enSeries(x);
      }
      piece.exercices.push(x);
    }
  }
  const place = pieces.flatMap((p) => p.exercices).indexOf(moved);
  ranger(s, pieces);
  return place;
}

/** Où est un exercice dans cette file (voir ``deplacer``). */
export function rang(s, index) {
  let seen = 0, at = 0;
  for (const piece of morceaux(s)) {
    if (piece.tours) at += 1;
    if (index < seen + piece.exercices.length) return at + index - seen;
    seen += piece.exercices.length;
    at += piece.exercices.length + (piece.tours ? 1 : 0);
  }
  return at;
}

/** Les séries de toute la séance : dans un bloc, une par tour. */
export const series = (s) => morceaux(s).reduce((n, p) => n + p.exercices.reduce((a, e) => a + (p.tours || e.series), 0), 0);

/** Un exercice qui se fait un côté après l'autre. */
export const deCote = (e) => /par (jambe|côté|bras|pied|main)/i.test(e.reps || "");

/** « Bloc 2 : 4 tours, une série de chaque exercice, 60 s de repos après chaque tour, 10 s pour changer de côté » */
export const titreBloc = (n, { tours, repos_s, cote_s, exercices }) => `Bloc ${n} : ${tours} tours, une série de chaque exercice${repos_s ? `, ${repos_s} s de repos après chaque tour` : ""}${cote_s && (!exercices || exercices.some(deCote)) ? `, ${cote_s} s pour changer de côté` : ""}`;

/** Durée estimée : 40 s par série (ou la durée écrite), les deux côtés, la récup ; 30 s pour passer à l'exercice suivant. La même
 *  règle que renfo_catalogue.py (seconds_of), qui propose des séances de la durée demandée. Dans un bloc : la transition, puis le
 *  repos du tour ; après le tout dernier, c'est fini. */
export function minutes(s) {
  let sec = (s.echauffement ? 300 : 0) + (s.etirements ? 300 : 0);
  const one = (e, cote) => {
    const m = /^(\d+)(?:\s*à\s*\d+)?\s*s\b/i.exec(e.reps || "");
    const side = m ? Number(m[1]) : 40;
    return deCote(e) ? 2 * side + (cote || 0) : side;
  };
  const pieces = morceaux(s).filter((p) => p.exercices.length);
  pieces.forEach((p, i) => {
    if (p.tours) {
      const lap = p.exercices.reduce((n, e, k) => n + one(e, p.cote_s) + (k < p.exercices.length - 1 ? e.recup_s || 0 : 0), 0);
      sec += p.tours * (lap + (p.repos_s || 0)) - (i === pieces.length - 1 ? p.repos_s || 0 : 0);
    } else for (const e of p.exercices) sec += e.series * one(e, s.cote_s ?? COTE) + Math.max(0, e.series - 1) * (e.recup_s || 0) + 30;
  });
  return Math.round(sec / 60);
}
