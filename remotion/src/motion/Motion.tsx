// Point d'entrée unique de l'habillage : une composition, quatre composants.
// Le serveur choisit le composant par `kind` et fournit le thème de la charte.
import React, { useEffect, useState } from "react";
import { cancelRender, continueRender, delayRender } from "remotion";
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

/**
 * Charge la police de la charte AVANT la première image.
 *
 * Sans cette attente, Chromium peindrait les premières images avec la police
 * de secours puis basculerait : un saut visible au début de chaque élément.
 * Une police illisible fait ÉCHOUER le rendu plutôt que de livrer en silence
 * une vidéo dans une autre police que celle de la marque.
 */
function usePoliceDeMarque(famille: string, donnees?: string | null): void {
  const [attente] = useState(() =>
    donnees ? delayRender(`Police de la charte « ${famille} »`) : null,
  );
  useEffect(() => {
    if (!donnees || attente === null) return;
    // Une seule face déclarée pour TOUTES les graisses : Chromium l'emploie
    // telle quelle au lieu de fabriquer un faux gras (libass est réglé pareil,
    // côté serveur, d'après la graisse lue dans le fichier).
    const police = new FontFace(famille.replace(/["\\]/g, ""), `url(${donnees})`, {
      weight: "1 1000",
    });
    police
      .load()
      .then((chargee) => {
        document.fonts.add(chargee);
        continueRender(attente);
      })
      .catch((err) => cancelRender(new Error(`Police « ${famille} » illisible : ${err}`)));
  }, [famille, donnees, attente]);
}

export const MotionComp: React.FC<MotionProps> = (p) => {
  const theme = { ...KORA_THEME, ...(p.theme ?? {}) };
  usePoliceDeMarque(theme.font, theme.fontData);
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
