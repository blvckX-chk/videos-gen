import { useEffect, useState } from "react";
import { api, getRole, setRole, getAdminSecret, setAdminSecret } from "../lib/api.js";
import CharteManuelle from "./CharteManuelle.jsx";

const AMBIANCES = ["moderne", "chaleureux", "luxe", "dynamique", "nature", "sobre"];

// Onglet Identité & Marque : rôle courant + gestion des chartes (fournie ou proposée).
export default function IdentityStudio() {
  const [role, setRoleState] = useState(getRole());
  const [me, setMe] = useState(null);
  const [chartes, setChartes] = useState([]);
  const [error, setError] = useState(null);

  // Proposition de charte
  const [sector, setSector] = useState("");
  const [ambiance, setAmbiance] = useState("moderne");
  const [nameHint, setNameHint] = useState("");
  const [proposals, setProposals] = useState([]);
  const [busy, setBusy] = useState(false);

  // Secret admin (baseline solo-prod)
  const [secret, setSecretState] = useState(getAdminSecret());

  useEffect(() => { refresh(); }, [role]);

  async function refresh() {
    try {
      setMe(await api.identity.me());
      setChartes(await api.identity.chartes());
    } catch (e) { setError(e.message); }
  }

  function changeRole(r) {
    setRole(r); setRoleState(r);
  }

  const [secretOk, setSecretOk] = useState(null);   // null | true | false

  async function saveSecret() {
    setAdminSecret(secret.trim());
    setError(null);
    setSecretOk(null);
    try {
      const m = await api.identity.me();
      setMe(m);
      setSecretOk(m.role === "admin");
    } catch (e) { setError(e.message); setSecretOk(false); }
  }

  async function propose() {
    setBusy(true); setError(null); setProposals([]);
    try {
      setProposals(await api.identity.proposeChartes({
        sector, ambiance, name_hint: nameHint,
      }));
    } catch (e) { setError(e.message); }
    finally { setBusy(false); }
  }

  async function saveCharte(c) {
    await api.identity.createCharte(c);
    setProposals([]);
    refresh();
  }

  // Saisie / modification d'une charte existante
  const [edition, setEdition] = useState(null);   // null | "nouvelle" | charte
  const [envoiActif, setEnvoiActif] = useState(null);  // "<id>:logo" | "<id>:police"
  // Le logo garde la même adresse quand on le remplace : ce compteur force
  // le navigateur à recharger l'image au lieu d'afficher l'ancienne.
  const [versionLogo, setVersionLogo] = useState(0);

  async function envoyerActif(c, genre, fichier) {
    if (!fichier) return;
    setError(null); setEnvoiActif(`${c.id}:${genre}`);
    try {
      await api.identity.uploadActif(c.id, genre, fichier);
      if (genre === "logo") setVersionLogo((v) => v + 1);
      await refresh();
    } catch (e) {
      // Les messages du serveur nomment déjà souvent le fichier en cause.
      const libelle = genre === "police" ? "Police" : "Logo";
      setError(e.message.startsWith(libelle) ? e.message : `${libelle} : ${e.message}`);
    }
    finally { setEnvoiActif(null); }
  }

  async function removeCharte(id) {
    if (!confirm("Supprimer cette charte ?")) return;
    await api.identity.deleteCharte(id);
    refresh();
  }

  const swatch = (c) => (
    <div className="pal-swatches">
      {["bg1", "bg2", "accent", "accent2", "fg"].map((k) =>
        c.palette[k] ? <span key={k} title={k} style={{ background: c.palette[k] }} /> : null
      )}
    </div>
  );

  return (
    <div className="card">
      <h2 style={{ marginTop: 0 }}>🎛️ Identité &amp; Marque</h2>
      <p className="muted small-text">
        Ton rôle définit tes droits (filigrane, providers). Les chartes définissent
        l'apparence des livrables. En <b>admin</b>, tu as accès à tout.
      </p>
      {error && <div className="banner error">{error}</div>}

      {/* -------------------------------------------------------- Rôle */}
      <section className="ds-section" style={{ borderTop: "none", paddingTop: 0 }}>
        <h3>Rôle courant</h3>
        <div className="tier-toggle">
          {["admin", "premium", "free"].map((r) => (
            <button key={r} className={`chip ${role === r ? "active" : ""}`}
              onClick={() => changeRole(r)}>{r}</button>
          ))}
        </div>
        {me && (
          <ul className="doc-stats" style={{ marginTop: 12 }}>
            <li>filigrane {me.watermark_forced ? <b>forcé</b> : <b>retirable</b>}</li>
            <li>tier max <b>{me.allowed_tier}</b></li>
            <li>quota/jour <b>{me.daily_quota ?? "∞"}</b></li>
            <li>batch <b>{me.batch_allowed ? "oui" : "non"}</b></li>
          </ul>
        )}
        <p className="muted small-text">
          (Le sélecteur simule un rôle pour tester. En production, seul le secret
          admin ci-dessous déverrouille le rôle admin ; sans lui, le rôle retombe
          à <b>free</b> — filigrane forcé, quotas.)
        </p>

        <div className="field small" style={{ marginTop: 12, maxWidth: 420 }}>
          <span>Secret admin (production)</span>
          <div style={{ display: "flex", gap: 8 }}>
            <input type="password" value={secret} autoComplete="off"
              onChange={(e) => setSecretState(e.target.value)}
              placeholder="ADMIN_SECRET défini côté serveur" style={{ flex: 1 }} />
            <button className="ghost" onClick={saveSecret}>Valider</button>
            {secret && (
              <button className="ghost small" onClick={() => { setSecretState(""); setAdminSecret(""); refresh(); }}>
                Effacer
              </button>
            )}
          </div>
          <span className="muted small-text">
            Stocké localement dans ce navigateur, envoyé en en-tête X-Admin-Secret.
            En dev (aucun secret serveur), tu es admin par défaut.
          </span>
          {secretOk === true && (
            <span className="small-text" style={{ color: "var(--positive, #6FC077)" }}>
              ✓ Secret validé — tu es <b>admin</b>.
            </span>
          )}
          {secretOk === false && (
            <span className="small-text" style={{ color: "var(--negative, #E06B4F)" }}>
              ✗ Secret non reconnu — rôle actuel : <b>{me?.role || "free"}</b>. Vérifie la valeur copiée.
            </span>
          )}
        </div>
      </section>

      {/* -------------------------------------------------------- Saisir une charte */}
      <section className="ds-section">
        <h3>Saisir une charte existante</h3>
        <p className="muted small-text">
          La marque a déjà son identité ? Saisis ses couleurs, puis envoie son logo
          et sa police sur la carte de la charte : le montage les appliquera aux
          sous-titres, bandeaux, intro, cartons et outro.
        </p>
        {edition === "nouvelle" ? (
          <CharteManuelle onAnnuler={() => setEdition(null)}
            onEnregistree={() => { setEdition(null); refresh(); }} />
        ) : (
          <button className="ghost" onClick={() => setEdition("nouvelle")}>+ Saisir une charte</button>
        )}
      </section>

      {/* -------------------------------------------------------- Proposer une charte */}
      <section className="ds-section">
        <h3>Proposer une charte</h3>
        <p className="muted small-text">Le client n'a pas de charte ? Réponds à ces questions et le système en propose 3.</p>
        <div className="ds-grid">
          <label className="field small"><span>Marque / client</span>
            <input type="text" value={nameHint} onChange={(e) => setNameHint(e.target.value)} placeholder="Chez Fatou" />
          </label>
          <label className="field small"><span>Secteur</span>
            <input type="text" value={sector} onChange={(e) => setSector(e.target.value)} placeholder="restaurant" />
          </label>
          <label className="field small"><span>Ambiance</span>
            <select value={ambiance} onChange={(e) => setAmbiance(e.target.value)}>
              {AMBIANCES.map((a) => <option key={a} value={a}>{a}</option>)}
            </select>
          </label>
        </div>
        <button className="ghost" onClick={propose} disabled={busy}>
          {busy ? "…" : "✨ Proposer 3 chartes"}
        </button>

        {proposals.length > 0 && (
          <div className="charte-grid">
            {proposals.map((c, i) => (
              <div key={i} className="charte-card" style={{ background: c.palette.bg1 }}>
                <div className="charte-name" style={{ color: c.palette.fg }}>{c.name}</div>
                {swatch(c)}
                <div className="charte-tone" style={{ color: c.palette.muted }}>{c.tone}</div>
                <button className="primary" onClick={() => saveCharte(c)}>Choisir</button>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* -------------------------------------------------------- Chartes enregistrées */}
      <section className="ds-section">
        <h3>Chartes enregistrées</h3>
        {chartes.length === 0 ? (
          <p className="muted small-text">Aucune charte. Saisis-en une ou fais-en proposer ci-dessus.</p>
        ) : (
          <div className="charte-grid">
            {chartes.map((c) => (edition && edition.id === c.id ? (
              <div key={c.id} className="charte-card charte-card-edition">
                <CharteManuelle existante={c} onAnnuler={() => setEdition(null)}
                  onEnregistree={() => { setEdition(null); refresh(); }} />
              </div>
            ) : (
              <div key={c.id} className="charte-card" style={{ background: c.palette.bg1 }}>
                {c.logo_url
                  ? <img className="charte-logo" src={`${c.logo_url}?v=${versionLogo}`} alt={`Logo ${c.name}`} />
                  : null}
                <div className="charte-name" style={{ color: c.palette.fg, fontFamily: c.font || undefined }}>{c.name}</div>
                {swatch(c)}
                <div className="charte-tone" style={{ color: c.palette.muted || c.palette.fg }}>{c.tone}</div>
                <ul className="charte-actifs" style={{ color: c.palette.fg }}>
                  <li>{c.logo_url ? "✓ Logo" : "— Pas de logo (le nom s'affiche à sa place)"}</li>
                  <li>{c.font_file
                    ? <>✓ Police <b>{c.font}</b>{c.font_weight ? ` (graisse ${c.font_weight})` : ""}</>
                    : c.font ? <>Police « {c.font} » non envoyée : rendu en DejaVu Sans</>
                    : "— Police système (DejaVu Sans)"}</li>
                </ul>
                <div className="charte-boutons">
                  <label className="ghost small bouton-fichier">
                    {envoiActif === `${c.id}:logo` ? "Envoi…" : c.logo_url ? "Changer le logo" : "Envoyer le logo"}
                    <input type="file" accept="image/png,image/jpeg,image/webp" hidden
                      disabled={!!envoiActif}
                      onChange={(e) => { envoyerActif(c, "logo", e.target.files[0]); e.target.value = ""; }} />
                  </label>
                  <label className="ghost small bouton-fichier">
                    {envoiActif === `${c.id}:police` ? "Envoi…" : c.font_file ? "Changer la police" : "Envoyer la police"}
                    <input type="file" accept=".ttf,.otf,font/ttf,font/otf" hidden
                      disabled={!!envoiActif}
                      onChange={(e) => { envoyerActif(c, "police", e.target.files[0]); e.target.value = ""; }} />
                  </label>
                  <button className="ghost small" onClick={() => setEdition(c)}>Modifier</button>
                  <button className="ghost small" onClick={() => removeCharte(c.id)}>Supprimer</button>
                </div>
              </div>
            )))}
          </div>
        )}
      </section>
    </div>
  );
}
