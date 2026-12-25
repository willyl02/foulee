---
description: Préparer une nouvelle version (bêta ou stable) — usage : /version 0.8.7b1 ou /version 0.8.7
---
Prépare la version **$ARGUMENTS** :

1. Mets le même numéro dans `foulee/__init__.py`, `pyproject.toml` et `uv.lock` (l'entrée `name = "foulee"`).
2. Ajoute en tête du `CHANGELOG.md` une entrée « ## $ARGUMENTS — date du jour » qui résume, pour un membre du club,
   ce qui a changé depuis la version précédente (lis `git log` depuis la dernière étiquette `v…`).
3. Lance la suite complète ; commit « Foulée $ARGUMENTS : … » sur `beta` et pousse.
4. Pour une version **stable** (sans « b ») : **demande l'accord de William** avant de toucher à `main`. Avec son
   accord, fusionne `beta` dans `main` (`git merge --no-ff beta -m "Fusion de beta : Foulée $ARGUMENTS"`), relance la
   suite, pousse `main`, pose l'étiquette `v$ARGUMENTS` dessus (c'est d'elle que part la version suivante ; la construction
   Windows et Mac, qui la posait, ne tourne plus), puis remets `beta` à niveau.
5. Les applications Windows et Mac ne se construisent plus d'elles-mêmes : ne lance `gh workflow run windows.yml` que si
   William le demande.
