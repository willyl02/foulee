# Foulée

Foulée part de ta montre Garmin et te dit l'essentiel : ta forme du matin, la séance que ton coach a prévue avec tes allures,
un parcours pour la courir et, au retour, ce que tu as fait. **Foulée en ligne** s'ouvre sur ton téléphone ou ton
ordinateur, sans rien installer : [app.foulee-coach.com](https://app.foulee-coach.com). C'est gratuit et sans publicité, pour
les coureurs d'un club et leurs coachs.

| Tu veux… | C'est là |
|---|---|
| Voir ce que fait Foulée, en images | le site : [www.foulee-coach.com](https://www.foulee-coach.com) |
| T'en servir | [app.foulee-coach.com](https://app.foulee-coach.com), avec un code de ton coach ou du club |
| Comprendre un écran, un réglage, un calcul | [la notice](https://www.foulee-coach.com/notice.pdf) (PDF) : tout y est |
| Commencer vite | [le guide de l'élève](https://www.foulee-coach.com/guide-eleve.pdf), [le guide du coach](https://www.foulee-coach.com/guide-coach.pdf) |
| Composer une séance, trouver où courir, relier une COROS | [le guide de l'Atelier](https://www.foulee-coach.com/guide-atelier.pdf), [le guide de Parcours](https://www.foulee-coach.com/guide-parcours.pdf), [les montres COROS](https://www.foulee-coach.com/guide-coros.pdf) |
| Présenter Foulée au club | [la présentation](https://www.foulee-coach.com/presentation.pdf) |
| Faire tourner le serveur | plus bas : [Le serveur du club](#le-serveur-du-club) |
| Changer le code | plus bas : [Faire évoluer Foulée](#faire-évoluer-foulée), et `CLAUDE.md` |
| La version à installer (Windows, Mac, serveur à la maison) | [tout en bas](#la-version-installée-plus-suivie) : elle n'est plus suivie depuis la 0.8.6 |

## Les nouveautés de la 1.1 (décembre 2026)

L'essentiel, avec celles de la 1.0.0 et de la 0.9.0, sorties la même semaine ; le reste est dans l'[historique des versions](CHANGELOG.md).

- **Ma séance du jour**, sur l'Accueil : ce que ton coach a prévu, tes allures, ta forme, et le bon créneau selon la météo et
  tes horaires. Le soir, l'allure visée face à celle de chaque répétition.
- **L'Atelier course** : 28 séances toutes faites, une boîte à outils, un nom qui s'écrit tout seul, « Annuler » et
  « Rétablir ». La séance arrive dans le calendrier Garmin avec tout son déroulé.
- **Au téléphone, quatre boutons sous le pouce**, et une seule ligne en haut : la page garde presque tout l'écran.
- **« M'avertir sur ce téléphone »** : une séance ou un message de ton coach arrive en notification, sans autre appli.
- **Des plans d'entraînement** jusqu'à ta course, du 5 km au marathon, que ton coach ou toi réglez au curseur.
- **Des parcours** : des boucles faites pour ta séance, dans la zone que tu dessines, avec les chemins que tu n'as
  pas pris depuis longtemps. Un endroit ne te plaît pas ? Attrape le tracé et tire-le ailleurs. Et « Explorer » pose toutes tes
  sorties sur une seule carte de chaleur.
- **« Quelle montre as-tu ? »** : la mise en route commence par là, et te ramène à la même étape une fois ton compte relié. Garmin,
  ou COROS (tout neuf).
- **« À voir d'abord »**, pour les coachs : qui a besoin d'eux passe devant, avec la raison.
- **Ta semaine, le dimanche**, en cinq lignes par e-mail.
- **« Télécharger mes données »** et **« Supprimer mon compte »**, sans rien demander à personne.
- **L'Atelier renfo** : 726 exercices, leur mouvement en animation, tes charges, et de vraies pauses sur la montre.
- **Le connecteur Claude** : pose tes questions à l'assistant d'Anthropic, il répond avec tes vrais chiffres.

## Le serveur du club

Un seul programme sert trois adresses, selon le nom demandé : **app.** (Foulée en ligne, un espace par compte), **relais.** (les
comptes, les coachs et leurs élèves, ce que Garmin envoie) et **www.** (le site). Il tourne sur une petite machine Ubuntu ou
Debian, derrière un tunnel Cloudflare : aucun port à ouvrir.

```
ta montre ─► Garmin Connect ─► ce que Garmin envoie ─┐
calendrier, Withings (si tu les relies) ─────────────┤
                                                     ▼
ton navigateur ─► Cloudflare ─► le serveur : app., relais., www. ─► une base par compte
                                  │       │       │
        moteur de parcours (à part)   e-mails   notifications du navigateur
```

### Installer le serveur

Sur une machine Ubuntu ou Debian (AMD ou ARM ; par exemple une machine « Always Free » d'Oracle Cloud), en une commande :

```bash
sudo apt update && sudo apt install -y git && sudo git clone -b beta https://github.com/willyl02/foulee /opt/foulee && sudo bash /opt/foulee/scripts/installer-relais.sh
```

Le script installe le service `foulee-relais` (sur `127.0.0.1:8770` seulement), sa mise à jour automatique
chaque nuit vers 4 h 45 (canal `FOULEE_CANAL` de `/etc/default/foulee` : `beta` pendant les essais, puis
`stable`), et crée ton compte d'**administrateur** (tu es aussi coach). Aucun port n'est à ouvrir : un
**tunnel Cloudflare** (Zero Trust → Networks → Tunnels, service HTTP `localhost:8770`) amène le relais sur
ton adresse, par exemple `https://relais.mon-club.com`.

**Le filet de la mise à jour** (`scripts/maj_serveur.py`) : la nuit, seule une version dont les tests ont réussi sur
GitHub s'installe. À la main (`sudo bash /opt/foulee/scripts/mettre-a-jour-serveur.sh`), la commande attend la fin des
tests en cours et refuse une version qui les a ratés ; `--force` passe outre. Elle regarde aussi **qui se sert de
Foulée** (un geste ces cinq dernières minutes, l'administrateur à part : `foulee/relais/presence.py`), car le redémarrage
coupe tout une quinzaine de secondes : s'il y a quelqu'un, elle le dit et te laisse choisir d'attendre, de passer outre ou
d'en rester là (`--attendre` et `--maintenant` répondent d'avance). Celle de la nuit patiente douze minutes, puis remet à la
nuit suivante. Si une étape échoue, ou si le relais ne
répond pas dans la minute qui suit son redémarrage, la version d'avant revient toute seule, et celle qui a échoué est
notée dans `DONNEES/maj/refusee` pour que la nuit suivante ne la reprenne pas.

### Les comptes

- l'administrateur crée les comptes coach sur le serveur (`sudo foulee relais coach`), ou donne un code « coach » (`/admin` → Inscriptions) ;
- un coach se connecte dans Foulée (Réglages → Coach et élèves → « J'ai déjà un compte ») ; une page
  « Mes élèves » s'ajoute à la colonne, où il crée des **codes d'invitation** (une seule fois, 7 jours) ;
- un élève rejoint son coach avec ce code (« J'ai un code d'invitation ») et choisit son identifiant et son
  mot de passe, puis **ce qu'il partage, case par case** (rien ne part avant) ; une page « Mon coach »
  s'ajoute à sa colonne. Il peut quitter le groupe à tout moment : en ligne, il garde son compte et ses données,
  sans coach (« Quitter mon coach » ; pareil si le coach le retire, ou si le compte du coach est supprimé) ; depuis la
  version installée, son compte est effacé du relais ;
- sans coach (« Sans coach »), n'importe qui crée un compte qui sert à une seule chose : envoyer les séances de
  son Atelier dans son calendrier Garmin Connect. Il ne voit rien d'autre sur le relais et ne partage rien ; le
  code d'invitation d'un coach en fait plus tard un compte élève (« J'ai maintenant un coach »). L'administrateur
  peut fermer ces inscriptions (`FOULEE_RELAIS_SOLO=0` dans l'environnement du service) ou en changer le plafond
  (`FOULEE_RELAIS_SOLO_MAX`, 500 par défaut).

### Le coach et ses élèves

**Ce qui va au coach** : seulement l'extrait que l'élève choisit, case par case. Ses séances des 4 dernières semaines en résumé, son
objectif, sa VMA ; et, s'il le veut, son ressenti, le tracé, le sommeil, la VFC, le poids et les zones cardio. Jamais Strava.

**Ce que fait le coach** (page « Mes élèves ») :
- le tableau de bord du groupe : pour chaque élève sa dernière séance, sa semaine jour par jour (fait, manqué,
  prévu), sa charge sur 7 jours, sa VMA, son objectif et le compte à rebours, l'équilibre avant / arrière de
  son renfo et les messages non lus. Rangés **« à voir d'abord »** (`foulee/relais/attention.py`) : ceux qui ont écrit sans être
  lus, noté 8 sur 10 ou plus leur dernière séance, manqué deux séances en 7 jours, rien fait depuis 5 jours, ou dont la
  récupération est basse trois matins de suite, la raison écrite sur leur carte ; un mot du coach, et chacun retrouve sa place.
  Ou par groupe de niveau, ou par nom ;
- la **fiche** d'un élève : sa semaine (son calendrier et les séances proposées, face à ce qu'il a fait,
  semaine après semaine), ses séances des 4 dernières semaines, son objectif et l'allure qui va avec, ses
  objectifs secondaires, l'équilibre avant / arrière de son renfo (rapport, tendance, paire par paire, ce
  que tu peux lui dire, et « Lui en parler » avec un message tout prêt), ses séances proposées, sa forme
  (sommeil, VFC, FC au repos, poids) s'il la partage ;
- ses **zones cardio** telles que réglées dans Garmin Connect (méthode, FC max, au repos, au seuil, bornes des 5
  zones, en général et pour la course) s'il les partage, avec ce qui cloche : pas de zones propres à la course,
  un écart de FC max avec Foulée ;
- son **calendrier**, à la semaine, au mois ou à l'année (des pastilles), avec des flèches pour passer d'une
  période à l'autre : ses séances et les tiennes avec leur esquisse, celles qu'il a faites (un clic les ouvre ; elles ne
  sont partagées que sur quatre semaines), ses courses visées ;
- chaque **séance** en détail : l'**analyse fraction par fraction** (façon intervals.icu : pour chaque tour, son
  temps, son allure, sa FC moyenne, sa zone et la part du tour dans cette zone, à la couleur de cette zone, au-dessus des
  courbes d'allure et de FC), chiffres, tours, renfo, tracé simplifié (sans fond de carte), ce qui était proposé, et un
  **fil** pour en parler ;
- **proposer une séance** à un ou plusieurs élèves, ou à tout un groupe de niveau d'un clic : un déroulé en
  blocs (durée ou distance, ou **« libre (Lap) »** : jusqu'à la touche Lap, sur piste de ligne à ligne ;
  répétitions, % de VMA ou zone de FC, récupération), une boîte à outils pour les poser d'un clic, un titre qui s'écrit
  tout seul (classique ou technique), des séances toutes faites et ses séances types ; chacun la reçoit avec **ses** allures ;
- **en prépa spécifique** : l'étoile d'une carte (ou de la fiche) range l'élève dans une section épinglée en haut de
  « Mes élèves », la course la plus proche d'abord, avec les séances prévues faites et la charge sur 4 semaines. Il passe
  « à voir d'abord » dès 3 jours sans séance. L'élève le lit dans « Mon coach » ; les autres,
  non. Le repère (`eleves_suivi.prepa_par`) ne suit pas l'élève chez un autre coach ;
- **groupes de niveau et bibliothèque** (page « Groupes et séances types ») : des groupes bornés par la VMA (nom,
  VMA mini et maxi, couleur ; ou trois groupes proposés d'après les VMA du groupe), la VMA du **test au club** de
  chaque élève (elle passe avant celle qu'il partage pour le classer), un élève placé à la main s'il le faut ;
  « Mes élèves » se range alors par groupe. La bibliothèque garde ses séances types : les proposer en un clic, les
  modifier, les renommer, les dupliquer, en créer une sans l'envoyer.

**Ce que voit l'élève** (page « Mon coach ») : son calendrier, à la semaine, au mois ou à
l'année (le même que celui de son coach), les séances proposées, bloc par bloc avec ses allures (et dans sa vue « Calendrier », en pointillé bleu,
face à ce qu'il fait), la conversation avec son coach, et ce qu'il partage.

**Sur la montre, sans câble** : sous chaque séance proposée, **« Envoyer sur ma montre »**. La première fois,
Garmin Connect s'ouvre dans une autre fenêtre : l'élève s'y connecte, chez Garmin (Foulée ne voit jamais son
mot de passe), et clique sur « Accepter » ; la séance part aussitôt, les suivantes en un clic. Elle arrive dans
son **calendrier Garmin Connect**, à sa date : chaque bloc devient une étape, les répétitions une boucle, les %
de VMA une fourchette d'allure calculée avec **sa** VMA (± 3 %), la zone de FC une cible de FC. La montre la
récupère à sa synchro. Un exercice de renfo « 10 par jambe » ou « 30 s par côté » devient deux étapes, une par côté, et
la récup vient après les deux. « Renvoyer » la remplace (une séance de l'Atelier ou une semaine de son propre plan aussi,
pour le même jour : table `garmin_envois_perso` du relais) ; une séance modifiée par le coach est renvoyée toute seule,
supprimée elle quitte le calendrier Garmin. La carte « Ta montre Garmin » (page « Mon coach ») dit si le coach
peut envoyer lui-même ses séances sur la montre (oui par défaut) et permet de délier le compte (l'autorisation
est retirée chez Garmin aussi, comme quand on quitte le groupe). Côté coach : une petite montre verte marque les
élèves reliés ; « Envoyer aussi sur leur montre Garmin » (cochée d'office) en proposant une séance, ou le bouton
montre sur la fiche de l'élève.

Comment ça marche : le relais est l'appli « Foulée » inscrite au programme développeur de Garmin (Connect
Developer, Training API, OAuth 2.0 avec PKCE). Elle dépose des séances dans le calendrier ; elle ne garde rien de
la montre sans l'accord du coureur (voir plus bas). Les autorisations des élèves sont gardées **chiffrées** dans la base du relais (la clé est
à part, dans son dossier des secrets). L'administrateur l'active une fois, sur la machine du relais :

```bash
sudo foulee relais garmin
```

(Client ID et Client Secret de l'appli Garmin, le secret ne s'affiche pas ; puis l'adresse publique du relais.
Chez Garmin, l'« OAuth redirect URL » de l'appli est cette adresse suivie de `/garmin/retour`.)

### Foulée en ligne

Le même programme sert trois adresses, selon le nom demandé (le tunnel Cloudflare les amène
toutes sur `localhost:8770`) : `relais.<domaine>` (le relais), `app.<domaine>` (l'interface de Foulée pour chaque
compte du relais, sur son propre espace : `foulee/enligne.py`) et `<domaine>` / `www.<domaine>` (le site public, avec la
politique de confidentialité et les conditions d'utilisation : `foulee/vitrine.py`, pages dans `foulee/site/`). Le
domaine vient de l'adresse publique enregistrée avec l'appli Garmin (ou `FOULEE_DOMAINE`). Un visiteur venu en `http://`
est renvoyé en `https://` (Cloudflare dit par où il est venu) : en http, le navigateur ne garde pas la session, et la page de
connexion revenait sans fin. En ligne : connexion avec
le compte du relais, inscription avec un code (élève ou coach, créé par l'administrateur ou un coach) et une adresse
e-mail confirmée par un code à six chiffres avant la création du compte (table `inscriptions_attente` : mot de passe
en empreinte, 30 minutes, cinq essais par code, cinq codes par heure ; l'adresse devient celle des notifications par
e-mail, activées d'office ; sans service d'envoi sur le relais, le compte se crée tout de suite et l'adresse attend
d'être confirmée dans les réglages), connexion et « Mot de passe oublié » avec l'identifiant ou l'adresse
confirmée (`store.candidates` : la même adresse peut servir à un parent et à son enfant, le mot de passe dit lequel ; les
essais se comptent par compte, quel que soit ce qu'on a tapé), code envoyé à cette adresse, un par compte (table
`mots_de_passe_oublies` ; même réponse que le compte existe ou non, sessions et connexions Claude fermées après
le changement), accord d'un parent par e-mail avant 15 ans, page `/admin` pour l'administrateur. Comme la version installée (sauf Strava, qui
reste réservé à celle-ci) : clé API Garmin facultative (historique, synchro complète), Withings, calendrier, bouton
« Synchroniser » et synchro automatique (trois espaces à la fois) de chaque espace au rythme choisi dans ses Réglages, coach et élèves
(« Mes élèves », « Mon coach », messages, séances sur la montre) et notifications : le compte en ligne est le compte
du relais, son espace y est relié d'office (sans s'en déconnecter : c'est l'affaire de
l'administrateur), et ses appels au relais restent sur la machine. Plusieurs comptes dans un même navigateur (la
famille) : « Ajouter un compte », puis le menu en haut à droite de l'Accueil passe de l'un à l'autre sans mot de
passe, comme les profils de la version installée (cookie « foulee_autres »). La page `/admin` est bâtie comme l'appli :
une colonne de rubriques à gauche (Serveur, Retours, Inscriptions, Club, Fonctions, Bêta et version, Maintenance, Sauvegardes,
Sécurité, Comptes, Commandes) avec « Retour à Foulée », et une rubrique à la fois à droite (`#/comptes` dans l'adresse ; les
anciens liens vers une carte mènent à sa rubrique). Elle règle aussi le service
pour tous (`foulee/relais/service.py`) : ce que diffusent les réglages du club (application partenaire, sites
externes, club, logos ; les sites, logos et infos du club choisis un par un ; chaque partie diffusée ou retirée
à part ; en fusion avec les réglages de chacun ou en les
écrasant ; à tous ou aux comptes choisis, `static/js/admin-club.js`), inscriptions ouvertes ou non,
validation de chaque nouveau compte, durée des codes, codes créés par les coachs, fonctions proposées (clé API
Garmin, Withings, calendrier, connecteur Claude, parcours), synchro automatique et délai minimal, annonce du club en haut de l'Accueil,
maintenance (seul l'administrateur entre ; la réception Garmin continue), et montre l'état du serveur, les comptes
en liste ou en organigramme (chaque coach et ses élèves : « Passer coach » ; « Repasser élève » demande qui le suivra et
qui reprend ses élèves, et défait un « Passer coach » de moins d'une semaine sans rien perdre, `store.demote`), et les commandes usuelles de la VM, expliquées et à copier
(`foulee/relais/commandes.py` ; la page ne les exécute pas, un test vérifie que le rappel SSH n'en cite aucune
d'autre).

**Entrer dans `/admin`** (`foulee/enligne_admin_code.py`) : sur un appareil nouveau, le mot de passe ne suffit pas, un code à
six chiffres part à l'adresse de l'administrateur (15 minutes, cinq essais, cinq codes par heure, valable dans le navigateur
qui l'a demandé). L'appareil est ensuite retenu 30 jours (cookie `foulee_admin`, en empreinte dans `admin_appareils`) et un
e-mail annonce chaque entrée. L'adresse est celle des notifications le jour du premier code, puis ne change plus que depuis
la rubrique « Sécurité » : avec le mot de passe seul, on pourrait sinon y mettre la sienne. Changer de mot de passe oublie
tous les appareils. Sans e-mail, `sudo foulee relais code-admin` affiche un code de secours sur le serveur. Foulée de tous
les jours, et le reste de l'API du compte, ne demandent rien de plus.

**Emporter ses données, supprimer son compte** (Réglages → Connexions → Mon compte, `static/js/mon-compte.js`). « Télécharger mes
données » (`foulee/enligne_donnees.py`) envoie un .zip fabriqué au fil de l'envoi, sans rien laisser sur le serveur : des CSV
pour un Excel français (point-virgule, virgule décimale, UTF-8 annoncé), les parcours en GPX, les messages, l'export des
réglages et, avec `?complet=1`, les fichiers .fit et la table `raw`. Aucun secret, ni les données que des élèves partagent avec leur
coach. « Supprimer mon compte » (`foulee/enligne_depart.py`, `foulee/relais/departs.py`, table `departs`) redemande le mot de passe
et ferme le compte aussitôt (`actif = 0`, sessions et accès Claude effacés, l'élève détaché de son coach sans rien perdre) ; ce que
sa montre envoie encore reste dans la file chiffrée sans être lu. Pendant sept jours, le bon mot de passe mène à la page « Le garder »,
qui rend tout ; ensuite `departs.purge()` (toutes les heures) efface comme `store.delete_account`. « Rouvrir », dans `/admin`, vaut
« Le garder ». `departs.json`, à côté de la base, garde le numéro et les dates des comptes partis : après la remise en place d'une
sauvegarde, `departs.reapply()` les referme. Le seul administrateur ne peut pas partir.

### Le serveur et les sauvegardes

Dans `/admin`, la rubrique « Serveur » (`static/js/admin-serveur.js`, `static/css/admin-serveur.css`) répond d'abord à une question :
est-ce que tout fonctionne ? Une phrase, puis huit vérifications (`static/js/admin-etat.js` : les textes et les seuils) : le relais,
Cloudflare, la machine, les données Garmin, la copie sur le Drive, la mise à jour, le moteur des parcours, les e-mails. Une panne
se compte aussi dans la colonne de gauche, d'où qu'on regarde. Dessous, la machine (`foulee/relais/supervision.py`,
`GET /api/en-ligne/admin/supervision`, relue toutes les 5 secondes) : processeur (et temps volé par l'hyperviseur), mémoire,
disques, réseau, le processus du relais, la taille des données, le service `cloudflared`, ses connexions (`/ready` de ses
métriques, sur 127.0.0.1) et l'adresse publique vue de l'extérieur (relais, app, www : code et délai, gardés une minute). Le
processeur, la mémoire et le réseau ont leur courbe des dernières 24 heures : une mesure toutes les 5 minutes, gardée dans
`mesures.json` à côté de la base (`…/supervision/historique`), donc retrouvée après un redémarrage ; là où le serveur était arrêté,
un trou. La tuile du relais dit aussi **qui s'en sert** (un geste ces cinq dernières minutes, l'administrateur à part) : c'est ce que la mise à
jour regarde avant de couper (`foulee/relais/presence.py`). Enfin, le schéma animé de qui parle à qui (`static/js/admin-schema.js`), en panorama, en largeur ou en hauteur selon la
place, avec les mêmes états. Les
**sauvegardes** (`foulee/relais/sauvegarde.py`, dossier `sauvegardes` des données, 0700) : complètes ou partielles —
base du relais, réglages du service, espaces des membres, secrets (chiffrés AES-GCM par un mot de passe de
l'administrateur, clé Scrypt) — en `.zip` à télécharger ; les bases SQLite sont copiées par l'API de sauvegarde, sans
arrêter le relais. La restauration (tout ou partie, et pour les espaces, tous les membres ou certains) demande de taper
RESTAURER, fait d'abord une sauvegarde de sécurité, passe en maintenance le temps du travail, refuse une sauvegarde
d'une version plus récente, et vérifie le mot de passe des secrets avant de toucher à quoi que ce soit. Une archive
téléchargée peut être renvoyée (100 Mo au plus derrière Cloudflare). **Chaque nuit à 4 h 30**, une
sauvegarde automatique (`start_ticker`, lancé avec le serveur) : tout sauf les secrets, dont le mot de passe n'est connu
que de l'administrateur. Une seule est gardée (`…-auto.zip`), l'ancienne effacée une fois la nouvelle finie ; celles
faites à la main et celles de sécurité ne bougent pas. Serveur éteint à cette heure-là : elle se fait à son retour.

**La copie sur le Google Drive de l'administrateur** (`foulee/relais/copies.py`) part juste après, si elle est réglée. Tout y est, secrets
compris : sans la clé qui chiffre les autorisations Garmin, chaque membre devrait relier sa montre. L'archive s'écrit directement dans un
cadenas (`foulee/relais/cadenas.py`) au format ouvert [age](https://age-encryption.org) : le serveur n'a que la moitié de clé qui ferme.
Celle qui ouvre naît dans le navigateur de l'administrateur (`static/js/cle-secours.js`), qui la range et la redonne avant que rien ne
parte ; elle ne sert ensuite que dans les commandes du serveur. `foulee/relais/drive.py` parle à Google : autorisation `drive.file`
(Foulée ne voit que ses propres fichiers), envoi par morceaux qui reprend après une coupure, contrôle de l'empreinte à l'arrivée. Une
copie par jour reste, sur les quatorze derniers. Après un échec, elle réessaie de moins en moins souvent ; au bout de deux nuits manquées,
l'administrateur reçoit un e-mail. Où elle en est : `sauvegardes/drive.json`. La mise en place se fait dans `/admin` → Sauvegardes, en
quatre étapes (`foulee/enligne_drive.py`, `static/js/admin-drive.js`) : l'accès créé chez Google en mode « Personnel », le secret tapé sur
le serveur (`foulee/cli_drive.py`), la clé, le Drive relié.

```bash
sudo foulee relais drive             # donner l'accès créé chez Google (ID client, code secret)
sudo foulee relais drive verifier    # la dernière copie s'ouvre-t-elle ? Elle se lit en entier, sans rien changer
sudo foulee relais drive restaurer   # en ranger une dans /admin, ou tout remettre
```

### Le serveur a disparu : tout remettre

Il te faut ta clé de secours et ton Google Drive.

1. Une machine neuve, et la commande d'[installation](#installer-le-serveur). À la fin, crée un compte quelconque : la copie le remplacera.
2. Dans Cloudflare (Zero Trust → Networks → Tunnels), le même tunnel : colle sur la machine la commande qu'il donne pour Debian.
3. Dans Google Drive, dossier « Foulée », télécharge la dernière copie (`….zip.age`). Depuis ton ordinateur, envoie-la, puis pose-la :

   ```bash
   scp NOM.zip.age UTILISATEUR@ADRESSE-DE-LA-VM:                                    # sur ton ordinateur
   sudo install -o foulee -m 600 ~/NOM.zip.age /var/lib/foulee/sauvegardes/         # sur la machine
   ```

4. `sudo foulee relais drive restaurer`, puis « 2. Tout remettre », et ta clé.
5. `sudo systemctl restart foulee-relais` : comptes, séances, réglages et montres reliées sont là, et les copies de nuit reprennent.
6. Si tu proposes « Parcours », son moteur se réinstalle : `sudo bash /opt/foulee/scripts/installer-parcours.sh`.

Sans Foulée, le programme `age` ouvre aussi une copie : `age -d -i cle-de-secours-foulee.txt -o copie.zip NOM.zip.age`.

### L'inscription et la mise en route

**Les codes d'inscription** sont de deux sortes. Le **code général** du club (`/admin` → Inscriptions, l'administrateur
seul) sert à beaucoup de monde : un lien et son QR code, un nombre de places, une date de fin, un bouton pour l'arrêter ;
un seul à la fois (`invitations.places`) ; un compte supprimé rend sa place. Chacun dit « Qui est ton coach ? » à la première connexion : la demande part
avec ce qu'il veut partager, et le coach accepte ou refuse dans « Mes élèves ». En attendant, l'accueil du coureur le lui
rappelle (« Relancer » une fois par jour, « Annuler ») ; la réponse arrive sur l'accueil et par notification
(`foulee/enligne_accueil.py`). Le **code d'un coach** (« Mes élèves », une seule fois) ne pose pas la question : la page
d'inscription dit qui invite, et l'élève arrive dans son groupe.

**La mise en route** (`static/js/mise-en-route.js`) s'ouvre juste après l'inscription : coach et partage, montre, coureur (la
VMA, ou un temps sur 5 ou 10 km dont Foulée l'estime : `analysis.estimate_vma`), calendrier Garmin (« L'utilises-tu ? », puis
le pas-à-pas en images), objectif. Elle reprend où on s'est arrêté. Ce qui manque reste sur l'accueil, dans « À compléter »,
avec l'historique et les horaires ; un rappel écarté ne revient plus, ni là ni en bandeau.

« **Quelle montre as-tu ?** » (`static/js/quelle-montre.js`) se répond en touchant un logo, et la réponse décide de la suite
(`stepsFor`) : la liaison de cette marque ; puis, si COROS est ouverte à ce compte, « **As-tu un historique chez l'autre marque à
importer ?** » ; pas de calendrier Garmin Connect pour une COROS, qui apporte le sien. « Une autre, ou pas de montre » retire aussi
de l'accueil les rappels qui passent par elle. Les réponses sont gardées sur le serveur (`enligne_accueil.answers`). Un **coach** y
répond d'abord : sans montre, la mise en route s'arrête là, rien ne lui est demandé et Foulée s'ouvre sur « Mes élèves », jusqu'au
jour où il en relie une.

**Relier sa montre** se fait dans le même onglet (`static/js/relier.js`) : la page d'où l'on part accompagne la demande
(`retour`, contrôlée par `hotes.place` : une page de Foulée et rien d'autre), et Garmin ou COROS y ramène, avec « ?relie=garmin » le
temps de dire que c'est fait. Partie d'ailleurs (une séance envoyée avant d'avoir relié sa montre, la version installée), la
liaison se finit sur une page à fermer. Tant qu'il n'a rien dit, un coureur n'a ni VMA ni
horaires : ses séances s'affichent en %, sans allure inventée. Le nom du responsable et l'hébergeur affichés sur
le site viennent de l'environnement du service (`FOULEE_RESPONSABLE`, `FOULEE_HEBERGEUR`), pas du dépôt.

**La bêta de Foulée en ligne, en léger** : une seule instance, et des « nouveautés en test » (page `/admin`, carte du
même nom ; `PREVIEWS` dans `foulee/relais/service.py`) fermées, réservées aux testeurs ou ouvertes à tous. Chaque
compte choisit lui-même la bêta (Réglages → Application → Version bêta, `PUT /api/en-ligne/beta`) ; l'administrateur
voit ce choix (colonne « Version » de la liste des comptes), peut le changer, et l'est toujours. L'interface lit
`en_ligne.nouveautes` dans `/api/bootstrap`. La **version du serveur** (bêta ou stable) se choisit aussi dans `/admin`
(carte « Bêta ») : écrite dans `DONNEES/canal-maj`, elle passe avant `FOULEE_CANAL` pour la mise à jour automatique. Une nouveauté validée rejoint les fonctions proposées en ligne (comme le
connecteur Claude, le 30 novembre 2026, les parcours, le 25 décembre, et les montres COROS, le 28) ; rien en test pour l'instant.

**Le connecteur Claude en ligne** (`foulee/claude_en_ligne.py`, proposé à tous, retirable dans `/admin`) : les outils du connecteur de
Claude Desktop, servis en MCP sur `https://app.<domaine>/mcp`, chacun sur l'espace du seul compte qui a autorisé
Claude (sauf les profils et la synchro, propres à la version installée). Le membre ajoute Foulée comme connecteur
personnalisé dans Claude (claude.ai, l'appli de bureau ou du téléphone), puis « Se connecter » : OAuth 2.1 avec
inscription dynamique (seules les adresses de retour de Claude sont acceptées : claude.ai, claude.com, et
`localhost` pour Claude Code), page « Autoriser » de Foulée (`/claude/autoriser`, avec la connexion au besoin), jetons
d'une heure et de renouvellement de 90 jours changés à chaque renouvellement, gardés en empreinte dans la base du
relais. Réglages → Application → Claude donne l'adresse et retire les connexions ; retiré par l'administrateur, plus
aucun jeton ne passe.

**« Un bug, une idée ? » en ligne** (`foulee/enligne_retours.py`, `static/js/feedback-en-ligne.js`) ne passe pas par
GitHub : le membre écrit et joint jusqu'à cinq captures (réduites et débarrassées du lieu, dans `retours/` à côté de la
base du relais), l'administrateur est prévenu et répond dans `/admin` → Retours (« Reçu », « Prévu », « Corrigé » ;
« Copier » prend le message et les informations techniques, sans le nom), et le membre lit la réponse sur la même page.
Les captures s'effacent un mois après la réponse et ne sont pas dans la sauvegarde du serveur ; tout s'efface avec le compte. La version installée garde le sujet
GitHub déjà rempli (`feedback.js`).

**Installer Foulée** (Réglages → Application, et la fin de la mise en route) : l'appli web s'installe comme une
application avec Chrome ou Edge (bouton « Installer Foulée sur cet appareil », `static/js/installer.js`), ou à la
main avec Safari (iPhone : écran d'accueil ; Mac : Ajouter au Dock) : sa propre fenêtre, sans barre d'adresse, et son
icône sur le bureau.

**Recevoir les données Garmin** (pour la version en ligne) : Garmin pousse les résumés des
coureurs reliés (journée, sommeil, stress, VFC, mesures, séances et fichiers FIT) sur `/garmin/push/…` du relais.
Le relais répond tout de suite, puis ne garde que ce qui concerne un coureur qui l'a accepté (« Recevoir mes
données Garmin », désactivé par défaut) ; c'est chiffré, et remplacé quand Garmin renvoie une version plus complète.
Quand le coureur retire son accord, délie sa montre ou se déconnecte chez Garmin, plus rien n'arrive ; ce qu'il a déjà
reste dans son espace. L'effacer se demande à part, tout de suite ou plus tard (`static/js/delier.js` : il faut taper
EFFACER ; `espaces.erase_source` : seulement ce qui vient de cette montre). Garmin annonce la fin d'une liaison par un avis,
qui peut arriver après qu'on l'a refaite : `garmin.is_over` lui demande si l'autorisation tient encore. Sur la machine du
relais, `sudo foulee relais garmin recus` compte ce qui est arrivé (jamais le contenu). Seul Garmin doit pouvoir
écrire sur ces adresses : une règle de pare-feu Cloudflare les réserve à ses plages d'adresses
(`FOULEE_GARMIN_PUSH_IPS` ajoute le même filtre dans le relais).

**Une séance faite, étape par étape** (`foulee/etapes.py`, `static/js/etapes.js`) : l'allure visée à chaque étape, et celle qui a été
courue à chaque répétition. Les étapes viennent du fichier de la montre (`garmin/seances.py` : messages `workout_step`, et l'étape
notée dans chaque tour), sinon des blocs du coach, de l'Atelier ou du texte du calendrier, sinon des tours eux-mêmes (leur durée et
leur genre, sans l'allure visée : la source « tours »). Garmin retire les étapes du fichier qu'il envoie à une appli quand c'est une
autre appli qui a créé la séance (Campus, Nolio…) ; celui de Garmin Connect les a toujours. Pour qui a donné sa clé API, Foulée
reprend donc ce fichier-là (`seances.fetch_originals`) : dès l'arrivée de la séance, puis à chaque synchro pour les cinq dernières
semaines, douze au plus à la fois. Un fichier repris qui n'a pas d'étapes non plus n'est pas redemandé. Quand une version sait en
lire plus (`seances.FOLLOWED_VERSION`), le serveur relit de lui-même le mois de chacun, peu après son démarrage
(`enligne.reread_sessions`).

**Les adresses données par les membres** (lien de calendrier, serveur ntfy) : en ligne, le serveur n'appelle que des
adresses publiques d'Internet, jamais son propre réseau. Pour en permettre une chez toi (un ntfy sur la même machine),
son nom dans `FOULEE_HOTES_INTERNES` de `/etc/default/foulee`, séparés par des virgules.

### L'Atelier et le renfo

**L'éditeur d'une séance de course** (Atelier et « Proposer une séance ») tient dans des modules partagés de `static/js/` :
- `bloc-editor.js` : un bloc (durée ou distance, répétitions, intensité, récup), son formulaire et sa lecture ;
- `seance-outils.js` : la **boîte à outils**. `BRIQUES` donne la dose de chaque bloc tout fait, `add(blocs, clé, ici)` le pose à sa
  place (échauffement, gammes, lignes droites et retour au calme sont des bascules ; 3 min de récup entre deux efforts ; une
  transition, au temps ou à la touche Lap, va après le bloc où l'on est, sinon à la place la plus utile : `seams`). Chaque outil
  s'explique (`BOITE`, `explique`) dans une info-bulle (`bulles.js`, tout élément `data-bulle`) et derrière le « ? » ;
- `seance-historique.js` : « Annuler » et « Rétablir ». `noter()`, appelé à chaque redessin de l'aperçu, garde une copie de la séance
  si elle a changé (une frappe d'une traite ne compte qu'une fois) ; un passé par éditeur (course, renfo, chaque groupe) ;
- `seance-titre.js` : le nom d'après les blocs, `classique(blocs)` (« Seuil 3 × 10 min ») ou `technique(blocs)` (« 20' + gammes +
  3 LD / 3 × 10' seuil r2' / 10' », comme dans les plans) ; `seance-nom.js` : le champ, qui le suit tant qu'on n'écrit pas le sien ;
- `seances-types.js` : les 28 séances **toutes faites**, en deux familles comme dans un entraînement polarisé (endurance, qualité).
  Une séance ajoutée ou renommée a sa ligne dans la notice (`tests/test_notice.py` le vérifie).

**Une transition** (`genre: "transition"`) est une pause entre deux blocs : la montre la reçoit comme une récupération, sans cible
d'allure (`workout_fit.intensity`), et « libre » attend la touche Lap. Elle compte dans la durée (1 min 30 à la touche Lap), pas
dans les kilomètres ni dans le nom, sauf entre deux efforts.

**Le commentaire de la séance chez Garmin** (`foulee/deroule.py`) : son calendrier ne montre que le nom. Le relais écrit donc le
déroulé dans `description` (1 024 caractères au plus) : la durée, une ligne par bloc avec l'allure, le % de VMA et la récup, puis
la consigne. C'est vrai pour l'Atelier, les séances du coach, les plans et le renfo ; `POST /api/atelier/apercu` rend le même
texte à la carte « Dans ton calendrier Garmin ». Si Garmin refuse la séance (400), elle repart plus simple : sans zones de FC ni
exercices, puis avec un nom de 50 caractères et la consigne seule (`relais/garmin._create`). Au retour par le calendrier, Foulée
reconnaît la séance à son nom, même coupé, et garde ses vrais blocs (`calendrier.remember_sent`).

**Ses propres séances de renfo** : dans la vue Renfo, la tuile « exercices pour rééquilibrer » en fait une
séance (« En faire une séance pour ma montre ») ; l'élève la règle, la garde dans « Mes séances de renfo » et
l'envoie sur sa montre par le même chemin (ou en fichier .fit, sans relais).

**Catalogue d'exercices de l'Atelier** (`foulee/renfo_catalogue.py`, `static/js/atelier-renfo.js`) : la base
d'exercices de Garmin, lue dans le profil FIT du paquet `garmin-fit-sdk` (rien n'est recopié dans le dépôt), en
français (`renfo._translate`), sans les variantes « lestées » ni le cardio pur : un peu plus de 700 exercices. Le
matériel se lit dans le nom et la catégorie (`gear_needs` : des groupes tous nécessaires, chacun satisfait par l'un de
ses éléments), les muscles et la famille de mouvement viennent de `renfo.py`. Les exercices conseillés de Foulée passent
en tête, reliés à leur exercice Garmin (`LIBRARY_KEYS`). Une séance garde la clé Garmin de chaque exercice
(`"garmin": "squat/goblet_squat"`) : son bilan prend les muscles exacts, et le fichier .fit porte `exercise_category` /
`exercise_name` (la montre affiche l'exercice) et des répétitions comptées (`duration_type = reps`) quand le nombre est
simple. `suggest()` compose une séance (objectif, durée, graine) avec le matériel et le niveau des réglages.
Le matériel (`renfo.GEAR_GROUPS`, 27 éléments en 6 familles, « salle » pour tout) se déclare dans Réglages → Renfo ou
dans l'Atelier (« Mon matériel ») ; `couleurs_carte` règle le dégradé de la carte du corps (`bodymap.applyBodyColors`).
API : `GET /api/renfo/catalogue`, `POST /api/renfo/proposer`, `POST /api/renfo/remplacer`.

**Séances partagées entre mes comptes** (en ligne) : la case « Visible depuis mes autres comptes de ce navigateur »
de l'Atelier (course et renfo) marque la séance `partage`. Les autres comptes ouverts dans le même navigateur (menu des
comptes) la voient sous « Partagées avec moi » (`GET /api/en-ligne/atelier/partagees`) et en chargent une copie, à
envoyer sur leur montre ou à garder. Rien d'un compte qui n'est pas ouvert dans ce navigateur.

**Le mouvement en animation** (`foulee/static/js/renfo-anim.js`) : le bouton ▷ d'un exercice (sélecteur, lignes de la
séance, « Remplacer ») ouvre une bulle où un petit mannequin fait le mouvement en boucle, avec la consigne : chaque
segment a sa forme (cuisse, mollet, fesses, poitrine, tête de profil), et les muscles travaillés sont coloriés à leur
place (quadriceps devant la cuisse, ischios derrière, fessiers, pectoraux, dorsaux…) dans le dégradé de la carte du
corps, foncé pour « surtout », plus clair pour « aussi ». Le cadre suit le mouvement (un exercice au sol est vu de plus
près) ; une barre « Tenir » se remplit pour le gainage. Tout est dessiné en SVG (aucune image venue d'ailleurs) : une pose donne la hanche, le buste, les mains et les
pieds, les coudes et les genoux se calculent (cinématique inverse), et une charge (`:halteres`, `:barre`, `:kb`)
s'ajoute aux mains. `renfo_catalogue.ANIMATIONS` relie les exercices (clé Garmin, ou nom) à leur animation : les plus
courants d'abord (196 mouvements pour 498 exercices après le contrôle nom / dessin, dont tous les conseillés et les étirements du coureur ; les variantes reprennent le mouvement de base, avec leur charge : `:halteres`, `:barre`, `:kb`, `:haut`, `:halteres_haut`, `:barre_haut`, `:barre_avant`) ; `tests/test_renfo_anim.py` vérifie que chaque pose tient debout.
Mouvements réduits (réglage du système) : la pose de départ en filigrane sous la pose d'effort, sans animation.
**Vignettes** (`thumbHTML` / `drawThumbs` dans `renfo-anim.js`) : chaque ligne de la séance montre la pose d'effort
figée, la pose de départ en filigrane et les muscles en couleur ; au survol la vignette fait le mouvement sur place, un
clic ouvre la bulle. Les lignes s'adaptent à la largeur de l'éditeur (requête de conteneur sur `.rs-list`) : une ligne
quand il est large, deux à côté de la vignette sinon, trois sur un téléphone. Le catalogue (« Ajouter un exercice »,
« Remplacer ») a aussi ses vignettes, dessinées au fil du défilement (`drawThumbs(…, { lazy: true })`), et chaque
séance de la colonne de gauche sa frise (`thumbHTML(…, { still: true })` : une image, sans mouvement ni bulle). Les
séances reprises « D'après une séance faite » prennent le nom du catalogue de chaque exercice reconnu.

### Les plans d'entraînement

Côté coach : onglet « Plans » (`#/coach/plans`, `coach-plans.js`). Les réglages sont en cinq onglets au-dessus du graphique et du calendrier (Objectif, Semaine type, Volume et cycles, Séances, Renfo et récup), chacun résumé sous son nom ; un plan enregistré s'ouvre replié. `foulee/plan_course.py`
calcule un plan vers un objectif de 5 km, 10 km, semi ou marathon, sans base ni réseau : phases (foncier,
développement, spécifique, affûtage, course), volume plafonné par la progression maximale, cycles charge / décharge
(surcompensation), affûtage progressif (Bosquet 2007 : environ 2 semaines, 40 à 60 % de volume en moins, intensité
gardée), séances de qualité selon la phase et la répartition (polarisée 80/20, pyramidale, seuil ; la part facile est
calculée sur le temps, l'allure de course comptée comme « pas facile » même sous 75 % de VMA ; les fractions réduites
si elle passe sous la cible ou si elles ne laissent pas la place à la sortie longue et aux footings), sortie longue
toujours la plus longue de la semaine, avec blocs à l'allure de course en spécifique (semi, marathon), footings plafonnés, échauffements raccourcis sous 25 km par semaine (ou quand la semaine manque de place) ; options : côtes (`cotes` : `non`, `foncier`, `souvent` = côtes longues une semaine de charge sur trois en développement et spécifique), fractions sur piste (`lieu` : `piste` → répétitions à la distance, temps de la répétition et au tour en note), gammes et lignes droites à l'échauffement (`gammes`), titres techniques (`titres` : « 20' + gammes + 3 LD / 5 × 1000 (95 %) r2' / 10' »), blocs propres à chaque phase (`_quality_kinds` : foncier côtes ou fartlek + VMA courte/tempo/seuil, développement VMA longue + VMA courte ou seuil, spécifique allure + soutien, affûtage allure + VMA courte ; variantes dans un bloc : 30/30 ↔ 45/45, VMA longue 3 puis 4 min ; résumé `blocs` affiché au clic sur une phase), jours du renfo (`renfo.jours`, autant que de séances au plus), courses secondaires (`courses` : nom, date, distance, `mode` fond/seance/tranquille, `avant` rien/jours/semaine, `recup_jours` ; `race_defaults`, `_race_calendar`, `_apply_races` : la course remplace la séance de son jour, une qualité si la semaine en a deux ou la sortie longue si tranquille, jours calmes avant et après, renfo évité ; `_race_warnings`), durée des blocs (`foncier_semaines`, `developpement_semaines`, le spécifique prend le reste ; défaut : le spécifique à sa durée conseillée `SPEC_WEEKS`, foncier et développement se partagent le reste ; `blocks_advice` → `resume.blocs_semaines`, `blocs_conseil`, `blocs_alertes`), volume visé d'abord (`priorite` : `volume` → `_fit_volume` retire la seconde qualité puis des footings, une semaine allégée jusqu'à une sortie tranquille, la sortie longue reprend le manque ; `seances` → toutes gardées, plancher signalé), volumes à la main (`volumes` : {lundi: km}, on tire le haut d'une colonne du graphique, ou une pastille − / + au clic ; chaque semaine porte `volume_vise`, `volume_calcule`, `manuel`, `retirees`, `alertes` — écarts à un plan classique, `_drift`), récupération après la course (`recup_apres` : semaines `recup`, jours sans courir puis footings qui remontent, sans qualité ; 1, 1, 2, 3 semaines pour 5 km, 10 km, semi, marathon) et un avertissement quand les séances les plus courtes dépassent le volume visé (plancher) ; sous chaque curseur, son effet réel dans le plan (`resume` : `progression_pct`, `decharge_km`, `course_semaine_km`…), renfo (`renfo_catalogue.suggest`, ou un rappel). Le relais
garde les plans (`plans`, `relais/plans.py`, routes `/api/v1/plans…`) et envoie une semaine en séances proposées ;
recalculer garde les semaines envoyées. Une séance se glisse vers un autre jour de sa semaine (`deplacements` dans les
paramètres, gardés quand on recalcule). Le coureur (élève ou compte sans coach) a aussi ses plans : « Mes plans » dans la
colonne de gauche (`#/plans`, `renderMyPlans`), à partir de son objectif ; sa semaine envoyée va dans son calendrier
(`uid` « plan:… », `coach.send_my_plan_week`) et sur sa montre s'il le coche. Le coach voit les plans de ses élèves
(« fait par l'élève ») et peut les ajuster ; l'élève lit ceux de son coach. Un coach court aussi : « Mes plans » dans
sa colonne de gauche, ses plans à lui (`eleve_id` = son compte, liste `GET /api/v1/plans?moi=1`), absents de la liste
de ses élèves et invisibles pour eux ; envoyer une de ses semaines ne propose rien à personne. Il relie sa propre montre
Garmin (Réglages → Coach et élèves ; en ligne, Connexions → Montre Garmin) : `/api/v1/garmin/relier`, `/perso` et la
déliaison acceptent les comptes coach ; `/envoyer` reste aux élèves. Un seul compte suffit pour les deux rôles.

### Les deux casquettes, et le suivi du renfo

**Double casquette** : un coach peut aussi être l'élève d'un autre coach, sur le même compte. Réglages → Coach et élèves →
« As-tu, toi aussi, un coach ? » : il le choisit dans la liste (la même demande qu'un coureur sans coach, `store.ask_coach`),
ou entre un code d'invitation élève (`POST /api/v1/moi/double`, `DELETE` pour en sortir ; `store.is_double`). Dans
l'administration, il est coach de ses élèves et élève de son coach, dans la liste comme dans l'organigramme.
Le compte reste `coach` et garde son groupe ; son `coach_id` désigne son coach (un compte coach n'en a pas d'autre). Les
routes d'élève le voient en élève, les autres en coach, sauf avec `?casquette=eleve` (passerelle `/api/coach/re/…`
de Foulée). Dans l'interface, « Mon coach » (`#/moncoach`) s'ajoute à « Mes élèves » ; les pages d'un seul côté
choisissent le leur, les messages gardent celui où l'on était. En sortir (ou que son coach soit retiré) n'efface
jamais son compte : seulement ce qu'il partageait et ce que son coach lui avait envoyé.

**Proposer du renfo (coach)** : `#/coach/proposer?type=renfo` (sous les onglets du coach, « Course et endurance » |
« Renfo ») ouvre l'Atelier en mode élèves (`renderAtelier(…, { pour })`) : « Pour qui » et la date en tête, la même
bibliothèque que l'Atelier du coach (ses séances, les toutes faites), « Ce que l'élève verra » (`renfoHtml` de
`coach-ui.js`), et « Envoyer à … ». La proposition garde la séance telle quelle (`renfo` : exercices, échauffement,
étirements, `circuits`) et en tire les étapes de la montre (`renfo_seances.to_item`, tours compris) ; l'élève et la
fiche du coach la voient exercice par exercice, avec les vignettes (le relais ajoute `anim` et `muscles`). Les
vignettes-images sont des `<an-vignette>` qui se dessinent seules quand elles arrivent à l'écran.

**Fiche à imprimer** (Atelier renfo, `printSheet` dans `atelier.js`) : une page A4 en clair quel que soit le thème
(dessin, dosage, consigne, une case par série, carte des muscles), seule à l'impression (`body.printing`) ;
« Enregistrer au format PDF » du navigateur en fait un fichier.

**Le côté jeu** (`renfo_suivi.week` et `renfo_suivi.beaten`, rendus par `POST /api/atelier/renfo/bilan` →
`semaine` et `historique[].record`) : onglet « Ta semaine » de la carte de droite. Les semaines d'affilée avec au
moins une séance de renfo (la flamme, aussi en pastille dans le titre), les séances de la semaine face à
`objectif_semaine`, la carte du corps de la semaine (au plus foncé à 8 séries), et les records battus ces 30 jours (le
trophée) : plus lourd ; à la même charge record, plus de répétitions par série ; au poids du corps, plus de
répétitions ; en secondes, plus longtemps, par rapport à toutes les fois d'avant (la première n'est pas un record).

**Favoris** : l'étoile d'un exercice du sélecteur (réglage `renfo.favoris`, clé Garmin ou nom, comme `exclus`) ; les
favoris passent en tête sous « Mes favoris », et une case n'affiche qu'eux. Le petit coureur vert marque les conseillés.

**Contrôle nom / dessin** (`renfo_catalogue.ANIMATIONS_CORRIGEES`, vérifié par `tests/test_renfo_anim.py`) : un
exercice « avec élastique » montre l'élastique (sous les pieds, autour des genoux, à un point fixe…), « à la poulie »
le câble, « avec médecine-ball » le ballon, « avec un haltère » un seul haltère, « sur swiss ball » le gros ballon,
« sur Bosu » le dôme, « sur un rouleau » le rouleau, « aux anneaux », « au TRX » ou « en suspension » les sangles,
« incliné » ou « décliné » le banc en pente, « assis » une pose assise (sur un banc ou le ballon). Les variantes à un
bras, sur une jambe ou les pieds surélevés se dessinent à partir du mouvement de base (`derive()` dans
`renfo-anim.js`). Ce que la silhouette de profil ne sait pas montrer (une rotation du buste, un déplacement de côté)
n'a pas d'animation plutôt qu'une fausse : 10 exercices.

**Suivi du renfo** (`foulee/renfo_suivi.py`, rendu par `POST /api/atelier/renfo/bilan` avec la séance et la date) :
- *Progression* : pour chaque exercice, la dernière fois (séances faites, table `exercises`, « weighted_X » compte pour
  X) et le conseil de la double progression : en haut de la fourchette à toutes les séries, un cran de charge
  (+1 kg sous 8 kg, +2 sous 20, +2,5 sous 40, +5 au-delà) et on repart du bas ; au poids du corps, +2 répétitions ou une
  variante plus dure (`alternatives(…, harder=True)`) ; en secondes, +5 ou +10 s. « Appliquer » le reporte.
- *Récupération* : une série laisse sa fatigue sur ses muscles (1 en principal, ½ en secondaire), effacée en 72 h ;
  la course en laisse sur les jambes (0,3 série par km sur mollets et quadriceps, 0,2 sur ischios et fessiers, × 1,5
  pour une séance dure, quadriceps × 1,3 en trail). Fatigué au-delà de 6 séries « résiduelles », en récupération
  au-delà de 2,5. Alerte : une séance qui charge les jambes (6 séries ou plus) la veille ou le jour d'une séance clé du
  calendrier (fractionné, seuil, VMA, côtes, compétition…), ou des jambes encore fatiguées.
- *Charges* (`charge_kg` par exercice) et *blocs* (`circuits: [{tours, repos_s}, …]`, et `circuit` : le numéro du bloc sur chacun
  de ses exercices ; une série de chaque par tour, la récup devient la transition ; à l'écran, `renfo-blocs.js`). Une étape porte
  `boucle: {no, tours, repos_min}`. Dans le .fit (`exercise_weight`, une boucle par bloc) et par le relais
  (`weightValue`, `WorkoutRepeatStep`). Par le relais, les étapes portent aussi `exerciseCategory` / `exerciseName` et
  `durationType = REPS` ; si Garmin refuse la séance (400), elle repart sans ces champs (`has_exercises`).
- *Récup de renfo* : l'étape est un repos (`REST`), jamais une récupération (`RECOVERY`) que la montre compterait
  comme une série, avec des répétitions à 0 kg. En course, c'est l'inverse : on récupère en trottant.
- *Le nom envoyé* : « Foulée Coach - » devant le titre (`workout_fit.branded`), dans le .fit et par le relais.
  `appariement.norm` l'ignore : la séance revenue par le calendrier Garmin reste la même.
- *Les séries faites* (`renfo_series.py`, table `exercise_sets`) : lues dans le fichier FIT de la montre, car l'API
  officielle ne donne pas les exercices. Le résumé de Garmin Connect (clé personnelle) garde la main quand il est là, sauf s'il compte les
  pauses comme des séries (la montre leur devine alors un exercice).
  Elles donnent le « Résumé de la séance » de la vue Séance, à copier dans la description de Strava.
- *Récup à la touche Lap* (`recup_libre` par exercice, bouton « Lap » à côté des secondes) : l'étape de récup est
  ouverte (`OPEN`), dans le .fit et par le relais ; les secondes restent gardées pour y revenir.
- *Envoi vérifié* : après avoir planifié une séance de l'Atelier, le relais relit la planification chez Garmin
  (`GET /training-api/schedule/{id}`) et le message dit si elle y est (`envoi.confirme` : vrai, faux, ou rien quand
  Garmin ne répond pas). Une séance envoyée qui ne se voit pas : `sudo foulee relais garmin planning IDENTIFIANT`
  liste ce que Garmin a planifié d'hier à dans 14 jours. Si la séance y est mais pas dans Garmin Connect, le compte est
  relié à un autre compte Garmin (« Foulée » manque alors dans les applications connectées de Garmin Connect) :
  « Changer de compte Garmin » (Réglages → Connexions → Montre Garmin) refait la liaison. Ni lui ni « Délier » n'effacent rien.
- *À éviter* (`renfo.AVOID` : sauts, genoux, dos, épaules, poignets, sol, rotation ; `AVOID_RULES` les lit dans la
  catégorie et le nom) et exercices écartés un par un (`exclus`) : retirés des propositions, de « Remplacer » et du
  catalogue (une case les remontre).

### Les parcours

Dans `foulee/parcours/` (page « Parcours ») : des boucles variées qui ne sortent jamais de la
zone du coureur. La conception et le plan sont dans `docs/superpowers/`. Proposés à tous ; l'administrateur peut les retirer
(`/admin`, « Fonctions »).

- *Le moteur* : [BRouter](https://github.com/abrensch/brouter), un programme Java à part, avec les cartes d'OpenStreetMap. Il
  s'installe une fois sur le serveur, et ses cartes se rafraîchissent chaque mois :

  ```bash
  sudo bash /opt/foulee/scripts/installer-parcours.sh
  ```

  Il tourne sous son propre utilisateur (`foulee-parcours`), n'écoute que `127.0.0.1:17777` et ne voit pas les données de
  Foulée. Sans lui, la page n'existe pas pour les membres. Son réglage pour courir est `foulee/parcours/foulee.brf`, recopié à
  chaque mise à jour. Le script refuse de s'installer s'il reste moins de 900 Mo de mémoire ou de 5 Go de disque ; et si la
  machine venait à manquer de mémoire, c'est le moteur qui s'arrête, pas Foulée.
- *Composer* (`generateur.py`) : BRouter ne fait que relier des points ; Foulée tire des points dans la zone, les relie étape
  par étape en évitant ce qui est déjà pris, ajuste la distance, coupe les culs-de-sac et recommence, lot après lot, jusqu'à six
  bonnes boucles assez différentes (3 à 6 secondes ; 14 au plus pour une demande tranchée). Le contour de la zone est donné au
  moteur comme un mur. Même quand on accepte de repasser au même endroit, les allers-retours de moins de 500 m et les zigzags
  (deux points de passage tombés l'un derrière l'autre sur la même rue) sont coupés : `moteur.sans_culs_de_sac`.
- *Des tracés fluides* : un point de passage attire sans obliger (l'étape s'arrête 400 m avant lui, et la suivante repart de là) ;
  un virage se paie (`Couts.virage`, le `turncost` de BRouter : 100 m par angle droit sur route, 15 en trail) ; et un grand axe
  éclairé ou limité à 50 est la grand-rue d'un bourg (`Couts.bourg`), pas une route à fuir. Sans ces trois-là, une demande de
  route zigzaguait dans les ruelles et, sur la carte d'exemple, prenait 12 à 14 % de sentier quand on n'en voulait pas.
- *Croiser* (`croisement.py`) : à la campagne, une boucle sur dix tombe à la bonne longueur. Les autres servent quand même : le début
  de l'une, la fin d'une autre, là où elles se rejoignent, sans rien redemander au moteur. Les meilleures se croisent à leur tour.
- *Choisir* : la demande d'abord (part de chemin, relief, grands axes, virages), la fraîcheur ensuite. Une boucle loin de la demande
  ne se montre pas quand il y a mieux, quitte à n'en proposer que deux. Ce que la zone ne permet pas se dit, avec le mieux trouvé
  et ce qui en donnerait d'autres (accepter les grands axes, repasser au même endroit, un peu de chemin). Pour « Plutôt plat »,
  plus plat n'est jamais un défaut ; et « 0 % de chemin » veut dire sans chemin (4 % au plus).
- *Un piège de BRouter* (`moteur._question`) : il reconnaît un réglage déjà chargé à la somme de ses valeurs, et prend « route 20,
  chemin 1 » pour « route 1, chemin 20 ». Chaque question porte donc une clé (`profile:cle`) qui rend cette somme unique.
- *Les envies* (`voies.py`, `jugement.envies`) : chaque segment porte son sol et ses traits (éclairé, boueux, bruyant, forêt, eau,
  carrefour), lus dans OpenStreetMap et dans ce que les cartes de brouter.de calculent en plus. BRouter ne rend que les balises
  dont son profil se sert. `conditions.py` (nuit, pluie de trois jours, chaleur, chasse) dit lesquelles cocher.
- *Pour une séance prévue* (`page.py`, `calage.py`) : sa durée ou sa distance si le calendrier la donne ; sinon un repère daté, la
  dernière séance du même nom (la même place dans la semaine d'un plan numéroté, « 21KM-S7-5 » pour « 21KM-S8-5 »). Ses efforts,
  mis en mètres d'après la VMA, se placent sur du plat sans carrefour, ou sur une vraie côte, dans le meilleur des deux sens.
- *Le temps* (`allure.py`) : le facteur de la pente, appris dans les sorties de l'année et mêlé à une courbe de référence. Il sert à la
  fiche, au mode « Temps » et au plan d'allure ; la page refait le même calcul (`parcours-outils.js`, `effort`).
- *Déjà prêts* (`prets.py`) : une tâche de fond d'`enligne.py`, toutes les dix minutes de 19 h à minuit pour le lendemain (et de 4 h à
  8 h pour le jour même), un compte après l'autre. Elle ne fait rien pour qui n'a pas de zone, ou pas de séance.
- *Autour d'un parcours* : `variantes.py` (« Celui-là, mais… » : une recherche qui part d'un tracé), `importer.py` (un GPX ou une
  sortie, posé sur la carte par bouts de 250 m) et `passages.py` (les sorties qui ont suivi un parcours gardé). Une sortie se compare
  aux parcours gardés dès que sa trace arrive ; `enligne.find_runs` rattrape le reste toutes les dix minutes, par petits bouts. La
  semaine, le calendrier, la journée et la séance disent ainsi quel parcours a été suivi (`passages.suivis`).
- *Tirer un tracé* (`tracer.pull`, `parcours-tirer.js`) : pris à la souris, sur une proposition ou en pleine retouche, il passe par la
  route qu'on lui montre, et suit la main en direct. Seul ce qui l'entoure est refait : 400 m de chaque côté, puis trois fois plus
  loin tant que le tracé ferait un aller-retour ; l'ancien reprend dès que le nouveau le retrouve. Refait d'un point posé à l'autre,
  il changeait une fois sur cinq là où l'on n'avait rien touché. La fiche (`parcours-fiche.js`) est la même qu'on regarde un parcours
  ou qu'on le trace : ses chiffres et son profil suivent la main. « Mode manuel » (`parcours-barre.js`) ne demande rien au serveur : le
  tracé quitte les chemins aussi loin de la main qu'on l'a tiré, et les reprend d'autant.
- *Une retouche attend* : chaque parcours montré porte la sienne (`retouche`, un `Tracer`) tant qu'on n'a pas touché « Terminer » ou
  « Abandonner ». Regarder une autre proposition la sort de la carte (`tune`, dans `parcours.js`), avec son historique ; le bandeau
  (`parcours-bandeau.js`) la marque, et « Encore », « Fermer » ou quitter la page ne l'emportent pas sans un mot.
- *Les alentours* (`alentours.py`, `explorer.py`) : l'eau, les points de vue, les chemins et les vignes, demandés à un serveur
  Overpass par carreaux de 0,05°, gardés 90 jours dans `/var/lib/foulee/alentours` et communs à tous les comptes. D'abord
  Private.coffee, puis dresel.systems : overpass-api.de est réservé à la communauté OpenStreetMap. Une autre adresse se met dans
  `FOULEE_OVERPASS`. Sans réponse, la page s'en passe et le dit. Quand ce qu'on garde change de forme (`alentours.VERSION`),
  l'ancienne lecture sert jusqu'à la nouvelle.
- *« Explorer »* (`explorer.py`) garde la trace de chaque sortie à un mètre près (`parcours_traces`, dans la base du membre : 2 ko
  par sortie), et la page les dessine l'une sur l'autre (`parcours-chaleur.js`), sans rien ramener aux rues du plan. Colorier les
  rues proches d'une trace en marquait où l'on n'était jamais passé. Une voie est « courue » si une trace l'a longée à 10 ou 15 m
  près et avec le même cap (`parcours_sens`) ; les autres, en violet, sont celles que « Un parcours qui en découvre » va chercher.
  Les traces de plus de six mois ne sont là que si on les demande : le réglage `fit_auto_jours`, et `garmin/sync.older_files`,
  100 fichiers par synchro.
- *Fraîcheur* (`fraicheur.py`) : les traces des séances sont rangées en cases de 30 m, un an en arrière ; la fraîcheur d'un
  parcours est la part prise nulle part depuis 90 jours. La zone habituelle vient des mêmes cases.
- *Le sol* : le revêtement écrit dans OpenStreetMap, sinon le type de voie ; « sol inconnu » quand ni l'un ni l'autre ne le dit. Une
  allée (`highway=footway`) sans sol ni lumière en est une : elle coûte au moteur comme ce qu'on ne veut pas, route ou chemin.
- *Calendrier* : un parcours prévu y est un événement `parcours:ID` (gardé quand le calendrier Garmin est relu), ou s'attache à
  la séance de course du jour. Il ne part pas au coach.
- *Montre* (`relais/garmin_parcours.py`) : par la Courses API de Garmin, à activer sur l'appli du portail développeur ; chaque
  membre donne son accord (« Courses ») sur la page de Garmin. Un parcours renvoyé remplace le précédent.

### Les montres COROS

Un membre peut relier une montre COROS comme une Garmin : Réglages → Connexions → « Montre COROS ». Ouvertes à
tous depuis le 28 décembre 2026 ; `/admin` → Fonctions → « Montres COROS » les retire. Ce qui marche et ce qui manque :
[le guide des montres COROS](https://www.foulee-coach.com/guide-coros.pdf).

**Rien à demander à COROS.** Depuis septembre 2026, il ouvre le même accès à toutes les applications ([Build on COROS
MCP](https://support.coros.com/hc/en-us/articles/53181619102996-Build-on-COROS-MCP)) : Foulée s'y inscrit tout seul au premier
compte relié, sans dossier, sans clé et sans secret à garder. Le membre se connecte chez COROS et accepte ; ses jetons (30 jours,
renouvelés par la synchro) sont chiffrés dans `relais.db` comme ceux de Garmin.

- **Ce qui arrive** (`foulee/coros/sync.py`) : les séances et leur fichier .fit (courbes, tours, trace), les nuits, la VFC, les pas,
  la FC de repos, le stress, la VO2max, le seuil, la récupération, et le calendrier COROS avec ses étapes (sans lien à coller : la
  vue « Calendrier » arrive avec la montre, et repart avec elle s'il n'y a ni coach ni autre calendrier). COROS ne prévient pas :
  la synchro du compte va voir (au rythme choisi dans Réglages → Synchro et calculs, et toutes les 20 minutes de 6 h à 23 h pour
  une séance ou une nuit de plus). Il donne 50 fichiers par jour : un long historique arrive en plusieurs jours, le plus récent
  d'abord. Foulée calcule lui-même la zone habituelle de VFC, la charge (TRIMP) et les records, que COROS ne donne pas.
- **Ce qui part** (`foulee/relais/coros.py`) : les séances de l'Atelier, du coach et du plan, dans le calendrier COROS, jusqu'à 90
  jours à l'avance ; les parcours, dans l'appli COROS. Course, trail et vélo seulement : COROS ne prend pas encore le renfo. Il ne
  laisse pas retirer une séance envoyée : supprimée dans Foulée, elle y reste sous le nom « Annulée : … ». Une séance de l'Atelier
  se voit tout de suite dans le calendrier de Foulée ; renvoyée le même jour elle se corrige, un autre jour elle s'y ajoute.
- **Deux montres à la fois**, le temps d'en changer : les données se suivent, une sortie enregistrée par les deux ne compte qu'une
  fois, et le membre choisit où partent ses séances. Délier l'ancienne ne fait pas perdre ce qu'elle a apporté.
- **Une COROS d'avant sa Garmin** (`coros.PAST`) se relie juste pour ses anciennes séances : deux ans, à compter de la dernière, même
  rangée depuis des mois. Ni ses nuits, ni son calendrier ; ses séances prévues partent toujours sur la Garmin, et une fois tout lu
  Foulée ne retourne plus chez COROS. « En faire ma montre » (Réglages → Connexions) la reprend comme une montre entière.
- **Une Garmin d'avant sa COROS** : sa liaison ne donne rien d'ancien, c'est la clé API personnelle qui importe l'historique. Une
  sortie déjà venue de COROS laisse la place à celle de Garmin (`coros.sync.drop_twins`).

`foulee/relais/montres.py` est le seul endroit qui sait quelle marque a chacun ; les autres modules passent par lui. Les réponses
de COROS sont des phrases en anglais, et il renomme parfois ses outils sans prévenir. Pour voir ce que Foulée en comprend :

```bash
sudo foulee relais coros                      # qui a relié une COROS, et depuis quand
sudo foulee relais coros tester               # COROS répond-il au serveur ? (sans compte)
sudo foulee relais coros verifier IDENTIFIANT # outil par outil, ce qui est lu ; chiffres, noms et lieux masqués : à recopier sans risque
sudo foulee relais coros relire IDENTIFIANT   # relire les réponses gardées, après une correction de la lecture
```

`verifier` marque chaque lecture : « ✓ » comprise, « – » COROS n'a encore rien de ce genre pour ce compte (pas de montre, pas encore de
nuit), « ! » pas comprise. Il montre aussi les libellés dont Foulée ne se sert pas encore.

### La montre, les messages, les notifications

**Avec un câble** : chaque séance se télécharge aussi en **fichier .fit** (« Fichier .fit »). Montre branchée en
USB, il se copie dans le dossier `GARMIN\NewFiles` ; débranchée, la montre la range dans Entraînement →
Entraînements. Le coach peut télécharger le même fichier, avec les allures de l'élève, depuis sa fiche.

Si l'élève répond « oui » à « Ton coach fait-il partie de ton club ? » (Réglages → Coach et élèves), le logo du club s'affiche sur la carte du coach.
**Messages** : une conversation par élève, le fil du groupe (le coach y épingle ses annonces) et un
fil sous chaque séance ; Foulée relève les nouveautés toutes les minutes (badge dans la colonne). L'extrait
part après chaque synchro.

**Notifications** (Réglages → Club et coach → Notifications) : le relais prévient l'élève d'une séance reçue,
modifiée ou annulée et d'un message, et le coach du message d'un élève, même Foulée fermé.

- **« M'avertir sur ce téléphone »** (en ligne, `relais/push.py`, `enligne_push.py`, `static/js/avertir.js`, `static/sw.js`) : les
  notifications du navigateur (Web Push), sans autre appli ; toucher la notification ouvre la séance ou le message, dans le bon
  compte si le navigateur en a plusieurs d'ouverts. Le texte part chiffré pour l'appareil (RFC 8291) et signé (VAPID, clé tirée au
  premier besoin, dans les secrets : `relais-push-cle`). L'abonnement suit la session du navigateur : se déconnecter, changer de
  mot de passe ou fermer son compte le coupe. Un téléphone le perd parfois : Foulée le reprend en s'ouvrant. Sur iPhone, il faut
  d'abord l'écran d'accueil (iOS 16.4). Les heures calmes sont tenues ici (`push_attente`), une seule sonnerie par séance ou par
  conversation au matin.
- **ntfy** (appli gratuite, sans compte : on scanne un QR code), pour qui le préfère ; c'est lui qui retient pendant les heures calmes.
- **Par e-mail** : l'adresse se confirme avec un code à six chiffres reçu à cette adresse.

Heures calmes (tout attend leur fin), détail masqué au choix. En ligne, **le récap du dimanche** (`foulee/enligne_recap.py`, coupé au départ) envoie la semaine en cinq
lignes le dimanche à 20 h, sans donnée de santé, avec un lien qui l'arrête (`/recap/arret`) ; 200 envois par jour au plus,
pour laisser passer les codes. Pour les e-mails, l'administrateur branche une fois un service d'envoi sur la machine du relais
(Brevo par défaut, gratuit jusqu'à 300 e-mails par jour, ou tout autre SMTP) :

```bash
sudo foulee relais email                 # serveur SMTP, identifiant, clé SMTP (ne s'affiche pas), expéditeur
sudo foulee relais email tester ADRESSE  # un e-mail d'essai
```

**Essayer avec un élève fictif** : dans ta vraie installation, relie-toi comme coach et crée un code
d'invitation ; passe en mode démo, puis Réglages → Coach et élèves → « J'ai un code d'invitation ». L'élève
fictif partage ses 4 semaines de séances fictives ; revenu à tes données, tu le vois dans « Mes élèves ». Le
mode démo a sa propre place dans le coffre : son jeton ne remplace pas celui de ton compte coach.

Sécurité : mots de passe (10 caractères au moins) gardés seulement en empreinte scrypt ; dans Foulée, un jeton
de connexion rangé dans le coffre, comme la clé Garmin ; 5 essais faux, puis 15 minutes d'attente ; un
changement de mot de passe ferme les autres sessions. La connexion se fait depuis le PC où tourne Foulée (ou
par Tailscale), jamais en clair sur le réseau de la maison.

## Publier une version (canaux main et beta)

- **`main`** = canal stable, **`beta`** = canal bêta. Les serveurs suivent l'une ou
  l'autre branche ; les PC suivent les versions publiées sur GitHub (une bêta y est
  une « pré-version »).
- **Publier, c'est changer le numéro de version** dans `pyproject.toml` et
  `foulee/__init__.py` : une bêta s'écrit `0.5.0b1`, `0.5.0b2`…, la version stable
  `0.5.0`. Ses nouveautés vont en tête de `CHANGELOG.md` : ce sont elles que Foulée
  affiche avant la mise à jour.
- **Depuis la 0.8.6, la version installée n'est plus suivie** : Foulée en ligne prend le relais, et
  l'application l'annonce en haut de chaque page. Pousser une version ne construit donc plus rien pour Windows et
  Mac : les serveurs (relais, Foulée en ligne) suivent `main` et `beta` directement, et seuls les tests Linux
  tournent.
- Le workflow `.github/workflows/windows.yml` reste lançable à la main (Actions → Windows et Mac → Run workflow), sur
  la branche de la version : tests sous Windows et macOS, `Foulee-Setup-<version>.exe` (`packaging/build.ps1`) et
  les `.dmg`, leurs essais de bout en bout, puis publication de la version (étiquette `v<version>`, empreintes
  SHA-256) si elle n'existe pas encore — une bêta depuis `beta`, une version stable depuis `main`. Sinon, il
  construit sans publier : les fichiers restent dans les artefacts de l'exécution.

## Faire évoluer Foulée

**Avec Claude Code** : `CLAUDE.md`, à la racine, donne à Claude les règles du projet (français, travail sur `beta`,
tests avant chaque envoi, sécurité, plan du code) ; `.claude/settings.json` ses permissions (tests et lecture de Git
sans demander, `git push` et fusions après accord) ; `.claude/commands/` trois commandes : `/tests`, `/pousser-beta`
et `/version 0.8.7b1`. Les notes personnelles vont dans `CLAUDE.local.md`, ignoré par Git.

**La notice de Foulée en ligne** (`foulee/site/notice-foulee-en-ligne.pdf`, servie en `/notice.pdf` sur le site et
l'appli) est la référence complète : chaque écran, chaque réglage, chaque calcul. Elle se reconstruit après un
changement d'interface :

- le texte : un fichier par chapitre dans `docs/notice/chapitres/` (`docs/notice/notice.html` : le style, la couverture
  et le sommaire). Une capture s'y écrit `{{FIG:nom|légende|largeur en mm}}`, un renvoi `<a href="#id" data-r></a>`,
  les mots de l'index `data-ix="terme;autre terme"` ;
- les tableaux des tuiles, des métriques, des exercices, du matériel et des plans viennent du code
  (`scripts/notice/references.py`, `{{REF:nom}}`) : rien à recopier ;
- **les tableaux de réglages** (`16-parcours.html` pour « Parcours », `28-tous-les-reglages.html` pour le reste) s'écrivent à la
  main, mais chaque ligne porte la clé de son réglage (`data-p`, `data-cle`). `tests/test_notice.py` compare ces clés, les
  limites et les valeurs de départ au code : un réglage ajouté, retiré ou changé sans sa ligne fait échouer les tests ;
- `scripts/notice/demo_en_ligne.py` (un Foulée en ligne de démonstration, comptes et données fictifs), puis
  `scripts/notice/captures.py` et `scripts/notice/captures_notice.py` (les captures, avec Playwright) ;
- les captures de « Parcours » ont besoin d'une carte : `scripts/notice/carte_demo.py` fabrique celle d'un coin aux villages
  inventés et lance le moteur dessus, puis la démo se relance avec `FOULEE_PARCOURS=http://127.0.0.1:17779`, et
  `scripts/notice/captures_parcours.py` les prend ; la même carte répond aussi à la place du serveur Overpass ;
- `scripts/notice/pdf.py docs/notice/notice.html CAPTURES foulee/site/notice-foulee-en-ligne.pdf --largeur=1400 --qualite=74` : le sommaire
  cliquable, les numéros de page, l'index et les signets se font tout seuls (`scripts/notice/sommaire.js`).

Voir l'en-tête de chaque script. **La présentation pour les membres de l'ACCT** (13 pages en paysage, servie en `/presentation.pdf`)
part des mêmes captures : `docs/presentation-acct/presentation.html`, puis
`scripts/notice/pdf.py … foulee/site/presentation-foulee-acct.pdf --sans-pied --largeur=2200`.

**Le site** (`foulee/site/`, servi par `foulee/vitrine.py`) : des pages HTML sans script. Ses trois téléphones viennent de la même
démonstration : `scripts/notice/captures_site.py DEMO foulee/site/images`.

**Les guides** (`docs/guides/`, mise en page commune `guide.css`) prennent les mêmes captures : ceux de l'élève, du coach, de
l'Atelier, de Parcours et des montres COROS. Chacun part sur le site et dans l'appli à son adresse (`/guide-eleve.pdf`,
`/guide-atelier.pdf`… : `vitrine.GUIDES`) :
`scripts/notice/pdf.py docs/guides/guide-eleve.html CAPTURES foulee/site/guide-eleve-foulee-en-ligne.pdf
--pied="Foulée en ligne · guide de l'élève"`. Les séances toutes faites et leurs dessins viennent du code de l'Atelier
(`references.py`, avec Node.js). Celui des montres COROS a ses captures à lui (`FOULEE_COROS=1` pour la démonstration, puis
`scripts/notice/captures_coros.py`).

```
foulee/
  garmin/          connecteur Garmin : client (rythme, reprises), parseurs, synchro, diagnostic
  coros/           montres COROS : client (inscription, accord, appels), lecture des réponses, séances, synchro
  withings/        connecteur Withings : appli et jetons (OAuth par la page relais), lecture des mesures, synchro, vue
  desktop.py       application Windows : icône près de l'horloge, synchro auto, une seule copie
  web.py           l'entrée de l'interface : contrôle des requêtes, profil visé, puis les parties de api/
  api/             l'API de l'interface (/api/...), par sujet : tableau (démarrage, courbes, Accueil, séances, vues),
                   profils (et réglages), machine (synchro, accès réseau, mises à jour, clé, dossier, Claude Desktop),
                   services (Withings, Strava, calendrier), coachs (« Mon coach », « Mes élèves ») ; commun.py : ce
                   qu'elles partagent. Chacune a une fonction install(ctx) qui déclare ses adresses
  enligne.py       Foulée en ligne : connexion, inscription, montre du compte, synchro automatique, lancement
  enligne_*.py     compte (la session et l'espace), pages (vues sans être connecté), club (réglages diffusés),
                   accueil (« À compléter »), recap (l'e-mail du dimanche), retours (« Un bug, une idée ? »), admin
                   (la page /admin), admin_api (ses adresses), admin_code (le code pour y entrer), donnees (tout
                   emporter dans un .zip), depart (supprimer son compte, avec relais/departs.py) et push (« M'avertir
                   sur ce téléphone », avec relais/push.py)
  statique.py      les fichiers de l'interface à une adresse qui change avec leur contenu (/static/v-…/) : le
                   navigateur les garde jusqu'à la version suivante
  reseau.py        en ligne, les adresses données par un membre (calendrier, ntfy, notifications) ne mènent que sur Internet
  updates.py       mises à jour (versions GitHub du PC, canaux stable et bêta)
  retours.py       aide et retours : adresses des sujets GitHub, dépôt public ou privé
  utilisateurs.py  profils : liste, profil courant (cookie signé), codes, accès de Claude
  datadir.py       dossier des données : déplacer, utiliser, importer
  claude_desktop.py  configuration de Claude Desktop (toutes ses variantes)
  vault.py         secrets : clé Garmin, accès Withings, jeton GitHub (Gestionnaire d'identification Windows)
  keyinput.py      lecture de la clé (presse-papiers, nettoyage) sans jamais l'afficher
  sync.py          chef d'orchestre des sources : Garmin, Withings (ajouter Strava = une entrée ici)
  db.py            schéma SQLite (et sa mise à niveau), réglages
  metrics.py       catalogue des métriques (libellés, unités, formats) et données brutes de Garmin
  analysis.py      tous les calculs (séries, charge, zones, postes, objectif, allures VMA, forme du jour…)
  renfo.py         renfo : exercices du résumé de Garmin Connect, noms en français, muscles travaillés,
                   équilibre avant / arrière
  schedule.py      horaires de travail : bureau, 2x8, 3x8, 5x8, cycle personnalisé, congés
  zones.py         méthodes des zones FC et d'allure
  reglages.py      contrôle des réglages, export et import
  profile.py       prénom, logo, photo de profil
  club.py          mon club FFA : numéro, saisons, fiche collée depuis athle.fr, licence, liens
  views.py         types de tuiles et vues par défaut
  access.py        mot de passe du réseau local (empreinte, cookie signé, anti-acharnement)
  mcp_server.py    outils pour Claude Desktop
  uninstall.py     ménage avant désinstallation
  demo.py          données fictives
  static/          interface (HTML/CSS/JS, ECharts et Leaflet embarqués), appli installable (manifest, sw.js)
packaging/         installateur Windows (Inno Setup), construction et essai de bout en bout
docs/              site (GitHub Pages) : confidentialité, présentation et guides, ancienne page relais de Withings
scripts/           installation et mise à jour : archive Windows (.ps1), serveur Linux (.sh, maj_serveur.py)
tests/             tests, dont un faux serveur Garmin et un faux Withings pour tester toute la chaîne
```

Pour une nouvelle source : un dossier à côté de `garmin/` qui écrit dans les mêmes
tables (`daily`, `activities`, `laps`, `streams`) avec sa propre valeur de `source`,
puis une entrée dans `sync.SOURCES`. Les vues, les calculs et Claude en profitent
sans autre changement.

Tests : `uv run pytest`.

## La version installée, plus suivie

**Depuis la 0.8.6 (1er décembre 2026), cette version ne reçoit plus rien** : Foulée en ligne la remplace. Elle continue de
marcher, et tes données restent sur ta machine. Pour changer : crée ton compte sur
[app.foulee-coach.com](https://app.foulee-coach.com), relie ta montre, puis désinstalle-la (section 7). La suite reste là pour
ceux qui l'ont encore.

C'est un hub local de données sport et santé. Foulée récupère tes données Garmin grâce
à ta clé API personnelle (et, si tu veux, tes mesures **Withings** : balance,
tensiomètre, Sleep Analyzer), les range dans une base sur ton PC, et les met à
disposition de deux façons :

- une **interface** dans ton navigateur (http://127.0.0.1:8770), faite de vues et de
  tuiles que tu composes toi-même ;
- un **serveur MCP pour Claude Desktop**, pour poser tes questions à Claude directement.

Sur Windows, Foulée s'installe comme n'importe quel programme et tourne en
arrière-plan, avec son icône près de l'horloge ; **sur Mac** (bêta), c'est une application à glisser dans
Applications, avec son icône dans la barre des menus (section 1 bis). Installé sur un serveur à la maison,
il s'ouvre aussi **sur ton téléphone**, de partout, comme une appli (section 9).

**Son manuel** (PDF, 79 pages, arrêté à la 0.8.3) : la présentation, l'installation pas à pas, la clé API Garmin,
chaque vue et chaque réglage, l'Atelier, Foulée sur ton téléphone, et Foulée Coach côté élève et côté coach :
[docs/presentation/Foulee-manuel.pdf](docs/presentation/Foulee-manuel.pdf).

Aucun service intermédiaire : ta machine parle directement à Garmin (client Python
officiel de Garmin) et à Withings, et tout est stocké chez toi.

```
Garmin (API personnelle) ─┐
                          ├─►  connecteurs + synchro  ──►  base locale (SQLite + fichiers FIT)
Withings (API publique) ──┘                                   │
                                                     moteur d'analyse
                                                     ┌────────┴────────┐
                                              serveur MCP         serveur web local
                                                   │                    │
                                            Claude Desktop        interface (navigateur)
```

### 1. Installer Foulée sur Windows

En images : partie 2 du [manuel](docs/presentation/Foulee-manuel.pdf).

1. Télécharge **`Foulee-Setup-<version>.exe`** sur la page des versions :
   https://github.com/willyl02/foulee/releases (pas besoin de compte GitHub).
2. Double-clique dessus. Pas besoin d'être administrateur : Foulée s'installe pour toi
   seul, dans `%LOCALAPPDATA%\Programs\Foulee`.
   Si Windows affiche « Windows a protégé votre ordinateur », clique sur
   « Informations complémentaires » puis « Exécuter quand même » (l'installateur
   n'est pas signé par un éditeur payant).
3. Deux cases te sont proposées : l'icône sur le Bureau, et le **lancement à
   l'ouverture de session** (conseillé : c'est ce qui permet la synchro automatique).
4. À la fin, Foulée s'ouvre dans ton navigateur sur sa **page d'accueil**, qui te
   guide en trois étapes :
   1. **ta clé API Garmin** (section 2) : colle-la, Foulée la fait vérifier par Garmin
      avant de l'enregistrer ;
   2. **le premier import** : choisis depuis quand (2 ans conseillé) ; compte quelques
      minutes, tu peux utiliser l'interface pendant ce temps ;
   3. **Claude Desktop** (facultatif) : un bouton relie Foulée à Claude (section 4).

Pas de clé sous la main ? Le bouton « Découvrir avec des données fictives » ouvre une
démo complète ; le bandeau « Quitter la démo » te ramène à tes vraies données.

Ensuite, Foulée tourne en arrière-plan avec son **icône près de l'horloge** (dans la
flèche « ^ » si Windows la range) : un clic ouvre l'interface, un clic droit propose
**Synchroniser maintenant**, **Lancer au démarrage de Windows** et **Quitter Foulée**.
Tant qu'il tourne, la synchro se fait toute seule, **toutes les 3 heures** par défaut
(au réveil du PC si elle a été manquée ; rythme réglable, voir plus bas), et entre deux,
Foulée **guette tes nouvelles séances** : toutes les 20 minutes, un seul appel léger à
Garmin, et la synchro part dès qu'une séance arrive dans Garmin Connect. Relancer
Foulée depuis le menu Démarrer rouvre simplement l'interface.

L'interface s'ouvre dans **sa propre fenêtre**, sans barre d'adresse, d'onglets ni de favoris (le mode
application de Microsoft Edge, toujours présent sous Windows 10 et 11 ; Chrome à défaut), avec son icône
dans la barre des tâches. Tu préfères un onglet de ton navigateur ? **Réglages → Application → Ouvrir
Foulée → Dans mon navigateur**. Fermer la fenêtre n'arrête pas Foulée, qui reste près de l'horloge.

### 1 bis. Installer Foulée sur Mac (bêta)

L'application Mac fonctionne comme celle du PC : l'interface, la synchro automatique, Claude Desktop, les
mises à jour toutes seules. Il faut macOS 11 (Big Sur) ou plus récent.

1. Sur la page des versions (https://github.com/willyl02/foulee/releases), télécharge le `.dmg` de ton Mac :
   **`Foulee-<version>-mac-arm64.dmg`** pour un Mac **Apple Silicon** (puce M1, M2, M3, M4…), ou
   **`Foulee-<version>-mac-intel.dmg`** pour un Mac **Intel**. Pour savoir : menu Pomme (en haut à gauche) → **À propos de ce Mac**,
   ligne « Puce » (Apple M…) ou « Processeur » (Intel).
2. Ouvre le `.dmg` et **glisse Foulée sur le dossier Applications**. Éjecte ensuite le `.dmg`.
3. **Premier lancement** : l'application n'est pas signée par Apple (il faudrait un abonnement développeur
   payant), alors macOS refuse d'abord de l'ouvrir (« Foulée n'a pas été ouvert » ou « Apple ne peut pas
   vérifier… »). Clique sur **Terminé** (pas sur « Placer dans la corbeille »), puis :
   - ouvre **Réglages Système → Confidentialité et sécurité** ;
   - tout en bas, à côté de « Foulée a été bloqué… », clique sur **Ouvrir quand même** ;
   - confirme avec ton mot de passe (ou Touch ID), puis **Ouvrir**.

   C'est à faire une seule fois : ensuite, Foulée s'ouvre normalement, et ses mises à jour aussi.
   (Sur macOS 14 et plus ancien, un clic droit sur Foulée dans Applications → **Ouvrir** suffit aussi.)
4. Foulée s'ouvre sur sa **page d'accueil**, comme sur Windows : ta clé API Garmin, le premier import, et
   Claude Desktop si tu l'utilises.

Ensuite, Foulée tourne en arrière-plan avec son **icône dans la barre des menus** (en haut à droite de
l'écran, le F rouge et blanc ; pas d'icône dans le Dock) : **Ouvrir Foulée**, **Synchroniser maintenant**,
**Lancer à l'ouverture de session** (conseillé : la synchro automatique en dépend) et **Quitter Foulée**.
L'interface s'ouvre dans sa propre fenêtre si **Google Chrome** ou **Microsoft Edge** est installé (Safari
n'a pas de mode application), sinon dans ton navigateur. Ta clé API Garmin est rangée dans le **Trousseau**
de macOS. Tes données sont dans `~/Library/Application Support/Foulee/donnees`.

**Désinstaller sur Mac** : quitte Foulée (barre des menus → Quitter Foulée), décoche avant « Lancer à
l'ouverture de session », puis glisse **Foulée** d'Applications vers la Corbeille. Tes données restent dans
`~/Library/Application Support/Foulee` : supprime ce dossier si tu n'en veux plus (et l'entrée « Foulee »
du Trousseau, dans l'app Trousseau d'accès).

#### Tu avais installé Foulée avec l'archive (dossier `C:\Users\<toi>\Foulee`) ?

1. Dans ce dossier, double-clique sur **`Desinstaller-Foulee.cmd`** et réponds **N**
   à la question sur la clé : la nouvelle version la retrouve dans le Gestionnaire
   d'identification Windows. (Il retire la tâche planifiée, le raccourci et l'entrée
   de Claude Desktop ; tes données restent dans `data`.)
2. Installe `Foulee-Setup.exe` comme ci-dessus.
3. L'accueil te propose **« Reprendre ces données »** : ta base et tes fichiers FIT
   sont copiés depuis `C:\Users\<toi>\Foulee\data`, rien à réimporter de chez Garmin.
4. Relie Claude Desktop (étape 3 de l'accueil).
5. Une fois rassuré, supprime l'ancien dossier `C:\Users\<toi>\Foulee`.

### 2. Ta clé API Garmin

1. Ouvre la page **API personnelle** de Garmin Connect, sur le web et connecté :
   https://connect.garmin.com/app/settings/personalApiToken
   (ou Paramètres → API personnelle).
2. **Créer une clé**, accepte les conditions, choisis la durée (**1 an** conseillé),
   puis **Créer**.
3. **Copie la clé** avec le bouton « Copier » de Garmin, colle-la dans Foulée (accueil,
   ou **Réglages → Clé API Garmin**) puis **Tester et enregistrer**. Garmin ne
   l'affiche qu'une seule fois ; si tu la perds, régénère-la et recommence.

Foulée la range dans le **Gestionnaire d'identification Windows** (entrée « Foulee ») :
ni l'interface ni Claude ne la voient ensuite. Ne la colle jamais dans une conversation
ni dans un fichier, et ne fais pas de capture d'écran tant qu'elle est affichée.

**Clé perdue, expirée ou régénérée ?** Garmin t'envoie un e-mail environ une semaine
avant l'expiration. Si Garmin refuse ta clé, un bandeau rouge le signale et la synchro
se met en pause : crée une nouvelle clé, puis **Réglages → Clé API Garmin → Remplacer
la clé**. Pour l'effacer de ce PC : **Supprimer la clé sur ce PC**.

#### Relier ton compte Withings (facultatif)

Balance, tensiomètre, Sleep Analyzer, montre Withings : Foulée récupère aussi tes
pesées (avec la composition corporelle), ta tension, tes nuits et tes pas. Une vue
**Withings** s'ajoute alors juste après l'Accueil, et les mesures Withings sont dans
toutes les tuiles (catégorie « Withings ») et dans Claude Desktop.

Withings ne donne pas une simple clé comme Garmin : chacun crée sa propre « appli »
(gratuite) sur le site de Withings pour développeurs. **Réglages → Withings** guide
pas à pas ; compte une dizaine de minutes, une seule fois, de préférence depuis le PC :

1. **Crée ton appli Withings** sur le
   [tableau de bord développeur de Withings](https://developer.withings.com/dashboard/),
   connecté avec ton compte Withings habituel : *Withings public cloud* → **Create an
   application** → **Public API integration**. Dans le formulaire : *Target
   environment* **Development**, un nom (« Foulée »), une description, et dans
   **Registered URLs** exactement cette adresse (bouton « Copier » dans Foulée) :
   `https://relais.foulee-coach.com/withings/` (avant la 0.8.3 :
   `https://willyl02.github.io/foulee/withings/`, à garder ou à compléter par la nouvelle)
2. **Colle le ClientID et le Secret** affichés par Withings dans Foulée, puis
   **Enregistrer**. Comme la clé Garmin, ils vont dans le Gestionnaire d'identification
   Windows (sur un serveur : dans un fichier que seul Foulée lit) et ne se règlent que
   depuis la machine elle-même ou par Tailscale.
3. **Connecter mon compte Withings** : la page de Withings s'ouvre, clique sur **Allow
   this app**. Tu reviens tout seul dans les Réglages, et le premier import démarre.
   Ensuite, tes mesures arrivent avec la synchro, toutes les 3 heures par défaut.

**Pourquoi une page relais ?** Après « Allow », Withings renvoie ton navigateur vers
une adresse publique en https, enregistrée dans ton appli : il refuse l'adresse de ton
PC. Cette adresse est une petite page de Foulée servie par le relais Foulée
(`foulee/relais/withings.html` ; avant la 0.8.3, la copie `docs/withings` publiée par GitHub Pages), la même
pour tout le monde : elle renvoie aussitôt ton navigateur vers
ton Foulée, et seulement vers une adresse de la maison (le PC, le réseau local,
Tailscale). Elle ne garde rien. Elle voit seulement passer un code à usage unique,
valable 30 secondes et inutilisable sans ton Secret, qui ne quitte jamais Foulée.

Bon à savoir : Withings demande un abonnement **Withings+** aux comptes créés après le
12 octobre 2026 pour partager leurs données avec une appli comme Foulée. Chaque profil
relie son propre compte Withings. Si Withings retire l'accès (supprimé dans ton compte
Withings, ou connexion expirée), un bandeau te propose de reconnecter le compte.
**Déconnecter Withings** arrête la synchro de tes mesures et retire la vue ; les
mesures déjà importées restent.

#### Relier ton compte Strava (facultatif, en lecture seule)

Une montre Coros, Suunto, Polar ou Apple, un compteur de vélo, une séance de
musculation notée sur Strava : ces séances rejoignent les tiennes dans toutes les vues
(listes, volumes, charge, renfo). Avec une montre Garmin, Strava apporte aussi le titre,
la description et les kudos de tes séances, affichés sur la séance Garmin. Sans montre
Garmin, Foulée fonctionne avec Strava seul.

**Ce que Strava impose** (son accord et sa politique d'API du 1er juin 2026), et que
Foulée applique :

- **Lecture seule** : Foulée ne demande que les droits `read` et `activity:read_all`.
  Strava lui-même l'empêche alors de publier, modifier ou effacer quoi que ce soit. Les
  seuls envois servent à l'autorisation (obtenir, renouveler et retirer l'accès).
- **Un cache de 48 heures, pas une archive** : Strava interdit de garder ses données
  (7 jours au plus, et une séance effacée sur Strava doit disparaître sous 48 heures).
  Elles vont dans un fichier à part (`strava-cache.db`, dans le dossier du profil), relu
  à chaque synchro ; ce qui n'a pas été relu depuis 48 heures n'est plus montré, puis
  effacé. PC éteint deux jours : tes séances Strava reviennent avec la synchro suivante.
- **Pas pour l'IA** : Strava interdit de confier ses données à une IA. Claude Desktop ne
  voit donc aucune donnée Strava dans Foulée (le connecteur ne lit pas ce fichier, et ne
  lance jamais de synchro Strava). Pour parler de tes séances Strava avec Claude, branche
  le connecteur Strava officiel dans Claude.
- **Un abonnement Strava pour créer l'appli** : depuis juin 2026, l'API de Strava est
  réservée à ses abonnés. Le profil principal crée une appli pour toute l'installation ;
  les autres profils s'y connectent sans abonnement, une fois l'appli passée à
  10 athlètes dans les réglages API de Strava.

**Réglages → Strava** guide pas à pas :

1. **Crée l'appli Strava de Foulée** dans les
   [réglages API de Strava](https://www.strava.com/settings/api) : un nom **sans le mot
   « Strava »** (Strava le refuse), la catégorie *Visualizer*, et dans **Authorization
   Callback Domain** l'adresse de ton Foulée sans le port (`127.0.0.1` sur le PC, le nom
   Tailscale du serveur ; bouton « Copier » dans Foulée). Strava demande ensuite une
   image : prends l'icône de Foulée, jamais le logo de Strava.
2. **Colle le Client ID et le Client Secret** dans Foulée : ils vont dans le coffre,
   comme la clé Garmin, depuis la machine elle-même ou par Tailscale seulement.
3. **Connecter mon compte Strava**, puis **Autoriser** chez Strava : tu reviens dans les
   Réglages et le premier import démarre.

**Doublons** : une séance que Garmin a déjà donnée ne compte qu'une fois. Foulée
reconnaît la copie Strava (Strava indique qu'elle vient de Garmin Connect, ou les deux
se recouvrent au moins de moitié dans le temps) et garde la séance Garmin, plus riche.

**Renfo noté sur Strava** : l'API de Strava ne donne pas les exercices d'une séance de
musculation (elle sait seulement les recevoir). Foulée lit ceux que la description
énumère, comme le font Hevy ou Strong, ou une note à la main (« Squat 4x10 @ 60 kg ») ;
leurs noms restent tels qu'écrits, souvent en anglais, comme on les dit à la salle.

**Sources** : chaque tuile dit d'où viennent ses chiffres, à côté de son titre
(« Garmin · Strava (Wahoo ELEMNT BOLT) », « Withings »), comme Garmin le demande ; une
séance Strava propose le lien **View on Strava**. Quotas : Strava limite les appels
(100 par quart d'heure, 1 000 par jour pour une appli à un athlète) ; Foulée garde de la
marge et complète le détail des séances au fil des synchros.

#### Relier ton calendrier d'entraînement (facultatif)

Tes séances prévues (plan Garmin Coach, entraînements programmés) et tes courses, depuis
ton calendrier Garmin Connect, face à ce que tu as réellement fait :

1. Sur [connect.garmin.com](https://connect.garmin.com/modern/calendar), depuis un
   ordinateur : ouvre le **calendrier**, clique sur les **trois points** en haut à droite,
   puis **Publier le calendrier**, et copie le lien proposé. Un agenda Google (« Adresse
   secrète au format iCal ») ou celui du club (lien `.ics` ou `webcal://`) marche aussi.
2. Colle-le dans **Réglages → Calendrier** : Foulée le lit une première fois, puis ajoute
   la vue **Calendrier** juste après l'Accueil. (Elle arrive aussi quand tu te relies au
   relais du club, comme coach ou comme élève : les séances proposées par le coach y sont.)

Ce que tu obtiens :

- **La vue Calendrier** : la prochaine course avec son compte à rebours et les prochaines
  séances, puis le mois jour par jour (séances prévues, courses, séances faites). Chaque
  séance prévue a son **esquisse** : une barre par étape, aussi large que sa durée, aussi
  haute que son intensité, aux couleurs des allures VMA (lue dans le texte de la séance,
  « 3 × 10 min à 85 % VMA » ; devinée de son nom, en pâle, quand il n'y a pas de chiffres).
  Garmin ne publie que le titre de ses séances : quand il ne donne pas leur durée, Foulée le
  dit, sans en inventer une.
  Un clic sur un jour donne le détail : l'esquisse en grand, la consigne de la séance,
  l'heure et le lieu d'une course, la séance faite (un clic l'ouvre). Sur téléphone, des
  pastilles remplacent les titres.
- **Dans « Ta semaine »** (Accueil) : les séances prévues de chaque jour, cochées quand
  elles sont faites, barrées quand elles sont manquées, et le bilan de la semaine
  (« Prévues 4/6 faites »).
- **Fait ou manqué** : une séance du même sport le même jour rend une séance prévue
  « faite » (une course à pied ou un trail pour un footing, du renfo pour le renfo) ; un
  jour passé sans rien de tel la rend « manquée ». Avec plusieurs séances prévues le même
  jour (la tienne et celle du coach), chaque séance faite va à celle qui lui ressemble le
  plus : le nom que lui donne la montre (« Saint-Aubin - 21KM-S3-2-Seuil 60 »), puis sa
  durée face à celle prévue. La séance du coach ou de ton plan envoyée sur ta montre, qui
  revient par le calendrier Garmin, ne s'affiche qu'une fois. Le calendrier publié par Garmin ne
  contient que l'avenir, et toute la journée d'aujourd'hui : une séance supprimée dans Garmin, même
  le jour J, s'en va à la lecture suivante. Foulée garde lui-même les jours passés, tels qu'il les a lus. Des jours sans
  lecture (sauvegarde ancienne remise, machine éteinte) sont comblés d'après les séances suivies
  sur la montre, dont l'activité garde le nom (`calendrier.fill_gaps`) ; une séance manquée ces
  jours-là reste inconnue.
- **Relier à la main** : quand l'automatique se trompe, le bouton calendrier à côté d'une
  séance faite (panneau du jour, vue « Calendrier ») la relie à une ou plusieurs séances
  prévues de la veille, du jour ou du lendemain (une course et la sortie prévue autour,
  par exemple). Celles qu'on décoche ne la reprennent plus d'elles-mêmes ; « Revenir à
  l'automatique » oublie ces choix. Les liens survivent aux relectures du calendrier, et
  le coach voit la même chose (table `calendar_links`, `calendrier.set_links`).
- **Retirer une séance manquée** : annulée ou déplacée dans Garmin après coup, elle resterait
  barrée. « Retirer du calendrier », dans le panneau du jour, l'enlève (calendrier Garmin
  seulement : un autre agenda la redonnerait à la lecture suivante).
- **Tes objectifs aussi** : chaque objectif daté (le principal et les secondaires) s'affiche
  comme une course dans la vue « Calendrier » et « Ta semaine », sans calendrier relié s'il
  le faut. Déjà au calendrier ce jour-là, la course n'apparaît qu'une fois
  (`objectifs.with_goals`).
- **Une pastille « Calendrier »** : verte quand la dernière lecture a réussi (le calendrier
  est relu avec la synchro automatique, toutes les 3 heures par défaut), rouge sinon. Si
  la publication est annulée (le lien ne répond plus), la lecture se met en pause et la
  pastille t'envoie coller le nouveau lien ; les séances déjà lues restent.
- **Claude Desktop** voit tes séances prévues et leur état (outil `calendrier`, et `semaine`).

**Le lien est un secret** : il donne ton calendrier à quiconque le connaît. Foulée le
range dans le coffre, comme la clé Garmin, depuis la machine elle-même ou par Tailscale
seulement ; il ne s'affiche plus qu'abrégé (`connect.garmin.com/…a1b2`), ne figure ni
dans la sauvegarde des réglages, ni dans le journal, ni dans les messages d'erreur, et
n'est jamais transmis à Claude. Pour le rendre inutilisable : annule la publication dans
Garmin Connect (une nouvelle publication donne un nouveau lien).

### 3. Utiliser l'interface

| Vue | Contenu |
|---|---|
| Accueil | Bonjour (photo, poste du jour, objectif) ; **ma séance du jour** (rien de prévu : une ligne et la prochaine ; avant : le conseil de la nuit en une phrase, la séance avec son esquisse, ses allures et l'envoi sur la montre, la météo heure par heure et le meilleur créneau selon ton poste ; après : le prévu face au fait, étape par étape (l'allure visée, celle de chaque répétition), le temps par zone, la même analyse que sur la page de la séance, et ton ressenti à envoyer à ton coach) ; objectifs (le principal, et dessous les secondaires à venir), forme du jour face à tes habitudes (chaque signal avec sa petite courbe : FC de repos face à ta moyenne 30 jours, VFC dans ta zone habituelle, sommeil face à ton besoin…), ta semaine (avec les séances prévues si ton calendrier est relié), tes allures selon ta VMA (tableau du club, piste, test VAMEVAL), Body Battery de la journée, records |
| Calendrier | Si tu as relié ton calendrier d'entraînement : ta prochaine course (compte à rebours) et tes prochaines séances, puis le mois jour par jour, séances prévues face aux séances faites |
| Entraînement | Km par semaine, forme et fatigue (charge chronique, aiguë, fraîcheur, ratio), zones FC et d'allure, liste des séances |
| Renfo | Dès ta première séance de renfo détaillée : muscles travaillés (carte du corps face et dos, séries par muscle), régularité face à ton objectif, équilibre avant / arrière (rapport 1:x, paire par paire, semaine après semaine), exercices pour rééquilibrer (combien de séries ajouter pour viser 1:1,5, et lesquels), chaque exercice et sa progression, temps, séries et tonnage par semaine, séances |
| Séance | (En renfo, cardio et souplesse, les tuiles sans rien à montrer, tracé, tours, analyse…, s'effacent.) Résumé (et la séance étape par étape : l'allure visée, celle de chaque répétition), exercices de renfo (avec la carte du corps et l'équilibre avant / arrière de la séance), effet d'entraînement (jauges aérobie et anaérobie de Garmin), effort et récup d'une séance de renfo (temps en série et de récup, FC en fin de série et sa baisse, force estimée, Body Battery, calories…), analyse fraction par fraction (façon intervals.icu : temps, allure, FC moyenne, zone et % du tour dans la zone, à la couleur de la zone et avec l'allure visée, au-dessus des courbes), carte, courbes synchronisées (FC, allure, altitude, cadence…), autres mesures (dynamique de course, puissance, respiration…), tours ou découpage au km |
| Récup & postes | Comparaison d'un poste de travail à l'autre, sommeil, VFC, FC de repos, nuage sommeil → VFC, calendrier |
| Objectifs | Le centre de tes objectifs : le principal (compte à rebours, temps visé, allure cible, part de ta VMA) et les secondaires (courses de préparation…), avec l'équivalence de leur temps sur la distance du principal, les courses de ton calendrier à ajouter d'un clic, les objectifs passés et ton temps réalisé ; puis fractions rapides face à l'allure cible, volume, charge, zones, VO2max |
| Mon club | Si tu l'as coché dans les Réglages : ton club FFA (avec son logo si tu l'as importé), coordonnées, site, carte, ta licence, et son classement sur athle.fr en un clic |
| Withings | Si tu as relié ton compte : dernière pesée et composition corporelle, dernière tension (avec les repères de la Société européenne d'hypertension), dernière nuit, activité, puis les courbes de chaque appareil |

**Tout se modifie** : bouton « Modifier la vue », puis glisse les tuiles, change
leur taille, règle-les (roue dentée) ou ajoute-en. Les tuiles sont rangées par
catégories, avec une recherche. Partout où une tuile demande une métrique, tu peux
choisir parmi celles de Foulée **ou n'importe quelle valeur que Garmin renvoie**
(« données brutes » : SpO2, respiration, dynamique de course, minutes d'intensité…).
« Nouvelle vue » dans le menu crée une vue vide. Les vues s'exportent et s'importent
en JSON.

La tuile **Journée en détail** montre heure par heure la FC, la Body Battery, les
phases du sommeil ou la VFC de la nuit. Ces courbes sont demandées à Garmin quand
la tuile les affiche (un appel par jour), puis gardées dans ta base.

**Rythme de la synchro automatique** (Réglages → Synchro et calculs) : un délai par
source, Garmin et Withings, de 30 minutes à 12 heures (3 heures par défaut). 3 heures est
un bon compromis : séances, nuits et pesées arrivent dans la journée sans solliciter
Garmin et Withings pour rien ; plus rapproché, Foulée redemande sans cesse des données qui
n'ont pas bougé. Pour une donnée tout de suite, le bouton **Synchroniser** suffit. Les
nouvelles séances, elles, n'attendent pas : la veille (toutes les 20 minutes, un appel)
lance la synchro Garmin dès qu'une séance arrive dans Garmin Connect.

**VO2max** : avec la clé API personnelle, Foulée lit la VO2max du jour (service « maxmet » de Garmin,
`/metrics-service/metrics/maxmet/daily/…`, appelé par `get` tant que le client n'en a pas le raccourci) : la valeur
arrondie de la montre (`vo2max`, `vo2max_velo`) et la valeur précise au dixième (`vo2max_precis`,
`vo2max_velo_precis`). Si la clé n'y a pas droit (400, 403), le flux est ignoré sans erreur. Ta montre l'écrit aussi
dans le fichier FIT de chaque séance où elle l'estime, et Foulée l'y lit (les anciennes séances déjà téléchargées sont
relues petit à petit, une soixantaine par synchro). Dans les réglages d'une tuile, la case **« Valeur précise (au
dixième) »** passe d'une version à l'autre, pour chaque métrique qui a les deux (champs `precise` et `rounded` du
catalogue, et les valeurs brutes « …PreciseValue » de Garmin). La tuile **Journée en détail** dessine la Body Battery avec la
courbe la plus fine disponible : le rapport Body Battery découpé en 288 tranches (paramètre `chunks`, un couple min /
max toutes les 5 minutes, raw « body_battery_fin » ; 96 tranches si Garmin refuse), sinon l'envoi de l'appli du club
(`stressDetails`, toutes les 3 minutes), sinon le rapport par défaut, qui ne garde que les points où la tendance change.
Une clé refusée n'est pas redemandée avant une semaine.

**Apparence** (Réglages → Apparence, `static/js/apparence.js`, `settings-apparence.js`) : clair, sombre ou
automatique pour cet appareil (comme le bouton ◐ de la colonne), et un style pour chaque thème, qui suit le compte
(réglage `apparence`) : Papier, Sable, Ciel, Contraste, ACCT en clair ; Nuit, Ardoise, Encre, Braise, ACCT en sombre ; ou
« Personnalisé », quatre couleurs (fond, cartes, texte, accent) dont Foulée tire les autres jetons de la feuille de
style. Le style par défaut de chaque thème est celui de `app.css` ; les jetons calculés sont gardés dans le navigateur
et posés par `index.html` avant le premier dessin.

**Période des vues** : le sélecteur 7 j… 2 ans règle les tuiles de la vue, et chaque vue
garde la sienne (Entraînement, Récup & postes, Objectifs : 6 mois à l'ouverture ; Renfo :
90 jours). Il n'apparaît que là où il change quelque chose. Une tuile à période fixe
(réglage « Période » de la tuile) porte un petit cadenas avec sa période.

**Sur téléphone** (`static/js/barre.js`) : quatre boutons en bas de l'écran, Accueil, Calendrier, Mon coach
(« Mes élèves » pour un coach, « Parcours » sans coach) et Menu, avec les messages non lus en rouge ; en haut, une
seule ligne : le nom de la page, la mention Garmin, l'image du compte et les pastilles. « Modifier la vue » est en
bas de la page. La barre du bas s'efface pendant qu'on écrit. Ordinateur et tablette (au-dessus de 640 px) : la
colonne de gauche, ou le menu ☰.

**Pastilles de connexion** : en haut à droite de chaque vue (dans la barre du haut
sur téléphone), une pastille par source branchée sur le profil (Garmin, Withings, Strava,
calendrier) :
verte quand sa dernière synchro a abouti, rouge quand elle n'a pas abouti ou que la
clé (l'accès) manque ou est refusée, grise avant la première synchro. Un clic montre
le message d'erreur, la dernière synchro réussie, « Réessayer » et le lien vers les
Réglages de la source. Claude les voit aussi (outil `statut`).

**Renfo** : pour chaque séance de musculation, Garmin Connect garde le détail
exercice par exercice (séries, répétitions, durée, charge), corrections faites dans
l'appli comprises. Foulée le lit à la synchro (sans fichier FIT), traduit les
exercices en français et en déduit les muscles travaillés : une série compte pour 1
sur un muscle principal, pour ½ sur un muscle secondaire (au plus ½ pour
l'échauffement et les étirements). La vue **Renfo** arrive après « Entraînement »
avec ta première séance de renfo détaillée : carte du corps (face et dos), séries
par muscle et muscles laissés de côté, séances par semaine face à ton objectif
(2 par défaut), chaque exercice avec sa dernière séance et sa progression (charge,
répétitions ou durée par série). Dans la vue **Séance**, la tuile « Exercices de
renfo » s'affiche pour les séances de renfo et s'efface pour les autres. Quatre
métriques rejoignent les tuiles (catégorie « Renfo ») : séries, répétitions, tonnage
et temps d'effort.

**Équilibre avant / arrière du renfo** : chaque exercice est rangé selon son
mouvement, chaîne antérieure (dominante genou : squats, fentes ; poussée ; abdos ;
biceps ; releveurs) ou chaîne postérieure (dominante hanche : soulevé de terre
roumain, hip thrust, leg curl, swing ; tirage ; lombaires ; triceps ; mollets), et
Foulée compare les séries : « 1 : 1,5 », c'est 1,5 série derrière pour 1 devant. La
cible du coureur va de 1:1 à 1:2 (la propulsion vient de la chaîne postérieure). La
tuile « Renfo : équilibre avant / arrière » donne le rapport sur la période, paire
par paire (bas du corps genou / hanche, haut du corps poussée / tirage, tronc, bras,
bas de jambe) avec un conseil, et semaine après semaine ; la tuile « Renfo : exercices pour
rééquilibrer », juste dessous, dit combien de séries ajouter pour viser 1:1,5 (par semaine et
par séance) et lesquelles, famille par famille, avec dosage, consigne et matériel ; la tuile « Exercices de
renfo » de la vue Séance donne celui de la séance, et une étiquette montre comment
chaque exercice est compté. Les exercices « corps entier » comptent ½ de chaque côté ;
le latéral et la rotation (planche latérale, bonds latéraux…) sont comptés à part.

**Effet d'entraînement** : la tuile « Séance : effet d'entraînement » montre le
Training Effect de Garmin en deux jauges de 0 à 5, aux couleurs de Garmin Connect
(aucune amélioration, faible avantage, maintien, impact, fort impact, effort trop
soutenu) : effet aérobie (l'endurance) et effet anaérobie (les efforts brefs et très
intenses), l'avantage principal de la séance (base, tempo, seuil, VO2 max, capacité
anaérobie, sprint…), et sa place parmi tes séances du même sport des 4 semaines
précédentes (les petits traits autour des jauges). Sur la montre, lance l'activité « Musculation » et choisis
l'exercice à chaque série (ou suis un entraînement de renfo préparé dans Garmin
Connect) ; une séance enregistrée sans le détail se complète après coup dans l'appli
Garmin Connect. Seules comptent les séances de musculation et de cardio / HIIT : en
yoga, Pilates ou mobilité, la montre « devine » des séries qui n'en sont pas.

Les **Réglages** contiennent :

- **Profil et logo** : ton prénom, ta photo (JPEG, PNG ou WebP, recadrée en carré
  dans le navigateur et réduite à 256 × 256 pixels, sans métadonnées) ou celle de
  Garmin Connect, et le logo de l'application (sept dessins, ou ta photo) ;
- **Mon club** : coche « Je fais partie d'un club » et saisis le numéro de club de
  ta licence (« N° Club », 6 chiffres) ; colle la fiche « Coordonnées et contacts »
  de la page du club sur athle.fr pour que Foulée en tire le président, l'adresse, le
  téléphone, l'e-mail et le site ; ajoute ta licence si tu veux un rappel un mois avant
  sa fin ; « Fier de ton club ? » : importe son logo (PNG à fond transparent de
  préférence, 500 × 500 pixels conseillés), affiché dans « Mon club » et, si ton coach
  fait partie du club, sur la page « Mon coach » ;
- **Profil de coureur** et **Objectif course** ;
- **Horaires de travail** : bureau, 2x8 matin / soir (selon la parité des
  semaines), 3x8, 5x8 (cycle en jours) ou cycle personnalisé, avec les heures de
  chaque poste et tes congés ;
- **Zones FC** : celles de ta montre (lues chez Garmin), en % de la FC max, en %
  de la FC de réserve, en % de la FC au seuil, ou bornes à la main comme sur Strava ;
  tire les séparations de la barre pour les ajuster ;
- **Zones d'allure** : en % de la VMA, en % de la vitesse au seuil, ou allures à la
  main ;
- la synchro, le fond de carte (OpenStreetMap, Plan IGN ou aucun), puis
  l'installation : clé Garmin, **Withings** (le pas-à-pas pour relier ton compte, puis
  l'état de la connexion), dossier des données, Claude Desktop, démarrage avec Windows
  et mises à jour.

**Aide et retours**, en bas de la colonne de gauche (derrière « Menu » sur téléphone) :

- **Aide et FAQ** : les questions les plus courantes, rangées par thème (premiers
  pas, profils, clé Garmin, synchro, tableaux de bord, calculs, renfo, mon club, Withings, horaires,
  Claude Desktop, téléphone, installation, vie privée), avec une recherche et des liens directs vers
  la bonne rubrique des réglages ;
- **Un bug, une idée ? Parles-en !** : un formulaire (titre, message, captures
  d'écran glissées, collées ou choisies). Il propose d'abord les réponses de l'aide
  qui ressemblent à ton titre, explique ce qu'on trouve sur la page des sujets GitHub
  du projet, joint si tu le veux quelques informations techniques (version, système,
  navigateur, état de la clé et de la synchro : jamais ta clé, tes mesures ni le
  chemin de ton dossier), puis ouvre GitHub avec le sujet déjà rempli : il reste à
  y coller tes captures et à valider. Rien ne part sans ton clic.

**Plusieurs utilisateurs** : un profil par personne qui a une montre Garmin,
comme les profils d'un service de streaming. Chacun a ses données (avec sa propre
clé API), ses vues, ses réglages, sa photo et sa synchro.

- **Changer de profil** : le prénom, en haut à droite de l'Accueil ; le chevron
  déplie la liste. Le choix est retenu sur chaque appareil ; sur un nouvel appareil,
  Foulée demande d'abord « Qui utilise Foulée ? ».
- **Code facultatif** : 4 chiffres pour protéger un profil (Réglages → Profil et
  logo). Seule son empreinte est gardée ; un code oublié s'efface depuis le profil
  principal.
- **L'utilisateur principal** (celui qui a installé Foulée) gère les profils dans
  **Réglages → Gestion des utilisateurs** (ajouter, renommer, effacer un code,
  supprimer) et règle seul l'installation : mises à jour, dossier des données,
  Claude Desktop, démarrage avec Windows, accès par le réseau local.
- **Claude Desktop** ne lit que les profils qui l'autorisent (case « Claude Desktop
  peut lire mes données », cochée d'office pour le principal seulement).
- La synchro automatique passe sur chaque profil qui a une clé ; `foulee sync`
  aussi (`--profil <prénom>` pour un seul).

Rangement : le profil principal garde sa base à la racine du dossier des données,
comme avant ; les autres ont chacun leur sous-dossier `profils/<id>`, et la liste des
profils est dans `utilisateurs.json`. Déplacer le dossier des données les emmène tous.

**Mon club** : la vue s'ajoute juste après l'Accueil quand tu coches « Je fais
partie d'un club » (Réglages → Mon club), et s'en va quand tu décoches (ce que tu as
saisi est gardé). Elle montre les coordonnées du club, ta licence (avec un rappel sur
l'Accueil à l'approche de sa fin) et des boutons vers le classement du club sur
athle.fr, pour la saison en cours et la précédente. La FFA ne propose pas d'accès pour
les applications et son site n'autorise pas la lecture automatique : Foulée ne lit
donc rien sur athle.fr, il prépare les liens que ton navigateur ouvre. Les saisons
suivent celles de la FFA (du 1er septembre au 31 août). Chaque profil a son club.

**Sauvegarde des réglages** : chaque installation (le PC, le serveur) garde ses
propres réglages. « Exporter mes réglages » les met dans un fichier (avec tes vues,
ta photo et le logo de ton club) ; « Importer des réglages… » les reprend sur l'autre installation. La clé
Garmin, les mots de passe et le jeton GitHub n'y figurent jamais.

### 4. Utiliser Foulée avec Claude Desktop

1. **Réglages → Claude Desktop → Relier Foulée à Claude Desktop** (ou l'étape 3 de
   l'accueil). Claude Desktop doit être fermé pendant l'opération : si besoin, Foulée
   propose de le fermer pour toi. Une copie de sauvegarde de sa configuration est
   faite à côté.
2. Ouvre Claude Desktop. Au tout premier démarrage, compte une vingtaine de secondes :
   l'antivirus de Windows analyse les fichiers de Foulée une première fois.
3. Dans une conversation, bouton **+** → **Connecteurs** : « foulee » y figure.
4. Pose tes questions, par exemple :
   - « Compare mon sommeil et ma VFC d'un poste à l'autre depuis septembre. »
   - « Quelles allures pour 6 × 800 m à 100 % de VMA ? Et sur piste, au 400 m ? »
   - « Comment est ma forme ce matin ? »
   - « Analyse ma séance de fractionné d'hier : tours, FC, découplage. »
   - « Quels muscles ai-je travaillés en renfo ce mois-ci ? Qu'est-ce que je néglige ? »
   - « Mon renfo est-il équilibré entre l'avant et l'arrière ? Que faut-il ajouter ? »
   - « Ma séance d'hier a-t-elle fait progresser mon endurance ou ma vitesse ? »
   - « Où en est ma charge d'entraînement ? Suis-je frais pour samedi ? »
   - « Crée-moi une vue qui suit mes fractions longues et mon volume depuis octobre. »
   - « Ma VMA est maintenant de 16,5 km/h, mets à jour les réglages. »

Claude ne voit jamais ta clé : seuls les résultats des outils passent dans la
conversation. Claude n'a pas besoin que l'application Foulée soit ouverte : il lance
lui-même le serveur MCP de Foulée.

### 5. Où sont tes données

| Quoi | Où (installation par Foulee-Setup.exe) |
|---|---|
| Base de données | `%LOCALAPPDATA%\Foulee\donnees\foulee.db` (SQLite) |
| Fichiers FIT d'origine | `%LOCALAPPDATA%\Foulee\donnees\fit\` |
| Journaux | `%LOCALAPPDATA%\Foulee\donnees\logs\` (un par usage : app, mcp, sync…) |
| Réglages de l'installation | `%LOCALAPPDATA%\Foulee\config.json` |
| Clé API (et jeton GitHub éventuel) | Gestionnaire d'identification Windows, entrée « Foulee » |
| Appli et accès Withings (ClientID, Secret, jetons) | Gestionnaire d'identification Windows, à côté de la clé API |
| Jeton temporaire Garmin (24 h) | `%LOCALAPPDATA%\Foulee\garmin-jeton.json` |
| Programme | `%LOCALAPPDATA%\Programs\Foulee` (remplacé à chaque mise à jour) |

**Changer de dossier** : **Réglages → Dossier des données → Changer de dossier…**
(bouton « Parcourir… » ou chemin complet, par exemple `D:\Sport\Foulee`) :
- dossier vide ou nouveau : **Déplacer mes données ici** copie ta base et tes fichiers
  FIT, vérifie la copie, puis Foulée s'en sert ;
- dossier qui contient déjà des données Foulée (sauvegarde, disque externe, autre PC) :
  **Utiliser ce dossier** ; **Copier ces données ici** les reprend dans ton dossier actuel
  tant qu'il est encore vide.

L'ancien dossier n'est jamais effacé : supprime-le toi-même une fois rassuré. Évite un
dossier synchronisé par OneDrive (Documents, Bureau…) : tes données de santé
partiraient dans le cloud de Microsoft ; Foulée t'en avertit.

Sauvegarder Foulée = copier le dossier des données. Les réponses brutes de Garmin
y sont conservées : on peut tout recalculer sans rien redemander à Garmin.

### 6. Mises à jour, canal stable ou bêta

**Réglages → Mises à jour → Vérifier les mises à jour** : Foulée regarde sur GitHub
s'il existe une version plus récente et liste les nouveautés. **Mettre à jour
maintenant** télécharge l'installateur, vérifie son empreinte SHA-256, puis Foulée se
ferme, s'installe et se relance tout seul (une minute environ) ; la page se recharge
d'elle-même. Tes données, ta clé et tes vues ne bougent pas.

Inutile d'y penser : Foulée regarde sur GitHub toutes les 3 heures et, dès qu'une
version plus récente sort sur ton canal, **« Une nouvelle version est disponible ! »**
s'affiche en haut à droite de l'interface. Un clic montre les nouveautés ; **Installer
maintenant** lance la mise à jour après confirmation (depuis le profil principal), ou
**Voir dans les Réglages** mène à cette section.

- **Recevoir les versions bêta** (case à cocher) : les avant-premières arrivent sur
  ton PC avant tout le monde, pour les essayer. Décoche pour revenir au canal stable ;
  Foulée ne redescend jamais de version : tu repasses en stable à la prochaine version
  stable plus récente que ta bêta.
- **Jeton GitHub** : inutile, le dépôt de Foulée est public. Si un jour il redevenait
  privé, GitHub en demanderait un pour montrer ses versions : à créer sur
  https://github.com/settings/personal-access-tokens/new (type « fine-grained »,
  accès au seul dépôt `foulee`, permission **Contents : Read-only**), puis à coller
  dans **Réglages → Mises à jour → Jeton GitHub**. Un jeton déjà enregistré qui
  expire ne bloque pas les mises à jour : Foulée réessaie sans.

Tu peux aussi télécharger une version plus récente de `Foulee-Setup.exe` et
l'installer par-dessus : c'est exactement ce que fait le bouton.

### 7. Désinstaller

Sur Mac : voir la fin de la section 1 bis. Sur Windows : Paramètres de Windows → **Applications** → **Foulée** → **Désinstaller**. Foulée se
ferme, se retire de Claude Desktop et du démarrage de Windows, puis te demande s'il
faut **effacer aussi tes données** (base, fichiers FIT, réglages, clé Garmin) :
réponds « Non » pour les garder, par exemple pour réinstaller plus tard. Si tu as rangé
tes données dans un dossier à toi, seuls les fichiers de Foulée y sont effacés.

### 8. Les commandes

Tout se fait depuis l'interface, mais chaque action existe aussi en ligne de commande.
Dans un terminal :

```
"%LOCALAPPDATA%\Programs\Foulee\python\python.exe" -m foulee <commande>
```

(installation à partir de l'archive : `.venv\Scripts\foulee <commande>` dans le dossier Foulee)

| Commande | Rôle |
|---|---|
| `app` | L'application : icône près de l'horloge, interface, synchro automatique ; `--quitter` pour la fermer |
| `sync` | Synchroniser (reprend là où la dernière s'est arrêtée) ; `--depuis 2023-01-01` pour remonter plus loin |
| `setup` | Enregistrer ou remplacer ta clé (lue dans le presse-papiers), la tester, lancer l'import |
| `status` | État : clé, base, dernière synchro |
| `dossier` | Voir le dossier des données ; `dossier D:\Sport\Foulee` pour y déplacer tes données, `--utiliser`, `--importer`, `--defaut` |
| `web` | Ouvrir l'interface sans l'application ; `--demo` pour la démo |
| `diagnostic` | Teste chaque flux Garmin et écrit un rapport **sans tes valeurs** (seulement les noms de champs) |
| `fit --jours 730` | Télécharger les fichiers FIT manquants sur une période |
| `reparse` | Reconstruire les tables depuis les réponses brutes (après une mise à jour de Foulée) |
| `claude-config` | Montrer où Claude Desktop range sa configuration et si Foulée y figure ; `--ecrire` pour l'ajouter, `--retirer` pour l'enlever |
| `acces-reseau` | Sur un serveur : choisir le mot de passe de l'accès par le réseau local |
| `relais` | Sur la machine du relais du club : `relais serveur` le lance ; `relais admin` / `relais coach` créent un compte coach ; `relais comptes` les liste ; `relais groupes` montre chaque coach et ses élèves ; `relais email` branche le service d'envoi d'e-mails (`email tester ADRESSE`, `email retirer`) ; `relais drive` donne l'accès au Google Drive où part la copie de chaque nuit (`drive verifier`, `drive restaurer`) ; `relais mot-de-passe`, `desactiver`, `reactiver`, `supprimer` + identifiant. Ces commandes s'affichent à chaque connexion SSH à la machine du relais |
| `reset-views` | Restaurer les vues d'origine |
| `forget-key` | Supprimer la clé de ce PC |

### 9. Sur ton téléphone

#### Le plus simple : depuis ton PC, avec Tailscale

Foulée reste sur ton PC ; **Tailscale** (gratuit) relie ton téléphone à ton PC par une liaison privée et
chiffrée, de partout, sans rien publier sur Internet.

1. Installe [Tailscale](https://tailscale.com/download) sur le PC et sur le téléphone, et connecte-toi sur
   les deux avec **le même compte** (Google, Microsoft, Apple…).
2. Une fois pour toutes, dans la [console Tailscale, page DNS](https://login.tailscale.com/admin/dns) :
   active MagicDNS, puis « Enable HTTPS ».
3. Dans Foulée, **Réglages → Foulée sur ton téléphone** : les étapes se cochent toutes seules ; puis
   « Activer l'accès depuis mon téléphone » (si Windows demande une autorisation, réponds « Oui »).
4. Sur le téléphone, Tailscale connecté, scanne le QR code : ton Foulée s'ouvre. Pour l'avoir comme une
   appli : Android, menu ⋮ → « Installer l'application » ; iPhone, Partager → « Sur l'écran d'accueil ».

Le PC doit rester allumé (pas en veille), avec Foulée lancé. Foulée fait pour toi ce qu'il fallait taper
dans PowerShell (`tailscale serve --bg 8770`, puis accepter le nom Tailscale du PC) ; « Couper l'accès »
le défait. Par Tailscale, tu as tous tes réglages, comme sur le PC.

#### Foulée sur un serveur, allumé en permanence

Pour consulter Foulée de partout sans laisser le PC allumé, il tourne en permanence sur un petit serveur
Linux (par exemple un conteneur Debian sous Proxmox), et **Tailscale** le relie
à tes seuls appareils, en HTTPS. Rien n'est publié sur Internet.

```
Garmin  ──►  serveur : Foulée + synchro toutes les 3 h  ──►  Tailscale (tes appareils)  ──►  téléphone
```

Il te faut :
- un conteneur **Debian 12 ou 13** avec accès à Internet (1 cœur, 1 Go de mémoire,
  8 Go de disque) ;
- un compte **Tailscale** (gratuit pour un usage perso) et l'appli Tailscale sur
  ton téléphone ;
- c'est tout : le dépôt est public, le serveur récupère le code sans jeton GitHub.

Installation, dans la console du conteneur (en root) :

```
apt update && apt install -y git && git clone https://github.com/willyl02/foulee /opt/foulee && bash /opt/foulee/scripts/installer-serveur.sh
```

1. Git récupère le code (s'il demande un nom d'utilisateur, c'est que l'adresse du
   dépôt est mal tapée).
2. Le script installe Python et les bibliothèques, puis les services : l'interface
   (`foulee-web`) et la synchro automatique (`foulee-sync.timer`, vérifiée toutes les
   15 minutes, chaque source à son rythme).
3. Il affiche un lien Tailscale : ouvre-le et valide l'ajout du serveur. Si un
   second lien demande d'activer HTTPS (« Serve »), valide-le aussi.
4. Il demande ta **clé Garmin** et lance le premier import. Tu peux aussi la
   remplacer plus tard dans **Réglages → Clé API Garmin**, ouverts par Tailscale.
5. **Sur le téléphone**, Tailscale connecté : ouvre l'adresse affichée
   (`https://foulee.<ton-réseau>.ts.net`), puis menu du navigateur → « Ajouter à
   l'écran d'accueil ». Foulée s'ouvre ensuite comme une appli.

#### Depuis la maison, sans Tailscale

Le serveur répond aussi à son adresse sur le réseau local, par exemple
`http://192.168.0.19:8770`, mais cet accès reste **fermé** tant que tu n'as pas
choisi de mot de passe : ouvre Foulée par Tailscale, puis **Réglages → Accès depuis
le réseau local**. Les appareils de la maison verront alors une page de connexion
(la session dure 90 jours ; changer le mot de passe déconnecte tout le monde).

- Par Tailscale, aucun mot de passe n'est jamais demandé.
- Le mot de passe, la clé Garmin et le dossier des données se règlent seulement par
  Tailscale ou sur le serveur ; « Couper l'accès » referme le réseau local.
- Cette adresse n'est pas chiffrée : garde-la pour ta maison et n'ouvre jamais le
  port 8770 sur ta box Internet.

#### Mettre à jour le serveur

**Réglages → Mises à jour → Vérifier les mises à jour**, puis **Mettre à jour
maintenant** : le serveur installe la dernière version de GitHub puis relance
l'interface (une minute environ). La case **Recevoir les versions bêta** fait suivre
la branche `beta` du dépôt au lieu de `main`. En coulisses, l'interface dépose une
demande que le service système `foulee-maj` traite ; il ne sait faire que deux choses :
vérifier, ou installer la dernière version du canal choisi.

Depuis une version antérieure à 0.3.0, qui n'a pas encore ce bouton, lance une seule
fois, en root dans la console du serveur :

```
cd /opt/foulee && git pull && bash scripts/mettre-a-jour-serveur.sh
```

Pour faire passer tout de suite un serveur en 0.3.0 sur la bêta (la case « Recevoir les
versions bêta » n'existe qu'à partir de la 0.4), une seule fois, en root :

```
cd /opt/foulee && git fetch origin beta && git checkout -B beta origin/beta && bash scripts/mettre-a-jour-serveur.sh --canal beta
```

Une bêta installée continue ensuite de suivre les bêtas, jusqu'à ce que tu décoches la case.

Au quotidien (en root, dans la console du serveur) :

| Commande | Rôle |
|---|---|
| `foulee status` | État de la clé, de la base et de la dernière synchro |
| `foulee sync` | Synchroniser maintenant |
| `foulee acces-reseau` | Choisir le mot de passe du réseau local (`--desactiver` pour le couper) |
| `systemctl status foulee-web` | État de l'interface ; `journalctl -u foulee-web -n 50` pour son journal |
| `bash /opt/foulee/scripts/mettre-a-jour-serveur.sh` | Mettre à jour en ligne de commande (comme le bouton) ; `--canal beta` pour la dernière bêta |

Les données vivent dans `/var/lib/foulee`, la clé et l'empreinte du mot de passe dans
`/var/lib/foulee/secrets` (lisibles par le seul utilisateur `foulee`).

### 10. Installation manuelle (développeurs)

Sans l'installateur, à partir du code (archive `foulee-<version>.zip` ou `git clone`) :

1. **Débloque l'archive** : clic droit → Propriétés → coche « Débloquer » → OK.
2. **Décompresse-la dans `C:\Users\<toi>\Foulee`** (hors OneDrive).
3. Double-clique sur **`Installer-Foulee.cmd`** : il installe **uv** et les
   bibliothèques dans `.venv`, crée la base de démonstration, enregistre ta clé (lue
   dans le presse-papiers), ajoute Foulée à Claude Desktop, crée le raccourci et la
   tâche planifiée « Foulee - synchro » (elle regarde toutes les 15 minutes si une synchro
   est due, au rythme choisi dans les Réglages).

Dans ce mode, les données restent dans `Foulee\data`, la mise à jour se fait avec
`Mettre-a-jour-Foulee.cmd` (nouvelle archive dans Téléchargements), et
`.venv\Scripts\foulee app` lance l'application avec son icône.

Pour développer : `uv sync`, puis `uv run pytest` (tests) et `uv run foulee web --demo`.

### 11. Dépannage

Commence par **Aide et FAQ**, dans la colonne de gauche de l'interface ; pour
signaler un problème, **Un bug, une idée ? Parles-en !** prépare le sujet GitHub
avec les informations utiles.

- **Rien ne se passe quand je lance Foulée** : il tourne peut-être déjà ; regarde près
  de l'horloge (flèche « ^ »). Journal : `%LOCALAPPDATA%\Foulee\donnees\logs\app.log`.
- **Claude ne voit pas Foulée** : **Réglages → Claude Desktop** indique si Foulée est
  relié, et à quelle installation ; « Relier » réécrit l'entrée (Claude fermé). La
  version « paquet » de Claude Desktop lit
  `%LOCALAPPDATA%\Claude-Data\claude_…\claude_desktop_config.json` (Paramètres →
  Développeur → Modifier la configuration ouvre le bon fichier). Journal du serveur :
  `mcp-server-foulee.log`, dans `%LOCALAPPDATA%\Claude\logs\` ou `%APPDATA%\Claude\logs\`.
- **« Garmin refuse cette clé (HTTP …) »** en l'enregistrant : recopie la clé avec le
  bouton « Copier » et réessaie ; si elle vient d'être créée, attends une minute ;
  vérifie qu'elle figure, active, sur la page API personnelle. Le message cite la
  réponse de Garmin sans jamais montrer ta clé : tu peux le transmettre à Claude.
- **Bandeau « Garmin refuse ta clé »** ou **« Garmin ne connaît plus ta clé »** alors
  que tout marchait : elle a expiré, ou été supprimée ou régénérée dans Garmin Connect
  (par exemple en créant une clé pour un autre appareil) ; remplace-la (section 2).
- **Le serveur et le PC n'ont pas les mêmes réglages** : c'est normal, chaque
  installation a sa base. Exporte-les d'un côté et importe-les de l'autre
  (Réglages → Sauvegarde des réglages).
- **La mise à jour indique « ajoute un jeton GitHub »** : le dépôt serait redevenu
  privé (section 6).
- **Le téléphone affiche « Foulée est injoignable »** : l'appli Tailscale est
  déconnectée sur le téléphone, ou le serveur est arrêté (`systemctl status foulee-web`).
- **La mise à jour du serveur ne répond pas** : `systemctl status foulee-maj.path`
  sur le serveur ; le détail de la dernière tentative est dans `/var/lib/foulee/maj/etat.json`.
  Le dépôt étant public, `git pull` (en root, dans `/opt/foulee`) n'a besoin d'aucun jeton.
- **Une donnée semble manquer** : lance `foulee diagnostic` et transmets le rapport
  à Claude ; il ne contient que des noms de champs et des statuts.
- **Le port 8770 est déjà pris** : l'application prend le suivant libre (8771…) et
  ouvre la bonne adresse ; en ligne de commande, `foulee web --port 8780`.
- **La carte reste grise** : le fond de carte vient d'Internet (OpenStreetMap ou IGN).
  Le tracé s'affiche même sans fond.

### 12. Ce que l'API personnelle ne donne pas

- Elle est en **lecture seule** : impossible d'envoyer une séance ou un parcours
  sur la montre.
- Pas de flux « disponibilité d'entraînement » ni « statut d'entraînement » :
  Foulée calcule sa propre charge (charge Garmin de chaque séance, ou TRIMP).
- Garmin n'a pas précisé si les FIT obtenus par l'API personnelle contiennent
  tous les champs propriétaires : le diagnostic te le dira.

## Licence

Code source public, **tous droits réservés** : tu peux le lire, installer et utiliser Foulée pour toi,
et proposer des corrections. Toute autre réutilisation (copie, modification, diffusion, vente, service en
ligne) demande l'accord de l'auteur. Détails dans [LICENSE](LICENSE).
