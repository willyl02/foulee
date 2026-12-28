// Les mots de chaque montre. Foulée parle de « ton calendrier Garmin Connect » ou de « ton calendrier COROS » selon celle où
// partent les séances ; et le geste change avec elle : une Garmin se synchronise, une COROS reçoit ses séances par son appli.
const BRANDS = {
  garmin: {
    cle: "garmin", nom: "Garmin", compte: "compte Garmin Connect", agenda: "calendrier Garmin Connect", site: "Garmin Connect",
    section: "montre",
    arrive: "ta montre la récupère à sa synchro",
    recue: "Ta montre la reçoit à la synchro.",
    geste: "synchronise ta montre",
    parcours: "Il arrive dans le menu Parcours de ta montre Garmin, à sa prochaine synchro.",
    parcoursEnvoye: "Envoyé. Synchronise ta montre : il sera dans le menu Parcours.",
  },
  coros: {
    cle: "coros", nom: "COROS", compte: "compte COROS", agenda: "calendrier COROS", site: "COROS",
    section: "coros",
    arrive: "elle passe sur ta montre quand tu ouvres l'appli COROS",
    recue: "Elle passe sur ta montre quand tu ouvres l'appli COROS.",
    geste: "ouvre l'appli COROS pour qu'elle passe sur ta montre",
    parcours: "Il arrive dans les itinéraires de ton appli COROS ; de là, tu l'envoies sur ta montre.",
    parcoursEnvoye: "Envoyé. Ouvre l'appli COROS : il est dans tes itinéraires, à envoyer de là sur ta montre.",
  },
};

const IMAGES = "/static/img/marques/";

/** Le logo entier d'une marque, sur sa plaque blanche (ses lettres sont noires) : là où l'on choisit la sienne. */
export const brandLogo = (cle) => `<span class="marque-plaque"><img src="${IMAGES}${cle}.webp" alt="${BRANDS[cle].nom}"></span>`;

/** Son petit logo seul, en guise d'icône. Dans les textes, il se pose tout seul devant le nom (logos-marques.js). */
export const brandIcon = (cle) => `<i class="marque-icone" data-marque="${cle}" aria-hidden="true"></i>`;

/** ``watch`` : le nom de la marque (boot.en_ligne.montre), ou ce que le serveur dit d'une montre, d'un envoi ou d'une liaison à
 *  faire : « marque » n'y est que pour une COROS. */
export const brandOf = (watch) => BRANDS[(typeof watch === "string" ? watch : watch?.marque) === "coros" ? "coros" : "garmin"];

/** Celle où partent les séances de ce compte. */
export const myBrand = (boot) => brandOf(boot?.en_ligne?.montre || "garmin");

/** La nouveauté « montres COROS » est-elle ouverte à ce compte ? */
export const corosOpen = (boot) => Boolean(boot?.en_ligne?.nouveautes?.coros);
