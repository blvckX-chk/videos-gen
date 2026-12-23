// Édition d'un élément d'habillage de marque (intro, outro, carton, chiffre clé).
//
// Les limites de longueur reprennent celles du serveur : un texte trop long ne
// se « réduit » pas en motion design, il casse la composition. On l'empêche à
// la saisie plutôt que de le refuser au rendu.

export const MOTION_KINDS = {
  intro: { label: "Intro", icon: "◆", duree: 2.5 },
  title: { label: "Carton titre", icon: "▍", duree: 2.0 },
  figure: { label: "Chiffre clé", icon: "#", duree: 2.6 },
  outro: { label: "Outro", icon: "◇", duree: 3.0 },
};

/** Élément neuf, prérempli pour être immédiatement rendable. */
export function nouvelHabillage(kind) {
  const base = { kind };
  if (kind === "intro") return { ...base, title: "", subtitle: "" };
  if (kind === "title") return { ...base, kicker: "", title: "Nouveau chapitre" };
  if (kind === "figure") return { ...base, value: 100, prefix: "+", suffix: "", label: "participants", decimals: 0 };
  return { ...base, title: "Rejoignez-nous", lines: ["", "", ""] };
}

function Champ({ label, value, max, onChange, placeholder, multiline }) {
  const commun = {
    value: value ?? "",
    maxLength: max,
    placeholder,
    onChange: (e) => onChange(e.target.value),
  };
  return (
    <label className="motion-field">
      <span>{label}</span>
      {multiline ? <textarea rows={2} {...commun} /> : <input type="text" {...commun} />}
    </label>
  );
}

export default function MotionFields({ motion, onChange }) {
  const set = (patch) => onChange({ ...motion, ...patch });

  if (motion.kind === "intro") {
    return (
      <div className="motion-fields">
        <Champ label="Titre" value={motion.title} max={60}
          placeholder="Événement, campagne… (optionnel)" onChange={(v) => set({ title: v })} />
        <Champ label="Accroche" value={motion.subtitle} max={80}
          placeholder="Une phrase (optionnel)" onChange={(v) => set({ subtitle: v })} />
      </div>
    );
  }

  if (motion.kind === "title") {
    return (
      <div className="motion-fields">
        <Champ label="Surtitre" value={motion.kicker} max={24}
          placeholder="Jour 1, Chapitre 2… (optionnel)" onChange={(v) => set({ kicker: v })} />
        <Champ label="Titre" value={motion.title} max={60} multiline
          placeholder="Un saut de ligne coupe le titre" onChange={(v) => set({ title: v })} />
      </div>
    );
  }

  if (motion.kind === "figure") {
    return (
      <div className="motion-fields">
        <div className="motion-row">
          <Champ label="Avant" value={motion.prefix} max={3}
            placeholder="+" onChange={(v) => set({ prefix: v })} />
          <label className="motion-field">
            <span>Valeur</span>
            <input type="number" value={motion.value ?? ""} step="any"
              onChange={(e) => set({ value: e.target.value === "" ? null : Number(e.target.value) })} />
          </label>
          <Champ label="Après" value={motion.suffix} max={6}
            placeholder="%, k…" onChange={(v) => set({ suffix: v })} />
        </div>
        <Champ label="Ce que le nombre mesure" value={motion.label} max={80}
          placeholder="participants formés depuis 2024" onChange={(v) => set({ label: v })} />
      </div>
    );
  }

  // outro
  const lignes = [...(motion.lines || []), "", "", ""].slice(0, 3);
  return (
    <div className="motion-fields">
      <Champ label="Invitation" value={motion.title} max={60}
        placeholder="Rejoignez-nous" onChange={(v) => set({ title: v })} />
      {lignes.map((l, k) => (
        <Champ key={k} label={k === 0 ? "Action principale" : `Ligne ${k + 1}`} value={l} max={40}
          placeholder={["site.com", "@compte", "+229 …"][k]}
          onChange={(v) => {
            const next = [...lignes];
            next[k] = v;
            set({ lines: next });
          }} />
      ))}
    </div>
  );
}
