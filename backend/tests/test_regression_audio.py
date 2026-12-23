"""Régression de la panne audio du 11 décembre 2026.

Ce fichier ne teste pas seulement le correctif : il **reproduit le mécanisme de
la panne**. Un test qui vérifie uniquement que « ça marche maintenant » ne dit
rien ; celui qui démontre que la cause produit bien l'échec prouve que le
correctif s'attaque à la bonne chose.

Enchaînement de la panne :
  1. la normalisation rendait un plan sans piste son (FFmpeg 5.1 + `-shortest`
     avec une source de silence infinie) ;
  2. le fondu enchaîné échouait sur `[0:a] matches no streams` ;
  3. le montage entier était perdu, après plusieurs minutes de rendu.
"""
from __future__ import annotations

import inspect
import subprocess
from pathlib import Path

import pytest
from conftest import audio_streams, duration

from app.montage import ffmpeg_ops as ops

pytestmark = pytest.mark.media

W, H, FPS = 360, 640, 24


def _strip_audio(src: Path, dest: Path) -> Path:
    """Reproduit l'état d'un plan tel que FFmpeg 5.1 le rendait : muet."""
    subprocess.run(["ffmpeg", "-y", "-i", str(src), "-an", "-c:v", "copy",
                    str(dest)], capture_output=True, check=True)
    assert not audio_streams(dest)
    return dest


async def _plan(photo: Path, dest: Path, dur: float = 1.5) -> Path:
    await ops.normalize_photo(photo, dest, w=W, h=H, fps=FPS, duration=dur)
    return dest


# ------------------------------------------------- Étape 1 : le symptôme --- #
async def test_ensure_audio_repare_un_plan_muet(photo_wide: Path,
                                                out_dir: Path) -> None:
    plan = await _plan(photo_wide, out_dir / "plan.mp4")
    muet = _strip_audio(plan, out_dir / "muet.mp4")
    avant = duration(muet)

    await ops.ensure_audio(muet, avant)

    assert len(audio_streams(muet)) == 1, "Le plan muet n'a pas été réparé."
    assert duration(muet) == pytest.approx(avant, abs=0.12), (
        "La réparation a changé la durée du plan — les fondus dériveraient.")


async def test_ensure_audio_laisse_intact_un_plan_sonore(photo_wide: Path,
                                                         out_dir: Path) -> None:
    """La réparation ne doit pas ré-encoder ce qui va déjà bien."""
    plan = await _plan(photo_wide, out_dir / "plan.mp4")
    empreinte = (plan.stat().st_size, duration(plan))

    await ops.ensure_audio(plan, empreinte[1])

    assert plan.stat().st_size == empreinte[0], (
        "Un plan déjà sonore a été réécrit inutilement.")
    assert len(audio_streams(plan)) == 1


# --------------------------------------------- Étape 2 : la cause réelle --- #
async def test_le_fondu_echoue_bien_sur_des_plans_muets(photo_wide: Path,
                                                        out_dir: Path) -> None:
    """Démonstration de la cause : sans piste son, le fondu ne peut pas marcher.

    C'est ce test qui donne du sens au correctif. S'il cessait d'échouer, cela
    voudrait dire que la panne ne venait pas de là.
    """
    a = _strip_audio(await _plan(photo_wide, out_dir / "a.mp4"),
                     out_dir / "a_muet.mp4")
    b = _strip_audio(await _plan(photo_wide, out_dir / "b.mp4"),
                     out_dir / "b_muet.mp4")

    with pytest.raises(RuntimeError) as err:
        await ops.concat_dissolve([a, b], [1.5, 1.5], out_dir / "ko.mp4", fps=FPS)

    assert "matches no streams" in str(err.value) or "0:a" in str(err.value), (
        "L'échec attendu n'est pas celui de la panne : vérifiez le mécanisme.")


async def test_le_fondu_reussit_apres_reparation(photo_wide: Path,
                                                 out_dir: Path) -> None:
    """Le correctif complet : réparer, puis enchaîner."""
    a = _strip_audio(await _plan(photo_wide, out_dir / "a.mp4"),
                     out_dir / "a_muet.mp4")
    b = _strip_audio(await _plan(photo_wide, out_dir / "b.mp4"),
                     out_dir / "b_muet.mp4")
    await ops.ensure_audio(a, 1.5)
    await ops.ensure_audio(b, 1.5)

    out = out_dir / "ok.mp4"
    await ops.concat_dissolve([a, b], [1.5, 1.5], out, fps=FPS)

    assert len(audio_streams(out)) == 1
    assert duration(out) == pytest.approx(3.0 - ops.DISSOLVE, abs=0.3)


# ------------------------------------- Étape 3 : interdire la rechute --- #
@pytest.mark.parametrize("fonction", [ops.normalize_photo, ops.normalize_video])
def test_la_normalisation_n_utilise_jamais_shortest(fonction) -> None:
    """I-02 — `-shortest` est proscrit dans la normalisation.

    Combiné à une source de silence de durée infinie, il supprime la piste
    audio sur FFmpeg 5.1 sans émettre la moindre erreur. La durée doit être
    bornée explicitement.
    """
    source = inspect.getsource(fonction)
    # On cherche l'option réellement passée à FFmpeg (entre guillemets), pas
    # le mot dans les commentaires qui expliquent pourquoi on l'évite.
    assert '"-shortest"' not in source, (
        f"{fonction.__name__} utilise -shortest : la panne audio du "
        "11 décembre 2026 va se reproduire en production.")
    assert '"-t"' in source, (
        f"{fonction.__name__} ne borne pas explicitement la durée.")


def test_chaque_normalisation_verifie_sa_piste_son() -> None:
    """La vérification ne doit pas pouvoir être retirée par inadvertance."""
    for fonction in (ops.normalize_photo, ops.normalize_video):
        source = inspect.getsource(fonction)
        assert "ensure_audio" in source, (
            f"{fonction.__name__} ne vérifie plus la présence de la piste son.")


# ================ Régression du 23 décembre 2026 : son plus court que l'image ===
def _flux(f: Path, s: str) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", f"{s}:0",
                        "-show_entries", "stream=duration", "-of", "csv=p=0", str(f)],
                       capture_output=True, text=True)
    return float(r.stdout.strip() or 0)


@pytest.mark.parametrize("cas", ["photo", "photo_zoom", "photo_apercu", "rush", "rush_muet"])
async def test_le_son_couvre_toute_la_duree_du_plan(cas, photo_wide: Path,
                                                    video_with_audio: Path,
                                                    video_silent: Path,
                                                    out_dir: Path) -> None:
    """Sous FFmpeg 5.1, `-frames:v` fermait le fichier dès la dernière image
    confiée à l'encodeur : chaque plan PHOTO perdait ~0,9 s de son, et la
    musique s'arrêtait avant la fin des montages. La durée du CONTENEUR (la plus
    longue des deux pistes) le cachait : on mesure chaque piste."""
    out = out_dir / f"{cas}.mp4"
    if cas == "photo":
        await ops.normalize_photo(photo_wide, out, w=W, h=H, fps=FPS, duration=2.5)
    elif cas == "photo_zoom":
        await ops.normalize_photo(photo_wide, out, w=W, h=H, fps=FPS, duration=2.5,
                                  ken_burns=True, fit="cover")
    elif cas == "photo_apercu":
        await ops.normalize_photo(photo_wide, out, w=270, h=480, fps=15, duration=2.5,
                                  fast=True)
    elif cas == "rush":
        await ops.normalize_video(video_with_audio, out, w=W, h=H, fps=FPS, duration=2.5)
    else:
        await ops.normalize_video(video_silent, out, w=W, h=H, fps=FPS, duration=2.5)

    image, son = _flux(out, "v"), _flux(out, "a")
    assert image == pytest.approx(2.5, abs=0.06)
    assert son == pytest.approx(image, abs=0.06), (
        f"Son {son:.3f} s pour {image:.3f} s d'image : la piste est tronquée.")


async def test_ensure_audio_complete_un_son_trop_court(photo_wide: Path,
                                                       out_dir: Path) -> None:
    """Filet de sécurité : une piste présente mais trop courte est complétée."""
    plan = await _plan(photo_wide, out_dir / "plan.mp4", dur=3.0)
    court = out_dir / "court.mp4"
    subprocess.run(["ffmpeg", "-y", "-i", str(plan), "-map", "0:v:0", "-map", "0:a:0",
                    "-c:v", "copy", "-c:a", "aac", "-af", "atrim=0:1.8", str(court)],
                   capture_output=True, check=True)
    assert _flux(court, "a") < 2.0

    await ops.ensure_audio(court, 3.0)

    assert _flux(court, "a") == pytest.approx(3.0, abs=0.06)
    assert _flux(court, "v") == pytest.approx(3.0, abs=0.06), "L'image a été altérée."


def test_la_normalisation_photo_ne_borne_plus_par_nombre_d_images() -> None:
    """Verrou de code : `-frames:v` tronquait le son sous FFmpeg 5.1."""
    assert '"-frames:v"' not in inspect.getsource(ops.normalize_photo)
