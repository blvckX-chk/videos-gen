"""Cache des plans normalisés.

Le risque de ce cache n'est pas de rater une occasion de réutiliser un plan :
c'est d'en resservir un qui ne correspond plus à ce que l'utilisateur a
demandé. Un plan périmé livré comme neuf est bien pire que pas de cache du
tout, et ne se voit qu'à l'œil, sur la vidéo finale.

L'essentiel des tests porte donc sur la clé : tout paramètre qui change le
contenu d'un plan doit changer sa clé.
"""
from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from app.montage import cache


@pytest.fixture(autouse=True)
def cache_isole(tmp_path: Path, monkeypatch) -> Path:
    """Chaque test travaille dans un cache vide qui lui est propre.

    Sans cela, ces tests voyaient les plans laissés par les autres fichiers de
    la suite : un nettoyage plafonné à quelques octets devait alors tout vider,
    et un test qui vide le cache pour « partir de zéro » effaçait ce dont un
    test suivant avait besoin. Défaut révélé par l'arrivée de l'habillage, dont
    les tests remplissent le cache juste avant ceux-ci.
    """
    dossier = tmp_path / "cache"
    dossier.mkdir()
    monkeypatch.setattr(cache, "cache_dir", lambda: dossier)
    return dossier


@pytest.fixture
def source(tmp_path: Path) -> Path:
    p = tmp_path / "photo.jpg"
    p.write_bytes(b"contenu de depart")
    return p


def _params(**surcharges) -> dict:
    base = dict(kind="photo", duration=2.5, in_point=0.0, text=None,
                ken_burns=False, fade_in=False, fit="blur",
                w=1080, h=1920, fps=30, focus=(0.5, 0.5), fast=False)
    base.update(surcharges)
    return base


# ------------------------------------------------------------- La clé --- #
def test_les_memes_parametres_donnent_la_meme_cle(source: Path) -> None:
    assert cache.clip_key(source, **_params()) == cache.clip_key(source, **_params())


@pytest.mark.parametrize("champ,valeur", [
    ("duration", 3.0),
    ("in_point", 1.0),
    ("text", "Jour 1"),
    ("ken_burns", True),
    ("fade_in", True),
    ("fit", "cover"),
    ("w", 720),
    ("h", 1280),
    ("fps", 24),
    ("focus", (0.3, 0.6)),
    ("fast", True),
    ("kind", "video"),
])
def test_chaque_parametre_change_la_cle(source: Path, champ: str, valeur) -> None:
    """Un seul oubli ici ferait resservir un plan qui ne correspond plus."""
    assert cache.clip_key(source, **_params()) != \
        cache.clip_key(source, **_params(**{champ: valeur})), (
        f"Le paramètre « {champ} » n'entre pas dans la clé : un plan périmé "
        "sera resservi.")


def test_modifier_le_fichier_source_change_la_cle(source: Path) -> None:
    """Réimporter une photo corrigée doit invalider le plan en cache."""
    avant = cache.clip_key(source, **_params())
    time.sleep(0.01)
    source.write_bytes(b"contenu different et plus long")
    assert cache.clip_key(source, **_params()) != avant


def test_une_source_absente_ne_fait_jamais_de_reutilisation(tmp_path: Path) -> None:
    """Sans source lisible, deux clés successives doivent différer."""
    manquant = tmp_path / "absent.jpg"
    a = cache.clip_key(manquant, **_params())
    b = cache.clip_key(manquant, **_params())
    assert a != b


def test_changer_la_version_du_moteur_invalide_tout(source: Path,
                                                    monkeypatch) -> None:
    """Quand le moteur change, les plans produits par l'ancien doivent partir.

    Sans cela, un correctif du moteur resterait invisible sur les montages
    déjà rendus — exactement le genre de bug qu'on ne comprend pas.
    """
    avant = cache.clip_key(source, **_params())
    monkeypatch.setattr(cache, "ENGINE_VERSION", cache.ENGINE_VERSION + 1)
    assert cache.clip_key(source, **_params()) != avant


# --------------------------------------------------------- Rangement --- #
def test_ranger_puis_retrouver_un_plan(tmp_path: Path) -> None:
    produit = tmp_path / "plan.mp4"
    produit.write_bytes(b"x" * 1000)

    range_ = cache.store("cle-de-test", produit)

    assert range_.exists()
    assert not produit.exists(), "Le plan doit être déplacé, pas copié."
    assert cache.lookup("cle-de-test") == range_
    assert range_.read_bytes() == b"x" * 1000


def test_une_cle_inconnue_ne_rend_rien() -> None:
    assert cache.lookup("cle-qui-n-existe-pas") is None


def test_un_fichier_vide_n_est_pas_considere_comme_un_plan() -> None:
    """Un rendu interrompu peut laisser un fichier de taille nulle."""
    cache.path_for("cle-vide").write_bytes(b"")
    assert cache.lookup("cle-vide") is None


# --------------------------------------------------------- Nettoyage --- #
def test_le_nettoyage_supprime_les_plans_les_moins_recents(tmp_path: Path) -> None:
    """Au-delà du plafond, les plus anciennement utilisés partent d'abord."""
    for nom in ("vieux", "moyen", "recent"):
        p = tmp_path / f"{nom}.mp4"
        p.write_bytes(b"y" * 1000)
        cache.store(nom, p)

    maintenant = time.time()
    os.utime(cache.path_for("vieux"), (maintenant - 3000, maintenant))
    os.utime(cache.path_for("moyen"), (maintenant - 2000, maintenant))
    os.utime(cache.path_for("recent"), (maintenant - 10, maintenant))

    # Plafond à 2 500 octets : un seul des trois plans doit partir.
    cache.sweep(max_bytes=2500)

    assert cache.lookup("vieux") is None, "Le plan le plus ancien aurait dû partir."
    assert cache.lookup("recent") is not None, "Le plan récent a été supprimé."


def test_le_nettoyage_supprime_les_plans_perimes(tmp_path: Path) -> None:
    p = tmp_path / "ancien.mp4"
    p.write_bytes(b"z" * 10)
    cache.store("perime", p)
    vieux = time.time() - 30 * 86400
    os.utime(cache.path_for("perime"), (vieux, vieux))

    cache.sweep(max_bytes=10 ** 9, max_age_days=14)

    assert cache.lookup("perime") is None


def test_le_nettoyage_laisse_les_plans_utiles(tmp_path: Path) -> None:
    p = tmp_path / "utile.mp4"
    p.write_bytes(b"w" * 100)
    cache.store("utile", p)

    cache.sweep(max_bytes=10 ** 9)

    assert cache.lookup("utile") is not None


def test_le_nettoyage_ramasse_les_fichiers_abandonnes() -> None:
    """Un rendu interrompu laisse des fichiers .part : ils doivent partir."""
    abandonne = cache.cache_dir() / "quelquechose.12345.part"
    abandonne.write_bytes(b"incomplet")
    vieux = time.time() - 7200
    os.utime(abandonne, (vieux, vieux))

    cache.sweep(max_bytes=10 ** 9)

    assert not abandonne.exists()


# ------------------------------------ Verrou : moteur et version du cache --- #
#: Empreinte du moteur de normalisation pour ENGINE_VERSION = 1.
#: Elle ne se met pas à jour toute seule : c'est tout l'intérêt.
EMPREINTE_MOTEUR = {
    1: "856e5897d23d7b7c7d10a3ef9a49db8bb8e4d5e18c4bba1eb29523edeaff674a",
    2: "4e07c9ee7a102b61fe6be7fab034f5a2f4d721725e578331a0fae312e7098b9c",
}


def test_modifier_le_moteur_oblige_a_changer_la_version_du_cache() -> None:
    """Le garde-fou le plus important de ce cache.

    Si la sortie de la normalisation change (un filtre, l'encodage, le cadrage)
    sans que `ENGINE_VERSION` soit incrémentée, les plans produits par l'ancien
    moteur continuent d'être resservis. Le correctif semble alors sans effet
    sur les montages déjà rendus, et c'est le genre de bug qu'on ne comprend
    pas et qu'on cherche ailleurs pendant des heures.

    Quand ce test échoue, ce n'est pas lui qu'il faut corriger : incrémentez
    `cache.ENGINE_VERSION`, puis inscrivez ici l'empreinte de la nouvelle
    version — l'échec vous donne les deux valeurs.
    """
    import hashlib
    import inspect

    from app.montage import ffmpeg_ops as ops

    parties = [inspect.getsource(f) for f in (
        ops._frame_filter, ops._ken_burns_filter, ops._title_filter,
        ops.normalize_photo, ops.normalize_video, ops.ensure_audio)]
    parties += [repr(ops._VENC), repr(ops._VENC_FAST), repr(ops._AENC),
                repr(ops._MUX)]
    empreinte = hashlib.sha256("".join(parties).encode("utf-8")).hexdigest()

    attendue = EMPREINTE_MOTEUR.get(cache.ENGINE_VERSION)
    assert attendue is not None, (
        f"ENGINE_VERSION = {cache.ENGINE_VERSION} n'a pas d'empreinte "
        f"enregistrée. Ajoutez : {cache.ENGINE_VERSION}: \"{empreinte}\"")
    assert empreinte == attendue, (
        "Le moteur de normalisation a changé mais ENGINE_VERSION est restée à "
        f"{cache.ENGINE_VERSION} : les plans de l'ancien moteur seront "
        "resservis.\n"
        f"  → passez ENGINE_VERSION à {cache.ENGINE_VERSION + 1}\n"
        f"  → ajoutez {cache.ENGINE_VERSION + 1}: \"{empreinte}\" à "
        "EMPREINTE_MOTEUR")


def test_les_statistiques_refletent_le_contenu(tmp_path: Path) -> None:
    cache.sweep(max_bytes=0, max_age_days=0)        # on part d'un cache vide
    p = tmp_path / "compte.mp4"
    p.write_bytes(b"a" * 500)
    cache.store("compte", p)

    s = cache.stats()

    assert s["clips"] == 1
    assert s["bytes"] == 500
    assert s["max_bytes"] > 0
