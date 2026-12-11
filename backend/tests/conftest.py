"""Socle de la suite de tests KORA.

Deux responsabilités, et elles comptent autant l'une que l'autre :

1. **Isoler la persistance.** `KORA_STORAGE_DIR` est posée AVANT tout import de
   l'application, pour que les tests n'écrivent jamais dans la persistance
   réelle. Elle est posée ici, à l'import de ce fichier, parce que pytest
   importe conftest avant les modules de test.

2. **Dire la vérité sur l'environnement.** La version de FFmpeg installée est
   relevée et comparée à celle de l'image de production. Tout écart est
   signalé, parce qu'un test média passé sur une autre version ne prouve rien
   (voir `instructions/MEDIA_PIPELINE.md`, section « écart d'environnement »).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

import pytest

# --- 1) Isolation de la persistance, avant tout import de l'application --- #
_STORAGE = Path(tempfile.mkdtemp(prefix="kora-tests-storage-"))
os.environ["KORA_STORAGE_DIR"] = str(_STORAGE)
# Mode production par défaut dans les tests : un secret est configuré, donc
# aucun rôle admin implicite. Les tests qui veulent le mode dev le vident.
os.environ.setdefault("ADMIN_SECRET", "secret-de-test")


# --------------------------------- 2) Alignement de l'environnement ------- #
#: Version de FFmpeg de l'image de production.
#: L'image est bâtie sur `python:3.11-slim-bookworm`, dont le dépôt Debian 12
#: fournit FFmpeg 5.1.x. **À mettre à jour en même temps que la base du
#: Dockerfile**, jamais pour faire passer un test local.
PINNED_FFMPEG = "5.1"


def ffmpeg_version() -> str | None:
    """Version de FFmpeg installée, au format « majeur.mineur »."""
    exe = shutil.which("ffmpeg")
    if not exe:
        return None
    out = subprocess.run([exe, "-version"], capture_output=True, text=True).stdout
    m = re.search(r"ffmpeg version n?(\d+)\.(\d+)", out)
    return f"{m.group(1)}.{m.group(2)}" if m else None


def ffmpeg_is_aligned() -> bool:
    return ffmpeg_version() == PINNED_FFMPEG


def unpinned_allowed() -> bool:
    """Échappatoire explicite : exécuter malgré un écart de version.

    Volontairement pénible à activer. Un résultat obtenu ainsi est une
    indication, pas une preuve, et ne doit jamais être présenté comme telle.
    """
    return os.environ.get("KORA_ALLOW_UNPINNED_FFMPEG") == "1"


@pytest.fixture(scope="session", autouse=True)
def _report_environment(request) -> None:
    """Imprime l'environnement réel en tête de rapport, et le rappelle à la fin
    si la suite a tourné sur une version non alignée."""
    version = ffmpeg_version() or "absent"
    aligned = ffmpeg_is_aligned()
    banner = (f"FFmpeg {version} — "
              f"{'aligné sur la production' if aligned else f'PRODUCTION = {PINNED_FFMPEG}'}")
    reporter = request.config.pluginmanager.get_plugin("terminalreporter")
    if reporter is not None:
        reporter.write_line(f"[KORA] {banner}")
        if not aligned:
            reporter.write_line(
                "[KORA] Les tests média ne prouvent RIEN pour la production "
                "dans cet environnement. Utilisez scripts/test-in-image.sh.",
                yellow=True)
    yield
    shutil.rmtree(_STORAGE, ignore_errors=True)


# ------------------------------------------------------ Sondes de média --- #
def probe(path: Path) -> dict:
    """Métadonnées ffprobe d'un fichier (flux + format)."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_format",
         "-of", "json", str(path)],
        capture_output=True, text=True).stdout
    return json.loads(out or "{}")


def video_stream(path: Path) -> dict:
    for s in probe(path).get("streams", []):
        if s.get("codec_type") == "video":
            return s
    raise AssertionError(f"{path.name} n'a aucun flux vidéo")


def audio_streams(path: Path) -> list[dict]:
    return [s for s in probe(path).get("streams", [])
            if s.get("codec_type") == "audio"]


def duration(path: Path) -> float:
    return float(probe(path)["format"]["duration"])


def dimensions(path: Path) -> tuple[int, int]:
    s = video_stream(path)
    return int(s["width"]), int(s["height"])


def integrated_loudness(path: Path) -> float | None:
    """Loudness intégré mesuré, en LUFS (None si indéterminable).

    On lit la sortie JSON de `loudnorm` plutôt que les lignes de `ebur128` :
    celles-ci changent de forme d'une version de FFmpeg à l'autre, et un
    relevé par expression régulière y attrapait une valeur de trame (0.0 LUFS,
    impossible) au lieu du résumé.
    """
    res = subprocess.run(
        ["ffmpeg", "-nostats", "-i", str(path),
         "-af", "loudnorm=print_format=json", "-f", "null", "-"],
        capture_output=True, text=True)
    m = re.findall(r'"input_i"\s*:\s*"(-?[\d.]+|-inf)"', res.stderr)
    if m:
        return None if m[-1] == "-inf" else float(m[-1])
    # Repli : résumé d'ebur128, en ne lisant que le bloc « Summary ».
    resume = res.stderr.split("Summary:")[-1] if "Summary:" in res.stderr else ""
    m = re.findall(r"I:\s*(-?\d+\.\d+)\s*LUFS", resume)
    return float(m[-1]) if m else None


def _ffmpeg(*args: str) -> None:
    res = subprocess.run(["ffmpeg", "-y", *args], capture_output=True, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"ffmpeg de test: {res.stderr[-500:]}")


# ------------------------------------------------- Fabriques de fixtures --- #
@pytest.fixture(scope="session")
def media_dir() -> Path:
    d = Path(tempfile.mkdtemp(prefix="kora-tests-media-"))
    yield d
    shutil.rmtree(d, ignore_errors=True)


@pytest.fixture
def out_dir(tmp_path: Path) -> Path:
    d = tmp_path / "out"
    d.mkdir()
    return d


def make_photo(path: Path, w: int, h: int, *, blur: int = 0,
               brightness: int = 160) -> Path:
    """Photo de test : dégradé + formes, pour que la netteté soit mesurable."""
    from PIL import Image, ImageDraw, ImageFilter

    img = Image.new("RGB", (w, h), (brightness // 3, brightness // 2, brightness))
    d = ImageDraw.Draw(img)
    step = max(8, w // 24)
    for x in range(0, w, step):           # rayures nettes = Laplacien élevé
        d.rectangle([x, 0, x + step // 2, h], fill=(brightness, brightness, brightness))
    d.ellipse([w // 4, h // 4, 3 * w // 4, 3 * h // 4],
              outline=(255, 255, 255), width=max(3, w // 120))
    if blur:
        img = img.filter(ImageFilter.GaussianBlur(blur))
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, quality=92)
    return path


@pytest.fixture(scope="session")
def photo_wide(media_dir: Path) -> Path:
    """Photo paysage 16:9 — le cas des photos de groupe en format vertical."""
    return make_photo(media_dir / "wide.jpg", 1600, 900)


@pytest.fixture(scope="session")
def photo_tall(media_dir: Path) -> Path:
    return make_photo(media_dir / "tall.jpg", 900, 1600)


@pytest.fixture(scope="session")
def photo_blurry(media_dir: Path) -> Path:
    return make_photo(media_dir / "blurry.jpg", 1200, 900, blur=14)


@pytest.fixture(scope="session")
def photo_dark(media_dir: Path) -> Path:
    return make_photo(media_dir / "dark.jpg", 1200, 900, brightness=18)


@pytest.fixture(scope="session")
def video_with_audio(media_dir: Path) -> Path:
    """Rush de test : 640x480, 24 ips, avec une piste son."""
    p = media_dir / "rush_sonore.mp4"
    if not p.exists():
        _ffmpeg("-f", "lavfi", "-i", "testsrc=size=640x480:rate=24",
                "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
                "-t", "4", "-c:v", "libx264", "-preset", "ultrafast",
                "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(p))
    return p


@pytest.fixture(scope="session")
def video_silent(media_dir: Path) -> Path:
    """Rush **sans** piste son : le cas qui cassait le montage."""
    p = media_dir / "rush_muet.mp4"
    if not p.exists():
        _ffmpeg("-f", "lavfi", "-i", "testsrc=size=640x480:rate=24",
                "-t", "4", "-an", "-c:v", "libx264", "-preset", "ultrafast",
                "-pix_fmt", "yuv420p", str(p))
    return p


@pytest.fixture(scope="session")
def music_file(media_dir: Path) -> Path:
    p = media_dir / "musique.m4a"
    if not p.exists():
        _ffmpeg("-f", "lavfi", "-i", "sine=frequency=220:sample_rate=48000",
                "-t", "6", "-c:a", "aac", str(p))
    return p
