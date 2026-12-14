const API_BASE = (() => {
  const configured = window.BATISWIFT_BFF_URL;
  if (configured) return configured.replace(/\/$/, "");
  return window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1"
    ? "http://127.0.0.1:8001"
    : window.location.origin;
})();

function escapeHtml(v) {
  return String(v ?? "").replace(/[&<>'"]/g, c =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#039;", '"': "&quot;" }[c]));
}

function fmtTime(iso) {
  if (!iso) return "";
  return new Date(iso).toLocaleString("fr-FR");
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
  if (r.status === 401) { window.location.assign(`${API_BASE}/auth/login?next=${encodeURIComponent("/agent-ia.html")}`); return null; }
  if (!r.ok) throw new Error(`Erreur API ${r.status}`);
  return r.status === 204 ? null : r.json();
}

const analyses = [];

function appendMsg(text, type = "agent") {
  const container = document.getElementById("chat-messages");
  const div = document.createElement("div");
  div.className = `msg msg-${type}`;
  div.innerHTML = `${escapeHtml(text)}<div class="msg-time">${new Date().toLocaleTimeString("fr-FR")}</div>`;
  container.appendChild(div);
  container.scrollTop = container.scrollHeight;
}

function updateStatus(status) {
  if (!status) return;
  document.getElementById("agent-mode").textContent = status.mode || "—";
  document.getElementById("status-analyses").textContent = status.analyses_count ?? "—";
  document.getElementById("status-events").textContent = status.events_count ?? "—";
  const modeEl = document.getElementById("status-mode");
  const dotCls = status.mode === "observer" ? "dot-orange" : "dot-green";
  modeEl.innerHTML = `<span class="status-dot ${dotCls}"></span>${escapeHtml(status.mode || "—")}`;
  document.getElementById("status-model").textContent = status.model_integrated ? "Connecté" : "Non connecté";
}

function updateEvents(evts) {
  const el = document.getElementById("events-list");
  if (!evts || evts.length === 0) {
    el.innerHTML = `<div style="color:var(--muted);font-size:12px">Aucune alerte.</div>`;
    return;
  }
  el.innerHTML = evts.map(e => `
    <div class="info-row">
      <span>${escapeHtml(e.kind)}</span>
      <span style="color:${e.severity === "critical" ? "#c0392b" : "#e08c16"}">${escapeHtml(e.message.substring(0, 40))}</span>
    </div>`).join("");
}

function updateHistory() {
  const el = document.getElementById("history-list");
  if (analyses.length === 0) {
    el.innerHTML = `<div style="color:var(--muted);font-size:12px">Aucune analyse.</div>`;
    return;
  }
  el.innerHTML = analyses.slice(-5).reverse().map(a => `
    <div class="history-item">
      <strong>${escapeHtml(a.status)} — ${escapeHtml(a.provider || "")}</strong>
      <span>${fmtTime(a.created_at)}</span>
    </div>`).join("");
}

function updateAgentBtpTelemetry(cockpit) {
  const ai = cockpit?.agent?.ai_usage;
  const activeEl = document.getElementById("btp-ai-active");
  const costEl = document.getElementById("btp-ai-cost");
  const provEl = document.getElementById("btp-ai-providers");
  const tasksEl = document.getElementById("btp-ai-tasks");
  if (!ai) {
    provEl.textContent = "Télémétrie Agent BTP indisponible.";
    return;
  }
  const active = Array.isArray(ai.current_providers) && ai.current_providers.length > 0
    ? ai.current_providers.join(", ")
    : "—";
  activeEl.textContent = active;
  costEl.textContent = ai.cost_status === "measured" ? "Mesuré" : "Non disponible";

  const entries = Object.entries(ai.providers || {});
  if (entries.length === 0) {
    provEl.innerHTML = `<div>${escapeHtml(ai.connection === "available" ? "Aucun appel IA enregistré." : "Connecteur Agent BTP non configuré ou indisponible.")}</div>`;
  } else {
    provEl.innerHTML = entries.map(([name, p]) => {
      const tokens = p.tokens == null ? "jetons n/m" : `${Number(p.tokens).toLocaleString("fr-FR")} tok`;
      const cost = p.cost_eur == null ? "Coût n/d" : `${p.cost_eur} €`;
      return `<div class="info-row"><span>${escapeHtml(name)} (${escapeHtml(p.model || "—")})</span><span>${escapeHtml(String(p.calls ?? 0))} app · ${escapeHtml(tokens)} · ${escapeHtml(cost)}</span></div>`;
    }).join("");
  }

  const tasks = Array.isArray(ai.tasks) ? ai.tasks : [];
  tasksEl.innerHTML = tasks.length === 0
    ? ""
    : `<div class="telemetry-tasks-head">Par tâche (${escapeHtml(String(ai.period_days || 30))} j)</div>`
      + tasks.map(t => `<div class="info-row"><span>${escapeHtml(t.task)}</span><span>${escapeHtml(String(t.calls ?? 0))} app${t.total_tokens != null ? ` · ${Number(t.total_tokens).toLocaleString("fr-FR")} tok` : ""}</span></div>`).join("");
}

async function loadStatus() {
  try {
    const me = await api("/api/me");
    if (!me) return;
    document.getElementById("session-email").textContent = me.email;

    const [status, events, cockpit] = await Promise.allSettled([
      api("/api/agent/status"),
      api("/api/agent/events"),
      api("/api/cockpit"),
    ]);
    if (status.status === "fulfilled") updateStatus(status.value);
    if (events.status === "fulfilled") updateEvents(events.value?.events);
    if (cockpit.status === "fulfilled") updateAgentBtpTelemetry(cockpit.value);
  } catch (err) {
    appendMsg(`Erreur de chargement : ${err.message}`, "system");
  }
}

async function sendMessage() {
  const input = document.getElementById("chat-input");
  const btn = document.getElementById("send-btn");
  const text = input.value.trim();
  if (!text) return;

  appendMsg(text, "user");
  input.value = "";
  btn.disabled = true;

  try {
    const model = document.getElementById("model-selector").value;
    const result = await api("/api/agent/analyze", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ query: text, model }),
    });
    if (!result) return;

    analyses.push(result);
    updateHistory();

    if (result.status === "disabled") {
      appendMsg(`⚠ Modèle IA non configuré — ${result.reason || "Clé API Mistral manquante."}`, "agent");
    } else if (result.status === "ready") {
      appendMsg(`✓ Agent prêt (${result.provider || "—"} / ${result.model || "—"}). La réponse complète nécessite une intégration Mistral active. Clé manquante ou non connectée en environnement local.`, "agent");
    } else {
      appendMsg(JSON.stringify(result, null, 2), "agent");
    }

    const status = await api("/api/agent/status");
    updateStatus(status);
  } catch (err) {
    appendMsg(`Erreur : ${err.message}`, "system");
  } finally {
    btn.disabled = false;
    input.focus();
  }
}

document.getElementById("send-btn").addEventListener("click", sendMessage);
document.getElementById("chat-input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); sendMessage(); }
});
document.getElementById("logout-btn").addEventListener("click", async () => {
  const csrfCookie = document.cookie.split("; ").find(item => ["__Host-bsadmin_csrf", "bsadmin_csrf"].includes(item.split("=")[0]));
  const csrfToken = csrfCookie ? decodeURIComponent(csrfCookie.split("=")[1]) : "";
  await api("/auth/logout", { method: "POST", headers: csrfToken ? { "X-CSRF-Token": csrfToken } : {} });
  window.location.assign(`${API_BASE}/auth/login`);
});

loadStatus();
