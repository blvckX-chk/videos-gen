"""File d'attente des rendus.

Jusqu'ici un rendu était lancé dans les tâches d'arrière-plan du serveur web,
sans file ni limite : deux rendus simultanés sur un album conséquent se
disputaient le processeur et dégradaient tout le service, navigation comprise.

Ici, les rendus sont sérialisés par un petit nombre de travailleurs. Un
utilisateur qui lance un second rendu voit son rang dans la file au lieu
d'attendre sans rien comprendre.

Volontairement sans dépendance externe (ni Redis, ni Celery) : le volume cible
est de quelques vidéos par semaine sur un seul serveur, et le cœur de KORA doit
tourner à budget nul. Le jour où ce n'est plus vrai, seul ce fichier change.
"""
from __future__ import annotations

import asyncio
import logging
import os

from .schema import MontageJob, MontageJobStatus, RenderQuality, Timeline
from .storage import get_job, save_job

logger = logging.getLogger("videos_gen.montage")

_queue: asyncio.Queue | None = None
_workers: list[asyncio.Task] = []
#: identifiants en attente, dans l'ordre — sert à annoncer le rang.
_pending: list[str] = []


def concurrency() -> int:
    """Rendus menés de front. Un seul par défaut : un rendu sature déjà le
    processeur d'un petit VPS, et deux à la fois ne vont pas plus vite."""
    try:
        n = int(os.environ.get("KORA_MONTAGE_WORKERS", "1"))
    except ValueError:
        n = 1
    return max(1, n)


def depth() -> int:
    """Nombre de rendus en attente (hors rendus en cours)."""
    return len(_pending)


def _renumeroter() -> None:
    """Réattribue les rangs après qu'un rendu a quitté la file."""
    for rang, jid in enumerate(_pending, start=1):
        job = get_job(jid)
        if job is None or job.status is not MontageJobStatus.QUEUED:
            continue
        if job.queue_position != rang:
            job.queue_position = rang
            job.touch()
            save_job(job)


async def _worker(numero: int) -> None:
    assert _queue is not None
    while True:
        job_id, timeline, quality = await _queue.get()
        try:
            job = get_job(job_id)
            if job is None or job.status is not MontageJobStatus.QUEUED:
                # Déjà traité, ou invalidé entre-temps : rien à faire.
                continue
            if job_id in _pending:
                _pending.remove(job_id)
            _renumeroter()
            from .service import run_montage        # import tardif : évite un cycle
            await run_montage(job, timeline, quality)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 — un rendu raté ne tue pas le travailleur
            logger.exception("Travailleur %d : rendu %s en échec", numero, job_id)
        finally:
            _queue.task_done()


def _ensure_started() -> asyncio.Queue:
    """Crée la file et ses travailleurs au premier usage.

    Démarrage paresseux plutôt qu'au lancement du serveur : la file suit alors
    la boucle d'événements réellement en cours, ce qui la rend utilisable telle
    quelle en test comme en production.
    """
    global _queue
    boucle = asyncio.get_running_loop()
    if _queue is None or getattr(_queue, "_kora_loop", None) is not boucle:
        _queue = asyncio.Queue()
        setattr(_queue, "_kora_loop", boucle)
        _pending.clear()
        for t in _workers:
            t.cancel()
        _workers.clear()
        for i in range(concurrency()):
            _workers.append(boucle.create_task(_worker(i), name=f"montage-{i}"))
        logger.info("File de montage démarrée (%d travailleur(s))", concurrency())
    return _queue


async def submit(job: MontageJob, timeline: Timeline,
                 quality: RenderQuality = RenderQuality.FINAL) -> MontageJob:
    """Met un rendu en file et renvoie le job avec son rang."""
    file = _ensure_started()
    job.status = MontageJobStatus.QUEUED
    job.quality = quality
    job.clips_total = len(timeline.clips)
    job.step = "En file d'attente"
    job.progress = 0.0
    _pending.append(job.id)
    job.queue_position = len(_pending)
    job.touch()
    save_job(job)
    await file.put((job.id, timeline, quality))
    return job


async def drain(timeout: float = 600.0) -> None:
    """Attend que la file soit vide. Réservé aux tests et à l'arrêt propre."""
    if _queue is None:
        return
    await asyncio.wait_for(_queue.join(), timeout=timeout)


async def stop() -> None:
    """Arrête les travailleurs. Les rendus en file restent persistés ; au
    redémarrage ils sont marqués échoués plutôt que de rester « en cours »."""
    global _queue
    for t in _workers:
        t.cancel()
    for t in _workers:
        try:
            await t
        except (asyncio.CancelledError, Exception):  # noqa: BLE001
            pass
    _workers.clear()
    _pending.clear()
    _queue = None
