"""Licence d'une musique : peut-on l'utiliser dans une publicité ?

KORA produit de la publicité, donc un usage commercial. Une musique gratuite
n'est pas une musique libre de droits : c'est sa licence qui décide. Le système
ne bloque pas — il ne sait pas si une vidéo donnée est commerciale — mais il ne
laisse jamais passer un problème en silence, et produit les mentions
obligatoires.

Point souvent ignoré : les licences Creative Commons 4.0 considèrent qu'une
œuvre musicale synchronisée avec une image animée est une œuvre ADAPTÉE. Une
musique « ND » (pas de modification) est donc inutilisable dans un montage,
même sans aucun usage commercial.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional


@dataclass
class Verdict:
    #: libre | attribution | non_commerciale | sans_modification | inconnue | a_verifier
    statut: str
    #: message à montrer à l'utilisateur, ou None si rien à signaler
    alerte: Optional[str]
    #: une mention d'auteur est-elle obligatoire ?
    attribution: bool


def _jetons(texte: str) -> set[str]:
    return set(re.split(r"[\s\-_/.,()]+", texte.upper())) - {""}


def evaluer(licence: Optional[str]) -> Verdict:
    if not licence or not licence.strip():
        return Verdict("inconnue",
                       "Licence de la musique non renseignée : vérifie que tu as le "
                       "droit de l'utiliser dans une publicité avant de diffuser.",
                       attribution=False)
    t = licence.upper()
    j = _jetons(licence)

    if "CC0" in j or "DOMAINE PUBLIC" in t or "PUBLIC DOMAIN" in t:
        return Verdict("libre", None, attribution=False)

    # Musique générée via la passerelle : droits à l'utilisateur selon ses
    # conditions. Le risque de ressemblance est signalé AVANT la génération.
    if "GÉNÉRÉE PAR IA" in t or "GENEREE PAR IA" in t:
        return Verdict("generee", None, attribution=False)

    if "ND" in j or "NO DERIVATIVES" in t or "NODERIVATIVES" in t or "NODERIVS" in t:
        return Verdict("sans_modification",
                       f"Licence « {licence.strip()} » : elle interdit toute "
                       "modification, et caler une musique sur des images est une "
                       "modification au sens des licences Creative Commons. Cette "
                       "musique ne peut pas être utilisée dans un montage.",
                       attribution=True)

    if "NC" in j or "NONCOMMERCIAL" in t or "NON COMMERCIAL" in t or "NON-COMMERCIAL" in t:
        return Verdict("non_commerciale",
                       f"Licence « {licence.strip()} » : usage commercial interdit. "
                       "Interdite en publicité ou pour un client payant.",
                       attribution=True)

    if "CC" in j and "BY" in j:
        return Verdict("attribution", None, attribution=True)

    if "PIXABAY" in t:
        return Verdict("libre", None, attribution=False)

    return Verdict("a_verifier",
                   f"Licence « {licence.strip()} » non reconnue : vérifie ses "
                   "conditions avant une diffusion commerciale.",
                   attribution=False)


def mention(titre: str, auteur: Optional[str], licence: Optional[str]) -> str:
    """Ligne de crédits à faire figurer avec la vidéo."""
    parts = [f"Musique : « {titre} »"]
    parts.append(auteur.strip() if auteur and auteur.strip() else "auteur non renseigné")
    if licence and licence.strip():
        parts.append(licence.strip())
    return " — ".join(parts)
