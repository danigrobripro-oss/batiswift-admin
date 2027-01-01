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
    not_configured: "Non configuré",
    connected: "Connecté",
    partial: "Partiel",
    not_supported: "Non pris en charge",
    unauthorized: "Identifiants refusés",
    error: "Erreur",
    timeout: "Délai dépassé",
    unreachable: "Injoignable",
    invalid_response: "Réponse invalide",
    unknown: "Non vérifié",
    available: "Disponible",
    configured: "Configuré",
    measured: "Mesuré",
    currency_unavailable: "Devise non consolidée",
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

function renderCurrencyBreakdown(totals) {
  const container = $("financial-currency-breakdown");
  if (!container) return;
  const entries = Object.entries(totals || {});
  if (entries.length === 0) {
    container.textContent = "Répartition Stripe par devise indisponible.";
    return;
  }
  const format = (value, currency) => {
    if (typeof value !== "number" || !Number.isFinite(value)) return "—";
    try {
      return value.toLocaleString("fr-FR", {
        style: "currency",
        currency: currency,
      });
    } catch (_) {
      return `${value.toLocaleString("fr-FR")} ${currency}`;
    }
  };
  const columns = [
    ["turnover", "Chiffre d'affaires"],
    ["refunds", "Remboursements"],
    ["fees", "Frais"],
    ["expenses", "Dépenses"],
    ["balance_available", "Solde disponible"],
  ];
  container.innerHTML = `
    <p>Les montants sont séparés par devise, sans conversion.</p>
    <table><thead><tr><th>Devise</th>${columns.map(([, label]) => `<th>${escapeHtml(label)}</th>`).join("")}</tr></thead>
    <tbody>${entries.sort(([a], [b]) => a.localeCompare(b)).map(([currency, values]) => `
      <tr><td>${escapeHtml(currency)}</td>${columns.map(([key]) =>
        `<td>${escapeHtml(format(values[key], currency))}</td>`).join("")}</tr>
    `).join("")}</tbody></table>
  `;
}

function renderProviders(providers) {
  const consoles = {
    "Render": "https://dashboard.render.com/",
    "Clever Cloud": "https://console.clever-cloud.com/",
    "Scaleway": "https://console.scaleway.com/",
    "PostgreSQL": "https://console.clever-cloud.com/",
    "Gemini": "https://aistudio.google.com/app/apikey",
    "OpenAI compatible": "https://platform.openai.com/",
    "Mistral": "https://console.mistral.ai/",
    "Stripe": "https://dashboard.stripe.com/",
    "Brevo": "https://app.brevo.com/",
    "Infobip": "https://portal.infobip.com/",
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
  let diagnostics = $("agent-btp-diagnostics");
  if (!diagnostics) {
    diagnostics = document.createElement("article");
    diagnostics.id = "agent-btp-diagnostics";
    diagnostics.className = "tier-card";
    diagnostics.style.gridColumn = "1 / -1";
    container.before(diagnostics);
  }
  diagnostics.replaceChildren();
  const heading = document.createElement("h3");
  heading.textContent = "Connecteur Agent BTP";
  diagnostics.appendChild(heading);
  const connection = document.createElement("p");
  connection.textContent = `Connexion : ${statusLabel(marketplace?.connection || "unknown")}`;
  diagnostics.appendChild(connection);
  const componentLabels = {
    marketplace_metrics: "Métriques Marketplace",
    platform_stats: "Statistiques plateforme",
    subscriptions: "Abonnements",
  };
  const components = marketplace?.components || {};
  Object.entries(componentLabels).forEach(([key, label]) => {
    const component = components[key];
    const row = document.createElement("p");
    row.textContent = `${label} : ${statusLabel(component?.status || "unknown")}${component?.detail ? ` (${component.detail})` : ""}`;
    diagnostics.appendChild(row);
  });
  (marketplace?.errors || []).forEach((error) => {
    const detail = document.createElement("p");
    detail.textContent = error;
    diagnostics.appendChild(detail);
  });
  if (entries.length === 0) {
    container.innerHTML = `<div style="grid-column: 1/-1; padding: 16px; color: var(--muted); background: var(--surface); border-radius: 12px; border: 1px solid var(--line);">En attente de connexion avec le backend commercial Agent BTP.</div>`;
    return;
  }
  const metricsAvailable = marketplace?.metrics_available === true;
  const metricValue = (value) =>
    metricsAvailable && typeof value === "number" && Number.isFinite(value)
      ? String(value)
      : "Non vérifié";
  const revenueValue = (value) =>
    metricsAvailable && typeof value === "number" && Number.isFinite(value)
      ? `${value.toLocaleString("fr-FR")} €`
      : "Non vérifié";
  container.innerHTML = entries.map(([key, t]) => `
    <article class="tier-card">
      <div class="tier-price">${t.price_eur} € <span>/ lead</span></div>
      <div class="tier-label">${escapeHtml(t.label)}</div>
      <div class="tier-stats">
        <div><span>Total leads :</span> <strong>${escapeHtml(metricValue(t.total_leads))}</strong></div>
        <div><span>Ventes :</span> <strong>${escapeHtml(metricValue(t.sales_count))}</strong></div>
        <div><span>CA généré :</span> <strong style="color:var(--success)">${escapeHtml(revenueValue(t.revenue_eur))}</strong></div>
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
    renderCurrencyBreakdown(cockpit.financial_by_currency);
    renderMetrics("commercial-grid", cockpit.commercial);
    renderMarketplace(cockpit.marketplace);
    renderAlerts(cockpit.infrastructure?.alerts);
    renderProviders(cockpit.providers);
    renderInfrastructure(cockpit.infrastructure);
    const aiUsage = cockpit.agent.ai_usage || {};
    const usagePeriod = aiUsage.period_days;
    const providerUsages = Object.entries(aiUsage.providers || {});
    const providerLabel = (name) => ({
      gemini: "Gemini",
      openai_compatible: "OpenAI compatible",
      mistral: "Mistral",
    }[name] || name.replace(/_/g, " "));
    const selectedChain = Array.isArray(aiUsage.current_providers)
      ? aiUsage.current_providers.map(providerLabel).join(" → ")
      : "";
    const chainLabel = selectedChain
      ? `Fournisseurs sélectionnés : ${selectedChain}. `
      : "";
    const usageLabel = providerUsages.length === 0
      ? "Consommation IA non disponible."
      : `Consommation IA${usagePeriod ? ` sur ${usagePeriod} jours` : ""} : ` +
        providerUsages.map(([name, usage]) => {
          const calls = usage.calls === null || usage.calls === undefined
            ? "appels non mesurés"
            : `${usage.calls} appels`;
          const tokens = usage.tokens === null || usage.tokens === undefined
            ? "jetons non mesurés"
            : `${usage.tokens.toLocaleString("fr-FR")} jetons`;
          return `${providerLabel(name)} : ${calls}, ${tokens}`;
        }).join(" · ") + ".";
    const knownCosts = providerUsages
      .map(([, usage]) => usage.cost_eur)
      .filter((cost) => typeof cost === "number" && Number.isFinite(cost));
    const costLabel = knownCosts.length === 0
      ? "Coût IA indisponible."
      : `Coûts IA mesurés : ${knownCosts
          .map((cost) => cost.toLocaleString("fr-FR"))
          .join(" € + ")} €.`;
    $("agent-summary").textContent =
      `Niveau ${cockpit.agent.level} · ${cockpit.agent.detail} ${chainLabel}${usageLabel} ${costLabel} Aucun déclenchement sensible autorisé.`;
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
