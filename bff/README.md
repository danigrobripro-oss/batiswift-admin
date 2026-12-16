# BFF BâtiSwift Admin — L2

Backend-for-frontend FastAPI du centre de pilotage BâtiSwift Admin.
L1 : socle, configuration, journalisation, erreurs, `/healthz`.
L2 : PostgreSQL Admin, sessions, OIDC/MFA, `/api/me`, CSRF, audit, bootstrap.

## Périmètre

- **Aucune donnée marketplace** n'est copiée : la base Admin est indépendante.
- **Aucun secret dans le navigateur** : seuls des cookies `HttpOnly` sont posés.
- **MFA obligatoire** : `acr` strict, aucun repli, échec fermé (403).
- **Audit append-only** : trigger PostgreSQL + chaîne HMAC.
- **Bootstrap par CLI uniquement**, jamais par route HTTP.

## Arborescence

```
bff/
├── app/
│   ├── main.py, config.py, logging.py, errors.py, security.py, container.py, cli.py, audit.py
│   ├── api/        health.py, me.py
│   ├── auth/       oidc.py, session.py, state.py, tokens.py, routes.py
│   ├── db/         base.py, models.py, session.py
│   └── repositories.py
├── migrations/     0001_initial.py, 0002_audit_log.py
├── tests/
├── alembic.ini
├── requirements.txt / requirements-dev.txt / requirements.lock
└── docs/           PROVENANCE.md, P9_RECETTE_KEYCLOAK.md
```

## Installation

```powershell
cd C:\Users\DANIEL.GROBRI\Downloads\BatiAdmin\bff
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --require-hashes --no-index --find-links .wheels -r requirements.lock
```

## Base de données

```powershell
$env:DATABASE_URL = "postgresql+asyncpg://user:pass@127.0.0.1:5432/batiswift_admin"
.\.venv\Scripts\python.exe -m alembic upgrade head
```

Migration `0001` : `admin_user`, `admin_role`, `admin_user_role`,
`admin_session`, `oidc_login_attempt`.
Migration `0002` : `admin_audit_log`, trigger d'immutabilité.
**Aucun downgrade destructif en production** : migration corrective ou
restauration contrôlée.

## Configuration

Voir `.env.example`. En production, l'application refuse de démarrer si l'un des
quatre secrets (`SESSION_SECRET`, `CSRF_KEY`, `TOKEN_ENC_KEY`, `AUDIT_HMAC_KEY`),
`DATABASE_URL`, la configuration OIDC, `OIDC_EXPECTED_ACR` ou `COOKIE_SECURE`
manque, ou si `DEBUG=true`.

## Lancer

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8001
```

`/healthz` reste sans dépendance. `/api/me` exige une session.

## Créer le premier administrateur

```powershell
.\.venv\Scripts\python.exe -m app.cli create-admin `
  --sub <uuid-keycloak> --email admin@example.fr --role admin
```

En production : `BOOTSTRAP_ALLOW_PROD=true` **et** `--confirm-production`.
Refus si le `sub` existe déjà.

## Tests

```powershell
$env:TEST_DATABASE_URL = "postgresql+asyncpg://postgres@127.0.0.1:5433/batiswift_admin_test"
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m ruff check app tests
```

Les tests PostgreSQL utilisent un schema temporaire unique (`batiswift_admin_test_<uuid>`)
dans la base indiquée par `TEST_DATABASE_URL`. Ils créent et suppriment uniquement ce
schéma, sans réinitialiser `public`. Le rôle PostgreSQL doit pouvoir créer un schéma
et en être propriétaire pour permettre son nettoyage sûr.

Sans `TEST_DATABASE_URL`, les tests PostgreSQL sont **ignorés explicitement**
(jamais verts par défaut) ; ils doivent être comptés comme non exécutés.

## Sécurité

- Cookies `__Host-` en production, `HttpOnly`, `Secure`, `SameSite=Lax`.
- Jetons de session opaques : seul le SHA-256 est stocké.
- Rotation 30 min avec fenêtre de grâce 60 s (requêtes concurrentes).
- `state`/`nonce` à usage unique en base, `code_verifier` chiffré AES-GCM.
- Audit : trigger `UPDATE`/`DELETE`/`TRUNCATE` + chaîne HMAC.
  Limite : le propriétaire PostgreSQL peut désactiver le trigger ; la chaîne HMAC
  et l'ancre externe rendent la fraude détectable, pas impossible.
- P9 (Keycloak réel) **non exécuté** : voir `docs/P9_RECETTE_KEYCLOAK.md`.
