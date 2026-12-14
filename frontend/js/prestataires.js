const API_BASE = (() => {
  const configured = window.BATISWIFT_BFF_URL;
  if (configured) return configured.replace(/\/$/, "");
  return window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1"
    ? "http://127.0.0.1:8001" : window.location.origin;
})();

function escapeHtml(v) {
  return String(v ?? "").replace(/[&<>'"]/g, c =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#039;", '"': "&quot;" }[c]));
}

function connBadge(status) {
  const map = {
    active:        ["active",    "Actif"],
    available:     ["available", "Disponible"],
    testing:       ["testing",   "En test"],
    inactive:      ["inactive",  "Inactif"],
    configured:    ["ok",        "Connecté"],
    not_configured:["nc",        "Non configuré"],
    error:         ["err",       "Erreur"],
    partial:       ["partial",   "Partiel"],
    success:       ["ok",        "OK"],
    unavailable:   ["nc",        "Indisponible"],
  };
  const [cls, label] = map[status] || ["nc", status];
  return `<span class="conn-badge conn-${cls}">${escapeHtml(label)}</span>`;
}

function scopeBadge(scope) {
  const map = { admin: "Admin", commercial: "Commercial", both: "Admin + Commercial" };
  return `<span class="scope-badge scope-${scope}">${escapeHtml(map[scope] || scope)}</span>`;
}

function categoryLabel(cat) {
  return {
    infrastructure: "Infrastructure",
    database: "Base de données",
    ai: "Intelligence artificielle",
    payments: "Paiements",
    email: "Emails",
    backend: "Backend",
    code: "Code source",
  }[cat] || cat;
}

function categoryIcon(cat) {
  return { infrastructure: "☁", database: "🗄", ai: "✦", payments: "⚡",
           email: "✉", backend: "⬡", code: "⑂" }[cat] || "◇";
}

function fmtDate(ts) {
  if (!ts) return "—";
  return new Date(typeof ts === "number" ? ts * 1000 : ts).toLocaleString("fr-FR");
}

async function api(path, options = {}) {
  const method = (options.method || "GET").toUpperCase();
  const headers = { ...(options.headers || {}) };
  if (!["GET", "HEAD", "OPTIONS"].includes(method)) {
    const csrf = await fetch(`${API_BASE}/auth/csrf`, { credentials: "include", cache: "no-store" });
    if (csrf.status === 401) { window.location.assign(`${API_BASE}/auth/login?next=${encodeURIComponent(location.pathname)}`); return null; }
    if (!csrf.ok) throw new Error(`Erreur CSRF ${csrf.status}`);
    headers["X-CSRF-Token"] = (await csrf.json()).token;
  }
  const r = await fetch(`${API_BASE}${path}`, { credentials: "include", cache: "no-store", ...options, headers });
  if (r.status === 401) { window.location.assign(`${API_BASE}/auth/login?next=${encodeURIComponent("/prestataires.html")}`); return null; }
  if (!r.ok) throw new Error(`Erreur API ${r.status} sur ${path}`);
  return r.status === 204 ? null : r.json();
}

// ── Icônes par fournisseur ───────────────────────────────────────────────
const PROVIDER_ICONS = {
  clever_cloud: { icon: "☁", bg: "#e8f4ff" },
  postgresql_clevercloud: { icon: "🗄", bg: "#e8f4ff" },
  postgresql_neon: { icon: "🗄", bg: "#ecfdf5" },
  postgresql_supabase: { icon: "🗄", bg: "#fdf2f8" },
  stripe: { icon: "⚡", bg: "#f0f0ff" },
  mistral: { icon: "✦", bg: "#fdf4ff" },
  agent_btp: { icon: "⬡", bg: "#f0fdf4" },
  brevo: { icon: "✉", bg: "#fff7ed" },
  github: { icon: "⑂", bg: "#f6f8fa" },
  render_bff: { icon: "▲", bg: "#f0fdf4" },
  scalingo: { icon: "☁", bg: "#eff6ff" },
  scaleway: { icon: "☁", bg: "#faf5ff" },
};

function getIcon(id) {
  return PROVIDER_ICONS[id] || { icon: "◇", bg: "#f8fafc" };
}

// ── Construction d'une carte fournisseur ─────────────────────────────────
function buildCard(entry, liveData, liveError) {
  const { icon, bg } = getIcon(entry.id);
  const statusBadge = connBadge(entry.status);
  const scope = scopeBadge(entry.scope);

  let infoRows = "";
  if (entry.missing_env && entry.missing_env.length > 0) {
    const vars = entry.missing_env.map(v => `<code>${escapeHtml(v)}</code>`).join(", ");
    infoRows += `<div class="missing-vars">Variables requises manquantes : ${vars}</div>`;
  }
  if (entry.optional_configured && entry.optional_configured.length > 0) {
    const vars = entry.optional_configured.map(v => `<code>${escapeHtml(v)}</code>`).join(", ");
    infoRows += `<dl class="prov-dl"><dt>Options activées</dt><dd style="text-align:left">${vars}</dd></dl>`;
  }

  // Données temps-réel si disponibles
  let liveRows = "";
  let liveDetails = "";
  if (liveData && entry.api_endpoint) {
    const conn = liveData.connection || (liveData.artisans != null ? "configured" : "not_configured");
    const liveConn = connBadge(conn);
    liveRows = `<dl class="prov-dl">
      <dt>Connexion live</dt><dd>${liveConn}</dd>`;
    if (liveData.last_sync) liveRows += `<dt>Dernière synchro.</dt><dd>${escapeHtml(fmtDate(liveData.last_sync))}</dd>`;
    if (liveData.organisations) liveRows += `<dt>Organisations</dt><dd>${escapeHtml(String(liveData.organisations.length))}</dd>`;
    if (liveData.applications) liveRows += `<dt>Applications</dt><dd>${escapeHtml(String(liveData.applications.length))}</dd>`;
    if (liveData.payments) liveRows += `<dt>Paiements</dt><dd>${escapeHtml(String(liveData.payments.length))}</dd>`;
    if (liveData.subscriptions) liveRows += `<dt>Abonnements</dt><dd>${escapeHtml(String(liveData.subscriptions.length))}</dd>`;
    if (liveData.models) liveRows += `<dt>Modèles IA</dt><dd>${escapeHtml(String(liveData.models.length))}</dd>`;
    if (liveData.artisans != null) liveRows += `<dt>Artisans</dt><dd>${escapeHtml(String(liveData.artisans))}</dd>`;
    if (liveData.customers != null) liveRows += `<dt>Clients</dt><dd>${escapeHtml(String(liveData.customers))}</dd>`;
    liveRows += `</dl>`;
    if (liveData.errors && liveData.errors.length > 0) {
      liveDetails = `<ul class="detail-list">${liveData.errors.map(e =>
        `<li style="color:#c0392b"><span class="detail-key">Erreur</span>${escapeHtml(e)}</li>`).join("")}</ul>`;
    }
  } else if (liveError && entry.api_endpoint) {
    liveRows = `<dl class="prov-dl"><dt>Connexion live</dt><dd>${connBadge("error")}</dd></dl>`;
  }

  // Fonctionnalités fournies
  const features = (entry.features_provided || []).slice(0, 4);
  const featList = features.length > 0
    ? `<ul class="detail-list">${features.map(f => `<li><span class="detail-key">Fonctionnalité</span>${escapeHtml(f)}</li>`).join("")}</ul>`
    : "";

  // Alternatives
  const alts = (entry.alternatives || []).slice(0, 3);
  const altBadges = alts.map(a => `<span style="font-size:10px;padding:2px 7px;border-radius:999px;background:#f1f5f9;color:#475569">${escapeHtml(a)}</span>`).join(" ");

  // Bouton sync si disponible
  const syncBtn = entry.finance_sync_endpoint
    ? `<button class="prov-sync-btn" data-sync="${escapeHtml(entry.finance_sync_endpoint)}" type="button" title="Synchroniser les données financières">↻ Sync finances</button>`
    : "";

  return `
    <div class="prov-card" data-provider-id="${escapeHtml(entry.id)}" data-scope="${escapeHtml(entry.scope)}" data-status="${escapeHtml(entry.status)}">
      <div class="prov-card-header">
        <div class="prov-card-title">
          <div class="prov-icon" style="background:${escapeHtml(bg)}">${escapeHtml(icon)}</div>
          <div>
            <p class="prov-name">${escapeHtml(entry.name)}</p>
            <p class="prov-category">${escapeHtml(categoryLabel(entry.category))} · ${scope}</p>
          </div>
        </div>
        ${statusBadge}
      </div>
      <p style="font-size:12px;color:var(--muted);margin:0">${escapeHtml(entry.description)}</p>
      ${infoRows}
      ${liveRows}
      ${liveDetails}
      ${featList}
      ${alts.length > 0 ? `<div style="display:flex;gap:5px;flex-wrap:wrap;align-items:center"><span style="font-size:11px;color:var(--muted)">Alternatives :</span>${altBadges}</div>` : ""}
      <div class="prov-actions">
        <a class="prov-link" href="${escapeHtml(entry.console_url)}" target="_blank" rel="noopener noreferrer">↗ Console</a>
        ${syncBtn}
      </div>
    </div>`;
}

// ── Résumé par catégorie ─────────────────────────────────────────────────
function buildCategorySummary(catalogData) {
  const byCategory = {};
  for (const entry of catalogData) {
    if (!byCategory[entry.category]) byCategory[entry.category] = { active: 0, available: 0, testing: 0, inactive: 0 };
    const cat = byCategory[entry.category];
    if (cat[entry.status] !== undefined) cat[entry.status]++;
  }
  const container = document.getElementById("category-summary");
  container.innerHTML = Object.entries(byCategory).map(([cat, counts]) => `
    <div class="cat-pill">
      <span class="cat-pill-name">${escapeHtml(categoryIcon(cat))} ${escapeHtml(categoryLabel(cat))}</span>
      <span class="cat-pill-counts">
        ${counts.active > 0 ? `<span style="color:#166534">${counts.active} actif${counts.active > 1 ? "s" : ""}</span>` : ""}
        ${counts.testing > 0 ? `<span style="color:#9a3412"> · ${counts.testing} en test</span>` : ""}
        ${counts.inactive > 0 ? `<span style="color:#94a3b8"> · ${counts.inactive} inactif${counts.inactive > 1 ? "s" : ""}</span>` : ""}
      </span>
    </div>`).join("");
}

// ── Remplissage des selects de migration ────────────────────────────────
function populateSwitchSelects(catalogData) {
  const fromSel = document.getElementById("switch-from");
  const toSel = document.getElementById("switch-to");
  const byCategory = {};
  for (const e of catalogData) {
    byCategory[e.category] = byCategory[e.category] || [];
    byCategory[e.category].push(e);
  }
  for (const [cat, providers] of Object.entries(byCategory)) {
    const groupLabel = categoryLabel(cat);
    const fromGrp = document.createElement("optgroup");
    fromGrp.label = groupLabel;
    const toGrp = document.createElement("optgroup");
    toGrp.label = groupLabel;
    for (const p of providers) {
      fromGrp.appendChild(new Option(`${p.name} [${p.status}]`, p.id));
      toGrp.appendChild(new Option(`${p.name} [${p.status}]`, p.id));
    }
    fromSel.appendChild(fromGrp);
    toSel.appendChild(toGrp);
  }
}

// ── Chargement du guide de migration ────────────────────────────────────
async function loadSwitchGuide() {
  const fromId = document.getElementById("switch-from").value;
  const toId = document.getElementById("switch-to").value;
  const result = document.getElementById("switch-guide-result");
  if (!fromId || !toId) { result.innerHTML = `<p style="color:var(--muted);font-size:13px">Sélectionnez les deux fournisseurs.</p>`; return; }
  if (fromId === toId) { result.innerHTML = `<p style="color:#9a3412;font-size:13px">Sélectionnez deux fournisseurs différents.</p>`; return; }
  result.innerHTML = `<p style="color:var(--muted);font-size:13px">Chargement…</p>`;
  try {
    const guide = await api(`/api/catalog/switching-guide/${encodeURIComponent(fromId)}/${encodeURIComponent(toId)}`);
    if (!guide) return;
    if (guide.detail) { result.innerHTML = `<p style="color:#9a3412;font-size:13px">${escapeHtml(guide.detail)}</p>`; return; }

    const stepsHtml = guide.steps && guide.steps.length > 0
      ? `<ul class="guide-steps">${guide.steps.map(s => `<li>${escapeHtml(s)}</li>`).join("")}</ul>`
      : `<p style="color:var(--muted);font-size:13px">Procédure détaillée non encore disponible pour cette paire de fournisseurs. Consultez la documentation officielle des deux services.</p>`;

    const risksHtml = guide.risks && guide.risks.length > 0
      ? `<div class="guide-block"><div class="guide-block-title">⚠ Risques à anticiper</div><ul class="risk-list">${guide.risks.map(r => `<li>${escapeHtml(r)}</li>`).join("")}</ul></div>`
      : "";

    result.innerHTML = `
      <h4 style="margin:16px 0 10px;font-size:14px">${escapeHtml(guide.from.name)} → ${escapeHtml(guide.to.name)}</h4>
      <div class="guide-block">
        <div class="guide-block-title">📋 Étapes</div>
        ${stepsHtml}
      </div>
      <div class="guide-block">
        <div class="guide-block-title">💾 Migration des données</div>
        <p style="margin:0;font-size:13px">${escapeHtml(guide.data_migration)}</p>
      </div>
      <div class="guide-block">
        <div class="guide-block-title">⏱ Interruption de service</div>
        <p style="margin:0;font-size:13px">${escapeHtml(guide.downtime)}</p>
      </div>
      ${risksHtml}
      <div class="guide-block">
        <div class="guide-block-title">↩ Retour arrière</div>
        <p style="margin:0;font-size:13px">${escapeHtml(guide.rollback)}</p>
      </div>
      ${guide.new_env_required && guide.new_env_required.length > 0
        ? `<div class="guide-block"><div class="guide-block-title">🔑 Variables requises pour ${escapeHtml(guide.to.name)}</div>
           <p style="margin:0;font-size:12px">${guide.new_env_required.map(v => `<code style="margin:2px;display:inline-block">${escapeHtml(v)}</code>`).join("")}</p></div>`
        : ""}
      <p style="font-size:11px;color:var(--muted);margin-top:12px">⚠ Ce guide est indicatif. Toute migration nécessite une validation humaine et une sauvegarde préalable des données.</p>`;
  } catch (err) {
    result.innerHTML = `<p style="color:#9a3412;font-size:13px">${escapeHtml(err.message)}</p>`;
  }
}

// ── Synchronisation financière ───────────────────────────────────────────
async function handleSync(endpoint) {
  const csrfCookie = document.cookie.split("; ").find(item =>
    ["__Host-bsadmin_csrf", "bsadmin_csrf"].includes(item.split("=")[0]));
  const csrfToken = csrfCookie ? decodeURIComponent(csrfCookie.split("=")[1]) : "";
  const btn = document.querySelector(`[data-sync="${endpoint}"]`);
  if (btn) { btn.disabled = true; btn.textContent = "↻ En cours…"; }
  try {
    const r = await api(endpoint, { method: "POST", headers: csrfToken ? { "X-CSRF-Token": csrfToken } : {} });
    if (r) alert(`Synchronisation terminée : ${r.created_or_updated ?? 0} entrée(s) mise(s) à jour.`);
  } catch (err) {
    alert(`Erreur de synchronisation : ${err.message}`);
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "↻ Sync finances"; }
  }
}

// ── Filtrage des cartes ──────────────────────────────────────────────────
let currentFilter = "all";
function applyFilter(filter) {
  currentFilter = filter;
  const cards = document.querySelectorAll("[data-provider-id]");
  for (const card of cards) {
    const scope = card.dataset.scope;
    const status = card.dataset.status;
    let visible = true;
    if (filter === "admin") visible = scope === "admin" || scope === "both";
    else if (filter === "commercial") visible = scope === "commercial" || scope === "both";
    else if (filter === "active") visible = status === "active";
    card.style.display = visible ? "" : "none";
  }
}

// ── Chargement principal ─────────────────────────────────────────────────
let catalogData = [];

async function loadProviders() {
  const grid = document.getElementById("providers-grid");
  try {
    const [me, catalog] = await Promise.all([api("/api/me"), api("/api/catalog/providers")]);
    if (!me || !catalog) return;
    document.getElementById("session-email").textContent = me.email;
    catalogData = catalog;

    buildCategorySummary(catalog);
    populateSwitchSelects(catalog);

    // Charger les données live pour les fournisseurs qui ont un endpoint
    const liveResults = await Promise.allSettled(
      catalog.map(e => e.api_endpoint ? api(e.api_endpoint) : Promise.resolve(null))
    );

    grid.innerHTML = catalog.map((entry, i) => {
      const r = liveResults[i];
      const liveData = r.status === "fulfilled" ? r.value : null;
      const liveError = r.status === "rejected" ? String(r.reason?.message || r.reason) : null;
      return buildCard(entry, liveData, liveError);
    }).join("");

    document.getElementById("updated-at").textContent = new Date().toLocaleString("fr-FR");
    applyFilter(currentFilter);

    // Attacher les boutons de sync
    for (const btn of document.querySelectorAll(".prov-sync-btn")) {
      btn.addEventListener("click", () => handleSync(btn.dataset.sync));
    }
  } catch (err) {
    document.getElementById("data-notice").innerHTML =
      `<strong>Erreur</strong><span>${escapeHtml(err.message)}</span>`;
    grid.innerHTML = "";
  }
}

// ── Tabs ─────────────────────────────────────────────────────────────────
for (const tab of document.querySelectorAll(".view-tab")) {
  tab.addEventListener("click", () => {
    document.querySelectorAll(".view-tab").forEach(t => t.classList.remove("active"));
    tab.classList.add("active");
    const view = tab.dataset.view;
    const isProvView = view !== "migration";
    document.getElementById("view-providers").style.display = isProvView ? "" : "none";
    document.getElementById("view-migration").style.display = isProvView ? "none" : "";
    if (isProvView) applyFilter(view);
  });
}

// ── Guide de migration ───────────────────────────────────────────────────
document.getElementById("switch-load-btn").addEventListener("click", loadSwitchGuide);

// ── Déconnexion ──────────────────────────────────────────────────────────
async function handleLogout() {
  const csrfCookie = document.cookie.split("; ").find(item =>
    ["__Host-bsadmin_csrf", "bsadmin_csrf"].includes(item.split("=")[0]));
  const csrfToken = csrfCookie ? decodeURIComponent(csrfCookie.split("=")[1]) : "";
  await api("/auth/logout", { method: "POST", headers: csrfToken ? { "X-CSRF-Token": csrfToken } : {} });
  window.location.assign(`${API_BASE}/auth/login`);
}

document.getElementById("refresh-btn").addEventListener("click", loadProviders);
document.getElementById("logout-btn").addEventListener("click", handleLogout);
loadProviders();
