"""Sous-titres animés (phase 2a).

Trois choses peuvent rater un sous-titre, et chacune a ses tests :

- **le calage** : un mot qui s'allume après avoir été prononcé se voit
  immédiatement, et donne une impression d'amateurisme ;
- **la lisibilité** : trop de mots à la fois, une ligne qui reste à l'écran
  pendant un silence, deux lignes superposées ;
- **la sécurité du texte** : le texte vient de l'utilisateur, il ne doit jamais
  pouvoir injecter de balise dans le document ASS.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from app.captions import ass, timing
from app.captions.schema import (CaptionLook, CaptionSource, CaptionStyle,
                                 CaptionWord)
from app.tchavi import client as tchavi


def _mots(*triplets) -> list[CaptionWord]:
    return [CaptionWord(text=t, start=d, end=f) for t, d, f in triplets]


# ============================================================ Découpage === #
NBSP = "\u00a0"


def test_la_ponctuation_suit_la_typographie_francaise() -> None:
    """« 2026 ! » garde son espace, insécable ; « Bonjour, » n'en prend pas."""
    assert timing.tokens("Bonjour , le monde !") == ["Bonjour,", "le", f"monde{NBSP}!"]
    assert timing.tokens("Prêts ? Partez :") == [f"Prêts{NBSP}?", f"Partez{NBSP}:"]


def test_les_guillemets_enserrent_le_mot_cite() -> None:
    assert timing.tokens("Il a dit « oui » — enfin") == \
        ["Il", "a", "dit", f"«{NBSP}oui{NBSP}»", "enfin"]


def test_un_signe_isole_ne_devient_jamais_un_mot() -> None:
    """Un « ! » seul occuperait du temps et pourrait s'afficher seul en ligne."""
    for t in timing.tokens("Oui ! Non ? « Peut-être » , — fin ."):
        assert any(c.isalnum() for c in t), f"« {t} » est affiché comme un mot."


def test_une_espace_insecable_ne_fausse_pas_la_pause() -> None:
    assert timing.pause_apres(f"monde{NBSP}!") > timing.pause_apres("monde,") > 0
    assert timing.pause_apres(f"oui{NBSP}»") == 0


def test_un_mot_long_pese_plus_qu_un_mot_court() -> None:
    assert timing.syllabes("bienvenue") > timing.syllabes("à")
    assert timing.syllabes("à") == 1


def test_un_nombre_pese_selon_sa_longueur_prononcee() -> None:
    """« 2026 » se dit « deux mille vingt-six » : bien plus qu'une syllabe."""
    assert timing.syllabes("2026") > 3


# ========================================================== Répartition === #
def test_la_repartition_reste_dans_les_bornes_de_la_parole() -> None:
    mots = timing.repartir("Bienvenue au bootcamp de Cotonou.", 0.4, 3.2)
    assert mots[0].start == pytest.approx(0.4)
    assert mots[-1].end == pytest.approx(3.2, abs=0.01)
    assert all(m.end > m.start for m in mots)
    assert all(a.end <= b.start + 1e-6 for a, b in zip(mots, mots[1:])), (
        "Deux mots se chevauchent : ils s'allumeraient en même temps.")


def test_un_mot_long_dure_plus_longtemps() -> None:
    mots = timing.repartir("à extraordinairement", 0.0, 2.0)
    assert (mots[1].end - mots[1].start) > 2 * (mots[0].end - mots[0].start)


def test_une_fin_de_phrase_menage_une_pause() -> None:
    """Après un point, le mot suivant ne doit pas s'allumer immédiatement."""
    mots = timing.repartir("Bonjour. Bienvenue", 0.0, 3.0)
    assert mots[1].start - mots[0].end > 0.2


def test_un_texte_vide_ne_produit_rien() -> None:
    assert timing.repartir("   ", 0.0, 2.0) == []
    assert timing.repartir("Bonjour", 2.0, 2.0) == []


# ========================================================= Regroupement === #
def test_un_groupe_ne_depasse_jamais_le_nombre_de_mots_permis() -> None:
    mots = timing.repartir("un deux trois quatre cinq six sept", 0.0, 4.0)
    groupes = timing.regrouper(mots, max_mots=3)
    assert all(1 <= len(g) <= 3 for g in groupes)
    assert sum(len(g) for g in groupes) == 7, "Un mot a été perdu au regroupement."


def test_un_groupe_ne_franchit_pas_une_fin_de_phrase() -> None:
    mots = timing.repartir("Bonjour. Le monde", 0.0, 3.0)
    groupes = timing.regrouper(mots, max_mots=5)
    assert [m.text for m in groupes[0]] == ["Bonjour."]


def test_un_long_silence_ferme_le_groupe() -> None:
    """Une ligne ne reste jamais affichée pendant que personne ne parle."""
    mots = _mots(("Bonjour", 0.0, 0.5), ("à", 0.6, 0.8), ("vous", 2.5, 2.9))
    groupes = timing.regrouper(mots, max_mots=5)
    assert len(groupes) == 2
    assert groupes[1][0].text == "vous"


def test_un_groupe_respecte_la_largeur_du_cadre() -> None:
    mots = timing.repartir("anticonstitutionnellement extraordinaire", 0.0, 3.0)
    groupes = timing.regrouper(mots, max_mots=5, max_car=20)
    assert len(groupes) == 2


# ============================================================ Alignement === #
def test_l_alignement_garde_l_orthographe_de_l_utilisateur() -> None:
    """La transcription donne le QUAND, jamais le QUOI."""
    transcrits = _mots(("Bienvenue", 0.30, 0.80), ("chez", 0.85, 1.05),
                       ("blacque", 1.10, 1.40), ("unlimited", 1.40, 2.00))
    alignes = timing.aligner("Bienvenue chez blvckUnlimited, Cotonou", transcrits,
                             seuil=0.3)
    assert alignes is not None
    assert [m.text for m in alignes] == ["Bienvenue", "chez", "blvckUnlimited,", "Cotonou"]
    assert alignes[0].start == pytest.approx(0.30)
    assert alignes[1].end == pytest.approx(1.05)


def test_les_mots_non_reconnus_restent_entre_leurs_voisins() -> None:
    transcrits = _mots(("bonjour", 0.0, 0.5), ("cotonou", 2.0, 2.6))
    alignes = timing.aligner("Bonjour blvckUnlimited Cotonou", transcrits, seuil=0.5)
    assert alignes is not None
    milieu = alignes[1]
    assert milieu.text == "blvckUnlimited"
    assert 0.5 <= milieu.start < milieu.end <= 2.0, (
        "Un mot non reconnu a été placé hors de l'intervalle de ses voisins.")


def test_un_alignement_peu_fiable_est_refuse() -> None:
    """Sous le seuil, mieux vaut la répartition proportionnelle qu'un calage faux."""
    transcrits = _mots(("tout", 0.0, 0.3), ("autre", 0.3, 0.6), ("chose", 0.6, 0.9))
    assert timing.aligner("Bienvenue au bootcamp de Cotonou", transcrits) is None


# ======================================================== Passerelle IA === #
def test_les_mots_au_premier_niveau_sont_lus() -> None:
    rep = {"text": "Bonjour à tous",
           "words": [{"word": "Bonjour", "start": 0.1, "end": 0.5},
                     {"word": "à", "start": 0.5, "end": 0.6},
                     {"word": "tous", "start": 0.6, "end": 0.9}]}
    assert tchavi.parse_words(rep) == [("Bonjour", 0.1, 0.5), ("à", 0.5, 0.6),
                                       ("tous", 0.6, 0.9)]


def test_les_mots_ranges_dans_les_segments_sont_lus() -> None:
    rep = {"segments": [{"start": 0.0, "end": 1.0, "text": "Salut",
                         "words": [{"word": "Salut", "start": 0.1, "end": 0.6}]}]}
    assert tchavi.parse_words(rep) == [("Salut", 0.1, 0.6)]


def test_des_segments_sans_mots_sont_repartis() -> None:
    rep = {"segments": [{"start": 2.0, "end": 3.0, "text": "un deux"}]}
    assert tchavi.parse_words(rep) == [("un", 2.0, 2.5), ("deux", 2.5, 3.0)]


def test_une_entree_malformee_est_ignoree_sans_tout_faire_tomber() -> None:
    rep = {"words": [{"word": "ok", "start": 0.0, "end": 0.4},
                     {"word": "", "start": 0.4, "end": 0.5},
                     {"word": "sans_temps"},
                     {"word": "inverse", "start": 2.0, "end": 1.0}]}
    assert tchavi.parse_words(rep) == [("ok", 0.0, 0.4)]


# ================================================================== ASS === #
def test_conversion_de_couleur_vers_l_ordre_ass() -> None:
    """ASS attend bleu-vert-rouge : une erreur ici rend l'accent bleu."""
    assert ass._couleur("#E8432D") == "&H002D43E8"
    assert ass._couleur("#fff") == "&H00FFFFFF"
    assert ass._couleur("pas-une-couleur") == "&H00FFFFFF"


def test_format_des_temps() -> None:
    assert ass._temps(0) == "0:00:00.00"
    assert ass._temps(61.234) == "0:01:01.23"
    assert ass._temps(3725.5) == "1:02:05.50"


def test_un_texte_ne_peut_pas_injecter_de_balise() -> None:
    """Le texte vient de l'utilisateur : `{\\b1}` doit s'afficher, pas s'exécuter."""
    doc = ass.construire(_mots(("{\\b1}piege", 0.0, 1.0)), CaptionLook(), 1080, 1920)
    evenements = [l for l in doc.splitlines() if l.startswith("Dialogue:")]
    assert evenements
    for e in evenements:
        texte = e.split(",", 9)[9]
        assert "\\b1" not in texte, "Une balise utilisateur a été injectée."


def test_le_style_pop_allume_chaque_mot_a_son_tour() -> None:
    mots = _mots(("Bienvenue", 0.0, 0.6), ("au", 0.6, 0.8), ("bootcamp", 0.8, 1.4))
    look = CaptionLook(style=CaptionStyle.POP, accent="#E8432D", max_words=3)
    doc = ass.construire(mots, look, 1080, 1920)
    evenements = [l for l in doc.splitlines() if l.startswith("Dialogue:")]
    assert len(evenements) == 3, "Un événement par mot prononcé est attendu."
    for e in evenements:
        assert "&H002D43E8" in e, "Le mot prononcé n'est pas dans la couleur d'accent."


def test_le_style_simple_affiche_le_groupe_sans_mise_en_valeur() -> None:
    # Groupe court : il tient sur une ligne en 1080 px (« Bienvenue au
    # bootcamp », 21 caractères, serait légitimement coupé en deux).
    mots = _mots(("Salut", 0.0, 0.6), ("à", 0.6, 0.8), ("tous", 0.8, 1.4))
    look = CaptionLook(style=CaptionStyle.SIMPLE, accent="#E8432D", max_words=3)
    doc = ass.construire(mots, look, 1080, 1920)
    evenements = [l for l in doc.splitlines() if l.startswith("Dialogue:")]
    assert len(evenements) == 1
    assert "&H002D43E8" not in evenements[0]


def test_deux_groupes_ne_sont_jamais_affiches_ensemble() -> None:
    mots = timing.repartir(
        "Une phrase assez longue pour faire plusieurs groupes de mots ici", 0.0, 5.0)
    doc = ass.construire(mots, CaptionLook(max_words=2), 1080, 1920)

    def secondes(t: str) -> float:
        h, m, s = t.split(":")
        return int(h) * 3600 + int(m) * 60 + float(s)

    intervalles = [(secondes(e.split(",")[1]), secondes(e.split(",")[2]))
                   for e in doc.splitlines() if e.startswith("Dialogue:")]
    for (d1, f1), (d2, f2) in zip(intervalles, intervalles[1:]):
        assert f1 <= d2 + 0.011, "Deux sous-titres se superposent à l'écran."


def test_le_document_suit_la_resolution_du_rendu() -> None:
    """Un aperçu en 270x480 et un rendu en 1080x1920 doivent se ressembler."""
    final = ass.construire(_mots(("x", 0, 1)), CaptionLook(), 1080, 1920)
    apercu = ass.construire(_mots(("x", 0, 1)), CaptionLook(), 270, 480)
    assert "PlayResX: 1080" in final and "PlayResY: 1920" in final
    assert "PlayResX: 270" in apercu
    t_final, _ = ass.dimensions_texte(1080, 1920)
    t_apercu, _ = ass.dimensions_texte(270, 480)
    assert t_final / t_apercu == pytest.approx(4.0, rel=0.1)


def test_les_sous_titres_restent_au_dessus_de_l_interface_sociale() -> None:
    """Le cinquième inférieur d'un écran vertical est masqué par l'interface
    des applications (légende, boutons)."""
    doc = ass.construire(_mots(("x", 0, 1)), CaptionLook(), 1080, 1920)
    style = next(l for l in doc.splitlines() if l.startswith("Style:"))
    marge_bas = int(style.split(",")[-2])
    assert marge_bas >= 1920 * 0.2


# ================================================================ Charte === #
def test_la_charte_impose_l_accent_et_la_police_jamais_la_couleur_du_texte(
        monkeypatch) -> None:
    from app.captions import service as captions
    from app.identity import charters

    class _Charte:
        id = "c1"
        palette = {"accent": "#1E90FF", "fg": "#222222"}
        font = "Montserrat"
        font_file = None          # police système, pas de fichier envoyé
        font_weight = None

    monkeypatch.setattr(charters, "get_charte", lambda cid: _Charte())
    look = captions.look_depuis_charte("c1", CaptionLook())

    assert look.accent == "#1E90FF"
    assert look.font == "Montserrat"
    assert look.color == "#FFFFFF", (
        "La couleur de texte de la charte a remplacé le blanc : les sous-titres "
        "deviendraient illisibles sur certaines images.")


def test_sans_charte_le_look_par_defaut_est_conserve() -> None:
    from app.captions import service as captions
    base = CaptionLook()
    assert captions.look_depuis_charte(None, base) == base
    assert captions.look_depuis_charte("inexistante", base) == base


# ===================================================== Sources de calage === #
async def test_avec_la_passerelle_le_texte_connu_est_cale_sur_la_transcription(
        tmp_path: Path, monkeypatch) -> None:
    from app.captions import service as captions

    voix = tmp_path / "voix.wav"
    voix.write_bytes(b"x")

    async def _transcrire(audio, travail):
        return _mots(("bienvenue", 0.30, 0.90), ("a", 0.95, 1.05),
                     ("cotonou", 1.10, 1.70))

    monkeypatch.setattr(tchavi, "is_configured", lambda: True)
    monkeypatch.setattr(captions, "_transcrire", _transcrire)

    res = await captions.pour_narration("Bienvenue à Cotonou", voix, tmp_path)

    assert res.source is CaptionSource.TRANSCRIPTION
    assert [m.text for m in res.words] == ["Bienvenue", "à", "Cotonou"]
    assert res.words[0].start == pytest.approx(0.30)


async def test_une_passerelle_en_panne_retombe_sur_le_calage_gratuit(
        tmp_path: Path, monkeypatch) -> None:
    from app.captions import service as captions

    voix = tmp_path / "voix.wav"
    subprocess.run(["ffmpeg", "-y", "-f", "lavfi", "-i",
                    "sine=frequency=300:duration=2", str(voix)],
                   capture_output=True, check=True)

    async def _panne(audio, travail):
        raise RuntimeError("503 Service Unavailable")

    monkeypatch.setattr(tchavi, "is_configured", lambda: True)
    monkeypatch.setattr(captions, "_transcrire", _panne)

    res = await captions.pour_narration("Bienvenue à Cotonou", voix, tmp_path)

    assert res.source is CaptionSource.PROPORTIONAL, (
        "Une panne de la passerelle a privé la vidéo de sous-titres.")
    assert len(res.words) == 3


async def test_sans_voix_les_sous_titres_sont_ignores_avec_explication(
        tmp_path: Path) -> None:
    from app.captions import service as captions
    res = await captions.pour_narration("Bonjour", None, tmp_path)
    assert not res.words
    assert res.notice and "voix off" in res.notice


async def test_la_parole_des_rushes_exige_la_passerelle(tmp_path: Path,
                                                        monkeypatch) -> None:
    from app.captions import service as captions
    monkeypatch.setattr(tchavi, "is_configured", lambda: False)
    res = await captions.pour_audio(tmp_path / "x.mp4", tmp_path)
    assert not res.words
    assert res.notice and "passerelle" in res.notice
