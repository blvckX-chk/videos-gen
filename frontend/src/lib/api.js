// Petit client pour l'API backend.
const BASE = "/api";

// Rôle courant (Slice 5) — envoyé en en-tête X-Role. Défaut admin (« moi d'abord »).
export function getRole() {
  try { return localStorage.getItem("bu-role") || "admin"; } catch { return "admin"; }
}
export function setRole(r) {
  try { localStorage.setItem("bu-role", r); } catch { /* ignore */ }
}
// Secret admin (baseline solo-prod) — envoyé en en-tête X-Admin-Secret.
// Requis en production pour déverrouiller le rôle admin ; inutile en dev/solo.
export function getAdminSecret() {
  try { return localStorage.getItem("bu-admin-secret") || ""; } catch { return ""; }
}
export function setAdminSecret(s) {
  try {
    if (s) localStorage.setItem("bu-admin-secret", s);
    else localStorage.removeItem("bu-admin-secret");
  } catch { /* ignore */ }
}
function roleHeaders(extra = {}) {
  const h = { "X-Role": getRole(), ...extra };
  const secret = getAdminSecret();
  if (secret) h["X-Admin-Secret"] = secret;
  return h;
}

async function json(res) {
  if (!res.ok) {
    const corps = await res.json().catch(() => ({}));
    throw new Error(messageErreur(corps.detail) || `Erreur ${res.status}`);
  }
  return res.json();
}

// Une erreur de validation (422) arrive en liste d'objets : sans ce
// dépliage, l'utilisateur lirait « [object Object] » au lieu de « Un carton de
// titre a besoin d'un titre ».
function messageErreur(detail) {
  if (!detail) return null;
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail)) {
    return detail
      .map((e) => String(e?.msg ?? e).replace(/^Value error,\s*/, ""))
      .filter(Boolean)
      .join(" · ");
  }
  return String(detail);
}

export const api = {
  providers: () => fetch(`${BASE}/providers`).then(json),
  presets: () => fetch(`${BASE}/presets`, { cache: "no-store" }).then(json),
  enhance: (prompt) =>
    fetch(`${BASE}/enhance`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ prompt }),
    }).then(json),
  generate: (payload) =>
    fetch(`${BASE}/generate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    }).then(json),
  job: (id) => fetch(`${BASE}/jobs/${id}`).then(json),
  jobs: () => fetch(`${BASE}/jobs`).then(json),

  // Slice 1 — ingestion PDF + clarification
  ingest: (file) => {
    const fd = new FormData();
    fd.append("file", file);
    return fetch(`${BASE}/ingest`, { method: "POST", body: fd }).then(json);
  },
  brief: (document_id, answers) =>
    fetch(`${BASE}/brief`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ document_id, answers }),
    }).then(json),
  storyboard: (brief) =>
    fetch(`${BASE}/storyboard`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(brief),
    }).then(json),
  render: (storyboard, opts = {}) =>
    fetch(`${BASE}/render`, {
      method: "POST",
      headers: roleHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ storyboard, tier: "free", ...opts }),
    }).then(json),
  renderStatus: (id) => fetch(`${BASE}/render/${id}`).then(json),
  voices: () => fetch(`${BASE}/voices`).then(json),

  // Console conversationnelle KORA
  chat: (message, opts = {}) =>
    fetch(`${BASE}/chat`, {
      method: "POST",
      headers: roleHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ message, ...opts }),
    }).then(json),

  // Copywriting (Slice 6)
  copy: {
    platforms: () => fetch(`${BASE}/copy/platforms`).then(json),
    generate: (req) =>
      fetch(`${BASE}/copy`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(req),
      }).then(json),
  },

  // Identité & marque (Slice 5)
  identity: {
    me: () => fetch(`${BASE}/identity/me`, { headers: roleHeaders(), cache: "no-store" }).then(json),
    chartes: () => fetch(`${BASE}/identity/chartes`).then(json),
    createCharte: (charte) =>
      fetch(`${BASE}/identity/chartes`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(charte),
      }).then(json),
    deleteCharte: (id) =>
      fetch(`${BASE}/identity/chartes/${id}`, { method: "DELETE" }).then(json),
    /** Logo (PNG/JPEG/WebP) ou police (TTF/OTF) d'une charte. */
    uploadActif: (id, genre, file) => {
      const fd = new FormData();
      fd.append("file", file);
      return fetch(`${BASE}/identity/chartes/${id}/${genre === "police" ? "font" : "logo"}`,
        { method: "POST", body: fd }).then(json);
    },
    proposeChartes: (req) =>
      fetch(`${BASE}/identity/chartes/propose`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(req),
      }).then(json),
  },

  // Audio toolkit
  audio: {
    info: () => fetch(`${BASE}/audio/info`).then(json),
    library: () => fetch(`${BASE}/audio/library`).then(json),
    clip: (id) => fetch(`${BASE}/audio/clips/${id}`).then(json),
    del: (id) => fetch(`${BASE}/audio/clips/${id}`, { method: "DELETE" }).then(json),
    uploadVideo: (file, name) => {
      const fd = new FormData();
      fd.append("file", file);
      if (name) fd.append("name", name);
      return fetch(`${BASE}/audio/upload-video`, { method: "POST", body: fd }).then(json);
    },
    uploadAudio: (file, name) => {
      const fd = new FormData();
      fd.append("file", file);
      if (name) fd.append("name", name);
      return fetch(`${BASE}/audio/upload-audio`, { method: "POST", body: fd }).then(json);
    },
    separate: (clipId) =>
      fetch(`${BASE}/audio/clips/${clipId}/separate`, { method: "POST" }).then(json),
    apply: (payload) =>
      fetch(`${BASE}/audio/apply`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }).then(json),
    job: (id) => fetch(`${BASE}/audio/jobs/${id}`).then(json),
  },

  // Graphic design
  design: {
    info: () => fetch(`${BASE}/design/info`).then(json),
    assets: () => fetch(`${BASE}/design/assets`).then(json),
    asset: (id) => fetch(`${BASE}/design/assets/${id}`).then(json),
    del: (id) => fetch(`${BASE}/design/assets/${id}`, { method: "DELETE" }).then(json),
    upload: (file, name) => {
      const fd = new FormData();
      fd.append("file", file);
      if (name) fd.append("name", name);
      return fetch(`${BASE}/design/upload`, { method: "POST", body: fd }).then(json);
    },
    generate: (payload) =>
      fetch(`${BASE}/design/generate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }).then(json),
    removeBg: (asset_id) =>
      fetch(`${BASE}/design/remove-bg`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ asset_id }),
      }).then(json),
    enhance: (payload) =>
      fetch(`${BASE}/design/enhance`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }).then(json),
    resize: (asset_id, formats) =>
      fetch(`${BASE}/design/resize`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ asset_id, formats }),
      }).then(json),
    quoteCard: (payload) =>
      fetch(`${BASE}/design/templates/quote-card`, {
        method: "POST",
        headers: roleHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify(payload),
      }).then(json),
    templates: () => fetch(`${BASE}/design/templates`).then(json),
    renderTemplate: (payload) =>
      fetch(`${BASE}/design/templates/render`, {
        method: "POST",
        headers: roleHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify(payload),
      }).then(json),
    agentPlan: (payload) =>
      fetch(`${BASE}/design/agent/plan`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }).then(json),
    agentRun: (payload) =>
      fetch(`${BASE}/design/agent/run`, {
        method: "POST",
        headers: roleHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify(payload),
      }).then(json),
    job: (id) => fetch(`${BASE}/design/jobs/${id}`).then(json),
  },

  // Médiathèque (photos, rushes vidéo, audio)
  media: {
    list: (kind) =>
      fetch(`${BASE}/media${kind ? `?kind=${kind}` : ""}`, { cache: "no-store" }).then(json),
    get: (id) => fetch(`${BASE}/media/${id}`, { cache: "no-store" }).then(json),
    upload: (file, name) => {
      const fd = new FormData();
      fd.append("file", file);
      if (name) fd.append("name", name);
      return fetch(`${BASE}/media/upload`, { method: "POST", body: fd }).then(json);
    },
    del: (id) => fetch(`${BASE}/media/${id}`, { method: "DELETE" }).then(json),
    // Auteur, licence, nom : la provenance qui décide du droit d'usage.
    update: (id, meta) =>
      fetch(`${BASE}/media/${id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(meta),
      }).then(json),
  },

  // Composition musicale par IA (option payante)
  music: {
    info: () => fetch(`${BASE}/music/generation`, { cache: "no-store" }).then(json),
    generate: (prompt) =>
      fetch(`${BASE}/music/generate`, {
        method: "POST",
        headers: roleHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ prompt }),
      }).then(json),
    job: (id) => fetch(`${BASE}/music/jobs/${id}`, { cache: "no-store" }).then(json),
  },

  // Tri et curation des photos (déterministe + vision Tchavi)
  curation: {
    tchavi: () => fetch(`${BASE}/curation/tchavi`, { cache: "no-store" }).then(json),
    analyze: (media_ids) =>
      fetch(`${BASE}/curation/analyze`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ media_ids: media_ids || null }),
      }).then(json),
    scenario: (payload) =>
      fetch(`${BASE}/curation/scenario`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      }).then(json),
  },

  // Montage vidéo (timelines + rendu)
  montage: {
    timelines: () => fetch(`${BASE}/montage/timelines`, { cache: "no-store" }).then(json),
    saveTimeline: (timeline) =>
      fetch(`${BASE}/montage/timelines`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(timeline),
      }).then(json),
    render: (payload) =>
      fetch(`${BASE}/montage/render`, {
        method: "POST",
        headers: roleHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify(payload),
      }).then(json),
    job: (id) => fetch(`${BASE}/montage/jobs/${id}`, { cache: "no-store" }).then(json),
    jobs: () => fetch(`${BASE}/montage/jobs`, { cache: "no-store" }).then(json),
  },

  // Banques de médias libres (Pexels / Pixabay)
  stock: {
    sources: () => fetch(`${BASE}/stock/sources`, { cache: "no-store" }).then(json),
    search: (q, kind = "photo", source = "") =>
      fetch(`${BASE}/stock/search?q=${encodeURIComponent(q)}&kind=${kind}` +
            (source ? `&source=${source}` : ""), { cache: "no-store" }).then(json),
    clips: () => fetch(`${BASE}/stock/clips`, { cache: "no-store" }).then(json),
    import: (item, query = "") =>
      fetch(`${BASE}/stock/import`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ item, query }),
      }).then(json),
  },

  // Super-agent unifié (campagne multi-modalités)
  campaign: {
    plan: (payload) =>
      fetch(`${BASE}/campaign/plan`, {
        method: "POST",
        headers: roleHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify(payload),
      }).then(json),
    run: (payload) =>
      fetch(`${BASE}/campaign/run`, {
        method: "POST",
        headers: roleHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify(payload),
      }).then(json),
    job: (id) => fetch(`${BASE}/campaign/jobs/${id}`).then(json),
    jobs: () => fetch(`${BASE}/campaign/jobs`).then(json),
  },
  panels: (document_id, direction = "ltr", maxPages = 12) =>
    fetch(
      `${BASE}/documents/${document_id}/panels?direction=${direction}&max_pages=${maxPages}`,
      { method: "POST" }
    ).then(json),
};
