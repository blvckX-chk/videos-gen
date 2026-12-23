// Réglages de la musique choisie : calage des coupes sur le rythme, et licence.
//
// La licence est éditable ici, au moment où elle compte : une musique gratuite
// n'est pas une musique libre de droits, et une publicité est un usage
// commercial. Le verdict lui-même est rendu par le serveur au moment du rendu.
import { useEffect, useState } from "react";
import { api } from "../lib/api.js";

export default function MusicPanel({ track, beatSync, onBeatSync, onSaved }) {
  const [author, setAuthor] = useState(track.author || "");
  const [license, setLicense] = useState(track.license || "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    setAuthor(track.author || "");
    setLicense(track.license || "");
    setError(null);
  }, [track.id, track.author, track.license]);

  const modifie = author !== (track.author || "") || license !== (track.license || "");

  async function save() {
    setSaving(true); setError(null);
    try {
      onSaved(await api.media.update(track.id, { author, license }));
    } catch (e) { setError(e.message); }
    finally { setSaving(false); }
  }

  return (
    <div className="music-panel">
      <label className="clip-check">
        <input type="checkbox" checked={beatSync}
          onChange={(e) => onBeatSync(e.target.checked)} />
        Caler les coupes sur le rythme
      </label>
      <p className="muted small-text">
        Chaque passage entre deux plans est déplacé sur le temps le plus proche :
        le montage garde son rythme, il est mis en mesure.
      </p>

      {!track.license && (
        <div className="banner warn" role="status">
          Licence non renseignée. Une musique gratuite n'est pas forcément
          utilisable en publicité : indique sa licence avant de diffuser.
        </div>
      )}
      <div className="motion-row">
        <label className="motion-field">
          <span>Auteur</span>
          <input type="text" maxLength={120} value={author}
            placeholder="Nom de l'artiste" onChange={(e) => setAuthor(e.target.value)} />
        </label>
        <label className="motion-field">
          <span>Licence</span>
          <input type="text" maxLength={80} value={license}
            placeholder="CC BY 4.0, CC0, Pixabay…" onChange={(e) => setLicense(e.target.value)} />
        </label>
      </div>
      {modifie && (
        <button className="ghost small" onClick={save} disabled={saving}>
          {saving ? "Enregistrement…" : "Enregistrer la licence"}
        </button>
      )}
      {error && <div className="banner error">{error}</div>}
    </div>
  );
}
