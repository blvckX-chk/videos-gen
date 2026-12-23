#!/usr/bin/env bash
# ===========================================================================
# FFmpeg 5.1 en local, pour tester sans attendre la CI.
#
# L'image de production embarque FFmpeg 5.1 (Debian bookworm). Plusieurs
# défauts ne se voyaient QUE sous 5.1 — perte de son, lots muets, son des
# plans photo tronqué de ~0,9 s. Ce script installe une version 5.1 statique
# dans .cache/ (ignoré par git) et affiche la commande pour l'utiliser.
#
#   scripts/ffmpeg-5.1-local.sh
#   PATH="$(pwd)/.cache/ffmpeg-5.1:$PATH" backend/.venv/bin/python -m pytest
#
# Ce n'est PAS la preuve finale : 5.1.1 statique ≠ 5.1.9 Debian. La preuve
# reste la CI, qui exécute la suite dans l'image elle-même. Mais cette boucle
# locale a reproduit à l'identique (5,077 s de son pour 6 s d'image) le défaut
# trouvé par la CI le 23 décembre 2026.
#
# Archive : build statique de John Van Sickle. Le site ne publie pas
# d'empreinte pour ses anciennes versions : celle-ci est épinglée à
# l'empreinte relevée au premier téléchargement — elle garantit que l'archive
# ne change pas, pas qui l'a produite. Outil de test uniquement, jamais livré.
# ===========================================================================
set -euo pipefail

cd "$(dirname "$0")/.."
URL="https://johnvansickle.com/ffmpeg/old-releases/ffmpeg-5.1.1-amd64-static.tar.xz"
SHA256="2d848c37f7f276be0262d9123a84fbfe72bb159921ffcce3bd7106f143d29f42"
DEST=".cache/ffmpeg-5.1"

if [ -x "$DEST/ffmpeg" ]; then
  echo "Déjà installé : $("$DEST/ffmpeg" -hide_banner -version | head -1)"
else
  mkdir -p "$DEST" .cache/tmp
  archive=".cache/tmp/ffmpeg-5.1.1.tar.xz"
  curl -fsSL "$URL" -o "$archive"
  echo "$SHA256  $archive" | sha256sum -c -
  tar -xJf "$archive" -C .cache/tmp
  cp .cache/tmp/ffmpeg-5.1.1-amd64-static/ffmpeg .cache/tmp/ffmpeg-5.1.1-amd64-static/ffprobe "$DEST/"
  rm -rf .cache/tmp
  echo "Installé : $("$DEST/ffmpeg" -hide_banner -version | head -1)"
fi
echo
echo "Pour tester sous 5.1 :"
echo "  PATH=\"$(pwd)/$DEST:\$PATH\" backend/.venv/bin/python -m pytest -q"
