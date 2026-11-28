const API_BASE = (() => {
  const configured = localStorage.getItem("BATISWIFT_BFF_URL");
  if (configured) return configured.replace(/\/$/, "");
  return window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1"
    ? "http://127.0.0.1:8001"
    : window.location.origin;
})();

const $ = (id) => document.getElementById(id);

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>'"]/g, (char) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#039;", '"': "&quot;" }[char]));
}

async function api(path, options = {}) {
  const response = await fetch(`${API_BASE}${path}`, {
    credentials: "include",
    cache: "no-store",
    ...options,
  });
  if (response.status === 401) {
    window.location.assign(`${API_BASE}/auth/login?next=${encodeURIComponent("/")}`);
    return null;
  }
  if (!response.ok) throw new Error(`Erreur API ${response.status}`);
  return response.status === 204 ? null : response.json();
}

function statusLabel(status) {
  const labels = {
    unavailable: "Source non disponible",
    billed: "Facturé",
    measured_unbilled: "Mesuré, non facturé",
    estimated: "Prévision estimée",
    manual: "Saisie manuelle",
  };
  return labels[status] || status;
}

function renderMetrics(containerId, metrics) {
  const container = $(containerId);
  const template = $("metric-template");
  container.replaceChildren();
  Object.values(metrics).forEach((metric) => {
    const card = template.content.firstElementChild.cloneNode(true);
    card.querySelector(".metric-label").textContent = metric.label;
    card.querySelector(".metric-value").textContent =
      metric.value === null || metric.value === undefined
        ? "—"
        : typeof metric.value === "number"
          ? metric.value.toLocaleString("fr-FR")
          : metric.value;
    card.querySelector(".metric-status").textContent = statusLabel(metric.status);
    container.appendChild(card);
  });
}

function renderProviders(providers) {
  const consoles = {
    "Clever Cloud": "https://console.clever-cloud.com/",
    "Mistral": "https://console.mistral.ai/",
    "Stripe": "https://dashboard.stripe.com/",
    "Brevo": "https://app.brevo.com/",
  };
  $("provider-grid").innerHTML = providers.map((provider) => `
    <article class="provider-card">
      <header>
        <h3>${escapeHtml(provider.name)}</h3>
        <a href="${escapeHtml(consoles[provider.name] || "#")}" target="_blank" rel="noopener noreferrer">Console officielle</a>
      </header>
      <dl>
        <dt>Connexion</dt><dd>${escapeHtml(statusLabel(provider.connection))}</dd>
        <dt>Consommation</dt><dd>${escapeHtml(statusLabel(provider.consumption))}</dd>
        <dt>Coûts</dt><dd>${escapeHtml(statusLabel(provider.cost))}</dd>
        <dt>Dernière synchro.</dt><dd>${provider.last_sync ? escapeHtml(provider.last_sync) : "—"}</dd>
      </dl>
    </article>
  `).join("");
}

function renderInfrastructure(infrastructure) {
  const services = infrastructure.services;
  const database = infrastructure.database;
  $("infrastructure-summary").innerHTML = `
    <div class="health-row"><span>Services</span><strong>${escapeHtml(statusLabel(services.status))}</strong></div>
    <div class="health-row"><span>Base de données</span><strong>${escapeHtml(statusLabel(database.status))}</strong></div>
    <div class="health-row"><span>Incidents</span><strong>${infrastructure.incidents.length}</strong></div>
    <div class="health-row"><span>Alertes</span><strong>${infrastructure.alerts.length}</strong></div>
  `;
}

function renderMarketplace(marketplace) {
  const container = $("tier-grid");
  if (!container) return;
  const tiers = marketplace?.price_tiers || {};
  const entries = Object.entries(tiers);
  if (entries.length === 0) {
    container.innerHTML = `<div style="grid-column: 1/-1; padding: 16px; color: var(--muted); background: var(--surface); border-radius: 12px; border: 1px solid var(--line);">En attente de connexion avec le backend commercial Agent BTP.</div>`;
    return;
  }
  container.innerHTML = entries.map(([key, t]) => `
    <article class="tier-card">
      <div class="tier-price">${t.price_eur} € <span>/ lead</span></div>
      <div class="tier-label">${escapeHtml(t.label)}</div>
      <div class="tier-stats">
        <div><span>Total leads :</span> <strong>${t.total_leads || 0}</strong></div>
        <div><span>Ventes :</span> <strong>${t.sales_count || 0}</strong></div>
        <div><span>CA généré :</span> <strong style="color:var(--success)">${(t.revenue_eur || 0).toLocaleString("fr-FR")} €</strong></div>
      </div>
    </article>
  `).join("");
}

function renderAlerts(alerts) {
  const container = $("alerts-area");
  if (!container) return;
  if (!alerts || alerts.length === 0) {
    container.innerHTML = "";
    return;
  }
  container.innerHTML = alerts.map(a => `
    <div class="alert-card ${escapeHtml(a.level || 'info')}">
      <span class="alert-icon">${a.level === 'critical' ? '🚨' : a.level === 'warning' ? '⚠️' : 'ℹ️'}</span>
      <div><strong>${escapeHtml(a.title || 'Alerte')} :</strong> ${escapeHtml(a.message || '')}</div>
    </div>
  `).join("");
}

async function loadCockpit() {
  const refresh = $("refresh-btn");
  refresh.disabled = true;
  try {
    const me = await api("/api/me");
    if (!me) return;
    $("session-email").textContent = me.email;

    const cockpit = await api("/api/cockpit");
    if (!cockpit) return;
    renderMetrics("financial-grid", cockpit.financial);
    renderMetrics("commercial-grid", cockpit.commercial);
    renderMarketplace(cockpit.marketplace);
    renderAlerts(cockpit.infrastructure?.alerts);
    renderProviders(cockpit.providers);
    renderInfrastructure(cockpit.infrastructure);
    $("agent-summary").textContent =
      `Niveau ${cockpit.agent.level} · ${cockpit.agent.detail} Aucun déclenchement sensible autorisé.`;
    $("updated-at").textContent = new Date().toLocaleString("fr-FR");
  } catch (error) {
    $("data-notice").innerHTML =
      `<strong>Connexion indisponible</strong><span>${escapeHtml(error.message)}</span>`;
  } finally {
    refresh.disabled = false;
  }
}

$("refresh-btn").addEventListener("click", loadCockpit);
$("logout-btn").addEventListener("click", async () => {
  const csrfCookie = document.cookie.split("; ").find((item) => {
    const name = item.split("=")[0];
    return name === "__Host-bsadmin_csrf" || name === "bsadmin_csrf";
  });
  const csrfToken = csrfCookie ? decodeURIComponent(csrfCookie.split("=")[1]) : "";
  await api("/auth/logout", {
    method: "POST",
    headers: csrfToken ? { "X-CSRF-Token": csrfToken } : {},
  });
  window.location.assign(`${API_BASE}/auth/login?next=${encodeURIComponent("/")}`);
});

loadCockpit();
