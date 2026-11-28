"""Checklist d'audit du site commercial BatiSwift (lecture seule)."""

from __future__ import annotations

from fastapi import APIRouter, Request

from app.security import current_session, require_session

router = APIRouter(tags=["audit"])

CHECKLIST = [
    "Page RGPD",
    "Conditions generales d'utilisation",
    "API protegees et absence de secrets dans le frontend",
    "HTTPS obligatoire",
    "Banniere et gestion des cookies",
    "Meta titles",
    "Image de partage sur les reseaux sociaux",
    "Favicon",
    "Sitemap et robots.txt",
    "Textes alternatifs des images",
    "Compression des images",
    "Vitesse de chargement des pages",
    "Contraste et lisibilite",
    "Adaptation mobile et tablette",
    "Page 404 personnalisee",
    "Verification des liens casses",
    "Validation des formulaires",
    "Protection anti-spam",
    "Outil d'analytics",
    "Coherence des appels a l'action (CTA)",
]


@router.get("/api/audit/checklist")
async def audit_checklist(request: Request) -> dict:
    await current_session(request)
    require_session(request)
    return {
        "items": [
            {"id": i + 1, "label": label, "status": "not_verified"}
            for i, label in enumerate(CHECKLIST)
        ],
        "progress": 0,
    }