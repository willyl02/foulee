"""Les montres COROS : le pendant de ``garmin/``.

COROS ouvre à toute application un accès en libre-service (« Build on COROS MCP », septembre 2026) : chaque membre relie son
compte sur la page de COROS, et Foulée y lit ses données et y pose ses séances. Ni dossier à déposer, ni clé secrète.

- ``client`` : l'inscription de Foulée, l'accord du membre, les jetons, les appels ;
- ``parse``  : les réponses, du texte anglais, en métriques de Foulée ;
- ``seance`` : une séance de Foulée au format de COROS, et retour ;
- ``sync``   : la synchro d'un membre (COROS ne prévient pas : c'est Foulée qui va voir).

La liaison de chaque membre et les envois sont dans ``relais/coros.py``.
"""

# Les outils de COROS dont Foulée se sert, et pour quoi. Il en renomme sans prévenir : « foulee relais coros verifier » compare cette
# liste à la sienne, et un test vérifie qu'aucun appel n'y manque.
OUTILS = {
    "querySportRecords": "la liste des séances",
    "downloadActivityFitFiles": "le fichier d'une séance (courbes, tours)",
    "querySleepOverview": "les nuits",
    "querySleepHrv": "la VFC",
    "queryDailyHealthData": "les journées (pas, FC de repos, stress)",
    "queryEvoLab": "la VO2max, le seuil et la récupération",
    "queryDevices": "le nom de la montre",
    "queryTrainingSchedule": "le calendrier",
    "queryScheduledWorkoutDetails": "les étapes d'une séance prévue",
    "createScheduledWorkout": "l'envoi d'une séance",
    "updateScheduledWorkout": "la correction d'une séance envoyée",
    "uploadRouteFile": "l'envoi d'un parcours",
}
