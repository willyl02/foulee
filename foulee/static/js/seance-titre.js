// Le nom d'une séance, écrit d'après ses blocs, pendant qu'on la compose :
// - classique : « Seuil 3 × 10 min », « Footing 45 min + 6 lignes droites » ;
// - technique, à la façon des coachs : « 20' + gammes + 3 LD / 3 × 10' seuil r2' / 10' » (le même que dans les plans :
//   plan_course.py). r : la récup entre les répétitions, R : entre les séries, LD : lignes droites, EF : endurance
//   fondamentale, EA : endurance active, SL : sortie longue.
const LIMIT = 80;       // le nom d'une séance, dans Foulée
const LONG = 75;        // minutes : au-delà, un footing est une sortie longue
const EASY = 72;        // % de VMA : l'endurance fondamentale s'arrête là…
const ACTIVE = 80;      // … et l'endurance active ici

/** Ce qu'est un bloc, d'après son nom et son genre. */
export function kindOf(b) {
  const name = (b.nom || "").toLowerCase();
  if (/gammes?\b|[ée]ducatif/.test(name)) return "gammes";
  if (/lignes?\s+droites?|\bld\b/.test(name)) return "ld";
  if (/\bppg\b|gainage/.test(name)) return "ppg";
  if (b.genre === "echauffement" || b.genre === "calme") return b.genre;
  if (b.genre === "transition") return "pause";
  // les séances gardées avant que la transition ait son genre à elle
  if (/entre les s[ée]ries/.test(name) || (b.genre === "libre" && /^(r[ée]cup|trot|marche|pause)/.test(name))) return "pause";
  return "corps";
}

const plain = (n) => String(Math.round(n * 100) / 100).replace(".", ",");
/** 45'' · 1'30 · 25' · 1h05 */
function short(minutes) {
  const s = Math.round(minutes * 60); const m = Math.floor(s / 60);
  if (s < 60) return `${s}''`;
  if (m >= 60) return `${Math.floor(m / 60)}h${String(m % 60).padStart(2, "0")}`;
  return s % 60 ? `${m}'${String(s % 60).padStart(2, "0")}` : `${m}'`;
}
/** 45 s · 1 min 30 · 25 min · 1 h 05 */
function long(minutes) {
  const s = Math.round(minutes * 60); const m = Math.floor(s / 60);
  if (s < 60) return `${s} s`;
  if (m >= 60) return `${Math.floor(m / 60)} h${m % 60 ? ` ${String(m % 60).padStart(2, "0")}` : ""}`;
  return `${m} min${s % 60 ? ` ${String(s % 60).padStart(2, "0")}` : ""}`;
}
const km = (m) => (m >= 1000 ? `${plain(m / 1000)} km` : `${m} m`);

/** Ce que le nom du bloc dit de son effort : [en clair, en abrégé]. */
function effortOf(b) {
  const name = (b.nom || "").toLowerCase();
  const race = /allure\s+(?:de\s+)?(5\s*km|10\s*km|semi|marathon|objectif|course)/.exec(name);
  if (race) { const what = race[1].replace(/\s+/g, " ").replace(/^(\d+)km/, "$1 km"); return [`Allure ${what}`, `allure ${what}`]; }
  if (/c[ôo]tes?\b/.test(name)) return ["Côtes", "côte"];
  if (/fartlek/.test(name)) return ["Fartlek", "fartlek"];
  if (/tempo/.test(name)) return ["Tempo", "tempo"];
  if (/seuil/.test(name)) return ["Seuil", "seuil"];
  return null;
}
const many = (b) => (b.repetitions || 1) > 1;
/** Une séance de qualité se lit à ses répétitions, à son intensité ou à son nom ; le reste est du footing. */
export const hard = (b) => kindOf(b) === "corps" && (Boolean(effortOf(b)) || (many(b) && !(b.pct_vma <= EASY)) || b.pct_vma > ACTIVE || b.zone_fc >= 4);
const said = (b) => Boolean(b.duree_min || b.distance_m || b.libre);  // un bloc encore vide ne se lit pas

/** « 30/30 », « 1'/1' » : l'effort et sa récup d'un seul trait, quand les deux sont courts. */
function pair(b, spell) {
  const [work, rest] = [b.duree_min, b.recup_min];
  if (!many(b) || !work || !rest || work > 1.5 || rest > 1.5) return "";
  if (work < 1 && rest < 1) return `${Math.round(work * 60)}/${Math.round(rest * 60)}`;
  return work === rest && spell === short ? `${short(work)}/${short(rest)}` : "";
}

// ------------------------------------------------------------------ technique
function restOf(b) {
  if (!many(b)) return "";
  if (/desc/i.test(b.recup_texte || "")) return " r descente";
  return b.recup_min ? ` r${short(b.recup_min)}${/march/i.test(b.recup_texte || "") ? " marche" : ""}` : b.recup_libre ? " r Lap" : b.recup_texte ? ` r ${b.recup_texte}` : "";
}
function token(b) {
  const kind = kindOf(b); const n = b.repetitions || 1;
  const size = b.duree_min ? short(b.duree_min) : b.distance_m ? (many(b) ? String(b.distance_m) : km(b.distance_m)) : (b.nom || "libre").toLowerCase();
  if (kind === "gammes") return "gammes";
  if (kind === "ld") return `${n} LD`;
  if (kind === "ppg") return `PPG${b.duree_min ? ` ${short(b.duree_min)}` : ""}`;
  if (kind === "pause") return b.libre ? "R Lap" : `R${size}`;
  if (kind !== "corps") return size;
  const both = pair(b, short);
  const word = effortOf(b)?.[1];
  const pct = b.pct_vma ? `(${b.pct_vma} %)` : "";
  const how = /vallonn/i.test(b.nom || "") ? "EF vallonné" : word ? `${word}${both && pct && word === "fartlek" ? ` ${pct}` : ""}`
    : /r[ée]cup/i.test(b.nom || "") || (b.pct_vma <= 60 && !many(b)) ? "récup"
      : b.pct_vma ? (many(b) && b.pct_vma > EASY ? pct : b.pct_vma <= EASY ? "EF" : b.pct_vma <= ACTIVE ? "EA" : pct) : b.zone_fc ? `Z${b.zone_fc}` : "";
  return `${many(b) ? `${n} × ` : ""}${both || size}${how ? ` ${how}` : ""}${both ? "" : restOf(b)}`;
}
/** Les footings qui se suivent s'additionnent : « 15' EF + 15' EF » s'écrit « 30' EF ». */
function joined(blocs) {
  const out = [];
  for (const b of blocs) {
    const last = out.at(-1);
    const same = last && !many(b) && !many(last) && b.duree_min && last.duree_min && !effortOf(b) && kindOf(b) === "corps" && kindOf(last) === "corps"
      && token({ ...b, duree_min: 1 }) === token({ ...last, duree_min: 1 });
    if (same) last.duree_min += b.duree_min; else out.push({ ...b });
  }
  return out;
}
/** Les séries d'une séance, séparées par une récup : la même répétée ne compte qu'une fois. « 8 × 30/30 », 3 min,
 *  « 8 × 30/30 » donne [{ times: 2, one: "8 × 30/30", rest: "R3'" }]. */
function sets(blocs, write) {
  const out = [{ times: 1, blocs: [], rest: "" }];
  for (const b of blocs) if (kindOf(b) === "pause") { out.at(-1).rest = token(b); out.push({ times: 1, blocs: [], rest: "" }); } else out.at(-1).blocs.push(b);
  return out.map((x) => ({ ...x, one: x.blocs.map(write).join(" + ") })).filter((x) => x.one).reduce((list, x) => {
    const last = list.at(-1);
    if (last?.one === x.one && (last.times === 1 || !last.next || last.next === last.rest)) { last.times += 1; last.next = x.rest; } else list.push({ ...x, next: x.rest });
    return list;
  }, []);
}
/** Une pyramide : des efforts d'une fois, de tailles qui changent, chacun suivi de sa récup. Rend « 1'-2'-3'-2'-1' ». */
function ladder(blocs, write) {
  const steps = blocs.filter((b) => kindOf(b) !== "pause");
  if (steps.length < 3 || steps.length * 2 - 1 !== blocs.length || blocs.some((b, i) => (kindOf(b) === "pause") !== (i % 2 === 1))) return "";
  const key = steps.every((b) => b.duree_min >= 1) ? "duree_min" : steps.every((b) => b.distance_m) ? "distance_m" : "";
  if (!key || steps.some(many) || new Set(steps.map((b) => b[key])).size < 2) return "";
  return write(steps.map((b) => b[key]), key, steps);
}
/** L'échauffement, le cœur, le retour au calme. Une transition ne compte qu'entre deux efforts : le temps de rejoindre la piste, de
 *  se placer au départ, n'entre pas dans le nom. */
function parts(blocs) {
  const all = (blocs || []).filter(said);
  const list = all.filter((b, i) => kindOf(b) !== "pause" || (all.slice(0, i).some(hard) && all.slice(i).some(hard)));
  let from = 0; let to = list.length;
  while (from < to && list[from].genre === "echauffement") from += 1;
  while (to > from && (list[to - 1].genre === "calme" || kindOf(list[to - 1]) === "ppg")) to -= 1;
  if (!list.slice(to).some((b) => b.genre === "calme")) to = list.length;  // la PPG suit le retour au calme, ou le footing
  return [list.slice(0, from), list.slice(from, to), list.slice(to)];
}
const total = (blocs) => blocs.reduce((sum, b) => sum + (b.duree_min || 0) * (b.repetitions || 1), 0);

export function technique(blocs) {
  const [warm, body, calm] = parts(blocs);
  const heart = joined(body);
  const steps = ladder(heart, (sizes, key, list) => {
    const same = list.every((b) => b.pct_vma === list[0].pct_vma) && list[0].pct_vma;
    return `${sizes.map((x) => (key === "duree_min" ? short(x) : x)).join("-")}${same ? ` (${same} %)` : ""}`;
  });
  let middle = steps || sets(heart, token).map((x, i, all) => {
    if (x.times < 2) return `${x.one}${i < all.length - 1 && x.rest ? ` + ${x.rest}` : ""}`;
    const [, inside, pct, after] = /^(.*?)(?: \((\d+ %)\))?( r\S+)?$/.exec(x.one);      // « 2 × (8 × 30/30) 100 % R3' »
    return `${x.times} × (${inside}${after || ""})${pct ? ` ${pct}` : ""} ${x.rest}`;
  }).join(" + ");
  if (!warm.length && total(body.filter((b) => !many(b))) >= LONG && /^\S+ EF\b/.test(middle)) middle = `SL ${middle}`;
  const text = [warm.map(token).join(" + "), middle, calm.map(token).join(" + ")].filter(Boolean).join(" / ");
  return fit(text.length > LIMIT ? text.replace(/ \(\d+ %\)/g, "") : text);
}

// ------------------------------------------------------------------ classique
function family(b) {
  const word = effortOf(b);
  if (word) return word[0];
  if (!b.pct_vma) return "";
  if (b.pct_vma <= ACTIVE) return "Endurance active";
  if (b.pct_vma < 90) return "Seuil";
  return b.pct_vma >= 97 || (b.duree_min || 9) <= 1.25 || (b.distance_m || 9999) <= 400 ? "VMA courte" : "VMA longue";
}
function dose(b) {
  const size = pair(b, long) || (b.duree_min ? long(b.duree_min) : b.distance_m ? (many(b) && b.distance_m < 5000 ? `${b.distance_m} m` : km(b.distance_m)) : "");
  return many(b) ? `${b.repetitions} × ${size || (b.nom || "touche Lap").replace(/^./, (c) => c.toLowerCase())}` : size;
}

/** Ailleurs qu'en course à pied, ni footing ni VMA : le sport, et ce qu'on y fait. */
const AUTRES = { velo: "Vélo", natation: "Natation", cardio: "Cardio", souplesse: "Souplesse", marche: "Marche", autre: "Séance" };
function other(word, heart) {
  const work = heart.filter((b) => (kindOf(b) === "corps" && (many(b) || hard(b))) || kindOf(b) === "pause");
  if (work.some((b) => kindOf(b) === "corps")) return fit(`${word} ${series(work)}`);
  const minutes = total(heart);
  const meters = heart.reduce((sum, b) => sum + (b.distance_m || 0), 0);
  return minutes || meters ? fit(`${word} ${minutes ? long(minutes) : km(meters)}`) : "";
}
/** Les efforts d'une séance, trois au plus : « 2 × (8 × 30/30) + 5 × 1000 m ». ``named`` : ce qu'on écrit devant chacun. */
const series = (blocs, named = () => "") => sets(blocs, dose).slice(0, 3)
  .map((x, i) => `${named(x.blocs[0], i)}${x.times > 1 ? `${x.times} × (${x.one})` : x.one}`).join(" + ");

/** ``sport`` : celui de la séance ; un footing ne se dit qu'en course à pied. */
export function classique(blocs, sport = "course") {
  const [warm, body] = parts(blocs);
  const heart = joined(body);
  if (!heart.length) return "";                               // rien encore entre l'échauffement et le retour au calme
  if (AUTRES[sport]) return other(AUTRES[sport], heart);
  const quality = heart.filter(hard);
  const easy = heart.filter((b) => kindOf(b) === "corps" && !hard(b));
  const run = total(easy);
  const steps = ladder(heart, (sizes, key) => `Pyramide ${sizes.map(plain).join("-")} ${key === "duree_min" ? "min" : "m"}`);
  if (steps) return fit(steps);
  const walk = easy.find((b) => many(b) && /march/i.test(b.recup_texte || ""));
  if (walk && !quality.length) return fit(`Course et marche ${dose(walk)}`);
  if (quality.length && run >= LONG - 15 && kindOf(heart[0]) === "corps" && !hard(heart[0])) {
    const b = quality[0];                                     // une sortie longue, et ce qu'elle a dedans
    return fit(`Sortie longue ${long(whole(blocs))} avec ${dose(b)}${family(b) ? ` ${family(b).charAt(0).toLowerCase()}${family(b).slice(1)}` : ""}`);
  }
  if (quality.length) {
    const first = family(quality[0]);
    const text = `${first} ${series(heart.filter((b) => hard(b) || kindOf(b) === "pause"),
      (b, i) => (i && effortOf(b) && family(b) !== first ? `${family(b).toLowerCase()} ` : ""))}`.trim();
    return fit(quality[0].zone_fc && !quality[0].pct_vma && !effortOf(quality[0]) ? `${text} en zone ${quality[0].zone_fc}` : text);
  }
  const extras = [...heart, ...warm].filter((b) => ["ld", "gammes", "ppg"].includes(kindOf(b)));
  const names = [...new Set(extras.map((b) => (kindOf(b) === "ld" ? `${b.repetitions || 1} lignes droites` : kindOf(b) === "ppg" ? "PPG" : "gammes")))];
  const minutes = run;
  const meters = easy.reduce((sum, b) => sum + (b.distance_m || 0), 0);
  if (!minutes && !meters) return names.length ? fit(names.join(" + ").replace(/^./, (c) => c.toUpperCase())) : "";
  const slow = easy.length && easy.every((b) => b.pct_vma <= 60 || /r[ée]cup/i.test(b.nom || ""));
  const base = minutes >= LONG ? "Sortie longue" : slow ? "Footing de récupération" : "Footing";
  return fit(`${base} ${minutes ? long(minutes) : km(meters)}${names.map((x) => ` + ${x}`).join("")}`);
}
/** La séance entière, récups comprises. */
const whole = (blocs) => (blocs || []).filter(said).reduce((sum, b) => sum + (b.duree_min || 0) * (b.repetitions || 1) + (many(b) ? (b.repetitions - 1) * (b.recup_min || 0) : 0), 0);

/** Trop long : coupé entre deux efforts, jamais au milieu d'un chiffre. */
function fit(text) {
  if (text.length <= LIMIT) return text;
  const room = text.slice(0, LIMIT - 1);
  const at = Math.max(room.lastIndexOf(" + "), room.lastIndexOf(" / "));
  return `${at > 20 ? room.slice(0, at) : room.trimEnd()}…`;
}
