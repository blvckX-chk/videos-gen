import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api.js";
import MediaLibrary from "./MediaLibrary.jsx";
import MotionFields, { MOTION_KINDS, nouvelHabillage } from "./MotionFields.jsx";
import MusicPanel from "./MusicPanel.jsx";
import MusicGenerator from "./MusicGenerator.jsx";

const FORMATS = [
  { id: "9:16", label: "Vertical", hint: "TikTok · Reels" },
  { id: "1:1", label: "Carré", hint: "Feed" },
  { id: "16:9", label: "Paysage", hint: "YouTube" },
];

const CLE_CHARTE = "kora.montage.charte";

const newTimeline = () => ({
  charte_id: localStorage.getItem(CLE_CHARTE) || null,
  name: "Montage",
  format: "9:16",
  fps: 30,
  fit_mode: "blur",              // image entiere sur fond floute
  transition_style: "dissolve",  // fondus enchaînés entre les plans
  clips: [],
  music_media_id: null,
  narration: "",
  beat_sync: false,              // passages calés sur les temps de la musique
  captions: false,               // sous-titres animés
  caption_style: "pop",          // pop : le mot prononcé s'allume ; simple : sobre
  caption_uppercase: false,
});

export default function MontageStudio() {
  const [tl, setTl] = useState(newTimeline);
  const [media, setMedia] = useState([]);
  const [picking, setPicking] = useState(false);
  const [job, setJob] = useState(null);
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const [perPhoto, setPerPhoto] = useState(2.5);   // durée par photo (albums)
  const [theme, setTheme] = useState("");
  const [curation, setCuration] = useState(null);  // {engine, rationale, rejected}
  const [sorting, setSorting] = useState(false);
  const [role, setRole] = useState(null);
  const [noWatermark, setNoWatermark] = useState(false);
  // Charte appliquée à l'habillage et aux sous-titres ; mémorisée entre deux
  // visites, car on enchaîne souvent plusieurs vidéos d'une même marque.
  const [chartes, setChartes] = useState([]);
  // Les sous-titres s'activent d'eux-mêmes dès qu'une voix off est écrite —
  // tant que l'utilisateur n'a pas décidé lui-même de la case.
  const [captionsTouched, setCaptionsTouched] = useState(false);
  const poller = useRef(null);

  useEffect(() => {
    api.media.list().then(setMedia).catch(() => {});
    api.identity.me().then((m) => setRole(m.role)).catch(() => {});
    api.identity.chartes().then((liste) => {
      setChartes(liste);
      const memo = localStorage.getItem(CLE_CHARTE) || "";
      // Une charte supprimée depuis ne doit pas faire échouer le rendu.
      const valide = liste.some((c) => c.id === memo) ? memo : "";
      if (!valide) localStorage.removeItem(CLE_CHARTE);
      setTl((t) => ({ ...t, charte_id: liste.some((c) => c.id === t.charte_id)
        ? t.charte_id : (valide || null) }));
    }).catch(() => {});
    return () => clearInterval(poller.current);
  }, []);

  const byId = (id) => media.find((m) => m.id === id);
  const visual = media.filter((m) => m.kind !== "audio");
  const audio = media.filter((m) => m.kind === "audio");
  const total = tl.clips.reduce((s, c) => s + (Number(c.duration) || 0), 0);

  // ---- édition des plans ----
  function addClip(m) {
    const isVideo = m.kind === "video";
    setTl((t) => ({
      ...t,
      clips: [...t.clips, {
        media_id: m.id,
        in_point: 0,
        duration: isVideo ? Math.min(4, Math.max(1, Math.round(m.duration || 4))) : 3,
        transition: t.clips.length === 0 ? "cut" : "fade",
        ken_burns: !isVideo,
        text: null,
      }],
    }));
    setPicking(false);
  }
  // Élément d'habillage : l'intro se place en tête, tout le reste à la fin
  // (l'outro y a sa place ; cartons et chiffres se déplacent ensuite).
  function addMotion(kind) {
    const clip = {
      media_id: null,
      motion: nouvelHabillage(kind),
      duration: MOTION_KINDS[kind].duree,
      in_point: 0,
      transition: "cut",
      ken_burns: false,
      text: null,
    };
    setTl((t) => ({
      ...t,
      clips: kind === "intro" ? [clip, ...t.clips] : [...t.clips, clip],
    }));
  }
  const patchClip = (i, patch) =>
    setTl((t) => ({ ...t, clips: t.clips.map((c, k) => (k === i ? { ...c, ...patch } : c)) }));
  const removeClip = (i) =>
    setTl((t) => ({ ...t, clips: t.clips.filter((_, k) => k !== i) }));
  function moveClip(i, dir) {
    const j = i + dir;
    setTl((t) => {
      if (j < 0 || j >= t.clips.length) return t;
      const clips = [...t.clips];
      [clips[i], clips[j]] = [clips[j], clips[i]];
      return { ...t, clips };
    });
  }

  // Une nouvelle proposition remplace les plans médias, jamais l'habillage :
  // l'intro reste en tête, les autres éléments (cartons, chiffres, outro) sont
  // gardés en fin. Relancer une proposition ne doit pas effacer le travail fait.
  function avecHabillage(anciens, nouveaux) {
    const tete = [];
    for (const c of anciens) { if (c.motion) tete.push(c); else break; }
    const reste = anciens.slice(tete.length).filter((c) => c.motion);
    return [...tete, ...nouveaux, ...reste];
  }

  // Proposition de départ : tous les visuels dans l'ordre d'import (ordre de
  // l'album), et non du plus récent au plus ancien comme la médiathèque.
  function proposeFromLibrary() {
    if (!visual.length) { setError("Importe d'abord des médias dans la médiathèque."); return; }
    setError(null);
    const chrono = [...visual].sort(
      (a, b) => new Date(a.created_at) - new Date(b.created_at));
    setTl((t) => ({
      ...t,
      clips: avecHabillage(t.clips, chrono.map((m) => ({
        media_id: m.id,
        in_point: 0,
        duration: m.kind === "video"
          ? Math.min(5, Math.max(1, Math.round(m.duration || 4)))
          : perPhoto,
        transition: "cut",
        ken_burns: m.kind !== "video",
        text: null,
      }))),
    }));
  }

  // Chaîne complète : tri déterministe (flou, doublons…) puis scénario.
  async function sortAndPropose() {
    setError(null); setSorting(true); setCuration(null);
    try {
      const sc = await api.curation.scenario({
        theme: theme || null, per_photo: perPhoto,
      });
      if (!sc.clips.length) {
        setError(sc.rationale || "Aucune photo exploitable.");
      } else {
        setTl((t) => ({
          ...t,
          name: sc.title || t.name,
          clips: avecHabillage(t.clips, sc.clips.map((c) => ({
            media_id: c.media_id,
            in_point: 0,
            duration: c.duration,
            transition: "cut",
            ken_burns: c.ken_burns,
            text: c.text || null,
          }))),
        }));
      }
      setCuration({ engine: sc.engine, rationale: sc.rationale, rejected: sc.rejected });
    } catch (e) { setError(e.message); }
    finally { setSorting(false); }
  }

  // Régler la durée de toutes les photos d'un coup (un album en compte beaucoup).
  function applyPhotoDuration(v) {
    setPerPhoto(v);
    setTl((t) => ({
      ...t,
      clips: t.clips.map((c) => {
        const m = media.find((x) => x.id === c.media_id);
        return m && m.kind !== "video" ? { ...c, duration: v } : c;
      }),
    }));
  }

  // ---- rendu ----
  // `quality` vaut "preview" (basse définition, quelques secondes, pour juger
  // l'ordre et le rythme) ou "final" (le livrable).
  async function render(quality = "final") {
    if (!tl.clips.length) { setError("Ajoute au moins un plan."); return; }
    const sansNom = tl.clips.findIndex((c) => c.lower_third && !c.lower_third.name.trim());
    if (sansNom >= 0) {
      setError(`Le bandeau du plan ${sansNom + 1} n'a pas de nom : renseigne-le ou décoche-le.`);
      return;
    }
    setError(null); setBusy(quality); setJob(null);
    clearInterval(poller.current);
    try {
      const payload = {
        timeline: {
          ...tl,
          narration: tl.narration || null,
          // Une fonction laissée vide n'est pas une fonction : on n'envoie rien.
          clips: tl.clips.map((c) => (c.lower_third
            ? { ...c, lower_third: { name: c.lower_third.name.trim(),
                                     role: (c.lower_third.role || "").trim() || null } }
            : c)),
        },
        remove_watermark: noWatermark,
        quality,
      };
      const j = await api.montage.render(payload);
      setJob(j);
      poller.current = setInterval(async () => {
        try {
          const up = await api.montage.job(j.id);
          setJob(up);
          if (up.status === "succeeded" || up.status === "failed") {
            clearInterval(poller.current); setBusy(false);
          }
        } catch { clearInterval(poller.current); setBusy(false); }
      }, quality === "preview" ? 700 : 1500);
    } catch (e) { setError(e.message); setBusy(false); }
  }

  // Temps restant en clair : « 2 min 10 » parle, « 130 » non.
  function formatEta(s) {
    if (s === null || s === undefined || s < 0) return null;
    if (s < 60) return `${Math.max(1, Math.round(s))} s`;
    const m = Math.floor(s / 60);
    const r = Math.round(s % 60);
    return r ? `${m} min ${r}` : `${m} min`;
  }

  return (
    <div className="card">
      <h2 style={{ marginTop: 0 }}>✂️ Montage vidéo</h2>
      <p className="muted small-text">
        Assemble tes <strong>rushes</strong> et tes <strong>photos produit</strong> en une
        vidéo. KORA propose, tu ajustes chaque plan, puis tu rends.
      </p>

      {/* ----- Réglages généraux ----- */}
      <div className="mt-row">
        <label className="field small">
          <span>Nom</span>
          <input type="text" value={tl.name}
            onChange={(e) => setTl({ ...tl, name: e.target.value })} />
        </label>
        <label className="field small">
          <span>Charte</span>
          <select value={tl.charte_id || ""}
            onChange={(e) => {
              const id = e.target.value;
              if (id) localStorage.setItem(CLE_CHARTE, id); else localStorage.removeItem(CLE_CHARTE);
              setTl({ ...tl, charte_id: id || null });
            }}>
            <option value="">KORA (par défaut)</option>
            {chartes.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}{c.logo_url ? "" : " · sans logo"}{c.font_file ? "" : " · police système"}
              </option>
            ))}
          </select>
        </label>
        <div className="field small">
          <span>Format</span>
          <div className="seg">
            {FORMATS.map((f) => (
              <button key={f.id} type="button" title={f.hint}
                className={tl.format === f.id ? "on" : ""}
                onClick={() => setTl({ ...tl, format: f.id })}>{f.label}</button>
            ))}
          </div>
        </div>
        <div className="field small">
          <span>Enchaînements</span>
          <div className="seg">
            <button type="button" className={tl.transition_style === "varied" ? "on" : ""}
              title="Alterne fondus, glissements, volets — évite la monotonie"
              onClick={() => setTl({ ...tl, transition_style: "varied" })}>Variées</button>
            <button type="button" className={tl.transition_style === "dissolve" ? "on" : ""}
              title="Uniquement des fondus enchaînés"
              onClick={() => setTl({ ...tl, transition_style: "dissolve" })}>Fondu</button>
            <button type="button" className={tl.transition_style === "cut" ? "on" : ""}
              title="Coupes franches (rendu plus rapide)"
              onClick={() => setTl({ ...tl, transition_style: "cut" })}>Coupe</button>
          </div>
        </div>
        <div className="field small">
          <span>Cadrage</span>
          <div className="seg">
            <button type="button" className={tl.fit_mode === "blur" ? "on" : ""}
              title="Image entière sur fond flouté — rien n'est coupé, pas de bandes noires"
              onClick={() => setTl({ ...tl, fit_mode: "blur" })}>Fond flouté</button>
            <button type="button" className={tl.fit_mode === "cover" ? "on" : ""}
              title="Remplit le cadre en recadrant, centré sur les visages"
              onClick={() => setTl({ ...tl, fit_mode: "cover" })}>Remplir</button>
            <button type="button" className={tl.fit_mode === "contain" ? "on" : ""}
              title="Conserve toute l'image, ajoute des bandes noires"
              onClick={() => setTl({ ...tl, fit_mode: "contain" })}>Bandes</button>
          </div>
        </div>
      </div>
      <p className="muted small-text" style={{ marginTop: -4 }}>
        Le son de tes rushes est conservé et mixé avec la musique et la voix off,
        puis normalisé au niveau des plateformes (−14 LUFS).
      </p>

      {/* ----- Plans ----- */}
      <div className="mt-head">
        <h3>Plans <span className="count">{tl.clips.length}</span></h3>
        <span className="mt-total">durée totale <b>{total.toFixed(1)}s</b></span>
      </div>

      <div className="mt-actions">
        <button className="ghost" onClick={() => setPicking((p) => !p)}>
          {picking ? "Fermer" : "＋ Ajouter un plan"}
        </button>
        <button className="ghost" onClick={proposeFromLibrary}>
          ✨ Proposer un montage ({visual.length} média{visual.length > 1 ? "s" : ""})
        </button>
        <button className="primary" onClick={sortAndPropose} disabled={sorting}>
          {sorting ? "Tri en cours…" : "🧠 Trier et proposer un scénario"}
        </button>
        <label className="field small inline">
          <span>Thème</span>
          <input type="text" value={theme} style={{ width: 170 }}
            placeholder="récap de bootcamp"
            onChange={(e) => setTheme(e.target.value)} />
        </label>
        <label className="field small inline">
          <span>Durée par photo</span>
          <input type="number" min="0.5" max="15" step="0.5" value={perPhoto}
            onChange={(e) => applyPhotoDuration(Number(e.target.value))} />
        </label>
      </div>

      {curation && (
        <div className="curation-note">
          <p>
            <span className={`badge ${curation.engine === "tchavi" ? "succeeded" : ""}`}>
              {curation.engine === "tchavi" ? "curation IA" : "tri automatique"}
            </span>{" "}
            {curation.rationale}
          </p>
          {curation.rejected?.length > 0 && (
            <details>
              <summary>{curation.rejected.length} photo(s) écartée(s)</summary>
              <ul className="rejected-list">
                {curation.rejected.map((r) => (
                  <li key={r.media_id}>
                    {(media.find((m) => m.id === r.media_id)?.name) || r.media_id}
                    {" — "}{r.issues.join(", ") || "qualité insuffisante"}
                  </li>
                ))}
              </ul>
            </details>
          )}
        </div>
      )}

      {picking && (
        <div className="mt-picker">
          <p className="muted small-text">Choisis un média (photo ou vidéo) :</p>
          <MediaLibrary pickable kindFilter="visual" onPick={addClip} />
        </div>
      )}

      <div className="mt-motion-add" role="group" aria-label="Ajouter un élément d'habillage">
        <span className="muted small-text">Habillage :</span>
        {Object.entries(MOTION_KINDS).map(([kind, k]) => (
          <button key={kind} className="ghost small" onClick={() => addMotion(kind)}>
            ＋ {k.label}
          </button>
        ))}
      </div>

      {tl.clips.length === 0 ? (
        <p className="empty">
          Aucun plan. Clique « Proposer un montage » pour partir de ta médiathèque,
          ou ajoute les plans un par un.
        </p>
      ) : (
        <ol className="clip-list">
          {tl.clips.map((c, i) => {
            if (c.motion) {
              const k = MOTION_KINDS[c.motion.kind] || { label: c.motion.kind, icon: "◆" };
              return (
                <li key={`motion-${c.motion.kind}-${i}`} className="clip-card clip-motion">
                  <span className="clip-num">{i + 1}</span>
                  <div className="clip-thumb clip-thumb-motion" aria-hidden="true">{k.icon}</div>
                  <div className="clip-body">
                    <span className="clip-name">{k.label}</span>
                    <div className="clip-controls">
                      <label>durée
                        <input type="number" min="1.4" max="15" step="0.1" value={c.duration}
                          onChange={(e) => patchClip(i, { duration: Number(e.target.value) })} />
                        s
                      </label>
                    </div>
                    <MotionFields motion={c.motion}
                      onChange={(motion) => patchClip(i, { motion })} />
                  </div>
                  <div className="clip-ops">
                    <button className="ghost small" onClick={() => moveClip(i, -1)} disabled={i === 0} title="Monter">↑</button>
                    <button className="ghost small" onClick={() => moveClip(i, 1)} disabled={i === tl.clips.length - 1} title="Descendre">↓</button>
                    <button className="ghost small" onClick={() => removeClip(i)} title="Retirer">✕</button>
                  </div>
                </li>
              );
            }
            const m = byId(c.media_id);
            return (
              <li key={`${c.media_id}-${i}`} className="clip-card">
                <span className="clip-num">{i + 1}</span>
                <div className="clip-thumb"
                  style={m?.thumb_url ? { backgroundImage: `url(${m.thumb_url})` } : undefined} />
                <div className="clip-body">
                  <span className="clip-name">{m?.name || "média supprimé"}</span>
                  <div className="clip-controls">
                    <label>durée
                      <input type="number" min="0.5" max="60" step="0.5" value={c.duration}
                        onChange={(e) => patchClip(i, { duration: Number(e.target.value) })} />
                      s
                    </label>
                    {m?.kind === "video" && (
                      <label>début à
                        <input type="number" min="0" step="0.5" value={c.in_point}
                          onChange={(e) => patchClip(i, { in_point: Number(e.target.value) })} />
                        s
                      </label>
                    )}
                    {m?.kind === "photo" && (
                      <label className="clip-check">
                        <input type="checkbox" checked={c.ken_burns}
                          onChange={(e) => patchClip(i, { ken_burns: e.target.checked })} />
                        zoom lent
                      </label>
                    )}
                    {i === 0 && (
                      <label className="clip-check" title="Ouvrir la vidéo en fondu depuis le noir">
                        <input type="checkbox" checked={c.transition === "fade"}
                          onChange={(e) => patchClip(i, { transition: e.target.checked ? "fade" : "cut" })} />
                        ouvrir en fondu
                      </label>
                    )}
                  </div>
                  <input className="clip-text" type="text" value={c.text || ""}
                    placeholder="Titre incrusté sur ce plan (optionnel)"
                    onChange={(e) => patchClip(i, { text: e.target.value || null })} />
                  <label className="clip-check">
                    <input type="checkbox" checked={!!c.lower_third}
                      onChange={(e) => patchClip(i, {
                        lower_third: e.target.checked ? { name: "", role: "" } : null,
                      })} />
                    bandeau nom / fonction
                  </label>
                  {c.lower_third && (
                    <div className="motion-row">
                      <input className="clip-text" type="text" maxLength={40}
                        placeholder="Nom" value={c.lower_third.name}
                        aria-label={`Nom du bandeau, plan ${i + 1}`}
                        onChange={(e) => patchClip(i, {
                          lower_third: { ...c.lower_third, name: e.target.value },
                        })} />
                      <input className="clip-text" type="text" maxLength={50}
                        placeholder="Fonction (optionnel)" value={c.lower_third.role || ""}
                        aria-label={`Fonction du bandeau, plan ${i + 1}`}
                        onChange={(e) => patchClip(i, {
                          lower_third: { ...c.lower_third, role: e.target.value },
                        })} />
                    </div>
                  )}
                </div>
                <div className="clip-ops">
                  <button className="ghost small" onClick={() => moveClip(i, -1)} disabled={i === 0} title="Monter">↑</button>
                  <button className="ghost small" onClick={() => moveClip(i, 1)} disabled={i === tl.clips.length - 1} title="Descendre">↓</button>
                  <button className="ghost small" onClick={() => removeClip(i)} title="Retirer">✕</button>
                </div>
              </li>
            );
          })}
        </ol>
      )}

      {/* ----- Son ----- */}
      <div className="mt-row" style={{ marginTop: 16 }}>
        <label className="field small">
          <span>Musique de fond</span>
          <select value={tl.music_media_id || ""}
            onChange={(e) => setTl({ ...tl, music_media_id: e.target.value || null })}>
            <option value="">— aucune —</option>
            {audio.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
          </select>
        </label>
      </div>
      {tl.music_media_id && byId(tl.music_media_id) && (
        <MusicPanel track={byId(tl.music_media_id)} beatSync={tl.beat_sync}
          onBeatSync={(v) => setTl({ ...tl, beat_sync: v })}
          onSaved={(m) => setMedia((all) => all.map((x) => (x.id === m.id ? m : x)))} />
      )}
      {(role === "admin" || role === "premium") && (
        <details className="mt-generate">
          <summary className="small-text">✨ Composer une musique par IA</summary>
          <MusicGenerator onReady={async (mediaId) => {
            setMedia(await api.media.list());
            setTl((t) => ({ ...t, music_media_id: mediaId }));
          }} />
        </details>
      )}
      <label className="field small">
        <span>Voix off (laisse vide pour aucune)</span>
        <textarea rows={2} value={tl.narration}
          onChange={(e) => {
            const narration = e.target.value;
            setTl((t) => ({
              ...t, narration,
              captions: captionsTouched ? t.captions : narration.trim().length > 0,
            }));
          }}
          placeholder="Texte lu par la voix de synthèse…" />
      </label>

      {/* ----- Sous-titres animés ----- */}
      <div className="mt-captions">
        <label className="clip-check">
          <input type="checkbox" checked={tl.captions}
            onChange={(e) => {
              setCaptionsTouched(true);
              setTl({ ...tl, captions: e.target.checked });
            }} />
          Sous-titres animés
        </label>
        {tl.captions && (
          <>
            <div className="seg" role="group" aria-label="Style des sous-titres">
              <button className={tl.caption_style === "pop" ? "on" : ""}
                aria-pressed={tl.caption_style === "pop"}
                onClick={() => setTl({ ...tl, caption_style: "pop" })}>
                Mot allumé
              </button>
              <button className={tl.caption_style === "simple" ? "on" : ""}
                aria-pressed={tl.caption_style === "simple"}
                onClick={() => setTl({ ...tl, caption_style: "simple" })}>
                Sobre
              </button>
            </div>
            <label className="clip-check">
              <input type="checkbox" checked={tl.caption_uppercase}
                onChange={(e) => setTl({ ...tl, caption_uppercase: e.target.checked })} />
              Majuscules
            </label>
          </>
        )}
      </div>
      {tl.captions && (
        <p className="muted small-text" style={{ marginTop: 4 }}>
          {tl.narration.trim()
            ? "Le texte de la voix off est calé mot à mot sur la voix."
            : "Sans voix off, KORA sous-titre la parole de tes rushes — cela demande la passerelle de transcription."}
        </p>
      )}

      {error && <div className="banner error" style={{ marginTop: 12 }}>{error}</div>}

      {(role === "admin" || role === "premium") && (
        <label className="clip-check" style={{ marginTop: 10 }}>
          <input type="checkbox" checked={noWatermark}
            onChange={(e) => setNoWatermark(e.target.checked)} />
          Retirer le filigrane blvckUnlimited
        </label>
      )}

      <div className="mt-actions">
        <button className="ghost" onClick={() => render("preview")}
          disabled={!!busy || !tl.clips.length}>
          {busy === "preview" ? "Aperçu en cours…" : "⚡ Aperçu rapide"}
        </button>
        <button className="primary" onClick={() => render("final")}
          disabled={!!busy || !tl.clips.length}>
          {busy === "final" ? "Montage en cours…" : "🎬 Monter la vidéo"}
        </button>
      </div>
      <p className="muted small-text" style={{ marginTop: 6 }}>
        L'aperçu rend en basse définition, en quelques secondes : de quoi juger
        l'ordre, le rythme et les titres avant d'engager le rendu complet.
      </p>

      {/* ----- Suivi du job ----- */}
      {job && (
        <div className="mt-job">
          <div className="mt-job-head">
            <span className={`badge ${job.status}`}>{job.status}</span>
            {job.quality === "preview" && <span className="badge">aperçu</span>}
            <span className="muted small-text">{job.step}</span>
            {job.clips_total > 0 && job.status === "running" && (
              <span className="muted small-text">
                {job.clips_done}/{job.clips_total} plans
              </span>
            )}
          </div>

          {(job.status === "running" || job.status === "queued") && (
            <>
              <div className="mt-progress" role="progressbar"
                aria-valuenow={Math.round(job.progress || 0)}
                aria-valuemin={0} aria-valuemax={100}
                aria-label="Avancement du rendu">
                <div className="mt-progress-fill"
                  style={{ width: `${Math.max(2, job.progress || 0)}%` }} />
              </div>
              <div className="mt-job-head" style={{ marginTop: 6 }}>
                <span className="small-text">{Math.round(job.progress || 0)} %</span>
                {formatEta(job.eta_seconds) && (
                  <span className="muted small-text">
                    reste ~{formatEta(job.eta_seconds)}
                  </span>
                )}
                {job.queue_position > 0 && (
                  <span className="muted small-text">
                    {job.queue_position === 1
                      ? "prochain dans la file"
                      : `${job.queue_position}ᵉ dans la file`}
                  </span>
                )}
                {job.clips_reused > 0 && (
                  <span className="muted small-text">
                    {job.clips_reused} plan{job.clips_reused > 1 ? "s" : ""} repris
                  </span>
                )}
              </div>
            </>
          )}

          {job.error && <div className="banner error">{job.error}</div>}
          {(job.notices || []).map((n, k) => (
            <div key={k} className="banner info" role="status">{n}</div>
          ))}
          {job.status === "succeeded" && job.tempo_bpm && (
            <p className="muted small-text">
              {/* Pas de chiffre affiché : le détecteur peut lire un tempo à la
                  moitié (120 lu 60). Les coupes restent sur de vrais temps, mais un
                  nombre visiblement faux entamerait la confiance pour rien. */}
              Passages calés sur les temps de la musique.
            </p>
          )}
          {job.status === "succeeded" && (job.credits || []).length > 0 && (
            <div className="mt-credits">
              <strong className="small-text">À mentionner avec la vidéo</strong>
              {job.credits.map((c, k) => <p key={k} className="small-text">{c}</p>)}
              <button className="ghost small"
                onClick={() => navigator.clipboard?.writeText(job.credits.join("\n"))}>
                Copier les crédits
              </button>
            </div>
          )}
          {job.status === "succeeded" && job.captions_source && (
            <p className="muted small-text">
              Sous-titres calés{" "}
              {job.captions_source === "transcription"
                ? "par transcription, au mot près."
                : "sur la durée réelle de la voix."}
            </p>
          )}
          {job.video_url && (
            <>
              <video className="mt-preview" src={job.video_url} controls playsInline />
              <div className="mt-actions">
                <a className="ghost small" href={job.video_url} download>⬇ Télécharger</a>
                {job.quality === "preview" && (
                  <button className="primary small" onClick={() => render("final")}
                    disabled={!!busy}>
                    🎬 Lancer le rendu complet
                  </button>
                )}
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
}
