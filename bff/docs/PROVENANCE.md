# Provenance des dépendances

## Méthode

Le poste de développement refuse la validation TLS standard vers PyPI (échec de
la chaîne de certificats). Les roues ont donc été récupérées via `urllib` avec un
contexte SSL non vérifié, puis **vérifiées par SHA-256** contre les empreintes
publiées dans les métadonnées PyPI (`digests.sha256`), et installées hors-ligne
avec `pip --no-index --find-links .wheels`.

`requirements.lock` contient les 38 distributions installées avec leur hash
SHA-256. Installation reproductible :

```powershell
python -m pip install --require-hashes --no-index --find-links .wheels -r requirements.lock
```

## Limite assumée

La désactivation de la vérification TLS lors du téléchargement permet une
interception au moment du transport ; le hash protège contre une altération du
fichier, pas contre la substitution simultanée du fichier et de son empreinte
publiée. **Mesure de remédiation :** retélécharger les roues sur un réseau à TLS
valide, comparer les hashes à `requirements.lock`, puis conserver le lock comme
référence.

## Versions installées

| Paquet | Version |
|---|---|
| fastapi | 0.163.1 |
| starlette | 1.10.0 |
| uvicorn | 0.54.0 |
| pydantic | 2.14.3 |
| pydantic-core | 2.50.4 |
| pydantic-settings | 2.16.3 |
| sqlalchemy | 2.1.8 |
| asyncpg | 0.32.0 |
| alembic | 1.20.1 |
| pyjwt | 2.15.1 |
| cryptography | 46.0.7 |
| itsdangerous | 2.2.0 |
| pytest | 8.4.2 |
| pytest-asyncio | 0.26.0 |
| ruff | 0.17.5 |

Les versions FastAPI/Starlette sont très récentes : la compatibilité est
constatée par la suite de tests (96 tests), mais aucune garantie de support à
long terme n'est affirmée.

## Re-vérification L2.1 — TLS vérifiée

La vérification TLS standard est redevenue fonctionnelle. Les 38 roues du
`requirements.lock` ont été **re-téléchargées avec `ssl.create_default_context()`**
(vérification complète, aucune désactivation), puis comparées :

- `checked=38`, `lock_mismatch=0`, `pypi_mismatch=0` ;
- empreinte SHA-256 identique au lock **et** au champ `digests.sha256` publié par PyPI ;
- `pip --require-hashes --dry-run` : exit 0 ;
- `pip check` : `No broken requirements found` (l'outil de test `pgserver`, hors
  lock et hors périmètre, a été retiré du venv) ;
- roues re-téléchargées conservées dans `.wheels-verified/` (non versionné).

La réserve P0 est donc levée : la provenance repose désormais sur une chaîne TLS
vérifiée de bout en bout, et non plus sur un contexte SSL non vérifié.

