"""Rendu d'un élément d'habillage par Remotion, avec mise en cache.

Un élément coûte quelques secondes de rendu (navigateur sans tête, une image à
la fois). D'un essai à l'autre il ne change presque jamais : il est mis en
cache, indexé par son contenu, son thème, son cadre — et par l'empreinte du
code des composants. Modifier un composant invalide donc de lui-même ses rendus
en cache : contrairement au moteur FFmpeg, aucune version n'est à tenir à la
main ici.
"""
from __future__ import annotations

import asyncio
import base64
import glob
import hashlib
import json
import logging
import os
from functools import lru_cache
from pathlib import Path

from ..montage import cache
from ..render.assets import storage_root
from .schema import MotionSpec

logger = logging.getLogger("videos_gen.motion")

REMOTION_DIR = Path(__file__).resolve().parents[3] / "remotion"

#: Un seul rendu Remotion à la fois : chacun lance un navigateur complet, et
#: plusieurs en parallèle saturent la mémoire d'un petit serveur.
_VERROU = asyncio.Lock()
_DELAI_MAX = 240

#: Emplacements connus du navigateur sans tête, par ordre de préférence.
_CHROMIUM_CONNUS = (
    "/opt/chromium/headless_shell",                                    # image Docker
    "/opt/pw-browsers/headless_shell_as_downloaded/chrome-headless-shell",
    "/opt/pw-browsers/chromium_headless_shell-*/chrome-headless-shell-linux64/chrome-headless-shell",
    "/opt/pw-browsers/chromium_headless_shell-*/chrome-linux/headless_shell",
)

#: Dossiers servis publiquement d'où un logo de charte peut être lu.
_DOSSIERS_LOGO = ("design", "media", "assets")
_LOGO_MAX_OCTETS = 2 * 1024 * 1024
_TYPES_LOGO = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
               ".webp": "image/webp", ".svg": "image/svg+xml"}


# ------------------------------------------------------------- Navigateur --- #
def chromium() -> str | None:
    """Chemin du navigateur sans tête, ou None."""
    env = os.environ.get("REMOTION_CHROMIUM")
    if env and Path(env).exists():
        return env
    for motif in _CHROMIUM_CONNUS:
        for chemin in sorted(glob.glob(motif)):
            if os.access(chemin, os.X_OK):
                return chemin
    return None


def disponible() -> bool:
    """Remotion peut-il rendre ici ? (dépendances Node + navigateur)"""
    return ((REMOTION_DIR / "node_modules" / "remotion").exists()
            and chromium() is not None)


# ------------------------------------------------------------------ Thème --- #
def _logo_data_uri(logo_url: str | None) -> str | None:
    """Logo de la charte en data URL, lu UNIQUEMENT sur le disque local.

    Jamais d'URL distante : la télécharger ferait dépendre le rendu du réseau,
    et laisserait une charte pointer le serveur vers n'importe quelle adresse.
    """
    if not logo_url or not logo_url.startswith("/"):
        return None
    morceaux = logo_url.lstrip("/").split("/", 1)
    if len(morceaux) != 2 or morceaux[0] not in _DOSSIERS_LOGO:
        return None
    racine = (storage_root() / morceaux[0]).resolve()
    fichier = (racine / morceaux[1]).resolve()
    if racine not in fichier.parents or not fichier.is_file():
        return None                                    # tentative de sortie du dossier
    mime = _TYPES_LOGO.get(fichier.suffix.lower())
    if mime is None or fichier.stat().st_size > _LOGO_MAX_OCTETS:
        return None
    return f"data:{mime};base64,{base64.b64encode(fichier.read_bytes()).decode('ascii')}"


def _hex_valide(v: object) -> bool:
    return (isinstance(v, str) and len(v) == 7 and v.startswith("#")
            and all(c in "0123456789abcdefABCDEF" for c in v[1:]))


def melange(a: str, b: str, t: float) -> str:
    """Couleur à `t` de `a` vers `b` (#RRGGBB)."""
    ca = [int(a[i:i + 2], 16) for i in (1, 3, 5)]
    cb = [int(b[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * t):02X}" for x, y in zip(ca, cb))


def theme_pour(charte_id: str | None) -> dict:
    """Thème de l'habillage depuis la charte ; thème KORA à défaut.

    Seules les clés présentes dans la charte remplacent celles du thème par
    défaut : une charte incomplète donne un habillage complet.
    """
    if not charte_id:
        return {}
    try:
        from ..identity.charters import get_charte
        charte = get_charte(charte_id)
    except Exception:  # noqa: BLE001
        return {}
    if charte is None:
        return {}
    p = charte.palette or {}
    correspondance = {"bg": p.get("bg1") or p.get("bg"), "bg2": p.get("bg2"),
                      "fg": p.get("fg"), "muted": p.get("muted"),
                      "accent": p.get("accent")}
    theme = {k: v for k, v in correspondance.items() if _hex_valide(v)}
    # Une couleur absente se DÉRIVE de la charte plutôt que de retomber sur
    # celle de KORA : un texte secondaire beige sur un bleu nuit de client
    # trahirait l'outil au lieu de servir la marque.
    if "bg" in theme and "fg" in theme:
        theme.setdefault("muted", melange(theme["fg"], theme["bg"], 0.32))
        theme.setdefault("bg2", melange(theme["bg"], theme["fg"], 0.07))
    if charte.font:
        theme["font"] = charte.font
        from ..identity.actifs import police_data_uri
        donnees = police_data_uri(charte)
        if donnees:
            theme["fontData"] = donnees
    if charte.name:
        theme["brandName"] = charte.name
    logo = _logo_data_uri(charte.logo_url)
    if logo:
        theme["logo"] = logo
    return theme


# ------------------------------------------------------------------- Cache --- #
@lru_cache(maxsize=1)
def empreinte_composants() -> str:
    """Empreinte du code Remotion qui produit l'habillage.

    Calculée une fois par processus : le code ne change pas sans redéploiement.
    """
    h = hashlib.sha256()
    fichiers = sorted((REMOTION_DIR / "src" / "motion").glob("*.ts*"))
    fichiers += [REMOTION_DIR / "src" / "Root.tsx", REMOTION_DIR / "remotion.config.ts",
                 REMOTION_DIR / "package-lock.json"]
    for f in fichiers:
        if f.exists():
            h.update(f.name.encode())
            h.update(f.read_bytes())
    return h.hexdigest()[:16]


def cle(props: dict) -> str:
    canon = json.dumps(props, sort_keys=True, ensure_ascii=False)
    return "motion-" + hashlib.sha256(
        f"{empreinte_composants()}|{canon}".encode("utf-8")).hexdigest()[:32]


# ------------------------------------------------------------------- Rendu --- #
async def rendre(spec: MotionSpec, *, charte_id: str | None, format: str,
                 w: int, h: int, fps: int, duree: float, travail: Path) -> tuple[Path, bool]:
    """Rend l'élément en MP4 aux dimensions demandées. Renvoie (chemin, repris)."""
    props = {"kind": spec.kind.value, "data": spec.data(),
             "theme": theme_pour(charte_id), "format": format,
             "width": w, "height": h, "fps": fps, "duration": round(duree, 3)}
    k = cle(props)
    deja = cache.lookup(k)
    if deja is not None:
        return deja, True

    navigateur = chromium()
    if navigateur is None:
        raise RuntimeError("Habillage impossible : aucun navigateur sans tête pour "
                           "Remotion sur ce serveur.")

    fichier_props = travail / f"{k}.props.json"
    sortie = travail / f"{k}.mp4"
    fichier_props.write_text(json.dumps(props, ensure_ascii=False), encoding="utf-8")
    cmd = ["npx", "remotion", "render", "Motion", str(sortie),
           f"--props={fichier_props}", f"--browser-executable={navigateur}",
           "--log=error"]

    async with _VERROU:
        proc = await asyncio.create_subprocess_exec(
            *cmd, cwd=str(REMOTION_DIR),
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        try:
            journal, _ = await asyncio.wait_for(proc.communicate(), timeout=_DELAI_MAX)
        except asyncio.TimeoutError:
            proc.kill()
            raise RuntimeError(f"Habillage « {spec.kind.value} » : rendu interrompu "
                               f"après {_DELAI_MAX} s.")
    if proc.returncode != 0 or not sortie.exists():
        fin = (journal or b"").decode(errors="replace")[-500:]
        raise RuntimeError(f"Habillage « {spec.kind.value} » : Remotion a échoué. {fin}")
    return cache.store(k, sortie), False
