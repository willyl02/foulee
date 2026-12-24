# « Parcours », la suite — conception

État : liste **choisie par William** le 24 décembre 2026 (« vas-y, code »). Plan :
`docs/superpowers/plans/2026-12-24-parcours-evolutions.md`. Base : `2026-12-24-parcours-design.md`.

**Retenu** : 1 de nuit · 2 après la pluie · 4 ambiance · 5 du neuf ou tes classiques · 6 type de chemin · 7 pente
maximale · 8 rester près · 10 recettes et lieux · 11 parcours calé sur la séance · 12 parcours déjà prêt · 13 « celui-là,
mais… » · 14 temps juste · 15 refaire une sortie, importer un GPX, parcours de course · 16 mes passages · 17 eau,
toilettes, points de vue · 20 explorer.
**De côté, s'il les redemande** : 3 face au vent · 9 repasser à la maison · 18 avec le club · 19 suivre sur le téléphone.

## La règle : la page ne grossit pas

Le premier jet disait « raté s'il faut remplir quinze champs ». Donc : la séance prévue remonte en tête (c'est elle qui
règle la distance et les blocs) ; une seule rangée de puces, « Envies » ; une ligne de contexte (« Vers 18 h : il fera nuit,
14 mm de pluie en trois jours ») avec un bouton qui coche ce qui va avec ; tout le reste dans « Plus d'options » ; et des
recettes pour ne régler qu'une fois. Aucune durée inventée : un échauffement que le calendrier ne donne pas est un champ
visible, à corriger.

## Ce que la carte dit d'une voie

Le moteur ne montre que les balises citées par son profil (`foulee.brf`) : une balise lue par Foulée doit y servir.
Un tracé porte deux chaînes, un caractère par segment : `sol` (c chemin roulant, **s sentier**, r route, g grand axe,
i inconnu) et `traits` (six oui ou non dans un caractère) :

| Trait | Vrai quand |
|---|---|
| éclairé | `lit` le dit ; sinon une rue habitée, un trottoir, ou une limite à 50 ou moins |
| boueux | voie non revêtue dont rien ne dit qu'elle est stabilisée |
| bruyant | bruit estimé (balises calculées de brouter.de), grand axe, ou route à 70 et plus |
| boisé | forêt estimée à 40 % et plus, **hors vignes et vergers** (la source les range avec la forêt) |
| eau | à moins de 30 m d'une rivière ou d'un étang, sur une bonne part du bout de chemin |
| carrefour | le segment finit sur un passage piéton, un feu, un passage à niveau ou un grand axe à traverser |

Forêt, eau et bruit sont des balises ajoutées par brouter.de : si la carte du serveur ne les a pas, une envie qui en
dépend le dit au lieu de faire semblant.

## Réglages

- **De nuit** : la part éclairée remplace la part de chemin (grisée). Pas de bois. Le mieux trouvé est dit, frontale
  conseillée sous 60 %.
- **Après la pluie** : la part de chemin se cherche sur du stabilisé.
- **Ambiance** : au calme, en forêt, sans les bois, au bord de l'eau (forêt et sans les bois s'excluent).
- **Nouveauté** : cinq crans, de « Mes classiques » à « Que du neuf » ; au milieu, comme avant.
- **Type de chemin** : roulants, peu importe, sentiers.
- **Pente maximale** : mesurée sur 150 m, car le relief de la carte est trop grossier pour moins.
- **Rester près** : un cercle, mur comme la zone.
- **Recettes** : tous les réglages sauf la séance ; le départ et la zone si on le demande. **Lieux** : un nom, un point.
- **Conditions** : jour et heure de la sortie (la séance choisie, sinon aujourd'hui, au meilleur créneau de « Aujourd'hui »),
  nuit d'après le coucher du soleil, pluie des trois derniers jours, chasse les week-ends de septembre à fin février.

## Séance

Les blocs du calendrier deviennent des mètres (allure = % de VMA). Un parcours est noté sur les bouts où tombent les
efforts : plat, roulant, sans carrefour ; l'échauffement bouge d'un quart, et le sens s'inverse si c'est mieux. Une séance
de côtes cherche une montée de la bonne longueur ; la boucle fait l'échauffement et le retour, les montées se font sur place.
**Déjà prêt** : la veille au soir, trois boucles pour la séance du lendemain, avec les derniers réglages et les conditions du jour.

## Temps juste

Le facteur de pente vient des sorties de l'année (allure selon la pente, rapportée à l'allure à plat du jour), mélangé à
une courbe de référence tant qu'il y a peu de mesures. En mode « Temps », c'est ce temps-là qui tombe juste. Il sert aussi au
**plan d'allure** : l'effort égal, kilomètre par kilomètre, pour un temps visé.

## Autour d'un parcours

- **« Celui-là, mais… »** : plus court, plus long, plus plat, plus de chemin, moins de chemin, ailleurs ; l'ancien reste en tête.
- **Refaire une sortie / GPX** : le sol se retrouve en faisant suivre le tracé au moteur ; ce qui ne colle pas reste
  « inconnu ». « C'est ma course » : plan d'allure, et une demande qui lui ressemble (D+ au km, part de chemin).
- **Mes passages** : une sortie compte si elle couvre 85 % du parcours et n'en fait guère plus.

## Carte des alentours

Points d'eau, toilettes, points de vue, cimetières (un robinet, presque toujours) ; vignes et vergers ; voies de la zone (explorer). Pris à Overpass
(OpenStreetMap) par carrés fixes d'environ 5 km, gardés trois mois et communs à tous : le carré demandé ne dit ni qui
court, ni le contour de sa zone. Service muet : tout le reste marche, et la page le dit.
