# syntax=docker/dockerfile:1
# ===========================================================================
# Image backend KORA : FastAPI + Remotion (Node) + Chromium headless + FFmpeg.
# Contexte de build = racine du dépôt (a besoin de backend/ ET remotion/).
# ===========================================================================

# --------------------------------------------------------------------------- #
# Stage 1 — dépendances Node de Remotion (couche mise en cache)
# --------------------------------------------------------------------------- #
FROM node:20-bookworm-slim AS remotion
WORKDIR /app/remotion
ENV npm_config_audit=false npm_config_fund=false \
    npm_config_maxsockets=3 npm_config_fetch_retries=5 \
    npm_config_fetch_retry_mintimeout=20000 npm_config_fetch_retry_maxtimeout=120000
COPY remotion/package.json remotion/package-lock.json ./
RUN npm ci || npm install
COPY remotion/ ./

# --------------------------------------------------------------------------- #
# Stage 2 — runtime (Python + Node + Chromium + FFmpeg)
# --------------------------------------------------------------------------- #
FROM python:3.11-slim-bookworm AS runtime

# TORCH_HOME/U2NET_HOME/XDG_CACHE_HOME : caches des modèles optionnels
# (demucs, rembg) dirigés vers le volume persistant → téléchargés une seule fois.
ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PLAYWRIGHT_BROWSERS_PATH=/opt/pw-browsers \
    REMOTION_CHROMIUM=/opt/chromium/headless_shell \
    NODE_ENV=production \
    TORCH_HOME=/app/storage/models/torch \
    U2NET_HOME=/app/storage/models/rembg \
    XDG_CACHE_HOME=/app/storage/cache \
    NUMBA_CACHE_DIR=/app/storage/cache/numba

# Node 20 (pour `npx remotion`), ffmpeg, libsndfile (soundfile), espeak-ng
# (voix off gratuite sans clé), polices.
RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates curl gnupg ffmpeg libsndfile1 espeak-ng \
      fonts-dejavu-core fonts-liberation \
 && curl -fsSL https://deb.nodesource.com/setup_20.x | bash - \
 && apt-get install -y --no-install-recommends nodejs \
 && apt-get clean && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Dépendances Python + Playwright (sert uniquement à fournir chrome-headless-shell,
# le binaire que Remotion sait piloter). Playwright >= 1.49 expose la cible
# dédiée « chromium-headless-shell ».
COPY backend/requirements.txt backend/requirements.txt
RUN pip install -r backend/requirements.txt "playwright==1.49.1"

# Dépendances optionnelles (features avancées) :
#  - rembg  : suppression de fond (design)
#  - demucs : séparation de stems audio (extraire le beat sans la voix)
# PyTorch est installé en build CPU (index dédié) pour éviter ~2,5 Go de
# librairies CUDA inutiles sur un VPS sans GPU.
RUN pip install --index-url https://download.pytorch.org/whl/cpu \
        torch==2.2.2 torchaudio==2.2.2 \
 && pip install "demucs==4.0.1" "rembg[cpu]"

# Libs système Chromium + binaire headless-shell, puis symlink à chemin stable.
RUN set -eux; \
    playwright install-deps chromium; \
    playwright install chromium-headless-shell; \
    mkdir -p /opt/chromium; \
    shell_bin="$(find /opt/pw-browsers -type f -name headless_shell | head -n1)"; \
    test -n "$shell_bin"; \
    ln -sf "$shell_bin" /opt/chromium/headless_shell; \
    test -x /opt/chromium/headless_shell; \
    chmod -R a+rX /opt/pw-browsers /opt/chromium

# Piper TTS (voix off neuronale gratuite, offline) : binaire autonome + voix FR
# féminine (siwis). Installés dans l'image → aucune clé, aucun download au runtime.
RUN set -eux; \
    mkdir -p /opt/piper/voices; \
    curl -fsSL -o /tmp/piper.tar.gz \
      https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_linux_x86_64.tar.gz; \
    tar -xzf /tmp/piper.tar.gz -C /opt; rm /tmp/piper.tar.gz; \
    curl -fsSL -o /opt/piper/voices/fr_FR-siwis-medium.onnx \
      https://huggingface.co/rhasspy/piper-voices/resolve/main/fr/fr_FR/siwis/medium/fr_FR-siwis-medium.onnx; \
    curl -fsSL -o /opt/piper/voices/fr_FR-siwis-medium.onnx.json \
      https://huggingface.co/rhasspy/piper-voices/resolve/main/fr/fr_FR/siwis/medium/fr_FR-siwis-medium.onnx.json; \
    chmod -R a+rX /opt/piper; \
    test -x /opt/piper/piper

# Remotion (node_modules + source) depuis le stage Node.
COPY --from=remotion /app/remotion /app/remotion

# Code backend.
COPY backend /app/backend

# Utilisateur non-root + dossier de persistance (monté en volume).
RUN useradd -m -u 10001 kora \
 && mkdir -p /app/storage \
 && chown -R kora:kora /app/storage /app/remotion
USER kora

WORKDIR /app/backend
EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=45s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health').getcode()==200 else 1)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]

# --------------------------------------------------------------------------- #
# Stage 3 — image de test : le runtime de production, plus pytest.
#
# Pourquoi un stage dédié : les tests média ne prouvent rien s'ils tournent sur
# une autre version de FFmpeg que la production (deux pannes audio en sont
# issues). Ils doivent donc s'exécuter DANS cette image, pas à côté.
# L'image de production, elle, n'embarque pas pytest : c'est le rôle du
# `target: runtime` déclaré dans docker-compose.yml.
#
#   docker build --target test -t kora-backend:test .
#   docker run --rm kora-backend:test
# ou, plus simplement : scripts/test-in-image.sh
# --------------------------------------------------------------------------- #
FROM runtime AS test
USER root
# Les tests et pytest.ini sont déjà dans l'image (COPY backend/ du runtime) :
# il ne manque que le lanceur. Versions figées, comme requirements-dev.txt.
RUN pip install --no-cache-dir pytest==8.3.3 pytest-asyncio==0.24.0
# Le Dockerfile lui-même : un test vérifie que la version de FFmpeg épinglée
# correspond toujours à l'image de base. Sans ce fichier, ce garde-fou ne peut
# pas s'exécuter là où il compte le plus, c'est-à-dire dans l'image.
COPY Dockerfile /app/Dockerfile
# La persistance des tests vit hors du volume de production.
ENV KORA_STORAGE_DIR=/tmp/kora-tests
USER kora
WORKDIR /app/backend
CMD ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider"]
