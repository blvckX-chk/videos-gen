"""Types des sous-titres animés."""
from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class CaptionWord(BaseModel):
    """Un mot et son intervalle de prononciation, en secondes."""
    text: str
    start: float
    end: float


class CaptionStyle(str, Enum):
    """Façon dont les mots apparaissent.

    `POP` est le style dominant des vidéos sociales : le groupe de mots surgit,
    et le mot prononcé s'allume dans la couleur d'accent. `SIMPLE` affiche le
    groupe sans mise en valeur du mot, pour un ton plus sobre (corporate,
    institutionnel).
    """
    POP = "pop"
    SIMPLE = "simple"


class CaptionSource(str, Enum):
    """D'où vient le calage temporel — affiché à l'utilisateur, par honnêteté."""
    #: transcription mot à mot par un modèle (passerelle IA)
    TRANSCRIPTION = "transcription"
    #: texte connu, réparti sur la durée réelle de la voix (gratuit, hors ligne)
    PROPORTIONAL = "proportional"


class CaptionLook(BaseModel):
    """Apparence, résolue depuis la charte du client quand elle existe."""
    style: CaptionStyle = CaptionStyle.POP
    #: police (nom de famille fontconfig)
    font: str = "DejaVu Sans"
    #: gras demandé à libass ; faux avec une police de marque non grasse,
    #: pour ne jamais épaissir artificiellement son dessin
    bold: bool = True
    #: couleur du texte, #RRGGBB
    color: str = "#FFFFFF"
    #: couleur du mot prononcé, #RRGGBB — vermillon KORA par défaut
    accent: str = "#B8451F"
    #: contour, #RRGGBB
    outline: str = "#000000"
    #: position verticale du bas du texte, en fraction de la hauteur. 0,72 garde
    #: les sous-titres au-dessus de l'interface des applications sociales
    #: (légende, boutons), qui masque à peu près le cinquième inférieur.
    baseline: float = Field(default=0.72, ge=0.3, le=0.95)
    #: au plus tant de mots affichés ensemble
    max_words: int = Field(default=3, ge=1, le=8)


class CaptionResult(BaseModel):
    """Ce que la préparation des sous-titres a produit, ou pourquoi elle a
    renoncé — l'utilisateur doit savoir pourquoi une vidéo sort sans."""
    words: list[CaptionWord] = []
    source: Optional[CaptionSource] = None
    notice: Optional[str] = None
