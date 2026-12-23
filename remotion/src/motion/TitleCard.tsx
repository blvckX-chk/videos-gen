// Carton de titre : ouvre un chapitre du montage.
//
// Chorégraphie (secondes) :
//   0,00  la barre d'accent se dresse à gauche du bloc
//   0,12  le surtitre apparaît
//   0,22  chaque ligne du titre est dévoilée, en décalé
//   fin   le bloc glisse vers la gauche et s'efface en accélérant
import React from "react";
import { AbsoluteFill, useCurrentFrame, useVideoConfig } from "remotion";
import { ajuste, Revele } from "./primitives";
import type { MotionTheme } from "./theme";
import { alpha, pilePolices } from "./theme";
import { anim, duree, sortie, unite } from "./tokens";

export type TitleCardData = {
  /** surtitre court : « Chapitre 2 », « Jour 1 »… */
  kicker?: string;
  /** titre ; un saut de ligne sépare les lignes */
  title: string;
};

export const TitleCard: React.FC<{ data: TitleCardData; theme: MotionTheme }> = ({ data, theme }) => {
  const frame = useCurrentFrame();
  const { fps, width, height, durationInFrames } = useVideoConfig();
  const u = unite(width, height);
  const police = pilePolices(theme.font);
  const lignes = (data.title || "").split("\n").map((l) => l.trim()).filter(Boolean);

  const barre = anim(frame, fps, 0.0, duree.court);
  const surtitre = anim(frame, fps, 0.12, duree.court);
  const fin = sortie(frame, fps, durationInFrames);
  const taille = ajuste(lignes.join("\n"), width - 26 * u, 9 * u);

  return (
    <AbsoluteFill style={{
      background: `linear-gradient(160deg, ${theme.bg2} 0%, ${theme.bg} 70%)`,
    }}>
      <AbsoluteFill style={{
        justifyContent: "center", padding: `0 ${9 * u}px`,
        opacity: 1 - fin, transform: `translateX(${-4 * u * fin}px)`,
      }}>
        <div style={{ display: "flex", gap: 3.2 * u, alignItems: "stretch" }}>
          <div style={{
            width: 0.9 * u, borderRadius: u, background: theme.accent, flexShrink: 0,
            transform: `scaleY(${barre})`, transformOrigin: "top center",
          }} />
          <div style={{ display: "flex", flexDirection: "column", gap: 1.6 * u }}>
            {data.kicker ? (
              <div style={{
                fontFamily: police, fontSize: 3.1 * u, fontWeight: 700,
                letterSpacing: "0.18em", textTransform: "uppercase", color: theme.accent,
                opacity: surtitre, transform: `translateY(${(1 - surtitre) * u}px)`,
              }}>{data.kicker}</div>
            ) : null}
            {lignes.map((ligne, i) => (
              <Revele key={i} p={anim(frame, fps, 0.22 + i * duree.decalage, duree.moyen)}>
                <div style={{
                  fontFamily: police, fontWeight: 800, fontSize: taille, color: theme.fg,
                  letterSpacing: "-0.025em", lineHeight: 1.04,
                  textShadow: `0 ${0.3 * u}px ${2 * u}px ${alpha("#000000", 0.25)}`,
                }}>{ligne}</div>
              </Revele>
            ))}
          </div>
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
