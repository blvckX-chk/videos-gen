"""Routes de la musique : génération par IA (option payante)."""
from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from ..config import get_settings
from ..identity.deps import current_entitlements
from ..identity.schema import Entitlements
from ..music import generation as gen
from ..tchavi import client as tchavi

router = APIRouter(prefix="/api/music")

#: Références des tâches en cours : sans elles, le ramasse-miettes peut
#: interrompre une génération déjà payée.
_TACHES: set[asyncio.Task] = set()


@router.get("/generation")
async def generation_info() -> dict:
    """Ce que coûte une génération, à afficher AVANT de la lancer."""
    return {
        "configured": tchavi.is_configured(),
        "model": get_settings().tchavi_music_model,
        "credits_par_morceau": gen.CREDITS_PAR_MORCEAU,
        "avertissement": ("Rien ne garantit qu'un morceau généré ne ressemble à "
                          "aucune musique existante (avertissement de la passerelle)."),
    }


class GenerateRequest(BaseModel):
    prompt: str = Field(min_length=3, max_length=2000)


@router.post("/generate", response_model=gen.MusicJob)
async def generate(req: GenerateRequest,
                   ent: Entitlements = Depends(current_entitlements)) -> gen.MusicJob:
    """Lance la composition d'un morceau instrumental. Réservé aux comptes
    premium et admin : chaque morceau est facturé en crédits."""
    if ent.allowed_tier != "premium":
        raise HTTPException(403, "La génération musicale est réservée aux comptes "
                                 "premium : chaque morceau coûte des crédits.")
    if not tchavi.is_configured():
        raise HTTPException(503, "Passerelle IA non configurée : la génération "
                                 "musicale est indisponible.")
    job = gen.save(gen.MusicJob(prompt=req.prompt.strip(),
                                model=get_settings().tchavi_music_model))
    tache = asyncio.create_task(gen.executer(job))
    _TACHES.add(tache)
    tache.add_done_callback(_TACHES.discard)
    return job


@router.get("/jobs/{jid}", response_model=gen.MusicJob)
async def job_detail(jid: str) -> gen.MusicJob:
    j = gen.get(jid)
    if j is None:
        raise HTTPException(404, "Génération introuvable.")
    return j
