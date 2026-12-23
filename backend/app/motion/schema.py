"""Éléments d'habillage de marque placés dans une timeline."""
from __future__ import annotations

from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, model_validator


class MotionKind(str, Enum):
    INTRO = "intro"        # révélation de la marque
    OUTRO = "outro"        # marque et appel à l'action
    TITLE = "title"        # carton de titre (chapitre)
    FIGURE = "figure"      # chiffre clé animé


#: Durée conseillée de chaque élément. En dessous, la chorégraphie n'a pas le
#: temps de se poser : l'élément est vu passer, pas lu.
DUREE_CONSEILLEE: dict[MotionKind, float] = {
    MotionKind.INTRO: 2.5,
    MotionKind.OUTRO: 3.0,
    MotionKind.TITLE: 2.0,
    MotionKind.FIGURE: 2.6,
}
#: Plancher absolu : les entrées durent jusqu'à ~1,3 s.
DUREE_MIN = 1.4


#: Un bandeau doit rester lisible : entrée, lecture, sortie. En dessous, il
#: passe trop vite pour qu'on lise le nom.
DUREE_MIN_BANDEAU = 1.6


class LowerThird(BaseModel):
    """Bandeau nom / fonction posé sur un plan tourné (interview, témoignage)."""
    name: str = Field(min_length=1, max_length=40)
    role: Optional[str] = Field(default=None, max_length=50)


class MotionSpec(BaseModel):
    """Contenu d'un élément d'habillage. Les champs utiles dépendent du type.

    Les longueurs sont plafonnées : un texte trop long ne se « réduit » pas
    en motion design, il casse la composition. Mieux vaut le refuser à la
    saisie qu'à l'image.
    """
    kind: MotionKind
    #: intro : événement / campagne ; outro : invitation ; carton : titre
    title: Optional[str] = Field(default=None, max_length=60)
    #: intro : accroche
    subtitle: Optional[str] = Field(default=None, max_length=80)
    #: carton : surtitre (« Jour 1 »)
    kicker: Optional[str] = Field(default=None, max_length=24)
    #: outro : lignes d'action (site, compte, téléphone)
    lines: list[str] = Field(default_factory=list, max_length=3)
    #: chiffre clé
    value: Optional[float] = None
    prefix: Optional[str] = Field(default=None, max_length=3)
    suffix: Optional[str] = Field(default=None, max_length=6)
    label: Optional[str] = Field(default=None, max_length=80)
    decimals: int = Field(default=0, ge=0, le=3)

    @model_validator(mode="after")
    def _requis_selon_le_type(self) -> "MotionSpec":
        if self.kind is MotionKind.TITLE and not (self.title or "").strip():
            raise ValueError("Un carton de titre a besoin d'un titre.")
        if self.kind is MotionKind.FIGURE:
            if self.value is None:
                raise ValueError("Un chiffre clé a besoin d'une valeur.")
            if not (self.label or "").strip():
                raise ValueError("Un chiffre clé a besoin d'un libellé : un nombre "
                                 "seul ne dit pas ce qu'il mesure.")
        for ligne in self.lines:
            if len(ligne) > 40:
                raise ValueError("Une ligne d'action dépasse 40 caractères.")
        return self

    def data(self) -> dict:
        """Données transmises au composant Remotion correspondant."""
        if self.kind is MotionKind.INTRO:
            return {"title": self.title, "subtitle": self.subtitle}
        if self.kind is MotionKind.OUTRO:
            return {"title": self.title, "lines": [l for l in self.lines if l.strip()]}
        if self.kind is MotionKind.TITLE:
            return {"kicker": self.kicker, "title": self.title}
        return {"value": self.value, "prefix": self.prefix, "suffix": self.suffix,
                "label": self.label, "decimals": self.decimals}
