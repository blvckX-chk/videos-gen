"""Cache des plans normalisés.

Normaliser un plan est l'étape la plus coûteuse du montage : sur un album de
cinquante photos, c'est l'essentiel du temps de rendu. Or d'un essai à l'autre
l'utilisateur ne change presque rien — il réordonne, ajuste une durée, corrige
un titre. Recalculer les quarante-neuf plans inchangés est du gaspillage pur,
et c'est ce qui rendait l'itération impossible.

Ce cache conserve chaque plan normalisé, indexé par **tout ce qui influe sur
son contenu**. Deux conséquences :

- la prévisualisation d'un montage déjà vu revient en quelques secondes ;
- un rendu interrompu reprend là où il s'était arrêté, sans tout refaire.

Les fichiers de cache sont en lecture seule une fois écrits : un plan peut donc
être utilisé directement par l'assemblage, sans copie.
"""
from __future__ import annotations

import hashlib
import logging
import os
import shutil
import time
from pathlib import Path

from ..render.assets import storage_root

logger = logging.getLogger("videos_gen.montage")

#: Version du moteur de normalisation. **À incrémenter dès que la sortie de
#: `normalize_photo` ou `normalize_video` change** (filtre, encodage, format) :
#: sans cela, des plans produits par l'ancien moteur seraient resservis et le
#: correctif resterait invisible. C'est le seul entretien que ce cache demande.
ENGINE_VERSION = 2
#: Historique : 2 — son des plans photo complet sous FFmpeg 5.1 (23/12/2026) :
#: les plans en cache de la version 1 portent un son tronqué de ~0,9 s.

#: Taille maximale du cache. Au-delà, les plans les moins récemment utilisés
#: sont supprimés. Réglable par KORA_MONTAGE_CACHE_MB (un VPS modeste n'a pas
#: forcément plusieurs gigaoctets à y consacrer).
DEFAULT_MAX_MB = 3072
#: Un plan qui n'a pas servi depuis ce délai n'a plus de raison d'occuper le
#: disque, même si le cache n'est pas plein.
MAX_AGE_DAYS = 14


def cache_dir() -> Path:
    d = storage_root() / "montage_cache"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _max_bytes() -> int:
    try:
        mb = int(os.environ.get("KORA_MONTAGE_CACHE_MB", DEFAULT_MAX_MB))
    except ValueError:
        mb = DEFAULT_MAX_MB
    return max(0, mb) * 1024 * 1024


def clip_key(src: Path, **params: object) -> str:
    """Empreinte d'un plan normalisé.

    Elle couvre le fichier source (identité, taille, date de modification) et
    **tous** les paramètres de normalisation. Un seul oubli ici ferait resservir
    un plan qui ne correspond plus à ce que l'utilisateur a demandé, ce qui est
    bien pire que de ne pas avoir de cache du tout.
    """
    try:
        st = src.stat()
        identite = f"{src.name}:{st.st_size}:{st.st_mtime_ns}"
    except OSError:
        # Source illisible : clé unique, donc jamais de réutilisation.
        identite = f"{src}:{time.time_ns()}"

    morceaux = [f"v{ENGINE_VERSION}", identite]
    for nom in sorted(params):
        morceaux.append(f"{nom}={params[nom]!r}")
    empreinte = hashlib.sha256("|".join(morceaux).encode("utf-8")).hexdigest()
    return empreinte[:32]


def path_for(key: str) -> Path:
    return cache_dir() / f"{key}.mp4"


def lookup(key: str) -> Path | None:
    """Plan déjà normalisé pour cette clé, ou None.

    La date d'accès est rafraîchie : c'est elle qui protège un plan récemment
    utilisé lors du nettoyage.
    """
    p = path_for(key)
    if not p.exists() or p.stat().st_size == 0:
        return None
    try:
        # En nanosecondes, et pas en secondes flottantes : réécrire la date de
        # modification en flottant lui ferait perdre sa précision. Or cette date
        # entre dans la clé des plans DÉRIVÉS d'une entrée du cache (un élément
        # d'habillage rendu puis normalisé) : elle changerait à chaque lecture,
        # et ces plans ne seraient jamais repris.
        os.utime(p, ns=(time.time_ns(), p.stat().st_mtime_ns))
    except OSError:          # pragma: no cover — cache en lecture seule
        pass
    return p


def store(key: str, produced: Path) -> Path:
    """Range un plan fraîchement normalisé dans le cache et renvoie son chemin.

    Le déplacement passe par un fichier temporaire puis un renommage atomique :
    deux rendus simultanés du même plan ne peuvent pas se livrer un fichier
    tronqué.
    """
    final = path_for(key)
    temporaire = final.with_name(f"{key}.{os.getpid()}.part")
    try:
        shutil.move(str(produced), str(temporaire))
        temporaire.replace(final)
    except OSError:
        logger.warning("Plan non mis en cache (%s)", key, exc_info=True)
        temporaire.unlink(missing_ok=True)
        return produced
    return final


def sweep(max_bytes: int | None = None, max_age_days: int = MAX_AGE_DAYS) -> int:
    """Supprime les plans périmés puis les moins récemment utilisés.

    Renvoie le nombre de fichiers supprimés. Appelé après chaque rendu : le
    cache ne doit jamais faire tomber le serveur par manque de disque.
    """
    limite = _max_bytes() if max_bytes is None else max_bytes
    d = cache_dir()
    fichiers: list[tuple[float, int, Path]] = []
    for p in d.glob("*.mp4"):
        try:
            st = p.stat()
        except OSError:
            continue
        fichiers.append((st.st_atime, st.st_size, p))

    supprimes = 0
    peremption = time.time() - max_age_days * 86400
    restants: list[tuple[float, int, Path]] = []
    for atime, taille, p in fichiers:
        if atime < peremption:
            p.unlink(missing_ok=True)
            supprimes += 1
        else:
            restants.append((atime, taille, p))

    total = sum(taille for _, taille, _ in restants)
    if total > limite:
        # Les moins récemment utilisés partent en premier.
        for atime, taille, p in sorted(restants):
            if total <= limite:
                break
            p.unlink(missing_ok=True)
            total -= taille
            supprimes += 1

    # Fichiers temporaires abandonnés par un rendu interrompu.
    for p in d.glob("*.part"):
        try:
            if p.stat().st_mtime < time.time() - 3600:
                p.unlink(missing_ok=True)
                supprimes += 1
        except OSError:
            continue

    if supprimes:
        logger.info("Cache de montage : %d plan(s) supprimé(s)", supprimes)
    return supprimes


def stats() -> dict:
    """Taille et nombre de plans en cache (diagnostic)."""
    d = cache_dir()
    tailles = []
    for p in d.glob("*.mp4"):
        try:
            tailles.append(p.stat().st_size)
        except OSError:
            continue
    return {"clips": len(tailles), "bytes": sum(tailles), "max_bytes": _max_bytes()}
