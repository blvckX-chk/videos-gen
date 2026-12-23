"""Musique (phase 2d) : rythme, coupes calées, fondus, licences, crédits.

Le détecteur de rythme est éprouvé sur des signaux dont on connaît la vérité :
métronomes et motifs de batterie (grosse caisse, caisse claire, charleston,
nappe d'accords). Le critère qui compte pour un montage n'est pas d'afficher
le « bon » BPM, c'est que chaque temps détecté soit un VRAI temps : une coupe à
contretemps s'entend.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np
import pytest
import soundfile as sf

from app.music import beats, licence, sync
from app.montage.ffmpeg_ops import DISSOLVE

SR = 44100


def batterie(bpm: float, duree: float = 20.0, *, motif: bool = True,
             offset: float = 0.37, seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    """Signal de test et instants vrais des temps."""
    rng = np.random.default_rng(seed)
    n = int(duree * SR)
    y = np.zeros(n)
    p = 60 / bpm

    def coup(t, f, dec, amp, bruit=0.0):
        i = int(t * SR)
        L = int(0.25 * SR)
        tt = np.arange(L) / SR
        s = amp * np.exp(-tt / dec) * (np.sin(2 * np.pi * f * tt) + bruit * rng.standard_normal(L))
        e = min(n, i + L)
        y[i:e] += s[: e - i]

    vrais = np.arange(offset, duree - 0.3, p)
    for k, t in enumerate(vrais):
        if motif:
            coup(t, 55, 0.12, 1.0)                        # grosse caisse
            if k % 2 == 1:
                coup(t, 200, 0.08, 0.6, 1.5)              # caisse claire, 2 et 4
            coup(t + p / 2, 8000, 0.02, 0.15, 3.0)        # charleston en croches
        else:
            coup(t, 1500, 0.02, 1.0)                      # clic de métronome
    if motif:
        tt = np.arange(n) / SR
        y += 0.15 * sum(np.sin(2 * np.pi * f * tt) for f in (220, 277, 330))
    return y / np.abs(y).max() * 0.8, vrais


def _ecrire(tmp_path: Path, nom: str, y: np.ndarray) -> Path:
    f = tmp_path / nom
    sf.write(f, y, SR)
    return f


# ============================================================ Rythme === #
@pytest.mark.parametrize("bpm", [90, 120, 140])
async def test_le_tempo_d_un_metronome_est_exact(bpm, tmp_path: Path) -> None:
    y, vrais = batterie(bpm, motif=False, offset=0.21)
    r = await beats.analyser(_ecrire(tmp_path, "m.wav", y))
    assert r.fiable
    assert r.bpm == pytest.approx(bpm, abs=1.5)
    ecarts = [min(abs(np.array(r.temps) - t)) for t in vrais[vrais > 1.0]]
    assert max(ecarts) < 0.025, "Un temps est placé à plus de 25 ms de la frappe."


@pytest.mark.parametrize("bpm", [90, 100, 120, 128, 140, 174])
async def test_aucun_temps_detecte_n_est_a_contretemps(bpm, tmp_path: Path) -> None:
    """Le critère qui compte : une coupe ne tombe jamais sur un contretemps.

    Sans la correction d'octave, 90 et 100 BPM étaient lus au double à cause
    des croches de charleston, et une coupe sur deux tombait à contretemps.
    """
    y, vrais = batterie(bpm)
    r = await beats.analyser(_ecrire(tmp_path, "b.wav", y))
    detectes = [t for t in r.temps if 1.0 < t < 19.0]
    assert detectes
    a_contretemps = [t for t in detectes if min(abs(vrais - t)) > 0.06]
    assert not a_contretemps, (
        f"{len(a_contretemps)}/{len(detectes)} temps à contretemps (lu {r.bpm} BPM).")


async def test_un_tempo_peut_etre_lu_a_moitie_jamais_au_double(tmp_path: Path) -> None:
    """Lu à moitié, chaque coupe reste sur un vrai temps : acceptable, et
    documenté. Lu au double, une coupe sur deux serait à contretemps."""
    for bpm in (90, 120, 140):
        y, _ = batterie(bpm)
        r = await beats.analyser(_ecrire(tmp_path, f"{bpm}.wav", y))
        assert (r.bpm == pytest.approx(bpm, abs=2)
                or r.bpm == pytest.approx(bpm / 2, abs=1.5)), r.bpm


async def test_un_bruit_sans_rythme_n_est_pas_declare_fiable(tmp_path: Path) -> None:
    y = np.random.default_rng(1).standard_normal(SR * 15) * 0.1
    r = await beats.analyser(_ecrire(tmp_path, "bruit.wav", y))
    assert not r.fiable


async def test_un_extrait_trop_court_n_est_pas_fiable(tmp_path: Path) -> None:
    y, _ = batterie(120, duree=2.5)
    r = await beats.analyser(_ecrire(tmp_path, "court.wav", y))
    assert not r.fiable


def test_la_correction_d_octave_ne_double_jamais() -> None:
    """Grave régulier sur tous les temps détectés : rien à corriger."""
    grave = np.zeros(2000)
    trames = list(range(10, 2000, 40))
    for t in trames:
        grave[t] = 5.0
    garde, bpm = beats.corriger_octave(grave, trames, 70.0)
    assert garde == trames and bpm == 70.0


def test_un_temps_sur_deux_sans_grave_fait_diviser_le_tempo() -> None:
    grave = np.zeros(2000)
    trames = list(range(10, 2000, 40))
    for k, t in enumerate(trames):
        grave[t] = 5.0 if k % 2 == 0 else 0.3
    garde, bpm = beats.corriger_octave(grave, trames, 180.0)
    assert bpm == 90.0
    assert garde == trames[0::2]


def test_sans_pulsation_dans_le_grave_on_ne_devine_pas() -> None:
    """Piano seul : le grave ne porte rien, on ne corrige pas au hasard."""
    grave = np.full(2000, 0.1)
    trames = list(range(10, 2000, 40))
    assert beats.corriger_octave(grave, trames, 180.0) == (trames, 180.0)


# ============================================================ Calage === #
TEMPS_120 = [0.31 + 0.5 * k for k in range(80)]


@pytest.mark.parametrize("fondu", [False, True])
def test_les_passages_tombent_sur_des_temps(fondu: bool) -> None:
    durees = [2.3, 1.7, 2.9, 2.1, 3.0]
    nouvelles = sync.caler(durees, TEMPS_120, fondu=fondu, minimums=[0.6] * 5)
    for p in sync._passages(nouvelles, fondu=fondu, d=DISSOLVE):
        assert min(abs(t - p) for t in TEMPS_120) < 0.002, (
            "Un passage n'est pas sur un temps.")


def test_le_montage_garde_son_rythme_d_origine() -> None:
    """Mis en mesure, pas réécrit : chaque plan reste à moins d'un temps."""
    durees = [2.3, 1.7, 2.9, 2.1, 3.0]
    nouvelles = sync.caler(durees, TEMPS_120, fondu=True, minimums=[0.6] * 5)
    for avant, apres in zip(durees, nouvelles):
        assert abs(avant - apres) <= 0.5 + 1e-6


def test_le_dernier_plan_garde_sa_duree() -> None:
    nouvelles = sync.caler([2.3, 1.7, 4.2], TEMPS_120, fondu=False, minimums=[0.6] * 3)
    assert nouvelles[-1] == 4.2


def test_aucun_plan_ne_descend_sous_son_minimum() -> None:
    durees = [1.5, 1.5, 1.5, 1.5]
    mins = [1.4, 1.6, 1.4, 0.6]              # habillage, bandeau, habillage, photo
    nouvelles = sync.caler(durees, TEMPS_120, fondu=True, minimums=mins)
    for d, m in zip(nouvelles[:-1], mins):
        assert d >= m - 1e-6


def test_un_rush_ne_depasse_jamais_ce_qu_il_contient() -> None:
    """Un rush de 2 s ne peut pas devenir un plan de 2,5 s."""
    nouvelles = sync.caler([1.9, 2.0, 2.0], TEMPS_120, fondu=False,
                           minimums=[0.6] * 3, maximums=[2.0, 9, 9])
    assert nouvelles[0] <= 2.0 + 1e-6


def test_sans_temps_compatible_les_durees_sont_conservees() -> None:
    assert sync.caler([2.0, 2.0, 2.0], [0.5, 0.6], fondu=False,
                      minimums=[0.6] * 3) == [2.0, 2.0, 2.0]


def test_une_musique_qui_boucle_prolonge_ses_temps() -> None:
    temps = sync.temps_etendus([0.5, 1.0, 1.5], 2.0, jusqua=5.0)
    assert temps[:6] == [0.5, 1.0, 1.5, 2.5, 3.0, 3.5]


# =========================================================== Licences === #
@pytest.mark.parametrize("texte,statut,alerte,attribution", [
    (None, "inconnue", True, False),
    ("", "inconnue", True, False),
    ("CC0", "libre", False, False),
    ("Domaine public", "libre", False, False),
    ("CC BY 4.0", "attribution", False, True),
    ("CC BY-SA 4.0", "attribution", False, True),
    ("CC BY-NC 4.0", "non_commerciale", True, True),
    ("CC BY-ND 4.0", "sans_modification", True, True),
    ("CC BY-NC-ND 3.0", "sans_modification", True, True),
    ("Pixabay Content License", "libre", False, False),
    ("Licence achetée chez X", "a_verifier", True, False),
])
def test_verdict_de_licence(texte, statut, alerte, attribution) -> None:
    v = licence.evaluer(texte)
    assert v.statut == statut
    assert (v.alerte is not None) is alerte
    assert v.attribution is attribution


def test_une_licence_nd_est_refusee_meme_hors_publicite() -> None:
    """Synchroniser une musique avec des images est une adaptation au sens
    des licences Creative Commons : ND l'interdit, commercial ou non."""
    assert "modification" in licence.evaluer("CC BY-ND 4.0").alerte


def test_la_mention_de_credit() -> None:
    assert licence.mention("Soleil", "Kofi A.", "CC BY 4.0") == \
        "Musique : « Soleil » — Kofi A. — CC BY 4.0"
    assert "auteur non renseigné" in licence.mention("Soleil", None, "CC BY 4.0")


# ======================================================= Route média === #
def test_renseigner_la_licence_d_une_musique_importee() -> None:
    from fastapi.testclient import TestClient

    from app.main import app
    from app.media import service as media_service

    y, _ = batterie(120, duree=3)
    import tempfile
    f = Path(tempfile.mkdtemp()) / "son.wav"
    sf.write(f, y, SR)
    m = media_service.import_file(f, name="son")
    client = TestClient(app)

    r = client.patch(f"/api/media/{m.id}", json={"license": " CC BY 4.0 ", "author": "Kofi"})
    assert r.status_code == 200
    assert r.json()["license"] == "CC BY 4.0" and r.json()["author"] == "Kofi"

    r = client.patch(f"/api/media/{m.id}", json={"author": "   "})
    assert r.json()["author"] is None, "Un champ vidé doit s'effacer."
    assert r.json()["license"] == "CC BY 4.0", "Un champ absent ne doit pas changer."

    r = client.patch(f"/api/media/{m.id}", json={"name": None})
    assert r.json()["name"] == "son", "Un nom ne s'efface pas."

    assert client.patch("/api/media/inexistant", json={}).status_code == 404


# ===================================================== Rendu réel === #
def _volume(fichier: Path, debut: float, duree: float) -> float:
    """Volume moyen d'une fenêtre, en dB (-120 pour un silence numérique).

    Découpe APRÈS décodage (atrim) plutôt que par recherche avant l'entrée :
    sous FFmpeg 5.1, `-ss` placé avant `-i` sur une fenêtre collée à la fin du
    fichier peut ne décoder aucun échantillon — la mesure échouait sans rien
    dire de la musique. Un silence complet s'écrit « -inf dB » : il est lu.
    """
    import re
    r = subprocess.run(["ffmpeg", "-i", str(fichier), "-vn", "-af",
                        f"atrim=start={debut}:end={debut + duree},volumedetect",
                        "-f", "null", "-"], capture_output=True, text=True)
    valeurs = re.findall(r"mean_volume:\s*(-?[\d.]+|-inf) dB", r.stderr)
    assert valeurs, f"Aucune mesure sur [{debut}, {debut + duree}] s :\n{r.stderr[-600:]}"
    return -120.0 if valeurs[-1] == "-inf" else float(valeurs[-1])


def _duree_audio(fichier: Path) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a:0",
                        "-show_entries", "stream=duration", "-of", "csv=p=0",
                        str(fichier)], capture_output=True, text=True)
    return float(r.stdout.strip() or 0)


@pytest.mark.media
async def test_la_musique_s_eteint_en_fondu_a_la_fin(photo_wide: Path, out_dir: Path,
                                                     tmp_path: Path) -> None:
    from app.montage import ffmpeg_ops as ops
    plan = out_dir / "plan.mp4"
    await ops.normalize_photo(photo_wide, plan, w=360, h=640, fps=24, duration=6.0)
    y, _ = batterie(120, duree=10)
    musique = _ecrire(tmp_path, "m.wav", y)
    out = out_dir / "mix.mp4"
    await ops.mix_tracks(plan, out, music=musique)

    # D'abord : la piste son couvre-t-elle toute la vidéo ? Sinon le fondu
    # n'est pas en cause, c'est le son qui est tronqué — défaut plus grave.
    assert _duree_audio(out) > 5.85, (
        f"Piste son de {_duree_audio(out):.2f} s pour une vidéo de 6 s : tronquée.")
    milieu = _volume(out, 2.5, 1.0)
    fin = _volume(out, 5.55, 0.3)           # le gain du fondu y vaut ~0,2
    assert fin < milieu - 8, (
        f"Fin {fin} dB contre {milieu} dB au milieu : la musique est coupée net.")


@pytest.mark.media
@pytest.mark.slow
async def test_un_montage_cale_sur_le_rythme(photo_wide: Path, tmp_path: Path) -> None:
    from conftest import duration

    from app.media import service as media_service
    from app.montage.schema import (MontageJob, MontageJobStatus, RenderQuality,
                                    Timeline, TimelineClip, TransitionStyle)
    from app.montage.service import run_montage
    from app.render.assets import storage_root

    y, _ = batterie(120, duree=30)
    musique = media_service.import_file(_ecrire(tmp_path, "rythme.wav", y), name="Rythme")
    musique = musique.model_copy(update={"license": "CC BY 4.0", "author": "Kofi"})
    from app.media import storage as media_store
    media_store.save(musique)
    photo = media_service.import_file(photo_wide, name="p")

    durees = [2.3, 1.7, 2.9, 2.0]
    tl = Timeline(fps=24, role="admin", music_media_id=musique.id, beat_sync=True,
                  transition_style=TransitionStyle.DISSOLVE,
                  clips=[TimelineClip(media_id=photo.id, duration=d) for d in durees])
    job = MontageJob(timeline_id=tl.id)
    await run_montage(job, tl, RenderQuality.PREVIEW)

    assert job.status == MontageJobStatus.SUCCEEDED, f"Échec : {job.error}"
    assert job.tempo_bpm in (pytest.approx(120, abs=2), pytest.approx(60, abs=1.5))
    assert job.credits == ["Musique : « Rythme » — Kofi — CC BY 4.0"]
    assert not job.notices
    assert [c.duration for c in tl.clips] == durees, (
        "Le calage a modifié la timeline enregistrée : il ne doit toucher que le rendu.")
    rendu = storage_root() / "renders" / Path(job.video_url).name
    assert duration(rendu) != pytest.approx(sum(durees) - 3 * DISSOLVE, abs=0.05), (
        "La durée n'a pas bougé : le calage n'a pas été appliqué.")


@pytest.mark.media
@pytest.mark.slow
async def test_une_musique_sans_rythme_n_est_pas_calee_et_l_explique(
        photo_wide: Path, tmp_path: Path) -> None:
    from app.media import service as media_service
    from app.montage.schema import (MontageJob, MontageJobStatus, RenderQuality,
                                    Timeline, TimelineClip)
    from app.montage.service import run_montage

    bruit = np.random.default_rng(3).standard_normal(SR * 20) * 0.1
    musique = media_service.import_file(_ecrire(tmp_path, "bruit.wav", bruit), name="Nappe")
    photo = media_service.import_file(photo_wide, name="p")
    tl = Timeline(fps=24, role="admin", music_media_id=musique.id, beat_sync=True,
                  clips=[TimelineClip(media_id=photo.id, duration=2.0) for _ in range(3)])
    job = MontageJob(timeline_id=tl.id)
    await run_montage(job, tl, RenderQuality.PREVIEW)

    assert job.status == MontageJobStatus.SUCCEEDED
    assert job.tempo_bpm is None
    assert any("pas assez marqué" in n for n in job.notices)
    assert any("Licence de la musique non renseignée" in n for n in job.notices)
