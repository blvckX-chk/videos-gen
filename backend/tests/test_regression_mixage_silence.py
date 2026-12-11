"""Régression : un montage court et muet était intégralement perdu au mixage.

**Défaut trouvé par la suite de tests elle-même, le 11 décembre 2026**, et non
par un utilisateur.

Mécanisme : `loudnorm` analyse le signal par fenêtres de 3 secondes. Sur une
piste **intégralement silencieuse** plus courte que cette fenêtre, il émet des
valeurs NaN ; l'encodeur AAC s'interrompt alors sur
« Input contains (near) NaN/+-Inf » et tout le rendu échoue, avec un message
que personne ne peut interpréter.

Cas de production touché : un montage de photos seules, sans musique ni voix
off, d'une durée totale inférieure à 3 secondes — typiquement le premier essai
qu'on fait pour vérifier que la chaîne fonctionne.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from conftest import audio_streams, duration

from app.montage import ffmpeg_ops as ops

pytestmark = pytest.mark.media

W, H, FPS = 360, 640, 24

#: Durées encadrant la fenêtre d'analyse de loudnorm (3 s).
DUREES_COURTES = [1.0, 2.0, 2.9]


@pytest.mark.parametrize("duree", DUREES_COURTES)
async def test_un_montage_muet_plus_court_que_trois_secondes_se_rend(
        photo_wide: Path, out_dir: Path, duree: float) -> None:
    """Le cœur de la régression : sous 3 s et sans son, le rendu doit aboutir."""
    plan = out_dir / "plan.mp4"
    await ops.normalize_photo(photo_wide, plan, w=W, h=H, fps=FPS,
                              duration=duree)

    out = out_dir / "mix.mp4"
    await ops.mix_tracks(plan, out)          # ne doit pas lever

    assert len(audio_streams(out)) == 1, (
        "Le montage muet a perdu sa piste son au mixage.")
    assert duration(out) == pytest.approx(duree, abs=0.2)


async def test_une_piste_silencieuse_est_reconnue_comme_telle(
        photo_wide: Path, out_dir: Path) -> None:
    plan = out_dir / "plan.mp4"
    await ops.normalize_photo(photo_wide, plan, w=W, h=H, fps=FPS, duration=1.0)

    crete = await ops.max_volume(plan)
    assert crete is None or crete <= ops._SILENCE_DB, (
        f"Un plan sans son mesure {crete} dB : la détection de silence ne "
        "jouera pas et loudnorm produira des NaN.")


async def test_une_piste_sonore_n_est_pas_prise_pour_du_silence(
        video_with_audio: Path, out_dir: Path) -> None:
    """Contre-épreuve : la détection ne doit pas désactiver la normalisation
    sur un montage qui a réellement du son."""
    plan = out_dir / "rush.mp4"
    await ops.normalize_video(video_with_audio, plan, w=W, h=H, fps=FPS,
                              duration=2.0)

    crete = await ops.max_volume(plan)
    assert crete is not None and crete > ops._SILENCE_DB, (
        f"Un rush sonore mesure {crete} dB : la normalisation de loudness "
        "serait désactivée à tort.")


async def test_un_montage_court_avec_musique_reste_normalise(
        photo_wide: Path, music_file: Path, out_dir: Path) -> None:
    """La correction ne doit pas désactiver la normalisation dès qu'un montage
    est court : avec de la musique, il y a du signal, donc il faut normaliser."""
    from conftest import integrated_loudness

    plan = out_dir / "plan.mp4"
    await ops.normalize_photo(photo_wide, plan, w=W, h=H, fps=FPS, duration=2.5)
    out = out_dir / "mix.mp4"
    await ops.mix_tracks(plan, out, music=music_file)

    assert len(audio_streams(out)) == 1
    lufs = integrated_loudness(out)
    assert lufs is not None and lufs > -30, (
        f"Loudness {lufs} LUFS : la musique n'a pas été normalisée.")


async def test_la_chaine_complete_passe_sur_un_plan_unique_muet(
        photo_wide: Path, out_dir: Path) -> None:
    """Assemblage → mixage → filigrane sur le cas minimal.

    C'est l'enchaînement exact de `run_montage` pour une timeline d'un seul
    plan, et c'est lui qui échouait.
    """
    plan = out_dir / "plan.mp4"
    await ops.normalize_photo(photo_wide, plan, w=W, h=H, fps=FPS, duration=2.0)

    bed = out_dir / "bed.mp4"
    await ops.concat_cut([plan], bed)
    mixed = out_dir / "mix.mp4"
    await ops.mix_tracks(bed, mixed)
    final = out_dir / "final.mp4"
    await ops.burn_watermark(mixed, final, "blvckUnlimited", height=H)

    assert final.exists()
    assert len(audio_streams(final)) == 1
    assert duration(final) == pytest.approx(2.0, abs=0.25)
