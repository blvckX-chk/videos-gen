"""Calage des mots dans le temps, et regroupement en lignes lisibles.

Chemin gratuit, sans aucune dépendance externe : quand le texte est connu — la
voix off a été synthétisée à partir de lui — on le répartit sur la durée réelle
de la parole. Une voix de synthèse a un débit régulier, ce qui rend cette
répartition fiable à quelques dixièmes de seconde près, sans modèle de
reconnaissance vocale.

Deux raffinements font la différence entre un calage correct et un calage qui
« traîne » :

- les bornes de la parole sont détectées dans l'audio, car une voix de synthèse
  commence et finit souvent par un silence de plusieurs centaines de
  millisecondes ;
- chaque mot pèse selon son nombre de syllabes, et la ponctuation ménage une
  pause : « Bienvenue, » ne dure pas autant que « à ».
"""
from __future__ import annotations

import asyncio
import re
from pathlib import Path

from .schema import CaptionWord

#: Groupes de voyelles du français : approximation robuste du nombre de
#: syllabes, suffisante pour pondérer la durée d'un mot.
_VOYELLES = re.compile(r"[aeiouyàâäéèêëîïôöûùüÿœæ]+", re.IGNORECASE)
#: Pause ménagée après une ponctuation, en « syllabes » équivalentes.
_PAUSE_COURTE = 1.0      # , ; :
_PAUSE_LONGUE = 2.2      # . ! ? …
#: Fin de phrase : on ne fait jamais déborder un groupe de mots au-delà. Le
#: signe peut être suivi d'un guillemet fermant (« … oui. »).
_FIN_DE_PHRASE = re.compile(r"[.!?…:;][\s\u00a0»\"')\]]*$")


def syllabes(mot: str) -> float:
    """Poids d'un mot ≈ nombre de syllabes, au moins 1.

    Un nombre écrit en chiffres se prononce en plusieurs syllabes : « 2026 »
    dure bien plus qu'un mot d'une lettre. On le pondère par sa longueur.
    """
    if any(ch.isdigit() for ch in mot):
        return max(1.0, sum(ch.isdigit() for ch in mot) * 1.2)
    return max(1.0, float(len(_VOYELLES.findall(mot))))


def pause_apres(mot: str) -> float:
    fin = mot.rstrip("»\"')] \u00a0")
    if fin.endswith(("...", "…", ".", "!", "?")):
        return _PAUSE_LONGUE
    if fin.endswith((",", ";", ":")):
        return _PAUSE_COURTE
    return 0.0


#: Typographie française : ces signes prennent une espace avant eux. Elle est
#: insécable, pour qu'un « ! » ne se retrouve jamais seul en début de ligne.
_ESPACE_AVANT = set("!?:;»")
_INSECABLE = "\u00a0"


def tokens(texte: str) -> list[str]:
    """Découpe en mots affichables, ponctuation rattachée à son mot.

    Un signe isolé n'est pas un mot : il ne doit ni occuper du temps ni
    s'afficher seul. Il est rattaché à son voisin selon la typographie
    française — « 2026 ! » garde son espace (insécable), « Bonjour, » n'en a
    pas, et les guillemets enserrent le mot qu'ils citent.
    """
    bruts = texte.replace("\n", " ").split()
    sortie: list[str] = []
    en_attente = ""                           # « ouvrant, en attente du mot suivant
    for b in bruts:
        if all(not ch.isalnum() for ch in b):
            if b == "«":
                en_attente += "«" + _INSECABLE
            elif b in ("—", "–", "-"):
                pass                          # tiret séparateur : rien à afficher
            elif sortie:
                sep = _INSECABLE if b[0] in _ESPACE_AVANT else ""
                sortie[-1] += sep + b
            continue
        sortie.append(en_attente + b)
        en_attente = ""
    return sortie


def repartir(texte: str, debut: float, fin: float) -> list[CaptionWord]:
    """Répartit les mots de `texte` entre `debut` et `fin` (secondes)."""
    mots = tokens(texte)
    if not mots or fin <= debut:
        return []

    poids = [syllabes(m) for m in mots]
    pauses = [pause_apres(m) for m in mots]
    pauses[-1] = 0.0                          # rien à ménager après le dernier
    total = sum(poids) + sum(pauses)
    unite = (fin - debut) / total

    sortie: list[CaptionWord] = []
    t = debut
    for mot, p, pause in zip(mots, poids, pauses):
        d = p * unite
        sortie.append(CaptionWord(text=mot, start=round(t, 3),
                                  end=round(t + d, 3)))
        t += d + pause * unite
    # Les arrondis successifs ne doivent pas faire déborder la parole.
    sortie[-1].end = round(min(sortie[-1].end, fin), 3)
    return sortie


def _normaliser(mot: str) -> str:
    """Forme de comparaison : minuscules, sans accents ni ponctuation."""
    import unicodedata
    decompose = unicodedata.normalize("NFKD", mot.lower())
    return "".join(c for c in decompose
                   if c.isalnum() and not unicodedata.combining(c))


def aligner(texte: str, transcrits: list[CaptionWord],
            seuil: float = 0.5) -> list[CaptionWord] | None:
    """Cale les mots du texte connu sur les horodatages d'une transcription.

    Le texte affiché reste celui de l'utilisateur — son orthographe, sa
    ponctuation, ses noms propres — et la transcription ne sert qu'à savoir
    QUAND chaque mot est prononcé. Un modèle de reconnaissance écrit
    « blacque Unlimited » ; on veut afficher « blvckUnlimited », au bon moment.

    Les mots non reconnus sont placés entre leurs voisins reconnus, au prorata
    de leurs syllabes. Renvoie None si moins de `seuil` des mots se
    correspondent : l'alignement n'est alors pas digne de confiance, et
    l'appelant doit retomber sur la répartition proportionnelle.
    """
    from difflib import SequenceMatcher

    connus = tokens(texte)
    if not connus or not transcrits:
        return None

    a = [_normaliser(m) for m in connus]
    b = [_normaliser(m.text) for m in transcrits]
    correspondance: dict[int, int] = {}
    for bloc in SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks():
        for k in range(bloc.size):
            correspondance[bloc.a + k] = bloc.b + k

    if len(correspondance) < seuil * len(connus):
        return None

    sortie: list[CaptionWord | None] = [None] * len(connus)
    for i, j in correspondance.items():
        t = transcrits[j]
        sortie[i] = CaptionWord(text=connus[i], start=t.start, end=t.end)

    # Combler les trous : chaque série de mots non reconnus occupe l'intervalle
    # laissé entre ses deux voisins reconnus.
    i = 0
    while i < len(connus):
        if sortie[i] is not None:
            i += 1
            continue
        j = i
        while j < len(connus) and sortie[j] is None:
            j += 1
        gauche = sortie[i - 1].end if i > 0 and sortie[i - 1] else transcrits[0].start
        droite = sortie[j].start if j < len(connus) and sortie[j] else transcrits[-1].end
        if droite <= gauche:
            droite = gauche + 0.12 * (j - i)
        pieces = repartir(" ".join(connus[i:j]), gauche, droite)
        # `repartir` re-découpe le texte : on retrouve les mêmes jetons.
        for k, piece in enumerate(pieces[: j - i]):
            sortie[i + k] = CaptionWord(text=connus[i + k], start=piece.start,
                                        end=piece.end)
        for k in range(i + len(pieces), j):      # filet : jamais de trou
            sortie[k] = CaptionWord(text=connus[k], start=droite, end=droite)
        i = j

    return [m for m in sortie if m is not None]


async def bornes_de_parole(audio: Path, duree: float | None = None,
                           seuil_db: float = -40.0) -> tuple[float, float]:
    """Début et fin de la parole dans `audio`, silences d'attaque et de queue
    exclus. Retombe sur (0, durée) si la détection n'aboutit pas."""
    proc = await asyncio.create_subprocess_exec(
        "ffmpeg", "-hide_banner", "-nostats", "-i", str(audio),
        "-af", f"silencedetect=noise={seuil_db}dB:d=0.12",
        "-f", "null", "-",
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    _, err = await proc.communicate()
    journal = (err or b"").decode(errors="replace")

    if duree is None:
        m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", journal)
        duree = (int(m.group(1)) * 3600 + int(m.group(2)) * 60
                 + float(m.group(3))) if m else 0.0
    if not duree:
        return 0.0, 0.0

    debuts = [float(x) for x in re.findall(r"silence_start:\s*(-?[\d.]+)", journal)]
    fins = [float(x) for x in re.findall(r"silence_end:\s*([\d.]+)", journal)]

    debut, fin = 0.0, duree
    # Silence d'attaque : un silence qui commence au tout début du fichier.
    if debuts and debuts[0] <= 0.05 and fins:
        debut = fins[0]
    # Silence de queue : un silence ouvert qui ne se referme pas avant la fin.
    if len(debuts) > len(fins):
        fin = debuts[-1]
    elif debuts and fins and fins[-1] >= duree - 0.05 and debuts[-1] > debut:
        fin = debuts[-1]

    if fin - debut < 0.2:                     # détection aberrante : on renonce
        return 0.0, duree
    return round(debut, 3), round(fin, 3)


def regrouper(mots: list[CaptionWord], *, max_mots: int = 3,
              max_car: int = 22, ecart_max: float = 0.55) -> list[list[CaptionWord]]:
    """Regroupe les mots en lignes affichées ensemble.

    Une ligne se ferme quand elle atteint `max_mots` ou `max_car` caractères,
    après une fin de phrase, ou avant un silence plus long que `ecart_max` :
    on ne laisse jamais une ligne à l'écran pendant que personne ne parle.
    """
    groupes: list[list[CaptionWord]] = []
    courant: list[CaptionWord] = []
    for mot in mots:
        if courant:
            longueur = sum(len(m.text) + 1 for m in courant) + len(mot.text)
            silence = mot.start - courant[-1].end
            if (len(courant) >= max_mots or longueur > max_car
                    or silence > ecart_max
                    or _FIN_DE_PHRASE.search(courant[-1].text)):
                groupes.append(courant)
                courant = []
        courant.append(mot)
    if courant:
        groupes.append(courant)
    return groupes
