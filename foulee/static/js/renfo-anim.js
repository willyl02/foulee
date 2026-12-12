// Les exercices de renfo en petites animations : une silhouette au trait qui fait le mouvement en boucle, dans une
// bulle qui s'ouvre au survol (ou d'un toucher) du bouton ▷ d'un exercice. Tout est dessiné ici, en SVG : pas d'image
// ni de GIF venus d'ailleurs, et le dessin suit le thème (clair, sombre) et le dégradé choisi pour la carte du corps
// (les segments des muscles travaillés en prennent la couleur).
//
// Une pose donne la hanche, l'inclinaison du buste, les mains et les pieds ; les coudes et les genoux se calculent
// (deux segments de longueur fixe), pour que les membres gardent leur taille et que les appuis (pieds au sol, mains
// sur la barre) ne glissent pas d'une pose à l'autre.
import { escape } from "./format.js";
import { icon } from "./icons.js";

const L = { tronc: 24, cou: 4, tete: 5.5, bras: 14, avbras: 13, cuisse: 20, tibia: 19, pied: 6.5 };
export const SOL = 92;
export const VIEW = [0, -8, 120, 108];
const DEG = Math.PI / 180;

// Une ligne droite des épaules vers un appui (gainage, pompes) : la hanche à une longueur de buste des épaules.
function line(s, end, part = L.tronc) {
  const dx = end[0] - s[0], dy = end[1] - s[1], n = Math.hypot(dx, dy);
  return { s, h: [s[0] + dx / n * part, s[1] + dy / n * part] };
}
// Debout : la hanche au-dessus des pieds, les jambes presque tendues.
const DEBOUT = { h: [60, 52], t: 0, fa: [60, 90], fb: [62, 90], ra: [1.5, 26.4] };
const ALLONGE = { h: [62, 86], s: [38, 86] };  // sur le dos, la tête à gauche
const BAS = 23;  // les bras le long du corps, dans l'axe du buste (repère du buste)

/*
 * Une animation : vue « cote » (de profil, tournée vers la droite) ou « face » ; des poses, jouées dans l'ordre de seq
 * (puis retour à la première). Une pose :
 *   h  la hanche [x, y] ; t l'inclinaison du buste en degrés (0 debout, 90 couché la tête à droite, -90 la tête à
 *      gauche) ou s, un point vers lequel pointe le buste (les épaules) ; n la tête penchée ;
 *   ha / hb  la main proche / lointaine, à une place fixe ; ra / rb  par rapport à l'épaule ; ma / mb  dans le repère
 *      du buste [le long du buste vers la tête, devant la poitrine] ; fa / fb  les chevilles ; pa / pb  l'angle du
 *      pied (0 à plat vers l'avant, 70 sur la pointe, -50 la pointe levée) ;
 *   ka / kb, ea / eb  le sens des genoux et des coudes (-1 genou vers l'avant, +1 coude vers l'arrière, par défaut) ;
 *   d  la durée pour l'atteindre (s), hold  le temps tenu (s : la barre « Tenir » se remplit).
 * libres : les mains ne tiennent rien (une charge les place : haltères le long du corps, barre sur les épaules…).
 */
export const ANIMS = {
  squat: {
    nom: "Squat", libres: true, conseil: "Le dos droit, les genoux dans l'axe des pieds, descends les fesses vers l'arrière.",
    poses: [{ ...DEBOUT, h: [58, 52], t: 4, ra: [3, 26.2] }, { h: [44, 71], t: 40, fa: [60, 90], fb: [62, 90], ra: [26.7, 0], d: 1 }],
  },
  squat_saute: {
    nom: "Squat sauté", conseil: "Descends en squat, saute bras en haut, et amortis la réception genoux souples.",
    poses: [{ h: [44, 71], t: 40, fa: [60, 90], fb: [62, 90], ra: [-6, 23], d: 0.6 }, { h: [60, 41.5], t: 2, fa: [61, 80], fb: [63, 80], pa: 70, pb: 70, ra: [4, -24.5], d: 0.35, hold: 0.05 }],
  },
  chaise: {
    nom: "Chaise contre le mur", conseil: "Le dos plaqué au mur, les cuisses à l'horizontale, les genoux au-dessus des chevilles.",
    decor: [{ mur: 36 }],
    poses: [{ h: [41, 71], t: 0, fa: [61, 90], fb: [63, 90], ha: [56, 68], hb: [58, 68], hold: 3 }],
  },
  fente_avant: {
    nom: "Fente avant", libres: true, conseil: "Un grand pas en avant, le genou arrière descend vers le sol, le buste reste droit.",
    poses: [
      { ...DEBOUT, h: [52, 52], fa: [54, 90], fb: [52, 90], ra: [4, 21] },
      { h: [56, 57], t: 0, fa: [68, 82], fb: [50, 90], pb: 17, ra: [4, 21], d: 0.4, hold: 0 },
      { h: [56, 70], t: 0, fa: [76, 90], fb: [36, 86], pb: 65, ra: [4, 21], d: 0.5 },
    ],
    seq: [0, 1, 2, 1],
  },
  fente_arriere: {
    nom: "Fente arrière", libres: true, conseil: "Recule une jambe, le genou arrière vers le sol, le poids sur le talon avant.",
    poses: [
      { ...DEBOUT, h: [60, 52], fa: [62, 90], fb: [60, 90], ra: [4, 21] },
      { h: [54, 57], t: 0, fa: [62, 90], fb: [42, 82], pb: 40, ra: [4, 21], d: 0.4, hold: 0 },
      { h: [46, 70], t: 2, fa: [64, 90], fb: [26, 86], pb: 65, ra: [4, 21], d: 0.5 },
    ],
    seq: [0, 1, 2, 1],
  },
  fente_bulgare: {
    nom: "Squat bulgare", libres: true, conseil: "Le pied arrière sur le banc, descends droit, le genou avant au-dessus du pied.",
    decor: [{ banc: [4, 76, 32, 16] }],
    poses: [
      { h: [54, 53], t: 2, fa: [66, 90], fb: [30, 73], pb: 160, ra: [4, 21] },
      { h: [50, 70], t: 8, fa: [66, 90], fb: [30, 73], pb: 160, ra: [4, 21], d: 1 },
    ],
  },
  fente_laterale: {
    nom: "Fente latérale", vue: "face", conseil: "Un grand pas de côté, les fesses en arrière sur la jambe pliée, l'autre jambe tendue.",
    poses: [
      { h: [60, 53], t: 0, fa: [46, 90], ra: [6, 13] },
      { h: [47, 67], t: -12, fa: [44, 90], fb: [82, 90], ra: [9, 14], rb: [-6, 14], d: 0.9 },
    ],
  },
  sdt_roumain: {
    nom: "Soulevé de terre roumain", conseil: "Les jambes presque tendues, pousse les fesses en arrière, le dos reste plat.",
    poses: [{ ...DEBOUT, h: [58, 52], ra: [2, 24] }, { h: [45, 56], t: 76, fa: [60, 90], fb: [62, 90], ra: [0, 25], d: 1.1 }],
  },
  sdt: {
    nom: "Soulevé de terre", conseil: "Le dos plat, pousse dans le sol avec les jambes, la charge reste près des tibias.",
    poses: [{ ...DEBOUT, h: [58, 52], ra: [2, 24] }, { h: [44, 72], t: 46, fa: [60, 90], fb: [62, 90], ra: [0, 25], d: 1.1 }],
  },
  sdt_une_jambe: {
    nom: "Soulevé de terre sur une jambe", conseil: "Le buste et la jambe arrière basculent d'un bloc, le bassin reste horizontal.",
    poses: [
      { ...DEBOUT, h: [58, 52], fa: [60, 90], fb: [56, 89], ra: [2, 24] },
      { h: [52, 55], t: 80, fa: [60, 90], fb: [15, 50], pb: 100, kb: 1, ra: [0, 25], d: 1.2 },
    ],
  },
  pont: {
    nom: "Pont fessier", conseil: "Pousse dans les talons, monte le bassin et serre les fessiers en haut.",
    poses: [
      { ...ALLONGE, fa: [76, 90], fb: [78, 90], ha: [64, 88.5], hb: [65, 88.5], ea: -1, eb: -1 },
      { h: [57, 71], s: [38, 86], n: 38, fa: [76, 90], fb: [78, 90], ha: [64, 88.5], hb: [65, 88.5], ea: -1, eb: -1, d: 0.8, hold: 0.5 },
    ],
  },
  pont_une_jambe: {
    nom: "Pont fessier sur une jambe", conseil: "Une jambe tendue dans l'axe, le bassin monte sans basculer.",
    poses: [
      { ...ALLONGE, fa: [76, 90], fb: [94, 66], ha: [64, 88.5], hb: [65, 88.5], ea: -1, eb: -1 },
      { h: [57, 71], s: [38, 86], n: 38, fa: [76, 90], fb: [91, 50], ha: [64, 88.5], hb: [65, 88.5], ea: -1, eb: -1, d: 0.9, hold: 0.5 },
    ],
  },
  hip_thrust: {
    nom: "Hip thrust", conseil: "Le haut du dos sur le banc, pousse le bassin vers le haut jusqu'à l'horizontale.",
    decor: [{ banc: [4, 72, 28, 20] }], charges: { barre: [{ disque: "h" }] },
    poses: [
      { h: [47, 86], s: [29, 70], fa: [74, 90], fb: [76, 90], ma: [-BAS, 4], mb: [-BAS, 4] },
      { h: [53, 69], s: [29, 70], fa: [74, 90], fb: [76, 90], ma: [-BAS, 4], mb: [-BAS, 4], d: 0.8, hold: 0.4 },
    ],
  },
  kb_swing: {
    nom: "Kettlebell swing", conseil: "Le mouvement vient des hanches : pousse-les vers l'avant, les bras ne font que suivre.",
    objets: [{ kb: "ha" }],
    poses: [
      { h: [47, 59], t: 62, fa: [60, 90], fb: [62, 90], ra: [-7, 24], rb: [-7, 24], d: 0.55 },
      { h: [58, 52], t: -4, fa: [60, 90], fb: [62, 90], ra: [26.7, -1], rb: [26.7, -1], d: 0.55, hold: 0.05 },
    ],
  },
  nordique: {
    nom: "Ischios nordiques", conseil: "Les chevilles calées, descends le plus lentement possible, le corps gainé d'un bloc.",
    decor: [{ cale: [32, 82, 9, 6] }],
    poses: [
      { h: [58, 68], t: 0, fa: [39, 88], fb: [40, 88], pa: 175, pb: 175, ra: [6, 9], rb: [6, 9] },
      { h: [66.5, 69.9], t: 25, fa: [39, 88], fb: [40, 88], pa: 175, pb: 175, ra: [6, 9], rb: [6, 9], d: 1 },
      { h: [76.8, 81.2], t: 70, fa: [39, 88], fb: [40, 88], pa: 175, pb: 175, ha: [104, 90], hb: [105, 90], d: 1.2, hold: 0.3 },
    ],
    seq: [0, 1, 2, 1],
  },
  rowing_inverse: {
    nom: "Rowing inversé", conseil: "Le corps gainé comme une planche, tire la poitrine vers la barre.",
    decor: [{ barre: [38, 47] }],
    poses: [
      { ...line([38, 74], [99, 89]), fa: [99, 89], fb: [100, 89], pa: -55, pb: -55, ha: [38, 47], hb: [40, 47] },
      { ...line([45, 58], [99, 89]), fa: [99, 89], fb: [100, 89], pa: -55, pb: -55, ha: [38, 47], hb: [40, 47], ea: 1, eb: 1, d: 0.8, hold: 0.3 },
    ],
  },
  tirage_elastique: {
    nom: "Tirage à l'élastique", conseil: "Tire les coudes vers l'arrière et serre les omoplates, les épaules basses.",
    decor: [{ ancre: [108, 50] }], objets: [{ elastique: "ha", de: [108, 50] }],
    poses: [
      { h: [56, 53], t: 3, fa: [58, 90], fb: [60, 90], ra: [26.6, 4], rb: [26.6, 4] },
      { h: [56, 53], t: 0, fa: [58, 90], fb: [60, 90], ra: [3, 12], rb: [3, 12], d: 0.8, hold: 0.4 },
    ],
  },
  rowing_un_bras: {
    nom: "Rowing haltère un bras", conseil: "Le dos plat, tire le coude vers le haut et l'arrière, près du corps.",
    decor: [{ banc: [24, 75, 64, 17] }], objets: [{ haltere: "ha" }],
    poses: [
      { h: [47, 53], t: 90, fa: [40, 90], fb: [28, 73], pb: 175, ra: [0, 25], hb: [74, 74] },
      { h: [47, 53], t: 90, fa: [40, 90], fb: [28, 73], pb: 175, ra: [-6, 10], hb: [74, 74], d: 0.8, hold: 0.3 },
    ],
  },
  oiseau: {
    nom: "Oiseau", vue: "face", conseil: "Penché en avant, le dos plat, ouvre les bras sur les côtés en serrant les omoplates.",
    objets: [{ haltere: "ha" }, { haltere: "hb" }],
    poses: [
      { h: [60, 53], t: 0, tl: 0.35, tete: [0, -1], fa: [55, 90], ra: [2, 26.3] },
      { h: [60, 53], t: 0, tl: 0.35, tete: [0, -1], fa: [55, 90], ra: [-24, 3], d: 0.9, hold: 0.3 },
    ],
  },
  face_pull: {
    nom: "Face pull", conseil: "Tire les mains vers le visage, les coudes hauts et écartés.",
    decor: [{ ancre: [108, 26] }], objets: [{ elastique: "ha", de: [108, 26] }],
    poses: [
      { h: [56, 53], t: 2, fa: [58, 90], fb: [60, 90], ra: [26.6, -4], rb: [26.6, -4], ea: -1, eb: -1 },
      { h: [56, 53], t: 0, fa: [58, 90], fb: [60, 90], ra: [7, -9], rb: [7, -9], ea: -1, eb: -1, d: 0.8, hold: 0.4 },
    ],
  },
  tractions: {
    nom: "Tractions", sol: false, conseil: "Pars bras tendus, tire jusqu'au menton au-dessus de la barre, sans balancer.",
    decor: [{ barre: [61, 9] }],
    poses: [
      { h: [61, 60], t: 0, ha: [61, 9], hb: [63, 9], fa: [52, 92], fb: [53, 91] },
      { h: [57, 37], t: 0, ha: [61, 9], hb: [63, 9], fa: [48, 70], fb: [49, 69], d: 1, hold: 0.3 },
    ],
  },
  releve_genoux_suspendu: {
    nom: "Relevé de genoux suspendu", sol: false, conseil: "Suspendu, monte les genoux vers la poitrine sans te balancer.",
    decor: [{ barre: [61, 4] }],
    poses: [
      { h: [61, 55], t: 0, ha: [61, 4], hb: [63, 4], fa: [60, 92], fb: [61, 92], pa: 50, pb: 50 },
      { h: [62, 54], t: -6, ha: [61, 4], hb: [63, 4], fa: [76, 57], fb: [77, 57], pa: 60, pb: 60, d: 0.8, hold: 0.3 },
    ],
  },
  releve_jambes_suspendu: {
    nom: "Relevé de jambes suspendu", sol: false, conseil: "Suspendu, monte les jambes tendues jusqu'à l'horizontale.",
    decor: [{ barre: [61, 4] }],
    poses: [
      { h: [61, 55], t: 0, ha: [61, 4], hb: [63, 4], fa: [60, 92], fb: [61, 92], pa: 50, pb: 50 },
      { h: [62, 54], t: -8, ha: [61, 4], hb: [63, 4], fa: [99, 52], fb: [100, 52], pa: -20, pb: -20, d: 0.9, hold: 0.3 },
    ],
  },
  bird_dog: {
    nom: "Bird dog", conseil: "À quatre pattes, tends le bras et la jambe opposés, le dos reste immobile.",
    poses: [
      { h: [49, 68], t: 90, fa: [31, 90], fb: [32, 90], pa: 175, pb: 175, ha: [73, 90], hb: [74, 90] },
      { h: [49, 68], t: 90, fa: [11, 66], fb: [32, 90], pa: 175, pb: 175, ha: [73, 90], hb: [100, 64], d: 0.9, hold: 0.6 },
    ],
  },
  superman: {
    nom: "Superman", conseil: "Allongé sur le ventre, décolle bras et jambes tendus, le regard vers le sol.",
    poses: [
      { h: [50, 86], s: [74, 86], fa: [12, 87], fb: [13, 87], pa: 178, pb: 178, ha: [100, 88], hb: [101, 88] },
      { h: [50, 86], s: [74, 81], fa: [13, 79], fb: [14, 79], pa: 178, pb: 178, ha: [98, 73], hb: [99, 73], d: 0.8, hold: 0.6 },
    ],
  },
  planche_inversee: {
    nom: "Planche inversée", conseil: "Les mains sous les épaules, monte le bassin jusqu'à aligner épaules, hanches et talons.",
    poses: [
      { h: [60, 84], s: [42, 66], ha: [40, 90], hb: [41, 90], fa: [98, 89], fb: [99, 89], pa: -60, pb: -60 },
      { ...line([40, 65], [98, 89]), ha: [40, 90], hb: [41, 90], fa: [98, 89], fb: [99, 89], pa: -60, pb: -60, d: 0.8, hold: 2.5 },
    ],
  },
  extensions_lombaires: {
    nom: "Extensions lombaires", conseil: "Allongé sur le ventre, décolle le buste en douceur, sans forcer sur la nuque.",
    poses: [
      { h: [50, 86], s: [74, 86], fa: [12, 87], fb: [13, 87], pa: 178, pb: 178, ma: [6, -3], mb: [6, -3], ea: -1, eb: -1 },
      { h: [50, 86], s: [72, 76], fa: [12, 87], fb: [13, 87], pa: 178, pb: 178, ma: [6, -3], mb: [6, -3], ea: -1, eb: -1, d: 0.9, hold: 0.5 },
    ],
  },
  mollets: {
    nom: "Élévation des mollets", libres: true, conseil: "Monte sur la pointe des pieds, tiens une seconde, redescends lentement.",
    poses: [
      { ...DEBOUT, ra: [4, 21] },
      { h: [62, 46.5], t: 0, fa: [63.8, 85.9], fb: [65.8, 85.9], pa: 68, pb: 68, ra: [4, 21], d: 0.7, hold: 0.6 },
    ],
  },
  mollets_une_jambe: {
    nom: "Élévation des mollets sur une jambe", libres: true, conseil: "Sur une jambe, monte haut sur la pointe et redescends lentement.",
    decor: [{ mur: 88 }],
    poses: [
      { ...DEBOUT, fb: [48, 78], pb: 60, kb: 1, ra: [4, 21], ha: [84, 40] },
      { h: [62, 46.5], t: 0, fa: [63.8, 85.9], fb: [50, 72], pa: 68, pb: 60, kb: 1, ha: [84, 35], ra: [4, 21], d: 0.7, hold: 0.6 },
    ],
  },
  mollets_genoux: {
    nom: "Élévation des mollets genoux fléchis", libres: true, conseil: "Les genoux fléchis, monte sur la pointe des pieds : c'est le soléaire qui travaille.",
    poses: [
      { h: [52, 62], t: 8, fa: [60, 90], fb: [62, 90], ra: [4, 21] },
      { h: [54, 57], t: 8, fa: [63.8, 85.9], fb: [65.8, 85.9], pa: 68, pb: 68, ra: [4, 21], d: 0.7, hold: 0.6 },
    ],
  },
  orteils: {
    nom: "Élévation des orteils", conseil: "Le dos au mur, les talons un peu devant : relève la pointe des pieds.",
    decor: [{ mur: 50 }],
    poses: [
      { h: [55, 53], t: -3, fa: [64, 90], fb: [66, 90], ra: [2, 23] },
      { h: [55, 53], t: -3, fa: [64, 90], fb: [66, 90], pa: -32, pb: -32, ra: [2, 23], d: 0.5, hold: 0.4 },
    ],
  },
  dips: {
    nom: "Dips sur une chaise", conseil: "Les mains au bord de la chaise, descends en pliant les coudes vers l'arrière.",
    decor: [{ banc: [18, 70, 28, 22] }],
    poses: [
      { h: [48, 68], t: 2, ha: [44, 70], hb: [42, 70], fa: [80, 89], fb: [82, 89], pa: -45, pb: -45 },
      { h: [49, 81], t: 2, ha: [44, 70], hb: [42, 70], fa: [80, 89], fb: [82, 89], pa: -45, pb: -45, d: 0.9 },
    ],
  },
  triceps_elastique: {
    nom: "Extension des triceps à l'élastique", conseil: "Les coudes collés au corps, tends les bras vers le bas.",
    decor: [{ ancre: [74, -4] }], objets: [{ elastique: "ha", de: [74, -4] }],
    poses: [
      { ...DEBOUT, ra: [8, 9], rb: [8, 9] },
      { ...DEBOUT, ra: [5, 25], rb: [5, 25], d: 0.7, hold: 0.3 },
    ],
  },
  triceps_nuque: {
    nom: "Extension des triceps au-dessus de la tête", conseil: "Les coudes pointent vers le haut et ne bougent pas : seuls les avant-bras montent.",
    objets: [{ haltere: "ha" }],
    poses: [
      { ...DEBOUT, ra: [-4, -4], rb: [-4, -4] },
      { ...DEBOUT, ra: [2, -26], rb: [2, -26], d: 0.8, hold: 0.2 },
    ],
  },
  planche: {
    nom: "Planche", conseil: "Sur les avant-bras, le corps aligné des épaules aux talons : ni fesses en l'air, ni dos creux.",
    poses: [{ ...line([73, 76], [11, 86]), fa: [11, 86], fb: [12, 86], pa: 80, pb: 80, ha: [86, 90], hb: [87, 90], hold: 3 }],
  },
  planche_laterale: {
    nom: "Planche latérale", conseil: "Sur un avant-bras, le coude sous l'épaule, le corps aligné : le bassin ne tombe pas.",
    poses: [{ ...line([79, 71], [18, 87]), fa: [18, 87], fb: [19, 85], pa: 20, pb: 20, ha: [84, 90], rb: [1, -25], hold: 3 }],
  },
  dead_bug: {
    nom: "Dead bug", conseil: "Le bas du dos collé au sol, tends un bras et la jambe opposée, sans cambrer.",
    poses: [
      { ...ALLONGE, ha: [38, 60], hb: [40, 60], fa: [81, 67], fb: [83, 67] },
      { ...ALLONGE, ha: [38, 60], hb: [14, 80], fa: [99, 82], fb: [83, 67], d: 0.9, hold: 0.3 },
      { ...ALLONGE, ha: [13, 81], hb: [40, 60], fa: [81, 67], fb: [100, 83], d: 0.9, hold: 0.3 },
    ],
    seq: [0, 1, 0, 2],
  },
  releve_jambes: {
    nom: "Relevés de jambes", conseil: "Le bas du dos collé au sol, monte les jambes tendues puis redescends lentement.",
    poses: [
      { ...ALLONGE, ha: [64, 88.5], hb: [65, 88.5], ea: -1, eb: -1, fa: [100, 84], fb: [101, 84], pa: -70, pb: -70 },
      { ...ALLONGE, ha: [64, 88.5], hb: [65, 88.5], ea: -1, eb: -1, fa: [64, 48], fb: [65, 48], pa: -170, pb: -170, d: 1, hold: 0.2 },
    ],
  },
  mountain_climber: {
    nom: "Mountain climbers", conseil: "En position de pompe, ramène les genoux vers la poitrine à tour de rôle, le dos stable.",
    poses: [
      { ...line([76, 64], [18, 86]), ha: [76, 90], hb: [77, 90], fa: [60, 84], fb: [18, 86], pa: 50, pb: 72, d: 0.3, hold: 0.05 },
      { ...line([76, 64], [18, 86]), ha: [76, 90], hb: [77, 90], fa: [18, 86], fb: [61, 84], pa: 72, pb: 50, d: 0.3, hold: 0.05 },
    ],
  },
  pompes: {
    nom: "Pompes", conseil: "Le corps gainé d'un bloc, descends la poitrine près du sol, les coudes vers l'arrière.",
    poses: [
      { ...line([76, 64], [17, 86]), ha: [76, 90], hb: [77, 90], fa: [17, 86], fb: [18, 86], pa: 72, pb: 72 },
      { ...line([80, 80], [17, 86]), ha: [76, 90], hb: [77, 90], fa: [17, 86], fb: [18, 86], pa: 72, pb: 72, d: 0.9 },
    ],
  },
  pompes_genoux: {
    nom: "Pompes sur les genoux", conseil: "Sur les genoux, le corps aligné des épaules aux genoux.",
    poses: [
      { ...line([76, 64], [39.8, 89], 24), ha: [76, 90], hb: [77, 90], fa: [22, 82], fb: [23, 82], pa: 195, pb: 195, ka: 1, kb: 1 },
      { ...line([82, 79], [39.8, 89], 24), ha: [76, 90], hb: [77, 90], fa: [22, 82], fb: [23, 82], pa: 195, pb: 195, ka: 1, kb: 1, d: 0.9 },
    ],
  },
  developpe_militaire: {
    nom: "Développé militaire", conseil: "Le ventre serré, pousse la charge au-dessus de la tête sans cambrer.",
    poses: [
      { ...DEBOUT, ra: [4, -1], rb: [4, -1] },
      { ...DEBOUT, ra: [1, -26], rb: [1, -26], d: 0.8, hold: 0.2 },
    ],
  },
  curl: {
    nom: "Curl biceps", conseil: "Les coudes collés au corps, monte la charge en pliant seulement les coudes.",
    poses: [
      { ...DEBOUT, ra: [2, 25], rb: [2, 25] },
      { ...DEBOUT, ra: [10, 4], rb: [10, 4], d: 0.8, hold: 0.2 },
    ],
  },
  curl_alterne: {
    nom: "Curl biceps alterné", conseil: "Un bras après l'autre, les coudes collés au corps, sans balancer le buste.",
    poses: [
      { ...DEBOUT, ra: [2, 25], rb: [2, 25] },
      { ...DEBOUT, ra: [10, 4], rb: [2, 25], d: 0.7, hold: 0.15 },
      { ...DEBOUT, ra: [2, 25], rb: [10, 4], d: 0.7, hold: 0.15 },
    ],
    seq: [0, 1, 0, 2],
  },
  crunch: {
    nom: "Crunch", conseil: "Les pieds au sol, enroule le haut du dos sans tirer sur la nuque.",
    poses: [
      { h: [62, 86], t: -90, fa: [77, 90], fb: [79, 90], ma: [8, -3], mb: [8, -3], ea: 1, eb: 1 },
      { h: [62, 86], t: -62, n: 12, fa: [77, 90], fb: [79, 90], ma: [8, -3], mb: [8, -3], ea: 1, eb: 1, d: 0.7, hold: 0.3 },
    ],
  },
  releve_buste: {
    nom: "Relevé de buste", conseil: "Les pieds au sol, monte le buste en enroulant le dos, redescends lentement.",
    poses: [
      { h: [62, 86], t: -90, fa: [78, 90], fb: [80, 90], ma: [-4, 6], mb: [-4, 6] },
      { h: [62, 86], t: -14, fa: [78, 90], fb: [80, 90], ma: [-4, 6], mb: [-4, 6], d: 1 },
    ],
  },
  step_up: {
    nom: "Step-up", libres: true, conseil: "Pousse dans le pied posé sur la marche pour monter, sans t'aider de l'autre jambe.",
    decor: [{ box: [62, 76, 30, 16] }],
    poses: [
      { h: [50, 52], t: 4, fa: [70, 74], fb: [50, 90], ra: [3, 23] },
      { h: [62, 41], t: 4, fa: [70, 74], fb: [60, 70], pb: 30, ra: [3, 23], d: 0.6, hold: 0 },
      { h: [70, 36], t: 0, fa: [70, 74], fb: [72, 74], ra: [3, 23], d: 0.4 },
    ],
    seq: [0, 1, 2, 1],
  },
  burpee: {
    nom: "Burpee", conseil: "Mains au sol, pieds en arrière en planche, reviens et saute bras en l'air.",
    poses: [
      { ...DEBOUT, d: 0.4 },
      { h: [52, 76], t: 68, fa: [60, 90], fb: [62, 90], ha: [76, 90], hb: [77, 90], d: 0.4 },
      { ...line([76, 64], [18, 86]), ha: [76, 90], hb: [77, 90], fa: [18, 86], fb: [19, 86], pa: 72, pb: 72, d: 0.35, hold: 0.15 },
      { h: [60, 41.5], t: 0, fa: [61, 80], fb: [63, 80], pa: 70, pb: 70, ra: [4, -24.5], rb: [4, -24.5], d: 0.4, hold: 0.05 },
      // les pieds sautent en arrière (et reviennent) : ils ne traînent pas au sol
      { h: [53, 71], t: 74, ha: [76, 90], hb: [77, 90], fa: [36, 80], fb: [37, 80], pa: 40, pb: 40, d: 0.18, hold: 0 },
    ],
    seq: [0, 1, 4, 2, 4, 1, 3],
  },
  jumping_jacks: {
    nom: "Jumping jacks", vue: "face", conseil: "Saute en écartant bras et jambes, puis reviens pieds joints, en souplesse.",
    poses: [
      { h: [60, 52], t: 0, fa: [56, 90], ra: [-2.5, 26.5], d: 0.35 },
      { h: [60, 51], t: 0, fa: [47, 90], ra: [-15, -21], d: 0.35 },
    ],
  },
  elevation_laterale: {
    nom: "Élévation latérale", vue: "face", conseil: "Monte les bras sur les côtés jusqu'à l'horizontale, les coudes un peu fléchis.",
    poses: [
      { h: [60, 52], t: 0, fa: [55, 90], ra: [-2.5, 26.5] },
      { h: [60, 52], t: 0, fa: [55, 90], ra: [-26, 2], d: 0.8, hold: 0.3 },
    ],
  },
  developpe_couche: {
    nom: "Développé couché", conseil: "Les pieds au sol, descends la charge vers la poitrine puis pousse vers le plafond.",
    decor: [{ banc: [24, 70, 50, 22] }],
    poses: [
      { h: [58, 66], s: [34, 66], fa: [80, 90], fb: [82, 90], ra: [3, -3], rb: [3, -3] },
      { h: [58, 66], s: [34, 66], fa: [80, 90], fb: [82, 90], ra: [2, -26], rb: [2, -26], d: 0.8, hold: 0.2 },
    ],
  },
  montees_genoux: {
    nom: "Montées de genoux", conseil: "Monte les genoux à hauteur de hanche à tour de rôle, les bras suivent.",
    poses: [
      { h: [60, 51], t: -2, fa: [79, 70], fb: [60, 90], pa: 60, ra: [-10, 21], rb: [12, 14], d: 0.35 },
      { h: [60, 51], t: -2, fa: [60, 90], fb: [80, 70], pb: 60, ra: [12, 14], rb: [-10, 21], d: 0.35 },
    ],
  },
};

// Les charges : où vont les mains quand elles tiennent (libres), et ce qu'on dessine.
const PORTS = { halteres: { ra: [1.5, 26.4], rb: [1.5, 26.4] }, barre: { ra: [-3, -1], rb: [-3, -1], ea: 1, eb: 1 }, kb: { ra: [9, 6], rb: [9, 6], ea: 1, eb: 1 } };

/** L'animation d'une clé (« squat », « squat:halteres »), charge appliquée, ou null. */
export function build(id) {
  const [base, charge] = String(id || "").split(":");
  const a = ANIMS[base];
  if (!a) return null;
  let poses = a.poses;
  let objets = [...(a.objets || [])];
  if (charge) {
    if (a.libres && PORTS[charge]) {
      poses = poses.map((p) => {
        const { ha, hb, ra, rb, ma, mb, ...rest } = p;
        return { ...rest, ...PORTS[charge] };
      });
    }
    objets = [...objets, ...(a.charges?.[charge] || (charge === "halteres" ? [{ haltere: "ha" }, { haltere: "hb" }]
      : charge === "kb" ? [{ kb: "ha" }] : charge === "barre" ? [{ disque: a.libres ? "nuque" : "mains" }] : []))];
  }
  const seq = a.seq || poses.map((_, i) => i);
  return { ...a, id, poses, objets, seq, vue: a.vue || "cote", sol: a.sol !== false };
}

const lerp = (a, b, k) => a + (b - a) * k;
const lerp2 = (a, b, k) => [lerp(a[0], b[0], k), lerp(a[1], b[1], k)];
const ease = (k) => 0.5 - Math.cos(Math.PI * k) / 2;

/** Deux segments (cuisse et tibia, bras et avant-bras) vers une cible : l'articulation du milieu et l'extrémité. */
export function reach(root, target, a, b, sign) {
  const dx = target[0] - root[0], dy = target[1] - root[1];
  const d = Math.hypot(dx, dy) || 0.001;
  const dd = Math.min(Math.max(d, Math.abs(a - b) + 0.01), a + b - 0.01);
  const alpha = Math.acos(Math.min(1, Math.max(-1, (a * a + dd * dd - b * b) / (2 * a * dd))));
  const ang = Math.atan2(dy, dx) + sign * alpha;
  const joint = [root[0] + a * Math.cos(ang), root[1] + a * Math.sin(ang)];
  const ex = target[0] - joint[0], ey = target[1] - joint[1], n = Math.hypot(ex, ey) || 1;
  return { joint, end: [joint[0] + ex / n * b, joint[1] + ey / n * b], over: d - (a + b) };
}

function torsoAngle(p) {
  if (p.t != null) return p.t;
  const dx = p.s[0] - p.h[0], dy = p.s[1] - p.h[1];
  return Math.atan2(dx, -dy) / DEG;
}

// Une main ou un pied : la façon dont la pose le donne (fixe, par rapport à l'épaule, dans le repère du buste).
function spec(p, side, face) {
  const other = side === "a" ? "b" : "a";
  for (const [key, mode] of [["h", "abs"], ["r", "rel"], ["m", "buste"]]) {
    if (p[key + side]) return { mode, v: p[key + side], mirror: false };
  }
  // la main lointaine sans consigne : la même que la proche (de profil), en miroir (de face)
  for (const [key, mode] of [["h", "abs"], ["r", "rel"], ["m", "buste"]]) {
    if (p[key + other]) return { mode, v: p[key + other], mirror: face };
  }
  return { mode: "buste", v: [-BAS, 2], mirror: face };
}

/** Les points d'une pose (après interpolation) : ce que l'on dessine. */
function resolve(p, face) {
  const t = p.t * DEG;
  const dir = [Math.sin(t), -Math.cos(t)], front = [Math.cos(t), Math.sin(t)];
  const tl = (p.tl ?? 1) * L.tronc;
  const h = p.h;
  const s = [h[0] + dir[0] * tl, h[1] + dir[1] * tl];
  const nt = t + (p.n || 0) * DEG;
  const hd = [Math.sin(nt), -Math.cos(nt)];
  const neck = face && p.tete ? s : [s[0] + hd[0] * L.cou, s[1] + hd[1] * L.cou];
  const head = face && p.tete ? [s[0] + p.tete[0], s[1] + p.tete[1]] : [s[0] + hd[0] * (L.cou + L.tete), s[1] + hd[1] * (L.cou + L.tete)];
  const rot = (v) => [v[0] * Math.cos(t) - v[1] * Math.sin(t), v[0] * Math.sin(t) + v[1] * Math.cos(t)];
  const sh = face ? { a: [s[0] + rot([-8, 0])[0], s[1] + rot([-8, 0])[1]], b: [s[0] + rot([8, 0])[0], s[1] + rot([8, 0])[1]] } : { a: s, b: s };
  const hp = face ? { a: [h[0] - 5, h[1]], b: [h[0] + 5, h[1]] } : { a: h, b: h };
  const out = { h, s, neck, head, sh, hp, limbs: {}, over: 0 };
  for (const side of ["a", "b"]) {
    const mirror = (v) => [2 * h[0] - v[0], v[1]];
    // la main
    const hand = p["_hand" + side];
    let target;
    if (hand.mode === "abs") target = hand.mirror ? mirror(hand.v) : hand.v;
    else if (hand.mode === "rel") target = [sh[side][0] + (hand.mirror ? -hand.v[0] : hand.v[0]), sh[side][1] + hand.v[1]];
    else {
      const v = [dir[0] * hand.v[0] + front[0] * hand.v[1], dir[1] * hand.v[0] + front[1] * hand.v[1]];
      target = [sh[side][0] + (hand.mirror ? -v[0] : v[0]), sh[side][1] + v[1]];
    }
    const eSign = p["e" + side] ?? (face && side === "b" ? -1 : 1);
    const arm = reach(sh[side], target, L.bras, L.avbras, eSign);
    // le pied
    const foot = p["_foot" + side];
    const ankleT = foot.mirror ? mirror(foot.v) : foot.v;
    const kSign = p["k" + side] ?? (face ? (side === "a" ? 1 : -1) : -1);
    const leg = reach(hp[side], ankleT, L.cuisse, L.tibia, kSign);
    let pa = p["p" + side] ?? (face ? 160 : 17);
    if (face && side === "b") pa = 180 - pa;
    const toe = [leg.end[0] + Math.cos(pa * DEG) * L.pied, leg.end[1] + Math.sin(pa * DEG) * L.pied];
    out.limbs[side] = { elbow: arm.joint, hand: arm.end, knee: leg.joint, ankle: leg.end, toe };
    out.over = Math.max(out.over, arm.over, leg.over);
  }
  return out;
}

// Une pose prête à interpoler : l'angle du buste, et chaque main et pied avec sa façon d'être donné.
function prepare(p, face) {
  const q = { ...p, t: torsoAngle(p) };
  q._handa = spec(p, "a", face);
  q._handb = spec(p, "b", face);
  const foot = (side) => {
    const other = side === "a" ? "b" : "a";
    if (p["f" + side]) return { v: p["f" + side], mirror: false };
    return { v: p["f" + other] || [60, 90], mirror: face };
  };
  q._foota = foot("a");
  q._footb = foot("b");
  if (p.pb == null && p.pa != null && !p.fb) q.pb = p.pa;
  return q;
}

function mix(A, B, k, face) {
  const out = { ...B };
  out.h = lerp2(A.h, B.h, k);
  out.t = lerp(A.t, B.t, k);
  for (const key of ["n", "tl", "pa", "pb"]) {
    const a = A[key] ?? (key === "tl" ? 1 : key === "n" ? 0 : (face ? 160 : 17));
    const b = B[key] ?? (key === "tl" ? 1 : key === "n" ? 0 : (face ? 160 : 17));
    out[key] = lerp(a, b, k);
  }
  if (A.tete && B.tete) out.tete = lerp2(A.tete, B.tete, k);
  for (const side of ["a", "b"]) {
    const ha = A["_hand" + side], hb = B["_hand" + side];
    out["_hand" + side] = ha.mode === hb.mode && ha.mirror === hb.mirror
      ? { mode: ha.mode, v: lerp2(ha.v, hb.v, k), mirror: ha.mirror }
      : { mode: "abs", v: lerp2(absHand(A, side, face), absHand(B, side, face), k), mirror: false };
    const fa = A["_foot" + side], fb = B["_foot" + side];
    const va = fa.mirror ? [2 * A.h[0] - fa.v[0], fa.v[1]] : fa.v;
    const vb = fb.mirror ? [2 * B.h[0] - fb.v[0], fb.v[1]] : fb.v;
    out["_foot" + side] = { v: lerp2(va, vb, k), mirror: false };
    // le sens des coudes et des genoux : celui de la pose d'arrivée (les deux sont écrits pareils quand ça compte)
    out["e" + side] = (k < 0.5 ? A : B)["e" + side];
    out["k" + side] = (k < 0.5 ? A : B)["k" + side];
  }
  return out;
}
function absHand(P, side, face) {
  return resolve(P, face).limbs[side].hand;
}

/** La pose de l'animation au temps donné (secondes), et si c'est un moment tenu (avec sa progression). */
export function timeline(anim) {
  const face = anim.vue === "face";
  const poses = anim.poses.map((p) => prepare(p, face));
  const steps = [];
  let total = 0;
  const seq = anim.seq.length > 1 ? anim.seq : [anim.seq[0]];
  seq.forEach((index, i) => {
    const from = seq[(i - 1 + seq.length) % seq.length];
    const d = seq.length > 1 ? (anim.poses[index].d ?? anim.d ?? 0.8) : 0;
    const hold = anim.poses[index].hold ?? anim.pause ?? 0.25;
    steps.push({ from, to: index, start: total, d, hold });
    total += d + hold;
  });
  return {
    total, poses, face,
    at(time) {
      const t = ((time % total) + total) % total;
      const step = steps.find((s) => t < s.start + s.d + s.hold) || steps[steps.length - 1];
      const local = t - step.start;
      if (local < step.d) {
        return { pose: resolve(mix(poses[step.from], poses[step.to], ease(local / step.d), face), face), tenir: null };
      }
      const held = local - step.d;
      return { pose: resolve(poses[step.to], face), tenir: step.hold >= 1 ? held / step.hold : null };
    },
    keyPose(i) { return resolve(poses[i], face); },
  };
}

// ------------------------------------------------------------------------------------------------ dessin (SVG)
const NS = "http://www.w3.org/2000/svg";
// Les muscles travaillés et le segment qui les porte sur la silhouette.
const SEGMENTS = {
  quadriceps: ["cuisse"], ischios: ["cuisse"], adducteurs: ["cuisse"], abducteurs: ["cuisse", "bassin"],
  fessiers: ["bassin"], mollets: ["tibia"], abdos: ["tronc"], obliques: ["tronc"], lombaires: ["tronc"],
  dorsaux: ["tronc"], pectoraux: ["tronc"], trapezes: ["tronc"], epaules: ["epaule"], biceps: ["bras"],
  triceps: ["bras"], avant_bras: ["avbras"],
};

function node(tag, attrs, parent) {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  parent?.append(el);
  return el;
}
const setLine = (el, a, b) => { el.setAttribute("x1", a[0].toFixed(1)); el.setAttribute("y1", a[1].toFixed(1)); el.setAttribute("x2", b[0].toFixed(1)); el.setAttribute("y2", b[1].toFixed(1)); };
const setAt = (el, p) => { el.setAttribute("cx", p[0].toFixed(1)); el.setAttribute("cy", p[1].toFixed(1)); };

function drawDecor(svg, anim) {
  const g = node("g", { class: "an-decor" }, svg);
  if (anim.sol) node("line", { x1: 2, y1: SOL, x2: 118, y2: SOL, class: "an-sol" }, g);
  for (const d of anim.decor || []) {
    if (d.banc || d.box) {
      const [x, y, w, hh] = d.banc || d.box;
      node("rect", { x, y, width: w, height: hh, rx: 2, class: d.box ? "an-box" : "an-banc" }, g);
    } else if (d.mur != null) node("line", { x1: d.mur, y1: -8, x2: d.mur, y2: SOL, class: "an-mur" }, g);
    else if (d.barre) {
      node("line", { x1: d.barre[0] - 16, y1: d.barre[1], x2: d.barre[0] + 16, y2: d.barre[1], class: "an-barre" }, g);
    } else if (d.ancre) node("rect", { x: d.ancre[0] - 3, y: d.ancre[1] - 3, width: 6, height: 6, rx: 1.5, class: "an-ancre" }, g);
    else if (d.cale) {
      const [x, y, w, hh] = d.cale;
      node("rect", { x, y, width: w, height: hh, rx: 2, class: "an-banc" }, g);
    }
  }
}

// Une silhouette (et ses objets) : les éléments, créés une fois, puis déplacés à chaque image.
function figure(svg, anim, muscles, cls = "") {
  const hl = new Set(muscles.flatMap((m) => SEGMENTS[m] || []));
  const g = node("g", { class: `an-fig ${cls}`.trim() }, svg);
  const seg = (name, extra = "") => node("line", { class: `an-${name}${hl.has(name) ? " an-hl" : ""}${extra}` }, g);
  const face = anim.vue === "face";
  const far = face ? "" : " an-far";
  const parts = { b: { bras: seg("bras", far), avbras: seg("avbras", far), cuisse: seg("cuisse", far), tibia: seg("tibia", far), pied: seg("pied", far) } };
  parts.tronc = seg("tronc");
  if (face) { parts.epaules = seg("tronc"); parts.hanches = seg("tronc"); }
  parts.cou = seg("cou");
  parts.tete = node("circle", { r: L.tete, class: "an-tete" }, g);
  parts.bassin = hl.has("bassin") ? node("circle", { r: 3.6, class: "an-blob" }, g) : null;
  parts.epaule = hl.has("epaule") ? node("circle", { r: 3.4, class: "an-blob" }, g) : null;
  parts.a = { cuisse: seg("cuisse"), tibia: seg("tibia"), pied: seg("pied"), bras: seg("bras"), avbras: seg("avbras") };
  const objets = (anim.objets || []).map((o) => {
    if (o.haltere) return { o, el: node("circle", { r: 3.3, class: "an-poids" }, g) };
    if (o.kb) return { o, el: node("circle", { r: 4.6, class: "an-poids" }, g), anse: node("line", { class: "an-anse" }, g) };
    if (o.disque) return { o, el: node("circle", { r: o.disque === "nuque" ? 6.5 : 8, class: "an-disque" }, g), axe: node("circle", { r: 1.6, class: "an-poids" }, g) };
    if (o.elastique) return { o, el: node("line", { class: "an-elastique" }, svg) };
    return null;
  }).filter(Boolean);
  // l'élastique passe derrière la silhouette
  objets.filter((x) => x.o.elastique).forEach((x) => svg.insertBefore(x.el, g));
  return {
    g,
    draw(p) {
      for (const side of ["a", "b"]) {
        const l = p.limbs[side], part = parts[side];
        setLine(part.bras, p.sh[side], l.elbow);
        setLine(part.avbras, l.elbow, l.hand);
        setLine(part.cuisse, p.hp[side], l.knee);
        setLine(part.tibia, l.knee, l.ankle);
        setLine(part.pied, l.ankle, l.toe);
      }
      setLine(parts.tronc, p.h, p.s);
      if (face) { setLine(parts.epaules, p.sh.a, p.sh.b); setLine(parts.hanches, p.hp.a, p.hp.b); }
      setLine(parts.cou, p.s, p.neck);
      setAt(parts.tete, p.head);
      if (parts.bassin) setAt(parts.bassin, p.h);
      if (parts.epaule) setAt(parts.epaule, p.s);
      // la barre sur les épaules : derrière la nuque (vue de profil, on ne voit que le disque)
      const nuque = () => { const dx = p.s[0] - p.h[0], dy = p.s[1] - p.h[1], n = Math.hypot(dx, dy) || 1; return [p.s[0] + dy / n * 3.5 - dx / n * 0.5, p.s[1] - dx / n * 3.5 - dy / n * 0.5]; };
      const where = (key) => key === "mains" ? lerp2(p.limbs.a.hand, p.limbs.b.hand, 0.5) : key === "h" ? p.h : key === "s" ? p.s : key === "nuque" ? nuque() : p.limbs[key === "hb" ? "b" : "a"].hand;
      for (const x of objets) {
        if (x.o.haltere) setAt(x.el, where(x.o.haltere));
        else if (x.o.kb) { const at = where(x.o.kb); setAt(x.el, [at[0], at[1] + 5]); setLine(x.anse, at, [at[0], at[1] + 2]); }
        else if (x.o.disque) { const at = where(x.o.disque); setAt(x.el, at); setAt(x.axe, at); }
        else if (x.o.elastique) setLine(x.el, x.o.de, where(x.o.elastique));
      }
    },
  };
}

const reduced = () => typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Une pose fixe d'un exercice (l'aperçu des captures, et les tests). */
export function still(host, id, { pose = 0, muscles = [], ghost = null } = {}) {
  const anim = build(id);
  if (!anim) return;
  const svg = node("svg", { viewBox: VIEW.join(" "), class: "an-svg" });
  host.replaceChildren(svg);
  drawDecor(svg, anim);
  const line_ = timeline(anim);
  if (ghost != null) figure(svg, anim, muscles, "an-ghost").draw(line_.keyPose(ghost));
  figure(svg, anim, muscles).draw(line_.keyPose(pose));
}

/**
 * L'animation d'un exercice dans un élément : elle tourne tant qu'on ne l'arrête pas (stop). Mouvements réduits
 * (réglage du système) : la pose de départ en filigrane sous la pose d'effort, sans mouvement.
 */
export function play(host, id, { muscles = [] } = {}) {
  const anim = build(id);
  if (!anim) return () => {};
  const svg = node("svg", { viewBox: VIEW.join(" "), class: "an-svg", role: "img", "aria-label": `Le mouvement : ${anim.nom}` });
  host.replaceChildren(svg);
  drawDecor(svg, anim);
  const line_ = timeline(anim);
  const bar = node("g", { class: "an-tenir", visibility: "hidden" }, svg);
  node("rect", { x: 34, y: 96, width: 52, height: 3, rx: 1.5, class: "an-tenir-fond" }, bar);
  const fill = node("rect", { x: 34, y: 96, width: 0, height: 3, rx: 1.5, class: "an-tenir-plein" }, bar);
  node("text", { x: 31, y: 99, "text-anchor": "end", class: "an-tenir-mot" }, bar).textContent = "Tenir";
  if (reduced()) {
    if (anim.seq.length > 1) figure(svg, anim, muscles, "an-ghost").draw(line_.keyPose(anim.seq[0]));
    figure(svg, anim, muscles).draw(line_.keyPose(Math.max(...anim.seq)));
    return () => {};
  }
  const fig = figure(svg, anim, muscles);
  let raf = 0;
  const t0 = performance.now();
  const frame = (now) => {
    const { pose, tenir } = line_.at((now - t0) / 1000);
    fig.draw(pose);
    bar.setAttribute("visibility", tenir == null ? "hidden" : "visible");
    if (tenir != null) fill.setAttribute("width", (52 * tenir).toFixed(1));
    raf = requestAnimationFrame(frame);
  };
  frame(t0);
  return () => cancelAnimationFrame(raf);
}

// ------------------------------------------------------------------------------------------------ la bulle
/** Les attributs d'un élément qui ouvre la bulle d'un exercice du catalogue (vide s'il n'a pas d'animation). */
export function animAttrs(entry) {
  if (!entry?.anim || !build(entry.anim)) return "";
  const main = Object.entries(entry.muscles || {}).filter(([, w]) => w >= 1).map(([m]) => m).join(",");
  return `data-anim="${escape(entry.anim)}" data-anim-nom="${escape(entry.nom)}" data-anim-muscles="${escape(main)}"${entry.consigne ? ` data-anim-conseil="${escape(entry.consigne)}"` : ""}`;
}
/** Le petit bouton ▷ d'un exercice (un span dans un autre bouton, un vrai bouton ailleurs). */
export function animButton(entry, { inside = false } = {}) {
  const attrs = animAttrs(entry);
  if (!attrs) return "";
  const label = `Voir le mouvement : ${escape(entry.nom)}`;
  return inside ? `<span class="anim-btn" ${attrs} title="${label}">${icon("play")}</span>`
    : `<button type="button" class="anim-btn" ${attrs} title="${label}" aria-label="${label}">${icon("play")}</button>`;
}

const tip = { el: null, stop: () => {}, from: null, pinned: false, timer: 0 };
function hide() {
  clearTimeout(tip.timer);
  tip.stop();
  tip.stop = () => {};
  tip.el?.remove();
  tip.from = null;
  tip.pinned = false;
}
function show(from) {
  if (tip.from === from) return;
  hide();
  const id = from.dataset.anim;
  const anim = build(id);
  if (!anim) return;
  tip.el = document.createElement("div");
  tip.el.className = "anim-tip";
  tip.el.setAttribute("role", "tooltip");
  const conseil = from.dataset.animConseil || anim.conseil;
  tip.el.innerHTML = `<div class="anim-stage"></div><b>${escape(from.dataset.animNom || anim.nom)}</b>${conseil ? `<p>${escape(conseil)}</p>` : ""}`;
  // dans une fenêtre (dialog), la bulle doit y être pour passer au-dessus
  (from.closest("dialog") || document.body).append(tip.el);
  tip.stop = play(tip.el.querySelector(".anim-stage"), id, { muscles: (from.dataset.animMuscles || "").split(",").filter(Boolean) });
  tip.from = from;
  place(from);
}
function place(from) {
  const r = from.getBoundingClientRect();
  const w = tip.el.offsetWidth, h = tip.el.offsetHeight, gap = 10;
  const vw = innerWidth, vh = innerHeight;
  let x = r.right + gap;
  if (x + w > vw - 8) x = r.left - gap - w;
  if (x < 8) x = Math.min(Math.max(8, r.left + r.width / 2 - w / 2), vw - w - 8);
  let y = r.top + r.height / 2 - h / 2;
  if (x === r.right + gap || x === r.left - gap - w) y = Math.min(Math.max(8, y), vh - h - 8);
  else y = r.bottom + gap + h > vh - 8 ? r.top - gap - h : r.bottom + gap;
  tip.el.style.left = `${Math.round(x)}px`;
  tip.el.style.top = `${Math.round(Math.max(8, y))}px`;
}

let installed = false;
/** Une seule fois : les bulles de tous les éléments [data-anim] de la page (survol, clavier, toucher). */
export function installAnimTips() {
  if (installed || typeof document === "undefined") return;
  installed = true;
  const target = (e) => e.target instanceof Element ? e.target.closest("[data-anim]") : null;
  document.addEventListener("pointerover", (e) => {
    const from = target(e);
    if (!from || e.pointerType === "touch" || tip.pinned) return;
    clearTimeout(tip.timer);
    tip.timer = setTimeout(() => show(from), 120);
  });
  document.addEventListener("pointerout", (e) => {
    const from = target(e);
    if (!from || from.contains(e.relatedTarget)) return;
    clearTimeout(tip.timer);
    if (!tip.pinned) hide();
  });
  // un clic (ou un toucher) épingle la bulle ; il ne compte pas pour l'élément qui contient le bouton (ajouter…)
  document.addEventListener("click", (e) => {
    const from = target(e);
    if (from) {
      e.preventDefault();
      e.stopPropagation();
      if (tip.from === from && tip.pinned) { hide(); return; }
      show(from);
      tip.pinned = true;
      return;
    }
    if (tip.pinned && !tip.el?.contains(e.target)) hide();
  }, true);
  document.addEventListener("focusin", (e) => { const from = target(e); if (from && from.matches(":focus-visible")) show(from); });
  document.addEventListener("focusout", (e) => { if (target(e) && !tip.pinned) hide(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && tip.el) hide(); });
  addEventListener("scroll", () => { if (tip.from && !tip.pinned) hide(); else if (tip.from) place(tip.from); }, true);
}
