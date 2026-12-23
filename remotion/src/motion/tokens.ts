// Jetons de mouvement — le système qui distingue un habillage de marque d'une
// suite d'effets.
//
// Trois règles, appliquées par tous les composants :
//   1. Rien ne bouge en linéaire. Une entrée décélère (elle arrive et se pose),
//      une sortie accélère (elle part et s'efface).
//   2. Une sortie dure environ 60 % d'une entrée : on laisse le temps de voir
//      arriver, on ne retient pas le regard sur ce qui s'en va.
//   3. Les éléments d'un même ensemble entrent en décalé, jamais d'un bloc :
//      l'œil suit une hiérarchie au lieu de tout recevoir à la fois.
import { Easing, interpolate, spring } from "remotion";

/** Courbes d'accélération nommées. */
export const ease = {
  /** Entrée : arrive vite et se pose — « expo out ». */
  entree: Easing.bezier(0.16, 1, 0.3, 1),
  /** Sortie : démarre doucement et s'efface vite — « expo in ». */
  sortie: Easing.bezier(0.7, 0, 0.84, 0),
  /** Passage d'un état à un autre, symétrique. */
  standard: Easing.bezier(0.65, 0, 0.35, 1),
};

/** Durées, en secondes. */
export const duree = {
  micro: 0.18,
  court: 0.4,
  moyen: 0.65,
  long: 1.1,
  /** Décalage entre deux éléments d'un même ensemble. */
  decalage: 0.09,
  /** Sortie : ~60 % d'une entrée moyenne. */
  sortie: 0.4,
};

/**
 * Progression 0→1 d'une animation qui commence à `debut` secondes et dure
 * `longueur` secondes, avec la courbe donnée. Bornée : avant, 0 ; après, 1.
 */
export function anim(frame: number, fps: number, debut: number, longueur: number,
                     courbe: (t: number) => number = ease.entree): number {
  return interpolate(frame, [debut * fps, (debut + longueur) * fps], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing: courbe,
  });
}

/**
 * Progression de sortie : 0 tant que l'élément est là, 1 quand il a disparu.
 * La sortie occupe les `duree.sortie` dernières secondes de la composition.
 */
export function sortie(frame: number, fps: number, total: number,
                       longueur: number = duree.sortie): number {
  const debut = total / fps - longueur;
  return anim(frame, fps, debut, longueur, ease.sortie);
}

/**
 * Ressort à léger dépassement, réservé au logo : c'est le seul élément qui a
 * droit à un rebond, pour qu'il garde son caractère d'événement.
 */
export function ressortLogo(frame: number, fps: number, debut: number): number {
  return spring({
    frame: frame - debut * fps,
    fps,
    config: { damping: 13, stiffness: 120, mass: 0.7 },
  });
}

/**
 * Unité de mesure : 1 % du petit côté du cadre. Tout est dimensionné en
 * unités, pour qu'un composant garde ses proportions en 9:16, 1:1 et 16:9.
 */
export function unite(width: number, height: number): number {
  return Math.min(width, height) / 100;
}
