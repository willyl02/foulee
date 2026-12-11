---
description: Vérifier, committer et pousser le travail en cours sur beta
---
Pousse le travail en cours sur la branche `beta`, dans cet ordre :

1. Vérifie que tu es sur `beta` (`git branch --show-current`) ; sinon, arrête-toi et dis-le.
2. Relis `git diff` : aucun secret, aucune donnée personnelle (nom de famille, licence, membre réel), aucun fichier de
   documentation Garmin. S'il y en a, arrête-toi et dis-le.
3. Lance la suite complète (`uv run --frozen pytest -q -p no:cacheprovider`). Si un test échoue, corrige d'abord.
4. Commit en français (une première ligne qui dit ce qui change pour l'utilisateur, puis le détail), sans changer la
   version ni le CHANGELOG sauf si on prépare une version.
5. `git push origin beta`.

Termine par une phrase : ce qui est parti, et la commande de mise à jour du serveur
(`sudo bash /opt/foulee/scripts/mettre-a-jour-serveur.sh`). $ARGUMENTS
