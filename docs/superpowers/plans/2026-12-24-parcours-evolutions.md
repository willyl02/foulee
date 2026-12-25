# « Parcours », la suite — plan

**Conception :** `docs/superpowers/specs/2026-12-24-parcours-evolutions.md`. Contraintes : celles du premier plan
(`2026-12-24-parcours.md`), plus : chaque réglage a sa ligne dans la notice (`tests/test_notice.py`) dans le même envoi.

Chaque lot : code, tests, navigateur (démo), suite complète, envoi sur `beta`, tests GitHub verts.

- [x] **Lot 1 — les réglages** (1, 2, 4, 5, 6, 7, 8, 10)
  `voies.py` (sol et traits), `foulee.brf` (coûts), `moteur.py` (traits, murs), `generateur.py` + `jugement.py` (notes,
  constats), `conditions.py`, `recettes.py`, `page.py`, `api/parcours.py` ; `parcours-panneau.js`.
- [x] **Lot 2 — la séance** (14, 11, 12)
  `allure.py` (facteur de pente, plan d'allure), `calage.py` (blocs sur le tracé), `prets.py` (la veille).
- [x] **Lot 3 — autour d'un parcours** (13, 15, 16)
  `importer.py` (GPX, sortie), `passages.py`, `variantes.py` (« Celui-là, mais… »).
- [x] **Lot 4 — les alentours** (17, 20, vignes)
  `alentours.py` (Overpass), `explorer.py`.
- [x] **Lot 5 — notice, aide, confidentialité, captures, PDF**

## Décisions prises en route

- **Lot 1.** BRouter ne rend que les balises dont son profil se sert : « En forêt », « Bord de l'eau »… ne se vérifient donc pas en
  lisant la carte de l'extérieur. Si la carte du serveur n'en sait rien, la page le dit, et l'envie ne change rien.
- **Lot 2.** Une boucle se court dans le sens où les efforts tombent le mieux ; un parcours de A vers B, jamais à l'envers.
- **Lot 2.** Échauffement ou retour au calme absents du calendrier : proposés (20 et 10 minutes) dans des champs à corriger,
  jamais dans le dos du coureur.
- **Lot 2.** Les parcours de la veille demandent une zone enregistrée, et se cherchent un compte après l'autre, à leur tour parmi
  les recherches du serveur. Une séance changée depuis est refaite ; une séance qui a son parcours, non.
- **Lot 2.** Deux tracés se comparent au mètre près (cinq décimales) : un parcours revenu de la page se reconnaît.
- **Lot 3.** « Celui-là, mais… » garde ce qu'on n'a pas demandé de changer (la part de chemin, le relief), et le parcours de
  départ reste en tête de liste pour comparer. Il ne remplace pas les réglages retenus de la page.
- **Lot 3.** Un tracé importé se pose sur les voies de la carte bout par bout ; là où elle n'en a pas, il reste tel quel, au sol
  inconnu : jamais un chemin inventé.
- **Lot 3.** Le plan d'allure ne prend le temps visé d'une course que si le parcours a sa distance (à 5 % près) ; sinon il le dit.
- **Lot 3.** Un passage compte à partir de 85 % du parcours couru, et son temps est celui du parcours seul, pauses retirées.
- **Lot 4.** Le serveur Overpass principal (overpass-api.de) est réservé à la communauté qui fait la carte : on interroge
  Private.coffee, ouvert à tous les projets, puis dresel.systems. Un carreau à la fois, gardé 90 jours, commun à tous les comptes.
- **Lot 4.** Croiser un chemin n'est pas le courir : moins de 130 m d'affilée ne comptent pas. Les impasses comptent dans la part
  de chemins courus, mais « Un parcours qui en découvre » n'y va pas : une boucle ne fait pas demi-tour.
- **Lot 4.** Pour découvrir, la part de chemin ne compte plus : ce qui reste à courir est ce qu'il est.
- **Lot 4.** Les vignes et les vergers sortent de la « forêt » après coup, dans les mesures et le choix ; le moteur, lui, ne sait
  pas les distinguer.
- **Lot 5.** « Sans carrefour » veut dire : ni feu, ni passage piéton, ni passage à niveau, ni grand axe à traverser, même protégé.
- **Lot 5.** La veille au soir, personne n'est là pour toucher « Accepter 32 % » : quand la zone ne tient pas ses réglages, Foulée
  complète jusqu'à trois parcours avec ce qui s'en approche, le dit, et ne touche pas à ses réglages.
- **Lot 5.** Sur « Explorer », seul le parcours choisi reste dessiné : le vert et le violet doivent se lire.
