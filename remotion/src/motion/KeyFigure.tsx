// Chiffre clé : un nombre qui compte jusqu'à sa valeur.
//
// Chorégraphie (secondes) :
//   0,15  le compteur démarre et ralentit en approchant de sa valeur
//   0,55  le libellé apparaît
//   0,95  un trait d'accent se trace sous le nombre
//   fin   l'ensemble s'efface en accélérant
//
// Détail qui sépare un travail soigné d'un gabarit : les chiffres sont à chasse
// fixe (`tabular-nums`). Sinon, chaque chiffre ayant sa propre largeur, le
// nombre tremble horizontalement pendant tout le comptage.
import React from "react";
import { AbsoluteFill, useCurrentFrame, useVideoConfig } from "remotion";
import type { MotionTheme } from "./theme";
import { alpha, pilePolices } from "./theme";
import { anim, duree, sortie, unite } from "./tokens";

export type KeyFigureData = {
  value: number;
  /** avant le nombre : « + », « × »… */
  prefix?: string;
  /** après le nombre : « % », « k », « FCFA »… */
  suffix?: string;
  /** ce que le nombre mesure */
  label: string;
  decimals?: number;
};

/** Format français : espace fine insécable entre les milliers, virgule décimale. */
export function formatFr(n: number, decimales: number): string {
  return new Intl.NumberFormat("fr-FR", {
    minimumFractionDigits: decimales,
    maximumFractionDigits: decimales,
  }).format(n);
}

export const KeyFigure: React.FC<{ data: KeyFigureData; theme: MotionTheme }> = ({ data, theme }) => {
  const frame = useCurrentFrame();
  const { fps, width, height, durationInFrames } = useVideoConfig();
  const u = unite(width, height);
  const police = pilePolices(theme.font);
  const decimales = Math.max(0, Math.min(3, data.decimals ?? 0));

  const compte = anim(frame, fps, 0.15, duree.long * 1.25);
  const libelle = anim(frame, fps, 0.55, duree.moyen);
  const trait = anim(frame, fps, 0.95, duree.moyen);
  const fin = sortie(frame, fps, durationInFrames);

  const valeur = (data.value || 0) * compte;
  const texteFinal = `${data.prefix ?? ""}${formatFr(data.value || 0, decimales)}${data.suffix ?? ""}`;
  // Taille fixée sur la valeur FINALE : le nombre ne change pas de taille en comptant.
  // Un chiffre gras à chasse fixe fait ~0,7 em : estimer plus étroit ferait
  // déborder le nombre dans la marge.
  const taille = Math.min(24 * u, (width - 16 * u) / Math.max(1, texteFinal.length * 0.72));

  return (
    <AbsoluteFill style={{ background: theme.bg }}>
      <AbsoluteFill style={{
        background: `radial-gradient(50% 35% at 50% 46%, ${alpha(theme.accent, 0.18)} 0%, transparent 70%)`,
        opacity: 1 - fin,
      }} />
      <AbsoluteFill style={{
        alignItems: "center", justifyContent: "center", flexDirection: "column",
        padding: `0 ${7 * u}px`, textAlign: "center",
        opacity: 1 - fin, transform: `translateY(${-2.5 * u * fin}px)`,
      }}>
        <div style={{
          fontFamily: police, fontWeight: 800, fontSize: taille, lineHeight: 1,
          letterSpacing: "-0.035em", color: theme.fg, fontVariantNumeric: "tabular-nums",
          whiteSpace: "nowrap", opacity: Math.min(1, compte * 6),
        }}>
          {data.prefix ? <span style={{ color: theme.accent }}>{data.prefix}</span> : null}
          {formatFr(valeur, decimales)}
          {data.suffix ? <span style={{ color: theme.accent }}>{data.suffix}</span> : null}
        </div>
        <div style={{
          width: 26 * u, height: 0.7 * u, borderRadius: u, background: theme.accent,
          marginTop: 3 * u, transform: `scaleX(${trait})`, transformOrigin: "center",
        }} />
        <div style={{
          fontFamily: police, fontSize: 4.2 * u, fontWeight: 500, color: theme.muted,
          lineHeight: 1.3, maxWidth: 82 * u, marginTop: 3 * u,
          opacity: libelle, transform: `translateY(${(1 - libelle) * 1.6 * u}px)`,
        }}>{data.label}</div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
