"""Client Tchavi — passerelle IA compatible OpenAI.

Une seule clé donne accès au catalogue (LLM, vision, image, vidéo, TTS,
musique, transcription). On parle directement HTTP plutôt que d'ajouter le SDK
OpenAI : moins de dépendances, et le contrôle des erreurs reste explicite.

Dégradation gracieuse : sans clé, `is_configured()` est faux et l'appelant
retombe sur son chemin déterministe.
"""
from __future__ import annotations

import base64
import json
import logging
import re
from typing import Any

import httpx

from ..config import get_settings

logger = logging.getLogger("videos_gen.tchavi")

_TIMEOUT = httpx.Timeout(120.0)


def is_configured() -> bool:
    return bool(get_settings().tchavi_api_key)


def _headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {get_settings().tchavi_api_key}",
            "Content-Type": "application/json"}


def _url(path: str) -> str:
    return f"{get_settings().tchavi_base_url.rstrip('/')}/{path.lstrip('/')}"


async def list_models() -> list[dict[str, Any]]:
    """Catalogue des modèles disponibles (sert aussi de test de connectivité)."""
    async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
        r = await c.get(_url("models"), headers=_headers())
        r.raise_for_status()
        data = r.json()
    return data.get("data", data if isinstance(data, list) else [])


async def chat(messages: list[dict[str, Any]], *, model: str | None = None,
               max_tokens: int = 2000, temperature: float = 0.4) -> str:
    """Complétion de chat. Renvoie le texte de la réponse."""
    payload = {
        "model": model or get_settings().tchavi_model,
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
        r = await c.post(_url("chat/completions"), headers=_headers(), json=payload)
        if r.status_code >= 400:
            raise RuntimeError(f"Tchavi {r.status_code} : {r.text[:300]}")
        data = r.json()
    try:
        return data["choices"][0]["message"]["content"] or ""
    except (KeyError, IndexError, TypeError) as exc:
        raise RuntimeError(f"Réponse Tchavi inattendue : {str(data)[:300]}") from exc


async def transcribe(audio_bytes: bytes, filename: str, *,
                     language: str = "fr", model: str | None = None) -> dict[str, Any]:
    """Transcription avec horodatage **au mot** (format compatible OpenAI).

    Renvoie la réponse brute ; `parse_words` en extrait les mots. Le fichier
    est envoyé dans la requête, jamais par une adresse publique.
    """
    data = {
        "model": model or get_settings().tchavi_transcription_model,
        "language": language,
        "response_format": "verbose_json",
        "timestamp_granularities[]": "word",
    }
    # Pas de Content-Type explicite : httpx pose lui-même la frontière multipart.
    headers = {"Authorization": f"Bearer {get_settings().tchavi_api_key}"}
    files = {"file": (filename, audio_bytes, "application/octet-stream")}
    async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
        r = await c.post(_url("audio/transcriptions"), headers=headers,
                         data=data, files=files)
        if r.status_code >= 400:
            raise RuntimeError(f"Tchavi {r.status_code} : {r.text[:300]}")
        return r.json()


async def generer_musique(prompt: str, *, instrumental: bool = True,
                          model: str | None = None) -> dict[str, Any]:
    """Lance la génération d'un morceau (job asynchrone, réponse 202).

    Contrat lu sur https://tchavi.com/fr/docs/music-generation : facturation
    forfaitaire au morceau, durée choisie par le modèle (5 min au plus),
    crédits remboursés si le job échoue. `instrumental` et `lyrics` sont
    exclusifs ; KORA n'envoie jamais de paroles.
    """
    payload = {"model": model or get_settings().tchavi_music_model,
               "prompt": prompt[:2000], "instrumental": instrumental}
    async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
        r = await c.post(_url("music/generations"), headers=_headers(), json=payload)
        if r.status_code >= 400:
            raise RuntimeError(f"Tchavi {r.status_code} : {r.text[:300]}")
        return r.json()


async def job(job_id: str) -> dict[str, Any]:
    """État d'un job asynchrone (GET /v1/jobs/:id)."""
    async with httpx.AsyncClient(timeout=_TIMEOUT) as c:
        r = await c.get(_url(f"jobs/{job_id}"), headers=_headers())
        if r.status_code >= 400:
            raise RuntimeError(f"Tchavi {r.status_code} : {r.text[:300]}")
        return r.json()


#: Un morceau de 5 min en MP3 pèse ~10 Mo : au-delà, c'est anormal.
_AUDIO_MAX_OCTETS = 60 * 1024 * 1024


async def telecharger(url: str) -> bytes:
    """Récupère le fichier produit par un job. Les URL de sortie expirent
    (24 h pour la vidéo) : on télécharge dès la fin du job."""
    if not url.startswith("https://"):
        raise RuntimeError("URL de sortie inattendue (https exigé).")
    async with httpx.AsyncClient(timeout=_TIMEOUT, follow_redirects=True) as c:
        async with c.stream("GET", url) as r:
            r.raise_for_status()
            morceaux, total = [], 0
            async for bloc in r.aiter_bytes():
                total += len(bloc)
                if total > _AUDIO_MAX_OCTETS:
                    raise RuntimeError("Fichier de sortie trop volumineux.")
                morceaux.append(bloc)
    return b"".join(morceaux)


def parse_words(response: dict[str, Any]) -> list[tuple[str, float, float]]:
    """Mots horodatés d'une réponse de transcription, quel que soit son format.

    Les fournisseurs ne rangent pas les mots au même endroit : au premier
    niveau (`words`), ou dans chaque segment (`segments[].words`). Si seuls les
    segments sont horodatés, leurs mots sont répartis à l'intérieur de chaque
    segment — moins précis, mais calé sur la parole réelle.
    """
    def _mot(m: dict[str, Any]) -> tuple[str, float, float] | None:
        texte = str(m.get("word") or m.get("text") or "").strip()
        try:
            debut, fin = float(m["start"]), float(m["end"])
        except (KeyError, TypeError, ValueError):
            return None
        if not texte or fin < debut:
            return None
        return texte, debut, fin

    if isinstance(response.get("words"), list) and response["words"]:
        return [m for m in (_mot(x) for x in response["words"]) if m]

    sortie: list[tuple[str, float, float]] = []
    for seg in response.get("segments") or []:
        if isinstance(seg.get("words"), list) and seg["words"]:
            sortie += [m for m in (_mot(x) for x in seg["words"]) if m]
            continue
        texte = str(seg.get("text") or "").split()
        try:
            debut, fin = float(seg["start"]), float(seg["end"])
        except (KeyError, TypeError, ValueError):
            continue
        if not texte or fin <= debut:
            continue
        pas = (fin - debut) / len(texte)
        sortie += [(t, debut + i * pas, debut + (i + 1) * pas)
                   for i, t in enumerate(texte)]
    return sortie


def image_part(jpeg_bytes: bytes) -> dict[str, Any]:
    """Partie « image » d'un message multimodal, en data URL (rien n'est exposé
    publiquement : les photos ne transitent pas par une URL ouverte)."""
    b64 = base64.b64encode(jpeg_bytes).decode("ascii")
    return {"type": "image_url",
            "image_url": {"url": f"data:image/jpeg;base64,{b64}"}}


def parse_json(text: str) -> Any:
    """Extrait le JSON d'une réponse, même entourée de texte ou de balises ```."""
    text = text.strip()
    fence = re.search(r"```(?:json)?\s*(.+?)```", text, re.S)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    # dernier recours : le plus grand objet / tableau de la réponse
    for pattern in (r"\{.*\}", r"\[.*\]"):
        m = re.search(pattern, text, re.S)
        if m:
            try:
                return json.loads(m.group(0))
            except json.JSONDecodeError:
                continue
    raise ValueError("Aucun JSON exploitable dans la réponse.")
