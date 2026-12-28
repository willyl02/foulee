"""Les commandes usuelles du serveur du relais, expliquées : la carte « Commandes du serveur » de la page
d'administration (enligne_admin.py). La page ne les exécute pas : elles se tapent dans une session SSH sur la VM (ou la
console de la VM chez Oracle Cloud). Un terminal dans le navigateur donnerait la main sur le serveur à quiconque volerait
la session de l'administrateur.

Le rappel affiché à la connexion SSH (scripts/motd-relais.sh) en cite une partie ; un test vérifie qu'il n'en cite
aucune qui manque ici. {ROOT} : le dossier de Foulée sur le serveur ; IDENTIFIANT : un compte, que la page remplace
par celui choisi dans sa liste.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# (titre du groupe, explication, [(commande, ce qu'elle fait, quand s'en servir)])
GROUPS: list[tuple[str, str, list[tuple[str, str, str]]]] = [
    ("Se connecter", "Une session sur la VM du relais, depuis ton PC.", [
        ("ssh UTILISATEUR@ADRESSE-DE-LA-VM", "Ouvrir une session sur la VM",
         "Dans PowerShell (Windows) ou le Terminal (Mac), avec ton utilisateur de la VM et son adresse (celle de "
         "Tailscale, ou son adresse publique). Sans SSH, la console de la VM chez Oracle Cloud fait pareil."),
        ("sudo -i", "Passer en root",
         "Pour enchaîner plusieurs commandes sans retaper sudo devant chacune. « exit » pour revenir."),
        ("exit", "Fermer la session", "Ou Ctrl+D."),
    ]),
    ("État et journaux", "Le premier réflexe quand quelque chose cloche.", [
        ("systemctl status foulee-relais", "État du relais",
         "« active (running) » : tout va bien. Donne aussi depuis quand il tourne et ses derniers messages. « q » pour "
         "sortir."),
        ("journalctl -u foulee-relais -n 50", "Ses 50 derniers messages",
         "Les erreurs y apparaissent en clair : une synchro qui échoue, un e-mail qui ne part pas, Garmin qui refuse."),
        ("journalctl -u foulee-relais -f", "Ses messages en direct",
         "Pratique pendant qu'un membre essaie quelque chose. Ctrl+C pour arrêter."),
        ("systemctl status cloudflared", "État du tunnel Cloudflare",
         "S'il est arrêté, plus rien n'arrive de l'extérieur : ni le site, ni l'appli en ligne, ni les données de Garmin."),
        ("df -h /", "Place libre sur le disque", "Aussi dans la rubrique « Serveur » de cette page."),
    ]),
    ("Mises à jour et service", "Le relais se met à jour seul chaque nuit vers 4 h 45, après la sauvegarde automatique.", [
        ("sudo bash {ROOT}/scripts/mettre-a-jour-serveur.sh", "Mettre à jour tout de suite",
         "Récupère la dernière version du canal suivi (beta ou stable) et relance le relais. Les données ne bougent "
         "pas. Quelqu'un se sert de Foulée ? La commande te dit qui, et tu choisis : attendre, passer outre ou arrêter là. "
         "(Qui s'en sert : aussi dans la rubrique « Serveur » de cette page.)"),
        ("journalctl -u foulee-relais-maj -n 30", "La dernière mise à jour automatique",
         "Pour voir si celle de la nuit est passée, et vers quelle version."),
        ("grep FOULEE_CANAL /etc/default/foulee", "Le canal de la configuration du serveur",
         "« beta » ou « stable ». Celui choisi dans la rubrique « Bêta et version » de cette page passe avant (fichier "
         "/var/lib/foulee/canal-maj) ; sans choix, c'est celui-ci."),
        ("sudo systemctl restart foulee-relais", "Relancer le relais",
         "Quelques secondes de coupure. Les données envoyées par Garmin pendant ce temps reviennent ensuite."),
    ]),
    ("Sauvegardes", "Elles se font et se restaurent dans la rubrique « Sauvegardes » de cette page. SSH sert à tout ce qui demande "
     "ta clé de secours, et aux archives de plus de 100 Mo, que Cloudflare ne laisse pas passer.", [
        ("sudo foulee relais drive", "Donner l'accès à ton Google Drive",
         "Pour la copie chiffrée de chaque nuit. L'ID client et le code secret créés chez Google se tapent ici, jamais ailleurs ; la "
         "suite est dans la rubrique « Sauvegardes »."),
        ("sudo foulee relais drive verifier", "La dernière copie s'ouvre-t-elle ?",
         "Elle revient du Drive, s'ouvre avec ta clé de secours et se lit en entier, sans rien changer. À faire une fois après la mise en "
         "place, puis de temps en temps."),
        ("sudo foulee relais drive restaurer", "Se servir d'une copie",
         "Tout remettre sur un serveur neuf, ou ranger une nuit dans la rubrique « Sauvegardes » pour n'en reprendre qu'une partie."),
        ("sudo install -o foulee -m 600 ~/NOM.zip.age /var/lib/foulee/sauvegardes/", "Donner une copie téléchargée à la main",
         "Sur un serveur neuf, pas encore relié à ton Drive : télécharge la dernière copie sur ton PC, envoie-la (scp NOM.zip.age "
         "UTILISATEUR@ADRESSE-DE-LA-VM:), pose-la ici, puis lance la commande du dessus."),
        ("sudo ls -lh /var/lib/foulee/sauvegardes", "Les sauvegardes gardées sur le serveur",
         "Les mêmes que dans la rubrique « Sauvegardes », avec leur taille."),
        ("sudo install -o $USER -m 600 /var/lib/foulee/sauvegardes/NOM.zip ~/", "Préparer une grosse sauvegarde à récupérer",
         "Remplace NOM.zip par son nom : la copie, à toi, va dans ton dossier sur la VM. Ensuite, depuis ton PC : "
         "scp UTILISATEUR@ADRESSE-DE-LA-VM:NOM.zip . (puis efface la copie de la VM : rm ~/NOM.zip)."),
        ("sudo install -o foulee -m 600 ~/NOM.zip /var/lib/foulee/sauvegardes/", "Remettre une grosse sauvegarde sur le serveur",
         "Après l'avoir envoyée depuis ton PC (scp NOM.zip UTILISATEUR@ADRESSE-DE-LA-VM:) : elle apparaît dans la "
         "rubrique « Sauvegardes », d'où tu la restaures. Son nom doit rester foulee-sauvegarde-….zip."),
    ]),
    ("Comptes", "Tout cela se fait aussi sur cette page ; en SSH, c'est le recours si la page ne répond plus.", [
        ("sudo foulee relais comptes", "Tous les comptes", "Coachs et élèves, avec leur dernière connexion."),
        ("sudo foulee relais groupes", "Chaque coach et ses élèves",
         "Avec leur montre reliée et leurs notifications : l'organigramme, en texte."),
        ("sudo foulee relais coach", "Créer un compte coach",
         "Il demande l'identifiant, le nom et le mot de passe. Les élèves, eux, s'inscrivent avec un code."),
        ("sudo foulee relais mot-de-passe IDENTIFIANT", "Changer un mot de passe",
         "Toutes ses sessions se ferment. Depuis la page « Mot de passe oublié », le membre peut aussi le faire seul s'il "
         "a une adresse e-mail confirmée."),
        ("sudo foulee relais code-admin", "Un code pour entrer dans l'administration",
         "Quand l'e-mail avec le code n'arrive pas. Il vaut 15 minutes et ne sert qu'une fois."),
        ("sudo foulee relais desactiver IDENTIFIANT", "Bloquer un compte",
         "Il ne peut plus se connecter ; rien n'est effacé."),
        ("sudo foulee relais reactiver IDENTIFIANT", "Rouvrir un compte bloqué", ""),
        ("sudo foulee relais supprimer IDENTIFIANT", "Supprimer un compte",
         "Définitif : son espace, ce qu'il a partagé, ses conversations. Les élèves d'un coach gardent leur compte, sans "
         "coach."),
        ("sudo foulee relais admin --force", "Créer un administrateur de plus", "Rarement utile."),
    ]),
    ("Garmin", "L'appli Garmin du club : envoi des séances sur les montres, réception des données.", [
        ("sudo foulee relais garmin tester", "Vérifier l'appli Garmin du club",
         "À faire si plus aucune montre ne reçoit de séance."),
        ("sudo foulee relais garmin", "Poser l'identifiant et le secret de l'appli",
         "Ceux du portail développeur Garmin. Le secret se tape ici, jamais ailleurs."),
        ("sudo foulee relais garmin recus", "Les données reçues de Garmin, par coureur",
         "Pour savoir si les montres d'un membre envoient bien."),
        ("sudo foulee relais garmin donnees IDENTIFIANT", "L'accord d'un coureur pour ses données",
         "À sa demande seulement."),
        ("sudo foulee relais garmin verifier IDENTIFIANT", "Ce qu'il a permis chez Garmin",
         "Si une case manque (Training, Courses…), il refait « Relier ma montre »."),
        ("sudo foulee relais garmin planning IDENTIFIANT", "Ses séances planifiées chez Garmin",
         "Quand une séance envoyée ne se voit pas : ce que Garmin a vraiment noté, d'hier à dans 14 jours."),
        ("sudo foulee relais garmin rejouer IDENTIFIANT", "Ranger à nouveau ses données reçues",
         "Remet dans son espace ce que la file d'attente garde, après un souci."),
    ]),
    ("Montres COROS", "En test. COROS n'a pas d'appli à enregistrer : Foulée s'y inscrit seule, chaque membre donne son accord.", [
        ("sudo foulee relais coros tester", "Le serveur joint-il COROS ?",
         "À faire une fois, avant de relier le premier compte. Ne demande aucun compte."),
        ("sudo foulee relais coros verifier IDENTIFIANT", "Ce que COROS répond pour un compte",
         "Quand une donnée n'arrive pas : ce que Foulée comprend, et le reste avec les chiffres et les noms masqués. À copier tel quel."),
        ("sudo foulee relais coros relire IDENTIFIANT", "Relire les réponses déjà reçues",
         "Après une mise à jour qui corrige une lecture. Rien n'est redemandé à COROS."),
        ("sudo foulee relais coros", "Qui a relié une montre COROS", ""),
    ]),
    ("Parcours", "Le moteur qui calcule les chemins de la page « Parcours » : BRouter, un programme à part, avec les cartes "
     "d'OpenStreetMap. Sans lui, tout le reste de Foulée marche.", [
        ("sudo bash {ROOT}/scripts/installer-parcours.sh", "L'installer, ou le mettre à jour",
         "Une seule fois : quelques minutes, le temps de télécharger les cartes. À la fin, il affiche la place et la mémoire "
         "prises. La page s'ouvre alors à tout le monde ; tu peux la retirer dans la rubrique « Fonctions »."),
        ("systemctl status foulee-parcours", "Son état", "« active (running) » : il répond. « q » pour sortir."),
        ("journalctl -u foulee-parcours -n 30", "Ses 30 derniers messages", "Si la page « Parcours » dit qu'il est arrêté."),
        ("sudo bash {ROOT}/scripts/installer-parcours.sh --cartes", "Rafraîchir les cartes tout de suite",
         "Se fait seul chaque mois : utile après avoir corrigé un chemin sur openstreetmap.org (compter une semaine)."),
        ("sudo bash {ROOT}/scripts/installer-parcours.sh --retirer", "L'enlever, avec ses cartes",
         "Pour rendre la place. Les parcours et les zones des membres restent dans leur espace."),
    ]),
    ("E-mails", "Le service d'envoi (Brevo ou un autre SMTP) : inscription, mot de passe oublié, notifications.", [
        ("sudo foulee relais email", "Poser le service d'envoi", "La clé SMTP se tape ici, jamais ailleurs."),
        ("sudo foulee relais email tester ADRESSE", "Envoyer un e-mail d'essai",
         "Remplace ADRESSE par la tienne. S'il n'arrive pas : les indésirables, puis les journaux du relais."),
    ]),
]


def groups() -> list[dict]:
    """Les groupes pour la page, le dossier de Foulée remplacé."""
    return [{"titre": title, "aide": hint,
             "commandes": [{"commande": cmd.replace("{ROOT}", str(ROOT)), "titre": what, "aide": when}
                           for cmd, what, when in commands]}
            for title, hint, commands in GROUPS]


def all_commands() -> list[str]:
    return [cmd for _, _, commands in GROUPS for cmd, _, _ in commands]
