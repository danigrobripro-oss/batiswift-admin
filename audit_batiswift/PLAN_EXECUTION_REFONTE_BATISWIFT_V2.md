# Plan d’exécution V2 — Refonte de BâtiSwift

> **Version :** 2.0  
> **Date :** 2026-11-11  
> **Statut :** plan de travail à valider — ce document n’autorise ni modification de production ni migration.

## 1. Objet, périmètre et limites des éléments consultés

Ce plan reprend le plan V1 et ses inventaires fonctionnels. Il en corrige les décisions présentées comme acquises alors qu’elles ne sont pas démontrées : migration obligatoire vers Svelte, couverture de tests uniforme de 80 %, migration de base de données, fusion ou suppression de pages, déploiement Canary/Blue-Green, outils d’infrastructure imposés et calendrier/budget présentés comme certains.

Le plan V1 est accessible dans `audit_batiswift`. Les dossiers BâtiAdmin, BâtiSwift et agent-btp sont accessibles. **Aucun rapport d’audit distinct n’a été trouvé dans les dossiers consultés.** Les listes du V1 décrivent des fonctionnalités à préserver, mais ne constituent pas une preuve de leur fonctionnement. Le rapport `JULES_REPORT.md` porte sur un autre dépôt et n’est pas une preuve d’état de BâtiSwift. En conséquence, aucune fonction n’est déclarée opérationnelle sur la seule base du V1 ou d’une documentation descriptive.

La première étape devra retrouver le rapport d’audit attendu ou, s’il est indisponible, faire valider une qualification factuelle limitée aux parcours et fonctions du périmètre. Aucun résultat absent ne doit être reconstitué ou attribué à l’audit.

Le périmètre fonctionnel à préserver est celui du V1 : authentification et rôles, espace client, espace artisan et leads, paiements et Stripe, modules BâtiSwift AI, administration BâtiAdmin, pages publiques et intégrations externes. La liste détaillée et les routes effectives seront confirmées lors de l’inventaire.

**Ce plan ne réalise aucun changement de code, de base de données, de configuration ou de déploiement.** Il ne prescrit aucune migration réelle, suppression de fichier, commit, push ni intervention en production. Chaque étape d’exécution ultérieure devra être autorisée séparément.

## 2. Objectifs et principes directeurs

1. Préserver les parcours, données, permissions, contrats API, liens entrants et intégrations dont l’existence est vérifiée.
2. Établir un état initial vérifiable : fonctionnement réel, fonctionnement partiel, absence d’implémentation et éléments non vérifiés ne seront pas confondus.
3. Sécuriser et fiabiliser les parcours critiques avant de refondre les interfaces.
4. Comparer, sur un prototype équivalent, la modernisation progressive du frontend actuel et une option Svelte ; ne retenir Svelte que si des critères mesurables justifient le coût et les risques.
5. Conserver Flask et SQLAlchemy à ce stade. Prévoir PostgreSQL en préproduction et en production ; analyser le schéma avant toute décision d’introduire Alembic. Toute migration future devra être non destructive, répétable et précédée d’essais de restauration.
6. Préserver les endpoints et leur comportement compatible. Toute évolution devra être additive ou accompagnée d’une stratégie de compatibilité vérifiée.
7. Ne supprimer ou fusionner aucune page avant d’avoir établi ses liens entrants, scripts, appels API, authentification, rôles et permissions, puis obtenu une validation explicite.
8. Garder BatiAdmin isolé jusqu’à vérification de ses dépendances, de ses frontières de sécurité et de son mode de déploiement.
9. Adapter sauvegarde, déploiement et retour arrière aux capacités réellement disponibles chez l’hébergeur. Ne pas présumer d’un déploiement progressif, d’un rollback automatique ni d’une restauration en moins d’un délai arbitraire.
10. N’ajouter Docker, Redis, Prometheus, Grafana ou un autre service que si un besoin démontré, les capacités d’exploitation et le coût le justifient.
11. Prioriser les tests des parcours critiques et des contrats ; ne pas imposer de seuil général de couverture de code.
12. N’estimer durée, budget et effectif qu’après clarification du périmètre, de l’hébergement, des dépendances et des ressources disponibles.

## 3. Registre fonctionnel et règles de qualification

### 3.1 Statuts à employer

Chaque fonction et parcours du périmètre doit recevoir un statut avec une preuve datée et reproductible :

| Statut | Règle de classement |
|---|---|
| **Opérationnelle** | Parcours exécuté avec succès dans un environnement identifié, avec résultat attendu et dépendances réelles vérifiés. Une capture de page ou la présence de code seule ne suffit pas. |
| **Partielle** | Fonction démontrée seulement sur une partie du parcours, dans certains cas ou avec une dépendance simulée/indisponible ; la limite est décrite. |
| **Non implémentée** | Fonction attendue et vérifiée comme absente, sans implémentation utilisable. L’absence doit être constatée, et non déduite d’un échec d’environnement ou d’un manque d’accès. |
| **Non vérifiée** | Preuves insuffisantes, environnement inaccessible ou comportement indéterminé. Ce statut est temporaire ; il ne signifie ni opérationnel ni non implémenté. |

Une preuve indique au minimum : identifiant de fonction, date, environnement, préconditions, étapes, résultat observé, résultat attendu, dépendances réelles ou simulées, anomalie éventuelle et personne ayant validé. Les secrets, données personnelles et données de production ne doivent pas être recopiés dans le registre.

### 3.2 État de départ à ne pas surinterpréter

Les éléments actuellement consultés ne permettent pas d’attribuer de façon fiable les statuts opérationnelle, partielle ou non implémentée aux fonctionnalités listées dans le V1. Leur statut de départ est donc **non vérifié**, jusqu’à production de preuves. Ce n’est pas une conclusion que toutes les fonctionnalités seraient absentes ou défaillantes.

| Domaine à préserver d’après le V1 | Éléments à qualifier |
|---|---|
| Authentification (AUTH-01 à AUTH-14) | Inscription par rôle, connexion/déconnexion, confirmation e-mail, récupération/réinitialisation, rôles, bascule de contexte, rafraîchissement JWT, sessions et validations. |
| Leads (LEAD-01 à LEAD-17) | Liste et filtres, détail/sélection, achat, attribution après paiement, historique, tags, feedback, relances, statistiques, rayon et crédits. |
| Paiements (PAY-01 à PAY-09) | PaymentIntent, parcours carte, confirmations et webhooks succès/échec, Stripe Connect, état du compte et crédits. |
| BâtiSwift AI (AI-01 à AI-28) | Modules Qualification, Chantier, Achats, Travaux supplémentaires et Coordination, abonnements, vérification, quotas, protections et intégrations fournisseurs. **Aucun module IA n’est considéré opérationnel sans exécution réussie avec le fournisseur réel et les contrôles attendus.** |
| Administration (ADMIN-01 à ADMIN-08) | Tableau de bord, statistiques, listes, capacité système, vue Stripe et authentification/permissions. |
| Espaces client, artisan et public | Pages, formulaires, navigation, scripts, appels API, redirections et comportements réellement accessibles. |

L’inventaire final devra conserver chaque identifiant fonctionnel V1, ajouter les fonctions découvertes dans les preuves existantes, et relier chaque page/API aux fonctions correspondantes. Les écarts, doublons apparents et pages sans propriétaire seront consignés ; aucune page ne sera fusionnée ou supprimée sur cette seule base.

## 4. Phases d’exécution

### Phase 1 — Sécurisation et préparation

**Objectif :** disposer d’un périmètre, d’un environnement d’essai, de preuves et de procédures de protection avant toute refonte.

**Dépendances :** accès autorisés aux dépôts, à la documentation et aux environnements non productifs ; responsable désigné pour valider les accès et les données de test.

**Tâches**
- Récupérer et référencer l’audit existant s’il est disponible ; sinon consigner son indisponibilité et convenir de la méthode de qualification limitée au périmètre du V1.
- Établir l’inventaire des pages, routes, liens entrants, scripts, appels API, rôles, permissions, intégrations, tâches planifiées et propriétaires. Inclure séparément BatiAdmin.
- Recenser les endpoints, méthodes, schémas de requête/réponse, codes de statut, mécanismes d’authentification et consommateurs connus ; établir des exemples de référence sans secrets ni données personnelles.
- Décrire le schéma réel de base, les données sensibles, les contraintes, les relations et le mode de sauvegarde/restauration. **Ne pas migrer ni modifier le schéma à cette phase.**
- Vérifier les environnements et les limites réelles de l’hébergement : déploiement, accès aux logs, sauvegardes, restauration, variables/secrets, disponibilité de PostgreSQL, fenêtre de retour arrière et éventuelle capacité de déploiement progressif.
- Définir les règles de gestion des secrets, les comptes de test et la séparation des données ; ne pas utiliser de données de production sans autorisation et protection appropriées.
- Produire le registre fonctionnel avec les statuts définis en §3 et les preuves manquantes.
- Proposer une première procédure de sauvegarde et de retour arrière, sans l’exécuter en production.

**Critères de validation mesurables**
- 100 % des fonctionnalités listées dans le V1 sont présentes dans le registre avec un identifiant conservé et un statut justifié ou « non vérifié ».
- 100 % des pages et endpoints connus sont inventoriés ou explicitement marqués « accès/information manquante » ; BatiAdmin figure comme périmètre distinct.
- Chaque endpoint inventorié dispose d’un contrat de référence ou d’une lacune documentée.
- Pour chaque environnement disponible, accès, base de données et capacités de sauvegarde/restauration sont consignés ; aucune capacité inconnue n’est présentée comme acquise.
- Le propriétaire et la procédure d’approbation des changements sont identifiés avant d’autoriser une phase de modification.

**Risques et protections :** documentation obsolète ou audit absent → marquer les lacunes, ne pas les combler par hypothèse ; fuite de secret ou donnée → données fictives, accès minimaux et stockage protégé ; périmètre BatiAdmin mal connu → isolement maintenu.

**Passage à la phase suivante :** registre initial et cartographie approuvés ; environnements de test disponibles ou blocages formellement acceptés ; plan de protection des données défini. Aucune migration ou suppression n’est une condition de passage.

### Phase 2 — Tests des parcours critiques et fiabilisation

**Objectif :** tester d’abord les parcours à fort impact et définir un socle fiable de non-régression avant de choisir l’architecture frontend.

**Dépendances :** inventaire et contrats de la phase 1 ; données de test ; environnements autorisés. Les tests de paiement utilisent le mode test du fournisseur. Les services IA simulés ne prouvent pas le fonctionnement réel d’un module.

**Tâches**
- Définir avec les responsables les parcours critiques, résultats attendus, rôles et niveaux de priorité.
- Construire des tests reproductibles pour les parcours vérifiables, en commençant par :
  1. inscription/connexion, rôle, accès autorisé/refusé, déconnexion et récupération de compte ;
  2. création et consultation d’une demande client ;
  3. découverte/filtrage d’un lead, achat en mode test, retour de paiement et traitement du webhook ;
  4. lecture de l’historique/crédits et contrôles de permissions associés ;
  5. accès BatiAdmin avec ses permissions propres, si un environnement sûr est disponible ;
  6. pages publiques et liens essentiels vers les parcours authentifiés.
- Vérifier les endpoints existants et la compatibilité des contrats sur des cas représentatifs, y compris erreurs d’authentification, rôles et entrées invalides.
- Tester l’idempotence et les résultats métier des webhooks, sans provoquer de paiement réel.
- Pour chaque module IA, distinguer test d’interface, test avec réponse simulée et test d’intégration exécuté avec le fournisseur réel. Consigner abonnement, quota, erreurs et limites observés ; ne pas conclure au fonctionnement réel à partir d’un mock.
- Corriger et retester en priorité les défauts bloquants ou à risque élevé. Les changements correctifs éventuels seront soumis à une autorisation séparée et limités au périmètre.
- Choisir les tests unitaires, d’intégration et E2E pertinents selon le risque ; suivre les résultats par parcours, non par un objectif global arbitraire de couverture.

**Critères de validation mesurables**
- Chaque parcours critique convenu possède au moins un test reproductible, un résultat attendu et un propriétaire de validation.
- Tous les tests critiques sélectionnés passent sur un environnement identifié, ou chaque échec restant est documenté, priorisé et assorti d’une décision de blocage/acceptation.
- Aucun paiement réel ni appel externe non autorisé n’est déclenché par les tests.
- Pour chaque endpoint couvert, le comportement existant est comparé au contrat de référence ; chaque écart est classé comme bug, changement explicitement accepté ou ambiguïté bloquante.
- Chaque fonction IA reste « non vérifiée » ou « partielle » tant qu’une preuve end-to-end avec fournisseur réel n’a pas satisfait les critères fonctionnels et de sécurité convenus.

**Risques et protections :** paiements ou messages réels déclenchés → environnements sandbox et garde-fous ; faux sentiment de qualité par couverture globale → tests priorisés par risque ; disponibilité des fournisseurs → échecs externes distingués des défauts applicatifs.

**Passage à la phase suivante :** scénarios critiques définis et résultats initiaux approuvés ; incompatibilités API bloquantes résolues ou assorties d’une décision écrite ; anomalies critiques de sécurité ou d’accès bloquent le passage jusqu’à traitement ou acceptation explicite par le responsable compétent.

### Phase 3 — Prototype et décision sur l’architecture frontend

**Objectif :** comparer factuellement une modernisation progressive du frontend actuel à une option Svelte, sans migration générale préalable.

**Dépendances :** contrats API et parcours prioritaires des phases 1 et 2 ; équipe et critères de comparaison approuvés.

**Tâches**
- Choisir une tranche verticale représentative et non critique pour le prototype, comprenant au minimum navigation, chargement de données, état d’erreur et une action de formulaire ; conserver les endpoints existants.
- Réaliser un prototype comparatif : amélioration progressive dans la technologie frontend en place, et prototype Svelte seulement si le coût d’un second prototype est accepté.
- Évaluer les deux options sur le même scénario et les mêmes critères : fidélité fonctionnelle, compatibilité avec pages et scripts existants, accessibilité, performance mesurée, maintenabilité, compétences disponibles, dépendances, complexité de déploiement/retour arrière et effort estimé.
- Documenter les hypothèses, écarts, mesures et coût de maintien des deux options.
- Maintenir Flask et SQLAlchemy. Examiner le schéma existant avant de décider s’il faut introduire Alembic ; si retenu, spécifier une stratégie non destructive avec essai sur copie et plan de retour. PostgreSQL est la cible de préproduction et de production, sous réserve de confirmer les capacités de l’hébergement ; aucun basculement de base n’est autorisé par cette décision seule.

**Critères de validation mesurables**
- Le prototype exécute le même scénario de bout en bout contre les contrats API existants, sans endpoint supprimé ni changement silencieux de format.
- Les critères de comparaison sont renseignés avec des observations mesurées ou des limites explicitement marquées « non mesuré ».
- Une décision motivée — modernisation progressive, Svelte, ou expérimentation complémentaire — est validée par les responsables produit et technique.
- La décision comprend coût/risque, stratégie de coexistence, compatibilité des URLs et conditions de retour arrière ; « plus moderne » ou une préférence seule ne constitue pas une preuve d’intérêt.
- Le choix de base de données et l’éventuel usage d’Alembic sont documentés séparément ; aucune migration destructive n’est envisagée.

**Risques et protections :** prototype non représentatif → même tranche et critères pour les deux approches ; coût de réécriture sous-estimé → preuve limitée, estimation explicitement incertaine ; changement de contrats API → tests de compatibilité comme condition d’acceptation.

**Passage à la phase suivante :** décision frontend signée et limites d’architecture documentées ; contrat de coexistence et conditions de retour arrière validés. Sans décision probante en faveur de Svelte, la modernisation progressive reste l’option de référence.

### Phase 4 — Refonte UX/UI et système de design

**Objectif :** concevoir un langage visuel et des parcours cohérents sans altérer les fonctions, autorisations ou contrats existants.

**Dépendances :** parcours et pages inventoriés ; résultats des tests critiques ; décision frontend de la phase 3.

**Tâches**
- Cartographier les parcours par rôle et les états normaux, chargement, erreur, vide, accès refusé et succès.
- Définir les objectifs UX avec les utilisateurs/parties prenantes, puis proposer maquettes et prototypes testables.
- Établir les tokens et composants réutilisables adaptés à la technologie choisie ; vérifier clavier, focus, contrastes, libellés, responsive et retours d’erreur.
- Réaliser des revues par espace et page. Vérifier les points qui semblaient dupliqués dans V1 — notamment `client.html` / `client-dashboard.html` et `dashboard.html` / `artisan.html` — au regard des routes, liens, scripts, appels API, rôles et permissions.
- Maintenir les pages et leurs URLs existantes durant la conception. Documenter les redirections ou changements éventuels ; aucune fusion/suppression n’est validée implicitement par les maquettes.
- Conserver BatiAdmin isolé et concevoir ses évolutions dans ses frontières actuelles tant que dépendances et déploiement ne sont pas validés.

**Critères de validation mesurables**
- 100 % des parcours critiques disposent d’un flux UX et d’états d’erreur/permission documentés.
- Chaque page incluse dans une tranche de travail possède un mapping vers son URL, rôle, scripts, appels API et fonction(s) V1 ; les éléments inconnus restent signalés.
- Les prototypes des parcours critiques sont revus par au moins un représentant de chaque rôle concerné ; les retours bloquants sont résolus ou explicitement acceptés.
- Les contrôles clavier et les mesures de contraste convenus satisfont les critères d’accessibilité adoptés avant implémentation ; les écarts sont consignés et priorisés.
- Aucun endpoint, accès, lien ou contenu fonctionnel n’est retiré par la seule décision de design.

**Risques et protections :** design au détriment de la fonction → tests et mapping fonctionnels ; confusion entre pages similaires et pages redondantes → analyse des usages/permissions avant décision ; composants globaux causant une régression transversale → validation sur les pages représentatives avant diffusion.

**Passage à la phase suivante :** UX, système de design, pages de la première tranche et critères d’accessibilité approuvés ; chaque changement de route ou de permission dispose d’une validation métier et technique.

### Phase 5 — Modernisation progressive des espaces

**Objectif :** livrer par tranches isolées, observables et réversibles, sans bascule globale ni perte de compatibilité.

**Dépendances :** décision frontend ; UX validée ; tests critiques disponibles ; environnements et méthode de retour arrière compris.

**Ordre indicatif des tranches — à confirmer selon dépendances réelles**
1. Pages publiques et navigation, pour valider le système de design avec un risque d’accès limité.
2. Authentification et gestion des sessions, avec tests renforcés sur rôles, permissions, redirections et token.
3. Espace client, incluant la création et le suivi de demandes.
4. Espace artisan et leads, incluant filtres, achat et historique.
5. BâtiSwift AI, uniquement après preuve séparée des appels réels, abonnements et quotas ; ne pas présenter des modules simulés comme fonctionnels.
6. BatiAdmin en dernier ou dans une tranche séparée, après vérification indépendante des dépendances, permissions, consommateurs et déploiement ; ne pas le fusionner avec BâtiSwift par défaut.

**Tâches communes à chaque tranche**
- Définir la portée exacte, les fonctions V1 incluses, les critères d’acceptation et la procédure de retour arrière avant travaux.
- Implémenter uniquement la tranche autorisée ; maintenir les endpoints, URLs et comportements existants ou fournir une compatibilité documentée et testée.
- Exécuter les tests de parcours et contrats de la tranche, vérifier les permissions par rôle et analyser logs/erreurs en environnement non productif.
- Conserver l’ancienne route ou page tant que ses usages et dépendances n’ont pas été vérifiés. Toute fusion ou suppression exige une preuve d’absence d’usage, des redirections/compatibilités testées, une revue des scripts/API/authentification/permissions et un accord explicite.
- Revoir le schéma et les effets sur les données avant toute évolution de base. Toute décision d’introduire Alembic intervient seulement après analyse et doit privilégier des migrations non destructives, avec test sur copie, sauvegarde vérifiée et retour arrière défini.
- N’activer une dépendance d’infrastructure que si son besoin est démontré et si son exploitation est couverte.

**Critères de validation mesurables**
- Chaque tranche satisfait tous ses critères d’acceptation et tests critiques ; les anomalies restantes ont une gravité, un responsable et une décision d’acceptation documentés.
- Aucun contrat API existant ciblé ne régresse sur les tests de compatibilité ; chaque écart est approuvé et documenté avant activation.
- Pour chaque changement d’accès, les cas permis et refusés sont testés pour chaque rôle concerné.
- Les paiements et webhooks passent les scénarios en mode test ; les IA sont étiquetées selon le niveau réel de test (mock, sandbox ou fournisseur réel).
- La procédure de retour arrière de la tranche est revue et réalisable avec les moyens réellement disponibles ; durée cible déterminée à partir d’un essai non productif, pas supposée.
- Aucun retrait/fusion de page n’intervient sans la validation complète définie ci-dessus.

**Risques et protections :** régression croisée entre pages → tranches petites et tests de contrat ; incohérence d’API → compatibilité maintenue ; migration de données non réversible → différer, analyser et tester sur copie ; BatiAdmin couplé ou exposé → isolement maintenu ; choix d’infrastructure prématuré → justification opérationnelle et de coût exigée.

**Passage à la phase suivante :** toutes les tranches retenues sont validées dans des environnements non productifs, les écarts connus sont acceptés par écrit et le plan de lancement/retour est vérifiable. Les fonctions explicitement exclues restent identifiées ; leur exclusion ne vaut pas validation de fonctionnement.

### Phase 6 — Validation générale et préparation au lancement

**Objectif :** établir l’aptitude au lancement et son mode opératoire réel, sans présumer que l’hébergement permet une bascule sans interruption.

**Dépendances :** tranches retenues terminées ; environnements de préproduction opérationnels ; responsables d’exploitation et de produit identifiés.

**Tâches**
- Exécuter le jeu de tests de régression des parcours critiques et des contrats API sur l’ensemble de la version candidate.
- Valider en préproduction PostgreSQL, sous réserve de disponibilité de l’hébergement, avec un schéma et des paramètres représentatifs mais des données contrôlées. Documenter toute différence avec la production.
- Tester sauvegarde et restauration sur environnement non productif ; vérifier intégrité des données restaurées et compatibilité code/base.
- Revoir sécurité des accès, permissions, secrets, dépendances, journaux et intégrations ; traiter les vulnérabilités bloquantes selon une décision de risque formelle.
- Vérifier performance et accessibilité des parcours prioritaires avec seuils convenus avant mesure. Ne pas imposer un score universel Lighthouse ni une cible de couverture comme substituts à l’acceptation fonctionnelle.
- Documenter runbook, responsabilités, prérequis, surveillance disponible, critères de suspension, procédure de retour arrière et communication utilisateur.
- Comparer les options de lancement réellement offertes par l’hébergement (déploiement progressif, bascule simple, fenêtre de maintenance, rollback code et données). Choisir une méthode uniquement après vérification. Si la restauration des données ne peut pas être garantie, réduire le périmètre de changement de données ou différer le lancement.
- Présenter une estimation actualisée de durée, budget, effectifs et coûts récurrents, avec hypothèses, fourchette et facteurs d’incertitude. Les 22 semaines et 51 500 € du V1 sont des estimations à justifier, non des nécessités ni des engagements.
- Soumettre une décision go/no-go distincte. La présente mission ne donne pas d’autorisation de déploiement en production.

**Critères de validation mesurables**
- Tous les tests de parcours critiques et de compatibilité retenus passent sur la version candidate, ou toute exception est explicitement acceptée par les responsables désignés.
- Les fonctions restent classées selon leurs preuves ; aucun module IA n’est appelé « opérationnel » sur la base de mocks ou d’une interface seule.
- Sauvegarde et restauration ont été exécutées et vérifiées en environnement non productif ; propriétaires et limites de restauration sont consignés.
- Les seuils de performance, accessibilité et erreurs sont définis avant l’évaluation, mesurés sur les parcours convenus et les écarts documentés.
- Le mode de déploiement et de retour arrière est compatible avec les capacités vérifiées de l’hébergement ; prérequis, responsabilités, critères d’arrêt et risques de données sont approuvés.
- Le go/no-go, les risques résiduels, l’estimation révisée et les décisions restantes sont consignés. Sans accord explicite, aucun lancement en production.

**Risques et protections :** hébergement sans bascule/rollback rapide → prévoir fenêtre et critères d’arrêt adaptés ou différer ; restauration incompatible après changement de schéma → séparation des changements et essais avant lancement ; dépendance externe indisponible → mode dégradé et décision métier documentés.

**Condition de clôture :** dossier de validation et décision go/no-go approuvés. Cette phase prépare un éventuel lancement ; elle n’autorise ni ne déclenche à elle seule une intervention en production.

## 5. Décisions restant à prendre

| Décision | Responsable(s) attendu(s) | Éléments requis |
|---|---|---|
| Où se trouve le rapport d’audit existant et qui en valide les constats ? | Responsable projet / technique | Référence accessible, date, périmètre et statut des constats. Si introuvable, validation d’une qualification ciblée. |
| Quels parcours et fonctions sont réellement critiques pour le lancement ? | Produit / opérations | Priorités par rôle, impact métier et dépendances externes. |
| Quelle option frontend est retenue ? | Produit / technique | Résultats comparatifs du prototype, coût d’entretien et plan de compatibilité. |
| L’hébergement supporte-t-il PostgreSQL de préproduction et de production, les sauvegardes et quel mode de déploiement ? | Exploitation / hébergeur | Capacités, limites, coût, restauration et modalités d’accès vérifiés. |
| Alembic est-il utile après analyse du schéma ? | Technique / données | Inventaire du schéma, stratégie de migration non destructive et essais de restauration. |
| Comment BatiAdmin est-il authentifié, déployé et relié aux API ? | Responsable BatiAdmin / sécurité | Dépendances, frontières de confiance, permissions et consommateurs vérifiés. |
| Quels fournisseurs IA sont utilisés, avec quelles clés, quotas, coûts et critères de succès ? | Produit / technique | Essais réels autorisés, comportement d’erreur, confidentialité et coûts. |
| Quels seuils d’accessibilité, performance et disponibilité sont nécessaires ? | Produit / exploitation | Mesures de référence et objectifs adaptés aux usages. |
| Quels rôles et capacités sont disponibles pour livrer et maintenir la refonte ? | Direction / projet | Disponibilités, compétences, support et responsabilités d’exploitation. |
| Quelle fourchette de calendrier et de budget est défendable ? | Direction / projet | Périmètre décidé, ressources, coût hébergement/outils et incertitudes. Les valeurs 22 semaines / 51 500 € du V1 restent à justifier. |
| Quelle procédure autorisera un lancement en production et qui donnera le go/no-go ? | Direction / exploitation | Runbook vérifié, critères de suspension, communication et approbations requises. |

## 6. Synthèse des garde-fous

- Pas de migration globale Svelte sans prototype comparatif concluant.
- Flask et SQLAlchemy restent en place à ce stade ; PostgreSQL est visé pour la préproduction et la production, après validation des capacités réelles de l’hébergement.
- Pas d’Alembic avant analyse du schéma ; pas de migration destructive.
- Pas de rupture d’API, de fusion ou suppression de page sans preuve de compatibilité et validation explicite.
- BatiAdmin reste isolé jusqu’à vérification de ses dépendances et de son déploiement.
- Aucun module IA n’est réputé opérationnel sans preuve avec les dépendances réelles.
- Aucune technologie d’infrastructure ne s’ajoute sans nécessité démontrée.
- Les tests sont priorisés par parcours critique et risque, sans seuil global arbitraire de couverture.
- Durée, budget, stratégie de déploiement et délai de rollback restent des hypothèses jusqu’à validation par des mesures et capacités réelles.
- La production demeure hors périmètre de ce document et nécessite une autorisation séparée.
