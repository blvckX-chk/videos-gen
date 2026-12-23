"""Document ASS des sous-titres animés, rendu par libass dans FFmpeg.

Pourquoi ASS plutôt qu'un `drawtext` par mot : un montage d'une minute compte
deux cents mots. Deux cents filtres `drawtext` font un graphe énorme, lent et
fragile ; un document ASS est rendu en une seule passe par libass, qui gère
nativement le contour, l'ombre, les fondus et l'animation des propriétés.

Ce qui fait qu'une animation ne « sent pas l'automatique », c'est l'easing.
`\\t(t1,t2,accel,…)` accepte un coefficient d'accélération : inférieur à 1, le
mouvement décélère (entrée qui se pose) ; supérieur à 1, il accélère (sortie
qui s'efface). Toutes les animations ci-dessous en portent un, jamais 1.
"""
from __future__ import annotations

from .schema import CaptionLook, CaptionStyle, CaptionWord
from .timing import regrouper

#: Avance de l'apparition sur la parole : l'œil doit trouver le texte au moment
#: où l'oreille entend le mot, pas après. ~50 ms est imperceptible et suffit.
_AVANCE = 0.05
#: Le groupe reste affiché un instant après le dernier mot, sans jamais
#: chevaucher le groupe suivant.
_TRAINE = 0.25


def _couleur(hexa: str, alpha: int = 0) -> str:
    """#RRGGBB → &HAABBGGRR, l'ordre inversé qu'attend ASS."""
    h = hexa.strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    if len(h) != 6 or any(c not in "0123456789abcdefABCDEF" for c in h):
        h = "FFFFFF"
    rr, gg, bb = h[0:2], h[2:4], h[4:6]
    return f"&H{alpha:02X}{bb}{gg}{rr}".upper()


def _temps(s: float) -> str:
    """Secondes → H:MM:SS.cc (ASS compte en centièmes)."""
    s = max(0.0, s)
    cs = int(round(s * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    sec, cs = divmod(cs, 100)
    return f"{h}:{m:02d}:{sec:02d}.{cs:02d}"


def _echapper(texte: str) -> str:
    """Neutralise ce qu'ASS interpréterait : accolades (blocs de balises) et
    barre oblique inverse (séquences \\N, \\h…). Un sous-titre ne doit jamais
    pouvoir injecter de balise, même si le texte vient d'un utilisateur."""
    return (texte.replace("\\", "＼").replace("{", "(").replace("}", ")")
                 .replace("\n", " ").replace("\r", " "))


def dimensions_texte(w: int, h: int) -> tuple[int, int]:
    """Taille de police et nombre de caractères par ligne pour ce cadre.

    La taille suit le petit côté du cadre : un sous-titre doit rester lisible
    sur téléphone en vertical, sans écraser l'image en paysage.
    """
    taille = max(12, round(min(w, h) * 0.075))
    # Largeur utile ≈ 88 % ; une capitale grasse fait ≈ 0,6 fois la taille.
    car_par_ligne = max(8, int((w * 0.88) / (taille * 0.6)))
    return taille, car_par_ligne


#: Durée minimale d'affichage d'une ligne : en dessous, l'œil ne la lit pas.
_AFFICHAGE_MIN = 0.12


def _intervalles(groupes: list[list[CaptionWord]]) -> list[tuple[float, float]]:
    """Intervalle d'affichage de chaque groupe, sans aucun chevauchement.

    Chaque ligne apparaît un peu avant son premier mot (`_AVANCE`) et s'attarde
    un peu après le dernier (`_TRAINE`) — mais jamais au point de recouvrir la
    suivante : deux lignes simultanées, libass les empile, et l'écran
    tressaute à chaque changement de ligne. Le calcul est séquentiel pour le
    garantir, quel que soit l'espacement des mots.
    """
    sortie: list[tuple[float, float]] = []
    fin_precedente = 0.0
    for gi, groupe in enumerate(groupes):
        debut = max(fin_precedente, groupe[0].start - _AVANCE, 0.0)
        fin = groupe[-1].end + _TRAINE
        if gi + 1 < len(groupes):
            # La ligne suivante prend le relais à son apparition, pas après.
            fin = min(fin, groupes[gi + 1][0].start - _AVANCE)
        fin = max(fin, debut + _AFFICHAGE_MIN)
        sortie.append((round(debut, 3), round(fin, 3)))
        fin_precedente = fin
    return sortie


def construire(mots: list[CaptionWord], look: CaptionLook, w: int, h: int,
               *, uppercase: bool = False) -> str:
    """Document ASS complet pour ces mots, ce look et ce cadre."""
    taille, car_par_ligne = dimensions_texte(w, h)
    contour = max(1, round(taille * 0.08))
    ombre = max(0, round(taille * 0.04))
    marge_lat = round(w * 0.06)
    marge_bas = round(h * (1 - look.baseline))

    principale = _couleur(look.color)
    accent = _couleur(look.accent)

    entete = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {w}\n"
        f"PlayResY: {h}\n"
        # Retour à la ligne intelligent en filet de sécurité : si un groupe est
        # trop long pour le cadre, libass le coupe plutôt que de le tronquer.
        "WrapStyle: 0\n"
        "ScaledBorderAndShadow: yes\n"
        "YCbCr Matrix: TV.709\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Caption,{_echapper(look.font).replace(',', ' ')},{taille},"
        f"{principale},{principale},{_couleur(look.outline)},"
        f"{_couleur(look.outline, alpha=0x70)},"
        f"{-1 if look.bold else 0},0,0,0,100,100,0,0,1,{contour},{ombre},2,"
        f"{marge_lat},{marge_lat},{marge_bas},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text\n"
    )

    def affiche(mot: str) -> str:
        return _echapper(mot.upper() if uppercase else mot)

    groupes = regrouper(mots, max_mots=look.max_words, max_car=car_par_ligne)
    lignes: list[str] = []
    for gi, (groupe, (debut, fin)) in enumerate(zip(groupes, _intervalles(groupes))):
        if look.style is CaptionStyle.SIMPLE or len(groupe) == 0:
            texte = " ".join(affiche(m.text) for m in groupe)
            lignes.append(
                f"Dialogue: 0,{_temps(debut)},{_temps(fin)},Caption,,0,0,0,,"
                "{\\fad(80,90)\\fscx94\\fscy94\\t(0,160,0.5,\\fscx100\\fscy100)}"
                f"{texte}")
            continue

        # Style POP : un événement par mot prononcé. Le groupe entier reste
        # affiché, seul le mot courant change de couleur et rebondit.
        for i, mot in enumerate(groupe):
            premier, dernier = i == 0, i == len(groupe) - 1
            # Bornés par l'intervalle du groupe : un mot ne peut pas déborder
            # sur la ligne précédente ou suivante.
            e_debut = debut if premier else max(debut, mot.start)
            e_fin = fin if dernier else min(fin, groupe[i + 1].start)
            if e_fin <= e_debut:
                continue

            # L'entrée du groupe (le texte se pose en décélérant) n'est jouée
            # qu'au premier mot : rejouée à chaque mot, la ligne tressauterait.
            if premier:
                fondu = "\\fad(70,90)" if dernier else "\\fad(70,0)"
                echelle = "\\fscx86\\fscy86\\t(0,150,0.55,\\fscx100\\fscy100)"
            else:
                fondu = "\\fad(0,90)" if dernier else ""
                echelle = "\\fscx100\\fscy100"

            morceaux = []
            for j, autre in enumerate(groupe):
                if j == i:
                    # Le mot prononcé s'allume et rebondit : il monte vite
                    # (accel < 1) puis redescend en douceur (accel > 1).
                    morceaux.append(
                        f"{{\\c{accent}\\t(0,90,0.6,\\fscx112\\fscy112)"
                        f"\\t(90,220,1.4,\\fscx100\\fscy100)}}"
                        f"{affiche(autre.text)}"
                        # Les \t sont relatifs au début de l'événement : en
                        # répétant l'échelle d'entrée ici, les mots suivants
                        # restent synchrones avec ceux qui précèdent.
                        f"{{\\c{principale}{echelle}}}")
                else:
                    morceaux.append(affiche(autre.text))
            texte = " ".join(morceaux)
            lignes.append(
                f"Dialogue: 0,{_temps(e_debut)},{_temps(e_fin)},Caption,,0,0,0,,"
                f"{{{fondu}{echelle}}}{texte}")

    return entete + "\n".join(lignes) + ("\n" if lignes else "")
