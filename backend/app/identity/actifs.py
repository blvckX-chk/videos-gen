"""Actifs de marque d'une charte : logo et police.

Rangés sur le disque du serveur, dans `design/chartes/<id>/`, jamais lus à
distance : le rendu ne dépend d'aucun réseau et reste reproductible.

Tout fichier reçu est traité comme hostile :
- le logo est décodé puis RÉ-ENCODÉ en PNG — on ne garde que les pixels, pas
  ce que le fichier d'origine pouvait transporter d'autre ;
- la police est vérifiée (signature OpenType, table des noms lisible) et son
  vrai nom de famille est lu DANS le fichier : c'est ce nom que libass et
  Chromium devront demander. Un nom saisi à la main qui ne correspond pas au
  fichier ferait retomber silencieusement sur une police de secours.
"""
from __future__ import annotations

import base64
import io
import struct
from pathlib import Path

from PIL import Image, UnidentifiedImageError

from ..render.assets import storage_root
from .schema import Charte

LOGO_MAX_OCTETS = 8 * 1024 * 1024        # fichier reçu
LOGO_MAX_COTE = 1600                     # px, après ré-encodage
POLICE_MAX_OCTETS = 4 * 1024 * 1024
#: au-delà, le logo ré-encodé serait refusé par l'habillage (motion/render.py)
LOGO_PNG_MAX_OCTETS = 2 * 1024 * 1024

_SIGNATURES_POLICE = {b"\x00\x01\x00\x00": ".ttf", b"true": ".ttf", b"OTTO": ".otf"}


class ActifInvalide(ValueError):
    """Fichier refusé ; le message est destiné à l'utilisateur."""


def dossier(cid: str) -> Path:
    """Dossier des actifs d'une charte. L'id est vérifié : jamais de sortie."""
    if not cid or not cid.isalnum():
        raise ActifInvalide("Identifiant de charte invalide.")
    return storage_root() / "design" / "chartes" / cid


# ------------------------------------------------------------------- Logo --- #
def enregistrer_logo(cid: str, contenu: bytes) -> str:
    """Vérifie, ré-encode et range le logo. Renvoie son URL publique."""
    if len(contenu) > LOGO_MAX_OCTETS:
        raise ActifInvalide("Logo trop lourd (8 Mo au plus).")
    try:
        with Image.open(io.BytesIO(contenu)) as image:
            if image.format not in ("PNG", "JPEG", "WEBP"):
                raise ActifInvalide("Logo : PNG, JPEG ou WebP uniquement.")
            image.load()
            rgba = image.convert("RGBA")
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ActifInvalide("Ce fichier n'est pas une image lisible.") from exc

    # Rogne les marges transparentes : un logo exporté avec beaucoup de vide
    # autour paraîtrait minuscule dans l'habillage.
    boite = rgba.getchannel("A").getbbox()
    if boite is None:
        raise ActifInvalide("Le logo est entièrement transparent.")
    rgba = rgba.crop(boite)
    rgba.thumbnail((LOGO_MAX_COTE, LOGO_MAX_COTE), Image.Resampling.LANCZOS)

    sortie = io.BytesIO()
    rgba.save(sortie, format="PNG", optimize=True)
    if sortie.tell() > LOGO_PNG_MAX_OCTETS:
        raise ActifInvalide("Logo trop détaillé : exportez-le plus petit.")
    d = dossier(cid)
    d.mkdir(parents=True, exist_ok=True)
    (d / "logo.png").write_bytes(sortie.getvalue())
    return f"/design/chartes/{cid}/logo.png"


# ----------------------------------------------------------------- Police --- #
def nom_de_famille(contenu: bytes) -> str:
    """Nom de famille lu dans la table `name` d'une police OpenType.

    On prend l'identifiant 1 (famille), celui que libass et fontconfig
    reconnaissent toujours, Windows Unicode en priorité. Lève ActifInvalide si
    le fichier n'est pas une police TrueType/OpenType lisible.
    """
    if len(contenu) < 12 or contenu[:4] not in _SIGNATURES_POLICE:
        raise ActifInvalide("Police : fichier TTF ou OTF uniquement "
                            "(les WOFF/WOFF2 du web ne conviennent pas).")
    try:
        name_off = _table(contenu, b"name")
        if name_off is None:
            raise ActifInvalide("Police sans table des noms.")
        _, count, str_off = struct.unpack_from(">HHH", contenu, name_off)
        candidats: list[tuple[int, str]] = []
        for i in range(count):
            plat, enc, lang, nid, longueur, off = struct.unpack_from(
                ">HHHHHH", contenu, name_off + 6 + 12 * i)
            if nid != 1:
                continue
            brut = contenu[name_off + str_off + off: name_off + str_off + off + longueur]
            if plat == 3 and enc in (0, 1, 10):
                rang = 0 if lang == 0x409 else 1          # anglais (É.-U.) d'abord
                candidats.append((rang, brut.decode("utf-16-be")))
            elif plat == 1 and enc == 0:
                candidats.append((2, brut.decode("mac_roman")))
    except (struct.error, UnicodeDecodeError) as exc:
        raise ActifInvalide("Police illisible ou corrompue.") from exc
    candidats = [(r, n.strip()) for r, n in candidats if n.strip()]
    if not candidats:
        raise ActifInvalide("Police sans nom de famille.")
    nom = min(candidats)[1]
    # Le nom finit dans un document ASS et dans du CSS : rien qui casse l'un
    # ou l'autre.
    if any(c in nom for c in ",{}\\\"'<>;\n\r") or len(nom) > 64:
        raise ActifInvalide("Nom de police inutilisable.")
    return nom


def _table(contenu: bytes, etiquette: bytes) -> int | None:
    n_tables = struct.unpack_from(">H", contenu, 4)[0]
    for i in range(n_tables):
        tag, _, off, _ = struct.unpack_from(">4sIII", contenu, 12 + 16 * i)
        if tag == etiquette:
            return off
    return None


def graisse(contenu: bytes) -> int:
    """Graisse déclarée par la police (table OS/2), 400 à défaut.

    Elle décide si le texte est demandé en gras : le fichier de la marque est
    utilisé TEL QUEL. Avec un seul fichier Regular, libass et Chromium
    fabriqueraient chacun un faux gras, différent d'un moteur à l'autre et
    étranger au dessin de la police.
    """
    try:
        off = _table(contenu, b"OS/2")
        if off is None:
            return 400
        valeur = struct.unpack_from(">H", contenu, off + 4)[0]
    except struct.error:
        return 400
    return valeur if 1 <= valeur <= 1000 else 400


def enregistrer_police(cid: str, contenu: bytes) -> tuple[str, str]:
    """Vérifie et range la police. Renvoie (nom de fichier, nom de famille)."""
    if len(contenu) > POLICE_MAX_OCTETS:
        raise ActifInvalide("Police trop lourde (4 Mo au plus).")
    famille = nom_de_famille(contenu)
    extension = _SIGNATURES_POLICE[contenu[:4]]
    d = dossier(cid)
    d.mkdir(parents=True, exist_ok=True)
    for ancien in list(d.glob("police.*")):        # une seule police par charte
        ancien.unlink()
    fichier = f"police{extension}"
    (d / fichier).write_bytes(contenu)
    return fichier, famille


def chemin_police(charte: Charte | None) -> Path | None:
    """Fichier de police de la charte, s'il existe — jamais hors de son dossier."""
    if charte is None or not charte.font_file:
        return None
    try:
        d = dossier(charte.id).resolve()
    except ActifInvalide:
        return None
    nom = Path(charte.font_file).name
    if Path(nom).suffix.lower() not in (".ttf", ".otf"):
        return None
    fichier = (d / nom).resolve()
    if fichier.parent != d or not fichier.is_file():
        return None
    return fichier


def gras_de_la_charte(charte: Charte | None) -> bool | None:
    """Gras à demander au rendu avec la police envoyée ; None sans police."""
    if chemin_police(charte) is None:
        return None
    return (charte.font_weight or 400) >= 600


def police_data_uri(charte: Charte | None) -> str | None:
    """Police de la charte en data URL, pour Chromium (habillage)."""
    fichier = chemin_police(charte)
    if fichier is None:
        return None
    mime = "font/otf" if fichier.suffix.lower() == ".otf" else "font/ttf"
    return f"data:{mime};base64,{base64.b64encode(fichier.read_bytes()).decode('ascii')}"
