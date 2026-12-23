"""Habillage de marque (phase 2b) : intro, outro, cartons de titre, chiffres clés.

Trois familles de garanties :
- le contenu : un élément mal rempli est refusé à la saisie, pas à l'image ;
- la marque : la charte pilote couleurs, police, nom et logo — et un logo ne
  peut jamais faire sortir le serveur de ses dossiers ;
- le montage : un élément d'habillage se comporte comme un plan ordinaire
  (encodage, son, cache) et les sous-titres ne viennent pas l'écraser.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.montage import cache
from app.montage import ffmpeg_ops as ops
from app.montage.schema import (Timeline, TimelineClip, TransitionStyle,
                                VideoFormat)
from app.motion import render as motion
from app.motion.schema import MotionKind, MotionSpec


# ============================================================ Contenu === #
def test_un_carton_de_titre_exige_un_titre() -> None:
    with pytest.raises(ValidationError, match="titre"):
        MotionSpec(kind=MotionKind.TITLE, kicker="Jour 1")


def test_un_chiffre_cle_exige_une_valeur_et_un_libelle() -> None:
    with pytest.raises(ValidationError, match="valeur"):
        MotionSpec(kind=MotionKind.FIGURE, label="participants")
    with pytest.raises(ValidationError, match="libellé"):
        MotionSpec(kind=MotionKind.FIGURE, value=1250)


def test_un_texte_trop_long_est_refuse_a_la_saisie() -> None:
    """Un texte trop long casse la composition : mieux vaut le refuser avant."""
    with pytest.raises(ValidationError):
        MotionSpec(kind=MotionKind.TITLE, title="x" * 61)
    with pytest.raises(ValidationError, match="40"):
        MotionSpec(kind=MotionKind.OUTRO, lines=["x" * 41])
    with pytest.raises(ValidationError):
        MotionSpec(kind=MotionKind.OUTRO, lines=["a", "b", "c", "d"])


def test_un_plan_porte_un_media_ou_un_habillage_jamais_les_deux() -> None:
    intro = MotionSpec(kind=MotionKind.INTRO)
    with pytest.raises(ValidationError, match="exactement"):
        TimelineClip(media_id="m1", motion=intro, duration=2.5)
    with pytest.raises(ValidationError, match="exactement"):
        TimelineClip(duration=2.5)
    assert TimelineClip(motion=intro, duration=2.5).motion is not None
    assert TimelineClip(media_id="m1").media_id == "m1"


def test_un_habillage_trop_court_est_refuse() -> None:
    """En dessous du plancher, la chorégraphie n'a pas le temps de se poser."""
    with pytest.raises(ValidationError, match="au moins"):
        TimelineClip(motion=MotionSpec(kind=MotionKind.INTRO), duration=0.8)


def test_les_donnees_transmises_dependent_du_type() -> None:
    figure = MotionSpec(kind=MotionKind.FIGURE, value=1250, prefix="+",
                        label="participants", decimals=0)
    assert figure.data() == {"value": 1250, "prefix": "+", "suffix": None,
                             "label": "participants", "decimals": 0}
    outro = MotionSpec(kind=MotionKind.OUTRO, title="Rejoignez-nous",
                       lines=["site.com", "  ", "@compte"])
    assert outro.data()["lines"] == ["site.com", "@compte"], (
        "Une ligne vide occuperait de la place à l'écran.")


def test_une_timeline_avec_habillage_survit_a_l_enregistrement() -> None:
    """Le JSON d'une timeline doit se relire à l'identique (persistance)."""
    tl = Timeline(clips=[
        TimelineClip(motion=MotionSpec(kind=MotionKind.INTRO, subtitle="Accroche"),
                     duration=2.5),
        TimelineClip(media_id="m1", duration=2.0),
    ])
    relue = Timeline.model_validate(tl.model_dump(mode="json"))
    assert relue.clips[0].motion.kind is MotionKind.INTRO
    assert relue.clips[0].motion.subtitle == "Accroche"
    assert relue.clips[1].media_id == "m1"


# ============================================================= Marque === #
def test_la_charte_pilote_le_theme(monkeypatch) -> None:
    from app.identity import charters

    class _Charte:
        name = "Studio Lagune"
        palette = {"bg1": "#101820", "bg2": "#1B2A38", "fg": "#F2F2F2",
                   "muted": "#8899AA", "accent": "#00A6A6", "accent2": "#FFB000"}
        font = "Montserrat"
        logo_url = None
        id = "c1"
        font_file = None
        font_weight = None

    monkeypatch.setattr(charters, "get_charte", lambda cid: _Charte())
    theme = motion.theme_pour("c1")

    assert theme["bg"] == "#101820", "La clé bg1 de la charte n'est pas reprise."
    assert theme["accent"] == "#00A6A6"
    assert theme["font"] == "Montserrat"
    assert theme["brandName"] == "Studio Lagune"
    assert "logo" not in theme


def test_une_charte_incomplete_ne_casse_pas_le_theme(monkeypatch) -> None:
    """Seules les clés présentes remplacent celles du thème par défaut."""
    from app.identity import charters

    class _Charte:
        name = "Minimal"
        palette = {"accent": "#FF0000", "fg": "pas-une-couleur"}
        font = None
        logo_url = None

    monkeypatch.setattr(charters, "get_charte", lambda cid: _Charte())
    theme = motion.theme_pour("c1")
    assert theme == {"accent": "#FF0000", "brandName": "Minimal"}


def test_sans_charte_le_theme_kora_s_applique() -> None:
    assert motion.theme_pour(None) == {}
    assert motion.theme_pour("inexistante") == {}


def test_un_logo_local_est_lu_en_data_url() -> None:
    from app.render.assets import storage_root
    dossier = storage_root() / "design"
    dossier.mkdir(parents=True, exist_ok=True)
    (dossier / "logo-test.png").write_bytes(b"\x89PNG\r\n\x1a\nfaux")

    uri = motion._logo_data_uri("/design/logo-test.png")

    assert uri is not None and uri.startswith("data:image/png;base64,")


@pytest.mark.parametrize("url", [
    "/design/../../../etc/passwd",          # sortie du dossier
    "/design/../kora.db",                   # la base elle-même
    "https://exemple.com/logo.png",         # jamais de téléchargement distant
    "http://127.0.0.1:8000/media/x.png",    # ni de requête vers le serveur interne
    "/renders/video.mp4",                   # dossier non autorisé
    "/design/inexistant.png",
    "",
    None,
])
def test_un_logo_ne_peut_pas_faire_sortir_le_serveur_de_ses_dossiers(url) -> None:
    """Une charte fournit une URL de logo : elle ne doit jamais permettre de
    lire un fichier arbitraire, ni d'envoyer le serveur vers une adresse."""
    assert motion._logo_data_uri(url) is None


def test_un_logo_d_un_format_non_image_est_refuse() -> None:
    from app.render.assets import storage_root
    dossier = storage_root() / "design"
    dossier.mkdir(parents=True, exist_ok=True)
    (dossier / "script.js").write_text("alert(1)")
    assert motion._logo_data_uri("/design/script.js") is None


# ============================================================== Cache === #
def test_la_cle_suit_le_contenu_et_le_code_des_composants(monkeypatch) -> None:
    props = {"kind": "intro", "data": {"subtitle": "A"}, "width": 270}
    assert motion.cle(props) == motion.cle(dict(props))
    assert motion.cle(props) != motion.cle({**props, "data": {"subtitle": "B"}})
    assert motion.cle(props) != motion.cle({**props, "width": 1080})

    avant = motion.cle(props)
    monkeypatch.setattr(motion, "empreinte_composants", lambda: "autre-code")
    assert motion.cle(props) != avant, (
        "Modifier un composant Remotion doit invalider ses rendus en cache.")


def test_relire_le_cache_ne_modifie_pas_la_date_de_modification(tmp_path: Path) -> None:
    """Régression du 23 décembre 2026.

    `lookup()` réécrivait la date de modification en secondes flottantes, ce
    qui lui faisait perdre ses nanosecondes. Or elle entre dans la clé des
    plans dérivés d'une entrée du cache : les éléments d'habillage n'étaient
    JAMAIS repris, et chaque aperçu les renormalisait.
    """
    produit = tmp_path / "plan.mp4"
    produit.write_bytes(b"x" * 100)
    chemin = cache.store("cle-mtime", produit)
    avant = chemin.stat().st_mtime_ns

    time.sleep(0.01)
    cache.lookup("cle-mtime")
    cache.lookup("cle-mtime")

    assert chemin.stat().st_mtime_ns == avant, (
        "Relire le cache a modifié la date de modification : la clé des plans "
        "dérivés change à chaque lecture.")
    assert cache.clip_key(chemin, a=1) == cache.clip_key(chemin, a=1)


# ====================================================== Position des plans === #
def test_sans_fondu_les_plans_se_suivent_bout_a_bout() -> None:
    assert ops.debuts_des_plans([2.0, 3.0, 1.5], fondu=False) == [0.0, 2.0, 5.0]


def test_avec_fondu_chaque_plan_chevauche_le_precedent() -> None:
    debuts = ops.debuts_des_plans([2.5, 2.5, 2.6], fondu=True)
    assert debuts == [0.0, pytest.approx(2.05), pytest.approx(4.1)]


def test_un_plan_court_reduit_son_fondu() -> None:
    """Le fondu ne dépasse jamais la moitié du plus court des deux plans."""
    debuts = ops.debuts_des_plans([2.0, 0.6], fondu=True)
    assert debuts[1] == pytest.approx(2.0 - 0.3)


def test_les_intervalles_d_habillage_suivent_les_fondus() -> None:
    from app.montage.service import _intervalles_habillage
    tl = Timeline(transition_style=TransitionStyle.VARIED, clips=[
        TimelineClip(motion=MotionSpec(kind=MotionKind.INTRO), duration=2.5),
        TimelineClip(media_id="a", duration=2.5),
        TimelineClip(motion=MotionSpec(kind=MotionKind.FIGURE, value=1, label="x"),
                     duration=2.6),
    ])
    intervalles = _intervalles_habillage(tl)
    assert intervalles[0] == (0.0, 2.5)
    assert intervalles[1][0] == pytest.approx(4.1)
    assert intervalles[1][1] == pytest.approx(6.7)


@pytest.mark.media
async def test_la_position_calculee_correspond_a_l_assemblage_reel(
        photo_wide: Path, out_dir: Path) -> None:
    """Deux formules qui divergeraient masqueraient les sous-titres au mauvais
    instant : on confronte le calcul à un vrai assemblage."""
    from conftest import duration
    durees = [1.5, 2.0, 1.2, 1.8]
    parts = []
    for i, dur in enumerate(durees):
        p = out_dir / f"p{i}.mp4"
        await ops.normalize_photo(photo_wide, p, w=360, h=640, fps=24, duration=dur)
        parts.append(p)
    out = out_dir / "assemble.mp4"
    await ops.concat_dissolve(parts, durees, out, fps=24)

    debuts = ops.debuts_des_plans(durees, fondu=True)
    assert debuts[-1] + durees[-1] == pytest.approx(duration(out), abs=0.12)


# ================================================== Sous-titres masqués === #
async def test_les_sous_titres_s_effacent_pendant_un_element_d_habillage(
        tmp_path: Path, monkeypatch) -> None:
    from app.captions.schema import CaptionResult, CaptionSource, CaptionWord
    from app.captions import service as captions
    from app.montage.schema import MontageJob
    from app.montage.service import _preparer_sous_titres

    async def _mots(texte, voix, travail):
        # Un mot sur la photo (0,5 s), un sur le chiffre clé (3,0 s).
        return CaptionResult(source=CaptionSource.PROPORTIONAL, words=[
            CaptionWord(text="Photo", start=0.4, end=0.8),
            CaptionWord(text="Carton", start=2.9, end=3.3)])

    monkeypatch.setattr(captions, "pour_narration", _mots)
    tl = Timeline(narration="Photo Carton", captions=True,
                  transition_style=TransitionStyle.CUT, clips=[
                      TimelineClip(media_id="a", duration=2.0),
                      TimelineClip(motion=MotionSpec(kind=MotionKind.FIGURE,
                                                     value=5, label="x"),
                                   duration=2.5)])
    job = MontageJob(timeline_id=tl.id)
    voix = tmp_path / "voix.wav"
    voix.write_bytes(b"x")

    ass = await _preparer_sous_titres(job, tl, voice_path=voix, bed=voix,
                                      work=tmp_path, w=1080, h=1920)

    texte = ass.read_text(encoding="utf-8")
    assert "Photo" in texte
    assert "Carton" not in texte, (
        "Un sous-titre s'affiche par-dessus un élément d'habillage.")
    assert not job.notices


# ============================================================= Rendu === #
# Pas de saut conditionnel : dans l'image de production, un Remotion
# inutilisable est un défaut de construction, et il doit faire échouer la CI.
@pytest.mark.media
@pytest.mark.slow
@pytest.mark.parametrize("spec", [
    MotionSpec(kind=MotionKind.INTRO, title="Bootcamp 2026", subtitle="Accroche"),
    MotionSpec(kind=MotionKind.OUTRO, title="Rejoignez-nous", lines=["site.com"]),
    MotionSpec(kind=MotionKind.TITLE, kicker="Jour 1", title="Les fondations"),
    MotionSpec(kind=MotionKind.FIGURE, value=1250, prefix="+", label="participants"),
], ids=lambda s: s.kind.value)
async def test_chaque_element_se_rend_au_bon_cadre_et_a_la_bonne_duree(
        spec: MotionSpec, tmp_path: Path) -> None:
    from conftest import dimensions, duration
    assert motion.disponible(), (
        "Remotion n'est pas utilisable ici : dans l'image de production, c'est "
        "un défaut de construction, pas un test à ignorer.")

    chemin, repris = await motion.rendre(spec, charte_id=None, format="9:16",
                                         w=270, h=480, fps=15, duree=2.0,
                                         travail=tmp_path)

    assert chemin.exists() and not repris
    assert dimensions(chemin) == (270, 480)
    assert duration(chemin) == pytest.approx(2.0, abs=0.1)


@pytest.mark.media
@pytest.mark.slow
async def test_un_element_deja_rendu_est_repris_du_cache(tmp_path: Path) -> None:
    spec = MotionSpec(kind=MotionKind.TITLE, title="Repris du cache")
    premier, repris1 = await motion.rendre(spec, charte_id=None, format="9:16",
                                           w=270, h=480, fps=15, duree=2.0,
                                           travail=tmp_path)
    second, repris2 = await motion.rendre(spec, charte_id=None, format="9:16",
                                          w=270, h=480, fps=15, duree=2.0,
                                          travail=tmp_path)
    assert not repris1 and repris2
    assert premier == second


@pytest.mark.media
@pytest.mark.slow
async def test_un_element_rendu_n_est_pas_une_image_vide(tmp_path: Path) -> None:
    """Un rendu peut « réussir » en livrant un cadre noir (police manquante,
    composant planté). L'intro posée doit montrer du texte et l'accent."""
    import subprocess

    from PIL import Image

    spec = MotionSpec(kind=MotionKind.INTRO, title="Bootcamp", subtitle="Accroche")
    chemin, _ = await motion.rendre(spec, charte_id=None, format="9:16",
                                    w=270, h=480, fps=15, duree=2.5,
                                    travail=tmp_path)
    image = tmp_path / "pose.png"
    subprocess.run(["ffmpeg", "-y", "-ss", "1.4", "-i", str(chemin),
                    "-frames:v", "1", str(image)], capture_output=True, check=True)
    pixels = list(Image.open(image).convert("RGB").getdata())

    clairs = sum(1 for r, g, b in pixels if r > 200 and g > 200 and b > 190)
    accent = sum(1 for r, g, b in pixels if r > 140 and g < 100 and b < 70)
    assert clairs > 300, "Pas de texte visible : le rendu est vide."
    assert accent > 30, "L'accent de marque n'apparaît pas."


# ================================================== Montage complet === #
@pytest.mark.media
@pytest.mark.slow
async def test_un_montage_avec_habillage_reprend_tous_ses_plans(photo_wide: Path) -> None:
    """Le second aperçu d'un montage inchangé ne recalcule rien — habillage
    compris. C'est la régression du cache constatée le 23 décembre."""
    from app.media import service as media_service
    from app.montage.schema import MontageJob, MontageJobStatus, RenderQuality
    from app.montage.service import run_montage

    m = media_service.import_file(photo_wide, name="photo")
    tl = Timeline(format=VideoFormat.VERTICAL, fps=24, role="admin", clips=[
        TimelineClip(motion=MotionSpec(kind=MotionKind.INTRO, subtitle="Accroche"),
                     duration=2.0),
        TimelineClip(media_id=m.id, duration=1.5),
        TimelineClip(motion=MotionSpec(kind=MotionKind.OUTRO, lines=["site.com"]),
                     duration=2.0),
    ])

    premier = MontageJob(timeline_id=tl.id)
    await run_montage(premier, tl, RenderQuality.PREVIEW)
    second = MontageJob(timeline_id=tl.id)
    await run_montage(second, tl, RenderQuality.PREVIEW)

    assert premier.status == MontageJobStatus.SUCCEEDED, f"Échec : {premier.error}"
    assert second.status == MontageJobStatus.SUCCEEDED, f"Échec : {second.error}"
    assert second.clips_reused == second.clips_total == 3, (
        f"{second.clips_reused}/3 plans repris : l'habillage est recalculé à "
        "chaque aperçu.")
