"""Garde-fou d'environnement — le test qui empêche de se mentir.

Deux pannes de production ont été causées par des vérifications faites sur une
version de FFmpeg différente de celle de l'image, puis présentées comme des
preuves. Ce fichier rend cette confusion impossible : hors de l'image de
production, la suite est **rouge**, sauf échappatoire explicite.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

import pytest

from conftest import (PINNED_FFMPEG, ffmpeg_is_aligned, ffmpeg_version,
                      unpinned_allowed)

REPO = Path(__file__).resolve().parents[2]


def test_ffmpeg_est_installe() -> None:
    assert shutil.which("ffmpeg"), "FFmpeg est absent : rien ne peut être monté."
    assert shutil.which("ffprobe"), "ffprobe est absent : rien ne peut être vérifié."


def test_ffmpeg_aligne_sur_la_production() -> None:
    """La suite tourne-t-elle sur la version de FFmpeg de la production ?

    Non → échec délibéré. Ce n'est pas un défaut du code testé, c'est le refus
    de produire une preuve qui n'en est pas une.
    """
    found = ffmpeg_version()
    if ffmpeg_is_aligned():
        return
    message = (
        f"\nFFmpeg {found} installé, mais la production tourne sur "
        f"{PINNED_FFMPEG}.\n"
        "Les comportements diffèrent entre ces versions (c'est l'origine des "
        "pannes audio du 11 décembre 2026).\n"
        "→ Exécutez la suite dans l'image de production : scripts/test-in-image.sh\n"
        "→ Pour une exécution locale indicative seulement : "
        "KORA_ALLOW_UNPINNED_FFMPEG=1 pytest\n"
    )
    if unpinned_allowed():
        pytest.skip(message + "\nÉchappatoire active : résultat INDICATIF, "
                              "pas une preuve pour la production.")
    pytest.fail(message)


def test_libass_est_disponible_pour_les_sous_titres() -> None:
    """Les sous-titres animés sont rendus par libass, via le filtre
    `subtitles`. Une version de FFmpeg compilée sans libass rendrait chaque
    montage sous-titré en échec — c'est ici qu'on veut l'apprendre, pas en
    production."""
    import subprocess

    filtres = subprocess.run(["ffmpeg", "-hide_banner", "-filters"],
                             capture_output=True, text=True).stdout
    noms = {ligne.split()[1] for ligne in filtres.splitlines()
            if len(ligne.split()) > 2}
    assert "subtitles" in noms, (
        "FFmpeg n'a pas le filtre « subtitles » : il est compilé sans libass, "
        "et les sous-titres animés ne peuvent pas être rendus.")


def test_la_version_epinglee_correspond_a_la_base_du_dockerfile() -> None:
    """Si la base de l'image change, la version épinglée doit être revue.

    Sans ce test, quelqu'un peut passer l'image sur une autre Debian et la
    suite continuerait de comparer à l'ancienne version, silencieusement.
    """
    dockerfile = (REPO / "Dockerfile").read_text(encoding="utf-8")
    assert "python:3.11-slim-bookworm" in dockerfile, (
        "La base de l'image de production a changé. Relevez la version de "
        f"FFmpeg de la nouvelle base et mettez à jour PINNED_FFMPEG "
        f"(actuellement {PINNED_FFMPEG}) dans tests/conftest.py."
    )


def test_la_persistance_des_tests_est_isolee() -> None:
    """Les tests ne doivent jamais écrire dans la persistance réelle."""
    from app.db import _db_path
    from app.render.assets import storage_root

    override = os.environ.get("KORA_STORAGE_DIR")
    assert override, "KORA_STORAGE_DIR n'est pas posée : conftest n'a pas joué."

    root = storage_root()
    assert root == Path(override), (
        "storage_root() ignore KORA_STORAGE_DIR — un chemin est codé en dur "
        "quelque part, et les tests pollueraient la persistance réelle.")
    assert _db_path().parent == Path(override), (
        "La base de données ignore KORA_STORAGE_DIR.")
    assert (REPO / "storage") != root
