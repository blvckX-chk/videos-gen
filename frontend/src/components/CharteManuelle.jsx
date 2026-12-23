import { useState } from "react";
import { api } from "../lib/api.js";

// Saisie d'une charte EXISTANTE (celle d'un client, ou d'un de tes projets) :
// couleurs, nom, filigrane. Le logo et la police s'envoient ensuite sur la
// carte de la charte enregistrée.

const CHAMPS = [
  { cle: "bg1", libelle: "Fond", aide: "fond des cartons, intro, outro, bandeaux", requis: true },
  { cle: "fg", libelle: "Texte", aide: "texte posé sur le fond", requis: true },
  { cle: "accent", libelle: "Accent", aide: "barres, mot prononcé, chiffres", requis: true },
  { cle: "bg2", libelle: "Fond secondaire", aide: "facultatif — dérivé du fond sinon" },
  { cle: "muted", libelle: "Texte secondaire", aide: "facultatif — dérivé sinon" },
];

const HEX = /^#[0-9a-fA-F]{6}$/;

/** Luminance relative WCAG 2.x d'une couleur #RRGGBB. */
function luminance(hex) {
  const [r, g, b] = [1, 3, 5].map((i) => {
    const c = parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}

export function contraste(a, b) {
  const [la, lb] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (la + 0.05) / (lb + 0.05);
}

/** Contrôles de lisibilité des couples réellement utilisés au rendu. */
function controles(p) {
  const out = [];
  const ok = (k) => HEX.test(p[k] || "");
  if (ok("fg") && ok("bg1")) {
    const r = contraste(p.fg, p.bg1);
    out.push({ libelle: "Texte sur fond", ratio: r, seuil: 4.5 });
  }
  if (ok("accent") && ok("bg1")) {
    const r = contraste(p.accent, p.bg1);
    // L'accent colore des chiffres et des sur-titres : texte large, seuil 3.
    out.push({ libelle: "Accent sur fond", ratio: r, seuil: 3 });
  }
  if (ok("muted") && ok("bg1")) {
    out.push({ libelle: "Texte secondaire sur fond", ratio: contraste(p.muted, p.bg1), seuil: 4.5 });
  }
  return out;
}

const VIDE = { name: "", tone: "", watermark_text: "", palette: { bg1: "", fg: "", accent: "", bg2: "", muted: "" } };

export default function CharteManuelle({ existante, onEnregistree, onAnnuler }) {
  const [c, setC] = useState(() => existante
    ? { ...VIDE, ...existante, palette: { ...VIDE.palette, ...existante.palette } }
    : VIDE);
  const [erreur, setErreur] = useState(null);
  const [envoi, setEnvoi] = useState(false);

  const majCouleur = (k, v) => setC({ ...c, palette: { ...c.palette, [k]: v.trim() } });
  const verifs = controles(c.palette);
  const manquants = CHAMPS.filter((f) => f.requis && !HEX.test(c.palette[f.cle] || ""));
  const malFormes = CHAMPS.filter((f) => c.palette[f.cle] && !HEX.test(c.palette[f.cle]));

  async function enregistrer() {
    setErreur(null);
    if (!c.name.trim()) { setErreur("Donne un nom à la charte."); return; }
    if (manquants.length) {
      setErreur(`Couleur requise : ${manquants.map((f) => f.libelle).join(", ")} (format #RRGGBB).`);
      return;
    }
    if (malFormes.length) {
      setErreur(`Format attendu #RRGGBB : ${malFormes.map((f) => f.libelle).join(", ")}.`);
      return;
    }
    // Les couleurs facultatives vides ne sont pas envoyées : le moteur les
    // dérive de la charte au lieu de reprendre celles de KORA.
    const palette = Object.fromEntries(
      Object.entries(c.palette).filter(([, v]) => HEX.test(v || "")));
    setEnvoi(true);
    try {
      const enregistree = await api.identity.createCharte({
        ...(existante || {}), name: c.name.trim(), palette,
        tone: c.tone?.trim() || null,
        watermark_text: c.watermark_text?.trim() || null,
      });
      onEnregistree(enregistree);
    } catch (e) { setErreur(e.message); }
    finally { setEnvoi(false); }
  }

  return (
    <div className="charte-form">
      <div className="ds-grid">
        <label className="field small"><span>Nom de la marque</span>
          <input type="text" value={c.name} maxLength={60} placeholder="NexMove"
            onChange={(e) => setC({ ...c, name: e.target.value })} />
        </label>
        <label className="field small"><span>Ton (facultatif)</span>
          <input type="text" value={c.tone || ""} maxLength={120}
            placeholder="chaleureux, direct, tutoiement"
            onChange={(e) => setC({ ...c, tone: e.target.value })} />
        </label>
      </div>

      <div className="charte-couleurs">
        {CHAMPS.map((f) => (
          <label key={f.cle} className="field small charte-couleur">
            <span>{f.libelle}</span>
            <div className="charte-couleur-saisie">
              <input type="color" aria-label={`${f.libelle} (nuancier)`}
                value={HEX.test(c.palette[f.cle] || "") ? c.palette[f.cle] : "#000000"}
                onChange={(e) => majCouleur(f.cle, e.target.value.toUpperCase())} />
              <input type="text" value={c.palette[f.cle] || ""} placeholder="#RRGGBB"
                maxLength={7} spellCheck={false}
                className={c.palette[f.cle] && !HEX.test(c.palette[f.cle]) ? "invalide" : ""}
                onChange={(e) => majCouleur(f.cle, e.target.value)} />
            </div>
            <span className="muted small-text">{f.aide}</span>
          </label>
        ))}
      </div>

      {verifs.length > 0 && (
        <ul className="charte-contrastes">
          {verifs.map((v) => (
            <li key={v.libelle} className={v.ratio >= v.seuil ? "ok" : "alerte"}>
              {v.libelle} : <b>{v.ratio.toFixed(2).replace(".", ",")}:1</b>{" "}
              {v.ratio >= v.seuil
                ? "— lisible"
                : `— trop faible (au moins ${String(v.seuil).replace(".", ",")}:1)`}
            </li>
          ))}
        </ul>
      )}

      <label className="field small" style={{ maxWidth: 420 }}>
        <span>Mention en filigrane (facultatif)</span>
        <input type="text" value={c.watermark_text || ""} maxLength={60}
          placeholder="Un produit blvckUnlimited"
          onChange={(e) => setC({ ...c, watermark_text: e.target.value })} />
        <span className="muted small-text">
          Pour les comptes gratuits, le filigrane blvckUnlimited reste imposé.
        </span>
      </label>

      {erreur && <div className="banner error">{erreur}</div>}
      <div style={{ display: "flex", gap: 8 }}>
        <button className="primary" onClick={enregistrer} disabled={envoi}>
          {envoi ? "…" : existante ? "Enregistrer les modifications" : "Enregistrer la charte"}
        </button>
        {onAnnuler && <button className="ghost" onClick={onAnnuler}>Annuler</button>}
      </div>
    </div>
  );
}
