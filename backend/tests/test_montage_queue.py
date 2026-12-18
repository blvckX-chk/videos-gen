"""File d'attente des rendus.

Jusqu'ici un rendu partait dans les tâches d'arrière-plan du serveur web, sans
file ni limite de concurrence : deux rendus simultanés sur un album conséquent
se disputaient le processeur et dégradaient tout le service (constat K-08).
"""
from __future__ import annotations

from pathlib import Path

import pytest

from app.media import service as media_service
from app.montage import queue
from app.montage import service as montage_service
from app.montage.schema import (MontageJob, MontageJobStatus, RenderQuality,
                                Timeline, TimelineClip, VideoFormat)
from app.montage.storage import get_job

pytestmark = [pytest.mark.media, pytest.mark.slow]


@pytest.fixture(autouse=True)
async def file_propre():
    """Chaque test repart d'une file vide, et la laisse vide."""
    yield
    await queue.stop()


def _timeline(media_id: str, nom: str = "Montage", n: int = 1) -> Timeline:
    return Timeline(name=nom, format=VideoFormat.VERTICAL, fps=24, role="admin",
                    clips=[TimelineClip(media_id=media_id, duration=1.0)
                           for _ in range(n)])


async def test_un_rendu_soumis_passe_par_la_file(photo_wide: Path) -> None:
    m = media_service.import_file(photo_wide, name="photo")
    timeline = _timeline(m.id)
    job = MontageJob(timeline_id=timeline.id)

    soumis = await queue.submit(job, timeline, RenderQuality.PREVIEW)
    assert soumis.status == MontageJobStatus.QUEUED
    assert soumis.queue_position == 1
    assert soumis.step == "En file d'attente"

    await queue.drain()

    termine = get_job(job.id)
    assert termine is not None
    assert termine.status == MontageJobStatus.SUCCEEDED, f"Échec : {termine.error}"
    assert termine.video_url


async def test_le_second_rendu_annonce_son_rang(photo_wide: Path) -> None:
    """Un utilisateur qui attend doit savoir qu'il attend, et derrière combien."""
    m = media_service.import_file(photo_wide, name="photo")
    t1, t2 = _timeline(m.id, "un"), _timeline(m.id, "deux")

    a = await queue.submit(MontageJob(timeline_id=t1.id), t1,
                           RenderQuality.PREVIEW)
    b = await queue.submit(MontageJob(timeline_id=t2.id), t2,
                           RenderQuality.PREVIEW)

    assert a.queue_position == 1
    assert b.queue_position == 2, "Le second rendu n'annonce pas son rang."
    assert queue.depth() == 2

    await queue.drain()

    for jid in (a.id, b.id):
        job = get_job(jid)
        assert job is not None and job.status == MontageJobStatus.SUCCEEDED
        assert job.queue_position is None, (
            "Un rendu terminé affiche encore un rang dans la file.")
    assert queue.depth() == 0


async def test_les_rendus_ne_se_marchent_pas_dessus(photo_wide: Path,
                                                    monkeypatch) -> None:
    """Avec un seul travailleur, deux rendus ne doivent jamais se chevaucher :
    c'est tout l'objet de la file."""
    monkeypatch.setenv("KORA_MONTAGE_WORKERS", "1")
    m = media_service.import_file(photo_wide, name="photo")

    en_cours = 0
    simultanes_max = 0
    original = montage_service.run_montage

    async def _observe(job, timeline, quality=None):
        nonlocal en_cours, simultanes_max
        en_cours += 1
        simultanes_max = max(simultanes_max, en_cours)
        try:
            await original(job, timeline, quality)
        finally:
            en_cours -= 1

    monkeypatch.setattr(montage_service, "run_montage", _observe)

    for nom in ("a", "b", "c"):
        t = _timeline(m.id, nom)
        await queue.submit(MontageJob(timeline_id=t.id), t,
                           RenderQuality.PREVIEW)
    await queue.drain()

    assert simultanes_max == 1, (
        f"{simultanes_max} rendus menés de front alors qu'un seul travailleur "
        "est configuré.")


async def test_un_rendu_qui_explose_ne_tue_pas_le_travailleur(
        photo_wide: Path, monkeypatch) -> None:
    """Sans cette garantie, un seul rendu défectueux bloque tous les suivants
    jusqu'au redémarrage du serveur — et rien ne l'indique."""
    m = media_service.import_file(photo_wide, name="photo")
    original = montage_service.run_montage

    async def _explosif(job, timeline, quality=None):
        if timeline.name == "explosif":
            raise RuntimeError("panne simulée hors de toute gestion d'erreur")
        await original(job, timeline, quality)

    monkeypatch.setattr(montage_service, "run_montage", _explosif)

    mauvais = _timeline(m.id, "explosif")
    bon = _timeline(m.id, "sain")
    a = await queue.submit(MontageJob(timeline_id=mauvais.id), mauvais,
                           RenderQuality.PREVIEW)
    b = await queue.submit(MontageJob(timeline_id=bon.id), bon,
                           RenderQuality.PREVIEW)

    await queue.drain()

    suivant = get_job(b.id)
    assert suivant is not None
    assert suivant.status == MontageJobStatus.SUCCEEDED, (
        "Le rendu suivant n'a pas été traité : le travailleur est mort avec "
        f"le précédent ({a.id}).")


async def test_la_file_annonce_son_etat() -> None:
    assert queue.depth() == 0
    assert queue.concurrency() >= 1
