"""Tri déterministe des photos.

Cette couche doit fonctionner **sans aucune dépendance externe** : c'est le
repli qui garantit qu'un album peut toujours être monté, même sans passerelle
IA (voir `instructions/AI_PROVIDERS.md`).
"""
from __future__ import annotations

from pathlib import Path

from app.curation.analyze import (SHARPNESS_BLUR, analyze_photo,
                                  apply_relative_sharpness, face_focus,
                                  mark_duplicates)
from app.curation.schema import PhotoAnalysis


# ------------------------------------------------------------- Mesures --- #
def test_une_photo_nette_est_retenue(photo_wide: Path) -> None:
    analyse, empreinte = analyze_photo(photo_wide, "m1")
    assert analyse.sharpness > SHARPNESS_BLUR
    assert analyse.keep is True
    assert "flou" not in analyse.issues
    assert empreinte is not None, "Sans empreinte, aucun doublon ne peut être vu."


def test_une_photo_floue_est_ecartee(photo_blurry: Path) -> None:
    """Reproche du premier rendu : « des images floues ont été sélectionnées »."""
    analyse, _ = analyze_photo(photo_blurry, "m2")
    assert "flou" in analyse.issues
    assert analyse.keep is False


def test_une_photo_sombre_est_signalee(photo_dark: Path) -> None:
    analyse, _ = analyze_photo(photo_dark, "m3")
    assert analyse.brightness < 55
    assert "sombre" in analyse.issues


def test_un_fichier_illisible_ne_fait_pas_tomber_le_tri(tmp_path: Path) -> None:
    faux = tmp_path / "pas_une_image.jpg"
    faux.write_bytes(b"ceci n'est pas une image")
    analyse, empreinte = analyze_photo(faux, "m4")
    assert "illisible" in analyse.issues
    assert analyse.keep is False
    assert empreinte is None


def test_une_photo_nette_score_mieux_qu_une_floue(photo_wide: Path,
                                                  photo_blurry: Path) -> None:
    nette, _ = analyze_photo(photo_wide, "a")
    floue, _ = analyze_photo(photo_blurry, "b")
    assert nette.score > floue.score


# --------------------------------------------- Seuil relatif à l'album --- #
def _analyses(sharpnesses: list[float]) -> list[PhotoAnalysis]:
    return [PhotoAnalysis(media_id=f"m{i}", sharpness=s, brightness=128.0,
                          score=50.0, issues=[], keep=True)
            for i, s in enumerate(sharpnesses)]


def test_une_photo_molle_dans_un_album_net_est_ecartee() -> None:
    """Le seuil s'adapte : dans un album très net, une photo deux fois moins
    nette que la médiane n'est pas au niveau, même au-dessus du seuil absolu."""
    analyses = _analyses([400.0, 420.0, 380.0, 90.0])
    apply_relative_sharpness(analyses)

    assert analyses[3].keep is False and "flou" in analyses[3].issues
    for a in analyses[:3]:
        assert a.keep is True, "Une photo nette a été rejetée à tort."


def test_le_seuil_relatif_ne_descend_pas_sous_le_plancher() -> None:
    """Sur un album uniformément peu contrasté (intérieur faiblement éclairé),
    le seuil relatif tomberait très bas : le plancher absolu l'en empêche."""
    analyses = _analyses([100.0, 110.0, 105.0, 95.0])
    apply_relative_sharpness(analyses)

    assert all(a.keep for a in analyses), (
        "Le seuil relatif a rejeté des photos pourtant au-dessus du plancher.")


def test_un_album_trop_court_n_active_pas_le_seuil_relatif() -> None:
    """Sous quatre photos, une médiane n'a pas de sens."""
    analyses = _analyses([400.0, 420.0, 70.0])
    apply_relative_sharpness(analyses)
    assert all(a.keep for a in analyses)


# ------------------------------------------------------------ Doublons --- #
def test_un_quasi_doublon_est_ecarte_et_le_meilleur_conserve() -> None:
    a = PhotoAnalysis(media_id="bonne", score=80.0, sharpness=400.0, keep=True)
    b = PhotoAnalysis(media_id="rafale", score=55.0, sharpness=300.0, keep=True)
    empreinte = 0b1010101010101010101010101010101010101010101010101010101010101010
    voisine = empreinte ^ 0b11          # 2 bits d'écart = quasi-identique

    mark_duplicates([a, b], [empreinte, voisine])

    assert a.keep is True
    assert b.keep is False
    assert b.duplicate_of == "bonne"
    assert "doublon" in b.issues


def test_deux_photos_differentes_ne_sont_pas_des_doublons() -> None:
    a = PhotoAnalysis(media_id="x", score=70.0, keep=True)
    b = PhotoAnalysis(media_id="y", score=70.0, keep=True)
    mark_duplicates([a, b], [0, (1 << 64) - 1])      # 64 bits d'écart
    assert a.keep and b.keep


def test_la_meilleure_prise_de_la_rafale_est_conservee() -> None:
    """L'ordre de passage ne doit pas décider à la place du score."""
    faible = PhotoAnalysis(media_id="faible", score=40.0, keep=True)
    forte = PhotoAnalysis(media_id="forte", score=90.0, keep=True)
    e = 0b1111000011110000111100001111000011110000111100001111000011110000

    mark_duplicates([faible, forte], [e, e])

    assert forte.keep is True, "La meilleure prise a été écartée."
    assert faible.keep is False and faible.duplicate_of == "forte"


# ----------------------------------------------------- Cadrage visages --- #
def test_sans_visage_le_cadrage_reste_centre(photo_wide: Path) -> None:
    assert face_focus(photo_wide) == (0.5, 0.5)


def test_le_point_de_focus_reste_dans_les_bornes(photo_wide: Path,
                                                 photo_tall: Path) -> None:
    """Un cadrage collé au bord est aussi laid qu'un recadrage qui coupe."""
    for p in (photo_wide, photo_tall):
        fx, fy = face_focus(p)
        assert 0.15 <= fx <= 0.85 and 0.15 <= fy <= 0.85


def test_face_focus_ne_leve_pas_sur_un_fichier_invalide(tmp_path: Path) -> None:
    faux = tmp_path / "x.jpg"
    faux.write_bytes(b"rien")
    assert face_focus(faux) == (0.5, 0.5)
