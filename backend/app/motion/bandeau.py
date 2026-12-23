"""Bandeaux nom / fonction, rendus en ASS par libass.

Un bandeau se pose PAR-DESSUS une image tournée. En Remotion, il faudrait une
vidéo à canal alpha puis une composition — fragile et coûteux. libass dessine
des formes, anime un masque avec easing, et ajuste une plaque de fond à la
largeur du texte (mode « boîte opaque ») : tout ce qu'il faut, dans la passe
d'incrustation qui grave déjà sous-titres et filigrane.

Même langage visuel que le carton de titre (remotion/src/motion/TitleCard.tsx) :
une barre d'accent verticale qui se dresse, puis le texte révélé de gauche à
droite. Un habillage cohérent répète ses gestes.

Chorégraphie, relative à l'apparition du bandeau :
  0,00  la barre d'accent se dresse
  0,10  le nom est révélé de gauche à droite (masque qui s'ouvre, décéléré)
  0,22  la fonction suit
  fin   les masques se referment vers la gauche, en accélérant
"""
from __future__ import annotations

from ..captions.ass import _couleur, _echapper, _temps
from .schema import LowerThird

#: Tenue maximale : au-delà, un bandeau encombre l'image sans rien apprendre.
_TENUE_MAX = 5.0
_SORTIE = 0.3


def ligne_de_base(*, vertical: bool, avec_sous_titres: bool) -> float:
    """Bas du bandeau, en fraction de la hauteur.

    Les sous-titres occupent une bande qui se termine à 72 % de la hauteur :
    le bandeau se place au-dessus quand il y en a. En vertical, il ne descend
    jamais sous 72 % — le cinquième inférieur est masqué par l'interface des
    applications sociales.
    """
    if avec_sous_titres:
        return 0.60 if vertical else 0.58
    return 0.72 if vertical else 0.84


def _taille(texte: str, largeur: float, maximum: float) -> float:
    """Taille de police qui fait tenir le texte (≈ 0,6 em par caractère gras)."""
    return min(maximum, largeur / max(1, len(texte) * 0.6))


def construire(bandeaux: list[tuple[float, float, LowerThird]], *, w: int, h: int,
               accent: str, font: str, fond: str = "#0A0A0A",
               texte: str = "#F1EBDF", secondaire: str = "#C9C1B4",
               vertical: bool, avec_sous_titres: bool, gras: bool = True) -> str:
    """Document ASS de tous les bandeaux d'un montage.

    `bandeaux` : (début du plan, fin du plan, bandeau), en secondes, dans la
    vidéo assemblée.
    """
    u = min(w, h) / 100
    # En vertical, l'écran d'un téléphone est petit et les sous-titres font
    # 7,5 unités : un bandeau à la taille « télévision » y paraîtrait chétif.
    k = 1.22 if vertical else 1.0
    x0 = 7 * u                                   # marge gauche
    barre_l = 0.9 * u
    tx = x0 + barre_l + 2.2 * u                  # début du texte
    marge = 0.8 * u                              # bourrage de la plaque
    largeur_utile = w - tx - 6 * u
    base = ligne_de_base(vertical=vertical, avec_sous_titres=avec_sous_titres)

    police = _echapper(font).replace(",", " ")
    plaque = _couleur(fond, alpha=0x33)          # ~80 % opaque : lisible partout
    entete = (
        "[Script Info]\nScriptType: v4.00+\n"
        f"PlayResX: {w}\nPlayResY: {h}\n"
        "WrapStyle: 2\nScaledBorderAndShadow: yes\nYCbCr Matrix: TV.709\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
        "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        # BorderStyle 3 : boîte opaque peinte dans OutlineColour, bourrage = Outline.
        f"Style: LTNom,{police},{round(4.4 * k * u)},{_couleur(texte)},{_couleur(texte)},"
        f"{plaque},{plaque},{-1 if gras else 0},0,0,0,100,100,0,0,3,{round(marge)},0,7,0,0,0,1\n"
        f"Style: LTRole,{police},{round(3.2 * k * u)},{_couleur(secondaire)},"
        f"{_couleur(secondaire)},{plaque},{plaque},0,0,0,0,100,100,0,0,3,"
        f"{round(marge)},0,7,0,0,0,1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, "
        "Effect, Text\n"
    )

    lignes: list[str] = []
    for debut_plan, fin_plan, b in bandeaux:
        duree_plan = fin_plan - debut_plan
        t0 = debut_plan + min(0.35, duree_plan * 0.15)    # après le fondu d'entrée
        t1 = min(fin_plan - min(0.25, duree_plan * 0.1), t0 + _TENUE_MAX)
        if t1 - t0 < 0.9:
            continue
        sortie_ms = round((t1 - t0 - _SORTIE) * 1000)
        fin_ms = round((t1 - t0) * 1000)

        nom = _echapper(b.name.strip())
        role = _echapper(b.role.strip()) if b.role and b.role.strip() else None
        t_nom = _taille(nom, largeur_utile, 4.4 * k * u)
        t_role = _taille(role, largeur_utile, 3.2 * k * u) if role else 0
        h_nom = t_nom * 1.22 + 2 * marge
        h_role = (t_role * 1.22 + 2 * marge) if role else 0
        ecart = 0.5 * u if role else 0
        hauteur = h_nom + ecart + h_role
        haut = h * base - hauteur

        def evenement(style: str, couche: int, balises: str, contenu: str) -> str:
            return (f"Dialogue: {couche},{_temps(t0)},{_temps(t1)},{style},,0,0,0,,"
                    f"{{{balises}}}{contenu}")

        # Barre d'accent : se dresse depuis le haut (ancrage \an7), se replie à la sortie.
        bh = round(hauteur)
        lignes.append(evenement(
            "LTNom", 2,
            f"\\an7\\pos({round(x0)},{round(haut)})\\p1\\bord0\\shad0"
            f"\\1c{_couleur(accent)}\\fscy0"
            f"\\t(0,300,0.5,\\fscy100)\\t({sortie_ms},{fin_ms},1.6,\\fscy0)",
            f"m 0 0 l {round(barre_l)} 0 {round(barre_l)} {bh} 0 {bh}{{\\p0}}"))

        def revele(style: str, y: float, taille: float, contenu: str, decalage_ms: int) -> str:
            # Masque rectangulaire qui s'ouvre vers la droite (décéléré) puis se
            # referme vers la gauche (accéléré). La plaque est révélée avec le texte.
            g = round(tx - marge - 2)
            fe = sortie_ms + decalage_ms // 2
            return evenement(
                style, 1,
                f"\\an7\\pos({round(tx)},{round(y + marge)})\\fs{round(taille)}"
                f"\\clip({g},0,{g},{h})"
                f"\\t({100 + decalage_ms},{550 + decalage_ms},0.45,\\clip({g},0,{w},{h}))"
                f"\\t({fe},{min(fin_ms, fe + 300)},1.6,\\clip({g},0,{g},{h}))",
                contenu)

        lignes.append(revele("LTNom", haut, t_nom, nom, 0))
        if role:
            lignes.append(revele("LTRole", haut + h_nom + ecart, t_role, role, 120))

    return entete + "\n".join(lignes) + ("\n" if lignes else "")
