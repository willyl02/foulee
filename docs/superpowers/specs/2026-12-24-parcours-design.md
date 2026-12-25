# Le générateur de parcours — conception

État : écrit et **validé par William** le 24 décembre 2026. Plan : `docs/superpowers/plans/2026-12-24-parcours.md`.

## Pourquoi

Courir souvent les mêmes boucles finit par lasser. Les générateurs automatiques emmènent dans des coins où on n'a pas
envie d'aller ; alors on trace à la main, en restant dans un secteur qu'on aime et qui est déjà riche en parcours.
Foulée fait pareil, tout seul : **il ne cherche que dans la zone du coureur**, et la nouveauté vient des
**combinaisons** de chemins, pas de lieux inconnus.

Réussi si : aucune proposition ne sort de la zone ; sur six, on en courrait au moins quatre ; deux recherches de suite
diffèrent ; la distance tombe à 5 % près ; les premières propositions arrivent en moins de 15 s.

Raté si, même quand ça « marche » : il sort de la zone sans demander, il baisse une exigence sans le dire, il invente le
type de sol, il faut remplir quinze champs, il envoie sur une grande route.

## Ce que voit le coureur

Maquettes (carte et chiffres inventés) : [ordinateur](2026-12-24-parcours/ordinateur.png),
[téléphone](2026-12-24-parcours/telephone.png).

**Zones.** La première est dessinée d'office, d'après les endroits vus au moins deux fois en un an ; on la corrige en
tirant ses coins. Sans tracé (nouveau membre) : poser les coins, ou un cercle autour du départ. Plusieurs zones, chacune
avec un nom et un départ habituel. Dedans, on peut dessiner des secteurs interdits ; « Ne plus passer ici » retire un
morceau de chemin (liste consultable, chaque retrait s'annule).

**Réglages visibles**, remplis avec la dernière recherche : zone ; départ (ma position, une adresse, un point) ; boucle
ou A → B ; distance, ou temps + allure ; route / mixte / trail ; part de chemin (10 / 50 / 80 % selon le terrain) ;
dénivelé en cinq crans.
**Plus d'options** : passer par des lieux ; direction de départ ; D+ visé en mètres ; éviter les grands axes (coché) ;
accepter les passages en double (décoché) ; reprendre la durée ou la distance d'une séance prévue.

- Distance = temps ÷ allure **réelle** (jamais l'allure ajustée à la pente). Allure proposée : la médiane des dix
  dernières sorties du même terrain.
- Les cinq crans de dénivelé sont relatifs à la zone (quantiles du D+ par km des boucles trouvées) ; les mètres
  s'affichent toujours.

**Propositions.** Six à la fois : distance, D+, part de chemin, temps à l'allure choisie, **fraîcheur** (part du parcours
pas prise depuis trois mois), profil d'altitude. « Encore » en donne six autres, jamais celles déjà montrées. Sol inconnu
de la carte : écrit « sol inconnu ».

**Impossible ?** Une phrase dit ce qui bloque et le mieux trouvé (« Dans cette zone, je ne trouve pas 15 km avec 80 % de
chemin. Le mieux : 55 %. »), avec « Accepter 55 % » et « Agrandir la zone ».

**À la main.** Tracer point par point en suivant les chemins ; tirer le tracé pour le déplacer ; ajouter, enlever,
annuler, rétablir ; ligne droite hors carte ; rentrer par un autre chemin ou le même ; inverser le sens. Mêmes outils
pour retoucher une proposition. À la main, sortir de la zone est permis.

**Garder.** « Mes parcours » : nom, note, étoile (favori), tri et filtre. Date prévue : si une séance de course existe
déjà ce jour-là, on propose de lui attacher le parcours ; sinon, une sortie est créée dans le calendrier de Foulée.
Montre : envoi vers Garmin Connect, ou fichier GPX.

**Vie privée.** Zones et parcours restent dans l'espace du membre : ni le coach ni le club ne les voient. Pendant une
recherche, seule l'adresse tapée sort du serveur (géocodage de l'IGN). La page de confidentialité le dira.

**Pas dans cette version** : partage, import de GPX, compteur de passages, hors de France, vélo, guidage au téléphone.

## Les pistes

| Piste | Pour | Contre |
|---|---|---|
| **BRouter sur le serveur** (retenue par William) | gratuit, sans quota, le départ reste chez nous, coût de chaque chemin réglable | un programme Java de plus à tenir |
| GraphHopper sur le serveur | très complet | sans doute plus gourmand en mémoire (non mesuré) |
| Service en ligne | rien à installer | quotas ; les départs des membres partent ailleurs |

Les boucles toutes faites de ces moteurs posent des points sur un cercle, sans regarder ni la zone, ni le D+, ni le sol.
On ne se sert donc de BRouter que pour relier des points ; Foulée compose, vérifie et note.

## Étapes

0. **Essai** : fait le 24 décembre dans l'environnement de développement, avec le vrai moteur et une vraie carte de
   campagne (résultats en tête du plan). Le reste se juge dans la page, ouverte à l'administrateur seul : les boucles dans
   la zone de William, la mémoire et la place prises par la VM, l'écart de D+ avec la montre.
1. **Générateur** : zones, réglages, propositions, Mes parcours, favoris, GPX.
2. **Tracé à la main** et retouches.
3. **Calendrier et montre**.
4. **Notice, aide en ligne, page de confidentialité**.

Ouverture par `PREVIEWS` (`relais/service.py`) : l'administrateur seul (niveau ajouté), puis les testeurs, puis tous.

## Pour construire (choix de Claude, pas de William)

**Moteur.** Service `foulee-parcours` sur 127.0.0.1 seulement, avec son propre utilisateur sans accès à
`/var/lib/foulee`, mémoire plafonnée. Installé par un script à part (`scripts/installer-parcours.sh`), version figée et
somme de contrôle vérifiée ; un serveur sans ce moteur n'affiche pas la page. Les cartes (carrés de 5° × 5°) vivent hors
des données des membres et se rafraîchissent chaque mois. Moteur arrêté : la page le dit, le reste de Foulée continue.
Les commandes ajoutées au rappel SSH vont aussi dans `relais/commandes.py`.

**Découpage.** `foulee/parcours/` : `moteur.py` (appels à BRouter), `zones.py`, `generateur.py`, `mesures.py`,
`mes_parcours.py` ; `foulee/api/parcours.py` ; `static/js/parcours*.js` (Leaflet, fonds de carte déjà là). Le générateur
reçoit le moteur en paramètre : les tests lui donnent un faux moteur sur un petit réseau de chemins inventé.

**Fabriquer les boucles.** Tirer deux à quatre points de passage dans la zone, dans des directions variées ; relier ;
rapprocher ou éloigner les points jusqu'à la bonne distance ; couper les culs-de-sac. Une centaine de boucles essayées par
recherche (150 à 270 appels au moteur, 3 s à l'essai).

**Filtres** (dans l'ordre) : zone (stricte : son contour est donné au moteur comme un mur), secteurs interdits et « ne plus
passer ici », accès privé, distance à 5 % près. **Note** : écart à la part de chemin, écart au D+, fraîcheur, passages en
double, grands axes, demi-tours. **Variété** : on choisit une à une les mieux notées qui partagent moins de la moitié de
leur tracé avec les précédentes, hors du premier kilomètre autour du départ.

**A → B.** Mêmes règles, avec la longueur voulue si elle dépasse le plus court chemin ; plus courte que lui, on le dit.
Un départ ou une arrivée hors de la zone : on demande avant de chercher.

**Fraîcheur.** Les tracés (table `streams`) sont rangés en petites cases avec la date du dernier passage, mises à jour à
chaque nouvelle séance. Seules les séances à tracé détaillé comptent : l'écran le dit s'il y en a peu.

**Sol.** Lu dans OpenStreetMap : le revêtement s'il est écrit, sinon le type de voie (piste, sentier → chemin ; rue,
départementale → route) ; le reste est dit inconnu.
**D+** : altitudes du moteur ; si l'étape 0 montre plus de 15 % d'écart avec la montre, altimétrie de l'IGN pour les six
propositions affichées, et la page de confidentialité le mentionne.

**Recherche.** Lancée par une requête, suivie par une autre (une barre avance, les six arrivent ensemble) ; une à la fois
par compte, deux sur tout le serveur, abandonnée après 30 s avec ce qui a été trouvé.

**Données du membre** (`db.py`, version de schéma suivante) : `parcours_zones`, `parcours` (points, mesures, favori, note,
date prévue, séance attachée, envoi sur la montre), `parcours_evites`, `parcours_cases`.

**Calendrier.** Sortie créée avec l'identifiant `parcours:ID`. Il doit être protégé des relectures du calendrier comme
`coach:` et `plan:` (`NOT_COACH` et les autres endroits de `calendrier.py` qui testent ces préfixes). Les numéros des
séances changent à chaque relecture : une séance attachée se retrouve par sa date et son identifiant stable, sinon son
titre.

**Montre.** Par le relais, avec l'API « Courses » de Garmin (une autre que celle des séances) et l'autorisation du membre.
Renvoyé, un parcours remplace le précédent ; supprimé, il quitte Garmin. Autorisation absente : le lien pour la donner, et
le GPX en attendant.

**Tests.** Aucun vrai service : faux moteur, faux Garmin, faux géocodage. Au moins : rien ne sort de la zone (zone creuse,
zone en deux morceaux, départ au bord), propositions assez différentes, « Encore » sans doublon, phrase juste quand c'est
impossible, date prévue gardée après une relecture du calendrier, zones absentes de ce que reçoit le coach. Nouvelles
adresses classées dans `tests/test_enligne.py`.

## Reste à vérifier sur le serveur

- La taille des cartes, la mémoire et la version de Java sur la VM.
- L'API « Courses » de l'appli Garmin du club (William pense l'avoir cochée).
- Si les boucles plaisent à William dans sa zone.
