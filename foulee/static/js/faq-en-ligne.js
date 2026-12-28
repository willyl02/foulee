// L'aide de Foulée en ligne : ce qui diffère des réponses écrites pour la version installée (faq.js), question par
// question (« thème-question »). null : la question ne concerne pas la version en ligne ; une fonction : la réponse de
// faq.js, retouchée ; un objet : la réponse (et la question, si elle change). Un test (tests/test_faq.py) refuse, en
// ligne, une réponse qui parle encore du PC, de Tailscale ou de Claude Desktop.
const lien = (section, label) => `<a href="#/reglages?section=${section}">${label}</a>`;
const remplace = (...pairs) => (html) => pairs.reduce((out, [from, to]) => out.replace(from, to), html);

export const TITRES = { profils: "Plusieurs comptes", mobile: "Ordinateur et téléphone", installation: "Mises à jour" };

export const EN_LIGNE = {
  "debut-quoi": { r: () => `<p>Foulée rassemble ce que mesure ta montre Garmin (séances, sommeil, VFC, FC de repos, Body Battery…) et te le montre dans des tableaux de bord que tu composes. Tu y prépares aussi tes séances, ton renfo et tes plans, et ton coach peut t'y suivre.</p>` },
  "debut-abonnement": { q: "Foulée est-il gratuit ?", r: () => `<p>Oui : pas d'abonnement, pas de publicité. Il te faut un compte Foulée (avec un code du club ou de ton coach) et un compte Garmin Connect.</p>` },
  "debut-demo": null,

  "profils-ajouter": { q: "Comment utiliser Foulée à plusieurs sur le même appareil ?", r: () => `<p>Chacun a son compte. Sur l'Accueil, clique sur ton prénom, en haut à droite, puis « Ajouter un compte », et connecte-toi avec l'e-mail ou l'identifiant de l'autre personne. Vous passez ensuite de l'un à l'autre d'un clic, sans mot de passe : 8 comptes au plus par navigateur.</p>` },
  "profils-changer": { q: "Comment passer d'un compte à l'autre ?", r: () => `<p>Clique sur le prénom affiché en haut à droite de l'Accueil (sur téléphone : l'image de ton compte, en haut de chaque page), puis sur le compte voulu. Sur un nouvel appareil, connecte-toi d'abord à chacun.</p>` },
  "profils-separe": { q: "Qu'est-ce qui est propre à chaque compte ?", r: () => `<p>Tout : les données, la montre, les vues, les réglages, le club, le coach, les messages. Seule exception, si tu le coches : une séance de l'Atelier « Visible depuis mes autres comptes de ce navigateur ».</p>` },
  "profils-code": { q: "Comment empêcher quelqu'un d'ouvrir mon compte sur cet appareil ?", r: () => `<p>${lien("en-ligne", "Réglages → Connexions → Mon compte")} → « Déconnexion » : il faudra ton mot de passe pour y revenir. Les autres comptes ouverts dans ce navigateur ne bougent pas.</p>` },
  "profils-claude": null,
  "profils-synchro": null,
  "profils-supprimer": { q: "Comment supprimer mon compte ?", r: () => `<p>${lien("en-ligne", "Réglages → Connexions → Mon compte")} → « Supprimer mon compte ». Il se ferme tout de suite, et tout s'efface <b>sept jours plus tard</b>. Tu changes d'avis d'ici là ? Reconnecte-toi, « Le garder », et tu retrouves tout. Tes données de Garmin Connect ne bougent pas.</p>` },

  "cle-trouver": (html) => `<p>Elle est facultative : ta montre reliée envoie déjà tes nouvelles données. La clé sert à récupérer ton historique, et les allures visées des séances créées dans une autre appli.</p>${html}`,
  "cle-securite": { r: () => `<p>Chiffrée, dans ton espace sur le serveur. Ni l'interface, ni ton coach, ni Claude, ni les messages d'erreur ne la montrent jamais. Tu peux la retirer quand tu veux, par exemple une fois ton historique importé (les allures visées d'une séance créée dans une autre appli s'arrêtent alors d'arriver).</p>` },
  "cle-deux": null,
  "cle-telephone": null,

  "synchro-quand": { r: () => `<p>Ta montre reliée, Garmin envoie tes séances, tes nuits et tes mesures du jour juste après chaque synchro de la montre avec l'appli Garmin Connect de ton téléphone (ouverte, Bluetooth actif). Tu n'as rien à faire dans Foulée.</p><p>Withings, ton calendrier et ta clé Garmin, si tu en as mis une, sont relus tout seuls, toutes les 3 heures par défaut ; « Synchroniser », dans la colonne de gauche, les relit tout de suite.</p>` },
  "synchro-vo2max": { q: "D'où vient la VO2max ?", r: () => `<p>De Garmin, qui l'estime d'après tes courses à pied (ou tes sorties à vélo avec un capteur de puissance). Ta montre l'écrit aussi dans le fichier de chaque séance où elle l'estime. Il faut quelques courses avec la fréquence cardiaque pour qu'elle apparaisse.</p>` },
  "synchro-rythme": (html) => `${html}<p>Ce que ta montre envoie n'attend pas ce délai.</p>`,
  "synchro-seance-absente": { r: () => `<p>Regarde d'abord dans l'appli Garmin Connect de ton téléphone. Elle n'y est pas ? Synchronise ta montre. Elle y est, mais pas ici ? Clique sur la pastille « Garmin », en haut à droite : elle dit si ta montre est bien reliée et si « Recevoir mes données Garmin » est coché.</p>` },
  "synchro-historique": { r: () => `<p>Garmin n'envoie que ce qui suit la liaison de ta montre. Pour le reste, mets ta clé API personnelle et choisis jusqu'où remonter (2 ans conseillés) : <a href="#/mise-en-route?seule=historique">Tes anciennes séances</a>. Les données déjà présentes ne sont pas dupliquées.</p>` },
  "synchro-journee": { r: () => `<p>De Garmin : FC minute par minute, phases du sommeil, VFC de la nuit et Body Battery. Une courbe vide ? Ta montre n'a pas mesuré cette donnée ce jour-là, ou elle n'est pas encore arrivée.</p>` },
  "synchro-dossier": { q: "Où sont mes données ?", r: () => `<p>Sur le serveur de Foulée, dans un espace à toi, séparé de celui des autres membres. Une sauvegarde est faite chaque nuit, et une copie chiffrée est gardée hors du serveur. Pour tout emporter (séances, sommeil, parcours, messages) : ${lien("en-ligne", "Réglages → Connexions → Mon compte")} → « Télécharger mes données ».</p>` },

  "entrainement-atelier": remplace([/, par le relais Foulée : avec ton compte élève.*?ne partage rien\./, ", une fois ta montre reliée, avec ou sans coach."]),
  "renfo-corrections": { r: () => `<p>Oui : c'est la version de Garmin Connect qui fait foi (exercice changé, répétitions ou poids ajustés). Garmin renvoie la séance corrigée, et avec ta clé Garmin, chaque synchro relit celles des 7 derniers jours.</p>` },
  "renfo-seance-renfo": remplace([/, si tu es relié au relais Foulée, avec ton compte élève ou un compte « sans coach » \(la première fois, Garmin te demande d'accepter\)/, ", une fois ta montre reliée"]),
  "renfo-ou": remplace(["Claude Desktop les voit aussi", "Claude les voit aussi, si tu l'as relié"]),
  "club-logo": remplace(["le garde sur ta machine", "le garde dans ton espace"]),
  "club-retirer": remplace(["Chaque profil", "Chaque compte"]),

  "withings-appli": remplace(["ton Secret reste sur ta machine, rien ne passe par un service de Foulée, et", "la liaison est à ton nom, ton Secret est gardé dans ton espace, et"]),
  "withings-relais": { r: () => `<p>Après « Autoriser », Withings renvoie ton navigateur vers une adresse fixée à l'avance. Cette petite page le renvoie aussitôt vers Foulée, avec un code valable 30 secondes. Elle ne garde rien et ne contacte aucun service.</p>` },
  "withings-donnees": remplace(["Claude Desktop les voit", "Claude les voit si tu l'as relié"]),
  "withings-deconnecter": remplace(["Chaque profil", "Chaque compte"]),

  "strava-pourquoi": { q: "Puis-je relier Strava à Foulée en ligne ?", r: () => `<p>Non. Avec une montre Garmin, tu n'en as pas besoin : Garmin Connect envoie déjà tes séances à Strava, et à Foulée. Pour ton renfo, « Copier pour Strava », dans la vue « Séance », prépare la description.</p>` },
  "strava-relier": null, "strava-lecture": null, "strava-doublons": null, "strava-48h": null, "strava-claude": null, "strava-muscu": null, "strava-sources": null,

  "calendrier-secret": remplace([" Il ne se colle que depuis la machine elle-même ou par Tailscale.", ""]),

  "coach-principe": { r: () => `<p>Chacun a son compte et son espace. Le coach voit seulement ce que chaque élève choisit de partager, sur les 4 dernières semaines ; l'élève reçoit ses séances dans son calendrier et sur sa montre, et vous vous écrivez dans « Messages ». L'élève rejoint son coach avec son code d'invitation, ou en le choisissant dans la liste ; le coach accepte alors sa demande.</p>` },
  "coach-envoi": { q: "Quand mon coach voit-il mes nouvelles séances ?", r: () => `<p>Après chaque synchro, quand tu changes ce que tu partages, et quand tu ouvres « Mon coach » si le dernier envoi date de plus de 10 minutes. « Envoyer maintenant » le fait à la demande. Chaque envoi remplace le précédent : jamais plus de 4 semaines.</p>` },
  "coach-montre-securite": { r: () => `<p>Recevoir ce que ta montre mesure (séances, journée, sommeil…), si tu coches « Recevoir mes données Garmin », et déposer des séances dans ton calendrier Garmin Connect. Tu te connectes chez Garmin, sur le site de Garmin : Foulée ne voit jamais ton mot de passe, et ton autorisation est gardée chiffrée.</p><p>Dans « Mon coach », tu choisis si ton coach peut envoyer lui-même ses séances sur ta montre. « Délier ma montre » (${lien("montre", "Réglages → Connexions")}) retire l'autorisation, chez Garmin aussi ; ce qui est déjà dans Foulée y reste, sauf si tu demandes de l'effacer.</p>` },
  "coach-montre-relais": null,
  "coach-notifications": { q: "Être averti sur mon téléphone d'une séance ou d'un message ?", r: () => `<p>Oui, sans autre appli : ${lien("notifications", "Réglages → Club et coach → Notifications")}, puis <b>« M'avertir sur ce téléphone »</b>. Le téléphone demande l'autorisation, un essai arrive, c'est fini. Toucher une notification ouvre la séance ou le message. Ça marche aussi sur un ordinateur.</p><p><b>Sur iPhone</b>, Apple demande que Foulée soit d'abord sur l'écran d'accueil : dans Safari, Partager → « Sur l'écran d'accueil ». Ouvre-le ensuite depuis son icône.</p><p>Élève : quand ton coach t'envoie une séance, la modifie ou l'annule, et quand il t'écrit. Coach : quand un élève t'écrit, ou demande à te rejoindre. Pendant tes <b>heures calmes</b> (de 22 h à 7 h au départ), tout attend leur fin. « Afficher le détail » décoché, elle dit seulement « Ton coach te propose une séance ».</p><p>Tu préfères l'e-mail ? Il se règle au même endroit, avec les mêmes choix. Et pour recevoir ta semaine chaque dimanche soir, coche « Le récap du dimanche ». L'appli ntfy reste possible.</p>` },
  "coach-notifications-perdues": { r: () => `<p>Ouvre d'abord Foulée : un iPhone surtout perd parfois son abonnement tout seul, et Foulée le reprend en s'ouvrant. Puis ${lien("notifications", "Réglages → Club et coach → Notifications")} : la carte dit ce qui coince (les notifications sont bloquées, l'abonnement s'est perdu), et « Envoyer un essai » le vérifie.</p><p>Regarde aussi tes heures calmes et les cases « Me prévenir quand ». Tu t'es déconnecté, ou tu as changé de mot de passe ? L'appareil est resté muet exprès : touche de nouveau « M'avertir ».</p>` },
  "renfo-plans-moi": remplace(["Relie ta propre montre Garmin dans Réglages → Coach et élèves (en ligne : Connexions)", "Relie ta propre montre Garmin dans Réglages → Connexions"], [/<p><b>L'administrateur du relais<\/b> peut aussi.*?<\/p>/, ""]),
  "renfo-progression-renfo": remplace(["(fichier .fit et envoi par le relais)", "(envoi direct ou fichier .fit)"]),
  "coach-partage": remplace(["efface tout de suite la donnée chez le relais", "efface tout de suite la donnée : ton coach ne la voit plus"]),
  "coach-renfo-coach": remplace(["Le relais calcule ce rapport", "Foulée calcule ce rapport"]),
  "coach-calendrier": remplace(["arrive d'elle-même quand on se relie au relais, comme élève ou comme coach", "arrive d'elle-même dans la colonne de gauche dès que tu as un coach, ou des élèves"]),
  "coach-demo": null,
  "coach-quitter": { q: "Comment changer de coach, ou retirer un élève ?", r: () => `<p>L'élève : ${lien("coach", "Réglages → Club et coach → Coach et élèves")} → « Quitter mon coach ». Le coach : « Mes élèves » → « Gérer les comptes du groupe » → « Retirer ».</p><p>Dans les deux cas, l'élève <b>garde son compte et ses données</b>. Ce qu'il partageait, les séances et les plans de ce coach et leur conversation sont effacés ; les séances déjà dans son calendrier Garmin y restent. Il peut ensuite choisir un autre coach, ou continuer sans.</p>` },

  "mobile-telephone": { r: () => `<p>Oui : ouvre <b>app.foulee-coach.com</b> dans son navigateur et connecte-toi. Tout y est, sur une colonne.</p><p>En bas de l'écran, quatre boutons : <b>Accueil</b>, <b>Calendrier</b>, <b>Mon coach</b> (« Mes élèves » si tu es coach, « Parcours » si tu cours sans coach) et <b>Menu</b>, pour tout le reste. Les messages non lus s'y comptent en rouge. La barre s'efface pendant que tu écris.</p>` },
  "mobile-https-tailscale": null, "mobile-appli": null, "mobile-reglages-differents": null, "mobile-injoignable": null,

  "installation-mac": null, "installation-mac-bloque": null, "installation-mac-icone": null, "installation-alerte-maj": null,
  "installation-windows-protege": null, "installation-fenetre": null, "installation-demarrage": null, "installation-quitter": null,
  "installation-rien": null, "installation-adresse": null, "installation-desinstaller": null,
  "installation-maj": { r: () => `<p>Rien à faire : Foulée en ligne se met à jour tout seul, le plus souvent la nuit. Une page te semble bizarre ? Recharge-la.</p>` },
  "installation-beta": { q: "Comment voir les nouveautés avant les autres ?", r: () => `<p>${lien("beta", "Réglages → Application → Version bêta")} : coche la case pour recevoir les nouveautés en test. Elles peuvent encore bouger : dis-nous ce que tu en penses.</p>` },

  "retours-signaler": { r: () => `<p>La petite bulle rouge <a href="#/retours">« Un bug, une idée ? Parles-en ! »</a>, tout en bas de la colonne (derrière « Menu » sur téléphone) : un titre, ton message, tes captures d'écran, et « Envoyer ». La réponse arrive sur la même page ; une pastille te le dit.</p>` },
  "retours-github": { q: "Qui lit mon message, et mes captures ?", r: () => `<p>L'administrateur de Foulée, et lui seul. Les captures s'effacent un mois après sa réponse ; tu peux effacer un message quand tu veux.</p>` },
  "retours-compte": null,

  "vie-privee-internet": { q: "Qui reçoit mes données ?", r: () => `<p>Personne d'autre que Foulée, et ton coach pour ce que tu as coché. Garmin ne reçoit que les séances que tu envoies sur ta montre ; la météo, une position arrondie à une dizaine de kilomètres ; Claude, rien tant que tu ne l'as pas autorisé. Le détail est dans la <a href="https://www.foulee-coach.com/confidentialite" target="_blank" rel="noopener">politique de confidentialité</a>.</p>` },
  "vie-privee-acces": { r: () => `<p>Toi, avec ton e-mail (ou ton identifiant) et ton mot de passe. Ton coach voit seulement ce que tu partages, sur sa page à lui. Sur un appareil qui n'est pas à toi, pense à « Déconnexion ».</p>` },
  "vie-privee-export": { r: () => `<p>Tes réglages (VMA, FC, objectif, horaires, zones…), tes vues et ta photo si tu la joins. Jamais ta clé Garmin, ni un mot de passe, ni le lien de ton calendrier.</p>` },
};

// Les questions que la version installée n'a pas, par thème
const EN_PLUS = { synchro: [
  { id: "deliee", q: "J'ai délié ma montre par erreur : ai-je tout perdu ?", r: () => `<p>Non : délier coupe la liaison, rien d'autre. Tes séances, tes nuits et tes mesures sont toujours là. Relie ta montre dans ${lien("montre", "Réglages → Connexions")}, coche de nouveau « Recevoir mes données Garmin », et la suite arrive.</p><p>Garmin n'envoie pas ce que tu as couru entre les deux. Si tu as enregistré une clé Garmin, la synchro le récupère.</p>` },
  { id: "effacer", q: "Comment effacer ce que ma montre a envoyé ?", r: () => `<p>Dans ${lien("montre", "Réglages → Connexions")}, « Délier ma montre », puis coche « Effacer aussi ce qui vient de ma montre ». Tu peux aussi le faire plus tard : une fois déliée, sa carte garde un bouton « L'effacer de Foulée ».</p><p>Il faut taper EFFACER, parce que ça ne se défait pas. Seul ce qui vient de cette montre s'en va ; tes parcours, ton plan, tes objectifs et tes réglages restent. Dans Garmin Connect, rien ne change.</p>` },
], coach: [
  { id: "aussi-eleve", q: "Je suis coach : puis-je avoir un coach, moi aussi ?", r: () => `<p>Oui. ${lien("coach", "Réglages → Coach et élèves")}, « As-tu, toi aussi, un coach ? » : Oui. Choisis-le dans la liste, ou entre son code. « Mon coach » s'ajoute à « Mes élèves » dans la colonne ; ton groupe ne change pas, et tes élèves n'en voient rien.</p>` },
] };

// « Parcours » : ses questions n'apparaissent qu'à ceux qui ont la page (l'administrateur peut la retirer)
const PARCOURS = { id: "parcours", titre: "Parcours", icone: "map", questions: [
  { id: "comment", q: "Comment trouver un parcours ?", r: () => `<p>Dans <a href="#/parcours">Parcours</a>, choisis une séance de ton calendrier, ou une distance et un terrain, puis «&nbsp;Proposer des parcours&nbsp;». Les boucles partent de chez toi et ne sortent jamais de ta zone, dessinée d'après tes sorties : tu peux la corriger.</p>` },
  { id: "seance", q: "Un parcours peut-il être fait pour ma séance ?", r: () => `<p>Oui : choisis-la dans «&nbsp;Pour&nbsp;». Ses efforts tombent sur du plat, sans carrefour, juste après l'échauffement ; une séance de côtes trouve sa montée. La veille d'une séance, trois parcours t'attendent déjà, sur l'Accueil, sous la séance du jour, et en haut de Parcours.</p>` },
  { id: "presque", q: "Le parcours est presque bon : comment le changer ?", r: () => `<p>Sur sa fiche, «&nbsp;Celui-là, mais…&nbsp;» : plus court, plus plat, plus de chemin… et le reste est gardé. «&nbsp;Retoucher&nbsp;» te laisse tirer le tracé toi-même ; tu peux regarder les autres entre-temps, ta retouche t'attend. Un endroit à éviter ? Touche le parcours à cet endroit, puis «&nbsp;Ne plus passer ici&nbsp;».</p>` },
  { id: "gpx", q: "Comment importer le parcours de ma course ?", r: () => `<p>«&nbsp;Importer un fichier GPX&nbsp;», en bas des réglages de <a href="#/parcours">Parcours</a>. Puis «&nbsp;Plan d'allure&nbsp;», sur sa fiche : choisis ta course parmi tes objectifs, et tu as ton allure kilomètre par kilomètre, plus lente dans les côtes.</p>` },
  { id: "explorer", q: "Que montre « Explorer » ?", r: () => `<p>Tes sorties, telles que ta montre les a tracées, l'une sur l'autre : en orange, une fois ; presque noir, ton chemin de tous les jours. En violet, les chemins et les rues de ta zone qui t'attendent : «&nbsp;Un parcours qui en découvre&nbsp;» va les chercher.</p>` },
  { id: "explorer-manque", q: "Pourquoi manque-t-il des sorties sur « Explorer » ?", r: () => `<p>Foulée ne va chercher d'office que la trace des six derniers mois ; des sorties d'avant, il n'a que le résumé. Avec ta clé Garmin, «&nbsp;Reprendre leurs traces&nbsp;», sous la légende, les redemande : elles arrivent au fil des synchros. Une séance sur tapis n'a pas de trace.</p>` },
  { id: "deja-courus", q: "Comment savoir si j'ai déjà couru un parcours ?", r: () => `<p><a href="#/parcours/mes">Mes parcours</a> le dit sous chacun : «&nbsp;Couru le 12 novembre&nbsp;», ou «&nbsp;Pas encore couru&nbsp;». Foulée compare tout seul tes sorties à ceux que tu gardes. Dans l'autre sens, ta semaine, ton calendrier et la page Séance donnent le nom du parcours que tu as suivi.</p>` },
  { id: "passages", q: "Où voir mes progrès sur un parcours ?", r: () => `<p>Enregistre-le : Foulée retrouve dans tes sorties chaque fois que tu l'as couru. «&nbsp;Couru 8 fois&nbsp;», sur sa fiche, montre tes temps, ton allure et ton cœur.</p>` },
  { id: "prive", q: "Qui voit mes parcours ?", r: () => `<p>Toi seul. Ton coach n'en voit rien, et ta zone ne sort pas du serveur de Foulée. Garmin reçoit seulement ceux que tu envoies sur ta montre.</p>` },
] };

/** L'aide telle que ce Foulée la montre : les thèmes, avec leurs questions, réponses comprises. */
export function adapte(faq, online, boot) {
  if (!online) return faq;
  const more = boot?.en_ligne?.fonctions?.parcours ? [PARCOURS] : [];
  const at = faq.findIndex((cat) => cat.id === "entrainement") + 1;
  return [...faq.slice(0, at), ...more, ...faq.slice(at)].map((cat) => ({ ...cat, titre: TITRES[cat.id] || cat.titre,
    questions: [...cat.questions, ...(EN_PLUS[cat.id] || [])].flatMap((item) => {
      const other = EN_LIGNE[`${cat.id}-${item.id}`];
      if (other === undefined) return [item];
      if (other === null) return [];
      return [typeof other === "function" ? { ...item, r: (boot) => other(item.r(boot)) } : { ...item, ...other }];
    }) })).filter((cat) => cat.questions.length);
}
