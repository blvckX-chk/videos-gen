"""Bandeaux nom / fonction (fin de la phase 2b).

Un bandeau doit apparaître sur le bon plan, au bon moment, sans heurter les
sous-titres, et sans qu'un nom puisse injecter de balise dans le document ASS.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.captions.ass import dimensions_texte
from app.montage import ffmpeg_ops as ops
from app.montage.schema import Timeline, TimelineClip, TransitionStyle
from app.motion import bandeau
from app.motion.schema import LowerThird, MotionKind, MotionSpec

AISHA = LowerThird(name="Aïcha Dossou", role="Designer graphique, promo 2026")


def _evenements(doc: str) -> list[str]:
    return [l for l in doc.splitlines() if l.startswith("Dialogue:")]


def _secondes(t: str) -> float:
    h, m, s = t.split(":")
    return int(h) * 3600 + int(m) * 60 + float(s)


# ============================================================= Saisie === #
def test_un_bandeau_se_pose_sur_une_image_pas_sur_un_habillage() -> None:
    with pytest.raises(ValidationError, match="image"):
        TimelineClip(motion=MotionSpec(kind=MotionKind.INTRO), duration=2.5,
                     lower_third=AISHA)


def test_un_bandeau_demande_un_plan_assez_long_pour_etre_lu() -> None:
    with pytest.raises(ValidationError, match="1.6"):
        TimelineClip(media_id="m", duration=1.2, lower_third=AISHA)
    assert TimelineClip(media_id="m", duration=2.0, lower_third=AISHA).lower_third


def test_un_nom_est_obligatoire_la_fonction_non() -> None:
    with pytest.raises(ValidationError):
        LowerThird(name="")
    with pytest.raises(ValidationError):
        LowerThird(name="x" * 41)
    assert LowerThird(name="Kofi").role is None


def test_un_bandeau_survit_a_l_enregistrement() -> None:
    tl = Timeline(clips=[TimelineClip(media_id="m", duration=3, lower_third=AISHA)])
    relue = Timeline.model_validate(tl.model_dump(mode="json"))
    assert relue.clips[0].lower_third == AISHA


# ========================================================== Placement === #
def test_avec_sous_titres_le_bandeau_passe_au_dessus() -> None:
    """Le bas du bandeau doit rester au-dessus du haut des sous-titres."""
    for w, h, vertical in ((1080, 1920, True), (1920, 1080, False)):
        taille_st, _ = dimensions_texte(w, h)
        haut_sous_titres = 0.72 * h - 1.3 * taille_st
        bas_bandeau = bandeau.ligne_de_base(vertical=vertical, avec_sous_titres=True) * h
        assert bas_bandeau < haut_sous_titres, f"collision en {w}x{h}"


def test_en_vertical_le_bandeau_reste_hors_de_l_interface_sociale() -> None:
    for st in (True, False):
        assert bandeau.ligne_de_base(vertical=True, avec_sous_titres=st) <= 0.72


# ============================================================ Document === #
def _doc(bandeaux, **kw) -> str:
    opts = dict(w=1080, h=1920, accent="#B8451F", font="DejaVu Sans",
                vertical=True, avec_sous_titres=False)
    opts.update(kw)
    return bandeau.construire(bandeaux, **opts)


def test_le_bandeau_apparait_pendant_son_plan_et_seulement_lui() -> None:
    evts = _evenements(_doc([(4.0, 8.0, AISHA)]))
    assert len(evts) == 3, "barre + nom + fonction attendus"
    for e in evts:
        debut, fin = _secondes(e.split(",")[1]), _secondes(e.split(",")[2])
        assert 4.0 < debut, "Le bandeau apparaît avant son plan (pendant le fondu)."
        assert fin <= 8.0, "Le bandeau déborde sur le plan suivant."


def test_un_long_plan_ne_garde_pas_le_bandeau_indefiniment() -> None:
    evts = _evenements(_doc([(0.0, 30.0, AISHA)]))
    debut, fin = _secondes(evts[0].split(",")[1]), _secondes(evts[0].split(",")[2])
    assert fin - debut <= 5.0 + 1e-6


def test_sans_fonction_le_bandeau_n_a_qu_une_ligne() -> None:
    assert len(_evenements(_doc([(0, 3, LowerThird(name="Kofi"))])) ) == 2


def test_un_nom_ne_peut_pas_injecter_de_balise() -> None:
    piege = LowerThird(name="{\\b1}Kofi", role="{\\fs200}rôle")
    for e in _evenements(_doc([(0, 3, piege)])):
        texte = e.split(",", 9)[9].split("}", 1)[-1]
        assert "\\b1" not in texte and "\\fs200" not in texte


def test_la_couleur_d_accent_de_la_charte_est_appliquee() -> None:
    doc = _doc([(0, 3, AISHA)], accent="#00A6A6")
    assert "&H00A6A600" in doc        # #00A6A6 en ordre ASS (bleu-vert-rouge)


def test_le_bandeau_est_plus_grand_en_vertical() -> None:
    v = _doc([(0, 3, LowerThird(name="Kofi"))], w=1080, h=1920, vertical=True)
    p = _doc([(0, 3, LowerThird(name="Kofi"))], w=1920, h=1080, vertical=False)
    taille = lambda d: int(next(l for l in d.splitlines() if l.startswith("Style: LTNom")).split(",")[2])
    assert taille(v) > taille(p)


def test_la_position_suit_les_fondus() -> None:
    from app.montage.service import _debuts
    tl = Timeline(transition_style=TransitionStyle.DISSOLVE, clips=[
        TimelineClip(media_id="a", duration=3.0),
        TimelineClip(media_id="b", duration=3.0, lower_third=AISHA)])
    assert _debuts(tl)[1] == pytest.approx(3.0 - ops.DISSOLVE)


# ============================================================== Rendu === #
W, H = 360, 640


def _accent_a_gauche(video: Path, t: float, dossier: Path) -> int:
    from PIL import Image
    img = dossier / f"f{t}.png"
    subprocess.run(["ffmpeg", "-y", "-ss", str(t), "-i", str(video), "-frames:v", "1",
                    str(img)], capture_output=True, check=True)
    zone = Image.open(img).convert("RGB").crop((0, int(H * 0.45), W // 4, int(H * 0.75)))
    return sum(1 for r, g, b in zone.getdata() if r > 140 and g < 100 and b < 70)


@pytest.mark.media
async def test_le_bandeau_se_voit_a_l_image_puis_disparait(photo_wide: Path,
                                                         out_dir: Path) -> None:
    plan = out_dir / "plan.mp4"
    await ops.normalize_photo(photo_wide, plan, w=W, h=H, fps=24, duration=4.0)
    mixe = out_dir / "mixe.mp4"
    await ops.mix_tracks(plan, mixe)
    doc = out_dir / "bandeaux.ass"
    doc.write_text(bandeau.construire([(0.0, 4.0, AISHA)], w=W, h=H, accent="#B8451F",
                                      font="DejaVu Sans", vertical=True,
                                      avec_sous_titres=False), encoding="utf-8")
    out = out_dir / "final.mp4"

    await ops.burn_overlays(mixe, out, height=H, ass_paths=[doc],
                            watermark_text="blvckUnlimited")

    assert _accent_a_gauche(out, 0.1, out_dir) == 0, "Le bandeau est là avant son entrée."
    assert _accent_a_gauche(out, 2.0, out_dir) > 15, "La barre d'accent ne se voit pas."
    assert _accent_a_gauche(out, 3.95, out_dir) == 0, "Le bandeau ne sort pas."


@pytest.mark.media
async def test_plusieurs_documents_ass_en_une_passe(photo_wide: Path, out_dir: Path) -> None:
    from app.captions.ass import construire
    from app.captions.schema import CaptionLook, CaptionWord
    plan = out_dir / "plan.mp4"
    await ops.normalize_photo(photo_wide, plan, w=W, h=H, fps=24, duration=3.0)
    b = out_dir / "b.ass"
    b.write_text(bandeau.construire([(0.0, 3.0, AISHA)], w=W, h=H, accent="#B8451F",
                                    font="DejaVu Sans", vertical=True,
                                    avec_sous_titres=True), encoding="utf-8")
    s = out_dir / "s.ass"
    s.write_text(construire([CaptionWord(text="Bonjour", start=0.2, end=2.8)],
                            CaptionLook(), W, H), encoding="utf-8")
    out = out_dir / "o.mp4"
    await ops.burn_overlays(plan, out, height=H, ass_paths=[b, s])
    assert out.exists()


def test_des_documents_ass_dans_des_dossiers_differents_sont_refuses(tmp_path: Path) -> None:
    import asyncio
    (tmp_path / "x").mkdir()
    (tmp_path / "y").mkdir()
    with pytest.raises(ValueError, match="dossier"):
        asyncio.run(ops.burn_overlays(tmp_path / "in.mp4", tmp_path / "out.mp4",
                                      height=H, ass_paths=[tmp_path / "x" / "a.ass",
                                                           tmp_path / "y" / "b.ass"]))
