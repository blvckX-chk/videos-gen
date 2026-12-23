// Composer une musique originale par IA (option payante, comptes premium/admin).
//
// Le coût est annoncé AVANT de lancer, avec l'avertissement de la passerelle :
// rien ne garantit qu'un morceau généré ne ressemble à aucune musique existante.
import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api.js";

const IDEES = [
  "Afrobeats mid-tempo, guitare highlife, basse ronde, ambiance joyeuse",
  "Corporate inspirant, piano et cordes légères, montée progressive",
  "Lo-fi calme, beat doux, ambiance studio créatif",
  "Électro dynamique, énergie de lancement produit",
];

export default function MusicGenerator({ onReady }) {
  const [info, setInfo] = useState(null);
  const [prompt, setPrompt] = useState("");
  const [job, setJob] = useState(null);
  const [error, setError] = useState(null);
  const poller = useRef(null);

  useEffect(() => {
    api.music.info().then(setInfo).catch(() => {});
    return () => clearInterval(poller.current);
  }, []);

  async function lancer() {
    setError(null);
    try {
      const j = await api.music.generate(prompt.trim());
      setJob(j);
      clearInterval(poller.current);
      poller.current = setInterval(async () => {
        try {
          const up = await api.music.job(j.id);
          setJob(up);
          if (up.status === "succeeded") { clearInterval(poller.current); onReady(up.media_id); }
          if (up.status === "failed") clearInterval(poller.current);
        } catch { clearInterval(poller.current); }
      }, 4000);
    } catch (e) { setError(e.message); }
  }

  if (info && !info.configured) {
    return <p className="muted small-text">Composition par IA indisponible : passerelle non configurée.</p>;
  }
  const enCours = job && (job.status === "queued" || job.status === "running");

  return (
    <div className="music-panel">
      <strong className="small-text">Composer une musique originale (IA)</strong>
      <div className="mt-motion-add" style={{ margin: 0 }}>
        {IDEES.map((idee) => (
          <button key={idee} className="ghost small" onClick={() => setPrompt(idee)}
            disabled={enCours}>{idee.split(",")[0]}</button>
        ))}
      </div>
      <label className="motion-field">
        <span>Style et ambiance (instrumental)</span>
        <textarea rows={2} maxLength={2000} value={prompt} disabled={enCours}
          placeholder="Genre, instruments, énergie…" onChange={(e) => setPrompt(e.target.value)} />
      </label>
      {info && (
        <p className="muted small-text">
          Coût : {Math.round(info.credits_par_morceau)} crédits Tchavi par morceau, quelle que
          soit sa durée (remboursés si la composition échoue). {info.avertissement}
        </p>
      )}
      <button className="primary small" onClick={lancer}
        disabled={enCours || prompt.trim().length < 3}>
        {enCours ? `${job.step || "En file"}…` : `Composer (${info ? Math.round(info.credits_par_morceau) : "…"} crédits)`}
      </button>
      {job?.status === "succeeded" && (
        <p className="small-text">
          Morceau ajouté à la médiathèque et choisi pour ce montage
          {job.credits_used ? ` (${Math.round(job.credits_used)} crédits débités)` : ""}.
        </p>
      )}
      {job?.status === "failed" && <div className="banner error">{job.error}</div>}
      {error && <div className="banner error">{error}</div>}
    </div>
  );
}
