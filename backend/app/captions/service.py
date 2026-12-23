"""Préparation des sous-titres : d'où viennent les mots et leur calage.

Trois situations, et le système dit toujours laquelle s'est appliquée :

1. **Voix off avec passerelle IA** — le texte est connu, la transcription ne
   sert qu'au calage au mot près. Orthographe de l'utilisateur, timing réel.
2. **Voix off sans passerelle** — le texte est réparti sur la durée réelle de
   la parole. Gratuit, hors ligne, précis à quelques dixièmes de seconde.
3. **Parole des rushes, sans voix off** — personne ne connaît le texte : seule
   une transcription peut le donner. Sans passerelle, pas de sous-titres, et
   l'utilisateur en est informé plutôt que de recevoir une vidéo muette en
   texte sans explication.
"""
from __future__ import annotations

import asyncio
import logging
from pathlib import Path

from ..tchavi import client as tchavi
from .schema import CaptionLook, CaptionResult, CaptionSource, CaptionWord
from .timing import aligner, bornes_de_parole, repartir

logger = logging.getLogger("videos_gen.captions")

#: Au-delà, les transcriptions sont refusées par la plupart des passerelles.
_TAILLE_MAX_AUDIO = 24 * 1024 * 1024


async def _audio_compact(src: Path, out: Path) -> Path:
    """Piste audio réduite à l'essentiel pour la transcription : mono, 16 kHz.

    En WAV : accepté par tous les modèles de transcription de la passerelle
    (mai-transcribe-2 n'accepte que WAV, MP3 et FLAC — pas l'AAC). Une minute
    pèse ~1,9 Mo : le plafond de 25 Mo laisse ~13 min de parole.

    Une minute de rush passe de plusieurs dizaines de mégaoctets à quelques
    centaines de kilooctets — moins de transfert, moins de coût, et sous les
    plafonds de taille des passerelles.
    """
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-y", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000",
        "-c:a", "pcm_s16le", str(out),
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    _, err = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"extraction audio : {(err or b'').decode(errors='replace')[-300:]}")
    return out


async def _transcrire(audio: Path, travail: Path) -> list[CaptionWord]:
    compact = await _audio_compact(audio, travail / "transcription.wav")
    donnees = compact.read_bytes()
    if len(donnees) > _TAILLE_MAX_AUDIO:
        raise RuntimeError("piste trop longue pour une transcription en un appel")
    reponse = await tchavi.transcribe(donnees, compact.name)
    return [CaptionWord(text=t, start=round(d, 3), end=round(f, 3))
            for t, d, f in tchavi.parse_words(reponse)]


async def pour_narration(texte: str, voix: Path | None,
                         travail: Path) -> CaptionResult:
    """Sous-titres de la voix off : le texte est connu."""
    if not texte or not texte.strip():
        return CaptionResult()
    if voix is None or not voix.exists():
        return CaptionResult(notice=(
            "Sous-titres ignorés : la voix off n'a pas pu être synthétisée, "
            "rien ne permet de caler le texte dans le temps."))

    if tchavi.is_configured():
        try:
            transcrits = await _transcrire(voix, travail)
            alignes = aligner(texte, transcrits)
            if alignes:
                return CaptionResult(words=alignes,
                                     source=CaptionSource.TRANSCRIPTION)
            logger.info("Alignement peu fiable : répartition proportionnelle")
        except Exception:  # noqa: BLE001 — la passerelle est un bonus
            logger.warning("Transcription indisponible : répartition "
                           "proportionnelle", exc_info=True)

    debut, fin = await bornes_de_parole(voix)
    mots = repartir(texte, debut, fin)
    if not mots:
        return CaptionResult(notice="Sous-titres ignorés : texte vide ou voix muette.")
    return CaptionResult(words=mots, source=CaptionSource.PROPORTIONAL)


async def pour_audio(audio: Path, travail: Path) -> CaptionResult:
    """Sous-titres de la parole des rushes : seule une transcription le peut."""
    if not tchavi.is_configured():
        return CaptionResult(notice=(
            "Sous-titres ignorés : sans voix off, le texte n'est connu que par "
            "transcription, et la passerelle IA n'est pas configurée. Ajoute "
            "une voix off, ou configure la passerelle."))
    try:
        mots = await _transcrire(audio, travail)
    except Exception as exc:  # noqa: BLE001
        logger.warning("Transcription des rushes impossible", exc_info=True)
        return CaptionResult(notice=f"Sous-titres ignorés : transcription "
                                    f"impossible ({str(exc)[:120]}).")
    if not mots:
        return CaptionResult(notice="Sous-titres ignorés : aucune parole "
                                    "détectée dans les rushes.")
    return CaptionResult(words=mots, source=CaptionSource.TRANSCRIPTION)


def look_depuis_charte(charte_id: str | None, base: CaptionLook) -> CaptionLook:
    """Applique la charte du client : couleur d'accent et police.

    Le texte reste blanc à contour noir, quelle que soit la charte : c'est la
    seule combinaison lisible sur n'importe quelle image. La marque s'exprime
    par l'accent du mot prononcé et par la police, jamais au prix de la
    lisibilité.
    """
    if not charte_id:
        return base
    try:
        from ..identity.charters import get_charte
        charte = get_charte(charte_id)
    except Exception:  # noqa: BLE001
        return base
    if charte is None:
        return base
    maj = {}
    accent = (charte.palette or {}).get("accent")
    if accent and accent.startswith("#"):
        maj["accent"] = accent
    if charte.font:
        maj["font"] = charte.font
    from ..identity.actifs import gras_de_la_charte
    gras = gras_de_la_charte(charte)
    if gras is not None:
        maj["bold"] = gras
    return base.model_copy(update=maj)
