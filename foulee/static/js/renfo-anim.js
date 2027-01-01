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
// En planche latérale, face à nous : la tête à droite, une épaule au-dessus de l'autre (b : le bras d'appui, le coude
// au sol sous l'épaule et l'avant-bras vers nous ; a : le bras du dessus, tendu vers le plafond), les pieds empilés.
const LATERALE = { fa: [18.5, 84], fb: [19.5, 88.3], pa: 180, pb: 180, hb: [88, 91], vb: 0.5, eb: 1, ra: [1.5, -26.2], ea: 1 };
const BAS = 23;  // les bras le long du corps, dans l'axe du buste (repère du buste)

/*
 * Une animation : vue « cote » (de profil, tournée vers la droite) ou « face » ; des poses, jouées dans l'ordre de seq
 * (puis retour à la première). Une pose :
 *   h  la hanche [x, y] ; t l'inclinaison du buste en degrés (0 debout, 90 couché la tête à droite, -90 la tête à
 *      gauche) ou s, un point vers lequel pointe le buste (les épaules) ; n la tête penchée ;
 *   ha / hb  la main proche / lointaine, à une place fixe ; ra / rb  par rapport à l'épaule ; ma / mb  dans le repère
 *      du buste [le long du buste vers la tête, devant la poitrine] ; fa / fb  les chevilles ; pa / pb  l'angle du
 *      pied (0 à plat vers l'avant, 70 sur la pointe, -50 la pointe levée) ;
 *   ua / ub, va / vb  le bras et l'avant-bras vus en raccourci (1 par défaut ; 0.5 : il vient vers nous, comme l'appui
 *      d'une planche latérale, ou les coudes ouverts sur les côtés vus de profil) ; ca / cb  la cuisse, pareil ;
 *   ka / kb, ea / eb  le sens des genoux et des coudes (-1 genou vers l'avant, +1 coude vers l'arrière, par défaut) ; de
 *      profil, le genou ne change jamais de sens : un humain ne le plie que d'un côté (tests/test_renfo_anim.py) ;
 *   d  la durée pour l'atteindre (s), hold  le temps tenu (s : la barre « Tenir » se remplit).
 * repos : « b », la jambe lointaine ne travaille pas (ses muscles restent sans couleur).
 * libres : les mains ne tiennent rien (une charge les place : haltères le long du corps, barre sur les épaules…).
 */
export const ANIMS = {
  squat: {
    nom: "Squat", libres: true, conseil: "Le dos droit, les genoux dans l'axe des pieds, descends les fesses vers l'arrière.",
    poses: [{ ...DEBOUT, h: [58, 52], t: 4, ra: [3, 26.2] }, { h: [44, 71], t: 40, fa: [60, 90], fb: [62, 90], ra: [26.7, 0], d: 1 }],
  },
  squat_saute: {
    nom: "Squat sauté", libres: true, conseil: "Descends en squat, saute bras en haut, et amortis la réception genoux souples.",
    poses: [{ h: [44, 71], t: 40, fa: [60, 90], fb: [62, 90], ra: [-6, 23], d: 0.6 }, { h: [60, 41.5], t: 2, fa: [61, 80], fb: [63, 80], pa: 70, pb: 70, ra: [4, -24.5], d: 0.35, hold: 0.05 }],
  },
  chaise: {
    nom: "Chaise contre le mur", conseil: "Le dos plaqué au mur, les cuisses à l'horizontale, les genoux au-dessus des chevilles.",
    decor: [{ mur: 36 }],
    poses: [{ h: [41, 71], t: 0, fa: [61, 90], fb: [63, 90], ha: [56, 68], hb: [58, 68], hold: 3 }],
  },
  chaise_poids: {
    nom: "Chaise contre le mur avec poids", conseil: "Le dos plaqué au mur, les cuisses à l'horizontale, les haltères aux épaules et les coudes serrés.",
    decor: [{ mur: 36 }], objets: [{ haltere: "ha" }, { haltere: "hb" }],
    poses: [{ h: [41, 71], t: 0, fa: [61, 90], fb: [63, 90], ra: [8.5, 1], rb: [10.5, 0], hold: 3 }],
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
    nom: "Fente latérale", libres: true, vue: "face", conseil: "Un grand pas de côté, les fesses en arrière sur la jambe pliée, l'autre jambe tendue.",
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
      { h: [52, 55], t: 80, fa: [60, 90], fb: [15, 50], pb: 100, ra: [0, 25], d: 1.2 },
    ],
  },
  pont: {
    nom: "Pont fessier", conseil: "Pousse dans les talons, monte le bassin et serre les fessiers en haut.", charges: { barre: [{ disque: "h", dy: -2 }], elastique: [{ bande: "ka" }] },
    poses: [
      { ...ALLONGE, fa: [76, 90], fb: [78, 90], ha: [65, 88.5], hb: [65.5, 88.5], ea: -1, eb: -1 },
      { h: [59, 74.5], s: [38, 86], n: 29, fa: [76, 90], fb: [78, 90], ha: [65, 88.5], hb: [65.5, 88.5], ea: -1, eb: -1, d: 0.8, hold: 0.5 },
    ],
  },
  pont_une_jambe: {
    nom: "Pont fessier sur une jambe", conseil: "Une jambe tendue dans l'axe, le bassin monte sans basculer.",
    poses: [
      { ...ALLONGE, fa: [76, 90], fb: [94, 66], ha: [65, 88.5], hb: [65.5, 88.5], ea: -1, eb: -1 },
      { h: [59, 74.5], s: [38, 86], n: 29, fa: [76, 90], fb: [89.3, 51.2], ha: [65, 88.5], hb: [65.5, 88.5], ea: -1, eb: -1, d: 0.9, hold: 0.5 },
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
    poulie: { de: [108, 50] },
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
      { h: [56, 53], t: 0, fa: [58, 90], fb: [60, 90], ra: [5, -6], rb: [5, -6], ua: 0.5, ub: 0.5, va: 0.6, vb: 0.6, ea: -1, eb: -1, d: 0.8, hold: 0.4 },
    ],
  },
  tractions: {
    charges: { elastique: [{ elastique: "fa", de: [61, 4] }] },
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
      { h: [50, 86], s: [74, 86], fa: [12, 87], fb: [13, 87], pa: 178, pb: 178, ma: [6, -3], mb: [6, -3], ua: 0.6, ub: 0.6, va: 0.6, vb: 0.6, ea: -1, eb: -1 },
      { h: [50, 86], s: [72, 76], fa: [12, 87], fb: [13, 87], pa: 178, pb: 178, ma: [6, -3], mb: [6, -3], ua: 0.6, ub: 0.6, va: 0.6, vb: 0.6, ea: -1, eb: -1, d: 0.9, hold: 0.5 },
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
    nom: "Élévation des mollets sur une jambe", repos: "b", libres: true, conseil: "Sur une jambe, monte haut sur la pointe et redescends lentement.",
    decor: [{ mur: 88 }],
    poses: [
      { ...DEBOUT, fb: [62, 76], pb: 45, ra: [4, 21], ha: [84, 40] },
      { h: [62, 46.5], t: 0, fa: [63.8, 85.9], fb: [64, 70.5], pa: 68, pb: 45, ha: [84, 35], ra: [4, 21], d: 0.7, hold: 0.6 },
    ],
  },
  mollet_statique: {
    nom: "Mollet statique sur un step", repos: "b", conseil: "Sur la pointe d'un pied, au bord du step, une main au mur : tiens sans bouger, le talon haut.",
    decor: [{ mur: 89 }, { banc: [50, 82, 32, 10] }],
    poses: [{ h: [62, 36.5], t: 0, fa: [63.8, 75.9], fb: [62, 61], pa: 68, pb: 50, ra: [5, 25], hb: [85.5, 25], hold: 3 }],
  },
  bond_sur_place: {
    nom: "Bond sur place", conseil: "Rebondis d'un pied sur l'autre, sur l'avant du pied, comme en courant sur place : léger, et les bras suivent.",
    poses: [
      { h: [60, 53], t: 3, fa: [60, 89], fb: [50, 74], pa: 35, pb: 75, ra: [-3, 15], rb: [10, 12], d: 0.18, hold: 0.02 },
      { h: [60, 42], t: 3, fa: [60, 80.5], fb: [47, 62], pa: 72, pb: 85, ra: [-5, 14], rb: [12, 9], d: 0.2, hold: 0.04 },
      { h: [60, 53], t: 3, fa: [50, 74], fb: [60, 89], pa: 75, pb: 35, ra: [10, 12], rb: [-3, 15], d: 0.18, hold: 0.02 },
      { h: [60, 42], t: 3, fa: [47, 62], fb: [60, 80.5], pa: 85, pb: 72, ra: [12, 9], rb: [-5, 14], d: 0.2, hold: 0.04 },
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
    poulie: { de: [74, -4] },
    nom: "Extension des triceps à l'élastique", conseil: "Les coudes collés au corps, tends les bras vers le bas.",
    decor: [{ ancre: [74, -4] }], objets: [{ elastique: "ha", de: [74, -4] }],
    poses: [
      { ...DEBOUT, ra: [8, 9], rb: [8, 9] },
      { ...DEBOUT, ra: [5, 25], rb: [5, 25], d: 0.7, hold: 0.3 },
    ],
  },
  triceps_nuque: {
    poulie: { de: [36, 92] },
    nom: "Extension des triceps au-dessus de la tête", conseil: "Les coudes pointent vers le haut et ne bougent pas : seuls les avant-bras montent.",
    objets: [{ haltere: "ha" }],
    poses: [
      { ...DEBOUT, ra: [-4, -4], rb: [-4, -4] },
      { ...DEBOUT, ra: [2, -26], rb: [2, -26], d: 0.8, hold: 0.2 },
    ],
  },
  planche: {
    charges: { elastique: [{ bande: "fa" }] },
    nom: "Planche", conseil: "Sur les avant-bras, le corps aligné des épaules aux talons : ni fesses en l'air, ni dos creux.",
    poses: [{ ...line([73, 76], [11, 86]), fa: [11, 86], fb: [12, 86], pa: 80, pb: 80, ha: [86, 90], hb: [87, 90], hold: 3 }],
  },
  planche_laterale: {
    charges: { elastique: [{ bande: "ka" }] },
    nom: "Planche latérale", vue: "face", conseil: "Sur un avant-bras, le coude sous l'épaule, le corps aligné : le bassin ne tombe pas.",
    poses: [{ ...line([79, 68], [19, 86]), ...LATERALE, hold: 3 }],
  },
  dead_bug: {
    charges: { elastique: [{ elastique: "ha", de: [6, 84] }, { elastique: "hb", de: [6, 84] }] },
    nom: "Dead bug", conseil: "Le bas du dos collé au sol, tends un bras et la jambe opposée, sans cambrer.",
    poses: [
      { ...ALLONGE, ha: [38, 60], hb: [40, 60], fa: [81, 67], fb: [83, 67] },
      { ...ALLONGE, ha: [38, 60], hb: [14, 80], fa: [99, 82], fb: [83, 67], d: 0.9, hold: 0.3 },
      { ...ALLONGE, ha: [13, 81], hb: [40, 60], fa: [81, 67], fb: [100, 83], d: 0.9, hold: 0.3 },
    ],
    seq: [0, 1, 0, 2],
  },
  releve_jambes: {
    charges: { medecine: [{ ballon: "fa", r: 4.6, dy: 2 }], kb: [{ kb: "fa" }] },
    nom: "Relevés de jambes", conseil: "Le bas du dos collé au sol, monte les jambes tendues puis redescends lentement.",
    poses: [
      { ...ALLONGE, ha: [65, 88.5], hb: [65.5, 88.5], ea: -1, eb: -1, fa: [100, 84], fb: [101, 84], pa: -70, pb: -70 },
      { ...ALLONGE, ha: [65, 88.5], hb: [65.5, 88.5], ea: -1, eb: -1, fa: [64, 48], fb: [65, 48], pa: -170, pb: -170, d: 1, hold: 0.2 },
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
    charges: { elastique: [{ elastique: "ha", de: "s" }, { elastique: "hb", de: "s" }] },
    nom: "Pompes", conseil: "Le corps gainé d'un bloc, descends la poitrine près du sol, les coudes vers l'arrière.",
    poses: [
      { ...line([76, 64], [17, 86]), ha: [76, 90], hb: [77, 90], fa: [17, 86], fb: [18, 86], pa: 72, pb: 72 },
      { ...line([80, 80], [17, 86]), ha: [76, 90], hb: [77, 90], fa: [17, 86], fb: [18, 86], pa: 72, pb: 72, d: 0.9 },
    ],
  },
  pompes_genoux: {
    nom: "Pompes sur les genoux", conseil: "Sur les genoux, le corps aligné des épaules aux genoux.",
    poses: [
      { ...line([76, 64], [39.8, 89], 24), ha: [76, 90], hb: [77, 90], fa: [22, 82], fb: [23, 82], pa: 195, pb: 195 },
      { ...line([82, 79], [39.8, 89], 24), ha: [76, 90], hb: [77, 90], fa: [22, 82], fb: [23, 82], pa: 195, pb: 195, d: 0.9 },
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
    poulie: { de: [72, 92] },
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
    charges: { elastique: [{ elastique: "fa", de: "fb" }] },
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
  },  // ---------------------------------------------------------------- 40 de plus
  good_morning: {
    charges: { elastique: [{ elastique: "nuque", de: "fa" }] },
    nom: "Good morning", libres: true, conseil: "Les genoux à peine fléchis, bascule le buste vers l'avant dos plat, puis redresse-toi avec les fessiers.",
    poses: [{ ...DEBOUT, ra: [4, 9], rb: [4, 9] }, { h: [46, 54], t: 80, fa: [60, 90], fb: [62, 90], ra: [4, 9], rb: [4, 9], d: 1.1 }],
  },
  squat_sumo: {
    nom: "Squat sumo", vue: "face", charges: { kb: [{ kb: "mains" }], halteres: [{ kb: "mains" }] },
    conseil: "Les pieds larges et tournés vers l'extérieur, descends droit, les genoux dans l'axe des pieds.",
    poses: [{ h: [60, 53], t: 0, fa: [45, 90], ra: [6, 14] }, { h: [60, 68], t: 0, fa: [44, 90], ra: [6, 14], d: 1 }],
  },
  sdt_sumo: {
    nom: "Soulevé de terre sumo", vue: "face", charges: { kb: [{ kb: "mains" }] },
    conseil: "Les pieds larges, les mains entre les jambes, le dos plat : pousse dans le sol pour te relever.",
    poses: [
      { h: [60, 53], t: 0, fa: [45, 90], ra: [5, 26] },
      { h: [60, 68], t: 0, tl: 0.6, tete: [0, -4], fa: [44, 90], ra: [5, 25], d: 1.1 },
    ],
  },
  pistol: {
    nom: "Squat pistol", conseil: "Sur une jambe, l'autre tendue devant : descends en contrôle, le talon reste au sol.",
    poses: [
      { h: [60, 52], t: 2, fa: [60, 90], fb: [74, 82], pb: -20, ra: [26.7, 0], rb: [26.7, 0] },
      { h: [50, 73], t: 32, fa: [60, 90], fb: [88, 76], pb: -60, ra: [26.7, 0], rb: [26.7, 0], d: 1.2 },
    ],
  },
  leg_curl_ballon: {
    nom: "Leg curl sur swiss ball", conseil: "Le bassin haut, ramène le ballon vers les fesses avec les talons, sans laisser tomber les hanches.",
    objets: [{ ballon: "fa", r: 8, dy: 8, gros: true }],
    poses: [
      { ...line([30, 86], [86, 76]), n: 0, fa: [86, 76], fb: [87, 76], pa: -60, pb: -60, ha: [57, 88.5], hb: [57.5, 88.5], ea: -1, eb: -1 },
      { h: [51, 74], s: [30, 86], n: 30, fa: [72, 76], fb: [73, 76], pa: -60, pb: -60, ha: [57, 88.5], hb: [57.5, 88.5], ea: -1, eb: -1, d: 0.9, hold: 0.3 },
    ],
  },
  leg_curl_glisse: {
    nom: "Leg curl glissé", conseil: "Le bassin haut, ramène les talons vers les fesses en les faisant glisser, puis repousse lentement.",
    poses: [
      { ...line([30, 86], [89, 88]), fa: [89, 88], fb: [90, 88], pa: -60, pb: -60, ha: [57, 88.5], hb: [57.5, 88.5], ea: -1, eb: -1 },
      { h: [51, 74.3], s: [30, 86], n: 30, fa: [74, 88], fb: [75, 88], pa: -60, pb: -60, ha: [57, 88.5], hb: [57.5, 88.5], ea: -1, eb: -1, d: 0.9, hold: 0.3 },
    ],
  },
  donkey_kick: {
    charges: { elastique: [{ elastique: "fa", de: "ha" }] },
    nom: "Donkey kick", conseil: "À quatre pattes, le genou plié à angle droit : pousse le talon vers le plafond, le dos ne bouge pas.",
    poses: [
      { h: [49, 68], t: 90, fa: [31, 90], fb: [32, 90], pa: 175, pb: 175, ha: [73, 90], hb: [74, 90] },
      { h: [49, 68], t: 90, fa: [29, 49], fb: [32, 90], pa: 180, pb: 175, ha: [73, 90], hb: [74, 90], d: 0.8, hold: 0.4 },
    ],
  },
  abduction_cote: {
    charges: { elastique: [{ elastique: "ka", de: "kb" }] },
    nom: "Élévation latérale de la jambe", vue: "face", conseil: "Allongé sur le côté, monte la jambe du dessus tendue, sans basculer le bassin vers l'arrière.",
    poses: [
      { h: [64, 82], t: -90, fa: [102, 88], fb: [102, 80], pa: 5, pb: -5, ka: -1, kb: 1, ha: [16, 88], hb: [65, 76], ea: 1, eb: -1 },
      { h: [64, 82], t: -90, fa: [102, 88], fb: [97, 60], pa: 5, pb: -30, ka: -1, kb: 1, ha: [16, 88], hb: [65, 76], ea: 1, eb: -1, d: 0.8, hold: 0.4 },
    ],
  },
  box_jump: {
    nom: "Saut sur box", conseil: "Bras en arrière, saute en poussant fort, réceptionne-toi en douceur genoux fléchis, redescends en marchant.",
    decor: [{ box: [76, 78, 28, 14] }],
    poses: [
      { h: [36, 70], t: 40, fa: [50, 90], fb: [52, 90], ra: [-9, 23], rb: [-9, 23], d: 0.5 },
      { h: [60, 44], t: 10, fa: [70, 64], fb: [72, 64], pa: 40, pb: 40, ra: [14, -21], rb: [14, -21], d: 0.35, hold: 0 },
      { h: [76, 60], t: 35, fa: [88, 76], fb: [90, 76], ra: [24, 6], rb: [24, 6], d: 0.3, hold: 0.1 },
      { h: [88, 38], t: 0, fa: [88, 76], fb: [90, 76], ra: [1.5, 26.4], rb: [1.5, 26.4], d: 0.5 },
      { h: [70, 52], t: 0, fa: [88, 76], fb: [62, 90], ra: [1.5, 26.4], rb: [1.5, 26.4], d: 0.5, hold: 0 },
    ],
  },
  fente_sautee: {
    nom: "Fente sautée", libres: true, conseil: "De la fente, saute et change de jambe en l'air, réceptionne-toi en fente, genoux souples.",
    poses: [
      { h: [56, 70], t: 0, fa: [76, 90], fb: [36, 86], pb: 65, ra: [3, 24], rb: [3, 24], d: 0.35 },
      { h: [56, 46], t: 0, fa: [64, 80], fb: [50, 80], pa: 60, pb: 60, ra: [3, 24], rb: [3, 24], d: 0.25, hold: 0 },
      { h: [56, 70], t: 0, fa: [36, 86], fb: [76, 90], pa: 65, pb: 17, ra: [3, 24], rb: [3, 24], d: 0.25 },
    ],
    seq: [0, 1, 2, 1],
  },
  pas_chasses: {
    nom: "Pas chassés avec élastique", vue: "face", conseil: "Demi-squat, l'élastique tendu : pas de côté sans laisser les genoux rentrer.",
    objets: [{ elastique: "fa", de: "fb" }],
    poses: [
      { h: [60, 60], t: 0, fa: [50, 90], ra: [6, 13], d: 0.45 },
      { h: [56, 60], t: 0, fa: [40, 90], fb: [70, 90], ra: [6, 13], rb: [-6, 13], d: 0.45 },
      { h: [64, 60], t: 0, fa: [50, 90], fb: [80, 90], ra: [6, 13], rb: [-6, 13], d: 0.45 },
    ],
    seq: [0, 1, 0, 2],
  },
  hollow_rock: {
    nom: "Hollow rock", conseil: "Le corps en banane, le bas du dos collé au sol : balance-toi d'avant en arrière sans te casser.",
    poses: [
      { h: [62, 85], s: [39, 79], n: 8, ha: [16, 72], hb: [17, 72], fa: [99, 79], fb: [100, 79], pa: -80, pb: -80, d: 0.7 },
      { h: [62, 85], s: [39, 84], n: 8, ha: [16, 80], hb: [17, 80], fa: [98, 73], fb: [99, 73], pa: -80, pb: -80, d: 0.7 },
    ],
  },
  v_up: {
    nom: "V-up", conseil: "Allongé bras tendus, monte en même temps le buste et les jambes tendues pour toucher tes pieds.",
    poses: [
      { ...ALLONGE, ha: [13, 85], hb: [14, 85], fa: [100, 85], fb: [101, 85], pa: -80, pb: -80, d: 0.8 },
      { h: [62, 86], t: -38, n: 10, ha: [70, 56], hb: [71, 56], fa: [83, 55], fb: [84, 55], pa: -40, pb: -40, d: 0.7, hold: 0.2 },
    ],
  },
  crunch_velo: {
    charges: { elastique: [{ bande: "fa" }] },
    nom: "Crunch vélo", conseil: "Le haut du dos décollé, amène le coude vers le genou opposé en pédalant, sans tirer sur la nuque.",
    poses: [
      { h: [62, 86], t: -66, n: 10, fa: [66, 64], fb: [99, 76], pa: -20, pb: -60, ma: [8, -3], mb: [8, -3], ea: 1, eb: 1, d: 0.5 },
      { h: [62, 86], t: -66, n: 10, fa: [99, 76], fb: [66, 64], pa: -60, pb: -20, ma: [8, -3], mb: [8, -3], ea: 1, eb: 1, d: 0.5 },
    ],
  },
  crunch_inverse: {
    charges: { elastique: [{ bande: "ka" }] },
    nom: "Crunch inversé", conseil: "Les genoux pliés, enroule le bassin pour amener les genoux vers la poitrine, redescends lentement.",
    poses: [
      { ...ALLONGE, ha: [65, 88.5], hb: [65.5, 88.5], ea: -1, eb: -1, fa: [81, 67], fb: [83, 67] },
      { h: [61.7, 82.5], s: [38, 86], n: 14, ha: [65, 88.5], hb: [65.5, 88.5], ea: -1, eb: -1, fa: [72, 56], fb: [74, 56], d: 0.8, hold: 0.2 },
    ],
  },
  battements: {
    nom: "Battements de jambes", conseil: "Le bas du dos collé au sol, jambes tendues, battements courts et rapides.",
    poses: [
      { h: [62, 86], t: -80, n: 8, ha: [65, 88.5], hb: [65.5, 88.5], ea: -1, eb: -1, fa: [99, 75], fb: [100, 82], pa: -70, pb: -70, d: 0.3, hold: 0 },
      { h: [62, 86], t: -80, n: 8, ha: [65, 88.5], hb: [65.5, 88.5], ea: -1, eb: -1, fa: [99, 82], fb: [100, 75], pa: -70, pb: -70, d: 0.3, hold: 0 },
    ],
  },
  planche_bras_leve: {
    nom: "Planche bras levé", conseil: "En position de pompe, tends un bras devant sans que le bassin bascule.",
    poses: [
      { ...line([76, 64], [17, 86]), ha: [76, 90], hb: [77, 90], fa: [17, 86], fb: [18, 86], pa: 72, pb: 72 },
      { ...line([76, 64], [17, 86]), ra: [26.5, -2], hb: [77, 90], fa: [17, 86], fb: [18, 86], pa: 72, pb: 72, d: 0.6, hold: 0.5 },
      { ...line([76, 64], [17, 86]), ha: [76, 90], rb: [26.5, -2], fa: [17, 86], fb: [18, 86], pa: 72, pb: 72, d: 0.6, hold: 0.5 },
    ],
    seq: [0, 1, 0, 2],
  },
  planche_genou_coude: {
    nom: "Planche genou au coude", conseil: "En planche sur les avant-bras, amène un genou vers le coude, le dos reste plat.",
    poses: [
      { ...line([73, 76], [11, 86]), fa: [11, 86], fb: [12, 86], pa: 80, pb: 80, ha: [86, 90], hb: [87, 90] },
      { ...line([73, 74], [11, 86]), fa: [45, 87.5], ca: 0.75, fb: [12, 86], pa: 150, pb: 80, ha: [86, 90], hb: [87, 90], d: 0.35, hold: 0.3 },
      // le pied décolle pour revenir (il ne traîne pas) ; la cuisse s'ouvre sur le côté : sous le corps, elle toucherait le sol
      { ...line([73, 74], [11, 86]), fa: [34, 70], ca: 0.5, fb: [12, 86], pa: 125, pb: 80, ha: [86, 90], hb: [87, 90], d: 0.35, hold: 0 },
    ],
    seq: [0, 2, 1, 2],
  },
  marche_ours: {
    nom: "Marche de l'ours", conseil: "À quatre pattes, les genoux à deux doigts du sol : avance main et pied opposés, le dos bien plat.",
    poses: [
      { h: [49, 66], t: 90, ha: [80, 90], hb: [70, 90], fa: [27, 86.4], fb: [37, 86.4], pa: 60, pb: 60, d: 0.45 },
      { h: [51, 66], t: 90, ha: [70, 90], hb: [80, 90], fa: [37, 86.4], fb: [27, 86.4], pa: 60, pb: 60, d: 0.45 },
    ],
  },
  walkout: {
    nom: "Walkout", conseil: "Penche-toi mains au sol, avance les mains jusqu'à la planche, puis reviens et redresse-toi.",
    poses: [
      { h: [28, 52], t: 0, fa: [30, 90], fb: [32, 90], ra: [1.5, 26.4], rb: [1.5, 26.4], d: 0.7 },
      { h: [27, 60], t: 112, fa: [30, 90], fb: [32, 90], ha: [50, 90], hb: [51, 90], d: 0.7 },
      { h: [36, 66], t: 92, fa: [30, 90], fb: [32, 90], ha: [70, 90], hb: [71, 90], d: 0.6 },
      { ...line([90, 64], [30, 86]), fa: [30, 86], fb: [31, 86], pa: 72, pb: 72, ha: [90, 90], hb: [91, 90], d: 0.6, hold: 0.4 },
    ],
    seq: [0, 1, 2, 3, 2, 1],
  },
  dips_barres: {
    nom: "Dips", sol: false, conseil: "Bras tendus sur les barres, descends en pliant les coudes vers l'arrière, le buste un peu penché.",
    decor: [{ barres: [60, 52] }],
    poses: [
      { h: [59, 50], t: 2, ha: [60, 52], hb: [61, 52], fa: [48, 78], fb: [49, 77], pa: 100, pb: 100 },
      { h: [56, 61], t: 15, ha: [60, 52], hb: [61, 52], fa: [45, 88], fb: [46, 87], pa: 100, pb: 100, d: 0.9 },
    ],
  },
  pompes_inclinees: {
    nom: "Pompe inclinée", conseil: "Les mains sur un banc, le corps gainé : descends la poitrine vers le bord du banc.",
    decor: [{ banc: [70, 70, 32, 22] }],
    poses: [
      { ...line([77, 45], [31, 87]), ha: [78, 70], hb: [79, 70], fa: [31, 87], fb: [32, 87], pa: 60, pb: 60 },
      { ...line([81, 58], [31, 87]), ha: [78, 70], hb: [79, 70], fa: [31, 87], fb: [32, 87], pa: 60, pb: 60, d: 0.9 },
    ],
  },
  pompes_declinees: {
    nom: "Pompe déclinée", conseil: "Les pieds sur un banc, le corps gainé : descends la poitrine vers le sol.",
    decor: [{ banc: [6, 72, 26, 20] }],
    poses: [
      { ...line([80, 64], [22, 69]), ha: [80, 90], hb: [81, 90], fa: [22, 69], fb: [23, 69], pa: 80, pb: 80 },
      { ...line([84, 80], [22, 69]), ha: [80, 90], hb: [81, 90], fa: [22, 69], fb: [23, 69], pa: 80, pb: 80, d: 0.9 },
    ],
  },
  rowing_barre: {
    nom: "Rowing buste penché", conseil: "Le buste penché dos plat, tire la charge vers le nombril en serrant les omoplates.",
    poses: [
      { h: [46, 56], t: 70, fa: [60, 90], fb: [62, 90], ra: [0, 25], rb: [0, 25] },
      { h: [46, 56], t: 70, fa: [60, 90], fb: [62, 90], ra: [-6, 11], rb: [-6, 11], d: 0.8, hold: 0.3 },
    ],
  },
  tirage_vertical: {
    charges: { elastique: [{ elastique: "mains", de: [58, -5] }] },
    nom: "Tirage vertical", conseil: "Assis, la poitrine sortie : tire la barre vers le haut de la poitrine, les coudes vers le bas.",
    decor: [{ banc: [36, 70, 30, 22] }, { ancre: [58, -5] }], objets: [{ cable: "mains", de: [58, -5] }, { poignee: "mains" }],
    poses: [
      { h: [48, 66], t: -4, fa: [70, 89], fb: [72, 89], ra: [3, -26.4], rb: [3, -26.4] },
      { h: [48, 66], t: -10, fa: [70, 89], fb: [72, 89], ra: [6, -3], rb: [6, -3], ea: 1, eb: 1, d: 0.9, hold: 0.3 },
    ],
  },
  elevation_frontale: {
    nom: "Élévation frontale", conseil: "Bras presque tendus, monte la charge devant toi jusqu'à hauteur d'épaules, sans balancer.",
    poses: [{ ...DEBOUT, ra: [2, 26.4], rb: [2, 26.4] }, { ...DEBOUT, ra: [26.5, -1], rb: [26.5, -1], d: 0.9, hold: 0.3 }],
  },
  barre_front: {
    poulie: { de: [8, 82] },
    nom: "Extension des triceps allongé", conseil: "Les coudes pointés vers le plafond ne bougent pas : descends la charge vers le front, puis tends les bras.",
    decor: [{ banc: [24, 70, 50, 22] }],
    poses: [
      { h: [58, 66], s: [34, 66], fa: [80, 90], fb: [82, 90], ra: [1, -26.5], rb: [1, -26.5] },
      { h: [58, 66], s: [34, 66], fa: [80, 90], fb: [82, 90], ra: [-9, -6], rb: [-9, -6], d: 0.9, hold: 0.2 },
    ],
  },
  kickback_triceps: {
    poulie: { de: [98, 88] },
    nom: "Kickback triceps", conseil: "Penché en avant, le coude collé au corps : tends l'avant-bras vers l'arrière.",
    poses: [
      { h: [46, 56], t: 75, fa: [60, 90], fb: [62, 90], ra: [-13.5, 16.6], rb: [-13.5, 16.6] },
      { h: [46, 56], t: 75, fa: [60, 90], fb: [62, 90], ra: [-26.1, 7], rb: [-26.1, 7], d: 0.7, hold: 0.3 },
    ],
  },
  marche_fermier: {
    nom: "Marche du fermier", objets: [{ haltere: "ha" }, { haltere: "hb" }], conseil: "Une charge lourde dans chaque main, marche droit, les épaules basses et le ventre serré.",
    poses: [
      { h: [61, 53], t: 0, fa: [72, 90], fb: [50, 88], pb: 50, ra: [1.5, 26.4], rb: [1.5, 26.4], d: 0.32, hold: 0 },
      { h: [61, 51.5], t: 0, fa: [62, 90], fb: [64, 81], pb: 20, ra: [1.5, 26.4], rb: [1.5, 26.4], d: 0.32, hold: 0 },
      { h: [61, 53], t: 0, fa: [50, 88], fb: [72, 90], pa: 50, pb: 17, ra: [1.5, 26.4], rb: [1.5, 26.4], d: 0.32, hold: 0 },
      { h: [61, 51.5], t: 0, fa: [64, 81], fb: [62, 90], pa: 20, pb: 17, ra: [1.5, 26.4], rb: [1.5, 26.4], d: 0.32, hold: 0 },
    ],
  },
  slam: {
    nom: "Slam au médecine-ball", objets: [{ ballon: "mains", r: 4.6, dy: 3 }], conseil: "Le ballon au-dessus de la tête, frappe-le au sol de toutes tes forces en fléchissant les jambes.",
    poses: [
      { h: [60, 50], t: -6, fa: [61, 88], fb: [63, 88], pa: 30, pb: 30, ra: [4, -25.5], rb: [4, -25.5], d: 0.6 },
      { h: [46, 72], t: 60, fa: [60, 90], fb: [62, 90], ha: [74, 84], hb: [75, 84], d: 0.3, hold: 0.25 },
    ],
  },
  thruster: {
    nom: "Thruster", conseil: "Du squat, la charge aux épaules, pousse avec les jambes et enchaîne avec le développé au-dessus de la tête.",
    poses: [
      { h: [46, 70], t: 25, fa: [60, 90], fb: [62, 90], ra: [4, -1], rb: [4, -1], d: 0.6 },
      { h: [58, 52], t: 0, fa: [60, 90], fb: [62, 90], ra: [1, -26.2], rb: [1, -26.2], d: 0.6, hold: 0.2 },
    ],
  },
  tirage_menton: {
    nom: "Tirage menton", vue: "face", conseil: "Monte la charge le long du corps jusqu'au menton, les coudes plus hauts que les mains.",
    poses: [
      { h: [60, 52], t: 0, fa: [54, 90], ra: [4, 26.3], ea: -1, eb: 1 },
      { h: [60, 52], t: 0, fa: [54, 90], ra: [3, 1], ua: 0.67, ub: 0.67, va: 0.97, vb: 0.97, ea: -1, eb: 1, d: 0.8, hold: 0.2 },
    ],
  },
  etirement_quadriceps: {
    nom: "Étirement des quadriceps", conseil: "Le talon vers la fesse, les genoux serrés et le bassin rentré. Tiens 30 s de chaque côté.",
    decor: [{ mur: 86 }],
    poses: [{ h: [60, 55], t: 12, fa: [54, 56], fb: [62, 90], pa: 190, ha: [54, 56], hb: [83, 44], hold: 3 }],
  },
  etirement_ischios: {
    nom: "Étirement des ischios debout", conseil: "Le talon devant, la pointe relevée : penche-toi dos plat jusqu'à sentir l'arrière de la cuisse.",
    poses: [{ h: [52, 58], t: 55, fa: [74, 89], fb: [52, 90], pa: -55, ha: [72, 70], hb: [73, 70], hold: 3 }],
  },
  etirement_ischios_assis: {
    nom: "Étirement des ischios assis", conseil: "Assis jambes tendues, penche-toi dos plat vers tes pieds, sans forcer. Tiens 30 s.",
    poses: [{ h: [40, 86], t: 68, n: 10, fa: [78, 87], fb: [79, 87], pa: -80, pb: -80, ha: [76, 83], hb: [77, 83], hold: 3 }],
  },
  etirement_mollets: {
    nom: "Étirement des mollets", conseil: "Les mains au mur, la jambe arrière tendue, le talon au sol. Tiens 30 s de chaque côté.",
    decor: [{ mur: 98 }],
    poses: [{ h: [60, 58], t: 28, fa: [76, 90], fb: [36, 90], ha: [96, 38], hb: [96, 40], hold: 3 }],
  },
  etirement_psoas: {
    nom: "Étirement du psoas en fente", conseil: "Un genou au sol, avance le bassin sans cambrer : l'étirement se sent devant la hanche.",
    poses: [{ h: [50, 70], t: -5, fa: [74, 90], fb: [28, 90], pb: 175, ha: [62, 64], hb: [63, 64], hold: 3 }],
  },
  posture_enfant: {
    nom: "Posture de l'enfant", conseil: "Assis sur les talons, allonge les bras devant toi et relâche le dos. Respire lentement.",
    poses: [{ h: [36, 80], t: 100, n: 10, fa: [36, 90], fb: [37, 90], pa: 175, pb: 175, ha: [86, 89], hb: [87, 89], hold: 3 }],
  },
  genou_poitrine: {
    nom: "Genou à la poitrine", conseil: "Allongé, ramène un genou contre la poitrine avec les mains, l'autre jambe reste allongée.",
    poses: [{ ...ALLONGE, fa: [71, 70], pa: -55, fb: [100, 88], pb: -80, ha: [52, 68], hb: [53, 68], hold: 3 }],
  },
  balance_jambe: {
    nom: "Balancés de jambe", conseil: "La main au mur, balance la jambe tendue d'avant en arrière, sans forcer l'amplitude.",
    decor: [{ mur: 84 }],
    poses: [
      { h: [60, 52], t: -3, fa: [86, 72], fb: [62, 90], pa: 0, ha: [82, 40], hb: [82, 42], d: 0.6, hold: 0 },
      { h: [60, 52], t: 6, fa: [37, 80], fb: [62, 90], pa: 60, ha: [82, 40], hb: [82, 42], d: 0.6, hold: 0 },
    ],
  },
  cobra: {
    nom: "Cobra", conseil: "Allongé sur le ventre, pousse sur les mains pour redresser le buste, le bassin reste au sol.",
    poses: [
      { h: [50, 86], s: [74, 86], fa: [12, 87], fb: [13, 87], pa: 178, pb: 178, ha: [72, 89], hb: [73, 89], ea: 1, eb: 1 },
      { h: [50, 86], t: 50, n: -10, fa: [12, 87], fb: [13, 87], pa: 178, pb: 178, ha: [72, 90], hb: [73, 90], ea: 1, eb: 1, d: 1, hold: 1.5 },
    ],
  },
  roue_abdos: {
    nom: "Roue abdominale", objets: [{ roue: "mains" }], conseil: "À genoux, roule vers l'avant le corps gainé, aussi loin que tu restes sans cambrer, puis reviens.",
    poses: [
      { h: [44, 68], t: 65, fa: [22, 88], fb: [23, 88], pa: 175, pb: 175, ha: [70, 82], hb: [71, 82] },
      { h: [58, 78], t: 80, fa: [22, 88], fb: [23, 88], pa: 175, pb: 175, ha: [102, 82], hb: [103, 82], d: 1.1, hold: 0.2 },
    ],
  },
  planche_laterale_dyn: {
    nom: "Planche latérale avec élévation", vue: "face", conseil: "Sur un avant-bras, laisse descendre le bassin puis remonte-le au-dessus de l'alignement.",
    poses: [
      { h: [56.5, 80], s: [79, 68], ...LATERALE },
      { h: [56, 73.4], s: [79, 67.4], ...LATERALE, d: 0.8, hold: 0.4 },
    ],
  },
  squat_fendu: {
    nom: "Squat fendu", libres: true, conseil: "Les pieds décalés, descends à la verticale : le genou arrière vers le sol, le buste droit.",
    poses: [
      { h: [56, 56], t: 0, fa: [74, 90], fb: [36, 86], pb: 65, ra: [4, 21] },
      { h: [54, 70], t: 2, fa: [74, 90], fb: [36, 86], pb: 65, ra: [4, 21], d: 0.9 },
    ],
  },
  // ---------------------------------------------------------------- variantes du gainage, de l'échauffement
  fente_croisee: {
    nom: "Fente croisée", vue: "face", libres: true, conseil: "Croise une jambe loin derrière l'autre et descends, le genou avant dans l'axe du pied.",
    poses: [
      { h: [60, 53], t: 0, fa: [55, 90], ra: [6, 13] },
      { h: [57, 67], t: 4, fa: [52, 90], fb: [41, 88], pb: 200, ka: 1, kb: 1, ra: [6, 13], rb: [-6, 13], d: 0.9 },
    ],
  },
  planche_haute: {
    nom: "Planche bras tendus", conseil: "Les mains sous les épaules, bras tendus, le corps aligné des épaules aux talons.",
    poses: [{ ...line([76, 64], [17, 86]), ha: [76, 90], hb: [77, 90], fa: [17, 86], fb: [18, 86], pa: 72, pb: 72, hold: 3 }],
  },
  planche_genoux: {
    nom: "Planche sur les genoux", conseil: "Sur les avant-bras et les genoux, le corps aligné des épaules aux genoux.",
    poses: [{ ...line([74.5, 75.5], [33, 89], 24), ha: [87.5, 90], hb: [88.5, 90], fa: [15, 84], fb: [16, 84], pa: 195, pb: 195, hold: 3 }],
  },
  planche_pieds_sureleves: {
    nom: "Planche pieds surélevés", conseil: "Les pieds sur un banc, sur les avant-bras : le bassin ne s'affaisse pas.",
    decor: [{ banc: [2, 72, 26, 20] }],
    poses: [{ ...line([74, 77], [16, 69]), ha: [87, 90], hb: [88, 90], fa: [16, 69], fb: [17, 69], pa: 80, pb: 80, hold: 3 }],
  },
  planche_jambe_levee: {
    charges: { elastique: [{ elastique: "fa", de: "fb" }] },
    nom: "Planche jambe levée", conseil: "Bras tendus, monte une jambe tendue sans tourner le bassin.",
    poses: [
      { ...line([76, 64], [17, 86]), ha: [76, 90], hb: [77, 90], fa: [17, 86], fb: [18, 86], pa: 72, pb: 72 },
      { ...line([76, 64], [17, 86]), ha: [76, 90], hb: [77, 90], fa: [17, 66], fb: [18, 86], pa: 100, pb: 72, d: 0.7, hold: 0.5 },
    ],
  },
  rowing_assis: {
    nom: "Rowing assis", conseil: "Assis le dos droit, tire la poignée vers le ventre, les coudes près du corps, sans te pencher en arrière.",
    decor: [{ ancre: [110, 76] }], objets: [{ cable: "mains", de: [110, 76] }, { poignee: "mains" }],
    poses: [
      { h: [40, 86], t: 4, fa: [78, 87], fb: [79, 87], pa: -60, pb: -60, ra: [26.4, 4], rb: [26.4, 4] },
      { h: [40, 86], t: -6, fa: [78, 87], fb: [79, 87], pa: -60, pb: -60, ra: [3, 12], rb: [3, 12], d: 0.8, hold: 0.3 },
    ],
  },
  genou_poitrine_debout: {
    nom: "Genou à la poitrine debout", conseil: "Debout, ramène un genou contre la poitrine avec les mains, tiens une seconde, change de jambe.",
    poses: [
      { ...DEBOUT, ra: [1.5, 26.4], rb: [1.5, 26.4] },
      { h: [60, 51], t: 0, fa: [72, 54], fb: [62, 90], pa: 40, ka: -1, ha: [72, 40], hb: [73, 40], d: 0.6, hold: 1 },
    ],
  },
  bascule_quatre_pattes: {
    nom: "Bascule à quatre pattes", conseil: "À quatre pattes, recule les fesses vers les talons puis reviens, le dos long.",
    poses: [
      { h: [49, 68], t: 90, fa: [31, 90], fb: [32, 90], pa: 175, pb: 175, ha: [73, 90], hb: [74, 90] },
      { h: [40, 75], t: 84, fa: [31, 90], fb: [32, 90], pa: 175, pb: 175, ha: [73, 90], hb: [74, 90], d: 0.9, hold: 0.4 },
    ],
  },
  balance_laterale: {
    nom: "Balancés de jambe latéraux", vue: "face", conseil: "Les mains sur les hanches, balance une jambe de côté, devant l'autre puis vers l'extérieur.",
    poses: [
      { h: [60, 52], t: 2, fa: [36, 78], fb: [65, 90], pa: 160, ra: [6, 21], rb: [-6, 21], d: 0.6, hold: 0 },
      { h: [60, 52], t: -2, fa: [68, 82], fb: [65, 90], pa: 20, ra: [6, 21], rb: [-6, 21], d: 0.6, hold: 0 },
    ],
  },
  jambe_tendue: {
    nom: "Jambe tendue en marchant", conseil: "Monte une jambe tendue devant toi et va toucher le pied avec la main opposée.",
    poses: [
      { ...DEBOUT, ra: [1.5, 26.4], rb: [1.5, 26.4], d: 0.5 },
      { h: [60, 52], t: 8, fa: [96, 50], fb: [62, 90], pa: -30, ra: [-6, 25], rb: [24, 11], d: 0.5, hold: 0.15 },
    ],
  },
  // ---------------------------------------------------------------- le cœur du coureur : hanches, pieds, étirements
  pigeon: {
    nom: "Posture du pigeon", conseil: "La jambe avant pliée devant toi, l'autre tendue derrière : descends le buste doucement, le bassin bien droit.",
    poses: [
      { h: [50, 82], t: 45, fa: [50.7, 89.5], fb: [12, 88], pa: 175, pb: 175, ha: [72, 90], hb: [73, 90], d: 0.8 },
      { h: [50, 82], t: 95, fa: [50.7, 89.5], fb: [12, 88], pa: 175, pb: 175, ha: [97, 89], hb: [98, 89], d: 1.2, hold: 3 },
    ],
  },
  etirement_fessiers: {
    nom: "Étirement des fessiers", conseil: "Allongé, la cheville posée sur le genou opposé : ramène les jambes vers toi jusqu'à sentir la fesse.",
    poses: [
      { ...ALLONGE, fa: [76, 70], fb: [80, 90], pa: -55, ha: [65, 88.5], hb: [65.5, 88.5], ea: -1, eb: -1, d: 0.8 },
      { ...ALLONGE, fa: [70, 62], fb: [72, 70], pa: -55, pb: -30, ha: [60, 72], hb: [61, 72], d: 1, hold: 3 },
    ],
  },
  etirement_bandelette: {
    nom: "Étirement de la bandelette ilio-tibiale", vue: "face", conseil: "Croise une jambe derrière l'autre et penche-toi du côté opposé, le bras au-dessus de la tête.",
    poses: [
      { h: [60, 52], t: 0, fa: [64, 90], fb: [56, 90], pa: 160, pb: 20, ra: [5, 21], rb: [-5, 21], d: 0.8 },
      { h: [62, 52], t: -16, fa: [64, 90], fb: [56, 90], pa: 160, pb: 20, ra: [5, 21], rb: [-10, -23], d: 1, hold: 3 },
    ],
  },
  papillon: {
    nom: "Papillon", vue: "face", conseil: "Assis, les plantes de pieds l'une contre l'autre : laisse descendre les genoux, le dos droit.",
    poses: [
      { h: [60, 80], t: 0, fa: [57, 89], pa: 20, ra: [6, 25.5], hold: 3 },
    ],
  },
  fire_hydrant: {
    charges: { elastique: [{ bande: "ka" }] },
    nom: "Fire hydrant", conseil: "À quatre pattes, monte le genou plié sur le côté sans tourner le bassin.",
    poses: [
      { h: [49, 68], t: 90, fa: [31, 90], fb: [32, 90], pa: 175, pb: 175, ha: [73, 90], hb: [74, 90] },
      { h: [49, 67], t: 90, fa: [31, 74], fb: [32, 90], pa: 175, pb: 175, ka: -1, ha: [73, 90], hb: [74, 90], d: 0.7, hold: 0.4 },
    ],
  },
  clamshell: {
    charges: { elastique: [{ elastique: "ka", de: "kb" }] },
    nom: "Clamshell", vue: "face", conseil: "Allongé sur le côté, genoux pliés et pieds joints : ouvre le genou du dessus sans bouger le bassin.",
    poses: [
      { h: [64, 82], t: -90, fa: [66, 90], fb: [67, 82], pa: 0, pb: 0, ka: -1, kb: -1, ha: [16, 88], hb: [65, 76], ea: 1, eb: -1 },
      { h: [64, 82], t: -90, fa: [66, 90], fb: [70, 72], pa: 0, pb: 0, ka: -1, kb: -1, ha: [16, 88], hb: [65, 76], ea: 1, eb: -1, d: 0.7, hold: 0.5 },
    ],
  },
  abduction_debout: {
    poulie: { de: [94, 90], vers: "fa" },
    charges: { elastique: [{ elastique: "fa", de: "fb" }] },
    nom: "Abduction de hanche debout", vue: "face", conseil: "Debout bien droit, écarte la jambe tendue sur le côté, sans pencher le buste.",
    poses: [
      { h: [60, 52], t: 0, fa: [55, 90], fb: [65, 90], pa: 160, pb: 20, ra: [5, 21], rb: [-5, 21] },
      { h: [61, 52], t: 4, fa: [42, 85], fb: [65, 90], pa: 160, pb: 20, ra: [5, 21], rb: [-5, 21], d: 0.7, hold: 0.4 },
    ],
  },
  adduction_debout: {
    charges: { elastique: [{ elastique: "fa", de: "fb" }] },
    nom: "Adduction de hanche debout", vue: "face", conseil: "Debout, ramène la jambe tendue devant l'autre en croisant, sans tourner le bassin.",
    poses: [
      { h: [60, 52], t: 0, fa: [50, 88], fb: [65, 90], pa: 160, pb: 20, ra: [5, 21], rb: [-5, 21] },
      { h: [59, 52], t: -3, fa: [70, 86], fb: [65, 90], pa: 160, pb: 20, ra: [5, 21], rb: [-5, 21], d: 0.7, hold: 0.4 },
    ],
  },
  extension_hanche_debout: {
    charges: { elastique: [{ elastique: "fa", de: "fb" }] },
    nom: "Extension de hanche debout", conseil: "Les mains au mur, monte la jambe tendue vers l'arrière en serrant la fesse, sans creuser le dos.",
    decor: [{ mur: 88 }],
    poses: [
      { h: [60, 52], t: 6, fa: [60, 90], fb: [62, 90], ha: [86, 40], hb: [86, 42] },
      { h: [60, 52], t: 10, fa: [38, 82], fb: [62, 90], pa: 60, ha: [86, 40], hb: [86, 42], d: 0.7, hold: 0.4 },
    ],
  },
  extension_hanche_4p: {
    nom: "Extension de hanche à quatre pattes", conseil: "À quatre pattes, tends une jambe vers l'arrière dans l'axe du dos, sans le creuser.",
    poses: [
      { h: [49, 68], t: 90, fa: [31, 90], fb: [32, 90], pa: 175, pb: 175, ha: [73, 90], hb: [74, 90] },
      { h: [49, 68], t: 90, fa: [11, 64], fb: [32, 90], pa: 175, pb: 175, ha: [73, 90], hb: [74, 90], d: 0.8, hold: 0.4 },
    ],
  },
  leg_curl_ventre: {
    charges: { elastique: [{ elastique: "fa", de: [3, 88] }] },
    nom: "Leg curl allongé", conseil: "Allongé sur le ventre, ramène le talon vers la fesse, les hanches collées au sol.",
    poses: [
      { h: [50, 86], s: [74, 86], fa: [11.3, 87], fb: [11.8, 87], pa: 178, pb: 178, ha: [86, 89], hb: [87, 89], ea: -1, eb: -1 },
      // à mi-chemin, le pied suit son arc : les genoux restent posés au sol
      { h: [50, 86], s: [74, 86], fa: [16.5, 74], fb: [17, 74], pa: -135, pb: -135, ha: [86, 89], hb: [87, 89], ea: -1, eb: -1, d: 0.4, hold: 0 },
      { h: [50, 86], s: [74, 86], fa: [33, 68], fb: [34, 68], pa: -90, pb: -90, ha: [86, 89], hb: [87, 89], ea: -1, eb: -1, d: 0.4, hold: 0.3 },
    ],
    seq: [0, 1, 2, 1],
  },
  pont_marche: {
    nom: "Pont fessier en marchant", conseil: "Le bassin en haut, monte un genou puis l'autre, sans que les hanches bougent.",
    poses: [
      { h: [59, 74.5], s: [38, 86], n: 29, fa: [76, 90], fb: [78, 90], ha: [65, 88.5], hb: [65.5, 88.5], ea: -1, eb: -1 },
      { h: [59, 74.5], s: [38, 86], n: 29, fa: [76, 58], fb: [78, 90], pa: -30, ha: [65, 88.5], hb: [65.5, 88.5], ea: -1, eb: -1, d: 0.6, hold: 0.3 },
      { h: [59, 74.5], s: [38, 86], n: 29, fa: [76, 90], fb: [77, 58], pb: -30, ha: [65, 88.5], hb: [65.5, 88.5], ea: -1, eb: -1, d: 0.6, hold: 0.3 },
    ],
    seq: [0, 1, 0, 2],
  },
  saut_etoile: {
    nom: "Saut en étoile", vue: "face", conseil: "Du squat, saute en écartant bras et jambes en étoile, et retombe en squat, genoux souples.",
    poses: [
      { h: [60, 67], t: 0, fa: [50, 90], ra: [4, 24], d: 0.45 },
      { h: [60, 45], t: 0, fa: [44, 82], pa: 120, ra: [-19, -18], d: 0.35, hold: 0.05 },
    ],
  },
  squat_ecart: {
    nom: "Squat sauté écart-serré", vue: "face", conseil: "En squat, saute pour serrer les pieds puis pour les écarter, sans te relever entre deux.",
    poses: [
      { h: [60, 68], t: 0, fa: [44, 90], ra: [6, 13], d: 0.35 },
      { h: [60, 56], t: 0, fa: [52, 84], pa: 120, ra: [6, 13], d: 0.25, hold: 0 },
      { h: [60, 65], t: 0, fa: [56, 90], ra: [6, 13], d: 0.25 },
    ],
    seq: [0, 1, 2, 1],
  },
  bonds_lateraux: {
    nom: "Bonds latéraux", vue: "face", conseil: "Bondis d'un pied sur l'autre de côté, comme un patineur, et stabilise la réception.",
    poses: [
      { h: [44, 62], t: -12, fa: [40, 90], fb: [56, 82], pa: 160, pb: 160, kb: 1, ra: [10, 19], rb: [14, 14], d: 0.35 },
      { h: [60, 46], t: 0, fa: [55, 80], fb: [65, 80], pa: 120, pb: 60, ra: [3, 22], rb: [-3, 22], d: 0.25, hold: 0 },
      { h: [76, 62], t: 12, fa: [64, 82], fb: [80, 90], pa: 20, pb: 20, ka: -1, ra: [-14, 14], rb: [-10, 19], d: 0.25 },
    ],
    seq: [0, 1, 2, 1],
  },
  corde: {
    nom: "Corde à sauter", objets: [{ corde: true }], conseil: "Petits sauts sur l'avant des pieds, les coudes près du corps : ce sont les poignets qui font tourner.",
    poses: [
      { h: [60, 52], t: 0, fa: [61, 87], fb: [63, 87], pa: 55, pb: 55, ra: [7, 22], rb: [7, 22], d: 0.22, hold: 0 },
      { h: [60, 47], t: 0, fa: [61, 82], fb: [63, 82], pa: 65, pb: 65, ra: [7, 22], rb: [7, 22], d: 0.22, hold: 0 },
    ],
  },
  flexion_tibiale: {
    nom: "Flexion tibiale", repos: "b", conseil: "Assis, la jambe tendue, l'élastique autour du pied et accroché devant toi : ramène les orteils vers toi, puis relâche lentement.",
    decor: [{ banc: [26, 77, 44, 15] }, { ancre: [113, 74] }], objets: [{ elastique: "ta", de: [113, 74] }],
    poses: [
      { h: [43, 71], t: 4, fa: [81.8, 73], fb: [66, 90], pa: -28, pb: 17, ha: [60, 65], hb: [62, 64], d: 1.1, hold: 0.2 },
      { h: [43, 71], t: 4, fa: [81.8, 73], fb: [66, 90], pa: -100, pb: 17, ha: [60, 65], hb: [62, 64], d: 0.7, hold: 0.7 },
    ],
  },
  mobilite_cheville: {
    charges: { elastique: [{ elastique: "ta", de: "ha" }] },
    nom: "Mobilité de la cheville", conseil: "Sur une jambe, pointe le pied puis ramène les orteils vers toi, lentement, dans toute l'amplitude.",
    poses: [
      { h: [60, 52], t: 0, fa: [72, 80], fb: [62, 90], pa: 65, ra: [5, 21], rb: [5, 21], d: 0.7, hold: 0.2 },
      { h: [60, 52], t: 0, fa: [72, 80], fb: [62, 90], pa: -35, ra: [5, 21], rb: [5, 21], d: 0.7, hold: 0.2 },
    ],
  },
};

// ---------------------------------------------------------------- les variantes avec leur matériel
// Dessinées à partir d'un mouvement : un appui en plus (swiss ball, banc, Bosu, rouleau, sangles…), une jambe ou un
// bras en moins. pose(p, i) rend ce qui change dans chaque pose ; plus : le décor ajouté ; decor : le décor remplacé.
function derive(base, { pose = () => ({}), plus = [], ...rest }) {
  const a = ANIMS[base];
  return { ...a, ...rest, decor: [...(rest.decor || a.decor || []), ...plus], poses: a.poses.map((p, i) => ({ ...p, ...pose(p, i) })) };
}
const SANS = { ha: undefined, hb: undefined, ra: undefined, rb: undefined, ma: undefined, mb: undefined };
// la jambe lointaine levée dans l'axe (planches, ponts, leg curls sur une jambe) : depuis la hanche de la pose
const legUp = (p, dir, len = 38) => { const h = p.h || [0, 0]; return [h[0] + dir[0] * len, h[1] + dir[1] * len]; };
// mountain climbers et pompes : épaules, appui des pieds, mains
function climber(s, ankle, hand, more = {}) {
  return [
    { ...line(s, ankle), ha: hand, hb: [hand[0] + 1, hand[1]], fa: [s[0] - 19, Math.max(ankle[1] - 1, 85)], fb: ankle, pa: 50, pb: 72, d: 0.3, hold: 0.05, ...more },
    { ...line(s, ankle), ha: hand, hb: [hand[0] + 1, hand[1]], fa: ankle, fb: [s[0] - 18, Math.max(ankle[1] - 1, 85)], pa: 72, pb: 50, d: 0.3, hold: 0.05, ...more },
  ];
}
function pushups(s0, s1, ankle, hand, more = {}) {
  return [
    { ...line(s0, ankle), ha: hand, hb: [hand[0] + 1, hand[1]], fa: ankle, fb: [ankle[0] + 1, ankle[1]], pa: 72, pb: 72, ...more },
    { ...line(s1, ankle), ha: hand, hb: [hand[0] + 1, hand[1]], fa: ankle, fb: [ankle[0] + 1, ankle[1]], pa: 72, pb: 72, d: 0.9, ...more },
  ];
}
const INCLINE = [{ banc: [50, 75, 20, 17] }, { incline: [[57, 75], [35, 48], [31, 51], [53, 78]] }];
const SEATED = { h: [52, 68], fa: [72, 90], fb: [74, 90] };
const ASSIS_BANC = [{ banc: [38, 72, 30, 20] }];
const ASSIS_SWISS = [{ swiss: [50, 82, 9.5] }];
// rowing inversé, les pieds posés plus haut (banc ou swiss ball) : le corps presque à l'horizontale
const PIEDS_HAUTS = [
  { ...line([38, 72], [100, 70]), fa: [100, 70], fb: [101, 70], pa: -55, pb: -55, ha: [38, 45], hb: [40, 45] },
  { ...line([44, 53], [100, 70]), fa: [100, 70], fb: [101, 70], pa: -55, pb: -55, ha: [38, 45], hb: [40, 45], ea: 1, eb: 1, d: 0.8, hold: 0.3 },
];
// les épaules posées sur le Bosu : 5 plus haut que sur le sol, le bassin suit pour garder la longueur du buste
const SUR_BOSU = (p, i) => ({ s: [38, 81], ...(i ? { h: [59.5, 71] } : {}), ha: [63.5, 88.5], hb: [64, 88.5] });

Object.assign(ANIMS, {
  // bancs inclinés et déclinés
  developpe_incline: {
    nom: "Développé couché incliné", decor: INCLINE, conseil: "Le dos calé sur le banc incliné, pousse la charge vers le haut au-dessus des épaules.",
    poses: [
      { h: [60, 72], s: [45, 53], fa: [80, 90], fb: [82, 90], ra: [5, 0], rb: [5, 0] },
      { h: [60, 72], s: [45, 53], fa: [80, 90], fb: [82, 90], ra: [7, -25.6], rb: [7, -25.6], d: 0.8, hold: 0.2 },
    ],
  },
  developpe_decline: {
    nom: "Développé couché décliné", decor: [{ incline: [[64, 70], [30, 82], [30, 92], [64, 92]] }],
    conseil: "La tête plus basse que le bassin, les jambes calées : pousse la charge au-dessus de la poitrine.",
    poses: [
      { h: [60, 66], s: [37, 74], fa: [78, 78], fb: [80, 78], pa: 60, pb: 60, ra: [4, -2], rb: [4, -2] },
      { h: [60, 66], s: [37, 74], fa: [78, 78], fb: [80, 78], pa: 60, pb: 60, ra: [3, -26.2], rb: [3, -26.2], d: 0.8, hold: 0.2 },
    ],
  },
  curl_incline: {
    nom: "Curl biceps incliné", decor: INCLINE, conseil: "Calé sur le banc incliné, les bras pendent en arrière : plie seulement les coudes.",
    poses: [
      { h: [60, 72], s: [45, 53], fa: [80, 90], fb: [82, 90], ra: [0, 26.3], rb: [0, 26.3] },
      { h: [60, 72], s: [45, 53], fa: [80, 90], fb: [82, 90], ra: [8, 4], rb: [8, 4], d: 0.8, hold: 0.2 },
    ],
  },
  barre_front_incline: {
    nom: "Extension des triceps allongé incliné", decor: INCLINE, conseil: "Calé sur le banc incliné, les coudes fixes : descends la charge derrière la tête, puis tends les bras.",
    poses: [
      { h: [60, 72], s: [45, 53], fa: [80, 90], fb: [82, 90], ra: [6, -25.8], rb: [6, -25.8] },
      { h: [60, 72], s: [45, 53], fa: [80, 90], fb: [82, 90], ra: [-6, -10], rb: [-6, -10], d: 0.9, hold: 0.2 },
    ],
  },
  curl_assis: {
    nom: "Curl biceps assis", decor: ASSIS_BANC, conseil: "Assis le dos droit, les coudes collés au corps : monte la charge en pliant seulement les coudes.",
    poses: [{ ...SEATED, t: 0, ra: [2, 25], rb: [2, 25] }, { ...SEATED, t: 0, ra: [10, 4], rb: [10, 4], d: 0.8, hold: 0.2 }],
  },
  curl_assis_alterne: {
    nom: "Curl biceps alterné assis", decor: ASSIS_BANC, conseil: "Assis le dos droit, un bras après l'autre, sans balancer le buste.",
    poses: [
      { ...SEATED, t: 0, ra: [2, 25], rb: [2, 25] },
      { ...SEATED, t: 0, ra: [10, 4], rb: [2, 25], d: 0.7, hold: 0.15 },
      { ...SEATED, t: 0, ra: [2, 25], rb: [10, 4], d: 0.7, hold: 0.15 },
    ],
    seq: [0, 1, 0, 2],
  },
  pont_swiss_pieds: {
    nom: "Pont fessier pieds sur swiss ball", decor: [{ swiss: [86, 82, 9.5] }], conseil: "Les talons sur le ballon, monte le bassin sans laisser le ballon rouler.",
    poses: [
      { h: [62, 84], s: [38, 86], fa: [84, 72], fb: [85, 72], pa: -40, pb: -40, ha: [65, 88.5], hb: [65.5, 88.5], ea: -1, eb: -1 },
      { h: [58.5, 73.6], s: [38, 86], n: 31, fa: [84, 72], fb: [85, 72], pa: -40, pb: -40, ha: [65, 88.5], hb: [65.5, 88.5], ea: -1, eb: -1, d: 0.8, hold: 0.4 },
    ],
  },
  rowing_anneaux: {
    nom: "Rowing aux anneaux", objets: [{ sangle: "ha", de: [40, -8] }, { sangle: "hb", de: [41, -8] }],
    conseil: "Penché en arrière, le corps gainé : tire la poitrine vers les poignées, les coudes près du corps.",
    poses: [
      { ...line([46, 64], [96, 89]), fa: [96, 89], fb: [97, 89], pa: -55, pb: -55, ha: [40, 40], hb: [41, 40] },
      { ...line([50, 46], [96, 89]), fa: [96, 89], fb: [97, 89], pa: -55, pb: -55, ha: [40, 40], hb: [41, 40], d: 0.8, hold: 0.3 },
    ],
  },
  pompe_sangles: {
    nom: "Pompe aux sangles", sol: true, objets: [{ sangle: "ha", de: [84, -8] }, { sangle: "hb", de: [85, -8] }],
    conseil: "Les mains dans les poignées, le corps gainé : descends la poitrine entre les mains sans laisser les sangles s'écarter.",
    poses: pushups([74, 42], [84, 54], [32, 86], [80, 66]),
  },
  extension_swiss: {
    nom: "Extension lombaire sur swiss ball", decor: [{ swiss: [52, 81, 10] }], conseil: "Le ventre sur le ballon, les pieds calés : relève le buste dans l'axe, sans cambrer.",
    poses: [
      { h: [50, 70], t: 114, fa: [16, 86], fb: [17, 86], pa: 72, pb: 72, ma: [6, -3], mb: [6, -3], ua: 0.6, ub: 0.6, va: 0.6, vb: 0.6, ea: -1, eb: -1 },
      { h: [50, 70], t: 82, fa: [16, 86], fb: [17, 86], pa: 72, pb: 72, ma: [6, -3], mb: [6, -3], ua: 0.6, ub: 0.6, va: 0.6, vb: 0.6, ea: -1, eb: -1, d: 0.9, hold: 0.4 },
    ],
  },
  superman_swiss: {
    nom: "Superman sur swiss ball", decor: [{ swiss: [52, 81, 10] }], conseil: "Le ventre sur le ballon, tends les bras devant toi dans l'axe du corps.",
    poses: [
      { h: [50, 70], t: 114, fa: [16, 86], fb: [17, 86], pa: 72, pb: 72, ha: [72, 90], hb: [73, 90] },
      { h: [50, 70], t: 84, fa: [16, 86], fb: [17, 86], pa: 72, pb: 72, ra: [26.5, -3], rb: [26.5, -3], d: 0.9, hold: 0.5 },
    ],
  },
  bird_dog_swiss: {
    nom: "Bras et jambe opposés sur swiss ball", decor: [{ swiss: [50, 81, 10] }], conseil: "Allongé sur le ballon, mains et pieds au sol : tends un bras et la jambe opposée.",
    poses: [
      { h: [48, 70], t: 100, fa: [20, 86], fb: [21, 86], pa: 72, pb: 72, ha: [74, 90], hb: [75, 90] },
      { h: [48, 70], t: 100, fa: [11, 66], fb: [21, 86], pa: 175, pb: 72, ha: [74, 90], rb: [26.5, -2], d: 0.9, hold: 0.5 },
    ],
  },
  fente_box: {
    nom: "Fente sur box", libres: true, decor: [{ box: [70, 78, 26, 14] }], conseil: "Un grand pas en avant sur la box, descends le genou arrière vers le sol.",
    poses: [
      { h: [50, 52], t: 0, fa: [52, 90], fb: [50, 90], ra: [4, 21] },
      { h: [53, 56], t: 0, fa: [66, 70], fb: [48, 90], ra: [4, 21], d: 0.4, hold: 0 },
      { h: [56, 66], t: 2, fa: [80, 76], fb: [34, 86], pb: 65, ra: [4, 21], d: 0.5 },
    ],
    seq: [0, 1, 2, 1],
  },
  fente_box_inverse: {
    nom: "Fente arrière depuis une box", libres: true, decor: [{ box: [54, 78, 28, 14] }], conseil: "Debout sur la box, recule une jambe jusqu'au sol et descends, puis remonte.",
    poses: [
      { h: [66, 38], t: 0, fa: [68, 76], fb: [66, 76], ra: [4, 21] },
      { h: [60, 46], t: 0, fa: [68, 76], fb: [46, 80], pb: 40, ra: [4, 21], d: 0.4, hold: 0 },
      { h: [54, 58], t: 4, fa: [68, 76], fb: [34, 86], pb: 65, ra: [4, 21], d: 0.5 },
    ],
    seq: [0, 1, 2, 1],
  },
  pompe_rowing: {
    nom: "Pompe avec rowing", objets: [{ haltere: "ha" }, { haltere: "hb" }], conseil: "En planche sur les haltères, tire un haltère vers les côtes sans tourner le bassin, puis l'autre.",
    poses: [
      { ...line([76, 62], [17, 86]), ha: [76, 87], hb: [77, 87], fa: [17, 86], fb: [18, 86], pa: 72, pb: 72 },
      { ...line([76, 62], [17, 86]), ra: [-6, 11], hb: [77, 87], fa: [17, 86], fb: [18, 86], pa: 72, pb: 72, ea: 1, d: 0.6, hold: 0.3 },
      { ...line([76, 62], [17, 86]), ha: [76, 87], rb: [-6, 11], fa: [17, 86], fb: [18, 86], pa: 72, pb: 72, eb: 1, d: 0.6, hold: 0.3 },
    ],
    seq: [0, 1, 0, 2],
  },
  chaise_swiss: {
    nom: "Squat contre le mur sur swiss ball", decor: [{ mur: 26 }], objets: [{ ballon: "dos", r: 8, gros: true }],
    conseil: "Le ballon entre le bas du dos et le mur : descends en le faisant rouler, les genoux au-dessus des chevilles.",
    poses: [
      { h: [45, 54], t: -3, fa: [58, 90], fb: [60, 90], ra: [6, 22], rb: [6, 22] },
      { h: [44, 72], t: -3, fa: [58, 90], fb: [60, 90], ra: [14, 18], rb: [14, 18], d: 1, hold: 0.4 },
    ],
  },
  box_squat: {
    nom: "Box squat", libres: true, decor: [{ box: [30, 72, 20, 20] }], conseil: "Descends jusqu'à t'asseoir sur la box, sans t'y affaler, puis pousse pour te relever.",
    poses: ANIMS.squat.poses.map((p, i) => (i ? { ...p, h: [42, 70] } : p)),
  },
});

Object.assign(ANIMS, {
  developpe_couche_un_bras: derive("developpe_couche", { nom: "Développé couché à un bras", pose: () => ({ rb: [3, 14] }) }),
  curl_incline_alterne: { ...ANIMS.curl_incline, nom: "Curl biceps alterné incliné", poses: [
    ANIMS.curl_incline.poses[0], { ...ANIMS.curl_incline.poses[1], rb: [0, 26.3] }, { ...ANIMS.curl_incline.poses[1], ra: [0, 26.3] }], seq: [0, 1, 0, 2] },
  curl_swiss_alterne: derive("curl_assis_alterne", { nom: "Curl biceps alterné sur swiss ball", decor: ASSIS_SWISS, pose: () => ({ h: [50, 70] }) }),
  triceps_nuque_assis: derive("triceps_nuque", { nom: "Extension des triceps assis au-dessus de la tête", decor: ASSIS_BANC, pose: () => ({ ...SEATED, t: 0 }) }),
  triceps_nuque_swiss: derive("triceps_nuque", { nom: "Extension des triceps sur swiss ball", decor: ASSIS_SWISS, pose: () => ({ ...SEATED, h: [50, 70], t: 0 }) }),
  barre_front_swiss: derive("barre_front", { nom: "Extension des triceps allongé sur swiss ball", decor: [{ swiss: [38, 82, 9.5] }],
    pose: () => ({ h: [62, 71], s: [38, 71], fa: [80, 90], fb: [82, 90] }) }),
  pont_swiss_marche: { ...ANIMS.pont_swiss_pieds, nom: "Pont fessier pieds sur swiss ball en marchant", poses: [
    ANIMS.pont_swiss_pieds.poses[1], { ...ANIMS.pont_swiss_pieds.poses[1], fa: [80, 58], pa: -30, d: 0.6 },
    { ...ANIMS.pont_swiss_pieds.poses[1], fb: [81, 58], pb: -30, d: 0.6 }], seq: [0, 1, 0, 2] },
  pont_tete_swiss: derive("hip_thrust", { nom: "Pont fessier tête sur swiss ball", decor: [{ swiss: [28, 80, 10] }], pose: (p) => ({ s: [30, 69] }) }),
  pont_tete_bosu: derive("pont", { nom: "Pont fessier tête sur Bosu", plus: [{ bosu: [36, 26] }], pose: SUR_BOSU }),
  pont_une_jambe_tete_bosu: derive("pont_une_jambe", { nom: "Pont fessier sur une jambe tête sur Bosu", plus: [{ bosu: [36, 26] }], pose: SUR_BOSU }),
  pont_une_jambe_banc: derive("pont_une_jambe", { nom: "Pont fessier sur une jambe pied sur un banc", plus: [{ banc: [70, 76, 22, 16] }], pose: () => ({ fa: [78, 74], pa: 0 }) }),
  pont_une_jambe_bosu: derive("pont_une_jambe", { nom: "Pont fessier sur une jambe pied sur Bosu", plus: [{ bosu: [78, 22] }], pose: () => ({ fa: [77, 83], pa: 0 }) }),
  pont_une_jambe_rouleau: derive("pont_une_jambe", { nom: "Pont fessier sur une jambe pied sur un rouleau", plus: [{ rouleau: [78] }], pose: () => ({ fa: [77, 82], pa: 0 }) }),
  pont_une_jambe_medecine: derive("pont_une_jambe", { nom: "Pont fessier sur une jambe pied sur un médecine-ball", plus: [{ medball: [78] }], pose: () => ({ fa: [77, 81], pa: 0 }) }),
  leg_curl_ballon_une_jambe: derive("leg_curl_ballon", { nom: "Pont et leg curl sur swiss ball, sur une jambe", pose: (p, i) => ({ fb: i ? [60, 37] : [58, 44], pb: -80 }) }),
  leg_curl_glisse_une_jambe: derive("leg_curl_glisse", { nom: "Leg curl glissé sur une jambe", pose: (p, i) => ({ fb: i ? [60, 36] : [57, 49], pb: -80 }) }),
  extension_lombaire_une_jambe: derive("extensions_lombaires", { nom: "Extension lombaire sur une jambe", pose: () => ({ fb: [16, 78], pb: 170 }) }),
  kb_swing_un_bras: derive("kb_swing", { nom: "Swing à un bras", pose: (p, i) => ({ rb: i ? [4, 21] : [-4, 22] }) }),
  tirage_un_bras: derive("tirage_elastique", { nom: "Rowing à un bras", pose: () => ({ rb: [4, 21] }) }),
  good_morning_une_jambe: derive("good_morning", { nom: "Good morning sur une jambe", pose: (p, i) => ({ fb: i ? [12, 52] : [57, 88], pb: i ? 100 : 30 }) }),
  releve_jambe_suspendu_une: derive("releve_jambes_suspendu", { nom: "Relevé d'une jambe suspendu", pose: () => ({ fb: [61, 92], pb: 50 }) }),
  descente_une_jambe: derive("releve_jambes", { nom: "Descente d'une jambe contrôlée", pose: () => ({ fb: [64, 48], pb: -170 }) }),
  mc_banc: { ...ANIMS.mountain_climber, nom: "Mountain climber mains sur un banc", decor: [{ banc: [70, 70, 30, 22] }], poses: climber([78, 45], [30, 87], [78, 70]) },
  mc_swiss: { ...ANIMS.mountain_climber, nom: "Mountain climber mains sur swiss ball", decor: [{ swiss: [79, 81, 10] }], poses: climber([78, 45], [30, 87], [78, 70]) },
  mc_medecine: { ...ANIMS.mountain_climber, nom: "Mountain climber avec médecine-ball", decor: [{ medball: [76] }], poses: climber([76, 57], [20, 86], [76, 82]) },
  mc_bosu: { ...ANIMS.mountain_climber, nom: "Mountain climber pieds sur Bosu", decor: [{ bosu: [24, 26] }], poses: climber([76, 64], [22, 81], [76, 90]) },
  planche_swiss: { ...ANIMS.planche, nom: "Planche sur swiss ball", decor: [{ swiss: [84, 82, 10] }],
    poses: [{ ...line([80, 58], [24, 86]), fa: [24, 86], fb: [25, 86], pa: 80, pb: 80, ha: [92, 72], hb: [93, 72], hold: 3 }] },
  planche_swiss_jambe: { ...ANIMS.planche, nom: "Planche jambe levée sur swiss ball", decor: [{ swiss: [84, 82, 10] }], poses: [
    { ...line([80, 58], [24, 86]), fa: [24, 86], fb: [25, 86], pa: 80, pb: 80, ha: [92, 72], hb: [93, 72] },
    { ...line([80, 58], [24, 86]), fa: [22, 66], fb: [25, 86], pa: 100, pb: 80, ha: [92, 72], hb: [93, 72], d: 0.8, hold: 1.5 }] },
  planche_laterale_swiss: { ...ANIMS.planche_laterale, nom: "Planche latérale sur swiss ball", decor: [{ swiss: [87, 84.5, 7.5] }],
    poses: [{ ...line([80.5, 55], [26, 87]), ...LATERALE, fa: [25, 84.5], fb: [27, 88.3], hb: [91, 75], hold: 3 }] },
  planche_laterale_bosu: { ...ANIMS.planche_laterale, nom: "Planche latérale coude sur Bosu", decor: [{ bosu: [84, 26] }],
    poses: [{ ...line([78, 62.8], [19.5, 86]), ...LATERALE, hb: [87.5, 85], hold: 3 }] },
  planche_laterale_banc: { ...ANIMS.planche_laterale, nom: "Planche latérale pieds sur un banc", decor: [{ banc: [4, 72, 24, 20] }],
    poses: [{ ...line([81.5, 68], [19, 67.5]), ...LATERALE, fa: [18.8, 65.3], fb: [19.3, 69.6], hb: [88, 91], hold: 3 }] },
  planche_laterale_une_jambe: derive("planche_laterale", { nom: "Planche latérale sur une jambe", pose: () => ({ fa: [21, 52] }) }),
  planche_pieds_sureleves_une: derive("planche_pieds_sureleves", { nom: "Planche sur une jambe pieds surélevés", pose: () => ({ fb: [14, 62], pb: 100 }) }),
  pompe_bosu: { ...ANIMS.pompes, nom: "Pompe sur Bosu", decor: [{ bosu: [77, 28] }], poses: pushups([76, 58], [80, 74], [20, 86], [76, 84]) },
  pompe_medecine: { ...ANIMS.pompes, nom: "Pompe avec médecine-ball", decor: [{ medball: [76] }], poses: pushups([76, 57], [80, 73], [20, 86], [76, 83]) },
  pompe_swiss: { ...ANIMS.pompes, nom: "Pompe sur swiss ball", decor: [{ swiss: [78, 82, 10] }], poses: pushups([78, 45], [82, 59], [32, 86], [78, 71]) },
  pompe_pieds_swiss: { ...ANIMS.pompes, nom: "Pompe pieds sur swiss ball", decor: [{ swiss: [20, 82, 10] }], poses: pushups([80, 64], [84, 80], [22, 71], [80, 90], { pa: 80, pb: 80 }) },
  pompe_un_bras: derive("pompes", { nom: "Pompe à un bras", pose: () => ({ hb: undefined, mb: [-10, -5], eb: -1 }) }),
  pompe_un_bras_medecine: derive("pompes", { nom: "Pompe à un bras avec médecine-ball", plus: [{ medball: [77] }], pose: (p, i) => ({ hb: [77, 83] }) }),
  rowing_inverse_banc: { ...ANIMS.rowing_inverse, nom: "Rowing inversé pieds surélevés", decor: [{ barre: [38, 45] }, { banc: [88, 72, 30, 20] }], poses: PIEDS_HAUTS },
  rowing_anneaux_pieds: { ...ANIMS.rowing_anneaux, nom: "Rowing aux anneaux pieds surélevés", decor: [{ banc: [88, 72, 30, 20] }], poses: [
    { ...line([42, 68], [100, 70]), fa: [100, 70], fb: [101, 70], pa: -55, pb: -55, ha: [38, 42], hb: [39, 42] },
    { ...line([46, 50], [100, 70]), fa: [100, 70], fb: [101, 70], pa: -55, pb: -55, ha: [38, 42], hb: [39, 42], d: 0.8, hold: 0.3 }],
    objets: [{ sangle: "ha", de: [38, -8] }, { sangle: "hb", de: [39, -8] }] },
  rowing_inverse_un_bras: derive("rowing_inverse", { nom: "Rowing inversé à un bras", pose: () => ({ hb: undefined, mb: [-BAS, 3] }) }),
  rowing_une_jambe: derive("rowing_barre", { nom: "Rowing sur une jambe", pose: () => ({ fb: [9, 52], pb: 100 }) }),
  releve_buste_un_bras: derive("releve_buste", { nom: "Relevé de buste complet à un bras", pose: () => ({ ma: [24, 9] }) }),
  squat_un_bras_haut: derive("squat", { nom: "Squat à un bras tendu au-dessus de la tête", libres: false, pose: () => ({ ra: [1, -26.2], rb: [22, 8] }) }),
  pistol_banc: derive("pistol", { nom: "Squat sur une jambe sur banc", plus: [{ banc: [34, 72, 22, 20] }] }),
  wall_ball: derive("thruster", { nom: "Wall ball", decor: [{ mur: 106 }], objets: [{ ballon: "mains", r: 4.6, dy: -2 }],
    pose: (p, i) => (i ? { ra: [8, -25], rb: [8, -25] } : { ra: [8, 3], rb: [8, 3] }) }),
  burpee_barre: derive("burpee", { nom: "Burpee à la barre", plus: [{ plaque: [92] }] }),
  burpee_un_bras: derive("burpee", { nom: "Burpee à un bras", pose: (p) => ({ hb: undefined, rb: undefined, mb: [-10, -5], eb: -1 }) }),
  dips_anneaux: derive("dips_barres", { nom: "Dips aux anneaux", decor: [], objets: [{ sangle: "ha", de: [60, -8] }, { sangle: "hb", de: [61, -8] }] }),
  dips_une_jambe: derive("dips", { nom: "Dips sur une jambe", pose: (p, i) => ({ fb: i ? [84, 70] : [84, 60], pb: -40 }) }),
  crunch_inverse_une_jambe: derive("crunch_inverse", { nom: "Crunch inversé sur une jambe", pose: () => ({ fb: [100, 87], pb: -80 }) }),
  crunch_inverse_banc: {
    nom: "Crunch inversé sur banc", decor: [{ banc: [24, 70, 50, 22] }], charges: ANIMS.crunch_inverse.charges,
    conseil: "Allongé sur le banc, les mains tiennent le banc derrière la tête : enroule le bassin pour amener les genoux vers la poitrine.",
    poses: [
      { h: [58, 66], s: [34, 66], ha: [25, 69], hb: [26, 69], fa: [80, 50], fb: [82, 50] },
      { h: [58, 62], s: [34, 66], n: 14, ha: [25, 69], hb: [26, 69], fa: [66, 38], fb: [68, 38], d: 0.8, hold: 0.2 },
    ],
  },
  // la tête en haut du banc incliné : les jambes montent contre la pente, c'est plus dur
  crunch_inverse_incline: {
    nom: "Crunch inversé incliné", charges: ANIMS.crunch_inverse.charges,
    decor: [{ banc: [18, 62, 8, 30] }, { banc: [66, 80, 12, 12] }, { incline: [[18, 58], [78, 80], [78, 84], [18, 62]] }],
    conseil: "La tête en haut du banc incliné, les mains tiennent le banc : enroule le bassin pour monter les genoux vers la poitrine.",
    poses: [
      { h: [54.5, 67], s: [32, 58.5], ha: [21, 57], hb: [22, 57], fa: [78, 50], fb: [80, 50] },
      { h: [55, 62], s: [32, 58.5], n: 14, ha: [21, 57], hb: [22, 57], fa: [64, 36], fb: [66, 36], d: 0.8, hold: 0.2 },
    ],
  },
  rowing_inverse_swiss: { ...ANIMS.rowing_inverse, nom: "Rowing inversé pieds sur swiss ball",
    decor: [{ barre: [38, 45] }, { swiss: [101, 81, 10] }], poses: PIEDS_HAUTS },
  rollout_swiss: derive("roue_abdos", { nom: "Rollout sur swiss ball", objets: [{ ballon: "mains", r: 9, dy: 9, gros: true }],
    pose: (p, i) => (i ? { ha: [98, 74], hb: [99, 74] } : { ha: [70, 74], hb: [71, 74] }) }),
});

// Les charges : où vont les mains quand elles tiennent (libres), et ce qu'on dessine.
const HAUT = { ra: [1, -26.2], rb: [1, -26.2] };
const PORTS = {
  halteres: { ra: [1.5, 26.4], rb: [1.5, 26.4] }, barre: { ra: [-3, -1], rb: [-3, -1], ea: 1, eb: 1 }, kb: { ra: [9, 6], rb: [9, 6], ea: 1, eb: 1 },
  // bras tendus au-dessus de la tête (fente, squat « overhead »), la barre posée devant les épaules (squat avant)
  haut: HAUT, halteres_haut: HAUT, barre_haut: HAUT, barre_avant: { ra: [7, 1], rb: [7, 1], ea: 1, eb: 1 },
};
PORTS.haltere = PORTS.halteres;
PORTS.medecine = PORTS.kb;
PORTS.medecine_haut = HAUT;
PORTS.elastique = { ra: [6, 1], rb: [6, 1], ea: 1, eb: 1 };  // les mains aux épaules, l'élastique sous les pieds
const OBJETS = {
  halteres: [{ haltere: "ha" }, { haltere: "hb" }], halteres_haut: [{ haltere: "ha" }, { haltere: "hb" }],
  kb: [{ kb: "ha" }], barre_haut: [{ disque: "mains" }], barre_avant: [{ disque: "mains" }],
  // un seul haltère, dans la main proche ; le médecine-ball dans les mains
  haltere: [{ haltere: "ha" }], medecine: [{ ballon: "mains", r: 4.6 }], medecine_haut: [{ ballon: "mains", r: 4.6, dy: -3 }],
  // l'élastique, par défaut sous les pieds et dans les mains (curl, squat, élévations…)
  elastique: [{ elastique: "ha", de: "fa" }, { elastique: "hb", de: "fb" }],
};
// Avec une charge, ce que tient la silhouette change : haltères, barre, câble ou élastique de l'animation de base
// laissent la place à ceux de la charge (un rowing « avec kettlebell » ne garde pas son haltère).
const REMPLACES = new Set(["haltere", "kb", "disque", "cable", "poignee", "elastique", "roue", "bande"]);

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
    const added = a.charges?.[charge] || (charge === "poulie" ? [{ cable: a.poulie?.vers || "mains", de: a.poulie?.de || [110, 50] }]
      : OBJETS[charge] || (charge === "barre" ? [{ disque: a.libres ? "nuque" : "mains" }] : []));
    objets = [...objets.filter((o) => !Object.keys(o).some((k) => REMPLACES.has(k))), ...added];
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
  // de face, les hanches tournent avec le buste quand la silhouette est couchée sur le côté
  const lying = face && Math.abs(p.t) > 45;
  const hp = face ? (lying ? { a: [h[0] + rot([-5, 0])[0], h[1] + rot([-5, 0])[1]], b: [h[0] + rot([5, 0])[0], h[1] + rot([5, 0])[1]] }
    : { a: [h[0] - 5, h[1]], b: [h[0] + 5, h[1]] }) : { a: h, b: h };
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
    const arm = reach(sh[side], target, L.bras * (p["u" + side] ?? 1), L.avbras * (p["v" + side] ?? 1), eSign);
    // le pied
    const foot = p["_foot" + side];
    const ankleT = foot.mirror ? mirror(foot.v) : foot.v;
    const kSign = p["k" + side] ?? (face ? (side === "a" ? 1 : -1) : -1);
    const leg = reach(hp[side], ankleT, L.cuisse * (p["c" + side] ?? 1), L.tibia, kSign);
    let pa = p["p" + side] ?? (face ? 160 : 17);
    if (face && side === "b" && !p._pbFixe) pa = 180 - pa;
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
  q._pbFixe = p.pb != null;  // de face, un angle donné pour le pied lointain n'est pas mis en miroir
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
  for (const key of ["ua", "ub", "va", "vb", "ca", "cb"]) if (A[key] != null || B[key] != null) out[key] = lerp(A[key] ?? 1, B[key] ?? 1, k);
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

// La silhouette : chaque segment a sa forme (demi-largeurs devant et derrière, le long du segment, de 0 à 1), pour
// un corps qui ressemble à un corps (mollet, cuisse, fesses, poitrine) plutôt qu'à des traits.
const PROFILS = {
  tronc: { u: [-0.14, 0, 0.2, 0.45, 0.7, 0.88, 1, 1.06], f: [3, 4.8, 4.9, 4.4, 5.6, 5.4, 4, 2.6], b: [4.4, 6.4, 5.4, 4.3, 4.8, 5.2, 4.6, 3] },
  cou: { u: [0, 1], f: [2.1, 2], b: [2.3, 2.1] },
  bras: { u: [0, 0.3, 0.65, 1], f: [3.3, 2.9, 2.5, 1.9], b: [3.5, 3.1, 2.6, 2] },
  avbras: { u: [0, 0.3, 1], f: [2, 2.2, 1.3], b: [2, 2, 1.2] },
  cuisse: { u: [0, 0.3, 0.7, 1], f: [4.4, 4.3, 3.6, 2.8], b: [4.6, 4.2, 3.4, 2.7] },
  tibia: { u: [0, 0.3, 0.6, 1], f: [2.7, 2.3, 1.9, 1.5], b: [2.7, 3.4, 2.6, 1.5] },
  pied: { u: [0, 0.45, 1], f: [1.9, 1.7, 1], b: [1.3, 1.2, 0.9] },
};
// Les muscles et la zone qui les porte : le segment, le côté (devant, derrière, milieu, tout ; dedans et dehors de
// face) et la portion du segment (0 à l'articulation de départ, 1 à l'arrivée).
const ZONES = {
  quadriceps: [["cuisse", "devant", 0.06, 0.92]],
  ischios: [["cuisse", "derriere", 0.1, 0.92]],
  adducteurs: [["cuisse", "milieu", 0.12, 0.6]],
  abducteurs: [["tronc", "milieu", -0.12, 0.12], ["cuisse", "milieu", 0, 0.3]],
  fessiers: [["tronc", "derriere", -0.14, 0.22]],
  mollets: [["tibia", "derriere", 0.06, 0.64]],
  tibias: [["tibia", "devant", 0.06, 0.68]],
  abdos: [["tronc", "devant", 0.06, 0.6]],
  obliques: [["tronc", "milieu", 0.12, 0.62]],
  pectoraux: [["tronc", "devant", 0.64, 0.97]],
  dorsaux: [["tronc", "derriere", 0.42, 0.88]],
  lombaires: [["tronc", "derriere", 0.14, 0.44]],
  trapezes: [["tronc", "derriere", 0.84, 1.06], ["cou", "derriere", 0, 1]],
  epaules: [["bras", "tout", -0.12, 0.32]],
  biceps: [["bras", "devant", 0.24, 0.92]],
  triceps: [["bras", "derriere", 0.22, 0.92]],
  avant_bras: [["avbras", "tout", 0.04, 0.72]],
};
// De face, on voit l'avant des membres (le buste a ses propres zones, plus bas).
const ZONES_FACE = {
  quadriceps: [["cuisse", "milieu", 0.06, 0.9]],
  adducteurs: [["cuisse", "dedans", 0.08, 0.62]],
  abducteurs: [["cuisse", "dehors", 0, 0.34]],
  mollets: [["tibia", "dehors", 0.06, 0.55], ["tibia", "dedans", 0.06, 0.55]],
  tibias: [["tibia", "milieu", 0.08, 0.66]],
  epaules: [["bras", "tout", -0.12, 0.32]],
  biceps: [["bras", "milieu", 0.26, 0.9]],
  avant_bras: [["avbras", "tout", 0.04, 0.72]],
};

function node(tag, attrs, parent) {
  const el = document.createElementNS(NS, tag);
  for (const [k, v] of Object.entries(attrs)) el.setAttribute(k, v);
  parent?.append(el);
  return el;
}

const add = (a, v, k = 1) => [a[0] + v[0] * k, a[1] + v[1] * k];
const unit = (v) => { const n = Math.hypot(v[0], v[1]) || 1; return [v[0] / n, v[1] / n]; };
const f1 = (x) => Math.round(x * 10) / 10;
/** Une forme fermée et lisse qui passe par ces points (Catmull-Rom). */
function smooth(pts) {
  const n = pts.length;
  let d = `M${f1(pts[0][0])},${f1(pts[0][1])}`;
  for (let i = 0; i < n; i++) {
    const p0 = pts[(i - 1 + n) % n], p1 = pts[i], p2 = pts[(i + 1) % n], p3 = pts[(i + 2) % n];
    const c1 = [p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6];
    const c2 = [p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6];
    d += `C${f1(c1[0])},${f1(c1[1])} ${f1(c2[0])},${f1(c2[1])} ${f1(p2[0])},${f1(p2[1])}`;
  }
  return `${d}Z`;
}
function ellipse(c, rx, ry, axis = [0, -1]) {
  const [ux, uy] = unit(axis), side = [-uy, ux];
  return smooth(Array.from({ length: 10 }, (_, i) => {
    const a = (i / 10) * 2 * Math.PI;
    return add(add(c, side, Math.cos(a) * rx), [ux, uy], Math.sin(a) * ry);
  }));
}
function widthAt(prof, key, u) {
  const us = prof.u, ws = prof[key];
  if (u <= us[0]) return ws[0];
  for (let i = 1; i < us.length; i++) {
    if (u <= us[i]) return ws[i - 1] + (ws[i] - ws[i - 1]) * (u - us[i - 1]) / (us[i] - us[i - 1]);
  }
  return ws[ws.length - 1];
}
// Un segment de A à B : sa direction et son côté « devant » (le buste a son devant de l'autre côté du calcul).
function frame(A, B, flip) {
  const d = [B[0] - A[0], B[1] - A[1]];
  const t = unit(d);
  const n = flip ? [-t[1], t[0]] : [t[1], -t[0]];
  return { d, t, n, at: (u, w) => add(add(A, d, u), n, w) };
}
function limbPath(A, B, prof, flip = false) {
  const { t, at } = frame(A, B, flip);
  const us = prof.u, last = us.length - 1;
  const fe = prof.f[last], be = prof.b[last], f0 = prof.f[0], b0 = prof.b[0];
  return smooth([
    ...us.map((u, i) => at(u, prof.f[i])),
    add(at(us[last], (fe - be) / 2), t, (fe + be) / 2 * 0.85),
    ...us.map((u, i) => at(u, -prof.b[i])).reverse(),
    add(at(us[0], (f0 - b0) / 2), t, -(f0 + b0) / 2 * 0.85),
  ]);
}
/** Un vêtement sur une portion d'un segment (u1 à u2), un peu plus large que lui, l'ourlet coupé net. */
function clothPath(A, B, prof, flip, u1, u2, wide = 0.4, flare = 0) {
  const { t, at } = frame(A, B, flip);
  const us = Array.from({ length: 9 }, (_, i) => u1 + (u2 - u1) * i / 8);
  const w = (key, u) => widthAt(prof, key, u) + wide + flare * (u - u1) / (u2 - u1);
  const f = us.map((u) => at(u, w("f", u))), b = us.map((u) => at(u, -w("b", u))).reverse();
  const r = (w("f", u1) + w("b", u1)) / 2, top = add(at(u1, (w("f", u1) - w("b", u1)) / 2), t, -r * 0.8);
  const P = (q) => `${f1(q[0])},${f1(q[1])}`;
  const k1 = add(b[b.length - 1], t, -r * 0.6), k2 = add(f[0], t, -r * 0.6);
  return `M${f.map(P).join("L")}L${b.map(P).join("L")}Q${P(k1)} ${P(top)}Q${P(k2)} ${P(f[0])}Z`;
}
function zonePath(A, B, prof, flip, side, u1, u2) {
  const { at } = frame(A, B, flip);
  const [hi, lo] = { devant: [0.97, -0.12], derriere: [0.12, -0.97], milieu: [0.45, -0.45], tout: [0.97, -0.97] }[side];
  // un fuseau : plus étroit aux deux bouts, comme un muscle
  const steps = 6, ks = Array.from({ length: steps + 1 }, (_, k) => k);
  const u = (k) => u1 + (u2 - u1) * k / steps, e = (k) => 0.45 + 0.55 * Math.sin(Math.PI * k / steps);
  return smooth([...ks.map((k) => at(u(k), hi * e(k) * widthAt(prof, "f", u(k)))), ...ks.reverse().map((k) => at(u(k), lo * e(k) * widthAt(prof, "b", u(k))))]);
}

function drawDecor(svg, anim) {
  const g = node("g", { class: "an-decor" }, svg);
  if (anim.sol) node("line", { x1: 2, y1: SOL, x2: 118, y2: SOL, class: "an-sol" }, g);
  for (const d of anim.decor || []) {
    if (d.banc || d.box) {
      const [x, y, w, hh] = d.banc || d.box;
      node("rect", { x, y, width: w, height: hh, rx: 2, class: d.box ? "an-box" : "an-banc" }, g);
    } else if (d.mur != null) node("line", { x1: d.mur, y1: -8, x2: d.mur, y2: SOL, class: "an-mur" }, g);
    else if (d.barres) {
      node("line", { x1: d.barres[0] - 22, y1: d.barres[1], x2: d.barres[0] + 22, y2: d.barres[1], class: "an-barre" }, g);
      node("line", { x1: d.barres[0] - 18, y1: d.barres[1], x2: d.barres[0] - 18, y2: VIEW[1] + VIEW[3], class: "an-mur" }, g);
      node("line", { x1: d.barres[0] + 18, y1: d.barres[1], x2: d.barres[0] + 18, y2: VIEW[1] + VIEW[3], class: "an-mur" }, g);
    } else if (d.barre) {
      node("line", { x1: d.barre[0] - 16, y1: d.barre[1], x2: d.barre[0] + 16, y2: d.barre[1], class: "an-barre" }, g);
    } else if (d.swiss) node("circle", { cx: d.swiss[0], cy: d.swiss[1], r: d.swiss[2], class: "an-ballon" }, g);
    else if (d.bosu) {
      const [x, w] = d.bosu;
      node("path", { d: `M${x - w / 2},${SOL}Q${x},${SOL - 15} ${x + w / 2},${SOL}Z`, class: "an-ballon" }, g);
    } else if (d.rouleau) node("circle", { cx: d.rouleau[0], cy: SOL - 4, r: 4, class: "an-banc" }, g);
    else if (d.medball) node("circle", { cx: d.medball[0], cy: SOL - 4.6, r: 4.6, class: "an-poids" }, g);
    else if (d.plaque) node("circle", { cx: d.plaque[0], cy: SOL - 8, r: 8, class: "an-disque" }, g);
    else if (d.incline) node("polygon", { points: d.incline.map((pt) => pt.join(",")).join(" "), class: "an-banc" }, g);
    else if (d.ancre) node("rect", { x: d.ancre[0] - 3, y: d.ancre[1] - 3, width: 6, height: 6, rx: 1.5, class: "an-ancre" }, g);
    else if (d.cale) {
      const [x, y, w, hh] = d.cale;
      node("rect", { x, y, width: w, height: hh, rx: 2, class: "an-banc" }, g);
    }
  }
}

// Le dessin d'une silhouette : des chemins créés à la première image, dans l'ordre où on les peint (ce qui est
// derrière d'abord), puis seulement redessinés.
function painter(g) {
  const cache = new Map();
  return (key, cls, d) => {
    let el = cache.get(key);
    if (!el) { el = node("path", { class: cls }, g); cache.set(key, el); }
    el.setAttribute("d", d);
  };
}

/** Les muscles à colorier : { muscle: 2 (surtout) ou 1 (aussi) } ; une liste = les muscles principaux. */
function levels(muscles) {
  if (Array.isArray(muscles)) return Object.fromEntries(muscles.map((m) => [m, 2]));
  return muscles || {};
}

// Une silhouette (et ses objets).
function figure(svg, anim, muscles, cls = "") {
  const lv = levels(muscles);
  const face = anim.vue === "face";
  const back = node("g", { class: "an-objets" }, svg);  // l'élastique, derrière la silhouette
  const g = node("g", { class: `an-fig ${cls}`.trim() }, svg);
  const put = painter(g), putBack = painter(back);
  // les zones d'un segment, les muscles « aussi » d'abord pour que les « surtout » passent par-dessus
  const order = Object.keys(lv).sort((a, b) => lv[a] - lv[b]);
  const zonesOf = (seg) => order.flatMap((m) => ((face ? ZONES_FACE : ZONES)[m] || []).filter((z) => z[0] === seg).map((z) => [m, z]));
  const loin = (far) => (far ? " an-loin" : "");
  // Un membre d'un seul tenant : son contour (toutes ses formes, bordées), puis ses formes sans bord par-dessus. Aucun
  // trait au genou ni au coude : un corps, pas un pantin articulé.
  function shapes(key, far, list) {
    put(`${key}:trait`, "an-trait", list.map(([, d]) => d).join(""));
    list.forEach(([cls, d], i) => put(`${key}:${i}`, `${cls}${loin(far)}`, d));
  }
  function zones(key, seg, A, B, far, center) {
    if (anim.repos && /^(cuisse|tibia)/.test(key) && key.endsWith(anim.repos)) return;   // la jambe qui attend ne travaille pas
    const prof = PROFILS[seg], flip = seg === "tronc" || seg === "cou";
    for (const [m, z] of zonesOf(seg)) {
      const [, side, u1, u2] = z;
      let s = side;
      if (side === "dedans" || side === "dehors") {
        // de face : le côté tourné vers le milieu du corps, ou l'autre
        const { n } = frame(A, B, flip);
        const inward = (center[0] - A[0]) * n[0] + (center[1] - A[1]) * n[1] > 0;
        s = (side === "dedans") === inward ? "devant" : "derriere";
      }
      put(`${key}:${m}:${u1}`, `an-m${lv[m]}${loin(far)}`, zonePath(A, B, prof, flip, s, u1, u2));
    }
  }
  // La chaussure. De profil : le talon, le coup de pied, la pointe (repère : le long de la semelle, vers le sol) ; la
  // semelle est du côté du sol quand le pied est à plat (17° : l'angle d'un pied posé).
  function shoe(l) {
    if (!face) {
      const a = Math.atan2(l.toe[1] - l.ankle[1], l.toe[0] - l.ankle[0]) - 17 * DEG;
      const x = [Math.cos(a), Math.sin(a)], y = [-x[1], x[0]];
      const P = (u, v) => add(add(l.ankle, x, u), y, v);
      return [smooth([P(-2, -2.3), P(0, -2.5), P(1.8, -2.2), P(3.4, -0.9), P(5.6, -0.3), P(6.9, 0.7), P(6.7, 1.7), P(2, 1.8), P(-2.2, 1.8), P(-2.8, 0.4)]),
        smooth([P(6.9, 1.1), P(6.6, 2.1), P(3, 2.1), P(-2.2, 2.1), P(-2.8, 1.2), P(-1, 1.3), P(3, 1.3)])];
    }
    // de face, on voit le bout du pied : posé au sol, il reste droit ; en l'air ou couché, il suit la jambe
    const k = Math.min(1, Math.max(0, (l.ankle[1] - 84) / 4)), shin = unit([l.ankle[0] - l.knee[0], l.ankle[1] - l.knee[1]]);
    const y = unit(lerp2(shin, Math.abs(shin[1]) > 0.45 ? [0, 1] : shin, k)), x = [y[1], -y[0]];
    const out = Math.max(-1, Math.min(1, ((l.toe[0] - l.ankle[0]) * x[0] + (l.toe[1] - l.ankle[1]) * x[1]) / 6)) * 1.5;
    const P = (u, v) => add(add(l.ankle, x, u), y, v);
    return [smooth([P(-1.9, -2.2), P(1.9, -2.2), P(2.4 + out * 0.6, -0.2), P(2.6 + out, 1.4), P(out, 1.9), P(-2.6 + out, 1.4), P(-2.4 + out * 0.6, -0.2)]),
      smooth([P(2.7 + out, 1.1), P(2.5 + out, 2), P(out, 2.2), P(-2.5 + out, 2), P(-2.7 + out, 1.1), P(out, 1.5)])];
  }
  // La main : la paume, les doigts, le pouce. Posée au sol, elle est à plat, vers la tête ; sinon elle suit l'avant-bras.
  function hand(p, l) {
    let fwd = unit([l.hand[0] - l.elbow[0], l.hand[1] - l.elbow[1]]), at = l.hand;
    const floor = anim.sol && l.hand[1] > 87 && Math.abs(fwd[1]) > 0.55;
    if (floor) { fwd = [Math.sign(p.head[0] - p.h[0]) || 1, 0]; at = add(l.hand, [0, 0.6]); }
    const up = floor ? [0, -1] : [fwd[1], -fwd[0]];
    const P = (u, v) => add(add(at, fwd, u), up, v);
    return floor ? smooth([P(-1.5, -0.9), P(-1.5, 1.2), P(0.6, 1.4), P(3, 0.2), P(4.2, -0.5), P(3.6, -1.2), P(1, -1.3)])
      : smooth([P(-1, -1.3), P(-1, 1.3), P(0.4, 1.7), P(1.5, 2.5), P(2.2, 2.1), P(1.9, 1.2), P(3.6, 0.9), P(4, -0.2), P(3.4, -1.3), P(1.2, -1.7)]);
  }
  function limbs(p, side, far, what) {
    const l = p.limbs[side];
    if (what === "jambe") {
      const hip = p.hp[side], [upper, sole] = shoe(l);
      shapes(`jambe${side}`, far, [["an-peau", limbPath(hip, l.knee, PROFILS.cuisse)], ["an-peau", ellipse(l.knee, 2.8, 2.8)],
        ["an-peau", limbPath(l.knee, l.ankle, PROFILS.tibia)], ["an-chaussure", upper], ["an-semelle", sole],
        ["an-bas", clothPath(hip, l.knee, PROFILS.cuisse, false, 0, 0.5, 0.3, 0.5)]]);
      zones(`cuisse${side}`, "cuisse", hip, l.knee, far, p.h);
      zones(`tibia${side}`, "tibia", l.knee, l.ankle, far, p.h);
    } else {
      const s = p.sh[side];
      shapes(`bras${side}`, far, [["an-peau", limbPath(s, l.elbow, PROFILS.bras)], ["an-peau", ellipse(l.elbow, 2, 2)],
        ["an-peau", limbPath(l.elbow, l.hand, PROFILS.avbras)], ["an-peau", hand(p, l)],
        ["an-haut", clothPath(s, l.elbow, PROFILS.bras, false, 0, 0.5, 0.25, 0.5)]]);
      zones(`bras${side}`, "bras", s, l.elbow, far, p.s);
      zones(`avbras${side}`, "avbras", l.elbow, l.hand, far, p.s);
    }
  }
  function head(p) {
    const up = unit([p.head[0] - p.neck[0], p.head[1] - p.neck[1]]), fr = [-up[1], up[0]];
    const P = (f, u) => add(add(p.head, fr, f), up, u);
    const neck = limbPath(add(p.s, up, -1), add(p.neck, up, 2.5), PROFILS.cou, true);
    if (face) {
      shapes("tete", false, [["an-peau", neck], ["an-peau", ellipse(P(-4.7, -0.4), 0.9, 1.3, up) + ellipse(P(4.7, -0.4), 0.9, 1.3, up)],
        ["an-peau", smooth([P(0, 6), P(3.4, 4.7), P(4.6, 1.4), P(4.3, -1.8), P(2.6, -4.7), P(0, -5.8), P(-2.6, -4.7), P(-4.3, -1.8), P(-4.6, 1.4), P(-3.4, 4.7)])],
        ["an-cheveux", smooth([P(0, 6.9), P(3.6, 5.6), P(5.1, 2.2), P(4.7, 0.4), P(3.9, 2.6), P(1.4, 3.5), P(-1.8, 3.3), P(-3.9, 2.6), P(-4.7, 0.4), P(-5.1, 2.2), P(-3.6, 5.6)])]]);
      put("bandeau", "an-bandeau", smooth([P(-5, 2.9), P(-2.4, 3.9), P(0, 4.2), P(2.4, 3.9), P(5, 2.9), P(4.7, 1.7), P(2.3, 2.6), P(0, 2.9), P(-2.3, 2.6), P(-4.7, 1.7)]));
      put("yeux", "an-yeux", ellipse(P(-1.8, -0.1), 0.5, 0.7, up) + ellipse(P(1.8, -0.1), 0.5, 0.7, up));
      put("bouche", "an-bouche", (([a, b, c]) => `M${f1(a[0])},${f1(a[1])}Q${f1(b[0])},${f1(b[1])} ${f1(c[0])},${f1(c[1])}`)([P(-1.2, -3), P(0, -3.8), P(1.2, -3)]));
      return;
    }
    shapes("tete", false, [["an-peau", neck],
      ["an-peau", smooth([P(0.2, 5.9), P(3.2, 4.8), P(4.6, 2.6), P(4.7, 0.9), P(6, -0.9), P(5.1, -1.6), P(5.2, -2.6), P(4.6, -3.3), P(4.5, -4.6), P(2.8, -5.4), P(0.2, -4.3), P(-2.4, -3.6), P(-4.7, -1.6), P(-5, 1.8), P(-3.2, 4.8)])],
      ["an-cheveux", smooth([P(0.2, 6.8), P(3.6, 5.4), P(4.6, 3.3), P(2.6, 3.1), P(0.9, 1.6), P(0.4, -0.4), P(-0.6, 0.7), P(-1.9, 0.5), P(-2.2, -1.6), P(-3.6, -3.6), P(-5.2, -2.2), P(-5.8, 1.4), P(-3.8, 5.3)])],
      ["an-peau", ellipse(P(-0.9, -0.7), 0.95, 1.35, up)]]);
    put("bandeau", "an-bandeau", smooth([P(4.8, 2.9), P(4.9, 1.9), P(1, 2.2), P(-3, 1.4), P(-5.6, 0.2), P(-5.7, 1.5), P(-3, 2.7), P(1, 3.5)]));
    put("yeux", "an-yeux", ellipse(P(3.3, 0.3), 0.45, 0.75, up));
  }
  function torso(p) {
    const { h, s } = p, T = PROFILS.tronc;
    shapes("tronc", false, [["an-bas", limbPath(h, s, { u: [-0.14, 0, 0.14, 0.26], f: [3.2, 5, 5, 4.8], b: [4.6, 6.5, 6, 5.3] }, true)],
      ["an-haut", limbPath(h, s, { u: [0.17, ...T.u.slice(2)], f: [5.2, ...T.f.slice(2)], b: [6.2, 5.9, ...T.b.slice(3)] }, true)]]);
    zones("tronc", "tronc", h, s, false, h);
  }
  function torsoFace(p) {
    const t = Math.atan2(p.s[0] - p.h[0], -(p.s[1] - p.h[1]));
    const rv = [Math.cos(t), Math.sin(t)], uv = [Math.sin(t), -Math.cos(t)];
    const L = (base, x, y) => add(add(base, rv, x), uv, y);
    const mid = (k) => [p.h[0] + (p.s[0] - p.h[0]) * k, p.h[1] + (p.s[1] - p.h[1]) * k];
    shapes("tronc", false, [["an-bas", smooth([L(mid(0.3), -5.7, 0), L(p.h, -7.4, 0), L(p.h, -6, -4.4), L(p.h, 0, -3.8), L(p.h, 6, -4.4), L(p.h, 7.4, 0), L(mid(0.3), 5.7, 0)])],
      ["an-haut", smooth([L(p.s, -2.6, 1.2), L(p.s, -7.4, 0.6), L(p.s, -9.2, -2.4), L(mid(0.72), -7.3, 0), L(mid(0.42), -5.9, 0), L(mid(0.13), -6.7, 0),
        L(mid(0.1), 0, 0), L(mid(0.13), 6.7, 0), L(mid(0.42), 5.9, 0), L(mid(0.72), 7.3, 0), L(p.s, 9.2, -2.4), L(p.s, 7.4, 0.6), L(p.s, 2.6, 1.2), L(p.s, 0, -0.6)])]]);
    const areas = {
      trapezes: () => smooth([L(p.s, -7, -0.6), L(p.s, -2.4, 1.8), L(p.s, 2.4, 1.8), L(p.s, 7, -0.6), L(p.s, 0, -2.4)]),
      pectoraux: () => `${ellipse(L(p.s, -3.8, -4.2), 3.6, 2.8, uv)}${ellipse(L(p.s, 3.8, -4.2), 3.6, 2.8, uv)}`,
      dorsaux: () => `${ellipse(L(mid(0.66), -5.6, 0), 1.8, 4, uv)}${ellipse(L(mid(0.66), 5.6, 0), 1.8, 4, uv)}`,
      obliques: () => `${ellipse(L(mid(0.4), -4.4, 0), 1.6, 4.2, uv)}${ellipse(L(mid(0.4), 4.4, 0), 1.6, 4.2, uv)}`,
      abdos: () => smooth([L(mid(0.4), -2.6, 4.4), L(mid(0.4), 2.6, 4.4), L(mid(0.4), 2.3, -5.4), L(mid(0.4), -2.3, -5.4)]),
    };
    for (const m of order) if (areas[m]) put(`tronc:${m}`, `an-m${lv[m]}`, areas[m]());
  }
  const objets = anim.objets || [];
  return {
    g,
    draw(p) {
      if (face) {
        limbs(p, "a", false, "jambe");
        limbs(p, "b", false, "jambe");
        head(p);
        torsoFace(p);
        limbs(p, "a", false, "bras");
        limbs(p, "b", false, "bras");
      } else {
        limbs(p, "b", true, "bras");
        limbs(p, "b", true, "jambe");
        head(p);
        torso(p);
        limbs(p, "a", false, "jambe");
        // la hanche : le short d'un seul tenant, sans la couture ronde du haut de la cuisse
        put("hanche", "an-bas", ellipse(p.h, 4.1, 4.1));
        limbs(p, "a", false, "bras");
      }
      // la barre sur les épaules : derrière la nuque (vue de profil, on ne voit que le disque)
      const nuque = () => { const dx = p.s[0] - p.h[0], dy = p.s[1] - p.h[1], n = Math.hypot(dx, dy) || 1; return [p.s[0] + dy / n * 3.5 - dx / n * 0.5, p.s[1] - dx / n * 3.5 - dy / n * 0.5]; };
      const where = (key) => Array.isArray(key) ? key : key === "mains" ? lerp2(p.limbs.a.hand, p.limbs.b.hand, 0.5) : key === "h" ? p.h
        : key === "s" ? p.s : key === "nuque" ? nuque() : key === "fa" || key === "fb" ? add(p.limbs[key[1]].ankle, [0, -2])
          : key === "ka" || key === "kb" ? p.limbs[key[1]].knee : key === "ta" ? p.limbs.a.toe
            : key === "dos" ? (() => { const dx = p.s[0] - p.h[0], dy = p.s[1] - p.h[1], n = Math.hypot(dx, dy) || 1;
              return [(p.h[0] + p.s[0]) / 2 + dy / n * 9, (p.h[1] + p.s[1]) / 2 - dx / n * 9]; })()
          : p.limbs[key === "hb" ? "b" : "a"].hand;
      objets.forEach((o, i) => {
        if (o.haltere) {
          const at = where(o.haltere);
          put(`o${i}`, "an-poids", `${ellipse(at, 3.4, 3.4)}`);
        } else if (o.kb) {
          const at = where(o.kb);
          put(`o${i}a`, "an-anse", `M${f1(at[0] - 2.2)},${f1(at[1] + 2.6)}Q${f1(at[0])},${f1(at[1] - 2.4)} ${f1(at[0] + 2.2)},${f1(at[1] + 2.6)}`);
          put(`o${i}`, "an-poids", ellipse([at[0], at[1] + 5.6], 4.6, 4.3));
        } else if (o.bande) {
          put(`o${i}`, "an-bande", ellipse(where(o.bande), 3.6, 2.4, [1, 0]));
        } else if (o.disque && face) {
          // de face, la barre se voit en long (dans les mains, ou sur les épaules), les disques par la tranche
          const ha = o.disque === "mains" ? p.limbs.a.hand : p.sh.a, hb = o.disque === "mains" ? p.limbs.b.hand : p.sh.b;
          const y = o.disque === "mains" ? (ha[1] + hb[1]) / 2 : p.s[1] - 1;
          put(`o${i}`, "an-barre-face", `M${f1(Math.min(ha[0], hb[0]) - 18)},${f1(y)}H${f1(Math.max(ha[0], hb[0]) + 18)}`);
          put(`o${i}a`, "an-poids", [-1, 1].map((k) => { const x = (ha[0] + hb[0]) / 2 + k * (Math.abs(hb[0] - ha[0]) / 2 + 15); return `M${f1(x - 1.6)},${f1(y - 8)}h3.2v16h-3.2Z`; }).join(""));
        } else if (o.ballon) {
          const at = add(where(o.ballon), [o.dx || 0, o.dy || 0]);
          put(`o${i}`, o.gros ? "an-ballon" : "an-poids", ellipse(at, o.r, o.r));
        } else if (o.roue) {
          const at = add(where(o.roue), [0, 4.6]);
          put(`o${i}`, "an-disque", ellipse(at, 4.6, 4.6));
          put(`o${i}a`, "an-poids", ellipse(at, 1.4, 1.4));
        } else if (o.corde) {
          // la corde passe sous les pieds, d'une main à l'autre
          const ha = p.limbs.a.hand, toe = p.limbs.a.toe, heel = p.limbs.b.ankle;
          putBack(`o${i}`, "an-corde", `M${f1(ha[0])},${f1(ha[1])}C${f1(ha[0] + 20)},${f1(ha[1] + 14)} ${f1(toe[0] + 14)},${f1(toe[1] + 4)} ${f1((toe[0] + heel[0]) / 2)},${f1(Math.max(toe[1], heel[1]) + 3)}S${f1(ha[0] - 22)},${f1(ha[1] + 10)} ${f1(ha[0] - 1)},${f1(ha[1])}`);
        } else if (o.sangle) {
          const to = where(o.sangle);
          putBack(`o${i}`, "an-cable", `M${f1(o.de[0])},${f1(o.de[1])}L${f1(to[0])},${f1(to[1])}`);
          put(`o${i}a`, "an-anse", ellipse(to, 2.4, 2.4));
        } else if (o.poignee) {
          put(`o${i}`, "an-poids", ellipse(where(o.poignee), 2.2, 2.2));
        } else if (o.cable) {
          const to = where(o.cable), de = where(o.de);
          putBack(`o${i}`, "an-cable", `M${f1(de[0])},${f1(de[1])}L${f1(to[0])},${f1(to[1])}`);
        } else if (o.disque) {
          const at = add(where(o.disque), [o.dx || 0, o.dy || 0]), r = o.disque === "nuque" ? 6.5 : 8;
          put(`o${i}`, "an-disque", ellipse(at, r, r));
          put(`o${i}a`, "an-poids", ellipse(at, 1.6, 1.6));
        } else if (o.elastique) {
          const to = where(o.elastique), de = where(o.de);
          (typeof o.de === "string" ? put : putBack)(`o${i}`, "an-elastique", `M${f1(de[0])},${f1(de[1])}L${f1(to[0])},${f1(to[1])}`);
        }
      });
    },
  };
}

// Le cadre de l'animation : ce que parcourt la silhouette (et son matériel), avec une marge, aux proportions de la
// scène ; la silhouette remplit la bulle au lieu d'y flotter (un exercice au sol est vu de plus près).
export function fitView(anim, line = timeline(anim)) {
  let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
  const grow = (x, y, r = 0) => { x0 = Math.min(x0, x - r); y0 = Math.min(y0, y - r); x1 = Math.max(x1, x + r); y1 = Math.max(y1, y + r); };
  const held = anim.objets?.length ? 9 : 4;
  for (let k = 0; k < 48; k++) {
    const { pose } = line.at(line.total * k / 48);
    grow(...pose.head, 7.5);
    grow(...pose.h, 7);
    grow(...pose.s, 6);
    for (const side of ["a", "b"]) {
      const l = pose.limbs[side];
      [l.elbow, l.knee, l.ankle, l.toe].forEach((pt) => grow(...pt, 4.5));
      for (const o of anim.objets || []) if (o.ballon === `f${side}`) grow(l.ankle[0] + (o.dx || 0), l.ankle[1] + (o.dy || 0), o.r + 1);
      grow(...l.hand, held);
    }
  }
  for (const d of anim.decor || []) {
    const r = d.banc || d.box || d.cale;
    if (r) { grow(r[0], r[1]); grow(r[0] + r[2], r[1] + r[3]); }
    if (d.barre) grow(d.barre[0], d.barre[1], 4);
    if (d.barres) grow(d.barres[0], d.barres[1], 20);
    if (d.swiss) grow(d.swiss[0], d.swiss[1], d.swiss[2]);
    if (d.bosu) { grow(d.bosu[0] - d.bosu[1] / 2, SOL - 8); grow(d.bosu[0] + d.bosu[1] / 2, SOL); }
    if (d.rouleau || d.medball || d.plaque) grow((d.rouleau || d.medball || d.plaque)[0], SOL - 8, 8);
    if (d.incline) d.incline.forEach((pt) => grow(...pt));
    if (d.ancre) grow(d.ancre[0], d.ancre[1], 4);
    if (d.mur != null) grow(d.mur, (y0 + y1) / 2, 3);
  }
  if (anim.sol) grow((x0 + x1) / 2, SOL + 4);
  let w = x1 - x0 + 8, h = y1 - y0 + 8;
  const ratio = VIEW[2] / VIEW[3];
  if (w / h < ratio) w = h * ratio; else h = w / ratio;
  w = Math.min(VIEW[2], Math.max(78, w));
  h = w / ratio;
  const cx = Math.min(Math.max((x0 + x1) / 2, VIEW[0] + w / 2), VIEW[0] + VIEW[2] - w / 2);
  const cy = Math.min(Math.max((y0 + y1) / 2, VIEW[1] + h / 2), VIEW[1] + VIEW[3] - h / 2);
  return [cx - w / 2, cy - h / 2, w, h].map(f1);
}

const reduced = () => typeof matchMedia === "function" && matchMedia("(prefers-reduced-motion: reduce)").matches;

/** Une pose fixe d'un exercice (l'aperçu des captures, et les tests). */
export function still(host, id, { pose = 0, muscles = [], ghost = null } = {}) {
  const anim = build(id);
  if (!anim) return;
  const line_ = timeline(anim);
  const svg = node("svg", { viewBox: fitView(anim, line_).join(" "), class: "an-svg" });
  host.replaceChildren(svg);
  drawDecor(svg, anim);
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
  const line_ = timeline(anim);
  const vb = fitView(anim, line_);
  const svg = node("svg", { viewBox: vb.join(" "), class: "an-svg", role: "img", "aria-label": `Le mouvement : ${anim.nom}` });
  host.replaceChildren(svg);
  drawDecor(svg, anim);
  // la barre « Tenir » est dessinée pour la scène entière : ramenée en bas du cadre
  const k = vb[2] / VIEW[2];
  const bar = node("g", { class: "an-tenir", visibility: "hidden", transform: `translate(${vb[0]} ${vb[1]}) scale(${f1(k * 100) / 100}) translate(0 ${-VIEW[1]})` }, svg);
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
    if (!host.isConnected) return;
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
// « surtout » (principal) et « aussi » (secondaire) : deux teintes sur la silhouette
const musclesAttr = (entry) => escape(Object.entries(entry.muscles || {}).filter(([, w]) => w > 0).map(([m, w]) => `${m}:${w >= 1 ? 2 : 1}`).join(","));
/** Les attributs d'un élément qui ouvre la bulle d'un exercice du catalogue (vide s'il n'a pas d'animation). */
export function animAttrs(entry) {
  if (!entry?.anim || !build(entry.anim)) return "";
  return `data-anim="${escape(entry.anim)}" data-anim-nom="${escape(entry.nom)}" data-anim-muscles="${musclesAttr(entry)}"${entry.consigne ? ` data-anim-conseil="${escape(entry.consigne)}"` : ""}`;
}
/** La consigne d'un exercice : celle du catalogue (exercices conseillés), sinon celle de son animation. */
export function tipOf(entry) {
  return entry?.consigne || (entry?.anim && build(entry.anim)?.conseil) || "";
}
/** Le petit bouton ▷ d'un exercice (un span dans un autre bouton, un vrai bouton ailleurs). */
export function animButton(entry, { inside = false } = {}) {
  const attrs = animAttrs(entry);
  if (!attrs) return "";
  const label = `Voir le mouvement : ${escape(entry.nom)}`;
  return inside ? `<span class="anim-btn" ${attrs} title="${label}">${icon("play")}</span>`
    : `<button type="button" class="anim-btn" ${attrs} title="${label}" aria-label="${label}">${icon("play")}</button>`;
}

// -------------------------------------------------------------------------------------------- la vignette
// Dans les lignes d'une séance : la pose d'effort figée (la pose de départ en filigrane dessous), les muscles en
// couleur ; d'un coup d'œil on reconnaît l'exercice. Au survol, la vignette fait le mouvement ; un clic ouvre la bulle
// (le mouvement en grand et la consigne), comme le ▷.
/**
 * La vignette d'un exercice (une case vide avec un haltère s'il n'a pas d'animation, pour garder l'alignement).
 * still : une simple image (la frise d'une séance, la fiche imprimée), sans mouvement ni bulle ; nom : son titre.
 */
export function thumbHTML(entry, { still = false, nom = "" } = {}) {
  const ok = Boolean(entry?.anim && build(entry.anim));
  if (still) {
    const title = escape(entry?.nom || nom);
    return ok ? `<an-vignette class="an-thumb an-still" data-still="${escape(entry.anim)}" data-anim-muscles="${musclesAttr(entry)}" title="${title}"></an-vignette>`
      : `<span class="an-thumb an-still an-thumb-vide" title="${title}">${icon("dumbbell")}</span>`;
  }
  return ok ? `<span class="an-thumb" ${animAttrs(entry)} aria-hidden="true"></span>`
    : `<span class="an-thumb an-thumb-vide" aria-hidden="true">${icon("dumbbell")}</span>`;
}
function musclesOf(el) {
  return Object.fromEntries((el.dataset.animMuscles || "").split(",").filter(Boolean).map((x) => {
    const [m, w] = x.split(":");
    return [m, Number(w) || 2];
  }));
}
function freeze(el) {
  const id = el.dataset.anim || el.dataset.still;
  const anim = build(id);
  if (!anim) return;
  still(el, id, { pose: Math.max(...anim.seq), ghost: anim.seq.length > 1 ? anim.seq[0] : null, muscles: musclesOf(el) });
}
let watcher = null;
/**
 * Dessine les vignettes d'un bloc de la page (après l'avoir rempli). lazy : seulement quand elles arrivent à l'écran
 * (les longues listes du catalogue restent rapides à filtrer, lettre après lettre).
 */
export function drawThumbs(root, { lazy = false } = {}) {
  const thumbs = root.querySelectorAll(".an-thumb[data-anim], .an-thumb[data-still]");
  thumbs.forEach(lazy ? lazyFreeze : freeze);
}
function lazyFreeze(el) {
  if (typeof IntersectionObserver !== "function") { freeze(el); return; }
  watcher ??= new IntersectionObserver((seen) => seen.forEach((x) => {
    if (!x.isIntersecting) return;
    watcher.unobserve(x.target);
    freeze(x.target);
  }), { rootMargin: "120px" });
  watcher.observe(el);
}
// La vignette-image se dessine toute seule quand elle arrive à l'écran : là où une page affiche une séance de renfo
// (la frise, le calendrier de l'élève, sa fiche chez le coach), pas besoin d'appeler drawThumbs.
if (typeof customElements !== "undefined" && !customElements.get("an-vignette")) {
  customElements.define("an-vignette", class extends HTMLElement {
    connectedCallback() { if (!this.firstChild) lazyFreeze(this); }
  });
}
const live = { el: null, stop: () => {} };
function playThumb(el) {
  if (live.el === el) return;
  stopThumb();
  live.el = el;
  live.stop = play(el, el.dataset.anim, { muscles: musclesOf(el) });
}
function stopThumb() {
  live.stop();
  if (live.el?.isConnected) freeze(live.el);
  live.el = null;
  live.stop = () => {};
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
  const muscles = musclesOf(from);
  const both = Object.values(muscles).includes(1) && Object.values(muscles).includes(2);
  tip.el.innerHTML = `<div class="anim-stage"></div><b>${escape(from.dataset.animNom || anim.nom)}</b>${conseil ? `<p>${escape(conseil)}</p>` : ""}${both ? `<div class="anim-leg"><span><i class="l2"></i>surtout</span><span><i class="l1"></i>aussi</span></div>` : ""}`;
  // dans une fenêtre (dialog), la bulle doit y être pour passer au-dessus
  (from.closest("dialog") || document.body).append(tip.el);
  tip.stop = play(tip.el.querySelector(".anim-stage"), id, { muscles });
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
    if (!from || e.pointerType === "touch") return;
    // la vignette bouge sur place ; la bulle, c'est le ▷ ou un clic
    if (from.classList.contains("an-thumb")) { playThumb(from); return; }
    if (tip.pinned) return;
    clearTimeout(tip.timer);
    tip.timer = setTimeout(() => show(from), 120);
  });
  document.addEventListener("pointerout", (e) => {
    const from = target(e);
    if (!from || from.contains(e.relatedTarget)) return;
    if (from === live.el) { stopThumb(); return; }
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
