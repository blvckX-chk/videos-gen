"""Chaîne complète, de l'import des médias au MP4 livré.

C'est le test qui aurait détecté la panne audio du 11 décembre 2026 avant
l'utilisateur. Il est lent (plusieurs secondes) : marqué `slow`, mais il doit
tourner en intégration continue, pas seulement « quand on y pense ».
"""
from __future__ import annotations

from pathlib import Path

import pytest
from conftest import audio_streams, dimensions, duration

from app.media import service as media_service
from app.montage.schema import (FORMAT_DIMS, FitMode, MontageJob,
                                MontageJobStatus, Timeline, TimelineClip,
                                TransitionStyle, VideoFormat)
from app.montage.service import run_montage

pytestmark = [pytest.mark.media, pytest.mark.slow]


async def _rendre(timeline: Timeline) -> MontageJob:
    job = MontageJob(timeline_id=timeline.id)
    await run_montage(job, timeline)
    return job


def _chemin_du_rendu(job: MontageJob) -> Path:
    from app.render.assets import storage_root
    assert job.video_url, "Aucune URL de rendu."
    return storage_root() / "renders" / Path(job.video_url).name


async def test_album_photo_rendu_de_bout_en_bout(photo_wide: Path,
                                                 photo_tall: Path) -> None:
    """Le cas réel : un album de bootcamp, photos de ratios différents."""
    a = media_service.import_file(photo_wide, name="groupe")
    b = media_service.import_file(photo_tall, name="portrait")
    c = media_service.import_file(photo_wide, name="salle")

    timeline = Timeline(
        name="Bootcamp",
        format=VideoFormat.VERTICAL,
        fps=24,
        fit_mode=FitMode.BLUR,
        transition_style=TransitionStyle.VARIED,
        clips=[TimelineClip(media_id=a.id, duration=2.0, text="Jour 1"),
               TimelineClip(media_id=b.id, duration=2.0),
               TimelineClip(media_id=c.id, duration=2.0)],
        role="free",
    )

    job = await _rendre(timeline)

    assert job.status == MontageJobStatus.SUCCEEDED, f"Échec : {job.error}"
    assert job.clips_done == 3
    rendu = _chemin_du_rendu(job)
    assert rendu.exists() and rendu.stat().st_size > 10_000

    # Format : la résolution cible, pas celle des photos sources.
    assert dimensions(rendu) == FORMAT_DIMS[VideoFormat.VERTICAL]
    # Son : présent, et une seule piste.
    assert len(audio_streams(rendu)) == 1, "Le rendu final est muet."
    # Durée : 6 s moins les deux fondus enchaînés.
    assert 4.0 < duration(rendu) < 6.5


async def test_un_plan_unique_se_rend(photo_wide: Path) -> None:
    """Le cas minimal — celui qui échouait au mixage (montage muet < 3 s)."""
    m = media_service.import_file(photo_wide, name="unique")
    timeline = Timeline(fps=24, clips=[TimelineClip(media_id=m.id, duration=2.0)],
                        role="admin")

    job = await _rendre(timeline)

    assert job.status == MontageJobStatus.SUCCEEDED, f"Échec : {job.error}"
    assert len(audio_streams(_chemin_du_rendu(job))) == 1


async def test_rush_video_et_photo_dans_le_meme_montage(
        photo_wide: Path, video_with_audio: Path) -> None:
    """Mélanger un rush sonore et une photo muette est le cas qui casse les
    assemblages mal normalisés."""
    p = media_service.import_file(photo_wide, name="photo")
    v = media_service.import_file(video_with_audio, name="rush")

    timeline = Timeline(
        format=VideoFormat.SQUARE, fps=24,
        transition_style=TransitionStyle.DISSOLVE,
        clips=[TimelineClip(media_id=p.id, duration=2.0),
               TimelineClip(media_id=v.id, duration=2.0, in_point=0.5)],
        role="admin",
    )

    job = await _rendre(timeline)

    assert job.status == MontageJobStatus.SUCCEEDED, f"Échec : {job.error}"
    rendu = _chemin_du_rendu(job)
    assert dimensions(rendu) == FORMAT_DIMS[VideoFormat.SQUARE]
    assert len(audio_streams(rendu)) == 1


async def test_un_media_manquant_echoue_proprement() -> None:
    """Un échec doit être expliqué, pas laisser le travail « en cours »."""
    timeline = Timeline(clips=[TimelineClip(media_id="inexistant", duration=2.0)])

    job = await _rendre(timeline)

    assert job.status == MontageJobStatus.FAILED
    assert job.error and "introuvable" in job.error.lower()


async def test_une_timeline_vide_echoue_proprement() -> None:
    job = await _rendre(Timeline(clips=[]))
    assert job.status == MontageJobStatus.FAILED
    assert job.error


# ------------------------------------------- Tri sans passerelle IA --- #
async def test_le_scenario_se_construit_sans_passerelle_ia(
        photo_wide: Path, photo_blurry: Path, photo_dark: Path,
        monkeypatch) -> None:
    """Repli obligatoire : sans clé d'API, le tri déterministe doit suffire.

    C'est la garantie « le cœur fonctionne à budget nul ».
    """
    from app.config import get_settings
    from app.curation.service import build_scenario

    monkeypatch.setenv("TCHAVI_API_KEY", "")
    get_settings.cache_clear()
    try:
        bonnes = [media_service.import_file(photo_wide, name=f"nette{i}")
                  for i in range(4)]
        floue = media_service.import_file(photo_blurry, name="floue")
        sombre = media_service.import_file(photo_dark, name="sombre")

        ids = [m.id for m in bonnes] + [floue.id, sombre.id]
        scenario = await build_scenario(ids, per_photo=2.0)

        assert scenario.engine == "rule_based", (
            "Sans clé, le moteur doit être le tri déterministe.")
        assert scenario.clips, "Aucun plan proposé : le repli ne produit rien."
        retenus = {c.media_id for c in scenario.clips}
        assert floue.id not in retenus, "Une photo floue a été retenue."
        ecartes = {r.media_id for r in scenario.rejected}
        assert floue.id in ecartes
        assert all(c.duration > 0 for c in scenario.clips)
    finally:
        get_settings.cache_clear()
