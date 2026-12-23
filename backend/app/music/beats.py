"""Tempo et temps forts d'une musique, calculés localement.

Gratuit, hors ligne, sans dépendance lourde : NumPy et FFmpeg suffisent. La
méthode est classique (Ellis, « Beat Tracking by Dynamic Programming », 2007) :

1. enveloppe d'attaques : flux spectral positif — là où l'énergie apparaît ;
2. tempo : autocorrélation de l'enveloppe, pondérée par une préférence
   perceptive autour de 120 BPM. Sans elle, l'autocorrélation hésite entre un
   tempo et sa moitié ou son double — l'erreur d'octave, la plus fréquente ;
3. temps : programmation dynamique qui cherche la suite de temps tombant sur
   des attaques fortes tout en restant régulière.

Ce que cela ne fait pas : distinguer le premier temps de la mesure. Les coupes
tombent sur des temps, pas nécessairement sur des « un ».
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from pathlib import Path

import numpy as np

SR = 22050          # fréquence d'analyse : le rythme n'a pas besoin de plus
HOP = 256           # pas d'analyse : ~11,6 ms, précision des temps détectés
WIN = 1024
BPM_MIN, BPM_MAX = 60.0, 200.0
#: Centre de la préférence perceptive : les tempos autour de 120 BPM sont ceux
#: que l'oreille « bat » le plus naturellement.
BPM_PREFERE = 120.0
#: En dessous, le rythme n'est pas assez marqué pour caler des coupes dessus.
CONFIANCE_MIN = 0.25


@dataclass
class Rythme:
    bpm: float
    temps: list[float]          # instants des temps, en secondes
    confiance: float            # 0-1 : netteté de la périodicité
    duree: float

    @property
    def fiable(self) -> bool:
        return self.confiance >= CONFIANCE_MIN and len(self.temps) >= 4


async def _pcm(chemin: Path, duree_max: float = 600.0) -> np.ndarray:
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-v", "error", "-i", str(chemin), "-t", f"{duree_max}",
        "-ac", "1", "-ar", str(SR), "-f", "f32le", "-",
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    sortie, err = await proc.communicate()
    if proc.returncode != 0:
        raise RuntimeError(f"décodage audio : {(err or b'').decode(errors='replace')[-200:]}")
    return np.frombuffer(sortie, dtype=np.float32).astype(np.float64)


#: Limite haute de la bande grave (grosse caisse, basse), en Hz.
_GRAVE_HZ = 200.0


def _normaliser(flux: np.ndarray) -> np.ndarray:
    flux = np.concatenate([[0.0], flux])
    # Retirer la tendance lente : on garde les attaques, pas le volume global.
    k = 16
    moyenne = np.convolve(flux, np.ones(k) / k, mode="same")
    env = np.maximum(0.0, flux - moyenne)
    ecart = env.std()
    return env / ecart if ecart > 0 else env


def enveloppes(y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Force d'attaque par trame, sur tout le spectre et sur le seul grave.

    Le spectre entier sert à trouver le tempo. Le grave sert à juger quels
    temps sont forts : additionné sur tout le spectre, un charleston (bruit
    aigu, étalé sur des centaines de bandes) paraît plus fort qu'une grosse
    caisse (concentrée dans quelques bandes) — l'inverse de ce qu'entend
    l'oreille, et de ce qui porte la pulsation.
    """
    if len(y) < WIN * 2:
        return np.zeros(1), np.zeros(1)
    n = 1 + (len(y) - WIN) // HOP
    trames = np.lib.stride_tricks.as_strided(
        y, shape=(n, WIN), strides=(y.strides[0] * HOP, y.strides[0])).copy()
    trames *= np.hanning(WIN)
    mag = np.abs(np.fft.rfft(trames, axis=1))
    logmag = np.log1p(100.0 * mag)
    flux = np.maximum(0.0, np.diff(logmag, axis=0))
    k_grave = max(1, int(_GRAVE_HZ * WIN / SR))
    return _normaliser(flux.mean(axis=1)), _normaliser(flux[:, :k_grave + 1].mean(axis=1))


def enveloppe(y: np.ndarray) -> np.ndarray:
    """Force d'attaque par trame, sur tout le spectre."""
    return enveloppes(y)[0]


def tempo(env: np.ndarray, fps: float) -> tuple[float, float]:
    """(BPM, confiance) par autocorrélation pondérée."""
    if len(env) < fps * 4:                   # moins de 4 s : rien d'exploitable
        return 0.0, 0.0
    x = env - env.mean()
    spectre = np.fft.rfft(x, n=2 * len(x))
    ac = np.fft.irfft(spectre * np.conj(spectre))[: len(x)]
    if ac[0] <= 0:
        return 0.0, 0.0
    ac /= ac[0]
    lag_min = int(np.floor(60.0 * fps / BPM_MAX))
    lag_max = int(np.ceil(60.0 * fps / BPM_MIN))
    lags = np.arange(max(1, lag_min), min(lag_max, len(ac) - 1))
    bpms = 60.0 * fps / lags
    preference = np.exp(-0.5 * (np.log2(bpms / BPM_PREFERE) / 0.9) ** 2)
    score = ac[lags] * preference
    i = int(np.argmax(score))
    lag = float(lags[i])
    # Interpolation parabolique : le tempo n'est pas un nombre entier de trames.
    if 0 < i < len(lags) - 1:
        a, b, c = ac[lags[i] - 1], ac[lags[i]], ac[lags[i] + 1]
        denom = a - 2 * b + c
        if denom != 0:
            lag += 0.5 * (a - c) / denom
    return 60.0 * fps / lag, float(max(0.0, ac[lags[i]]))


def battements(env: np.ndarray, fps: float, bpm: float,
               rigueur: float = 100.0) -> list[int]:
    """Indices de trames des temps, par programmation dynamique (Ellis 2007)."""
    periode = 60.0 * fps / bpm
    # Lissage gaussien de l'enveloppe à l'échelle du temps.
    sigma = max(1.0, periode / 32)
    noyau = np.exp(-0.5 * (np.arange(-int(4 * sigma), int(4 * sigma) + 1) / sigma) ** 2)
    locale = np.convolve(env, noyau, mode="same")

    n = len(locale)
    cumul = locale.copy()
    precedent = -np.ones(n, dtype=int)
    bas, haut = int(round(periode / 2)), int(round(2 * periode))
    for t in range(n):
        debut, fin = t - haut, t - bas
        if fin < 0:
            continue
        candidats = np.arange(max(0, debut), fin + 1)
        cout = -rigueur * np.log((t - candidats) / periode) ** 2
        valeurs = cumul[candidats] + cout
        j = int(np.argmax(valeurs))
        cumul[t] = locale[t] + valeurs[j]
        precedent[t] = candidats[j]

    # Départ : le meilleur score dans la dernière période.
    queue = np.arange(max(0, n - int(round(periode))), n)
    t = int(queue[np.argmax(cumul[queue])])
    temps = []
    while t >= 0:
        temps.append(t)
        t = int(precedent[t])
    return temps[::-1]


#: Un temps sur deux plus faible que ce rapport : le tempo a été doublé.
_RAPPORT_DEMI = 0.5


def corriger_octave(grave: np.ndarray, trames: list[int], bpm: float) -> tuple[list[int], float]:
    """Divise le tempo quand il a été lu au double.

    Mesuré sur des motifs de batterie : à 90 BPM, les croches de charleston
    font lire 180, et une coupe sur deux tomberait à contretemps. Signature :
    un temps détecté sur deux est nettement plus faible que l'autre DANS LE
    GRAVE. On garde alors la moitié forte. Si le grave ne porte aucune
    pulsation (piano seul, guitare), on ne corrige rien plutôt que deviner.

    On ne DOUBLE jamais un tempo, et c'est délibéré. Lu à moitié (120 lu 60),
    chaque temps détecté reste un vrai temps : les coupes sont justes, juste
    moins fréquentes. Doubler à tort un tempo lent placerait au contraire la
    moitié des coupes sur un contretemps fort — risque asymétrique, donc
    correctif asymétrique.
    """
    if len(trames) < 8 or bpm / 2 < BPM_MIN:
        return trames, bpm

    def force(t: int) -> float:
        return float(grave[max(0, t - 2): t + 3].max())

    pairs = [force(t) for t in trames[0::2]]
    impairs = [force(t) for t in trames[1::2]]
    mp, mi = float(np.mean(pairs)), float(np.mean(impairs))
    fort, faible = max(mp, mi), min(mp, mi)
    # En unités d'écart type : sous 1, le grave ne porte pas la pulsation.
    if fort < 1.0 or faible / fort >= _RAPPORT_DEMI:
        return trames, bpm
    garde = trames[0::2] if mp >= mi else trames[1::2]
    return garde, bpm / 2


async def analyser(chemin: Path, duree_max: float = 600.0) -> Rythme:
    """Tempo et temps d'un fichier audio (ses `duree_max` premières secondes)."""
    y = await _pcm(chemin, duree_max)
    duree = len(y) / SR
    env, grave = await asyncio.to_thread(enveloppes, y)
    fps = SR / HOP
    bpm, confiance = await asyncio.to_thread(tempo, env, fps)
    if bpm <= 0:
        return Rythme(bpm=0.0, temps=[], confiance=0.0, duree=duree)
    trames = await asyncio.to_thread(battements, env, fps, bpm)
    trames, bpm = corriger_octave(grave, trames, bpm)
    # Une attaque détectée sur la trame t (différence entre t-1 et t) se
    # produit au centre de la trame t.
    temps = [round((t * HOP + WIN / 2) / SR, 3) for t in trames]
    return Rythme(bpm=round(bpm, 1), temps=temps, confiance=round(confiance, 3),
                  duree=round(duree, 3))
