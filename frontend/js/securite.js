/**
 * BâtiSwift Admin 2.0 — Gestion Sécurité & Passkeys (Phase 2)
 */

const API_BASE = (() => {
  const configured = window.BATISWIFT_BFF_URL;
  if (configured) return configured.replace(/\/$/, "");
  return window.location.hostname === "localhost" || window.location.hostname === "127.0.0.1"
    ? "http://127.0.0.1:8001"
    : window.location.origin;
})();

const $ = (id) => document.getElementById(id);

let currentReauthToken = null;
let currentDevices = [];
let targetDeviceIdToRename = null;
let pendingSensitiveAction = null;

function getCsrfToken() {
  const csrfCookie = document.cookie.split("; ").find((item) => {
    const name = item.split("=")[0];
    return name === "__Host-bsadmin_csrf" || name === "bsadmin_csrf";
  });
  return csrfCookie ? decodeURIComponent(csrfCookie.split("=")[1]) : "";
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>'"]/g, (char) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#039;", '"': "&quot;" }[char]));
}

function bufferToBase64URL(buffer) {
  const bytes = new Uint8Array(buffer);
  let binary = "";
  for (let i = 0; i < bytes.byteLength; i++) {
    binary += String.fromCharCode(bytes[i]);
  }
  return btoa(binary)
    .replace(/\+/g, "-")
    .replace(/\//g, "_")
    .replace(/=+$/, "");
}

function base64URLToBuffer(base64URL) {
  let base64 = base64URL.replace(/-/g, "+").replace(/_/g, "/");
  while (base64.length % 4) {
    base64 += "=";
  }
  const binary = atob(base64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes.buffer;
}

async function api(path, options = {}) {
  const headers = { ...(options.headers || {}) };
  const method = (options.method || "GET").toUpperCase();
  if (!["GET", "HEAD", "OPTIONS"].includes(method) && !headers["X-CSRF-Token"]) {
    const csrfResponse = await fetch(`${API_BASE}/auth/csrf`, { credentials: "include", cache: "no-store" });
    if (csrfResponse.status === 401) { window.location.assign(`${API_BASE}/auth/login?next=${encodeURIComponent("/securite.html")}`); return null; }
    if (!csrfResponse.ok) throw new Error(`Erreur CSRF ${csrfResponse.status}`);
    headers["X-CSRF-Token"] = (await csrfResponse.json()).token;
  }
  if (currentReauthToken && !headers["X-Reauth-Token"]) {
    headers["X-Reauth-Token"] = currentReauthToken;
  }

  const response = await fetch(`${API_BASE}${path}`, {
    credentials: "include",
    cache: "no-store",
    ...options,
    headers,
  });

  if (response.status === 401) {
    window.location.assign(`${API_BASE}/auth/login?next=${encodeURIComponent("/securite.html")}`);
    return null;
  }

  if (response.status === 403) {
    const errData = await response.json().catch(() => ({}));
    if (errData.detail && errData.detail.toLowerCase().includes("réauthentification requise")) {
      currentReauthToken = null;
      throw new Error("REAUTH_REQUIRED");
    }
    throw new Error(errData.detail || "Action interdite.");
  }

  if (!response.ok) {
    const errData = await response.json().catch(() => ({}));
    throw new Error(errData.detail || `Erreur API ${response.status}`);
  }

  return response.status === 204 ? null : response.json();
}

async function triggerReauthFlow(actionCallback) {
  pendingSensitiveAction = actionCallback;
  $("reauth-status").textContent = "Préparation de la vérification de sécurité…";
  $("modal-reauth").classList.add("open");

  try {
    const options = await api("/auth/webauthn/reauth-options", { method: "POST" });
    if (!options) return;

    options.challenge = base64URLToBuffer(options.challenge);
    if (options.allowCredentials) {
      options.allowCredentials = options.allowCredentials.map((c) => ({
        ...c,
        id: base64URLToBuffer(c.id),
      }));
    }

    $("reauth-status").textContent = "Touchez votre clé de sécurité ou validez la biométrie…";
    const assertion = await navigator.credentials.get({ publicKey: options });
    if (!assertion) throw new Error("Validation annulée ou expirée.");

    const credentialData = {
      id: assertion.id,
      rawId: bufferToBase64URL(assertion.rawId),
      type: assertion.type,
      response: {
        authenticatorData: bufferToBase64URL(assertion.response.authenticatorData),
        clientDataJSON: bufferToBase64URL(assertion.response.clientDataJSON),
        signature: bufferToBase64URL(assertion.response.signature),
        userHandle: assertion.response.userHandle ? bufferToBase64URL(assertion.response.userHandle) : null,
      },
    };

    $("reauth-status").textContent = "Validation du ticket de sécurité…";
    const result = await api("/auth/webauthn/reauth-verify", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ credential: credentialData }),
    });

    if (result && result.reauth_token) {
      currentReauthToken = result.reauth_token;
      $("modal-reauth").classList.remove("open");
      if (pendingSensitiveAction) {
        const action = pendingSensitiveAction;
        pendingSensitiveAction = null;
        await action();
      }
    }
  } catch (err) {
    if (err.name === "NotAllowedError") {
      $("reauth-status").textContent = "Opération annulée par l'utilisateur.";
    } else {
      $("reauth-status").textContent = `Échec de validation : ${err.message}`;
    }
  }
}

async function loadDevices() {
  const container = $("devices-container");
  try {
    const data = await api("/auth/webauthn/devices");
    if (!data) return;
    currentDevices = data.devices || [];

    if (currentDevices.length === 0) {
      container.innerHTML = `<div style="padding: 24px; text-align: center; color: var(--muted); font-size: 12px;">Aucune passkey enregistrée.</div>`;
      return;
    }

    container.innerHTML = currentDevices.map((device, index) => {
      const createdStr = device.created_at ? new Date(device.created_at).toLocaleDateString("fr-FR", { day: "2-digit", month: "short", year: "numeric" }) : "—";
      const lastUsedStr = device.last_used_at ? new Date(device.last_used_at).toLocaleDateString("fr-FR", { day: "2-digit", month: "short", year: "numeric", hour: "2-digit", minute: "2-digit" }) : "Jamais utilisé";
      const isSynced = device.backed_up ? `<span class="tag-badge tag-sync" title="Synchronisée avec le compte cloud de l'OS (Apple Keychain, Google Password Manager, etc.)">Cloud Sync</span>` : "";

      return `
        <div class="device-card">
          <div class="device-info">
            <div class="device-icon">🔑</div>
            <div>
              <div class="device-name">
                ${escapeHtml(device.device_label || "Passkey sans nom")}
                ${index === 0 ? `<span class="tag-badge tag-primary">Principal</span>` : ""}
                ${isSynced}
              </div>
              <div class="device-meta">
                Ajouté le ${createdStr} · Dernière utilisation : ${lastUsedStr}
              </div>
            </div>
          </div>
          <div class="device-actions">
            <button class="btn-sm" type="button" data-rename-device="${escapeHtml(device.id)}" data-device-label="${escapeHtml(device.device_label)}">Renommer</button>
            <button class="btn-sm btn-danger" type="button" data-revoke-device="${escapeHtml(device.id)}" data-device-label="${escapeHtml(device.device_label)}">Révoquer</button>
          </div>
        </div>
      `;
    }).join("");

    container.querySelectorAll("[data-rename-device]").forEach((button) => {
      button.addEventListener("click", () => {
        openRenameModal(button.dataset.renameDevice, button.dataset.deviceLabel);
      });
    });
    container.querySelectorAll("[data-revoke-device]").forEach((button) => {
      button.addEventListener("click", () => {
        confirmRevokeDevice(button.dataset.revokeDevice, button.dataset.deviceLabel);
      });
    });
  } catch (err) {
    container.innerHTML = `<div style="padding: 16px; color: #dc2626; font-size: 12px;">Erreur lors du chargement des appareils : ${escapeHtml(err.message)}</div>`;
  }
}

async function loadRecoveryStatus() {
  try {
    const data = await api("/auth/recovery/status");
    if (!data) return;
    const count = data.active_codes_count ?? 0;
    $("active-codes-count").textContent = `${count} / 10`;

    const alertBox = $("codes-alert");
    if (count === 0) {
      alertBox.className = "alert-box alert-warning";
      alertBox.innerHTML = `<strong>Aucun code de secours actif</strong>. Vous risquez d'être bloqué hors du système en cas de perte de votre passkey. Générez immédiatement un jeu de codes.`;
    } else if (count <= 3) {
      alertBox.className = "alert-box alert-warning";
      alertBox.innerHTML = `<strong>Attention :</strong> Il ne vous reste que <strong>${count} code(s) de secours</strong>. Pensez à régénérer une nouvelle liste de 10 codes.`;
    } else {
      alertBox.className = "alert-box alert-success";
      alertBox.innerHTML = `<strong>${count} codes disponibles</strong>. Vos codes de secours sont configurés et utilisables en cas d'urgence.`;
    }
  } catch (err) {
    $("active-codes-count").textContent = "—";
    $("codes-alert").className = "alert-box alert-warning";
    $("codes-alert").textContent = `Impossible de récupérer l'état des codes : ${err.message}`;
  }
}

window.openRenameModal = function(id, label) {
  targetDeviceIdToRename = id;
  $("rename-input").value = label || "";
  $("modal-rename").classList.add("open");
  $("rename-input").focus();
};

window.confirmRevokeDevice = async function(id, label) {
  if (!confirm(`Êtes-vous sûr de vouloir révoquer l'appareil "${label}" ?\nCette passkey sera immédiatement inutilisable.`)) {
    return;
  }

  const doRevoke = async () => {
    try {
      await api(`/auth/webauthn/devices/${encodeURIComponent(id)}`, { method: "DELETE" });
      await loadDevices();
      await loadRecoveryStatus();
      alert("Appareil révoqué avec succès.");
    } catch (err) {
      if (err.message === "REAUTH_REQUIRED") {
        await triggerReauthFlow(doRevoke);
      } else {
        alert(`Erreur : ${err.message}`);
      }
    }
  };

  await doRevoke();
};

async function handleAddDevice() {
  const btn = $("add-device-btn");
  btn.disabled = true;
  btn.textContent = "Préparation…";

  try {
    const options = await api("/auth/webauthn/register-options", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({}),
    });
    if (!options) return;

    options.challenge = base64URLToBuffer(options.challenge);
    options.user.id = base64URLToBuffer(options.user.id);
    if (options.excludeCredentials) {
      options.excludeCredentials = options.excludeCredentials.map((c) => ({
        ...c,
        id: base64URLToBuffer(c.id),
      }));
    }

    btn.textContent = "Touchez votre clé / capteur…";
    const credential = await navigator.credentials.create({ publicKey: options });
    if (!credential) throw new Error("Enregistrement annulé.");

    const defaultLabel = prompt("Nommez cet appareil (ex: 'iPhone 15', 'Clé YubiKey') :", "Nouvelle passkey");
    const deviceLabel = (defaultLabel && defaultLabel.trim()) ? defaultLabel.trim() : "Nouvel appareil";

    const credentialData = {
      id: credential.id,
      rawId: bufferToBase64URL(credential.rawId),
      type: credential.type,
      response: {
        attestationObject: bufferToBase64URL(credential.response.attestationObject),
        clientDataJSON: bufferToBase64URL(credential.response.clientDataJSON),
      },
    };

    btn.textContent = "Enregistrement en cours…";
    await api("/auth/webauthn/register-verify", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        device_label: deviceLabel,
        credential: credentialData,
      }),
    });

    await loadDevices();
    alert(`Passkey "${deviceLabel}" enregistrée avec succès !`);
  } catch (err) {
    if (err.name === "NotAllowedError") {
      alert("Enregistrement annulé ou non autorisé.");
    } else {
      alert(`Erreur lors de l'enregistrement : ${err.message}`);
    }
  } finally {
    btn.disabled = false;
    btn.textContent = "+ Ajouter une passkey";
  }
}

let activeGeneratedCodes = [];

function showGeneratedCodesModal(codes) {
  activeGeneratedCodes = codes;
  const grid = $("generated-codes-list");
  grid.innerHTML = codes.map((c) => `<div class="code-item">${escapeHtml(c)}</div>`).join("");
  $("modal-codes").classList.add("open");
}

async function handleGenerateCodes() {
  const doGenerate = async () => {
    try {
      const res = await api("/auth/recovery/generate", { method: "POST" });
      if (res && res.codes) {
        showGeneratedCodesModal(res.codes);
        await loadRecoveryStatus();
      }
    } catch (err) {
      if (err.message === "REAUTH_REQUIRED") {
        await triggerReauthFlow(doGenerate);
      } else {
        alert(`Erreur lors de la génération : ${err.message}`);
      }
    }
  };

  if (confirm("Générer de nouveaux codes invalidera définitivement tous vos anciens codes de secours.\nVoulez-vous continuer ?")) {
    await doGenerate();
  }
}

async function loadMe() {
  try {
    const me = await api("/api/me");
    if (me && me.email) {
      $("session-email").textContent = me.email;
    }
  } catch (_) {
    $("session-email").textContent = "Connecté";
  }
}

async function refreshAll() {
  $("updated-at").textContent = new Date().toLocaleTimeString("fr-FR");
  await Promise.all([loadMe(), loadDevices(), loadRecoveryStatus()]);
}

// Event Listeners
$("refresh-btn").addEventListener("click", refreshAll);
$("add-device-btn").addEventListener("click", handleAddDevice);
$("generate-codes-btn").addEventListener("click", handleGenerateCodes);

$("cancel-rename-btn").addEventListener("click", () => {
  $("modal-rename").classList.remove("open");
  targetDeviceIdToRename = null;
});

$("confirm-rename-btn").addEventListener("click", async () => {
  if (!targetDeviceIdToRename) return;
  const newName = $("rename-input").value.trim();
  if (!newName) {
    alert("Veuillez saisir un nom d'appareil.");
    return;
  }

  try {
    await api(`/auth/webauthn/devices/${encodeURIComponent(targetDeviceIdToRename)}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ device_label: newName }),
    });
    $("modal-rename").classList.remove("open");
    targetDeviceIdToRename = null;
    await loadDevices();
  } catch (err) {
    alert(`Erreur lors du renommage : ${err.message}`);
  }
});

$("cancel-reauth-btn").addEventListener("click", () => {
  $("modal-reauth").classList.remove("open");
  pendingSensitiveAction = null;
});

$("retry-reauth-btn").addEventListener("click", () => {
  if (pendingSensitiveAction) {
    triggerReauthFlow(pendingSensitiveAction);
  }
});

$("close-codes-modal-btn").addEventListener("click", () => {
  $("modal-codes").classList.remove("open");
  activeGeneratedCodes = [];
});

$("copy-codes-btn").addEventListener("click", () => {
  if (activeGeneratedCodes.length === 0) return;
  const text = activeGeneratedCodes.join("\n");
  navigator.clipboard.writeText(text).then(() => {
    alert("Les 10 codes ont été copiés dans le presse-papier !");
  });
});

$("download-codes-btn").addEventListener("click", () => {
  if (activeGeneratedCodes.length === 0) return;
  const content = [
    "============================================================",
    "BÂTISWIFT ADMIN 2.0 — CODES DE RÉCUPÉRATION D'URGENCE",
    "Généré le : " + new Date().toLocaleString("fr-FR"),
    "============================================================",
    "",
    "ATTENTION : Chaque code est à usage unique.",
    "Conservez ce fichier en lieu sûr (coffre-fort numérique chiffré).",
    "",
    ...activeGeneratedCodes.map((code, idx) => `[${String(idx + 1).padStart(2, "0")}] ${code}`),
    "",
    "============================================================",
  ].join("\r\n");

  const blob = new Blob([content], { type: "text/plain;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `batiswift-codes-recuperation-${Date.now()}.txt`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
});

$("print-codes-btn").addEventListener("click", () => {
  window.print();
});

$("logout-btn").addEventListener("click", async () => {
  const csrf = getCsrfToken();
  await api("/auth/logout", {
    method: "POST",
    headers: csrf ? { "X-CSRF-Token": csrf } : {},
  });
  window.location.assign(`${API_BASE}/auth/login?next=${encodeURIComponent("/")}`);
});

// Initialisation au chargement
refreshAll();
