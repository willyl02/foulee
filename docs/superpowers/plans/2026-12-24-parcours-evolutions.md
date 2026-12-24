# « Parcours », la suite — plan

**Conception :** `docs/superpowers/specs/2026-12-24-parcours-evolutions.md`. Contraintes : celles du premier plan
(`2026-12-24-parcours.md`), plus : chaque réglage a sa ligne dans la notice (`tests/test_notice.py`) dans le même envoi.

Chaque lot : code, tests, navigateur (démo), suite complète, envoi sur `beta`, tests GitHub verts.

- [x] **Lot 1 — les réglages** (1, 2, 4, 5, 6, 7, 8, 10)
  `voies.py` (sol et traits), `foulee.brf` (coûts), `moteur.py` (traits, murs), `generateur.py` + `jugement.py` (notes,
  constats), `conditions.py`, `recettes.py`, `page.py`, `api/parcours.py` ; `parcours-panneau.js`.
- [ ] **Lot 2 — la séance** (14, 11, 12)
  `allure.py` (facteur de pente, plan d'allure), `calage.py` (blocs sur le tracé), `prets.py` (la veille).
- [ ] **Lot 3 — autour d'un parcours** (13, 15, 16)
  `importer.py` (GPX, sortie), `passages.py`, « Celui-là, mais… ».
- [ ] **Lot 4 — les alentours** (17, 20, vignes)
  `alentours.py` (Overpass), `explorer.py`.
- [ ] **Lot 5 — notice, aide, confidentialité, captures, PDF**

## Décisions prises en route

