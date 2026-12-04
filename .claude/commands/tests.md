---
description: Lancer la suite complète des tests et résumer le résultat
---
Lance la suite complète : `uv run --frozen pytest -q -p no:cacheprovider`.

Réponds en français, en une ou deux phrases : le nombre de tests passés et la durée. Si un test échoue, donne son nom,
l'erreur en clair et sa cause probable (lis le test et le code concerné) ; propose une correction sans désactiver le
test. $ARGUMENTS
