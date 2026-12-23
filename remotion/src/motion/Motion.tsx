// Point d'entrée unique de l'habillage : une composition, quatre composants.
// Le serveur choisit le composant par `kind` et fournit le thème de la charte.
import React from "react";
import { Intro, type IntroData } from "./Intro";
import { KeyFigure, type KeyFigureData } from "./KeyFigure";
import { Outro, type OutroData } from "./Outro";
import { KORA_THEME, type MotionTheme } from "./theme";
import { TitleCard, type TitleCardData } from "./TitleCard";

export type MotionKind = "intro" | "outro" | "title" | "figure";

export type MotionProps = {
  kind: MotionKind;
  data: IntroData | OutroData | TitleCardData | KeyFigureData;
  theme: MotionTheme;
  format: "9:16" | "1:1" | "16:9";
  /** dimensions explicites (prévisualisation basse définition) */
  width?: number;
  height?: number;
  fps: number;
  /** durée en secondes */
  duration: number;
};

export const DEFAULT_MOTION: MotionProps = {
  kind: "intro",
  data: { subtitle: "Créer. Diffuser. Grandir." },
  theme: KORA_THEME,
  format: "9:16",
  fps: 30,
  duration: 2.5,
};

export const MotionComp: React.FC<MotionProps> = (p) => {
  const theme = { ...KORA_THEME, ...(p.theme ?? {}) };
  switch (p.kind) {
    case "outro":
      return <Outro data={p.data as OutroData} theme={theme} />;
    case "title":
      return <TitleCard data={p.data as TitleCardData} theme={theme} />;
    case "figure":
      return <KeyFigure data={p.data as KeyFigureData} theme={theme} />;
    case "intro":
    default:
      return <Intro data={p.data as IntroData} theme={theme} />;
  }
};
