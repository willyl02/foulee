# Foulée — consignes pour Claude Code

Foulée est le hub de données sport et santé d'un club de course à pied (montres Garmin d'abord, Withings, Strava,
calendrier) : **Foulée en ligne** (app.foulee-coach.com), le **relais** (comptes, coachs, élèves, Garmin) et le
**site vitrine**, servis par une même appli FastAPI sur une VM Oracle Cloud derrière un tunnel Cloudflare. La
**version installée** (Windows, Mac) n'est plus suivie depuis la 0.8.6 : on n'y ajoute plus rien.

Le README est la documentation de référence (installation, fonctions, publication, dépannage) ; le CHANGELOG, l'histoire
des versions. Lis la partie du README qui touche à ce que tu modifies.

## Langue et style

- **Tout en français** : réponses, interface, messages d'erreur, commentaires, docstrings, messages de commit, CHANGELOG.
  Les identifiants du code restent en anglais (`def merge_sites`), sauf les clés de réglages et de JSON déjà en français
  (`sites_externes`, `actif`, `onglet`) : garde leur langue.
- Un ton simple, tutoiement, sans jargon dans tout ce que voit un membre du club.
- Des commentaires qui disent **pourquoi**, pas ce que fait la ligne.
- Dans l'interface : une question passe par `fenetres.js` (jamais `window.confirm`), une erreur par `toast(texte, { error: true })`,
  un nom par `F.de` / `F.que` (« d'Alex ») et un nombre par `F.count` (« 1 séance », « 3 séances ») ; une page où l'on peut
  perdre du travail le dit à `garde.js` ; un formulaire qui se redessine passe par `focus.js`, pour garder le champ où l'on
  tape. `tests/test_js_pieges.py` en vérifie une partie.
- Python ≥ 3.12, `uv` pour tout (`uv run --frozen …`) ; JavaScript en modules ES sans framework ni étape de build
  (`foulee/static/js/*.js`), CSS dans `foulee/static/css/`.

## Plan du code

| Où | Quoi |
|---|---|
| `foulee/enligne.py` | Foulée en ligne : connexion, inscription (code + e-mail vérifié), mot de passe oublié, montre du compte, synchro automatique, lancement du serveur |
| `foulee/enligne_*.py` | Autour : `_compte` (la session, l'espace du compte), `_pages` (HTML des pages sans connexion), `_club` (réglages du club diffusés), `_accueil` (la demande au coach et « À compléter » sur l'accueil), `_recap` (l'e-mail du dimanche), `_retours` (« Un bug, une idée ? »), `_push` (les appareils à avertir), `_drive` (relier le Google Drive de l'administrateur), `_admin` (la page `/admin`), `_admin_api` (`/api/en-ligne/admin/...`), `_admin_code` (le code par e-mail pour y entrer), `_donnees` (« Télécharger mes données »), `_depart` (« Supprimer mon compte », avec `relais/departs.py`) |
| `foulee/web.py` | L'entrée de l'interface, commune à la version en ligne et à la version installée : contrôle des requêtes, profil visé |
| `foulee/api/` | L'API de l'interface (`/api/...`), par sujet : `tableau`, `profils`, `machine`, `services`, `coachs` ; `commun.py` pour ce qu'elles partagent. Une nouvelle adresse va dans la partie de son sujet, et se classe dans `tests/test_enligne.py` |
| `foulee/francais.py`, `foulee/saisie.py` | L'élision et les espaces insécables des textes écrits en Python ; une demande mal remplie : la réponse en français |
| `foulee/statique.py`, `foulee/reseau.py` | Le cache des fichiers de l'interface ; les adresses données par les membres (Internet seulement) |
| `foulee/relais/` | Le relais : `store.py` (base `relais.db`, schéma et migrations), `service.py` (réglages du service), `espaces.py` (un espace par compte), `club.py` et `attention.py` (« Mes élèves », « à voir d'abord »), `garmin.py` / `garmin_recus.py` (appli Garmin du club, données reçues), `notifs.py` et `push.py` (« M'avertir sur ce téléphone »), `courriel.py`, `hotes.py` (aiguillage relais./app./www.), `supervision.py`, `presence.py` (qui se sert de Foulée en ce moment : la mise à jour attend que ce soit fini), `sauvegarde.py`, `copies.py` (la copie chiffrée de chaque nuit, avec `drive.py` pour Google et `cadenas.py` pour le chiffrement ; `foulee/cli_drive.py` pour les commandes), `commandes.py` |
| `foulee/parcours/`, `foulee/api/parcours.py`, `static/js/parcours*.js` | Le générateur de parcours : `moteur.py` (BRouter, un programme à part, sur le serveur), `generateur.py` (composer), `croisement.py` (croiser les boucles trouvées) et `jugement.py` (noter, choisir), `voies.py`, `zones.py`, `fraicheur.py`, `mes_parcours.py` ; autour : `calage.py` (la séance), `allure.py` (la pente), `prets.py` (la veille), `variantes.py`, `importer.py`, `passages.py`, `alentours.py` (OpenStreetMap) et `explorer.py` (la carte de chaleur : ses vraies traces, et les chemins jamais pris) |
| `foulee/garmin/`, `foulee/withings/`, `foulee/strava/` | Les clients des services (le vrai Garmin : 0,4 s de politesse entre deux appels) |
| `foulee/coros/`, `foulee/relais/coros.py`, `foulee/relais/montres.py`, `foulee/cli_coros.py` | Les montres COROS : l'accès et la lecture des réponses, la liaison et les envois ; `montres.py` : qui a quelle marque, le seul par où passe un envoi ; `foulee relais coros verifier` : ce que Foulée comprend d'un vrai compte |
| `foulee/db.py`, `foulee/sync.py`, `foulee/metrics.py` | La base de chaque membre, la synchro, le catalogue des métriques |
| `foulee/calendrier.py`, `foulee/esquisse.py`, `foulee/appariement.py`, `foulee/etapes.py` | Le calendrier relié ; une séance lue dans son texte (ses blocs, et sa durée seulement si elle est écrite) ; quelle séance faite répond à quelle séance prévue ; puis l'allure visée et l'allure courue, étape par étape (`garmin/seances.py` : la séance que la montre a suivie, et son fichier complet repris avec la clé API) |
| `foulee/atelier.py`, `foulee/garmin_training.py`, `foulee/deroule.py` | Une séance composée dans Foulée : gardée, mise au format de Garmin, et son déroulé écrit en commentaire |
| `foulee/mcp_server.py`, `foulee/claude_en_ligne.py` | Le connecteur Claude (outils MCP) |
| `foulee/static/js/` | L'interface : `app.js` (coquille, menu, bandeaux, panne de réseau), `settings-*.js`, `coach-*.js`, `tiles-*.js`, `renfo-blocs.js` (les blocs d'une séance de renfo), `seance-*.js` et `seances-types.js` (l'éditeur de séance : la boîte à outils, le nom qui s'écrit tout seul, annuler et rétablir, les séances toutes faites), `admin-serveur.js` (`/admin` : l'état du serveur, ses courbes, les sauvegardes), `admin-etat.js` (ses textes et ses seuils) et `admin-schema.js` (qui parle à qui), `admin-drive.js` et `cle-secours.js` (la copie sur Google Drive, et sa clé, qui ne quitte pas le navigateur), `montre-coros.js` (la carte « Montre COROS »), `quelle-montre.js` (« Quelle montre as-tu ? » et l'historique chez l'autre marque, dans la mise en route), `relier.js` (partir chez Garmin ou COROS et revenir où l'on était) ; et partout : `fenetres.js` (poser une question), `garde.js` (quitter sans enregistrer), `focus.js` (garder le champ en cours), `bulles.js` (une info-bulle : `data-bulle`) et `explique.js` (le petit « ? » d'un chiffre), `barre.js` (au téléphone : les quatre boutons du bas, le nom de la page en haut), `avertir.js` (les notifications, côté navigateur), `marques.js` (les mots de chaque montre : Garmin ou COROS), `etapes.js` (visé et couru, étape par étape) et `fractions.js` (l'analyse d'une séance, à la couleur des zones), `typographie.js` (les espaces insécables, posées toutes seules, et le petit logo devant « Garmin » et « COROS » : `logos-marques.js`, `css/marques.css`, images dans `static/img/marques/`, jamais redessinées ; `data-sans-logo` pour s'en passer), `format.js` (dates, durées, `F.de` / `F.count`) |
| `foulee/site/` | Le site vitrine (www.), ses images (`scripts/notice/captures_site.py` les refait) et les PDF publiés |
| `docs/notice/`, `docs/presentation-acct/` | La notice et la présentation (HTML → PDF avec `scripts/notice/pdf.py`) |
| `scripts/` | Installation et mise à jour du serveur (`installer-relais.sh`, `mettre-a-jour-serveur.sh`, `maj_serveur.py`), captures (`scripts/notice/`) |
| `tests/` | pytest : un faux Garmin, un faux COROS, un faux Withings, un faux Google, jamais les vrais services |

Données sur le serveur : `/var/lib/foulee` (`relais.db`, `comptes/compte-N/`, `secrets/`, `sauvegardes/`, `maj/etat.json`,
`canal-maj`). Le service tourne sous l'utilisateur `foulee`, `ProtectSystem=strict` : il n'écrit que là.

## Commandes

```bash
uv sync                                                  # installer les dépendances
uv run --frozen pytest -q -p no:cacheprovider            # la suite complète (≈ 2 min 30)
uv run --frozen pytest -q -p no:cacheprovider tests/test_enligne.py -k mot_de_passe   # une partie
uv run --frozen python scripts/notice/demo_en_ligne.py DOSSIER 8798   # Foulée en ligne de démonstration (comptes fictifs)
node --check foulee/static/js/FICHIER.js                 # la syntaxe d'un module JS
```

Pour voir une page de la démo avec Playwright : Chromium avec
`--host-resolver-rules=MAP foulee.test 127.0.0.1, MAP *.foulee.test 127.0.0.1` et `--no-proxy-server`, en retirant les
variables de proxy de l'environnement pour ces requêtes locales seulement. Relance la démo après un changement du HTML
produit en Python (les fichiers de `static/` se relisent seuls).

## Branches, tests, publication

- **On travaille sur `beta`.** `main` est la version stable : on n'y fusionne qu'avec l'accord explicite de William.
- **Jamais de `git push` avant que la suite complète passe.** Un test qui échoue se corrige, il ne se désactive pas.
- Un changement qui ne touche que le serveur en ligne part sur `beta` sans changer de version ni de CHANGELOG.
- **Un réglage ajouté ou changé** (dans « Parcours » ou dans les Réglages) a sa ligne dans les tableaux de la notice
  (`docs/notice/chapitres/16-parcours.html`, `28-tous-les-reglages.html`) : `tests/test_notice.py` le vérifie. Puis refais le PDF.
- **Une version** = le numéro dans `foulee/__init__.py`, `pyproject.toml` et `uv.lock` (même numéro partout), une
  entrée en tête du CHANGELOG, puis sur `main` un commit de fusion « Fusion de beta : Foulée X.Y.Z ».
- Les constructions Windows et Mac (`.github/workflows/windows.yml`) ne se lancent plus qu'à la main (Run workflow).
- Messages de commit en français : une première ligne qui dit ce qui change pour l'utilisateur, puis le détail.
- Le serveur se met à jour seul chaque nuit (canal `beta` ou `stable`) ; à la main :
  `sudo bash /opt/foulee/scripts/mettre-a-jour-serveur.sh` (il prévient si un membre se sert de Foulée à ce moment-là).
- Les commandes usuelles du serveur, expliquées, sont dans `foulee/relais/commandes.py` (et la page `/admin`) : une
  commande ajoutée au rappel SSH (`scripts/motd-relais.sh`) doit aussi y être (un test le vérifie).

## Sécurité — non négociable

- **Aucun secret** dans le code, les tests, les commits, les fichiers du projet ni la conversation : clé API Garmin,
  Client Secret Garmin, secret Withings, Client Secret Strava, jetons, adresse du calendrier, jeton du tunnel
  Cloudflare, sujet ntfy, clé SMTP, code secret Google, mot de passe d'administration. Ils se tapent par William, dans
  les commandes prévues (`foulee relais garmin`, `foulee relais email`, `foulee relais drive`…), et vivent dans
  `/var/lib/foulee/secrets`. Si un message d'erreur en contient un, ne le recopie pas.
- **La clé de secours des copies** (`AGE-SECRET-KEY-1…`) ne vit que chez William : jamais écrite sur le serveur, jamais
  envoyée par la page d'administration, jamais demandée dans la conversation.
- Les tests ne touchent **jamais** au vrai registre, au Gestionnaire d'identification, au Trousseau, à la config de
  Claude Desktop, ni aux vrais services (Garmin, COROS, Withings, Strava, Google) : tout passe par les faux de `tests/conftest.py`.
- **Le dépôt est public.** Rien de personnel dedans : pas de nom de famille, de numéro de licence, de coordonnées
  privées, de prénoms de coachs ou de membres réels, de données réelles d'un membre (captures comprises : noms et
  photos floutés). Les démos et les captures utilisent des comptes fictifs.
- La documentation développeur de Garmin est confidentielle : jamais de PDF ni de zip Garmin dans le dépôt.
- Ne jamais aspirer athle.fr (ni un autre site de la fédération) : on y renvoie par des liens, c'est tout.
- Pas de terminal ni de shell dans la page d'administration (choix de sécurité) : les commandes s'y affichent, à
  copier, et se tapent en SSH.
- Ne contourne pas le proxy réseau de l'environnement.
- Pas de nouvelle adresse e-mail de contact inventée : celle du projet est `CONTACT_EMAIL`.
