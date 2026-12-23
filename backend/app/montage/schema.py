"""Modèle de montage : une Timeline = une suite de plans à assembler.

Volontairement indépendant du moteur de rendu : la même timeline peut être
rendue par FFmpeg (assemblage de clips) ou par Remotion (surcouches animées).
C'est ce découplage qui permettra d'ajouter la timeline UI sans tout refaire.
"""
from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional
from uuid import uuid4

from pydantic import BaseModel, Field, model_validator

from ..captions.schema import CaptionStyle
from ..motion.schema import (DUREE_MIN, DUREE_MIN_BANDEAU, LowerThird,
                             MotionSpec)


class VideoFormat(str, Enum):
    VERTICAL = "9:16"
    SQUARE = "1:1"
    LANDSCAPE = "16:9"


#: Résolutions cibles (largeur, hauteur) — 1080p de base, standard réseaux.
FORMAT_DIMS: dict[VideoFormat, tuple[int, int]] = {
    VideoFormat.VERTICAL: (1080, 1920),
    VideoFormat.SQUARE: (1080, 1080),
    VideoFormat.LANDSCAPE: (1920, 1080),
}


class Transition(str, Enum):
    CUT = "cut"          # coupe franche
    FADE = "fade"        # fondu d'ouverture sur le plan


class FitMode(str, Enum):
    """Comment un média au mauvais ratio entre dans le cadre."""
    BLUR = "blur"        # image entière sur fond flouté — rien n'est coupé (défaut)
    COVER = "cover"      # remplit en recadrant, centré sur les visages
    CONTAIN = "contain"  # conserve tout, ajoute des bandes noires


class TransitionStyle(str, Enum):
    """Enchaînement entre les plans, appliqué à tout le montage."""
    CUT = "cut"              # coupes franches (assemblage rapide, sans ré-encodage)
    DISSOLVE = "dissolve"    # fondus enchaînés (les plans se chevauchent)
    VARIED = "varied"        # transitions variées (glissements, volets, cercle)


class TimelineClip(BaseModel):
    """Un plan : un média (photo ou vidéo) OU un élément d'habillage de marque
    (intro, outro, carton de titre, chiffre clé)."""
    media_id: Optional[str] = None
    motion: Optional[MotionSpec] = None
    #: bandeau nom / fonction affiché pendant ce plan
    lower_third: Optional[LowerThird] = None
    #: point d'entrée dans le média source (vidéo uniquement), en secondes
    in_point: float = 0.0
    #: durée du plan sur la timeline, en secondes
    duration: float = 3.0
    transition: Transition = Transition.CUT
    #: texte incrusté (titre de plan) — surcouche optionnelle
    text: Optional[str] = None
    #: léger zoom progressif (Ken Burns) — donne vie aux photos fixes
    ken_burns: bool = False

    @model_validator(mode="after")
    def _un_media_ou_un_habillage(self) -> "TimelineClip":
        if (self.media_id is None) == (self.motion is None):
            raise ValueError("Un plan porte soit un média, soit un élément "
                             "d'habillage — exactement l'un des deux.")
        if self.motion is not None and self.duration < DUREE_MIN:
            raise ValueError(f"Un élément d'habillage dure au moins {DUREE_MIN} s : "
                             "en dessous, sa chorégraphie n'a pas le temps de se poser.")
        if self.lower_third is not None:
            if self.motion is not None:
                raise ValueError("Un bandeau nom/fonction se pose sur une image "
                                 "tournée, pas sur un élément d'habillage.")
            if self.duration < DUREE_MIN_BANDEAU:
                raise ValueError(f"Un bandeau nom/fonction demande un plan d'au "
                                 f"moins {DUREE_MIN_BANDEAU} s pour être lu.")
        return self


class Timeline(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex)
    name: str = "Montage"
    format: VideoFormat = VideoFormat.VERTICAL
    fps: int = 30
    #: remplir le cadre (recadrage) plutôt que des bandes noires
    fit_mode: FitMode = FitMode.BLUR
    #: enchaînement entre plans, appliqué à l'ensemble du montage
    transition_style: TransitionStyle = TransitionStyle.VARIED
    clips: list[TimelineClip] = []
    #: piste son : musique de fond (média audio de la médiathèque)
    music_media_id: Optional[str] = None
    #: caler les passages entre plans sur les temps de la musique
    beat_sync: bool = False
    #: narration : texte lu en voix off (synthétisé au rendu)
    narration: Optional[str] = None
    #: sous-titres animés — de la voix off si elle existe, sinon de la parole
    #: des rushes (cette seconde source exige la passerelle de transcription)
    captions: bool = False
    caption_style: CaptionStyle = CaptionStyle.POP
    caption_uppercase: bool = False
    #: filigrane décidé côté serveur selon le rôle (jamais par le client)
    role: Optional[str] = None
    charte_id: Optional[str] = None
    remove_watermark: bool = False
    watermark_text: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    @property
    def total_duration(self) -> float:
        return round(sum(c.duration for c in self.clips), 3)

    def touch(self) -> None:
        self.updated_at = datetime.now(timezone.utc)


class MontageJobStatus(str, Enum):
    QUEUED = "queued"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class RenderQuality(str, Enum):
    """Deux profils de rendu pour le même montage.

    `PREVIEW` sert à juger l'ordre, le rythme et les titres en quelques
    secondes ; `FINAL` est le livrable. Sans prévisualisation, chaque essai
    coûte un rendu complet, ce qui décourage l'ajustement — et c'est le premier
    frein à la qualité du résultat.
    """
    PREVIEW = "preview"
    FINAL = "final"


#: Hauteur cible d'une prévisualisation (la largeur suit le format).
PREVIEW_HEIGHT = 480
#: Images par seconde d'une prévisualisation.
PREVIEW_FPS = 15


class MontageJob(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex)
    timeline_id: str
    status: MontageJobStatus = MontageJobStatus.QUEUED
    quality: RenderQuality = RenderQuality.FINAL
    #: étape courante, pour un retour lisible côté UI
    step: str = ""
    clips_total: int = 0
    clips_done: int = 0
    #: avancement global 0-100, toutes étapes confondues
    progress: float = 0.0
    #: temps restant estimé, en secondes (None tant qu'il est indéterminable)
    eta_seconds: Optional[int] = None
    #: rang dans la file d'attente (0 = en cours de traitement)
    queue_position: Optional[int] = None
    #: plans repris du cache plutôt que recalculés
    clips_reused: int = 0
    #: ce qui a été dégradé ou ignoré, et pourquoi — jamais en silence
    notices: list[str] = []
    #: d'où vient le calage des sous-titres (transcription | proportional)
    captions_source: Optional[str] = None
    #: tempo sur lequel les coupes ont été calées, s'il y a lieu
    tempo_bpm: Optional[float] = None
    #: mentions obligatoires à faire figurer avec la vidéo (musique sous CC BY…)
    credits: list[str] = []
    video_url: Optional[str] = None
    error: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    def touch(self) -> None:
        self.updated_at = datetime.now(timezone.utc)
