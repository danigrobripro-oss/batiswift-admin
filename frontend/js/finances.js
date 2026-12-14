const API_BASE = (() => {
  const configured = window.BATISWIFT_BFF_URL;
  if (configured) return configured.replace(/\/$/, "");
  return window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1"
    ? "http://127.0.0.1:8001"
    : window.location.origin;
})();

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>'"]/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#039;", '"': "&quot;" }[c]));
}

function fmtAmount(cents, currency = "eur") {
  if (cents == null) return "—";
  return (cents / 100).toLocaleString("fr-FR", { style: "currency", currency: currency.toUpperCase() });
}

function fmtCurrencyAmount(amount, currency = "EUR") {
  const value = Number(amount);
  const code = String(currency || "EUR").toUpperCase();
  if (!Number.isFinite(value)) return "?";
  try {
    return value.toLocaleString("fr-FR", { style: "currency", currency: code });
  } catch (_) {
    return `${value.toLocaleString("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })} ${code}`;
  }
}

function fmtDate(ts) {
  if (!ts) return "—";
  return new Date(typeof ts === "number" ? ts * 1000 : ts).toLocaleDateString("fr-FR");
}

function badge(status) {
  const map = {
    succeeded: ["green", "Encaissé"],
    paid: ["green", "Payé"],
    active: ["green", "Actif"],
    trialing: ["green", "Essai"],
    manual: ["green", "Manuel"],
    pending: ["orange", "En attente"],
    failed: ["red", "Échoué"],
    canceled: ["grey", "Annulé"],
    past_due: ["red", "En retard"],
  };
  const [cls, label] = map[status] || ["grey", status];
  return `<span class="badge badge-${cls}">${escapeHtml(label)}</span>`;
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
  if (r.status === 401) { window.location.assign(`${API_BASE}/auth/login?next=${encodeURIComponent("/finances.html")}`); return null; }
  if (!r.ok) throw new Error(`Erreur API ${r.status}`);
  return r.status === 204 ? null : r.json();
}

async function loadFinances() {
  try {
    const me = await api("/api/me");
    if (!me) return;
    document.getElementById("session-email").textContent = me.email;

    const cockpit = await api("/api/cockpit");
    if (cockpit) {
      const f = cockpit.financial;
      if (f.turnover?.value != null) {
        document.getElementById("kpi-ca").textContent = fmtAmount(Math.round(f.turnover.value * 100));
        document.getElementById("kpi-ca-sub").textContent = f.turnover.source ? `Source : ${f.turnover.source}` : "Mesuré";
      }
      if (f.cash?.value != null) {
        document.getElementById("kpi-cash").textContent = fmtAmount(Math.round(f.cash.value * 100));
        document.getElementById("kpi-cash-sub").textContent = "Source : Stripe";
      }
      if (f.expenses?.value != null) {
        document.getElementById("kpi-exp").textContent = fmtAmount(Math.round(f.expenses.value * 100));
      }
      if (f.management_result?.value != null) {
        document.getElementById("kpi-result").textContent = fmtAmount(Math.round(f.management_result.value * 100));
        document.getElementById("kpi-result-sub").textContent = "Calculé (recettes - dépenses)";
      }
    }

    await loadEntries();

    const stripe = await api("/api/providers/stripe");
    if (!stripe || stripe.connection === "not_configured") {
      document.getElementById("payments-status").textContent = "Stripe non configuré";
      document.getElementById("subs-status").textContent = "Stripe non configuré";
      document.getElementById("payments-body").innerHTML = `<tr><td colspan="6" style="color:var(--muted);text-align:center;padding:24px">Clé Stripe non configurée — renseigner STRIPE_SECRET_KEY.</td></tr>`;
      document.getElementById("subs-body").innerHTML = `<tr><td colspan="5" style="color:var(--muted);text-align:center;padding:24px">Clé Stripe non configurée.</td></tr>`;
      return;
    }

    const payments = stripe.payments || [];
    document.getElementById("payments-status").textContent = `${payments.length} paiement(s)`;
    document.getElementById("payments-body").innerHTML = payments.length === 0
      ? `<tr><td colspan="6" style="color:var(--muted);text-align:center;padding:24px">Aucun paiement.</td></tr>`
      : payments.map(p => `
        <tr>
          <td>${fmtDate(p.created)}</td>
          <td>${escapeHtml(p.description || "—")}</td>
          <td>${escapeHtml(p.customer_email || p.customer || "—")}</td>
          <td class="amount">${fmtAmount(p.amount, p.currency)}</td>
          <td class="amount">${fmtAmount(p.fee)}</td>
          <td>${badge(p.status)}</td>
        </tr>`).join("");

    const subs = stripe.subscriptions || [];
    document.getElementById("subs-status").textContent = `${subs.length} abonnement(s)`;
    document.getElementById("subs-body").innerHTML = subs.length === 0
      ? `<tr><td colspan="5" style="color:var(--muted);text-align:center;padding:24px">Aucun abonnement.</td></tr>`
      : subs.map(s => `
        <tr>
          <td>${escapeHtml(s.customer_email || s.customer || "—")}</td>
          <td>${escapeHtml(s.plan_name || s.price || "—")}</td>
          <td>${badge(s.status)}</td>
          <td class="amount">${fmtAmount(s.amount, s.currency)} / ${escapeHtml(s.interval || "—")}</td>
          <td>${fmtDate(s.current_period_end)}</td>
        </tr>`).join("");

    const refunds = stripe.refunds || [];
    document.getElementById("refunds-status").textContent = `${refunds.length} remboursement(s)`;
    document.getElementById("refunds-body").innerHTML = refunds.length === 0
      ? `<tr><td colspan="4" style="color:var(--muted);text-align:center;padding:24px">Aucun remboursement.</td></tr>`
      : refunds.map(r => `
        <tr>
          <td>${fmtDate(r.created)}</td>
          <td>${escapeHtml(r.charge || r.payment_intent || "—")}</td>
          <td>${escapeHtml(r.reason || "—")}</td>
          <td class="amount">${fmtAmount(r.amount, r.currency)}</td>
        </tr>`).join("");

    document.getElementById("updated-at").textContent = new Date().toLocaleString("fr-FR");
  } catch (err) {
    document.getElementById("data-notice").innerHTML = `<strong>Erreur</strong><span>${escapeHtml(err.message)}</span>`;
  }
}

async function syncStripe() {
  const btn = document.getElementById("sync-stripe-btn");
  btn.disabled = true;
  btn.textContent = "Synchronisation…";
  try {
    const r = await api("/api/finance/sync/stripe", { method: "POST" });
    if (r) { btn.textContent = `✓ ${r.created_or_updated} entrée(s)`; await loadFinances(); }
    setTimeout(() => { btn.textContent = "↻ Synchro. Stripe"; btn.disabled = false; }, 3000);
  } catch (e) {
    btn.textContent = "Erreur";
    setTimeout(() => { btn.textContent = "↻ Synchro. Stripe"; btn.disabled = false; }, 3000);
  }
}

async function syncCC() {
  const btn = document.getElementById("sync-cc-btn");
  btn.disabled = true;
  btn.textContent = "Synchronisation…";
  try {
    const r = await api("/api/finance/sync/clevercloud", { method: "POST" });
    if (r) { btn.textContent = `✓ ${r.created_or_updated} entrée(s)`; await loadFinances(); }
    setTimeout(() => { btn.textContent = "↻ Synchro. Clever Cloud"; btn.disabled = false; }, 3000);
  } catch (e) {
    btn.textContent = "Erreur";
    setTimeout(() => { btn.textContent = "↻ Synchro. Clever Cloud"; btn.disabled = false; }, 3000);
  }
}

function getCsrfToken() {
  const csrfCookie = document.cookie.split("; ").find(item => {
    const name = item.split("=")[0];
    return name === "__Host-bsadmin_csrf" || name === "bsadmin_csrf";
  });
  return csrfCookie ? decodeURIComponent(csrfCookie.split("=")[1]) : "";
}

async function loadEntries() {
  try {
    const data = await api("/api/finance/entries");
    if (!data) return;
    const notice = document.getElementById("entries-notice");
    const summaryEl = document.getElementById("entries-summary");
    const statusEl = document.getElementById("entries-status");
    const bodyEl = document.getElementById("entries-body");
    if (!data.database_configured) {
      notice.style.display = "block";
      notice.textContent = "Base de données non configurée : la saisie manuelle nécessite DATABASE_URL.";
      statusEl.textContent = "Base non configurée";
      bodyEl.innerHTML = `<tr><td colspan="7" style="color:var(--muted);text-align:center;padding:24px">Base de données non configurée.</td></tr>`;
      return;
    }
    notice.style.display = "none";
    const summary = data.summary || {};
    const currencies = summary.by_currency || {};
    const otherTotals = Object.entries(currencies)
      .filter(([currency]) => currency !== "EUR")
      .map(([currency, totals]) => `${currency} : recettes ${fmtCurrencyAmount(totals.revenue, currency)}, dépenses ${fmtCurrencyAmount(totals.expenses, currency)}`);
    const summaryLabel = summary.complete === false ? "Totaux EUR (incomplets)" : "Totaux EUR";
    summaryEl.textContent = `${summaryLabel} : recettes ${fmtCurrencyAmount(summary.revenue_eur, "EUR")}, dépenses ${fmtCurrencyAmount(summary.expenses_eur, "EUR")}` +
      (otherTotals.length ? ` · Autres devises : ${otherTotals.join(" · ")}` : "");
    const rows = data.entries || [];
    statusEl.textContent = `${rows.length} écriture(s)`;
    bodyEl.innerHTML = rows.length === 0
      ? `<tr><td colspan="7" style="color:var(--muted);text-align:center;padding:24px">Aucune écriture enregistrée.</td></tr>`
      : rows.map(e => `
        <tr>
          <td>${fmtDate(e.occurred_at || e.collected_at)}</td>
          <td>${escapeHtml(e.category === "revenue" ? "Recette" : e.category === "expense" ? "Dépense" : e.category)}</td>
          <td>${escapeHtml(e.provider)}</td>
          <td>${escapeHtml(e.period || "—")}</td>
          <td><span class="source-tag">${escapeHtml(e.source || "—")}</span></td>
          <td class="amount">${escapeHtml(fmtCurrencyAmount(e.amount, e.currency))}</td>
          <td>${badge(e.status)}</td>
        </tr>`).join("");
  } catch (err) {
    document.getElementById("entries-status").textContent = "Indisponible";
  }
}

async function submitManualEntry(event) {
  event.preventDefault();
  const btn = document.getElementById("entry-submit-btn");
  const notice = document.getElementById("entries-notice");
  const csrfToken = getCsrfToken();
  btn.disabled = true;
  try {
    const payload = {
      category: document.getElementById("entry-category").value,
      provider: document.getElementById("entry-provider").value.trim(),
      amount: document.getElementById("entry-amount").value,
      currency: "EUR",
      period: document.getElementById("entry-period").value.trim() || null,
      description: document.getElementById("entry-description").value.trim() || null,
    };
    const res = await api("/api/finance/entries", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(csrfToken ? { "X-CSRF-Token": csrfToken } : {}),
      },
      body: JSON.stringify(payload),
    });
    if (res) {
      document.getElementById("manual-entry-form").reset();
      notice.style.display = "block";
      notice.textContent = `Écriture enregistrée (${res.provider} · ${res.amount} ${res.currency}).`;
      await loadFinances();
    }
  } catch (err) {
    notice.style.display = "block";
    notice.textContent = `Erreur : ${err.message}`;
  } finally {
    btn.disabled = false;
  }
}

async function handleLogout() {
  const csrfToken = getCsrfToken();
  await api("/auth/logout", { method: "POST", headers: csrfToken ? { "X-CSRF-Token": csrfToken } : {} });
  window.location.assign(`${API_BASE}/auth/login?next=${encodeURIComponent("/finances.html")}`);
}

document.getElementById("sync-stripe-btn").addEventListener("click", syncStripe);
document.getElementById("sync-cc-btn").addEventListener("click", syncCC);
document.getElementById("manual-entry-form").addEventListener("submit", submitManualEntry);
document.getElementById("logout-btn").addEventListener("click", handleLogout);
loadFinances();
