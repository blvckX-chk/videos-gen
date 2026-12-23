"""Sous-titres animés : ce qui se voit réellement à l'image.

Un document ASS correct ne prouve rien si libass ne le rend pas — police
introuvable, filtre absent de la version de FFmpeg, chemin mal échappé. Ces
tests regardent les pixels : le mot prononcé doit apparaître dans la couleur
d'accent, et ne doit pas apparaître quand les sous-titres sont désactivés.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from conftest import audio_streams, dimensions, duration

from app.captions import ass, timing
from app.captions.schema import CaptionLook, CaptionStyle, CaptionWord
from app.montage import ffmpeg_ops as ops

pytestmark = pytest.mark.media

W, H, FPS = 360, 640, 24
ACCENT = "#E8432D"


def _pixels_accent(video: Path, t: float, dossier: Path,
                   bande=(0.55, 0.78)) -> int:
    """Nombre de pixels « vermillon » dans la bande des sous-titres à `t`."""
    from PIL import Image

    image = dossier / f"frame_{t:.2f}.png"
    subprocess.run(["ffmpeg", "-y", "-ss", f"{t:.2f}", "-i", str(video),
                    "-frames:v", "1", str(image)], capture_output=True, check=True)
    img = Image.open(image).convert("RGB")
    w, h = img.size
    zone = img.crop((0, int(h * bande[0]), w, int(h * bande[1])))
    return sum(1 for r, g, b in zone.getdata()
               if r > 170 and g < 120 and b < 110 and r - g > 80)


async def _plan_mixe(photo: Path, dossier: Path, dur: float = 2.0) -> Path:
    plan = dossier / "plan.mp4"
    await ops.normalize_photo(photo, plan, w=W, h=H, fps=FPS, duration=dur)
    mixe = dossier / "mixe.mp4"
    await ops.mix_tracks(plan, mixe)
    return mixe


def _ecrire_ass(dossier: Path, mots: list[CaptionWord], **look) -> Path:
    chemin = dossier / "captions.ass"
    chemin.write_text(ass.construire(mots, CaptionLook(accent=ACCENT, **look), W, H),
                      encoding="utf-8")
    return chemin


# ============================================================= Calage === #
async def test_les_silences_d_attaque_et_de_queue_sont_exclus(tmp_path: Path) -> None:
    """Une voix de synthèse commence souvent par un silence : caler le texte
    sur la durée brute du fichier ferait s'allumer chaque mot trop tôt."""
    audio = tmp_path / "voix.wav"
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i",
                    "sine=frequency=330:duration=1.5:sample_rate=48000",
                    "-af", "adelay=500|500,apad=pad_dur=0.4", str(audio)],
                   capture_output=True, check=True)

    debut, fin = await timing.bornes_de_parole(audio)

    assert debut == pytest.approx(0.5, abs=0.1), "Le silence d'attaque n'a pas été vu."
    assert fin == pytest.approx(2.0, abs=0.1), "Le silence de queue n'a pas été vu."


async def test_un_audio_sans_silence_garde_toute_sa_duree(tmp_path: Path) -> None:
    audio = tmp_path / "continu.wav"
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i",
                    "sine=frequency=330:duration=2:sample_rate=48000", str(audio)],
                   capture_output=True, check=True)
    debut, fin = await timing.bornes_de_parole(audio)
    assert debut == pytest.approx(0.0, abs=0.05)
    assert fin == pytest.approx(2.0, abs=0.1)


# ============================================================== Rendu === #
async def test_le_mot_prononce_apparait_dans_la_couleur_d_accent(
        photo_wide: Path, out_dir: Path) -> None:
    mixe = await _plan_mixe(photo_wide, out_dir)
    ass_path = _ecrire_ass(out_dir, [CaptionWord(text="KORA", start=0.2, end=1.8)])
    out = out_dir / "sous_titre.mp4"

    await ops.burn_overlays(mixe, out, height=H, ass_path=ass_path)

    assert _pixels_accent(out, 1.0, out_dir) > 40, (
        "Aucun pixel d'accent dans la zone des sous-titres : libass n'a pas "
        "rendu le texte (filtre absent, police introuvable ou chemin mal passé).")


async def test_sans_sous_titres_aucun_accent_n_apparait(photo_wide: Path,
                                                        out_dir: Path) -> None:
    """Contre-épreuve : la mesure ne confond pas l'image avec un sous-titre."""
    mixe = await _plan_mixe(photo_wide, out_dir)
    assert _pixels_accent(mixe, 1.0, out_dir) == 0


async def test_le_mot_n_apparait_pas_avant_d_etre_prononce(photo_wide: Path,
                                                           out_dir: Path) -> None:
    """Le calage se vérifie à l'image : avant le premier mot, rien à l'écran."""
    mixe = await _plan_mixe(photo_wide, out_dir, dur=3.0)
    ass_path = _ecrire_ass(out_dir, [CaptionWord(text="MAINTENANT", start=1.8, end=2.8)])
    out = out_dir / "cale.mp4"

    await ops.burn_overlays(mixe, out, height=H, ass_path=ass_path)

    assert _pixels_accent(out, 0.8, out_dir) == 0, "Le mot s'affiche avant d'être dit."
    assert _pixels_accent(out, 2.3, out_dir) > 40, "Le mot ne s'affiche pas quand il est dit."


async def test_seul_le_mot_prononce_est_allume(photo_wide: Path,
                                               out_dir: Path) -> None:
    """Style POP : le groupe est affiché, un seul mot dans la couleur d'accent.
    Quand on passe au mot suivant, l'accent se déplace : la quantité de pixels
    d'accent suit la longueur du mot allumé."""
    mixe = await _plan_mixe(photo_wide, out_dir, dur=3.0)
    mots = [CaptionWord(text="A", start=0.3, end=1.3),
            CaptionWord(text="WWWWWW", start=1.3, end=2.6)]
    ass_path = _ecrire_ass(out_dir, mots, style=CaptionStyle.POP, max_words=3)
    out = out_dir / "pop.mp4"

    await ops.burn_overlays(mixe, out, height=H, ass_path=ass_path)

    court = _pixels_accent(out, 0.9, out_dir)
    long_ = _pixels_accent(out, 2.0, out_dir)
    assert court > 0 and long_ > 0
    assert long_ > 2 * court, (
        "L'accent ne suit pas le mot prononcé : tout le groupe est peut-être "
        "allumé en même temps.")


async def test_sous_titres_et_filigrane_en_une_passe(photo_wide: Path,
                                                     out_dir: Path) -> None:
    mixe = await _plan_mixe(photo_wide, out_dir)
    ass_path = _ecrire_ass(out_dir, [CaptionWord(text="KORA", start=0.2, end=1.8)])
    out = out_dir / "complet.mp4"

    await ops.burn_overlays(mixe, out, height=H, watermark_text="blvckUnlimited",
                            ass_path=ass_path)

    assert dimensions(out) == (W, H)
    assert len(audio_streams(out)) == 1, "Le son a été perdu à l'incrustation."
    assert duration(out) == pytest.approx(duration(mixe), abs=0.15)
    assert _pixels_accent(out, 1.0, out_dir) > 40


async def test_un_chemin_avec_caracteres_speciaux_ne_casse_pas_le_rendu(
        photo_wide: Path, tmp_path: Path) -> None:
    """Deux-points et apostrophes dans un chemin sont piégeux dans un graphe de
    filtres FFmpeg. Le fichier ASS est passé par son seul nom, depuis son
    dossier : rien à échapper."""
    dossier = tmp_path / "dossier l'été: 2026"
    dossier.mkdir()
    mixe = await _plan_mixe(photo_wide, dossier)
    ass_path = _ecrire_ass(dossier, [CaptionWord(text="KORA", start=0.2, end=1.8)])
    out = dossier / "final.mp4"

    await ops.burn_overlays(mixe, out, height=H, watermark_text="blvckUnlimited",
                            ass_path=ass_path)

    assert out.exists()
    assert _pixels_accent(out, 1.0, dossier) > 40


async def test_sans_surcouche_la_video_est_simplement_recopiee(
        photo_wide: Path, out_dir: Path) -> None:
    mixe = await _plan_mixe(photo_wide, out_dir)
    out = out_dir / "copie.mp4"
    await ops.burn_overlays(mixe, out, height=H)
    assert out.read_bytes() == mixe.read_bytes()


# ================================================ Chaîne complète (montage) === #
async def _voix_de_test(texte, out: Path) -> Path:
    """Remplace la synthèse vocale : 2,5 s de son continu, sans dépendre d'un
    moteur TTS installé sur la machine de test."""
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i",
                    "sine=frequency=220:duration=2.5:sample_rate=48000",
                    str(out)], capture_output=True, check=True)
    return out


def _timeline(ids, **kw):
    from app.montage.schema import Timeline, TimelineClip, VideoFormat
    return Timeline(format=VideoFormat.VERTICAL, fps=24, role="admin",
                    clips=[TimelineClip(media_id=i, duration=1.5) for i in ids], **kw)


async def _rendre(timeline, quality):
    from app.montage.schema import MontageJob
    from app.montage.service import run_montage
    job = MontageJob(timeline_id=timeline.id, quality=quality)
    await run_montage(job, timeline, quality)
    return job


def _fichier(job) -> Path:
    from app.render.assets import storage_root
    return storage_root() / "renders" / Path(job.video_url or "x").name


@pytest.mark.slow
async def test_un_montage_avec_voix_off_sort_sous_titre(photo_wide: Path,
                                                        tmp_path: Path,
                                                        monkeypatch) -> None:
    from app.media import service as media_service
    from app.montage import service as montage_service
    from app.montage.schema import MontageJobStatus, RenderQuality
    from app.tchavi import client as tchavi

    monkeypatch.setattr(montage_service, "_synthesize_narration", _voix_de_test)
    monkeypatch.setattr(tchavi, "is_configured", lambda: False)
    a = media_service.import_file(photo_wide, name="a")
    b = media_service.import_file(photo_wide, name="b")

    job = await _rendre(_timeline([a.id, b.id], narration="Bienvenue au bootcamp",
                                  captions=True), RenderQuality.FINAL)

    assert job.status == MontageJobStatus.SUCCEEDED, f"Échec : {job.error}"
    assert job.captions_source == "proportional"
    assert not job.notices, f"Notices inattendues : {job.notices}"
    rendu = _fichier(job)
    assert len(audio_streams(rendu)) == 1
    assert _pixels_accent(rendu, 1.2, tmp_path) > 40, (
        "La vidéo livrée ne porte pas de sous-titres visibles.")


@pytest.mark.slow
async def test_sans_voix_ni_parole_le_montage_aboutit_et_explique(
        photo_wide: Path) -> None:
    """Un montage de photos muettes avec sous-titres demandés : la vidéo sort,
    et l'utilisateur apprend pourquoi elle n'a pas de sous-titres."""
    from app.media import service as media_service
    from app.montage.schema import MontageJobStatus, RenderQuality

    a = media_service.import_file(photo_wide, name="a")
    job = await _rendre(_timeline([a.id], captions=True), RenderQuality.PREVIEW)

    assert job.status == MontageJobStatus.SUCCEEDED, f"Échec : {job.error}"
    assert job.captions_source is None
    assert any("ni voix off" in n for n in job.notices), job.notices


@pytest.mark.slow
async def test_la_parole_des_rushes_sans_passerelle_est_expliquee(
        video_with_audio: Path, monkeypatch) -> None:
    from app.media import service as media_service
    from app.montage.schema import MontageJobStatus, RenderQuality
    from app.tchavi import client as tchavi

    monkeypatch.setattr(tchavi, "is_configured", lambda: False)
    v = media_service.import_file(video_with_audio, name="rush")
    job = await _rendre(_timeline([v.id], captions=True), RenderQuality.PREVIEW)

    assert job.status == MontageJobStatus.SUCCEEDED, f"Échec : {job.error}"
    assert any("passerelle" in n for n in job.notices), job.notices


@pytest.mark.slow
async def test_sans_sous_titres_demandes_rien_ne_change(photo_wide: Path) -> None:
    from app.media import service as media_service
    from app.montage.schema import MontageJobStatus, RenderQuality

    a = media_service.import_file(photo_wide, name="a")
    job = await _rendre(_timeline([a.id], captions=False), RenderQuality.PREVIEW)

    assert job.status == MontageJobStatus.SUCCEEDED
    assert job.notices == []
    assert job.captions_source is None
