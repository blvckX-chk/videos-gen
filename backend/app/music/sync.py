"""Caler les coupes d'un montage sur les temps de sa musique.

Une coupe franche tombe à un instant : on pose cet instant sur un temps. Un
fondu enchaîné dure ~0,45 s et l'oreille le place en son MILIEU : c'est ce
milieu qu'on pose sur le temps, puis on remonte aux durées des plans.

Chaque passage est rapproché du temps le plus proche de sa position voulue :
le montage garde son rythme d'origine, il est seulement mis en mesure. Aucun
plan ne descend sous sa durée minimale — un plan amputé pour tomber sur un
temps serait pire qu'une coupe légèrement décalée.
"""
from __future__ import annotations

import bisect

from ..montage.ffmpeg_ops import DISSOLVE, debuts_des_plans


def _passages(durees: list[float], *, fondu: bool, d: float) -> list[float]:
    """Instant perçu de chaque passage entre deux plans."""
    debuts = debuts_des_plans(durees, fondu=fondu, d=d)
    if not fondu:
        return debuts[1:]
    passages = []
    for k in range(1, len(durees)):
        di = max(0.1, min(d, durees[k] / 2, durees[k - 1] / 2))
        passages.append(debuts[k] + di / 2)
    return passages


def temps_etendus(temps: list[float], duree_musique: float, jusqua: float) -> list[float]:
    """Temps répétés au-delà de la fin de la musique, qui boucle au mixage."""
    if not temps or duree_musique <= 0:
        return list(temps)
    sortie, decalage = [], 0.0
    while decalage <= jusqua:
        sortie += [t + decalage for t in temps]
        decalage += duree_musique
    return [t for t in sortie if t <= jusqua + 1.0]


def caler(durees: list[float], temps: list[float], *, fondu: bool,
          minimums: list[float], maximums: list[float] | None = None,
          d: float = DISSOLVE) -> list[float]:
    """Nouvelles durées de plans, passages posés sur des temps.

    `minimums` / `maximums` bornent chaque plan (un rush ne peut pas durer plus
    que ce qu'il contient après son point d'entrée). Le dernier plan garde sa
    durée : il n'y a pas de passage après lui.
    """
    n = len(durees)
    if n < 2 or len(temps) < 2:
        return list(durees)
    maximums = list(maximums) if maximums else [float("inf")] * n
    # Avec des fondus, chaque plan doit durer au moins deux fondus : en dessous,
    # le fondu raccourcit et la position des passages ne suit plus la formule.
    if fondu:
        minimums = [max(m, 2 * d + 0.05) for m in minimums]
    if any(lo > hi for lo, hi in zip(minimums, maximums)):
        return list(durees)

    voulus = _passages(durees, fondu=fondu, d=d)
    cales: list[float] = []
    precedent = 0.0                     # passage précédent (0 = début du film)
    for k, voulu in enumerate(voulus):
        # Relation passage → durée du plan k : sans fondu, l'écart ; avec
        # fondus, l'écart plus un fondu (un demi-fondu pour le premier plan).
        retrait = (d / 2 if k == 0 else d) if fondu else 0.0
        plancher = precedent + minimums[k] - retrait
        plafond = precedent + maximums[k] - retrait
        i = bisect.bisect_left(temps, voulu)
        candidats = [t for t in temps[max(0, i - 3): i + 3]
                     if plancher - 1e-6 <= t <= plafond + 1e-6]
        if not candidats:
            j = bisect.bisect_left(temps, plancher - 1e-6)
            if j >= len(temps) or temps[j] > plafond + 1e-6:
                return list(durees)       # aucun temps compatible : on renonce
            candidats = [temps[j]]
        choisi = min(candidats, key=lambda t: abs(t - voulu))
        cales.append(choisi)
        precedent = choisi

    nouvelles: list[float] = []
    if fondu:
        nouvelles.append(cales[0] + d / 2)
        for k in range(1, n - 1):
            nouvelles.append(cales[k] - cales[k - 1] + d)
    else:
        nouvelles.append(cales[0])
        for k in range(1, n - 1):
            nouvelles.append(cales[k] - cales[k - 1])
    nouvelles.append(durees[-1])
    return [round(x, 3) for x in nouvelles]
