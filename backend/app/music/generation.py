"""Génération d'une musique originale via la passerelle Tchavi (option payante).

Contrat lu sur https://tchavi.com/fr/docs/music-generation (23 décembre 2026) :
- POST /v1/music/generations → 202 et un identifiant de job ;
- GET /v1/jobs/:id jusqu'à `completed` (output.audio_url) ou `failed`
  (crédits remboursés automatiquement) ;
- facturation forfaitaire AU MORCEAU, durée choisie par le modèle (≤ 5 min).

Toujours instrumental : c'est une musique de fond, et une voix chantée se
battrait avec la voix off. La durée n'est pas un problème : le mixage boucle
la musique si elle est courte et la termine en fondu.

Droits : les conditions de Tchavi laissent à l'utilisateur « tous les droits
sur le contenu […] reçu via l'API ». Tchavi prévient aussi que rien ne garantit
qu'un morceau généré ne ressemble à aucune musique existante : c'est dit à
l'utilisateur avant qu'il paie.
"""
from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timezone
from enum import Enum
from typing import Optional
from uuid import uuid4

from pydantic import BaseModel, Field

from .. import db
from ..config import get_settings
from ..tchavi import client as tchavi

logger = logging.getLogger("videos_gen.music")

_COLLECTION = "music_jobs"
#: Prix affiché AVANT de lancer, lu sur la documentation le 23/12/2026. Le
#: coût réel, renvoyé par la passerelle, est consigné dans le job.
CREDITS_PAR_MORCEAU = 329.242
#: Libellé de licence attaché aux morceaux générés (reconnu par licence.py).
LICENCE_GENEREE = "Musique générée par IA — droits à l'utilisateur (conditions Tchavi)"
_ATTENTE_MAX = 15 * 60
_INTERVALLES = (3, 4, 5, 8, 10)          # secondes entre deux interrogations


class MusicJobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class MusicJob(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex)
    prompt: str
    model: str = ""
    status: MusicJobStatus = MusicJobStatus.QUEUED
    step: str = ""
    tchavi_job_id: Optional[str] = None
    #: crédits réellement débités (renvoyés par la passerelle)
    credits_used: Optional[float] = None
    media_id: Optional[str] = None
    error: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


_JOBS: dict[str, MusicJob] = {}


def save(j: MusicJob) -> MusicJob:
    j.updated_at = datetime.now(timezone.utc)
    _JOBS[j.id] = j
    db.put(_COLLECTION, j.id, j.model_dump(mode="json"))
    return j


def get(jid: str) -> MusicJob | None:
    if jid in _JOBS:
        return _JOBS[jid]
    data = db.get(_COLLECTION, jid)
    return MusicJob.model_validate(data) if data else None


def rehydrate() -> int:
    """Un job interrompu par un redémarrage est marqué échoué.

    Le job distant a pu aboutir — et être facturé — sans que KORA le récupère :
    on le dit, avec son identifiant, plutôt que de laisser croire à un échec net.
    """
    n = 0
    for data in db.all(_COLLECTION):
        try:
            j = MusicJob.model_validate(data)
        except Exception:  # noqa: BLE001
            continue
        if j.status in (MusicJobStatus.QUEUED, MusicJobStatus.RUNNING):
            j.status = MusicJobStatus.FAILED
            j.error = ("Interrompu par un redémarrage du serveur."
                       + (f" Le job distant {j.tchavi_job_id} a pu aboutir côté "
                          "Tchavi : vérifie ton historique avant de relancer."
                          if j.tchavi_job_id else ""))
            save(j)
        _JOBS[j.id] = j
        n += 1
    return n


def _credits(reponse: dict) -> Optional[float]:
    try:
        return float(reponse["tchavi"]["credits_used"])
    except (KeyError, TypeError, ValueError):
        return None


async def executer(job: MusicJob) -> None:
    """Soumet, attend, télécharge et importe. Ne lève jamais."""
    from ..media import service as media_service

    job.status = MusicJobStatus.RUNNING
    job.model = job.model or get_settings().tchavi_music_model
    job.step = "Envoi à la passerelle"
    save(job)
    try:
        cree = await tchavi.generer_musique(job.prompt, instrumental=True, model=job.model)
        job.tchavi_job_id = cree.get("id")
        job.credits_used = _credits(cree)
        if not job.tchavi_job_id:
            raise RuntimeError(f"Réponse sans identifiant de job : {str(cree)[:200]}")
        job.step = "Composition en cours"
        save(job)

        debut = time.monotonic()
        k = 0
        while True:
            await asyncio.sleep(_INTERVALLES[min(k, len(_INTERVALLES) - 1)])
            k += 1
            etat = await tchavi.job(job.tchavi_job_id)
            job.credits_used = _credits(etat) or job.credits_used
            statut = etat.get("status")
            if statut == "completed":
                url = (etat.get("output") or {}).get("audio_url")
                if not url:
                    raise RuntimeError("Job terminé sans audio_url.")
                break
            if statut == "failed":
                err = etat.get("error") or {}
                raise RuntimeError(f"La passerelle a échoué ({err.get('code', '?')}) : "
                                   f"{err.get('message', 'sans détail')}. Crédits remboursés "
                                   "par Tchavi.")
            if time.monotonic() - debut > _ATTENTE_MAX:
                raise RuntimeError(f"Toujours en cours après {_ATTENTE_MAX // 60} min "
                                   f"(job distant {job.tchavi_job_id}).")

        job.step = "Téléchargement"
        save(job)
        audio = await tchavi.telecharger(url)
        extension = "wav" if ".wav" in url.split("?")[0].lower() else "mp3"
        nom = "Musique IA — " + (job.prompt[:48].rstrip() + ("…" if len(job.prompt) > 48 else ""))
        media = media_service.import_bytes(
            audio, f"{nom}.{extension}", source="tchavi",
            author=f"Générée par IA ({job.model} via Tchavi)",
            license=LICENCE_GENEREE)
        job.media_id = media.id
        job.status = MusicJobStatus.SUCCEEDED
        job.step = "Terminé"
        save(job)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Génération musicale %s en échec", job.id)
        job.status = MusicJobStatus.FAILED
        job.error = str(exc)[:500]
        save(job)
