# Control-plane Laz depuis BâtiAdmin (BFF)

Le BFF expose le control-plane Laz sous `/api/admin/laz`.

## Lecture (rôles `admin` et `admin_read`)

- `GET /api/admin/laz/companies`
- `GET /api/admin/laz/companies/{company_id}/access`
- `GET /api/admin/laz/companies/{company_id}/entitlements`
- `GET /api/admin/laz/health`, `GET /api/admin/laz/integrations`

La réponse est filtrée côté BFF sur une liste blanche de champs de
gouvernance (aucune donnée métier privée ne transite).

## Mutation bornée (rôle `admin` uniquement)

`PATCH /api/admin/laz/companies/{company_id}/access/{membership_id}`
avec corps `{ "role"?: "admin"|"manager"|"member", "is_active"?: boolean }`.

Contrôles, dans l'ordre :

1. **Session** valide (401 sinon) ; `require_session` refuse déjà tout rôle
   non admin sur une méthode de modification, et la route vérifie à nouveau
   la présence du rôle `admin` (`admin_read` est donc interdit → 403).
2. **CSRF** : en-tête `X-CSRF-Token` valide (`require_csrf`).
3. **Réauthentification** : jeton éphémère `X-Reauth-Token` valide et récent,
   émise par le parcours WebAuthn du BFF.
4. **Validation et confirmation** : segments d'identifiants bornés, au moins un
   champ, rôles gérables limités à `admin`/`manager`/`member` (`owner` exclu),
   puis en-tête `X-Admin-Confirm: confirm` requis.
5. **Proxy Laz** : appel serveur à serveur avec la clé `X-Admin-Key` et la
   confirmation transmise ; la réponse est filtrée sur une liste blanche
   (`company_id`, `membership_id`, `user_id`, `role`, `is_active`).
6. **Journalisation** : chaque tentative (succès ou refus) est inscrite dans
   le journal d'audit append-only à chaîne HMAC du BFF
   (action `laz.access.update`, résultats `success`/`denied`).

## Entitlements : lecture seule, pas de mutation

Comme côté Laz, aucune mutation d'entitlements n'est proxyfiée : **le registre
central Laz reste la source de vérité des droits**. Voir
`docs/CONTROL_PLANE_ADMIN.md` dans le dépôt BatiSwift-Laz pour le détail de ce
choix.
