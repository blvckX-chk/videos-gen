// Outro : la marque et l'appel à l'action.
//
// Chorégraphie (secondes) :
//   0,00  le logo surgit
//   0,30  le titre est dévoilé par masque
//   0,55  les lignes d'action entrent l'une après l'autre (décalage)
//   0,95  un trait d'accent se trace sous la première — c'est elle qu'on retient
//   fin   l'image reste : c'est la dernière chose vue, elle ne s'efface pas
import React from "react";
import { AbsoluteFill, interpolate, useCurrentFrame, useVideoConfig } from "remotion";
import { ajuste, Logo, Revele } from "./primitives";
import type { MotionTheme } from "./theme";
import { alpha, pilePolices } from "./theme";
import { anim, duree, ease, ressortLogo, unite } from "./tokens";

export type OutroData = {
  /** invitation : « Rejoignez-nous », « Inscrivez-vous »… */
  title?: string;
  /** lignes d'action : site, compte, téléphone — trois au plus */
  lines?: string[];
};

export const Outro: React.FC<{ data: OutroData; theme: MotionTheme }> = ({ data, theme }) => {
  const frame = useCurrentFrame();
  const { fps, width, height, durationInFrames } = useVideoConfig();
  const u = unite(width, height);
  const police = pilePolices(theme.font);
  const lignes = (data.lines ?? []).filter((l) => l.trim()).slice(0, 3);

  const logo = ressortLogo(frame, fps, 0.0);
  const titre = anim(frame, fps, 0.3, duree.moyen);
  const trait = anim(frame, fps, 0.95, duree.moyen);
  const lueur = interpolate(frame, [0, durationInFrames], [1.0, 1.1], { easing: ease.standard });

  const largeurUtile = width - 16 * u;
  const tailleTitre = data.title ? ajuste(data.title, largeurUtile, 8.5 * u) : 0;
  const tailleLigne = Math.min(5.6 * u, ...lignes.map((l) => ajuste(l, largeurUtile, 5.6 * u, 0.55)));

  return (
    <AbsoluteFill style={{ background: theme.bg }}>
      <AbsoluteFill style={{
        background: `radial-gradient(60% 40% at 50% 38%, ${alpha(theme.accent, 0.2)} 0%, transparent 70%)`,
        transform: `scale(${lueur})`,
      }} />
      <AbsoluteFill style={{
        alignItems: "center", justifyContent: "center", flexDirection: "column",
        gap: 3 * u, padding: `0 ${8 * u}px`, textAlign: "center",
      }}>
        <div style={{ opacity: Math.min(1, logo * 1.5), transform: `scale(${0.85 + 0.15 * logo})` }}>
          <Logo theme={theme} hauteur={16 * u} u={u} />
        </div>

        {data.title ? (
          <Revele p={titre}>
            <div style={{
              fontFamily: police, fontWeight: 700, fontSize: tailleTitre, color: theme.fg,
              letterSpacing: "-0.02em", lineHeight: 1.08, marginTop: 2 * u,
            }}>{data.title}</div>
          </Revele>
        ) : null}

        <div style={{ display: "flex", flexDirection: "column", alignItems: "center", gap: 1.6 * u }}>
          {lignes.map((ligne, i) => {
            const p = anim(frame, fps, 0.55 + i * duree.decalage * 1.5, duree.moyen);
            return (
              <div key={i} style={{
                fontFamily: police, fontSize: tailleLigne,
                fontWeight: i === 0 ? 700 : 500,
                color: i === 0 ? theme.fg : theme.muted,
                opacity: p, transform: `translateY(${(1 - p) * 2 * u}px)`,
                position: "relative", paddingBottom: i === 0 ? 1.2 * u : 0,
              }}>
                {ligne}
                {i === 0 ? (
                  <div style={{
                    position: "absolute", left: 0, right: 0, bottom: 0, height: 0.55 * u,
                    borderRadius: u, background: theme.accent,
                    transform: `scaleX(${trait})`, transformOrigin: "left center",
                  }} />
                ) : null}
              </div>
            );
          })}
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
