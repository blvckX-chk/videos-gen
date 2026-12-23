// Primitives d'habillage partagées par tous les composants.
import React from "react";
import { Img } from "remotion";
import type { MotionTheme } from "./theme";
import { pilePolices } from "./theme";

/**
 * Révélation par masque : le contenu monte depuis l'intérieur d'une fenêtre
 * qui le cache. C'est le geste de base de la typographie de marque — le texte
 * ne « fond » pas à l'écran, il est dévoilé.
 */
export const Revele: React.FC<{ p: number; children: React.ReactNode }> = ({ p, children }) => (
  <div style={{ overflow: "hidden", paddingBottom: "0.1em", marginBottom: "-0.1em" }}>
    <div style={{ transform: `translateY(${(1 - p) * 110}%)`, willChange: "transform" }}>
      {children}
    </div>
  </div>
);

/**
 * Logo de la marque, ou logotype de repli : le nom de la marque ponctué d'un
 * point d'accent. Sans logo fourni, l'habillage reste celui d'une marque, pas
 * celui d'un gabarit vide.
 */
export const Logo: React.FC<{ theme: MotionTheme; hauteur: number; u: number }> = (
  { theme, hauteur, u },
) => {
  if (theme.logo) {
    return (
      <Img src={theme.logo}
        style={{ height: hauteur, maxWidth: 72 * u, objectFit: "contain", display: "block" }} />
    );
  }
  // La taille du logotype s'adapte à la longueur du nom : un nom long ne doit
  // jamais déborder du cadre.
  const nom = theme.brandName || "";
  const taille = Math.min(hauteur * 0.62, (80 * u) / Math.max(1, nom.length * 0.6));
  return (
    <div style={{
      fontFamily: pilePolices(theme.font), fontWeight: 800, fontSize: taille,
      color: theme.fg, letterSpacing: "-0.03em", lineHeight: 1, whiteSpace: "nowrap",
    }}>
      {nom}<span style={{ color: theme.accent }}>.</span>
    </div>
  );
};

/** Taille de police qui fait tenir `texte` dans `largeur`, plafonnée à `max`. */
export function ajuste(texte: string, largeur: number, max: number, chasse = 0.58): number {
  const plusLongue = texte.split("\n").reduce((a, l) => Math.max(a, l.length), 1);
  return Math.min(max, largeur / (plusLongue * chasse));
}
