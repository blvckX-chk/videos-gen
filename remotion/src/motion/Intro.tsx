// Intro : révélation de la marque.
//
// Chorégraphie (secondes) :
//   0,00  la barre d'accent balaie de gauche à droite
//   0,20  le logo surgit — seul élément à rebondir, c'est l'événement
//   0,50  le titre est dévoilé par masque
//   0,72  l'accroche suit, plus discrète
//   fin   l'ensemble monte légèrement et s'efface en accélérant
import React from "react";
import { AbsoluteFill, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import { ajuste, Logo, Revele } from "./primitives";
import type { MotionTheme } from "./theme";
import { alpha, pilePolices } from "./theme";
import { anim, duree, ease, ressortLogo, sortie, unite } from "./tokens";

export type IntroData = {
  /** titre optionnel sous le logo : événement, campagne, produit */
  title?: string;
  /** accroche */
  subtitle?: string;
};

export const Intro: React.FC<{ data: IntroData; theme: MotionTheme }> = ({ data, theme }) => {
  const frame = useCurrentFrame();
  const { fps, width, height, durationInFrames } = useVideoConfig();
  const u = unite(width, height);
  const police = pilePolices(theme.font);

  const barre = anim(frame, fps, 0.0, duree.moyen);
  const logo = ressortLogo(frame, fps, 0.2);
  const titre = anim(frame, fps, 0.5, duree.moyen);
  const accroche = anim(frame, fps, 0.72, duree.moyen);
  const fin = sortie(frame, fps, durationInFrames);
  // La lueur de fond dérive lentement : l'image vit sans rien demander à l'œil.
  const lueur = interpolate(frame, [0, durationInFrames], [0.92, 1.12],
    { easing: ease.standard });

  const largeurUtile = width - 16 * u;
  const tailleTitre = data.title ? ajuste(data.title, largeurUtile, 9.5 * u) : 0;

  return (
    <AbsoluteFill style={{ background: theme.bg }}>
      <AbsoluteFill style={{
        background: `radial-gradient(55% 38% at 50% 45%, ${alpha(theme.accent, 0.24)} 0%, transparent 72%)`,
        transform: `scale(${lueur})`, opacity: 1 - fin,
      }} />
      <AbsoluteFill style={{
        alignItems: "center", justifyContent: "center", flexDirection: "column",
        gap: 3.2 * u, padding: `0 ${8 * u}px`, textAlign: "center",
        opacity: 1 - fin, transform: `translateY(${-3 * u * fin}px)`,
      }}>
        <div style={{
          opacity: Math.min(1, logo * 1.5),
          transform: `scale(${0.82 + 0.18 * logo})`,
        }}>
          <Logo theme={theme} hauteur={19 * u} u={u} />
        </div>

        <div style={{
          width: 26 * u, height: 0.85 * u, borderRadius: u, background: theme.accent,
          transform: `scaleX(${barre})`, transformOrigin: "left center",
        }} />

        {data.title ? (
          <Revele p={titre}>
            <div style={{
              fontFamily: police, fontWeight: 700, fontSize: tailleTitre,
              color: theme.fg, letterSpacing: "-0.02em", lineHeight: 1.08,
            }}>{data.title}</div>
          </Revele>
        ) : null}

        {data.subtitle ? (
          <div style={{
            fontFamily: police, fontSize: 4.4 * u, color: theme.muted, lineHeight: 1.35,
            maxWidth: 80 * u, opacity: accroche,
            transform: `translateY(${(1 - accroche) * 1.6 * u}px)`,
          }}>{data.subtitle}</div>
        ) : null}
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
