"""Régression : un album de plus de 12 photos ne se rendait pas en production.

**Défaut trouvé par l'intégration continue le 11 décembre 2026**, dans l'image
de production (FFmpeg 5.1) — invisible en local sur FFmpeg 6.1. C'est le défaut
qui justifie à lui seul la phase 0.

Mécanisme : au-delà du plafond d'entrées d'un `xfade`, l'album est fondu par
lots, puis les lots sont recombinés. Sur FFmpeg 5.1, `acrossfade` appliqué à un
lot court peut n'émettre **aucune trame audio** ; le conteneur sort alors sans
piste son, **et sans erreur**. La recombinaison échoue ensuite sur
« [0:a] matches no streams » et l'album entier est perdu, après plusieurs
minutes de rendu.

Portée réelle : tout album de plus de 12 photos — soit le cas d'usage
principal (un album de bootcamp en compte une cinquantaine).
"""
from __future__ import annotations

import inspect
from pathlib import Path

import pytest
from conftest import audio_streams, duration

from app.montage import ffmpeg_ops as ops

pytestmark = pytest.mark.media

W, H, FPS = 360, 640, 24


async def _plans(photo: Path, out_dir: Path, n: int, dur: float) -> list[Path]:
    parts = []
    for i in range(n):
        p = out_dir / f"p{i:02d}.mp4"
        await ops.normalize_photo(photo, p, w=W, h=H, fps=FPS, duration=dur)
        parts.append(p)
    return parts


async def test_les_lots_intermediaires_portent_une_piste_son(
        photo_wide: Path, out_dir: Path) -> None:
    """Le cœur du correctif : chaque lot est vérifié avant recombinaison.

    Les fichiers de lot restent sur le disque à côté du résultat, ce qui permet
    de les inspecter — c'est ce qui rend ce test possible.
    """
    n = ops._MAX_XFADE_INPUTS + 2
    parts = await _plans(photo_wide, out_dir, n, 1.0)
    out = out_dir / "album.mp4"

    await ops.concat_dissolve(parts, [1.0] * n, out, fps=FPS, varied=True)

    lots = sorted(out_dir.glob("album.g*.mp4"))
    assert lots, "Aucun lot produit : le découpage par lots n'a pas joué."
    for lot in lots:
        assert len(audio_streams(lot)) == 1, (
            f"Le lot {lot.name} n'a pas de piste son : la recombinaison "
            "échouera sur « matches no streams » et l'album sera perdu.")


@pytest.mark.parametrize("n_photos", [13, 14, 25])
async def test_un_album_de_plus_de_douze_photos_se_rend(
        photo_wide: Path, out_dir: Path, n_photos: int) -> None:
    """Plusieurs tailles, car le défaut dépendait de la taille du dernier lot.

    13 photos → un lot de 12 et un lot de 1 ; 14 → 12 et 2 (le cas qui
    échouait) ; 25 → 12, 12 et 1.
    """
    parts = await _plans(photo_wide, out_dir, n_photos, 1.0)
    out = out_dir / "album.mp4"

    await ops.concat_dissolve(parts, [1.0] * n_photos, out, fps=FPS,
                              varied=True)

    assert out.exists()
    assert len(audio_streams(out)) == 1, "L'album final est muet."
    d = duration(out)
    assert 0.5 * n_photos < d < float(n_photos), (
        f"Durée invraisemblable ({d:.2f} s pour {n_photos} plans) : les "
        "positions de fondu ont dérivé d'un lot à l'autre.")


async def test_un_lot_unique_reste_concatenable(photo_wide: Path,
                                                out_dir: Path) -> None:
    """Un album juste sous le plafond ne passe pas par les lots, et doit
    rester correct — contre-épreuve du chemin non découpé."""
    n = ops._MAX_XFADE_INPUTS
    parts = await _plans(photo_wide, out_dir, n, 1.0)
    out = out_dir / "sans_lots.mp4"

    await ops.concat_dissolve(parts, [1.0] * n, out, fps=FPS, varied=True)

    assert not list(out_dir.glob("sans_lots.g*.mp4")), (
        "Un album sous le plafond ne devrait pas être découpé en lots.")
    assert len(audio_streams(out)) == 1


async def test_le_son_des_rushes_survit_aux_fondus(video_with_audio: Path,
                                                   out_dir: Path) -> None:
    """Distinction essentielle : « porte une piste son » n'est pas « a du son ».

    Le filet de sécurité répare un assemblage muet en y ajoutant du silence.
    Il évite la panne, mais il masquerait une perte du son des rushes. Ce test
    vérifie que le son d'origine est bien là, pas seulement une piste vide.
    """
    parts: list[Path] = []
    for i in range(4):
        p = out_dir / f"r{i}.mp4"
        await ops.normalize_video(video_with_audio, p, w=W, h=H, fps=FPS,
                                  duration=1.5, in_point=i * 0.2)
        parts.append(p)

    out = out_dir / "rushes.mp4"
    await ops.concat_dissolve(parts, [1.5] * 4, out, fps=FPS, varied=True)

    assert len(audio_streams(out)) == 1
    crete = await ops.max_volume(out)
    assert crete is not None and crete > ops._SILENCE_DB, (
        f"L'assemblage mesure {crete} dB : le son des rushes a été perdu et "
        "remplacé par du silence.")


async def test_les_fondus_ne_decalent_pas_l_audio(video_with_audio: Path,
                                                  out_dir: Path) -> None:
    """L'audio doit faire la même durée que la vidéo, sinon il dérive."""
    parts: list[Path] = []
    for i in range(3):
        p = out_dir / f"s{i}.mp4"
        await ops.normalize_video(video_with_audio, p, w=W, h=H, fps=FPS,
                                  duration=2.0)
        parts.append(p)

    out = out_dir / "sync.mp4"
    await ops.concat_dissolve(parts, [2.0] * 3, out, fps=FPS)

    from conftest import probe
    flux = {s["codec_type"]: float(s.get("duration") or 0.0)
            for s in probe(out)["streams"]}
    assert abs(flux["video"] - flux["audio"]) < 0.25, (
        f"Vidéo {flux['video']:.2f} s contre audio {flux['audio']:.2f} s : "
        "l'audio n'est pas calé sur les fondus.")


def test_la_verification_des_lots_ne_peut_pas_etre_retiree() -> None:
    """Garde-fou de code : sans cette vérification, le défaut revient, et il
    ne se voit pas en local sur FFmpeg 6.x."""
    source = inspect.getsource(ops.concat_dissolve)
    assert "ensure_audio" in source, (
        "concat_dissolve ne vérifie plus la piste son des lots : les albums "
        "de plus de 12 photos échoueront en production sur FFmpeg 5.1.")
