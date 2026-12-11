"""Invariants du moteur de montage.

Chaque test de ce fichier correspond à un invariant de
`instructions/MEDIA_PIPELINE.md`. Les enfreindre reproduit une panne déjà vue
en production, et le nom du test dit laquelle.
"""
from __future__ import annotations

from pathlib import Path

import pytest
from conftest import (audio_streams, dimensions, duration, integrated_loudness,
                      video_stream)

from app.montage import ffmpeg_ops as ops

pytestmark = pytest.mark.media

#: Petit format vertical : même ratio que la production (9:16), 25x plus rapide.
W, H, FPS = 360, 640, 24


# --------------------------------------------------------- Normalisation --- #
async def test_normalize_photo_respecte_duree_et_format(photo_wide: Path,
                                                        out_dir: Path) -> None:
    out = out_dir / "plan.mp4"
    await ops.normalize_photo(photo_wide, out, w=W, h=H, fps=FPS, duration=2.0)

    assert out.exists()
    assert duration(out) == pytest.approx(2.0, abs=0.12)
    assert dimensions(out) == (W, H)


async def test_normalize_photo_porte_une_piste_audio(photo_wide: Path,
                                                     out_dir: Path) -> None:
    """I-03 — régression du 11 décembre 2026.

    Sur FFmpeg 5.1, l'ancienne implémentation (`-shortest` + silence infini)
    produisait un plan SANS piste son, sans aucune erreur. Le montage était
    muet et personne ne pouvait dire pourquoi.
    """
    out = out_dir / "plan.mp4"
    await ops.normalize_photo(photo_wide, out, w=W, h=H, fps=FPS, duration=1.5)

    assert len(audio_streams(out)) == 1, (
        "Le plan normalisé n'a pas exactement une piste son — les fondus "
        "enchaînés et le mixage échoueront.")


async def test_normalize_video_conserve_le_son_du_rush(video_with_audio: Path,
                                                       out_dir: Path) -> None:
    out = out_dir / "rush.mp4"
    await ops.normalize_video(video_with_audio, out, w=W, h=H, fps=FPS,
                              duration=2.0)
    assert len(audio_streams(out)) == 1
    assert duration(out) == pytest.approx(2.0, abs=0.15)


async def test_normalize_video_muette_recoit_du_silence(video_silent: Path,
                                                        out_dir: Path) -> None:
    """Un rush sans son doit rester concaténable avec les autres plans."""
    out = out_dir / "muet.mp4"
    await ops.normalize_video(video_silent, out, w=W, h=H, fps=FPS, duration=2.0)
    assert len(audio_streams(out)) == 1


async def test_ken_burns_ne_multiplie_pas_la_duree(photo_wide: Path,
                                                   out_dir: Path) -> None:
    """I-08 — régression : 2 s rendues en 100 s.

    `zoompan` émet `d` images pour CHAQUE image reçue. Avec une entrée en
    boucle, la durée était multipliée par le nombre d'images fournies.
    """
    out = out_dir / "kb.mp4"
    await ops.normalize_photo(photo_wide, out, w=W, h=H, fps=FPS, duration=2.0,
                              ken_burns=True, fit="cover")
    assert duration(out) == pytest.approx(2.0, abs=0.2), (
        "Le panoramique-zoom a dérivé la durée du plan.")


async def test_titre_incruste_ne_casse_pas_le_plan(photo_tall: Path,
                                                   out_dir: Path) -> None:
    out = out_dir / "titre.mp4"
    await ops.normalize_photo(photo_tall, out, w=W, h=H, fps=FPS, duration=1.5,
                              text="Bootcamp 2026 : jour 1 (50%)")
    assert duration(out) == pytest.approx(1.5, abs=0.12)
    assert len(audio_streams(out)) == 1


# ------------------------------------------------------- Mise au format --- #
def _top_band_luminance(video: Path, out_dir: Path) -> float:
    """Luminance moyenne de la bande supérieure de la première image."""
    import subprocess

    from PIL import Image

    frame = out_dir / "frame.png"
    subprocess.run(["ffmpeg", "-y", "-i", str(video), "-frames:v", "1",
                    str(frame)], capture_output=True, check=True)
    img = Image.open(frame).convert("L")
    w, h = img.size
    band = img.crop((0, 0, w, max(1, h // 14)))
    pixels = list(band.getdata())
    return sum(pixels) / len(pixels)


async def test_mode_blur_ne_laisse_pas_de_bandes_noires(photo_wide: Path,
                                                        out_dir: Path) -> None:
    """I-05 — une photo 16:9 en cadre 9:16 doit rester entière, sans bandes."""
    out = out_dir / "blur.mp4"
    await ops.normalize_photo(photo_wide, out, w=W, h=H, fps=FPS, duration=1.0,
                              fit="blur")
    assert _top_band_luminance(out, out_dir) > 12, (
        "Le mode « fond flouté » a laissé une bande noire en haut du cadre.")


async def test_mode_contain_laisse_bien_des_bandes_noires(photo_wide: Path,
                                                          out_dir: Path) -> None:
    """Contre-épreuve du test précédent : la mesure distingue vraiment les modes."""
    out = out_dir / "contain.mp4"
    await ops.normalize_photo(photo_wide, out, w=W, h=H, fps=FPS, duration=1.0,
                              fit="contain")
    assert _top_band_luminance(out, out_dir) < 8


def test_mode_cover_recadre_sur_le_point_de_focus() -> None:
    """I-05 — le recadrage suit le barycentre des visages, pas le centre."""
    centre = ops._frame_filter(W, H, "cover", (0.5, 0.5))
    haut = ops._frame_filter(W, H, "cover", (0.5, 0.2))
    assert "crop=" in centre and "crop=" in haut
    assert centre != haut, "Le point de focus n'influence pas le recadrage."
    assert "0.200" in haut


def test_mode_blur_conserve_l_image_entiere() -> None:
    """L'avant-plan est mis à l'échelle en `decrease` : il n'est jamais rogné."""
    f = ops._frame_filter(W, H, "blur")
    assert "overlay=" in f, "Le mode flou ne superpose pas l'image au fond."
    assert "force_original_aspect_ratio=decrease" in f, (
        "L'avant-plan n'est pas intégralement conservé.")


# ----------------------------------------------------------- Assemblage --- #
async def _plans(photo: Path, out_dir: Path, n: int, dur: float) -> list[Path]:
    parts = []
    for i in range(n):
        p = out_dir / f"p{i:02d}.mp4"
        await ops.normalize_photo(photo, p, w=W, h=H, fps=FPS, duration=dur)
        parts.append(p)
    return parts


async def test_parametres_identiques_pour_photo_et_video(photo_wide: Path,
                                                         video_with_audio: Path,
                                                         out_dir: Path) -> None:
    """I-01 — sans paramètres identiques, la concaténation est corrompue."""
    a, b = out_dir / "a.mp4", out_dir / "b.mp4"
    await ops.normalize_photo(photo_wide, a, w=W, h=H, fps=FPS, duration=1.0)
    await ops.normalize_video(video_with_audio, b, w=W, h=H, fps=FPS, duration=1.0)

    va, vb = video_stream(a), video_stream(b)
    for champ in ("codec_name", "pix_fmt", "width", "height", "r_frame_rate",
                  "sample_aspect_ratio"):
        assert va.get(champ) == vb.get(champ), f"Vidéo : {champ} diffère."

    aa, ab = audio_streams(a)[0], audio_streams(b)[0]
    for champ in ("codec_name", "sample_rate", "channels"):
        assert aa.get(champ) == ab.get(champ), f"Audio : {champ} diffère."


async def test_concat_cut_additionne_les_durees(photo_wide: Path,
                                                out_dir: Path) -> None:
    parts = await _plans(photo_wide, out_dir, 3, 1.5)
    out = out_dir / "cut.mp4"
    await ops.concat_cut(parts, out)
    assert duration(out) == pytest.approx(4.5, abs=0.25)
    assert len(audio_streams(out)) == 1


async def test_concat_dissolve_raccourcit_de_la_duree_des_fondus(
        photo_wide: Path, out_dir: Path) -> None:
    """Un fondu enchaîné fait se chevaucher les plans : la durée diminue."""
    parts = await _plans(photo_wide, out_dir, 3, 2.0)
    out = out_dir / "dis.mp4"
    await ops.concat_dissolve(parts, [2.0] * 3, out, fps=FPS)

    attendu = 6.0 - 2 * ops.DISSOLVE
    assert duration(out) == pytest.approx(attendu, abs=0.35)
    assert len(audio_streams(out)) == 1


async def test_concat_dissolve_traite_un_gros_album_par_lots(
        photo_wide: Path, out_dir: Path) -> None:
    """I-04 — un album de 14 photos dépasse le plafond d'entrées d'un xfade.

    Sans découpage en lots, le graphe de filtres sature et le rendu échoue.
    """
    n = ops._MAX_XFADE_INPUTS + 2
    parts = await _plans(photo_wide, out_dir, n, 1.0)
    out = out_dir / "album.mp4"
    await ops.concat_dissolve(parts, [1.0] * n, out, fps=FPS, varied=True)

    assert out.exists()
    assert len(audio_streams(out)) == 1, (
        "Le recollage des lots a perdu ou dupliqué la piste son.")
    d = duration(out)
    assert 6.0 < d < float(n), (
        f"Durée invraisemblable ({d:.2f} s) : les positions de fondu ont "
        "dérivé d'un lot à l'autre.")


def test_les_transitions_variees_sont_reellement_variees() -> None:
    assert len(set(ops.VARIED_TRANSITIONS)) >= 4, (
        "Le mode « varié » doit alterner, sinon toutes les transitions se "
        "ressemblent — c'est le reproche fait au premier rendu.")


# ---------------------------------------------------------------- Audio --- #
async def test_mix_normalise_le_loudness_et_garde_une_seule_piste(
        video_with_audio: Path, music_file: Path, out_dir: Path) -> None:
    """I-06 — deux vidéos produites à des jours différents doivent s'écouter
    au même volume."""
    bed = out_dir / "bed.mp4"
    await ops.normalize_video(video_with_audio, bed, w=W, h=H, fps=FPS,
                              duration=3.0)
    out = out_dir / "mix.mp4"
    await ops.mix_tracks(bed, out, music=music_file)

    assert len(audio_streams(out)) == 1, "Le mixage doit rendre UNE piste."
    assert duration(out) == pytest.approx(3.0, abs=0.3), (
        "La musique bouclée a débordé de la durée de la vidéo.")
    lufs = integrated_loudness(out)
    assert lufs is not None and -18.5 < lufs < -9.5, (
        f"Loudness mesuré {lufs} LUFS, cible -14 : la normalisation n'a pas "
        "été appliquée.")


async def test_mix_survit_a_une_video_sans_piste_son(photo_wide: Path,
                                                     out_dir: Path) -> None:
    """Garde-fou : `[0:a]` sur un flux absent faisait perdre tout le montage."""
    import subprocess

    plan = out_dir / "plan.mp4"
    await ops.normalize_photo(photo_wide, plan, w=W, h=H, fps=FPS, duration=1.5)
    muet = out_dir / "muet.mp4"
    subprocess.run(["ffmpeg", "-y", "-i", str(plan), "-an", "-c:v", "copy",
                    str(muet)], capture_output=True, check=True)
    assert not audio_streams(muet)

    out = out_dir / "mix.mp4"
    await ops.mix_tracks(muet, out)
    assert len(audio_streams(out)) == 1


# ------------------------------------------------------------ Filigrane --- #
async def test_filigrane_conserve_duree_et_son(photo_wide: Path,
                                               out_dir: Path) -> None:
    plan = out_dir / "plan.mp4"
    await ops.normalize_photo(photo_wide, plan, w=W, h=H, fps=FPS, duration=1.5)
    mixed = out_dir / "mix.mp4"
    await ops.mix_tracks(plan, mixed)

    out = out_dir / "wm.mp4"
    await ops.burn_watermark(mixed, out, "blvckUnlimited", height=H)

    assert duration(out) == pytest.approx(duration(mixed), abs=0.15)
    assert len(audio_streams(out)) == 1
    assert dimensions(out) == (W, H)
