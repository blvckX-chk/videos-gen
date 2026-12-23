"""Routes du montage : timelines et rendu."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..identity.deps import current_entitlements
from ..identity.schema import Entitlements
from ..montage import cache, queue
from ..montage.schema import MontageJob, RenderQuality, Timeline
from ..montage.storage import (
    delete_timeline,
    get_job,
    get_timeline,
    list_jobs,
    list_timelines,
    save_timeline,
)

router = APIRouter(prefix="/api/montage")


# ------------------------------------------------------------ Timelines --- #
@router.get("/timelines", response_model=list[Timeline])
async def timelines(limit: int = 50) -> list[Timeline]:
    return list_timelines(limit)


@router.get("/timelines/{tid}", response_model=Timeline)
async def timeline_detail(tid: str) -> Timeline:
    t = get_timeline(tid)
    if t is None:
        raise HTTPException(404, "Timeline introuvable.")
    return t


@router.post("/timelines", response_model=Timeline)
async def timeline_save(timeline: Timeline) -> Timeline:
    """Crée ou met à jour une timeline (le client renvoie l'objet édité)."""
    timeline.touch()
    return save_timeline(timeline)


@router.delete("/timelines/{tid}")
async def timeline_delete(tid: str) -> dict:
    if not delete_timeline(tid):
        raise HTTPException(404, "Timeline introuvable.")
    return {"status": "deleted"}


# --------------------------------------------------------------- Rendu --- #
class RenderRequest(BaseModel):
    """Soit l'id d'une timeline enregistrée, soit la timeline complète."""
    timeline_id: str | None = None
    timeline: Timeline | None = None
    remove_watermark: bool = False
    watermark_text: str | None = None
    charte_id: str | None = None
    #: « preview » rend en basse définition, en quelques secondes, pour juger
    #: l'ordre et le rythme avant d'engager un rendu complet.
    quality: RenderQuality = RenderQuality.FINAL


@router.post("/render", response_model=MontageJob)
async def render(req: RenderRequest,
                 ent: Entitlements = Depends(current_entitlements)) -> MontageJob:
    if req.timeline is None and req.timeline_id is None:
        raise HTTPException(400, "timeline ou timeline_id requis.")

    timeline = req.timeline or get_timeline(req.timeline_id)  # type: ignore[arg-type]
    if timeline is None:
        raise HTTPException(404, "Timeline introuvable.")
    if not timeline.clips:
        raise HTTPException(400, "La timeline ne contient aucun plan.")

    # Le rôle authentifié pilote le filigrane — jamais le client.
    timeline.role = ent.role.value
    timeline.remove_watermark = req.remove_watermark
    timeline.watermark_text = req.watermark_text
    if req.charte_id is not None:
        timeline.charte_id = req.charte_id or None
    if timeline.charte_id:
        from ..identity.charters import get_charte
        if get_charte(timeline.charte_id) is None:
            # Ignorée, elle donnerait une vidéo aux couleurs de KORA sans
            # que personne ne s'en aperçoive avant la livraison.
            raise HTTPException(422, "Charte introuvable : choisissez-en une "
                                     "autre ou rendez sans charte.")
    timeline.touch()
    save_timeline(timeline)

    # Le rendu part en file plutôt que dans les tâches d'arrière-plan du
    # serveur web : deux rendus simultanés dégradaient tout le service.
    job = MontageJob(timeline_id=timeline.id, quality=req.quality,
                     clips_total=len(timeline.clips))
    return await queue.submit(job, timeline, req.quality)


@router.get("/queue")
async def queue_state() -> dict:
    """État de la file : de quoi expliquer une attente à l'utilisateur."""
    return {"pending": queue.depth(), "workers": queue.concurrency()}


@router.get("/cache")
async def cache_state(ent: Entitlements = Depends(current_entitlements)) -> dict:
    """Occupation du cache des plans normalisés (diagnostic)."""
    return cache.stats()


@router.get("/jobs", response_model=list[MontageJob])
async def jobs(limit: int = 30) -> list[MontageJob]:
    return list_jobs(limit)


@router.get("/jobs/{jid}", response_model=MontageJob)
async def job_detail(jid: str) -> MontageJob:
    j = get_job(jid)
    if j is None:
        raise HTTPException(404, "Job introuvable.")
    return j
