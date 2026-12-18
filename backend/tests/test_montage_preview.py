"""Prévisualisation rapide et réutilisation des plans.

Sans prévisualisation, chaque essai coûte un rendu complet : sur un album de
cinquante photos le cycle d'ajustement se compte en minutes, et personne
n'ajuste. C'est le premier frein à la qualité du résultat (constat K-07).

Ce que ces tests garantissent n'est pas « c'est rapide » — une mesure de temps
serait instable en intégration continue — mais les deux propriétés qui
*rendent* rapide : la prévisualisation travaille en basse définition, et un
montage déjà rendu ne recalcule que ce qui a changé.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from conftest import audio_streams, dimensions

from app.media import service as media_service
from app.montage.schema import (FORMAT_DIMS, PREVIEW_FPS, PREVIEW_HEIGHT,
                                MontageJob, MontageJobStatus, RenderQuality,
                                Timeline, TimelineClip, VideoFormat)
from app.montage.service import _dimensions, _POIDS, run_montage


# ------------------------------------------------------ Profil de rendu --- #
@pytest.mark.parametrize("fmt", list(VideoFormat))
def test_la_previsualisation_reduit_la_definition(fmt: VideoFormat) -> None:
    timeline = Timeline(format=fmt, fps=30)
    w, h, fps = _dimensions(timeline, RenderQuality.PREVIEW)
    pw, ph = FORMAT_DIMS[fmt]

    assert h == PREVIEW_HEIGHT
    assert fps == PREVIEW_FPS
    assert w % 2 == 0, "libx264 refuse une largeur impaire."
    # Le ratio doit être conservé, sinon la prévisualisation ne montre pas le
    # cadrage réel et ne sert à rien.
    assert abs(w / h - pw / ph) < 0.02


def test_le_rendu_final_garde_la_definition_cible() -> None:
    timeline = Timeline(format=VideoFormat.VERTICAL, fps=30)
    assert _dimensions(timeline, RenderQuality.FINAL) == (1080, 1920, 30)


def test_la_previsualisation_ne_releve_pas_la_cadence() -> None:
    """Un montage déjà à 12 ips ne doit pas être accéléré à 15."""
    timeline = Timeline(fps=12)
    assert _dimensions(timeline, RenderQuality.PREVIEW)[2] == 12


def test_les_poids_d_avancement_font_bien_cent_pour_cent() -> None:
    assert sum(poids for _, poids in _POIDS) == pytest.approx(1.0)


# ------------------------------------------------------- Rendu réel --- #
pytestmark_media = pytest.mark.media


async def _rendre(timeline: Timeline, quality: RenderQuality) -> MontageJob:
    job = MontageJob(timeline_id=timeline.id, quality=quality)
    await run_montage(job, timeline, quality)
    return job


def _timeline(ids: list[str], durees: list[float] | None = None) -> Timeline:
    durees = durees or [1.5] * len(ids)
    return Timeline(format=VideoFormat.VERTICAL, fps=24, role="admin",
                    clips=[TimelineClip(media_id=i, duration=d)
                           for i, d in zip(ids, durees)])


@pytest.mark.media
@pytest.mark.slow
async def test_une_previsualisation_est_une_vraie_video_en_basse_definition(
        photo_wide: Path, photo_tall: Path) -> None:
    a = media_service.import_file(photo_wide, name="a")
    b = media_service.import_file(photo_tall, name="b")

    job = await _rendre(_timeline([a.id, b.id]), RenderQuality.PREVIEW)

    assert job.status == MontageJobStatus.SUCCEEDED, f"Échec : {job.error}"
    from app.render.assets import storage_root
    rendu = storage_root() / "renders" / Path(job.video_url or "x").name
    assert rendu.exists()
    assert dimensions(rendu)[1] == PREVIEW_HEIGHT
    # Une prévisualisation reste une vidéo complète : son compris, sinon elle
    # ne permet pas de juger le rythme.
    assert len(audio_streams(rendu)) == 1


@pytest.mark.media
@pytest.mark.slow
async def test_un_second_rendu_identique_reutilise_tous_les_plans(
        photo_wide: Path, photo_tall: Path) -> None:
    """Le cœur de la boucle d'itération : réordonner ne doit rien recalculer."""
    a = media_service.import_file(photo_wide, name="a")
    b = media_service.import_file(photo_tall, name="b")
    timeline = _timeline([a.id, b.id])

    premier = await _rendre(timeline, RenderQuality.PREVIEW)
    assert premier.status == MontageJobStatus.SUCCEEDED
    assert premier.clips_reused == 0, "Le premier rendu ne peut rien réutiliser."

    second = await _rendre(timeline, RenderQuality.PREVIEW)

    assert second.status == MontageJobStatus.SUCCEEDED, f"Échec : {second.error}"
    assert second.clips_reused == second.clips_total, (
        f"{second.clips_reused}/{second.clips_total} plan(s) repris : le cache "
        "ne joue pas, chaque essai coûtera un rendu complet.")


@pytest.mark.media
@pytest.mark.slow
async def test_modifier_un_seul_plan_ne_recalcule_que_celui_la(
        photo_wide: Path, photo_tall: Path) -> None:
    a = media_service.import_file(photo_wide, name="a")
    b = media_service.import_file(photo_tall, name="b")

    await _rendre(_timeline([a.id, b.id], [1.5, 1.5]), RenderQuality.PREVIEW)
    # On allonge le deuxième plan : lui seul a changé.
    second = await _rendre(_timeline([a.id, b.id], [1.5, 2.0]),
                           RenderQuality.PREVIEW)

    assert second.status == MontageJobStatus.SUCCEEDED, f"Échec : {second.error}"
    assert second.clips_reused == 1, (
        f"{second.clips_reused} plan(s) repris au lieu de 1 : le cache est "
        "soit trop large (plan périmé resservi), soit inopérant.")


@pytest.mark.media
@pytest.mark.slow
async def test_une_previsualisation_ne_sert_pas_de_rendu_final(
        photo_wide: Path) -> None:
    """Les deux profils ne doivent jamais partager un plan en cache : un
    livrable en 480 p serait un défaut invisible jusqu'à la livraison."""
    a = media_service.import_file(photo_wide, name="a")
    timeline = _timeline([a.id])

    apercu = await _rendre(timeline, RenderQuality.PREVIEW)
    final = await _rendre(timeline, RenderQuality.FINAL)

    assert final.status == MontageJobStatus.SUCCEEDED, f"Échec : {final.error}"
    assert final.clips_reused == 0, (
        "Le rendu final a repris un plan de la prévisualisation.")
    from app.render.assets import storage_root
    chemin = storage_root() / "renders" / Path(final.video_url or "x").name
    assert dimensions(chemin) == FORMAT_DIMS[VideoFormat.VERTICAL]
    assert apercu.video_url != final.video_url


# ------------------------------------------------------- Avancement --- #
@pytest.mark.media
@pytest.mark.slow
async def test_un_rendu_termine_affiche_cent_pour_cent(photo_wide: Path) -> None:
    a = media_service.import_file(photo_wide, name="a")

    job = await _rendre(_timeline([a.id]), RenderQuality.PREVIEW)

    assert job.status == MontageJobStatus.SUCCEEDED
    assert job.progress == 100.0, (
        f"Avancement figé à {job.progress} % sur un rendu réussi.")
    assert job.eta_seconds == 0
    assert job.queue_position is None
    assert job.step == "Terminé"


@pytest.mark.media
@pytest.mark.slow
async def test_un_rendu_echoue_n_annonce_plus_de_temps_restant() -> None:
    """Un échec doit cesser d'afficher un compte à rebours, sinon l'interface
    promet une fin qui ne viendra pas."""
    timeline = _timeline(["media-inexistant"])

    job = await _rendre(timeline, RenderQuality.PREVIEW)

    assert job.status == MontageJobStatus.FAILED
    assert job.eta_seconds is None
    assert job.queue_position is None
    assert job.error
