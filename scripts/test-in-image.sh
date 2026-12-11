#!/usr/bin/env bash
# ===========================================================================
# Exécute la suite de tests KORA DANS l'image de production.
#
# Pourquoi : l'image embarque FFmpeg 5.1 (base Debian bookworm), alors que les
# machines de développement ont couramment la 6.x. Les deux versions ne se
# comportent pas pareil sur l'audio, et c'est l'origine des pannes du
# 11 décembre 2026. Un test média passé ailleurs est une indication, pas une
# preuve — ce script produit la preuve.
#
# Usage :
#   scripts/test-in-image.sh                  # toute la suite
#   scripts/test-in-image.sh -m "not slow"    # sans la chaîne complète
#   scripts/test-in-image.sh tests/test_curation.py -x
# ===========================================================================
set -euo pipefail

cd "$(dirname "$0")/.."

IMAGE="${KORA_TEST_IMAGE:-kora-backend:test}"

echo "==> Construction de l'image de test (runtime de production + pytest)"
docker build --target test -t "$IMAGE" .

echo
echo "==> Version de FFmpeg dans l'image"
docker run --rm --entrypoint ffmpeg "$IMAGE" -version | head -1

echo
echo "==> Exécution de la suite"
# Pas de montage de volume : on teste le code tel qu'il est DANS l'image,
# celui qui tournera en production. Pas de réseau : la suite ne doit dépendre
# d'aucun service externe (c'est la garantie « le cœur fonctionne sans clé »).
exec docker run --rm --network none \
  "$IMAGE" \
  python -m pytest -p no:cacheprovider "${@:--q}"
