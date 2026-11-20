# Recette P9 — Keycloak réel

## Statut : **NON EXÉCUTÉE**

Le poste ne dispose ni de Java, ni de Docker, ni d'un accès réseau permettant de
télécharger Keycloak. Aucun realm réel n'a donc été testé. Les tests OIDC du
dépôt utilisent un faux fournisseur (clé RSA locale, JWKS et token signés) :
ils prouvent la validation du BFF, **pas** le comportement de Keycloak.

## Protocole à exécuter avant toute mise en production

1. Installer un JDK 21 (gratuit) et Keycloak (gratuit), ou utiliser un realm de
   test fourni par l'équipe.
2. Créer le realm `batiswift-admin-test`, un client confidentiel `bff` avec PKCE
   S256 et l'URI de redirection exacte.
3. Activer l'OTP obligatoire pour le rôle `batiswift-admin` (flow + action
   requise `CONFIGURE_OTP`).
4. Configurer le mapping ACR → LoA et vérifier que `acr` vaut la valeur attendue.
5. Créer deux utilisateurs : A avec OTP enrôlé, B sans OTP.
6. Vérifier : A obtient une session ; B ne peut pas se connecter ; un token sans
   `acr` est refusé par le BFF (403).
7. Consigner les claims observés (`acr`, `amr`, `auth_time`, `sid`).

## Critère de passage

`acr` émis de façon fiable et égal à `OIDC_EXPECTED_ACR` pour un utilisateur
avec MFA, absent ou différent sinon. En cas d'échec, **aucun administrateur ne
doit être exposé** : corriger le realm, jamais contourner le BFF.
