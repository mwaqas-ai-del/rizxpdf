const state = {
  latestKey: "",
  endpoint: `${window.location.origin}/v1/extract`,
  keys: [],
  usage: [],
  approvals: [],
  user: null,
  view: "overview",
  usageLoaded: false,
};

const $ = (id) => document.getElementById(id);

function headers(extra = {}) {
  return { "Content-Type": "application/json", ...extra };
}

function apiHeaders() {
  return headers({ "X-API-Key": $("activeApiKey").value.trim() });
}

function showToast(message, type = "success") {
  const toast = $("toast");
  toast.textContent = message;
  toast.className = `toast ${type}`;
  toast.classList.remove("hidden");
  window.clearTimeout(showToast.timer);
  showToast.timer = window.setTimeout(() => toast.classList.add("hidden"), type === "error" ? 5200 : 3000);
}

function setOutput(payload) {
  $("outputBox").textContent = JSON.stringify(payload, null, 2);
}

async function apiFetch(url, options = {}) {
  const response = await fetch(url, { credentials: "same-origin", ...options });
  const text = await response.text();
  let payload = {};
  try {
    payload = text ? JSON.parse(text) : {};
  } catch {
    payload = { raw: text };
  }
  if (!response.ok) {
    const detail = typeof payload.detail === "string" ? payload.detail : JSON.stringify(payload.detail || payload);
    throw new Error(detail || `HTTP ${response.status}`);
  }
  return payload;
}

function authHeaders() {
  return headers();
}

async function checkSession() {
  const session = await apiFetch("/auth/session");
  state.user = session.user || null;
  renderAuthState();
  return Boolean(state.user);
}

function renderAuthState() {
  const isAuthed = Boolean(state.user);
  document.body.classList.toggle("authenticated", isAuthed);
  document.body.classList.toggle("auth-required", !isAuthed);
  document.body.classList.remove("auth-loading");
  $("currentUser").textContent = isAuthed ? `${state.user.full_name} (${state.user.role})` : "Signed out";
  document.querySelectorAll(".admin-only").forEach((item) => {
    item.classList.toggle("hidden", state.user?.role !== "admin");
  });
}

function showAuthPanel(panelId) {
  document.querySelectorAll(".auth-panel").forEach((panel) => panel.classList.toggle("active", panel.id === panelId));
  document.querySelectorAll(".auth-tab").forEach((tab) => tab.classList.toggle("active", tab.dataset.authPanel === panelId));
}

async function login(event) {
  event.preventDefault();
  const button = $("loginButton");
  button.disabled = true;
  try {
    const payload = {
      email: $("loginEmail").value.trim(),
      password: $("loginPassword").value,
    };
    const result = await apiFetch("/auth/login", {
      method: "POST",
      headers: authHeaders(),
      body: JSON.stringify(payload),
    });
    state.user = result.user;
    renderAuthState();
    showToast("Logged in.");
    await refreshAll();
  } finally {
    button.disabled = false;
  }
}

async function register(event) {
  event.preventDefault();
  const button = $("registerButton");
  button.disabled = true;
  try {
    const result = await apiFetch("/auth/register", {
      method: "POST",
      headers: authHeaders(),
      body: JSON.stringify({
        full_name: $("registerName").value.trim(),
        email: $("registerEmail").value.trim(),
        company: $("registerCompany").value.trim(),
        purpose: $("registerPurpose").value.trim(),
        password: $("registerPassword").value,
      }),
    });
    event.target.reset();
    showAuthPanel("loginPanel");
    setOutput(result);
    showToast("Access request submitted. Wait for admin approval.");
  } finally {
    button.disabled = false;
  }
}

async function forgotPassword(event) {
  event.preventDefault();
  const button = $("forgotButton");
  button.disabled = true;
  try {
    const result = await apiFetch("/auth/forgot-password", {
      method: "POST",
      headers: authHeaders(),
      body: JSON.stringify({ email: $("forgotEmail").value.trim() }),
    });
    if (result.reset_token) {
      $("resetToken").value = result.reset_token;
    }
    setOutput(result);
    showToast("Reset token created.");
  } finally {
    button.disabled = false;
  }
}

async function resetPassword() {
  const token = $("resetToken").value.trim();
  const password = $("resetPassword").value;
  if (!token || !password) {
    showToast("Enter reset token and new password.", "error");
    return;
  }
  const result = await apiFetch("/auth/reset-password", {
    method: "POST",
    headers: authHeaders(),
    body: JSON.stringify({ token, password }),
  });
  $("resetToken").value = "";
  $("resetPassword").value = "";
  setOutput(result);
  showAuthPanel("loginPanel");
  showToast("Password reset complete.");
}

async function logout() {
  await apiFetch("/auth/logout", { method: "POST", headers: authHeaders() });
  state.user = null;
  state.keys = [];
  state.usage = [];
  state.approvals = [];
  renderAuthState();
  showAuthPanel("loginPanel");
  showToast("Logged out.");
}

async function checkHealth() {
  try {
    const health = await apiFetch("/health");
    $("healthDot").className = "dot ok";
    $("healthText").textContent = `${health.service} online`;
  } catch {
    $("healthDot").className = "dot bad";
    $("healthText").textContent = "API offline";
  }
}

async function loadConfig() {
  const config = await apiFetch("/console/config");
  const values = [
    config.storage_backend === "convex" ? "Convex" : "SQLite",
    `${config.rate_limit_per_minute}/min`,
    `${config.max_pdf_mb} MB`,
    `${config.request_timeout_seconds}s`,
    config.enable_ocr ? `${config.ocr_engine || "auto"} (${config.ocr_max_workers} workers)` : "Off",
  ];
  document.querySelectorAll(".config-grid strong").forEach((metric, index) => {
    metric.textContent = values[index] || "-";
  });
  $("configMetrics").querySelectorAll("strong").forEach((metric, index) => {
    metric.textContent = values[index] || "-";
  });
}

async function loadKeys() {
  const body = $("keysTable");
  const keys = await apiFetch("/console/api-keys");
  state.keys = keys;
  if (!keys.length) {
    body.innerHTML = `<tr><td colspan="9">No keys yet. Create the first one above.</td></tr>`;
    renderOverview();
    return;
  }
  body.innerHTML = keys
    .map(
      (key) => `
        <tr>
          <td class="key-name-cell">${escapeHtml(key.name)}</td>
          <td><code class="key-prefix">${escapeHtml(key.key_prefix)}...</code></td>
          <td><strong>${key.total_calls ?? 0}</strong></td>
          <td>${key.successful_calls ?? 0}</td>
          <td>${key.failed_calls ?? 0}</td>
          <td><span class="badge ${key.enabled ? "enabled" : "disabled"}">${key.enabled ? "Enabled" : "Disabled"}</span></td>
          <td>${formatDate(key.created_at)}</td>
          <td>${key.last_used_at ? formatDate(key.last_used_at) : "-"}</td>
          <td class="right">
            <button class="small secondary icon-label" data-toggle-key="${key.id}" data-enabled="${key.enabled}">
              <span class="material-symbols-outlined">${key.enabled ? "block" : "check_circle"}</span>
              ${key.enabled ? "Disable" : "Enable"}
            </button>
          </td>
        </tr>`
    )
    .join("");
  renderOverview();
}

async function loadUsage() {
  const body = $("usageTable");
  const payload = await apiFetch("/console/usage");
  const usage = payload.usage || [];
  state.usage = usage;
  state.usageLoaded = true;
  if (!usage.length) {
    body.innerHTML = `<tr><td colspan="7">No extraction usage yet.</td></tr>`;
    renderOverview();
    return;
  }
  body.innerHTML = usage
    .map(
      (event) => `
        <tr>
          <td>${formatDate(event.createdAt)}</td>
          <td><code class="key-prefix">${escapeHtml(event.keyPrefix || "-")}</code></td>
          <td><span class="badge ${event.ok ? "enabled" : "disabled"}">${event.ok ? "OK" : "Failed"}</span></td>
          <td>${event.pageCount ?? "-"}</td>
          <td>${event.imageCount ?? "-"}</td>
          <td>${event.characters ?? "-"}</td>
          <td class="truncate">${escapeHtml(event.sourceUrl || event.error || "-")}</td>
        </tr>`
    )
    .join("");
  renderOverview();
}

async function loadApprovals() {
  if (state.user?.role !== "admin") return;
  const payload = await apiFetch("/console/approvals");
  state.approvals = payload.users || [];
  const pending = payload.pending || [];
  const body = $("approvalsTable");
  if (!pending.length) {
    body.innerHTML = `<tr><td colspan="6">No pending registrations.</td></tr>`;
    return;
  }
  body.innerHTML = pending
    .map(
      (user) => `
        <tr>
          <td class="key-name-cell">${escapeHtml(user.full_name)}</td>
          <td>${escapeHtml(user.email)}</td>
          <td>${escapeHtml(user.company)}</td>
          <td><span class="badge disabled">${escapeHtml(user.status)}</span></td>
          <td class="truncate">${escapeHtml(user.purpose)}</td>
          <td class="right">
            <button class="small primary icon-label" data-approve-user="${user.id}"><span class="material-symbols-outlined">check_circle</span>Approve</button>
            <button class="small secondary icon-label" data-reject-user="${user.id}"><span class="material-symbols-outlined">block</span>Reject</button>
          </td>
        </tr>`
    )
    .join("");
}

async function refreshAll() {
  try {
    const tasks = [checkHealth(), loadConfig(), loadKeys()];
    if (state.view === "analytics") {
      tasks.push(loadUsage());
    }
    if (state.view === "approvals" && state.user?.role === "admin") {
      tasks.push(loadApprovals());
    }
    await Promise.all(tasks);
    updateCurl();
  } catch (error) {
    setOutput({ ok: false, error: error.message });
    showToast(error.message, "error");
  }
}

async function createKey() {
  const name = $("keyName").value.trim();
  if (!name) {
    showToast("Enter a name first.");
    $("keyName").focus();
    return;
  }
  const button = $("createKey");
  button.disabled = true;
  button.innerHTML = `<span class="material-symbols-outlined">hourglass_top</span>Generating`;
  try {
    const created = await apiFetch("/console/api-keys", {
      method: "POST",
      headers: headers(),
      body: JSON.stringify({ name }),
    });
    state.latestKey = created.api_key;
    $("newKeyValue").textContent = created.api_key;
    $("newKeyBox").classList.remove("hidden");
    $("keyName").value = "";
    setOutput({
      ok: true,
      message: "Secure API key generated. Only its SHA-256 hash is stored.",
      record: created.record,
    });
    await loadKeys();
    updateCurl();
    showToast("Secure API key generated. Copy it now.");
  } finally {
    button.disabled = false;
    button.innerHTML = `<span class="material-symbols-outlined">key</span>Generate Secure API Key`;
  }
}

async function toggleKey(id, enabled) {
  const action = enabled ? "disable" : "enable";
  const button = document.querySelector(`[data-toggle-key="${CSS.escape(id)}"]`);
  if (button) {
    button.disabled = true;
    button.innerHTML = `<span class="material-symbols-outlined">hourglass_top</span>Updating`;
  }
  try {
    const updated = await apiFetch(`/console/api-keys/${id}/${action}`, {
      method: "POST",
      headers: headers(),
    });
    setOutput(updated);
    await loadKeys();
    showToast(`Key ${action}d.`);
  } finally {
    if (button) {
      button.disabled = false;
    }
  }
}

function extractionPayload() {
  return {
    url: $("pdfUrl").value.trim(),
    include_images: $("includeImages").checked,
    include_ocr: $("includeOcr").checked,
    include_page_text: $("includePageText").checked,
    ocr_mode: $("ocrMode").value,
    ocr_engine: $("ocrEngine").value,
  };
}

function curlCommand() {
  const payload = JSON.stringify(extractionPayload());
  const apiKey = $("activeApiKey").value.trim() || "rxpdf_your_key_here";
  return [
    `curl -X POST "${state.endpoint}" \\`,
    `  -H "X-API-Key: ${apiKey}" \\`,
    `  -H "Content-Type: application/json" \\`,
    `  -d '${payload}'`,
  ].join("\n");
}

function updateCurl() {
  $("curlBox").textContent = curlCommand();
}

function showView(view) {
  const target = document.querySelector(`[data-view="${CSS.escape(view)}"]`) ? view : "overview";
  state.view = target;
  document.querySelectorAll("[data-view]").forEach((section) => {
    section.classList.toggle("active", section.dataset.view === target);
  });
  document.querySelectorAll("[data-view-link]").forEach((link) => {
    link.classList.toggle("active", link.dataset.viewLink === target);
  });
  if (window.location.hash !== `#${target}`) {
    window.history.replaceState(null, "", `#${target}`);
  }
  document.querySelector(".app-main")?.scrollTo(0, 0);
  window.scrollTo(0, 0);
  if (target === "analytics" && !state.usageLoaded) {
    loadUsage().catch((error) => {
      setOutput({ ok: false, error: error.message });
      showToast(error.message, "error");
    });
  }
  if (target === "approvals") {
    if (state.user?.role !== "admin") {
      showView("overview");
      showToast("Admin access required.", "error");
      return;
    }
    loadApprovals().catch((error) => {
      setOutput({ ok: false, error: error.message });
      showToast(error.message, "error");
    });
  }
}

async function runExtract() {
  const apiKey = $("activeApiKey").value.trim();
  if (!apiKey) {
    showToast("Create or paste an API key first.");
    $("activeApiKey").focus();
    return;
  }
  const payload = extractionPayload();
  if (!payload.url) {
    showToast("Enter a PDF URL.");
    $("pdfUrl").focus();
    return;
  }
  const button = $("runExtract");
  button.disabled = true;
  button.innerHTML = `<span class="material-symbols-outlined">hourglass_top</span>Starting`;
  try {
    const job = await apiFetch("/v1/extract-jobs", {
      method: "POST",
      headers: apiHeaders(),
      body: JSON.stringify(payload),
    });
    setOutput(job);
    showToast("Extraction job started. Scanned PDFs can take a few minutes.");
    const result = await pollExtractJob(job.job_id, apiKey, button);
    setOutput({
      ok: true,
      rate_limit_remaining: result.rate_limit_remaining,
      data: result.data,
    });
    await Promise.all([loadKeys(), loadUsage()]);
    showToast("Extraction complete.");
  } finally {
    button.disabled = false;
    button.innerHTML = `<span class="material-symbols-outlined">play_arrow</span>Run Extraction`;
  }
}

async function pollExtractJob(jobId, apiKey, button) {
  const startedAt = Date.now();
  while (true) {
    await sleep(2500);
    const job = await apiFetch(`/v1/extract-jobs/${encodeURIComponent(jobId)}`, {
      headers: headers({ "X-API-Key": apiKey }),
    });
    const elapsed = Math.round((Date.now() - startedAt) / 1000);
    button.innerHTML = `<span class="material-symbols-outlined">sync</span>${job.status} ${elapsed}s`;
    setOutput(job);
    if (job.status === "succeeded") {
      return job;
    }
    if (job.status === "failed") {
      throw new Error(job.error || "Extraction job failed");
    }
  }
}

function sleep(ms) {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

function copyText(text) {
  navigator.clipboard.writeText(text);
  showToast("Copied.");
}

function closeNewKeyModal() {
  $("newKeyValue").textContent = "";
  $("newKeyBox").classList.add("hidden");
  state.latestKey = "";
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function formatDate(value) {
  if (!value) return "-";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return escapeHtml(value);
  return date.toLocaleString();
}

function formatNumber(value) {
  return new Intl.NumberFormat().format(value || 0);
}

function renderOverview() {
  const totalCalls = state.keys.reduce((sum, key) => sum + (key.total_calls || 0), 0);
  const successfulCalls = state.keys.reduce((sum, key) => sum + (key.successful_calls || 0), 0);
  const failedCalls = state.keys.reduce((sum, key) => sum + (key.failed_calls || 0), 0);
  const activeKeys = state.keys.filter((key) => key.enabled).length;
  const trackedTotal = successfulCalls + failedCalls;
  const successRate = trackedTotal ? `${Math.round((successfulCalls / trackedTotal) * 1000) / 10}%` : "-";
  $("overviewTotalCalls").textContent = formatNumber(totalCalls);
  $("overviewSuccessRate").textContent = successRate;
  $("overviewActiveKeys").textContent = formatNumber(activeKeys);
  $("overviewKeyCount").textContent = `${formatNumber(state.keys.length)} keys total`;
}

function bindEvents() {
  document.querySelectorAll("[data-auth-panel]").forEach((tab) => {
    tab.addEventListener("click", () => showAuthPanel(tab.dataset.authPanel));
  });
  $("loginPanel").addEventListener("submit", (event) => login(event).catch((error) => {
    setOutput({ ok: false, error: error.message });
    showToast(error.message, "error");
  }));
  $("registerPanel").addEventListener("submit", (event) => register(event).catch((error) => {
    setOutput({ ok: false, error: error.message });
    showToast(error.message, "error");
  }));
  $("resetPanel").addEventListener("submit", (event) => forgotPassword(event).catch((error) => {
    setOutput({ ok: false, error: error.message });
    showToast(error.message, "error");
  }));
  $("resetButton").addEventListener("click", () => resetPassword().catch((error) => {
    setOutput({ ok: false, error: error.message });
    showToast(error.message, "error");
  }));
  $("logoutButton").addEventListener("click", () => logout().catch((error) => {
    setOutput({ ok: false, error: error.message });
    showToast(error.message, "error");
  }));
  $("refreshAll").addEventListener("click", refreshAll);
  $("refreshApprovals").addEventListener("click", () => loadApprovals().catch((error) => {
    setOutput({ ok: false, error: error.message });
    showToast(error.message, "error");
  }));
  $("copyEndpoint").addEventListener("click", () => copyText(state.endpoint));
  $("copyReferenceEndpoint").addEventListener("click", () => copyText(state.endpoint));
  document.querySelectorAll("[data-view-link]").forEach((link) => {
    link.addEventListener("click", (event) => {
      event.preventDefault();
      showView(link.dataset.viewLink);
    });
  });
  $("createKey").addEventListener("click", () => createKey().catch((error) => {
    setOutput({ ok: false, error: error.message });
    showToast(error.message, "error");
  }));
  $("copyNewKey").addEventListener("click", () => {
    copyText(state.latestKey);
    closeNewKeyModal();
  });
  $("useNewKey").addEventListener("click", () => {
    $("activeApiKey").value = state.latestKey;
    updateCurl();
    showView("playground");
    closeNewKeyModal();
    showToast("Key loaded into tester.");
  });
  $("closeNewKey").addEventListener("click", closeNewKeyModal);
  $("runExtract").addEventListener("click", () => runExtract().catch((error) => {
    setOutput({ ok: false, error: error.message });
    showToast(error.message, "error");
  }));
  $("copyCurl").addEventListener("click", () => copyText(curlCommand()));
  $("keysTable").addEventListener("click", (event) => {
    const button = event.target.closest("[data-toggle-key]");
    if (!button) return;
    toggleKey(button.dataset.toggleKey, button.dataset.enabled === "true").catch((error) => {
      setOutput({ ok: false, error: error.message });
      showToast(error.message, "error");
    });
  });
  $("approvalsTable").addEventListener("click", (event) => {
    const approve = event.target.closest("[data-approve-user]");
    const reject = event.target.closest("[data-reject-user]");
    const id = approve?.dataset.approveUser || reject?.dataset.rejectUser;
    const action = approve ? "approve" : reject ? "reject" : null;
    if (!id || !action) return;
    apiFetch(`/console/approvals/${encodeURIComponent(id)}/${action}`, {
      method: "POST",
      headers: headers(),
    })
      .then((updated) => {
        setOutput(updated);
        showToast(`User ${action}d.`);
        return loadApprovals();
      })
      .catch((error) => {
        setOutput({ ok: false, error: error.message });
        showToast(error.message, "error");
      });
  });
  ["pdfUrl", "activeApiKey", "includeImages", "includeOcr", "includePageText", "ocrMode", "ocrEngine"].forEach((id) => {
    $(id).addEventListener("input", updateCurl);
    $(id).addEventListener("change", updateCurl);
  });
}

bindEvents();
checkSession()
  .then((authenticated) => {
    if (!authenticated) return;
    showView((window.location.hash || "#overview").slice(1));
    window.setTimeout(() => window.scrollTo(0, 0), 0);
    return refreshAll();
  })
  .catch((error) => {
    document.body.classList.remove("auth-loading");
    document.body.classList.add("auth-required");
    setOutput({ ok: false, error: error.message });
  });
