# PLAN D'EXÉCUTION DÉFINITIF — REFONTE BÂTISWIFT

> **Document opérationnel pour Antigravity**
> **Version : 1.0** | **Date : 2026-11-11**
> **Statut : PRÊT POUR VALIDATION CHATGPT**

---

## 1. CONTEXTE ET OBJECTIFS

### Finalité
Transformer BâtiSwift en une plateforme moderne, scalable, maintenable et premium, tout en préservant 100% des fonctionnalités existantes et en minimisant les risques (downtime, perte de données, régressions).

### Périmètre
| Composant | Inclus | Exclu | Raison |
|-----------|--------|-------|--------|
| Frontend (BatiSwift) | ✅ Oui | ❌ Non | Refonte complète (Svelte) |
| Backend (Agent BTP) | ✅ Oui | ❌ Non | Modernisation (Flask + tests) |
| Administration (BatiAdmin) | ✅ Oui | ❌ Non | Intégration dans le frontend ou repo séparé |
| Base de données | ⚠️ Partiel | ❌ Non | Migration SQLite → PostgreSQL (prod uniquement) |
| Intégrations externes | ✅ Oui | ❌ Non | Stripe, IA (Gemini/Claude), Infobip, Brevo |
| Design System | ✅ Oui | ❌ Non | Centralisation des tokens CSS |
| Tests | ✅ Oui | ❌ Non | Ajout de tests (80%+ couverture) |
| Documentation | ✅ Oui | ❌ Non | API (Swagger), code, processus |

### Contraintes Absolues
1. **Aucune modification du code existant** pendant la refonte (sauf corrections critiques de sécurité)
2. **Aucun downtime en production** : Migration progressive avec bascule sans interruption
3. **Aucune perte de données** : Sauvegardes avant chaque phase + rollback possible
4. **Aucune perte de fonctionnalités** : Toutes les 99 fonctionnalités identifiées doivent être présentes
5. **Pas de commit/push/deploy** sans validation préalable de ChatGPT
6. **Respect des dépendances externes** : Stripe, IA, Infobip, Brevo doivent rester fonctionnelles

---

## 2. DÉCISIONS TECHNIQUES ARBITRÉES

| Sujet | Position Mistral | Décision Finale | Justification |
|-------|------------------|----------------|---------------|
| Framework Frontend | Svelte + Vite + TS | **Svelte + Vite + TS** | Plus léger, pas de runtime, réactivité native |
| State Management | Svelte Stores | **Svelte Stores** | Intégré nativement, plus simple |
| CSS | CSS Modules + Design System | **CSS Modules + Design System** | Meilleure maintenabilité |
| Backend Framework | Flask | **Flask (amélioré)** | Déjà utilisé, stable, écosystème mature |
| ORM | SQLAlchemy | **SQLAlchemy + Alembic** | Déjà utilisé, migrations existantes |
| Base de données (Prod) | PostgreSQL | **PostgreSQL** | Scalabilité, robustesse |
| API Versioning | /api/v1/* + /api/v2/* | **Versioning API** | Permet coexistence ancienne/nouvelle API |
| Authentification | JWT | **JWT** | Déjà implémenté, sécurisé |
| Tests Frontend | Vitest + Testing Library | **Vitest + Testing Library** | Intégration native avec Vite |
| Tests Backend | pytest + factory_boy | **pytest + factory_boy** | Plus moderne, meilleure syntaxe |
| Tests E2E | Cypress | **Playwright** | Plus performant, support multi-navigateurs |
| CI/CD | GitHub Actions | **GitHub Actions** | Déjà utilisé (Render) |
| Containerisation | Docker | **Docker** | Reproductibilité des environnements |
| Monitoring | Prometheus + Grafana + Sentry | **Prometheus + Grafana + Sentry** | Open source, complet |
| Stratégie de déploiement | Blue-Green | **Canary Deployment** | Moins risqué, rollback progressif |

---

## 3. ARCHITECTURE CIBLE VALIDÉE

### Stack Technique Finale
| Couche | Technologie | Version | Rôle |
|--------|-------------|---------|------|
| Frontend | Svelte | 5.x | Framework principal |
| Frontend | Vite | 5.x | Bundler |
| Frontend | TypeScript | 5.x | Typage statique |
| Frontend | Playwright | 1.x | Tests E2E |
| Frontend | Vitest | 1.x | Tests unitaires |
| Backend | Python | 3.11+ | Langage |
| Backend | Flask | 3.x | Framework web |
| Backend | SQLAlchemy | 2.x | ORM |
| Backend | Alembic | 1.x | Migrations |
| Backend | Pydantic | 2.x | Validation |
| Backend | pytest | 8.x | Tests |
| Base de données | PostgreSQL | 15+ | Production |
| Base de données | SQLite | 3.x | Développement |

### Organisation des Répertoires

**Backend (`agent-btp/`)**
```
agent-btp/
├── app/
│   ├── __init__.py
│   ├── config.py
│   ├── extensions.py
│   ├── api/
│   │   ├── v1/ (existante)
│   │   └── v2/ (nouvelle)
│   │       ├── auth.py
│   │       ├── artisan.py
│   │       ├── leads.py
│   │       ├── payments.py
│   │       ├── ai.py
│   │       └── admin.py
│   ├── models/
│   ├── services/
│   │   ├── stripe.py
│   │   ├── gemini.py
│   │   ├── claude.py
│   │   ├── infobip.py
│   │   └── email.py
│   ├── schemas/
│   ├── utils/
│   └── tests/
│       ├── unit/
│       └── integration/
├── migrations/
├── scripts/
└── docs/
```

**Frontend (`batiswift/`)**
```
batiswift/
├── src/
│   ├── components/
│   │   ├── common/ (Button, Card, Modal, Badge, Icon, Loader, Toast)
│   │   ├── layout/ (Header, Footer, Sidebar, Container)
│   │   └── forms/ (Input, Select, Textarea, Checkbox, Radio, Form)
│   ├── pages/
│   │   ├── public/ (index, vitrine, tarifs, aide, cgu, mentions)
│   │   ├── auth/ (connexion, inscription, forgot, reset)
│   │   ├── artisan/ (dashboard, leads, achats, profil, carte, parametres)
│   │   ├── client/ (dashboard, demandes)
│   │   ├── ai/ (index, qualification, chantier, achats, travaux-sup, coordination)
│   │   └── admin/ (dashboard, artisans, clients, leads, stripe)
│   ├── stores/ (auth, user, leads, ui)
│   ├── services/ (api, auth, leads, payments, ai, admin)
│   ├── styles/ (global.css, reset.css, variables.css)
│   ├── utils/ (helpers, validators, formatters)
│   └── types/ (models, api)
├── tests/
│   ├── unit/
│   ├── integration/
│   └── e2e/
└── docs/
```

---

## 4. PHASES DE DÉVELOPPEMENT

### Phase 0 : Préparation (2 semaines)
**Objectif** : Préparer l'environnement, documenter l'existant, résoudre les points bloquants

**Tâches**
- [ ] Valider ce plan avec ChatGPT
- [ ] **Investiguer parcours client complet** (client.html vs client-dashboard.html)
- [ ] **Investiguer authentification admin** (mécanisme, permissions)
- [ ] **Auditer la sécurité** (SQL injection, XSS, JWT)
- [ ] Documenter l'API existante (Swagger/OpenAPI)
- [ ] Documenter la base de données (schéma, relations)
- [ ] Documenter les services externes (clés, configurations)
- [ ] Sauvegarder la base de données (dump complet)
- [ ] Sauvegarder tous les fichiers (git archive)
- [ ] Configurer l'environnement de développement (Docker, Vite, Flask)
- [ ] Mettre en place le CI/CD (GitHub Actions)
- [ ] Configurer le monitoring (Prometheus, Grafana, Sentry)

**Livrables**
- Rapport d'investigation (parcours client, auth admin, sécurité)
- Documentation API (Swagger/OpenAPI)
- Documentation base de données
- Documentation services externes
- Sauvegardes complètes (BD + code)
- Environnement de développement opérationnel
- Pipeline CI/CD configuré
- Monitoring opérationnel

**Critères d'acceptation**
- Tous les points bloquants de l'audit sont résolus
- L'API existante est 100% documentée
- La base de données est sauvegardée et restaurable
- L'environnement de développement est opérationnel
- Le CI/CD est configuré et testé
- Le monitoring est opérationnel

---

### Phase 1 : Backend (3 semaines)
**Objectif** : Moderniser le backend (Flask + SQLAlchemy + Alembic + Pydantic)

**Tâches**
- [ ] Créer la nouvelle structure de fichiers (app/, migrations/, scripts/)
- [ ] Configurer Flask avec les extensions (CORS, Limiter, SQLAlchemy)
- [ ] Migrer les modèles de données vers SQLAlchemy + Alembic
- [ ] Ajouter Pydantic pour la validation des requêtes
- [ ] Versionner l'API (/api/v1/* pour l'existante)
- [ ] Migrer les routes API existantes vers /api/v1/*
- [ ] Documenter l'API avec Swagger/OpenAPI
- [ ] Ajouter des tests unitaires (pytest + factory_boy)
- [ ] Ajouter des tests d'intégration
- [ ] Configurer le logging (structuré, niveaux)
- [ ] Optimiser les requêtes SQL (index, queries)
- [ ] Déployer le backend modernisé en staging
- [ ] Tester complètement le backend en staging

**Livrables**
- Backend modernisé (Flask + SQLAlchemy + Alembic + Pydantic)
- API versionnée (/api/v1/*)
- Documentation API (Swagger/OpenAPI)
- Tests unitaires (80%+ couverture)
- Tests d'intégration
- Backend déployé en staging
- Rapport de tests

**Critères d'acceptation**
- 100% des fonctionnalités existantes sont préservées
- L'API est versionnée (/api/v1/* fonctionne, /api/v2/* est prêt)
- La couverture des tests est ≥ 80%
- Le backend est déployé en staging et accessible
- Aucune régression détectée dans les tests

**Rollback Plan** : Restaurer la sauvegarde du backend (Phase 0) + redéployer l'ancienne version en staging

---

### Phase 2 : Design System (1 semaine)
**Objectif** : Créer un Design System cohérent et les composants réutilisables

**Tâches**
- [ ] Définir les tokens CSS (couleurs, typographie, spacing, radius)
- [ ] Créer les fichiers de styles globaux (reset.css, global.css, variables.css)
- [ ] **Terminer la migration palette** (Or/Beige → Violet/Gris)
- [ ] Créer les composants communs (Button, Card, Modal, Badge, Icon, Loader, Toast)
- [ ] Créer les composants de layout (Header, Footer, Sidebar, Container)
- [ ] Créer les composants de formulaire (Input, Select, Textarea, Checkbox, Radio, Form)
- [ ] Implémenter le thème sombre (variables CSS + store Svelte)
- [ ] Tester les composants (unitaires + visuels)
- [ ] Documenter le Design System

**Livrables**
- Design System complet (tokens CSS, composants, documentation)
- Bibliothèque de composants (Button, Card, Modal, etc.)
- Thème sombre implémenté
- Migration palette terminée (Violet/Gris uniquement)
- Documentation du Design System

**Critères d'acceptation**
- Tous les composants sont réutilisables et documentés
- Le thème sombre fonctionne sur tous les composants
- La palette Violet/Gris est utilisée partout
- Les tests unitaires des composants passent

---

### Phase 3 : Frontend - Espace Public (1 semaine)
**Objectif** : Migrer les pages publiques vers Svelte

**Fichiers concernés**
- Ancien: `/BatiSwift/index.html`, `vitrine.html`, `tarifs.html`, `aide.html`, `cgu.html`, `mentions-legales.html`
- Nouveau: `/batiswift/src/pages/public/index.svelte`, `vitrine.svelte`, `tarifs.svelte`, `aide.svelte`, `cgu.svelte`, `mentions-legales.svelte`

**Tâches**
- [ ] Créer les pages publiques (6 pages)
- [ ] Migrer les fonctionnalités existantes (liens, formulaires de contact)
- [ ] Appliquer le Design System (composants, styles)
- [ ] Implémenter le thème sombre
- [ ] Optimiser le responsive (mobile, tablette, desktop)
- [ ] Tester les pages (unitaires, visuels, responsive)
- [ ] Déployer en staging

**Livrables**
- Pages publiques migrées (6 pages)
- Fonctionnalités existantes préservées
- Design System appliqué
- Thème sombre implémenté
- Responsive optimisé
- Tests unitaires
- Déploiement en staging

**Critères d'acceptation**
- Toutes les pages publiques sont accessibles et fonctionnelles
- Aucune fonctionnalité n'est perdue
- Le design est cohérent
- Le thème sombre fonctionne
- Le responsive est validé (Lighthouse > 90)
- Les tests unitaires passent

**Rollback Plan** : Restaurer l'ancienne version des pages publiques + redéployer en staging

---

### Phase 4 : Frontend - Authentification (1 semaine)
**Objectif** : Migrer les pages d'authentification vers Svelte

**Fichiers concernés**
- Ancien: `/BatiSwift/connexion.html`, `inscription.html`, `forgot-password.html`, `reset-password.html`, `session.js`
- Nouveau: `/batiswift/src/pages/auth/connexion.svelte`, `inscription.svelte`, `forgot-password.svelte`, `reset-password.svelte`, `/batiswift/src/stores/auth.ts`, `/batiswift/src/services/auth.ts`

**Tâches**
- [ ] Créer les pages d'authentification (4 pages)
- [ ] Migrer les fonctionnalités JWT (login, register, logout, token refresh)
- [ ] Ajouter la validation en temps réel des formulaires
- [ ] Appliquer le Design System (composants, styles)
- [ ] Implémenter le thème sombre
- [ ] Tester la sécurité (JWT, CORS, CSRF)
- [ ] Tester les pages (unitaires, intégration, E2E)
- [ ] Déployer en staging

**Livrables**
- Pages d'authentification migrées (4 pages)
- Fonctionnalités JWT préservées
- Validation en temps réel
- Design System appliqué
- Thème sombre implémenté
- Tests de sécurité
- Tests E2E (parcours de connexion/inscription)
- Déploiement en staging

**Critères d'acceptation**
- 100% des fonctionnalités d'authentification sont préservées
- Les tokens JWT sont correctement gérés
- La validation des formulaires fonctionne
- La sécurité est validée (pas de failles JWT/CORS/CSRF)
- Les tests E2E passent

**Rollback Plan** : Restaurer l'ancienne version des pages d'authentification + redéployer en staging

---

### Phase 5 : Frontend - Espace Artisan (3 semaines)
**Objectif** : Migrer l'espace artisan vers Svelte (module le plus critique)

**Fichiers concernés**
- Ancien: `/BatiSwift/dashboard.html`, `artisan.html` (À FUSIONNER), `marketplace.html`, `leads.html`, `achats.html`, `profil.html`, `carte.html`, `parametres.html`, `main.js`, `api.js`
- Nouveau: `/batiswift/src/pages/artisan/dashboard.svelte`, `leads/index.svelte`, `leads/detail.svelte`, `achats.svelte`, `profil.svelte`, `carte.svelte`, `parametres.svelte`, `/batiswift/src/stores/leads.ts`, `/batiswift/src/stores/user.ts`, `/batiswift/src/services/leads.ts`, `/batiswift/src/services/payments.ts`

**Tâches**
- [ ] **Fusionner les pages redondantes** (dashboard.html + artisan.html)
- [ ] Créer les pages artisan (7 pages)
- [ ] Migrer les fonctionnalités existantes (leads, filtres, achat, historique)
- [ ] Intégrer Stripe.js v3 pour les paiements
- [ ] Appliquer le Design System (composants, styles)
- [ ] Implémenter le thème sombre
- [ ] Optimiser le responsive
- [ ] Tester les fonctionnalités (unitaires, intégration, E2E)
- [ ] Déployer en staging

**Livrables**
- Espace artisan migré (7 pages)
- Fonctionnalités existantes préservées (100%)
- Intégration Stripe.js v3 fonctionnelle
- Design System appliqué
- Thème sombre implémenté
- Responsive optimisé
- Tests complets (unitaires, intégration, E2E)
- Déploiement en staging

**Critères d'acceptation**
- 100% des fonctionnalités artisan sont préservées
- L'achat de leads fonctionne (Stripe + webhooks)
- Les filtres (distance, urgence, type) fonctionnent
- Le design est cohérent
- Le thème sombre fonctionne
- Le responsive est validé
- Les tests E2E passent (parcours complet artisan)

**Rollback Plan** : Restaurer l'ancienne version de l'espace artisan + redéployer en staging

---

### Phase 6 : Frontend - Espace Client (1 semaine)
**Objectif** : Migrer l'espace client vers Svelte

**Fichiers concernés**
- Ancien: `/BatiSwift/client.html` (À INVESTIGUER), `client-dashboard.html` (À INVESTIGUER), `carte-client.html` (À INVESTIGUER)
- Nouveau: `/batiswift/src/pages/client/dashboard.svelte`, `demandes/new.svelte`, `demandes/list.svelte`, `demandes/detail.svelte`, `/batiswift/src/services/client.ts`, `/batiswift/src/stores/client.ts`

**Tâches**
- [ ] **Résoudre la duplication** (client.html vs client-dashboard.html)
- [ ] **Identifier la route API pour créer une demande**
- [ ] Créer les pages client (4 pages)
- [ ] Migrer les fonctionnalités existantes (création de demande, historique)
- [ ] Créer un formulaire multi-étapes pour la nouvelle demande
- [ ] Appliquer le Design System
- [ ] Implémenter le thème sombre
- [ ] Tester les pages (unitaires, intégration, E2E)
- [ ] Déployer en staging

**Livrables**
- Espace client migré (4 pages)
- Fonctionnalités existantes préservées
- Formulaire multi-étapes
- Design System appliqué
- Thème sombre implémenté
- Tests E2E (parcours complet client)
- Déploiement en staging

**Critères d'acceptation**
- 100% des fonctionnalités client sont préservées
- La création de demande fonctionne (formulaire multi-étapes)
- Le design est cohérent
- Les tests E2E passent

**Rollback Plan** : Restaurer l'ancienne version de l'espace client + redéployer en staging

---

### Phase 7 : Frontend - BâtiSwift AI (3 semaines)
**Objectif** : Migrer l'espace BâtiSwift AI vers Svelte

**Fichiers concernés**
- Ancien: `/BatiSwift/app-ai/index.html`, `qualification.html`, `chantier.html`, `achats.html`, `travaux-sup.html`, `coordination.html`, `/agent-btp/ai_routes.py`, `ai_module_routes.py`, `ai_services.py`
- Nouveau: `/batiswift/src/pages/ai/index.svelte`, `qualification.svelte`, `chantier.svelte`, `achats.svelte`, `travaux-sup.svelte`, `coordination.svelte`, `/batiswift/src/stores/ai.ts`, `/batiswift/src/services/ai.ts`, `/agent-btp/app/api/v2/ai.py`

**Tâches**
- [ ] Créer les pages AI (6 pages)
- [ ] Migrer les fonctionnalités existantes (abonnement, vérification, quotas)
- [ ] Intégrer Stripe pour les abonnements AI
- [ ] Intégrer Google Gemini + Anthropic Claude
- [ ] Gérer les quotas (40/heure par défaut)
- [ ] Appliquer le Design System
- [ ] Implémenter le thème sombre
- [ ] Tester les modules (unitaires, intégration, E2E)
- [ ] Déployer en staging

**Livrables**
- Espace BâtiSwift AI migré (6 pages)
- 5 modules IA fonctionnels
- Intégration Stripe pour les abonnements
- Intégration IA (Google Gemini + Anthropic Claude)
- Gestion des quotas fonctionnelle
- Design System appliqué
- Thème sombre implémenté
- Tests complets
- Déploiement en staging

**Critères d'acceptation**
- 100% des fonctionnalités IA sont préservées
- Les abonnements fonctionnent (Stripe)
- L'intégration IA fonctionne (Gemini + Claude)
- Les quotas sont respectés (40/heure)
- Les tests E2E passent (parcours complet IA)

**Rollback Plan** : Restaurer l'ancienne version de BâtiSwift AI + redéployer en staging

---

### Phase 8 : Frontend - Administration (1 semaine)
**Objectif** : Migrer l'espace administration vers Svelte

**Fichiers concernés**
- Ancien: `/BatiAdmin/Index.html.html`, `stripeadmin.html` (À INVESTIGUER)
- Nouveau: `/batiswift-admin/src/pages/dashboard.svelte`, `artisans.svelte`, `clients.svelte`, `leads.svelte`, `stripe.svelte`, `/batiswift-admin/src/services/admin.ts`

**Tâches**
- [ ] **Résoudre l'authentification admin** (mécanisme, permissions)
- [ ] Créer les pages admin (5 pages)
- [ ] Migrer les fonctionnalités existantes (statistiques, gestion)
- [ ] Appliquer le Design System
- [ ] Implémenter le thème sombre
- [ ] Ajouter des exports (CSV, Excel)
- [ ] Tester les pages (unitaires, intégration, E2E)
- [ ] Déployer en staging

**Livrables**
- Espace admin migré (5 pages)
- Fonctionnalités existantes préservées
- Authentification admin fonctionnelle
- Design System appliqué
- Thème sombre implémenté
- Exports (CSV, Excel) fonctionnels
- Tests E2E (parcours complet admin)
- Déploiement en staging

**Critères d'acceptation**
- 100% des fonctionnalités admin sont préservées
- L'authentification admin fonctionne
- Les statistiques sont affichées correctement
- Les exports (CSV, Excel) fonctionnent
- Les tests E2E passent

**Rollback Plan** : Restaurer l'ancienne version de l'admin + redéployer en staging

---

### Phase 9 : Tests Complets (2 semaines)
**Objectif** : Tester complètement la nouvelle application

**Tâches**
- [ ] Tests unitaires backend (pytest, 80%+ couverture)
- [ ] Tests unitaires frontend (Vitest, 80%+ couverture)
- [ ] Tests d'intégration (frontend ↔ backend)
- [ ] Tests E2E (Playwright, tous les parcours)
- [ ] Tests de performance (Lighthouse, WebPageTest)
- [ ] Tests de sécurité (OWASP ZAP, Snyk)
- [ ] Tests d'accessibilité (axe, Lighthouse)
- [ ] Tests de compatibilité (BrowserStack)
- [ ] Optimiser les performances (bundling, minification, lazy loading)
- [ ] Corriger les bugs identifiés

**Livrables**
- Tests unitaires (80%+ couverture, backend + frontend)
- Tests d'intégration (toutes les API)
- Tests E2E (tous les parcours utilisateurs)
- Tests de performance (Lighthouse > 90)
- Tests de sécurité (0 vulnérabilité critique)
- Tests d'accessibilité (WCAG 2.1 AA)
- Tests de compatibilité (tous les navigateurs cibles)
- Rapport de tests complet
- Application optimisée

**Critères d'acceptation**
- Couverture des tests ≥ 80% (backend + frontend)
- Tous les tests E2E passent
- Score Lighthouse > 90 (performance, accessibilité, SEO, best practices)
- Aucune vulnérabilité critique détectée
- Aucun bug bloquant identifié
- Application optimisée (temps de chargement < 2s mobile, < 1s desktop)

---

### Phase 10 : Déploiement (1 semaine)
**Objectif** : Déployer la nouvelle application en production sans downtime

**Tâches**
- [ ] Préparer le déploiement (Canary Deployment)
- [ ] Configurer le monitoring en production (Prometheus, Grafana, Sentry)
- [ ] Configurer les alertes (erreurs, performance, downtime)
- [ ] Préparer le rollback plan (scripts, procédures)
- [ ] Déployer sur 10% des utilisateurs (Canary)
- [ ] Monitorer les métriques (24-48h)
- [ ] Corriger les bugs identifiés en canary
- [ ] Déployer sur 50% des utilisateurs
- [ ] Monitorer les métriques (24-48h)
- [ ] Déployer sur 100% des utilisateurs
- [ ] Communiquer le changement (annonce aux utilisateurs)
- [ ] Faire un post-mortem (retour d'expérience)

**Livrables**
- Application déployée en production (100% des utilisateurs)
- Monitoring opérationnel (Prometheus, Grafana, Sentry)
- Alertes configurées
- Rollback plan testé
- Annonce aux utilisateurs
- Post-mortem

**Critères d'acceptation**
- Aucun downtime pendant le déploiement
- Aucun bug critique détecté en production
- Les métriques sont dans les clous (performance, erreurs, etc.)
- Les utilisateurs sont informés du changement
- Le rollback plan est fonctionnel et testé

**Rollback Plan (Production)**
- Identifier la cause (logs, monitoring, alertes)
- Appliquer le rollback (Canary 10% → 50% → 100%)
- Restaurer la sauvegarde de la base de données si nécessaire
- Corriger le problème en staging
- Redéployer après correction

---

### Phase 11 : Support Post-Déploiement (2 semaines)
**Objectif** : Assurer un support réactif après le déploiement

**Tâches**
- [ ] Surveiller les métriques (performance, erreurs, utilisateur)
- [ ] Collecter les feedbacks utilisateurs (formulaire, support)
- [ ] Corriger les bugs mineurs (non bloquants)
- [ ] Améliorer les performances (si nécessaire)
- [ ] Faire un bilan final (retour d'expérience)

**Livrables**
- Application stable en production
- Bugs mineurs corrigés
- Feedback utilisateurs collecté
- Bilan final

---

## 5. MATRICE DES FICHIERS PAR PHASE

### Phase 0 : Préparation
- Sauvegarde de `/agent-btp/`, `/BatiSwift/`, `/BatiAdmin/`
- Documentation API, BD, services externes

### Phase 1 : Backend
**À créer** : `agent-btp/app/`, `migrations/`, `schemas/`, `services/`, `tests/`
**À modifier** : `agent-btp/agent.py` (versioning), `database.py` (SQLAlchemy)
**À supprimer** : Aucune suppression avant validation

### Phase 2 : Design System
**À créer** : `batiswift/src/components/`, `styles/`, `utils/`
**À modifier** : `BatiSwift/css/style.css` (extraire tokens CSS)
**À supprimer** : `BatiSwift/css/artisan.css` (après validation)

### Phase 3 : Espace Public
**À créer** : `batiswift/src/pages/public/*.svelte`
**À modifier** : `/BatiSwift/index.html`, `vitrine.html`, etc. (migration)
**À supprimer** : Pages HTML anciennes (après déploiement)

### Phase 4 : Authentification
**À créer** : `batiswift/src/pages/auth/*.svelte`, `stores/auth.ts`, `services/auth.ts`
**À modifier** : `/BatiSwift/connexion.html`, `inscription.html`, `session.js`
**À supprimer** : Pages HTML anciennes (après déploiement)

### Phase 5 : Espace Artisan
**À créer** : `batiswift/src/pages/artisan/*.svelte`, `stores/leads.ts`, `services/leads.ts`
**À modifier** : `/BatiSwift/dashboard.html` (fusion avec artisan.html), `marketplace.html`, etc.
**À supprimer** : `dashboard.html`, `artisan.html`, `marketplace.html` (après déploiement)
**⚠️ Action critique** : Fusionner `dashboard.html` et `artisan.html` en une seule page

### Phase 6 : Espace Client
**À créer** : `batiswift/src/pages/client/*.svelte`, `services/client.ts`
**À investiguer** : Résoudre la duplication `client.html` vs `client-dashboard.html`
**À supprimer** : Pages HTML anciennes (après déploiement)

### Phase 7 : BâtiSwift AI
**À créer** : `batiswift/src/pages/ai/*.svelte`, `stores/ai.ts`, `services/ai.ts`
**À modifier** : `/BatiSwift/app-ai/*.html`, `/agent-btp/ai_*.py`
**À supprimer** : Pages HTML anciennes (après déploiement)

### Phase 8 : Administration
**À créer** : `batiswift-admin/src/pages/*.svelte` (repo séparé)
**À investiguer** : Résoudre l'authentification admin
**À supprimer** : `/BatiAdmin/*.html` (après déploiement)

---

## 6. FONCTIONNALITÉS À PRÉSERVER

### Authentification (14 fonctionnalités)
| ID | Fonctionnalité | Statut | Priorité |
|----|---------------|--------|----------|
| AUTH-01 | Inscription (Artisan) | ✅ À préserver | 🔴 Critique |
| AUTH-02 | Inscription (Client) | ✅ À préserver | 🔴 Critique |
| AUTH-03 | Connexion (JWT) | ✅ À préserver | 🔴 Critique |
| AUTH-04 | Déconnexion | ✅ À préserver | 🔴 Critique |
| AUTH-05 | Confirmation email | ✅ À préserver | 🔴 Critique |
| AUTH-06 | Renvoyer confirmation | ✅ À préserver | 🔴 Critique |
| AUTH-07 | Mot de passe oublié | ✅ À préserver | 🔴 Critique |
| AUTH-08 | Réinitialisation mot de passe | ✅ À préserver | 🔴 Critique |
| AUTH-09 | Gestion des rôles | ✅ À préserver | 🔴 Critique |
| AUTH-10 | Bascule de contexte | ✅ À préserver | 🔴 Critique |
| AUTH-11 | Vérification du rôle | ✅ À préserver | 🔴 Critique |
| AUTH-12 | Rafraîchissement token JWT | ✅ À préserver | 🔴 Critique |
| AUTH-13 | Gestion des sessions | ✅ À préserver | 🔴 Critique |
| AUTH-14 | Validation formulaires | 🟡 À améliorer | 🟡 Moyen |

### Gestion des Leads (17 fonctionnalités)
| ID | Fonctionnalité | Statut | Priorité |
|----|---------------|--------|----------|
| LEAD-01 | Liste des leads | ✅ À préserver | 🔴 Critique |
| LEAD-02 | Filtre par distance | ✅ À préserver | 🔴 Critique |
| LEAD-03 | Filtre par urgence | ✅ À préserver | 🔴 Critique |
| LEAD-04 | Filtre par type | ✅ À préserver | 🔴 Critique |
| LEAD-05 | Affichage leads (cartes) | ✅ À préserver | 🔴 Critique |
| LEAD-06 | Sélection lead | ✅ À préserver | 🔴 Critique |
| LEAD-07 | Modale d'achat | ✅ À préserver | 🔴 Critique |
| LEAD-08 | Intégration Stripe | ✅ À préserver | 🔴 Critique |
| LEAD-09 | Confirmation paiement | ✅ À préserver | 🔴 Critique |
| LEAD-10 | Attribution lead (webhook) | ✅ À préserver | 🔴 Critique |
| LEAD-11 | Historique achats | ✅ À préserver | 🔴 Critique |
| LEAD-12 | Ajout de tag | ✅ À préserver | 🔴 Critique |
| LEAD-13 | Feedback lead | ✅ À préserver | 🔴 Critique |
| LEAD-14 | Relance lead | ✅ À préserver | 🔴 Critique |
| LEAD-15 | Statistiques leads | ✅ À préserver | 🔴 Critique |
| LEAD-16 | Rayon de recherche | ✅ À préserver | 🔴 Critique |
| LEAD-17 | Gestion crédits artisan | ✅ À préserver | 🔴 Critique |

### Paiements (9 fonctionnalités)
| ID | Fonctionnalité | Statut | Priorité |
|----|---------------|--------|----------|
| PAY-01 | Création PaymentIntent | ✅ À préserver | 🔴 Critique |
| PAY-02 | Paiement par carte | ✅ À préserver | 🔴 Critique |
| PAY-03 | Confirmation Stripe | ✅ À préserver | 🔴 Critique |
| PAY-04 | Webhook succès | ✅ À préserver | 🔴 Critique |
| PAY-05 | Webhook échec | ✅ À préserver | 🔴 Critique |
| PAY-06 | Stripe Connect | ✅ À préserver | 🔴 Critique |
| PAY-07 | Statut Stripe Connect | ✅ À préserver | 🔴 Critique |
| PAY-08 | Rafraîchir connexion | ✅ À préserver | 🔴 Critique |
| PAY-09 | Gestion crédits | ✅ À préserver | 🔴 Critique |

### BâtiSwift AI (28 fonctionnalités)
| ID | Module/Fonctionnalité | Statut | Priorité |
|----|------------------------|--------|----------|
| AI-01 | Module Qualification | ✅ À préserver | 🔴 Critique |
| AI-02 | Module Chantier | ✅ À préserver | 🔴 Critique |
| AI-03 | Module Achats | ✅ À préserver | 🔴 Critique |
| AI-04 | Module Travaux Sup | ✅ À préserver | 🔴 Critique |
| AI-05 | Module Coordination | ✅ À préserver | 🔴 Critique |
| AI-06 | Souscription modules | ✅ À préserver | 🔴 Critique |
| AI-07 | Vérification abonnement | ✅ À préserver | 🔴 Critique |
| AI-08 | Gestion quotas | ✅ À préserver | 🔴 Critique |
| AI-09 | Protection routes | ✅ À préserver | 🔴 Critique |
| AI-10 | Intégration Google Gemini | ✅ À préserver | 🔴 Critique |
| AI-11 | Intégration Anthropic Claude | ✅ À préserver | 🔴 Critique |
| AI-12-28 | Fonctionnalités modules | ✅ À préserver | 🔴 Critique |

### Administration (8 fonctionnalités)
| ID | Fonctionnalité | Statut | Priorité |
|----|---------------|--------|----------|
| ADMIN-01 | Dashboard admin | ✅ À préserver | 🔴 Critique |
| ADMIN-02 | Statistiques globales | ✅ À préserver | 🔴 Critique |
| ADMIN-03 | Liste artisans | ✅ À préserver | 🔴 Critique |
| ADMIN-04 | Liste clients | ✅ À préserver | 🔴 Critique |
| ADMIN-05 | Liste leads | ✅ À préserver | 🔴 Critique |
| ADMIN-06 | Capacité système | ✅ À préserver | 🔴 Critique |
| ADMIN-07 | Vue Stripe | ✅ À préserver | 🔴 Critique |
| ADMIN-08 | Authentification admin | 🔍 À investiguer | 🔴 Critique |

---

## 7. TESTS DE VALIDATION

### Types de Tests
| Type | Outil | Couverture Cible | Quand |
|------|-------|------------------|-------|
| Unitaires (Backend) | pytest + factory_boy | ≥ 80% | Après chaque phase backend |
| Unitaires (Frontend) | Vitest + Testing Library | ≥ 80% | Après chaque phase frontend |
| Intégration | pytest + Vitest | 100% des API | Après chaque phase |
| E2E | Playwright | 100% des parcours | Après chaque phase frontend |
| Performance | Lighthouse + WebPageTest | Score > 90 | Phase 9 |
| Sécurité | OWASP ZAP + Snyk | 0 vulnérabilité critique | Phase 9 |
| Accessibilité | axe + Lighthouse | WCAG 2.1 AA | Phase 9 |
| Compatibilité | BrowserStack | Tous navigateurs | Phase 9 |

### Tests par Phase
- **Phase 0** : Investigation, audit sécurité, sauvegardes
- **Phase 1** : Tests unitaires backend (≥80%), intégration API
- **Phase 2** : Tests unitaires composants (≥80%), visuels
- **Phase 3** : Tests E2E espace public, responsive, accessibilité
- **Phase 4** : Tests E2E auth, sécurité JWT
- **Phase 5** : Tests E2E artisan, Stripe, responsive
- **Phase 6** : Tests E2E client, formulaire multi-étapes
- **Phase 7** : Tests E2E AI, Stripe abonnements, IA
- **Phase 8** : Tests E2E admin, auth admin
- **Phase 9** : Tests complets (toutes catégories)
- **Phase 10** : Monitoring production
- **Phase 11** : Feedback utilisateurs

---

## 8. ENVIRONNEMENT TECHNIQUE

### Environnements
| Environnement | URL Frontend | URL Backend | Base de données | Accès |
|---------------|---------------|-------------|------------------|--------|
| Local | `http://localhost:5173` | `http://localhost:5000` | SQLite | Développeurs |
| Staging | `https://staging.batiswift.fr` | `https://staging-api.batiswift.fr` | PostgreSQL | Équipe + ChatGPT |
| Production | `https://www.batiswift.fr` | `https://api.batiswift.fr` | PostgreSQL | Public |

### Outils
| Catégorie | Outil | Usage | Coût |
|-----------|-------|-------|------|
| Versioning | GitHub | Code, CI/CD | Gratuit/Payant |
| CI/CD | GitHub Actions | Pipeline | Gratuit (2000 min/mois) |
| Containerisation | Docker | Environnements | Gratuit |
| Bundler | Vite | Frontend | Gratuit |
| Framework Backend | Flask | API | Gratuit |
| Base de données | PostgreSQL | Prod | Gratuit |
| Base de données | SQLite | Dev | Gratuit |
| Tests Backend | pytest | Unitaires/Intégration | Gratuit |
| Tests Frontend | Vitest | Unitaires | Gratuit |
| Tests E2E | Playwright | E2E | Gratuit |
| Performance | Lighthouse | Audit | Gratuit |
| Sécurité | OWASP ZAP | Scan | Gratuit |
| Sécurité | Snyk | Vulnérabilités | Gratuit (limité) |
| Accessibilité | axe | Tests | Gratuit |
| Compatibilité | BrowserStack | Cross-browser | Payant |
| Monitoring | Prometheus | Métriques | Gratuit |
| Monitoring | Grafana | Visualisation | Gratuit |
| Monitoring | Sentry | Erreurs | Gratuit (limité) |

### Hébergement (Render)
| Environnement | Frontend | Backend | Base de données | Coût |
|---------------|----------|---------|------------------|------|
| Local | Vite | Flask | SQLite | Gratuit |
| Staging | Render | Render | PostgreSQL | ~20-50€/mois |
| Production | Render | Render | PostgreSQL | ~50-100€/mois |

---

## 9. STRATÉGIE DE SAUVEGARDE & ROLLBACK

### Sauvegarde
| Type | Fréquence | Outil | Stockage | Responsable |
|------|-----------|-------|----------|-------------|
| Code (git) | À chaque commit | Git | GitHub | Développeurs |
| Code (archive) | Avant chaque phase | `git archive` | Local + Cloud | Antigravity |
| Base de données (SQLite) | Avant chaque phase | `sqlite3 .dump` | Local + Cloud | Antigravity |
| Base de données (PostgreSQL) | Avant déploiement | `pg_dump` | Local + Cloud | Antigravity |
| Assets | Avant chaque phase | `rsync` | Cloud | Antigravity |

### Rollback Plan
| Scénario | Action | Durée | Responsable |
|----------|--------|-------|-------------|
| Bug critique en staging | Restaurer sauvegarde git | < 1h | Antigravity |
| Bug critique en prod (Canary 10%) | Rollback version ancienne | < 30 min | Antigravity |
| Bug critique en prod (100%) | Rollback complet | < 1h | Antigravity |
| Corruption BD staging | Restaurer depuis sauvegarde | < 30 min | Antigravity |
| Corruption BD prod | Restaurer + rollback code | < 1h | Antigravity |

### Procédures de Rollback
1. **Avant** : Identifier la cause, notifier l'équipe, prévenir les utilisateurs
2. **Pendant** : Arrêter le trafic (si nécessaire), restaurer code/BD/assets, redémarrer
3. **Après** : Vérifier l'application, notifier l'équipe, analyser la cause, corriger, retester

### Points de Restauration
| Phase | Code | BD | Assets | Durée Rollback |
|-------|------|----|--------|-----------------|
| 0 | ✅ | ✅ | ✅ | < 1h |
| 1 | ✅ | ✅ | ✅ | < 1h |
| 2-11 | ✅ | ✅ | ✅ | < 30 min |

---

## 10. CALENDARISATION & RESSOURCES

### Planning
| Phase | Nom | Durée | Équipe | Date Début (Est.) | Date Fin (Est.) |
|-------|-----|-------|--------|---------------------|-------------------|
| 0 | Préparation | 2 sem. | 1-2 pers. | 2026-11-14 | 2026-11-28 |
| 1 | Backend | 3 sem. | 2 pers. | 2026-11-28 | 2026-12-19 |
| 2 | Design System | 1 sem. | 1 pers. | 2026-12-19 | 2026-12-26 |
| 3 | Espace Public | 1 sem. | 1 pers. | 2026-12-26 | 2027-01-02 |
| 4 | Authentification | 1 sem. | 1 pers. | 2027-01-02 | 2027-01-09 |
| 5 | Espace Artisan | 3 sem. | 2 pers. | 2027-01-09 | 2027-01-30 |
| 6 | Espace Client | 1 sem. | 1 pers. | 2027-01-30 | 2027-02-06 |
| 7 | BâtiSwift AI | 3 sem. | 2 pers. | 2027-02-06 | 2027-02-27 |
| 8 | Administration | 1 sem. | 1 pers. | 2027-02-27 | 2027-03-06 |
| 9 | Tests Complets | 2 sem. | 2 pers. | 2027-03-06 | 2027-03-20 |
| 10 | Déploiement | 1 sem. | 2 pers. | 2027-03-20 | 2027-03-27 |
| 11 | Support | 2 sem. | 1-2 pers. | 2027-03-27 | 2027-04-10 |

**Durée totale** : 22 semaines (~5 mois)
**Équipe recommandée** : 2-3 personnes

### Budget Estimé
| Ressource | Coût Mensuel | Durée | Coût Total |
|-----------|--------------|-------|------------|
| Développeur Backend (Senior) | 5 000€ | 5 mois | 25 000€ |
| Développeur Frontend (Senior) | 5 000€ | 5 mois | 25 000€ |
| Hébergement (Staging + Prod) | 100€ | 5 mois | 500€ |
| Outils (BrowserStack, etc.) | 200€ | 5 mois | 1 000€ |
| **Total (2 développeurs)** | - | - | **51 500€** |

### Ressources Humaines
| Rôle | Compétences | Disponibilité | Responsabilités |
|------|-------------|---------------|------------------|
| Chef de Projet | Gestion, communication | 5h/semaine | Coordination, reporting |
| Développeur Backend | Flask, Python, PostgreSQL | Temps plein | Phases 0,1,7,8,9 |
| Développeur Frontend | Svelte, TypeScript, CSS | Temps plein | Phases 0,2,3,4,5,6,7,8,9 |
| QA Engineer | Tests, Playwright | 10h/semaine | Phases 9,10,11 |
| DevOps | Docker, CI/CD | 5h/semaine | Phases 0,1,9,10 |

---

## 11. CHECKLIST DE VALIDATION POUR CHATGPT

- [x] Architecture technique validée
- [x] Phases dans le bon ordre (Backend avant Frontend)
- [x] Fonctionnalités à préserver identifiées (99/113)
- [x] Tests de validation définis
- [x] Environnement de test séparé (Staging)
- [x] Stratégie de sauvegarde définie
- [x] Rollback plan défini
- [x] Désaccords tranchés
- [x] Points bloquants identifiés (Phase 0)
- [x] Budget estimé
- [x] Planning réaliste

---

**✅ PRÊT POUR VALIDATION CHATGPT**
**Prochaine étape** : ChatGPT valide ce plan et transmet à Antigravity pour exécution.
