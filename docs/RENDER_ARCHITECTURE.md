# Déploiement Render BâtiAdmin

## Services indépendants

Le `render.yaml` racine est la référence et décrit le frontend statique
`batiswift-admin-frontend` et le BFF FastAPI `batiswift-admin-bff`. Le fichier
`bff/render.yaml` reflète les mêmes deux services pour les installations qui
pointent explicitement dessus. Le site statique publie `frontend/` et
génère `js/runtime-config.js` pendant son build. Le BFF a `rootDir: bff` et ne
sert plus les fichiers frontend du dépôt.

Renseigner les URL Render réellement attribuées aux services (sans inventer les
domaines) :

- frontend, dans le service statique : `BATISWIFT_BFF_URL=https://<URL-BFF>` ;
- BFF : `BFF_URL=https://<URL-BFF>` et `FRONTEND_URL=https://<URL-FRONTEND>` ;
- BFF : `ALLOWED_HOSTS=<hôte-BFF>` et `ALLOWED_ORIGINS=https://<URL-FRONTEND>` ;
- BFF : `OIDC_REDIRECT_URI=https://<URL-BFF>/auth/callback` ;
- BFF : `WEBAUTHN_RP_ID=<hôte-FRONTEND>` et
  `WEBAUTHN_ORIGIN=https://<URL-FRONTEND>`.

`OIDC_ISSUER` doit être l'émetteur exact publié par le fournisseur sur HTTPS.
Le BFF vérifie que la découverte annonce ce même issuer et que les endpoints
d'autorisation, de jeton et JWKS utilisent HTTPS.

Les quatre URL/origines doivent désigner les deux services effectivement créés
sur Render. `BATISWIFT_BFF_URL` et `BFF_URL` doivent être identiques. Ajouter
l'URI de callback exacte dans le fournisseur OIDC. Le BFF n'a pas besoin du
répertoire `frontend/` et son build s'effectue à partir de `bff/requirements.txt`.
La version Python du BFF est fixée à la famille 3.12 dans
`bff/.python-version`. Les tests locaux ont tourné sous Python 3.12.9 ; Render
sélectionnera le dernier correctif 3.12 disponible. Le dépôt exige Python
`>=3.12`.

## Authentification cross-origin

Les appels du frontend utilisent `credentials: include`. En production les
cookies de session sont Secure et SameSite=None, le BFF autorise seulement
l'origine frontend déclarée, et les opérations mutantes obtiennent un jeton
lié à la session via `GET /auth/csrf`, envoyé ensuite dans `X-CSRF-Token`.
Le callback OIDC redirige vers le frontend après avoir créé la session.

Les domaines `onrender.com` de deux services indépendants sont cross-site. Le
cookie de session reste host-only sur le BFF ; il n'est pas partagé au domaine
parent. Même avec SameSite=None, un navigateur ou une politique d'entreprise
qui bloque les cookies tiers peut refuser la session. Le test local ne peut pas
prouver leur acceptation sur les navigateurs de production : valider login,
appel authentifié, CSRF, Passkey et logout dans les navigateurs ciblés avant la
mise en service. Si les cookies tiers sont bloqués, les domaines Render actuels
ne permettent pas de garantir cette architecture cookie-based ; il faudra une
décision sur une origine same-site ou une architecture d'authentification
différente. Aucun domaine personnalisé n'est présumé disponible.

## PostgreSQL et mise en service

Le BFF doit utiliser une base dédiée BatiAdmin et une URL `DATABASE_URL` avec
le pilote `asyncpg` (les URL `postgresql://` sont converties par le code). Les
migrations versionnées sont `0001` à `0007`. Elles ne sont pas exécutées au
démarrage et aucune migration n'est configurée comme release automatique.

Procédure manuelle avant activation du service :

1. Confirmer que `DATABASE_URL` pointe vers la base BatiAdmin prévue, jamais la
   base marketplace Agent BTP, et disposer d'une sauvegarde vérifiée.
2. Depuis le répertoire `bff/`, exécuter `python -m alembic upgrade head` en
   utilisant une URL de base explicitement vérifiée.
3. Vérifier la révision Alembic courante et les sept migrations appliquées.
4. Vérifier que les triggers `trg_admin_audit_immutable` et
   `trg_admin_audit_no_truncate` sont présents et activés ; le BFF refuse le
   démarrage de ses services de production si l'une des deux protections manque.
5. Tester une connexion authentifiée, une opération CSRF protégée et la sonde
   `/healthz`. Cette dernière vérifie uniquement que le processus répond, pas
   la disponibilité PostgreSQL.

Ne pas lancer les tests `test_migrations.py` ou `test_sql_sessions.py` contre
une base réelle : les tests d'intégration PostgreSQL utilisent une base dédiée
jetable et certains suppriment son schéma `public`.
