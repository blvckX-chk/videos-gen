// Thème de marque d'un habillage, résolu côté serveur depuis la charte.
//
// Le logo arrive en data URL : le rendu ne dépend d'aucune adresse réseau
// (ni du domaine public — panne vécue —, ni du serveur interne), ce qui le
// rend reproductible partout, y compris en intégration continue hors réseau.

export type MotionTheme = {
  /** fond principal */
  bg: string;
  /** fond secondaire (dégradés, aplats) */
  bg2: string;
  /** texte principal */
  fg: string;
  /** texte secondaire */
  muted: string;
  /** couleur d'accent de la marque */
  accent: string;
  /** police de la marque : fournie par `fontData`, sinon installée sur la machine */
  font: string;
  /** nom de la marque, affiché en logotype quand il n'y a pas de logo */
  brandName: string;
  /** logo en data URL, ou null */
  logo?: string | null;
  /** police de la charte en data URL (TTF/OTF), chargée avant la 1re image */
  fontData?: string | null;
};

/** Identité KORA v1.0 : vermillon sur noir, blanc cassé. */
export const KORA_THEME: MotionTheme = {
  bg: "#0A0A0A",
  bg2: "#1C1916",
  fg: "#F1EBDF",
  muted: "#A79E90",
  accent: "#B8451F",
  font: "DejaVu Sans",
  brandName: "blvckUnlimited",
  logo: null,
};

/** Pile de polices : la police de marque, puis des replis présents sur l'image. */
export function pilePolices(font: string): string {
  const propre = font.replace(/["\\]/g, "");
  return `"${propre}", "DejaVu Sans", "Liberation Sans", sans-serif`;
}

/** Couleur avec opacité, à partir de #RRGGBB. */
export function alpha(hex: string, a: number): string {
  const h = hex.replace("#", "");
  const n = h.length === 3 ? h.split("").map((c) => c + c).join("") : h;
  const r = parseInt(n.slice(0, 2), 16) || 0;
  const g = parseInt(n.slice(2, 4), 16) || 0;
  const b = parseInt(n.slice(4, 6), 16) || 0;
  return `rgba(${r}, ${g}, ${b}, ${a})`;
}
