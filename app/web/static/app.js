(() => {
  "use strict";

  const metaEl = document.getElementById("ui-meta-data");
  const UI_META = metaEl ? JSON.parse(metaEl.textContent || "{}") : {};
  const API_PREFIX = UI_META.api_prefix || "/api/v1";

  const STORAGE_SESSION_KEY = "ai_service_admin_key";
  const STORAGE_LOCAL_KEY = "ai_service_admin_key_remember";

  const VIEW_TITLES = {
    dashboard: "Tổng quan",
    providers: "Nhà cung cấp AI",
    configs: "Cấu hình dịch vụ",
    webhooks: "Webhooks",
    jobs: "Jobs & Chạy thử",
  };

  const state = {
    view: "dashboard",
    apiKey: loadStoredKey(),
    providers: [],
    configs: [],
    webhooks: [],
    jobs: { items: [], total: 0, limit: 20, offset: 0 },
    autoRefreshTimer: null,
  };

  function loadStoredKey() {
    return (
      window.sessionStorage.getItem(STORAGE_SESSION_KEY) ||
      window.localStorage.getItem(STORAGE_LOCAL_KEY) ||
      ""
    );
  }

  function saveStoredKey(key, remember) {
    state.apiKey = (key || "").trim();
    if (!state.apiKey) {
      window.sessionStorage.removeItem(STORAGE_SESSION_KEY);
      window.localStorage.removeItem(STORAGE_LOCAL_KEY);
      return;
    }
    window.sessionStorage.setItem(STORAGE_SESSION_KEY, state.apiKey);
    if (remember) {
      window.localStorage.setItem(STORAGE_LOCAL_KEY, state.apiKey);
    } else {
      window.localStorage.removeItem(STORAGE_LOCAL_KEY);
    }
  }

  function escapeHtml(val) {
    return String(val ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#39;");
  }

  function formatDate(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    if (Number.isNaN(d.getTime())) return String(iso);
    return new Intl.DateTimeFormat("vi-VN", {
      year: "numeric",
      month: "2-digit",
      day: "2-digit",
      hour: "2-digit",
      minute: "2-digit",
      second: "2-digit",
    }).format(d);
  }

  function formatCost(val) {
    const num = Number(val || 0);
    if (!Number.isFinite(num)) return "$0.0000";
    return `$${num.toFixed(num > 0 && num < 0.001 ? 6 : 4)}`;
  }

  function statusBadge(value) {
    const v = String(value || "").toLowerCase();
    const map = {
      succeeded: "badge-success",
      delivered: "badge-success",
      ok: "badge-success",
      running: "badge-info",
      queued: "badge-warn",
      pending: "badge-warn",
      retrying: "badge-warn",
      failed: "badge-danger",
    };
    if (!v) return '<span class="badge badge-muted">—</span>';
    return `<span class="badge ${map[v] || "badge-muted"}">${escapeHtml(v)}</span>`;
  }

  function boolBadge(val, trueText = "Đang bật", falseText = "Đang tắt") {
    return val
      ? `<span class="badge badge-success">${escapeHtml(trueText)}</span>`
      : `<span class="badge badge-muted">${escapeHtml(falseText)}</span>`;
  }

  const ICONS = {
    eye: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M2 12s3-7 10-7 10 7 10 7-3 7-10 7-10-7-10-7Z"/><circle cx="12" cy="12" r="3"/></svg>',
    eyeOff: '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9.88 9.88a3 3 0 1 0 4.24 4.24"/><path d="M10.73 5.08A10.43 10.43 0 0 1 12 5c7 0 10 7 10 7a13.16 13.16 0 0 1-1.67 2.68"/><path d="M6.61 6.61A13.526 13.526 0 0 0 2 12s3 7 10 7a9.74 9.74 0 0 0 5.39-1.61"/><line x1="2" x2="22" y1="2" y2="22"/></svg>',
    copy: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect width="14" height="14" x="8" y="8" rx="2" ry="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/></svg>',
    check: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="20 6 9 17 4 12"/></svg>',
    inbox: '<svg width="36" height="36" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="22 12 16 12 14 15 10 15 8 12 2 12"/><path d="M5.45 5.11 2 12v6a2 2 0 0 0 2 2h16a2 2 0 0 0 2-2v-6l-3.45-6.89A2 2 0 0 0 16.76 4H7.24a2 2 0 0 0-1.79 1.11z"/></svg>',
    edit: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M17 3a2.85 2.83 0 1 1 4 4L7.5 20.5 2 22l1.5-5.5Z"/></svg>',
    trash: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M3 6h18"/><path d="M19 6v14c0 1-1 2-2 2H7c-1 0-2-1-2-2V6"/><path d="M8 6V4c0-1 1-2 2-2h4c1 0 2 1 2 2v2"/></svg>',
    star: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polygon points="12 2 15.09 8.26 22 9.27 17 14.14 18.18 21.02 12 17.77 5.82 21.02 7 14.14 2 9.27 8.91 8.26 12 2"/></svg>',
    fileText: '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V7Z"/><path d="M14 2v4a2 2 0 0 0 2 2h4"/><path d="M10 9H8"/><path d="M16 13H8"/><path d="M16 17H8"/></svg>',
  };

  function renderEmptyRow(colspan, message) {
    return `<tr><td colspan="${colspan}" class="empty-row"><div class="empty-state">${ICONS.inbox}<span>${escapeHtml(message)}</span></div></td></tr>`;
  }

  async function copyToClipboard(text) {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
      return;
    }
    const ta = document.createElement("textarea");
    ta.value = text;
    ta.setAttribute("readonly", "");
    ta.style.position = "fixed";
    ta.style.opacity = "0";
    document.body.appendChild(ta);
    ta.select();
    document.execCommand("copy");
    ta.remove();
  }

  function showToast(message, kind = "info") {
    const stack = document.getElementById("toast-stack");
    const el = document.createElement("div");
    el.className = `toast ${kind === "success" ? "toast-success" : kind === "error" ? "toast-error" : ""}`;
    el.textContent = message;
    stack.appendChild(el);
    window.setTimeout(() => el.remove(), 3400);
  }

  /* ---------- Dynamic Year from System Clock ---------- */
  function syncDynamicYear() {
    const update = () => {
      const year = String(new Date().getFullYear());
      document.querySelectorAll(".js-current-year").forEach((el) => {
        el.textContent = year;
      });
    };
    update();
    window.setInterval(update, 60_000);
  }

  /* ---------- Login Screen <-> App Shell ---------- */
  function showLoginScreen(errorMessage = "") {
    if (state.autoRefreshTimer) {
      window.clearInterval(state.autoRefreshTimer);
      state.autoRefreshTimer = null;
    }
    const chk = document.getElementById("chk-auto-refresh");
    if (chk) chk.checked = false;

    closeModal();
    document.getElementById("app-shell")?.classList.add("hidden");
    document.getElementById("login-screen")?.classList.remove("hidden");

    const errBox = document.getElementById("login-error");
    if (errBox) {
      if (errorMessage) {
        errBox.textContent = errorMessage;
        errBox.classList.remove("hidden");
      } else {
        errBox.textContent = "";
        errBox.classList.add("hidden");
      }
    }

    const input = document.getElementById("login-api-key");
    if (input) {
      input.value = state.apiKey;
      input.focus();
    }
  }

  function showAppShell() {
    document.getElementById("login-screen")?.classList.add("hidden");
    document.getElementById("app-shell")?.classList.remove("hidden");
  }

  function logout(message = "") {
    saveStoredKey("", false);
    state.providers = [];
    state.configs = [];
    state.webhooks = [];
    state.jobs = { items: [], total: 0, limit: 20, offset: 0 };
    showLoginScreen(message);
  }

  /* ---------- API Client ---------- */
  async function apiFetch(path, options = {}) {
    const headers = { ...(options.headers || {}) };
    if (state.apiKey) {
      headers["X-API-Key"] = state.apiKey;
    }
    if (options.body && typeof options.body === "object" && !(options.body instanceof FormData)) {
      headers["Content-Type"] = "application/json";
    }

    const resp = await fetch(`${API_PREFIX}${path}`, {
      ...options,
      headers,
      body:
        options.body && typeof options.body === "object" && !(options.body instanceof FormData)
          ? JSON.stringify(options.body)
          : options.body,
    });

    if (resp.status === 401) {
      const err = new Error("API Key không hợp lệ hoặc đã hết hiệu lực");
      err.status = 401;
      throw err;
    }

    if (resp.status === 204) {
      return null;
    }

    const text = await resp.text();
    let data = null;
    if (text) {
      try {
        data = JSON.parse(text);
      } catch {
        data = { detail: text };
      }
    }

    if (!resp.ok) {
      const detail =
        (data && (typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail))) ||
        `HTTP ${resp.status}`;
      const err = new Error(detail);
      err.status = resp.status;
      throw err;
    }
    return data;
  }

  /* ---------- Dynamic Option Builders (No Hard Code) ---------- */
  function knownServiceCodes() {
    const set = new Set(UI_META.registered_services || []);
    state.configs.forEach((c) => c.service_code && set.add(c.service_code));
    state.webhooks.forEach((w) => w.service_code && set.add(w.service_code));
    state.jobs.items.forEach((j) => j.service_code && set.add(j.service_code));
    return Array.from(set).sort();
  }

  function knownPipelineTypes() {
    const set = new Set(UI_META.pipeline_types || []);
    state.configs.forEach((c) => c.pipeline_type && set.add(c.pipeline_type));
    return Array.from(set).sort();
  }

  function knownProviderTypes() {
    const set = new Set(UI_META.provider_types || []);
    state.providers.forEach((p) => p.provider_type && set.add(p.provider_type));
    return Array.from(set).sort();
  }

  function populateSelect(selectEl, items, { emptyLabel = null, preserveValue = true } = {}) {
    if (!selectEl) return;
    const prev = preserveValue ? selectEl.value : "";
    const opts = [];
    if (emptyLabel !== null) {
      opts.push(`<option value="">${escapeHtml(emptyLabel)}</option>`);
    }
    for (const item of items) {
      const value = typeof item === "object" ? item.value : item;
      const label = typeof item === "object" ? item.label : item;
      opts.push(`<option value="${escapeHtml(value)}">${escapeHtml(label)}</option>`);
    }
    selectEl.innerHTML = opts.join("");
    if (prev && Array.from(selectEl.options).some((o) => o.value === prev)) {
      selectEl.value = prev;
    }
  }

  function syncDynamicFilters() {
    const services = knownServiceCodes();
    const providerTypes = knownProviderTypes();
    const jobStatuses = UI_META.job_statuses || [];

    populateSelect(document.getElementById("filter-provider-type"), providerTypes, {
      emptyLabel: "Tất cả loại provider",
    });
    populateSelect(document.getElementById("filter-config-service"), services, {
      emptyLabel: "Tất cả dịch vụ",
    });
    populateSelect(document.getElementById("filter-webhook-service"), services, {
      emptyLabel: "Tất cả dịch vụ",
    });
    populateSelect(document.getElementById("filter-job-service"), services, {
      emptyLabel: "Tất cả dịch vụ",
    });
    populateSelect(document.getElementById("filter-job-status"), jobStatuses, {
      emptyLabel: "Tất cả trạng thái",
    });

    populateSelect(document.getElementById("run-service-code"), services, {
      emptyLabel: services.length ? null : "(Chưa có dịch vụ)",
    });
    syncRunConfigs();
  }

  function syncRunConfigs() {
    const svc = document.getElementById("run-service-code")?.value || "";
    const matching = state.configs.filter((c) => c.service_code === svc && c.is_active);
    populateSelect(
      document.getElementById("run-config-code"),
      matching.map((c) => ({
        value: c.code,
        label: `${c.code}${c.is_default ? " (mặc định)" : ""} · ${c.pipeline_type} · ${c.model}`,
      })),
      { emptyLabel: "Mặc định" }
    );
  }

  /* ---------- Modal Helper ---------- */
  function openModal({ title, bodyHtml, footerHtml = "", wide = false, onMount = null }) {
    const overlay = document.getElementById("modal-overlay");
    const card = document.getElementById("modal-card");
    const titleEl = document.getElementById("modal-title");
    const bodyEl = document.getElementById("modal-body");
    const footerEl = document.getElementById("modal-footer");

    card.classList.toggle("modal-wide", wide);
    titleEl.textContent = title;
    bodyEl.innerHTML = bodyHtml;
    footerEl.innerHTML = footerHtml;
    overlay.classList.remove("hidden");

    if (typeof onMount === "function") {
      onMount(bodyEl, footerEl);
    }
  }

  function closeModal() {
    document.getElementById("modal-overlay")?.classList.add("hidden");
  }

  /* ---------- Load Data ---------- */
  async function loadAllData() {
    const [providers, configs, webhooks] = await Promise.all([
      apiFetch("/providers"),
      apiFetch("/service-configs"),
      apiFetch("/webhooks"),
    ]);
    state.providers = providers || [];
    state.configs = configs || [];
    state.webhooks = webhooks || [];
    await loadJobs();
    syncDynamicFilters();
    renderAll();
  }

  async function loadJobs() {
    const params = new URLSearchParams();
    params.set("limit", String(state.jobs.limit));
    params.set("offset", String(state.jobs.offset));

    const svc = document.getElementById("filter-job-service")?.value || "";
    const st = document.getElementById("filter-job-status")?.value || "";
    const ext = (document.getElementById("filter-job-external")?.value || "").trim();
    if (svc) params.set("service_code", svc);
    if (st) params.set("status", st);
    if (ext) params.set("external_id", ext);

    const data = await apiFetch(`/jobs?${params.toString()}`);
    state.jobs = data || { items: [], total: 0, limit: 20, offset: 0 };
    renderDashboard();
    renderJobs();
    updateNavCounts();
  }

  function handleRequestError(err) {
    if (err && err.status === 401) {
      logout(err.message);
      return;
    }
    showToast(err?.message || "Đã xảy ra lỗi", "error");
  }

  function updateNavCounts() {
    document.getElementById("nav-count-providers").textContent = String(state.providers.length);
    document.getElementById("nav-count-configs").textContent = String(state.configs.length);
    document.getElementById("nav-count-webhooks").textContent = String(state.webhooks.length);
    document.getElementById("nav-count-jobs").textContent = String(state.jobs.total || 0);
  }

  function renderAll() {
    updateNavCounts();
    renderDashboard();
    renderProviders();
    renderConfigs();
    renderWebhooks();
    renderJobs();
  }

  /* ---------- Render Dashboard ---------- */
  function renderDashboard() {
    const activeProviders = state.providers.filter((p) => p.is_active).length;
    const keyedProviders = state.providers.filter((p) => p.has_api_key).length;
    const activeConfigs = state.configs.filter((c) => c.is_active).length;
    const activeWebhooks = state.webhooks.filter((w) => w.is_active).length;

    const jobItems = state.jobs.items || [];
    const totalCost = jobItems.reduce((acc, j) => acc + Number(j.cost_usd || 0), 0);
    const succeededCount = jobItems.filter((j) => j.status === "succeeded").length;
    const failedCount = jobItems.filter((j) => j.status === "failed").length;

    const statsEl = document.getElementById("dashboard-stats");
    statsEl.innerHTML = `
      <div class="stat-card">
        <div class="stat-label">Nhà cung cấp AI</div>
        <div class="stat-value">${activeProviders} / ${state.providers.length}</div>
        <div class="stat-sub">${keyedProviders} đã cấu hình key</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">Cấu hình dịch vụ</div>
        <div class="stat-value">${activeConfigs} / ${state.configs.length}</div>
        <div class="stat-sub">${knownServiceCodes().length} dịch vụ</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">Webhooks hoạt động</div>
        <div class="stat-value">${activeWebhooks} / ${state.webhooks.length}</div>
        <div class="stat-sub">HMAC-SHA256</div>
      </div>
      <div class="stat-card">
        <div class="stat-label">Tổng Jobs</div>
        <div class="stat-value">${state.jobs.total || 0}</div>
        <div class="stat-sub">${succeededCount} thành công · ${failedCount} lỗi · ${formatCost(totalCost)}</div>
      </div>
    `;

    const recentBody = document.getElementById("dashboard-recent-jobs");
    const recent = jobItems.slice(0, 8);
    if (!recent.length) {
      recentBody.innerHTML = renderEmptyRow(5, "Chưa có job nào.");
      return;
    }
    recentBody.innerHTML = recent
      .map(
        (job) => `
      <tr>
        <td>
          <strong>${escapeHtml(job.service_code)}</strong>
          <span class="cell-sub">${escapeHtml(job.model || job.pipeline_type)}</span>
        </td>
        <td>${statusBadge(job.status)}</td>
        <td>${formatCost(job.cost_usd)}</td>
        <td>${escapeHtml(formatDate(job.created_at))}</td>
        <td class="col-actions">
          <button type="button" class="btn-icon-action" data-job-detail="${escapeHtml(job.id)}" title="Chi tiết" aria-label="Chi tiết">${ICONS.fileText}</button>
        </td>
      </tr>`
      )
      .join("");
  }

  /* ---------- Render & CRUD Providers ---------- */
  function renderProviders() {
    const typeFilter = document.getElementById("filter-provider-type")?.value || "";
    const activeFilter = document.getElementById("filter-provider-active")?.value || "";
    const list = state.providers.filter((p) => {
      if (typeFilter && p.provider_type !== typeFilter) return false;
      if (activeFilter !== "" && String(p.is_active) !== activeFilter) return false;
      return true;
    });

    const tbody = document.getElementById("providers-tbody");
    if (!list.length) {
      tbody.innerHTML = renderEmptyRow(7, "Không có provider nào.");
      return;
    }

    tbody.innerHTML = list
      .map(
        (p) => `
      <tr>
        <td><code>${escapeHtml(p.code)}</code></td>
        <td><strong>${escapeHtml(p.name)}</strong></td>
        <td><span class="badge badge-info">${escapeHtml(p.provider_type)}</span></td>
        <td>${p.base_url ? `<code>${escapeHtml(p.base_url)}</code>` : '<span class="cell-sub">Mặc định</span>'}</td>
        <td>
          ${
            p.has_api_key
              ? `<div class="mono-copy-cell"><code>${escapeHtml(p.key_hint)}</code><button type="button" class="btn-icon-copy" data-copy-text="${escapeHtml(p.key_hint)}" aria-label="Sao chép key hint" title="Sao chép">${ICONS.copy}</button></div>`
              : '<span class="badge badge-warn">Chưa có key</span>'
          }
        </td>
        <td>${boolBadge(p.is_active)}</td>
        <td class="col-actions">
          <div class="cell-actions">
            <button type="button" class="btn-icon-action" data-edit-provider="${escapeHtml(p.id)}" title="Sửa" aria-label="Sửa">${ICONS.edit}</button>
            <button type="button" class="btn-icon-action btn-icon-action-danger" data-delete-provider="${escapeHtml(p.id)}" title="Xóa" aria-label="Xóa">${ICONS.trash}</button>
          </div>
        </td>
      </tr>`
      )
      .join("");
  }

  const PROVIDER_TYPE_LABELS = {
    gemini: "Google Gemini (gemini)",
    openai_compatible: "OpenAI-compatible / OpenRouter / vLLM",
    llamacloud: "LlamaCloud (llamacloud)",
  };

  const PROVIDER_BASE_URL_HINTS = {
    gemini: "Để trống dùng mặc định (generativelanguage.googleapis.com/v1beta)",
    openai_compatible: "Mặc định: api.openai.com/v1 (OpenRouter: https://openrouter.ai/api/v1)",
    llamacloud: "Để trống cho US, hoặc https://api.cloud.eu.llamaindex.ai cho EU",
  };

  const PIPELINE_LABELS = {
    llm: "Vision LLM trực tiếp (llm)",
    llama_parse: "LlamaParse + LLM (llama_parse)",
    llama_extract: "LlamaExtract (llama_extract)",
  };

  const THINKING_LABELS = {
    0: "Tắt (0)",
    minimal: "Tối thiểu (minimal)",
    low: "Thấp (low)",
    medium: "Trung bình (medium)",
    high: "Cao (high)",
  };

  const LLAMA_TIER_LABELS = {
    fast: "Nhanh (fast)",
    cost_effective: "Tiết kiệm (cost_effective)",
    agentic: "Agentic (agentic)",
    turbo: "Turbo (turbo)",
    agentic_plus: "Agentic Plus (agentic_plus)",
  };

  const LLAMA_TARGET_LABELS = {
    per_doc: "Toàn bộ tài liệu (per_doc)",
    per_page: "Từng trang (per_page)",
  };

  function serviceOptionLabel(code) {
    const meta = (UI_META.service_catalog_meta || {})[code];
    return meta?.display_name ? `${code} — ${meta.display_name}` : code;
  }

  function safeParseJsonObject(raw) {
    try {
      const parsed = JSON.parse((raw || "").trim() || "{}");
      return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed : {};
    } catch {
      return null;
    }
  }

  function openProviderModal(existing = null) {
    const isEdit = Boolean(existing);
    const providerTypes = Array.from(
      new Set([
        ...(UI_META.provider_types || ["gemini", "openai_compatible", "llamacloud"]),
        ...(existing?.provider_type ? [existing.provider_type] : []),
      ])
    );
    const initialType = existing?.provider_type || providerTypes[0] || "gemini";
    const initialExtra = existing?.extra_config || {};

    openModal({
      title: isEdit ? `Cập nhật Provider: ${existing.code}` : "Thêm nhà cung cấp AI",
      bodyHtml: `
        <form id="provider-form" class="form-stack modal-form">
          <div class="form-row">
            <label class="field">
              <span>Mã (code)</span>
              <input type="text" id="pf-code" class="input-mono" value="${escapeHtml(existing?.code || "")}" ${isEdit ? "disabled" : "required"} placeholder="VD: gemini, openrouter" />
            </label>
            <label class="field">
              <span>Tên hiển thị</span>
              <input type="text" id="pf-name" value="${escapeHtml(existing?.name || "")}" required />
            </label>
          </div>
          <div class="form-row">
            <label class="field">
              <span>Loại provider</span>
              <select id="pf-type" required>
                ${providerTypes
                  .map(
                    (t) =>
                      `<option value="${escapeHtml(t)}" ${t === initialType ? "selected" : ""}>${escapeHtml(PROVIDER_TYPE_LABELS[t] || t)}</option>`
                  )
                  .join("")}
              </select>
            </label>
            <label class="field">
              <span>Base URL</span>
              <input type="text" id="pf-base-url" class="input-mono" value="${escapeHtml(existing?.base_url || "")}" placeholder="${escapeHtml(PROVIDER_BASE_URL_HINTS[initialType] || "https://...")}" />
            </label>
          </div>
          <label class="field">
            <span>API Key ${isEdit ? "(để trống nếu giữ nguyên)" : ""}</span>
            <input type="password" id="pf-api-key" class="input-mono" placeholder="Nhập API Key" autocomplete="new-password" />
          </label>
          ${
            isEdit && existing.has_api_key
              ? `<label class="checkbox-inline"><input type="checkbox" id="pf-clear-key" /><span>Xóa API Key đang lưu</span></label>`
              : ""
          }
          <label class="checkbox-inline ${initialType === "openai_compatible" ? "" : "hidden"}" id="pf-openai-schema-row">
            <input type="checkbox" id="pf-use-json-schema" ${initialExtra.use_json_schema_format ? "checked" : ""} />
            <span>Strict JSON Schema (<code>use_json_schema_format</code>)</span>
          </label>
          <label class="field">
            <span>Extra Config (JSON)</span>
            <textarea id="pf-extra-config" class="code-editor" rows="4">${escapeHtml(JSON.stringify(initialExtra, null, 2))}</textarea>
          </label>
          <label class="checkbox-inline">
            <input type="checkbox" id="pf-active" ${existing ? (existing.is_active ? "checked" : "") : "checked"} />
            <span>Kích hoạt</span>
          </label>
        </form>
      `,
      footerHtml: `
        <button type="button" class="btn btn-ghost" id="pf-cancel">Hủy</button>
        <button type="submit" form="provider-form" class="btn btn-primary">${isEdit ? "Lưu thay đổi" : "Tạo mới"}</button>
      `,
      onMount: () => {
        const typeEl = document.getElementById("pf-type");
        const baseUrlEl = document.getElementById("pf-base-url");
        const schemaRow = document.getElementById("pf-openai-schema-row");
        const schemaChk = document.getElementById("pf-use-json-schema");
        const extraEl = document.getElementById("pf-extra-config");

        const syncProviderTypeUI = () => {
          const t = typeEl.value;
          baseUrlEl.placeholder = PROVIDER_BASE_URL_HINTS[t] || "https://...";
          schemaRow.classList.toggle("hidden", t !== "openai_compatible");
        };

        typeEl?.addEventListener("change", syncProviderTypeUI);
        schemaChk?.addEventListener("change", () => {
          const obj = safeParseJsonObject(extraEl.value);
          if (obj === null) return;
          if (schemaChk.checked) obj.use_json_schema_format = true;
          else delete obj.use_json_schema_format;
          extraEl.value = JSON.stringify(obj, null, 2);
        });
        extraEl?.addEventListener("input", () => {
          const obj = safeParseJsonObject(extraEl.value);
          if (obj !== null) schemaChk.checked = Boolean(obj.use_json_schema_format);
        });

        document.getElementById("pf-cancel")?.addEventListener("click", closeModal);
        document.getElementById("provider-form")?.addEventListener("submit", async (e) => {
          e.preventDefault();
          const extraConfig = safeParseJsonObject(extraEl.value);
          if (extraConfig === null) {
            showToast("Extra Config không phải JSON hợp lệ", "error");
            return;
          }
          if (typeEl.value === "openai_compatible") {
            if (schemaChk.checked) extraConfig.use_json_schema_format = true;
            else delete extraConfig.use_json_schema_format;
          }

          const rawKey = document.getElementById("pf-api-key").value;
          const clearKey = document.getElementById("pf-clear-key")?.checked || false;

          try {
            if (isEdit) {
              const payload = {
                name: document.getElementById("pf-name").value.trim(),
                provider_type: typeEl.value.trim(),
                base_url: baseUrlEl.value.trim() || null,
                extra_config: extraConfig,
                is_active: document.getElementById("pf-active").checked,
              };
              if (clearKey) {
                payload.api_key = null;
              } else if (rawKey.trim()) {
                payload.api_key = rawKey.trim();
              }
              await apiFetch(`/providers/${existing.id}`, { method: "PATCH", body: payload });
              showToast("Đã cập nhật provider", "success");
            } else {
              const payload = {
                code: document.getElementById("pf-code").value.trim(),
                name: document.getElementById("pf-name").value.trim(),
                provider_type: typeEl.value.trim(),
                base_url: baseUrlEl.value.trim() || null,
                api_key: rawKey.trim() || null,
                extra_config: extraConfig,
                is_active: document.getElementById("pf-active").checked,
              };
              await apiFetch("/providers", { method: "POST", body: payload });
              showToast("Đã tạo provider mới", "success");
            }
            closeModal();
            await loadAllData();
          } catch (err) {
            handleRequestError(err);
          }
        });
      },
    });
  }

  /* ---------- Render & CRUD Service Configs ---------- */
  const TIER_LABELS = {
    fast: "Nhanh",
    standard: "Tiêu chuẩn",
    accurate: "Chính xác cao",
    custom: "Tùy chỉnh",
  };

  function tierBadge(tier) {
    if (!tier) return "";
    const key = String(tier).toLowerCase();
    const label = TIER_LABELS[key] || tier;
    const mod = ["fast", "standard", "accurate"].includes(key) ? ` badge-tier-${key}` : "";
    return `<span class="badge badge-tier${mod}">${escapeHtml(label)}</span>`;
  }

  function knownQualityTiers() {
    const list = UI_META.quality_tiers || ["fast", "standard", "accurate", "custom"];
    return list;
  }

  function renderConfigs() {
    const svcFilter = document.getElementById("filter-config-service")?.value || "";
    const activeFilter = document.getElementById("filter-config-active")?.value || "";
    const list = state.configs.filter((c) => {
      if (svcFilter && c.service_code !== svcFilter) return false;
      if (activeFilter !== "" && String(c.is_active) !== activeFilter) return false;
      return true;
    });

    const tbody = document.getElementById("configs-tbody");
    if (!list.length) {
      tbody.innerHTML = renderEmptyRow(5, "Không có cấu hình nào.");
      return;
    }

    tbody.innerHTML = list
      .map(
        (c) => `
      <tr>
        <td>
          <span class="cell-primary-row">
            <strong>${escapeHtml(c.public_name || c.name)}</strong>
            ${tierBadge(c.tier)}
            ${c.is_default ? '<span class="badge badge-info">Mặc định</span>' : ""}
            ${!c.expose_to_client ? '<span class="badge badge-muted">Nội bộ</span>' : ""}
          </span>
          <span class="cell-sub"><code>${escapeHtml(c.service_code)}/${escapeHtml(c.code)}</code>${c.description ? ` · ${escapeHtml(c.description)}` : ""}</span>
        </td>
        <td>
          <span>${c.provider ? escapeHtml(c.provider.name) : `<code>${escapeHtml(c.provider_id)}</code>`}</span>
          <span class="cell-sub"><code>${escapeHtml(c.pipeline_type)}</code></span>
        </td>
        <td>
          <code>${escapeHtml(c.model)}</code>
          ${c.default_thinking ? `<span class="cell-sub">${escapeHtml(c.default_thinking)}</span>` : ""}
        </td>
        <td>${boolBadge(c.is_active)}</td>
        <td class="col-actions">
          <div class="cell-actions">
            ${
              !c.is_default
                ? `<button type="button" class="btn-icon-action" data-default-config="${escapeHtml(c.id)}" title="Đặt mặc định" aria-label="Đặt mặc định">${ICONS.star}</button>`
                : ""
            }
            <button type="button" class="btn-icon-action" data-edit-config="${escapeHtml(c.id)}" title="Sửa" aria-label="Sửa">${ICONS.edit}</button>
            <button type="button" class="btn-icon-action btn-icon-action-danger" data-delete-config="${escapeHtml(c.id)}" title="Xóa" aria-label="Xóa">${ICONS.trash}</button>
          </div>
        </td>
      </tr>`
      )
      .join("");
  }

  async function openCatalogPreviewModal() {
    try {
      const catalog = await apiFetch("/catalog/services");
      const jsonText = JSON.stringify(catalog, null, 2);
      openModal({
        title: "Catalog JSON",
        wide: true,
        bodyHtml: `
          <p class="empty-inline-note">Dữ liệu công khai trả về tại <code>GET /api/v1/catalog/services</code>.</p>
          <pre class="code-block">${escapeHtml(jsonText)}</pre>
        `,
        footerHtml: `
          <button type="button" class="btn btn-outlined" id="cat-copy">${ICONS.copy}<span>Sao chép</span></button>
          <button type="button" class="btn btn-primary" id="cat-close">Đóng</button>
        `,
        onMount: () => {
          document.getElementById("cat-close")?.addEventListener("click", closeModal);
          document.getElementById("cat-copy")?.addEventListener("click", async () => {
            try {
              await copyToClipboard(jsonText);
              showToast("Đã sao chép Catalog JSON", "success");
            } catch {
              showToast("Không thể sao chép", "error");
            }
          });
        },
      });
    } catch (err) {
      handleRequestError(err);
    }
  }

  function openConfigModal(existing = null) {
    const isEdit = Boolean(existing);
    const registeredServices = UI_META.registered_services || ["ocr"];
    const serviceOptions = Array.from(
      new Set([...registeredServices, ...(existing?.service_code ? [existing.service_code] : [])])
    );
    const initialService = existing?.service_code || serviceOptions[0] || "ocr";

    const rawPipelines = UI_META.pipeline_types || ["llm", "llama_parse", "llama_extract"];
    const pipelineOptions = Array.from(
      new Set([...rawPipelines, ...(existing?.pipeline_type ? [existing.pipeline_type] : [])])
    );
    const initialPipeline = existing?.pipeline_type || pipelineOptions[0] || "llm";
    const tiers = knownQualityTiers();
    const pipelineProviderMap = UI_META.pipeline_provider_types || {
      llm: ["gemini", "openai_compatible"],
      llama_parse: ["gemini", "openai_compatible"],
      llama_extract: ["llamacloud"],
    };
    const thinkingLevels = UI_META.thinking_levels || ["0", "minimal", "low", "medium", "high"];
    const parseTiers = UI_META.llama_parse_tiers || ["fast", "cost_effective", "agentic", "agentic_plus"];
    const extractTiers = UI_META.llama_extract_tiers || ["cost_effective", "agentic", "turbo", "agentic_plus"];
    const extractTargets = UI_META.llama_extract_targets || ["per_doc", "per_page"];
    const initialCfg = existing?.config && typeof existing.config === "object" ? existing.config : {};

    openModal({
      title: isEdit ? `Sửa cấu hình: ${existing.service_code}/${existing.code}` : "Thêm cấu hình dịch vụ",
      wide: true,
      bodyHtml: `
        <form id="config-form" class="form-stack modal-form">
          <div class="form-section-title">Hiển thị Backend</div>
          <div class="form-row">
            <label class="field">
              <span>Tên hiển thị</span>
              <input type="text" id="cf-public-name" value="${escapeHtml(existing?.public_name || "")}" placeholder="VD: Chính xác cao" />
            </label>
            <label class="field">
              <span>Mức chất lượng</span>
              <select id="cf-tier">
                <option value="">— Không chọn —</option>
                ${tiers
                  .map(
                    (t) =>
                      `<option value="${escapeHtml(t)}" ${existing?.tier === t ? "selected" : ""}>${escapeHtml(TIER_LABELS[t] || t)}</option>`
                  )
                  .join("")}
              </select>
            </label>
          </div>
          <div class="form-row">
            <label class="field">
              <span>Mô tả</span>
              <input type="text" id="cf-description" value="${escapeHtml(existing?.description || "")}" placeholder="VD: Phù hợp đề nhiều công thức" />
            </label>
            <label class="field">
              <span>Thứ tự</span>
              <input type="number" id="cf-display-order" min="0" max="9999" value="${escapeHtml(existing?.display_order ?? 0)}" />
            </label>
          </div>
          <label class="checkbox-inline">
            <input type="checkbox" id="cf-expose-to-client" ${existing ? (existing.expose_to_client ? "checked" : "") : "checked"} />
            <span>Công khai cho Backend</span>
          </label>

          <div class="form-section-title">Cấu hình AI</div>
          <div class="form-row">
            <label class="field">
              <span>Dịch vụ</span>
              <select id="cf-service-code" ${isEdit ? "disabled" : "required"}>
                ${serviceOptions
                  .map(
                    (s) =>
                      `<option value="${escapeHtml(s)}" ${s === initialService ? "selected" : ""}>${escapeHtml(serviceOptionLabel(s))}</option>`
                  )
                  .join("")}
              </select>
            </label>
            <label class="field">
              <span>Mã preset</span>
              <input type="text" id="cf-code" class="input-mono" value="${escapeHtml(existing?.code || "")}" ${isEdit ? "disabled" : "required"} placeholder="fast / standard / high_accuracy" />
            </label>
          </div>
          <div class="form-row">
            <label class="field">
              <span>Tên nội bộ</span>
              <input type="text" id="cf-name" value="${escapeHtml(existing?.name || "")}" required />
            </label>
            <label class="field">
              <span>Pipeline Type</span>
              <select id="cf-pipeline" required>
                ${pipelineOptions
                  .map(
                    (p) =>
                      `<option value="${escapeHtml(p)}" ${p === initialPipeline ? "selected" : ""}>${escapeHtml(PIPELINE_LABELS[p] || p)}</option>`
                  )
                  .join("")}
              </select>
            </label>
          </div>
          <div class="form-row">
            <label class="field">
              <span>Provider</span>
              <select id="cf-provider-id" required></select>
              <span class="field-hint-warn hidden" id="cf-provider-warn"></span>
            </label>
            <label class="field">
              <span id="cf-model-label">Model</span>
              <div id="cf-model-wrap"></div>
            </label>
          </div>
          <div class="form-row">
            <label class="field">
              <span>Thinking mặc định</span>
              <select id="cf-thinking"></select>
            </label>
            <div class="checkbox-group-row">
              <label class="checkbox-inline">
                <input type="checkbox" id="cf-is-default" ${existing?.is_default ? "checked" : ""} />
                <span>Đặt làm mặc định</span>
              </label>
              <label class="checkbox-inline">
                <input type="checkbox" id="cf-is-active" ${existing ? (existing.is_active ? "checked" : "") : "checked"} />
                <span>Kích hoạt</span>
              </label>
            </div>
          </div>

          <div class="form-row hidden" id="cf-pipeline-extra"></div>

          <label class="field">
            <span>Config (JSON)</span>
            <textarea id="cf-config" class="code-editor" rows="7">${escapeHtml(JSON.stringify(initialCfg, null, 2))}</textarea>
          </label>
        </form>
      `,
      footerHtml: `
        <button type="button" class="btn btn-ghost" id="cf-cancel">Hủy</button>
        <button type="submit" form="config-form" class="btn btn-primary">${isEdit ? "Lưu thay đổi" : "Tạo cấu hình"}</button>
      `,
      onMount: () => {
        const svcEl = document.getElementById("cf-service-code");
        const pipeEl = document.getElementById("cf-pipeline");
        const provEl = document.getElementById("cf-provider-id");
        const provWarn = document.getElementById("cf-provider-warn");
        const modelLabel = document.getElementById("cf-model-label");
        const modelWrap = document.getElementById("cf-model-wrap");
        const thinkEl = document.getElementById("cf-thinking");
        const extraWrap = document.getElementById("cf-pipeline-extra");
        const cfgTextarea = document.getElementById("cf-config");

        let lastModelValue = existing?.model || "";
        let lastThinkingValue = existing?.default_thinking || "";
        let lastProviderId = existing?.provider_id || "";

        const syncProviderOptions = () => {
          const pipe = pipeEl.value;
          const allowedTypes = pipelineProviderMap[pipe] || null;
          const currentSelected = provEl.value || lastProviderId;
          const matched = allowedTypes
            ? state.providers.filter((p) => allowedTypes.includes(p.provider_type))
            : state.providers;

          if (!matched.length) {
            provEl.innerHTML = `<option value="">— Chưa có provider tương thích —</option>`;
            provEl.disabled = true;
            const need = (allowedTypes || []).join(" / ");
            provWarn.textContent = `Cần thêm provider loại: ${need} ở mục Nhà cung cấp AI.`;
            provWarn.classList.remove("hidden");
            return null;
          }

          provEl.disabled = false;
          provWarn.classList.add("hidden");
          provEl.innerHTML = matched
            .map(
              (p) =>
                `<option value="${escapeHtml(p.id)}" ${p.id === currentSelected ? "selected" : ""}>${escapeHtml(p.name)} (${escapeHtml(p.provider_type)})${p.is_active ? "" : " [tắt]"}</option>`
            )
            .join("");
          lastProviderId = provEl.value;
          return matched.find((p) => p.id === provEl.value) || matched[0];
        };

        const syncModelControl = (selectedProvider) => {
          const existingInput = document.getElementById("cf-model");
          if (existingInput) lastModelValue = existingInput.value;

          if (pipeEl.value === "llama_extract") {
            modelLabel.textContent = "Extract Tier (model)";
            const opts = Array.from(
              new Set([...extractTiers, ...(lastModelValue && extractTiers.includes(lastModelValue) ? [lastModelValue] : [])])
            );
            const fallbackExtra =
              lastModelValue && !opts.includes(lastModelValue)
                ? `<option value="${escapeHtml(lastModelValue)}" selected>${escapeHtml(lastModelValue)}</option>`
                : "";
            const chosen = opts.includes(lastModelValue) ? lastModelValue : opts[0] || "cost_effective";
            modelWrap.innerHTML = `
              <select id="cf-model" required>
                ${opts
                  .map(
                    (t) =>
                      `<option value="${escapeHtml(t)}" ${!fallbackExtra && t === chosen ? "selected" : ""}>${escapeHtml(LLAMA_TIER_LABELS[t] || t)}</option>`
                  )
                  .join("")}
                ${fallbackExtra}
              </select>
            `;
            lastModelValue = document.getElementById("cf-model").value;
            return;
          }

          modelLabel.textContent = "Model";
          const placeholder =
            selectedProvider?.provider_type === "openai_compatible"
              ? "VD: gpt-4.1-mini"
              : "VD: gemini-2.5-flash";
          const safeVal = extractTiers.includes(lastModelValue) && !isEdit ? "" : lastModelValue;
          modelWrap.innerHTML = `<input type="text" id="cf-model" class="input-mono" value="${escapeHtml(safeVal)}" placeholder="${escapeHtml(placeholder)}" required />`;
        };

        const syncThinkingControl = (selectedProvider) => {
          if (pipeEl.value === "llama_extract") {
            thinkEl.innerHTML = `<option value="">Không áp dụng</option>`;
            thinkEl.value = "";
            thinkEl.disabled = true;
            return;
          }
          thinkEl.disabled = false;
          const isOpenAI = selectedProvider?.provider_type === "openai_compatible";
          const allowed = thinkingLevels.filter((lvl) => !(isOpenAI && lvl === "0" && lastThinkingValue !== "0"));
          const hasCustom = lastThinkingValue && !allowed.includes(lastThinkingValue);
          thinkEl.innerHTML = `
            <option value="">Mặc định của model</option>
            ${allowed
              .map(
                (lvl) =>
                  `<option value="${escapeHtml(lvl)}" ${lastThinkingValue === lvl ? "selected" : ""}>${escapeHtml(THINKING_LABELS[lvl] || lvl)}</option>`
              )
              .join("")}
            ${hasCustom ? `<option value="${escapeHtml(lastThinkingValue)}" selected>${escapeHtml(lastThinkingValue)}</option>` : ""}
          `;
        };

        const writePipelineExtraToJson = () => {
          const obj = safeParseJsonObject(cfgTextarea.value);
          if (obj === null) return;
          const parseProvEl = document.getElementById("cf-parse-provider-id");
          const parseTierEl = document.getElementById("cf-parse-tier");
          const targetEl = document.getElementById("cf-extraction-target");

          if (pipeEl.value === "llama_parse") {
            if (parseProvEl && parseProvEl.value) obj.parse_provider_id = parseProvEl.value;
            else delete obj.parse_provider_id;
            if (parseTierEl && parseTierEl.value) obj.parse_tier = parseTierEl.value;
          } else if (pipeEl.value === "llama_extract") {
            delete obj.parse_provider_id;
            if (parseTierEl && parseTierEl.value) obj.parse_tier = parseTierEl.value;
            if (targetEl && targetEl.value) obj.extraction_target = targetEl.value;
          }
          cfgTextarea.value = JSON.stringify(obj, null, 2);
        };

        const syncPipelineExtraControls = () => {
          const pipe = pipeEl.value;
          const curCfg = safeParseJsonObject(cfgTextarea.value) || {};

          if (pipe === "llama_parse") {
            const llamaProviders = state.providers.filter((p) => p.provider_type === "llamacloud");
            const curParsePid = curCfg.parse_provider_id || "";
            const curParseTier = curCfg.parse_tier || "agentic";
            const tierOpts = Array.from(new Set([...parseTiers, curParseTier]));
            extraWrap.classList.remove("hidden");
            extraWrap.innerHTML = `
              <label class="field">
                <span>Provider LlamaParse</span>
                <select id="cf-parse-provider-id" ${llamaProviders.length ? "" : "disabled"}>
                  ${
                    llamaProviders.length
                      ? `<option value="">— Chọn provider llamacloud —</option>` +
                        llamaProviders
                          .map(
                            (p) =>
                              `<option value="${escapeHtml(p.id)}" ${p.id === curParsePid ? "selected" : ""}>${escapeHtml(p.name)} (${escapeHtml(p.code)})${p.is_active ? "" : " [tắt]"}</option>`
                          )
                          .join("")
                      : `<option value="">Chưa có provider llamacloud</option>`
                  }
                </select>
                ${
                  llamaProviders.length
                    ? ""
                    : `<span class="field-hint-warn">Thêm provider loại llamacloud để dùng LlamaParse.</span>`
                }
              </label>
              <label class="field">
                <span>Parse Tier</span>
                <select id="cf-parse-tier">
                  ${tierOpts
                    .map(
                      (t) =>
                        `<option value="${escapeHtml(t)}" ${t === curParseTier ? "selected" : ""}>${escapeHtml(LLAMA_TIER_LABELS[t] || t)}</option>`
                    )
                    .join("")}
                </select>
              </label>
            `;
            document.getElementById("cf-parse-provider-id")?.addEventListener("change", writePipelineExtraToJson);
            document.getElementById("cf-parse-tier")?.addEventListener("change", writePipelineExtraToJson);
            return;
          }

          if (pipe === "llama_extract") {
            const curParseTier = curCfg.parse_tier || "cost_effective";
            const curTarget = curCfg.extraction_target || "per_doc";
            const tierOpts = Array.from(new Set([...parseTiers, curParseTier]));
            const targetOpts = Array.from(new Set([...extractTargets, curTarget]));
            extraWrap.classList.remove("hidden");
            extraWrap.innerHTML = `
              <label class="field">
                <span>Parse Tier</span>
                <select id="cf-parse-tier">
                  ${tierOpts
                    .map(
                      (t) =>
                        `<option value="${escapeHtml(t)}" ${t === curParseTier ? "selected" : ""}>${escapeHtml(LLAMA_TIER_LABELS[t] || t)}</option>`
                    )
                    .join("")}
                </select>
              </label>
              <label class="field">
                <span>Extraction Target</span>
                <select id="cf-extraction-target">
                  ${targetOpts
                    .map(
                      (t) =>
                        `<option value="${escapeHtml(t)}" ${t === curTarget ? "selected" : ""}>${escapeHtml(LLAMA_TARGET_LABELS[t] || t)}</option>`
                    )
                    .join("")}
                </select>
              </label>
            `;
            document.getElementById("cf-parse-tier")?.addEventListener("change", writePipelineExtraToJson);
            document.getElementById("cf-extraction-target")?.addEventListener("change", writePipelineExtraToJson);
            return;
          }

          extraWrap.classList.add("hidden");
          extraWrap.innerHTML = "";
        };

        const syncAllConfigControls = () => {
          const selectedProvider = syncProviderOptions();
          syncModelControl(selectedProvider);
          syncThinkingControl(selectedProvider);
          syncPipelineExtraControls();
        };

        syncAllConfigControls();

        pipeEl.addEventListener("change", () => {
          syncAllConfigControls();
        });
        provEl.addEventListener("change", () => {
          lastProviderId = provEl.value;
          const selectedProvider = state.providers.find((p) => p.id === provEl.value) || null;
          const curModelEl = document.getElementById("cf-model");
          if (curModelEl && pipeEl.value !== "llama_extract") {
            curModelEl.placeholder =
              selectedProvider?.provider_type === "openai_compatible"
                ? "VD: gpt-4.1-mini"
                : "VD: gemini-2.5-flash";
          }
          syncThinkingControl(selectedProvider);
        });
        thinkEl.addEventListener("change", () => {
          lastThinkingValue = thinkEl.value;
        });

        document.getElementById("cf-cancel")?.addEventListener("click", closeModal);
        document.getElementById("config-form")?.addEventListener("submit", async (e) => {
          e.preventDefault();
          if (provEl.disabled || !provEl.value) {
            showToast("Vui lòng thêm provider tương thích trước khi lưu", "error");
            return;
          }
          const cfgObj = safeParseJsonObject(cfgTextarea.value);
          if (cfgObj === null) {
            showToast("Trường Config không phải JSON hợp lệ", "error");
            return;
          }

          const parseProvEl = document.getElementById("cf-parse-provider-id");
          const parseTierEl = document.getElementById("cf-parse-tier");
          const targetEl = document.getElementById("cf-extraction-target");
          if (pipeEl.value === "llama_parse") {
            if (parseProvEl?.value) cfgObj.parse_provider_id = parseProvEl.value;
            if (parseTierEl?.value) cfgObj.parse_tier = parseTierEl.value;
          } else if (pipeEl.value === "llama_extract") {
            if (parseTierEl?.value) cfgObj.parse_tier = parseTierEl.value;
            if (targetEl?.value) cfgObj.extraction_target = targetEl.value;
          }

          const orderRaw = Number.parseInt(document.getElementById("cf-display-order").value, 10);
          const displayOrder = Number.isFinite(orderRaw) && orderRaw >= 0 ? orderRaw : 0;

          const basePayload = {
            name: document.getElementById("cf-name").value.trim(),
            public_name: document.getElementById("cf-public-name").value.trim() || null,
            description: document.getElementById("cf-description").value.trim() || null,
            tier: document.getElementById("cf-tier").value || null,
            expose_to_client: document.getElementById("cf-expose-to-client").checked,
            display_order: displayOrder,
            pipeline_type: pipeEl.value.trim(),
            provider_id: provEl.value,
            model: document.getElementById("cf-model").value.trim(),
            default_thinking: thinkEl.disabled ? null : thinkEl.value.trim() || null,
            is_default: document.getElementById("cf-is-default").checked,
            is_active: document.getElementById("cf-is-active").checked,
            config: cfgObj,
          };

          try {
            if (isEdit) {
              await apiFetch(`/service-configs/${existing.id}`, { method: "PATCH", body: basePayload });
              showToast("Đã cập nhật cấu hình", "success");
            } else {
              await apiFetch("/service-configs", {
                method: "POST",
                body: {
                  service_code: svcEl.value.trim(),
                  code: document.getElementById("cf-code").value.trim(),
                  ...basePayload,
                },
              });
              showToast("Đã tạo cấu hình mới", "success");
            }
            closeModal();
            await loadAllData();
          } catch (err) {
            handleRequestError(err);
          }
        });
      },
    });
  }

  /* ---------- Render & CRUD Webhooks ---------- */
  function renderWebhooks() {
    const svcFilter = document.getElementById("filter-webhook-service")?.value || "";
    const activeFilter = document.getElementById("filter-webhook-active")?.value || "";
    const list = state.webhooks.filter((w) => {
      if (svcFilter && w.service_code !== svcFilter) return false;
      if (activeFilter !== "" && String(w.is_active) !== activeFilter) return false;
      return true;
    });

    const tbody = document.getElementById("webhooks-tbody");
    if (!list.length) {
      tbody.innerHTML = renderEmptyRow(6, "Không có webhook nào.");
      return;
    }

    tbody.innerHTML = list
      .map(
        (w) => `
      <tr>
        <td>${w.service_code ? `<code>${escapeHtml(w.service_code)}</code>` : '<span class="badge badge-info">Toàn cục</span>'}</td>
        <td><code>${escapeHtml(w.url)}</code></td>
        <td><div class="event-list">${(w.events || []).map((ev) => `<span class="badge badge-muted">${escapeHtml(ev)}</span>`).join("")}</div></td>
        <td>${boolBadge(w.has_secret, "Đã cấu hình", "Không ký")}</td>
        <td>${boolBadge(w.is_active)}</td>
        <td class="col-actions">
          <div class="cell-actions">
            <button type="button" class="btn-icon-action" data-edit-webhook="${escapeHtml(w.id)}" title="Sửa" aria-label="Sửa">${ICONS.edit}</button>
            <button type="button" class="btn-icon-action btn-icon-action-danger" data-delete-webhook="${escapeHtml(w.id)}" title="Xóa" aria-label="Xóa">${ICONS.trash}</button>
          </div>
        </td>
      </tr>`
      )
      .join("");
  }

  function openWebhookModal(existing = null) {
    const isEdit = Boolean(existing);
    const defaultEvents = UI_META.webhook_events || ["job.completed", "job.failed"];
    const currentEvents = new Set(existing ? existing.events : defaultEvents);
    const services = Array.from(
      new Set([
        ...(UI_META.registered_services || []),
        ...(existing?.service_code ? [existing.service_code] : []),
      ])
    );

    openModal({
      title: isEdit ? "Cập nhật Webhook" : "Thêm Webhook",
      bodyHtml: `
        <form id="webhook-form" class="form-stack modal-form">
          <label class="field">
            <span>Phạm vi dịch vụ</span>
            <select id="wf-service-code">
              <option value="">Toàn cục (tất cả dịch vụ)</option>
              ${services
                .map(
                  (s) =>
                    `<option value="${escapeHtml(s)}" ${existing?.service_code === s ? "selected" : ""}>${escapeHtml(serviceOptionLabel(s))}</option>`
                )
                .join("")}
            </select>
          </label>
          <label class="field">
            <span>Callback URL</span>
            <input type="url" id="wf-url" class="input-mono" value="${escapeHtml(existing?.url || "")}" required placeholder="https://..." />
          </label>
          <label class="field">
            <span>Secret HMAC-SHA256 ${isEdit ? "(để trống nếu giữ nguyên)" : ""}</span>
            <input type="password" id="wf-secret" class="input-mono" placeholder="Nhập secret" autocomplete="new-password" />
          </label>
          ${
            isEdit && existing.has_secret
              ? `<label class="checkbox-inline"><input type="checkbox" id="wf-clear-secret" /><span>Xóa secret hiện tại</span></label>`
              : ""
          }
          <div class="field">
            <span>Sự kiện</span>
            <div class="toolbar">
              ${defaultEvents
                .map(
                  (ev) => `
                <label class="checkbox-inline">
                  <input type="checkbox" class="wf-event-chk" value="${escapeHtml(ev)}" ${currentEvents.has(ev) ? "checked" : ""} />
                  <span><code>${escapeHtml(ev)}</code></span>
                </label>`
                )
                .join("")}
            </div>
          </div>
          <label class="checkbox-inline">
            <input type="checkbox" id="wf-active" ${existing ? (existing.is_active ? "checked" : "") : "checked"} />
            <span>Kích hoạt</span>
          </label>
        </form>
      `,
      footerHtml: `
        <button type="button" class="btn btn-ghost" id="wf-cancel">Hủy</button>
        <button type="submit" form="webhook-form" class="btn btn-primary">${isEdit ? "Lưu thay đổi" : "Tạo Webhook"}</button>
      `,
      onMount: () => {
        document.getElementById("wf-cancel")?.addEventListener("click", closeModal);
        document.getElementById("webhook-form")?.addEventListener("submit", async (e) => {
          e.preventDefault();
          const events = Array.from(document.querySelectorAll(".wf-event-chk:checked")).map((c) => c.value);
          if (!events.length) {
            showToast("Cần chọn ít nhất 1 sự kiện webhook", "error");
            return;
          }

          const rawSecret = document.getElementById("wf-secret").value;
          const clearSecret = document.getElementById("wf-clear-secret")?.checked || false;
          const payload = {
            service_code: document.getElementById("wf-service-code").value.trim() || null,
            url: document.getElementById("wf-url").value.trim(),
            events,
            is_active: document.getElementById("wf-active").checked,
          };

          if (isEdit) {
            if (clearSecret) payload.secret = null;
            else if (rawSecret.trim()) payload.secret = rawSecret.trim();
          } else {
            payload.secret = rawSecret.trim() || null;
          }

          try {
            if (isEdit) {
              await apiFetch(`/webhooks/${existing.id}`, { method: "PATCH", body: payload });
              showToast("Đã cập nhật webhook", "success");
            } else {
              await apiFetch("/webhooks", { method: "POST", body: payload });
              showToast("Đã tạo webhook mới", "success");
            }
            closeModal();
            await loadAllData();
          } catch (err) {
            handleRequestError(err);
          }
        });
      },
    });
  }

  /* ---------- Render Jobs & Detail ---------- */
  function renderJobs() {
    const tbody = document.getElementById("jobs-tbody");
    const items = state.jobs.items || [];
    const total = state.jobs.total || 0;
    const limit = state.jobs.limit || 20;
    const offset = state.jobs.offset || 0;

    if (!items.length) {
      tbody.innerHTML = renderEmptyRow(9, "Chưa có job nào.");
    } else {
      tbody.innerHTML = items
        .map(
          (j) => `
        <tr>
          <td>
            <div class="mono-copy-cell">
              <code title="${escapeHtml(j.id)}">${escapeHtml(String(j.id).slice(0, 8))}…</code>
              <button type="button" class="btn-icon-copy" data-copy-text="${escapeHtml(j.id)}" aria-label="Sao chép Job ID" title="Sao chép ID">${ICONS.copy}</button>
            </div>
            ${j.external_id ? `<span class="cell-sub">${escapeHtml(j.external_id)}</span>` : ""}
          </td>
          <td>
            <strong>${escapeHtml(j.service_code)}</strong>
            <span class="cell-sub">${escapeHtml(j.pipeline_type)}</span>
          </td>
          <td><code>${escapeHtml(j.model || "—")}</code></td>
          <td>${statusBadge(j.status)}</td>
          <td>
            ${j.input_tokens || 0} / ${j.output_tokens || 0}
            ${Number(j.credits || 0) > 0 ? `<span class="cell-sub">${escapeHtml(j.credits)} credits</span>` : ""}
          </td>
          <td>
            ${formatCost(j.cost_usd)}
            ${j.duration_ms != null ? `<span class="cell-sub">${j.duration_ms} ms</span>` : ""}
          </td>
          <td>${statusBadge(j.webhook_status)}</td>
          <td>${escapeHtml(formatDate(j.created_at))}</td>
          <td class="col-actions">
            <div class="cell-actions">
              <button type="button" class="btn-icon-action" data-job-detail="${escapeHtml(j.id)}" title="Chi tiết" aria-label="Chi tiết">${ICONS.fileText}</button>
              <button type="button" class="btn-icon-action btn-icon-action-danger" data-delete-job="${escapeHtml(j.id)}" title="Xóa" aria-label="Xóa">${ICONS.trash}</button>
            </div>
          </td>
        </tr>`
        )
        .join("");
    }

    const from = total === 0 ? 0 : offset + 1;
    const to = Math.min(offset + items.length, total);
    document.getElementById("jobs-page-info").textContent = `Hiển thị ${from}–${to} / ${total} bản ghi`;
    document.getElementById("btn-jobs-prev").disabled = offset <= 0;
    document.getElementById("btn-jobs-next").disabled = offset + limit >= total;
  }

  async function openJobDetailModal(jobId) {
    try {
      const job = await apiFetch(`/jobs/${jobId}`);
      const logsHtml =
        (job.logs || []).length > 0
          ? `<div class="table-wrap"><table class="data-table">
              <thead><tr><th>Bước</th><th>Lần</th><th>Trạng thái</th><th>Tokens</th><th>Chi phí</th><th>Thời gian</th><th>Chi tiết</th></tr></thead>
              <tbody>
                ${job.logs
                  .map(
                    (l) => `<tr>
                      <td><code>${escapeHtml(l.step)}</code></td>
                      <td>${l.attempt}</td>
                      <td>${statusBadge(l.status)}</td>
                      <td>${l.tokens_in}/${l.tokens_out}</td>
                      <td>${formatCost(l.cost_usd)}</td>
                      <td>${l.duration_ms != null ? `${l.duration_ms} ms` : "—"}</td>
                      <td><code>${escapeHtml(JSON.stringify(l.detail || {}))}</code></td>
                    </tr>`
                  )
                  .join("")}
              </tbody>
            </table></div>`
          : `<p class="empty-inline-note">Chưa có log bước xử lý nào.</p>`;

      openModal({
        title: `Chi tiết Job ${job.id}`,
        wide: true,
        bodyHtml: `
          <div class="detail-grid">
            <div class="detail-item"><div class="detail-label">Dịch vụ / Pipeline</div><div class="detail-val">${escapeHtml(job.service_code)} / ${escapeHtml(job.pipeline_type)}</div></div>
            <div class="detail-item"><div class="detail-label">Trạng thái</div><div class="detail-val">${statusBadge(job.status)} ${statusBadge(job.webhook_status)}</div></div>
            <div class="detail-item"><div class="detail-label">Model</div><div class="detail-val">${escapeHtml(job.model || "—")}</div></div>
            <div class="detail-item"><div class="detail-label">Tokens (in / out / cached)</div><div class="detail-val">${job.input_tokens} / ${job.output_tokens} / ${job.cached_tokens}</div></div>
            <div class="detail-item"><div class="detail-label">Credits / Cost USD</div><div class="detail-val">${escapeHtml(job.credits)} cr · ${formatCost(job.cost_usd)}</div></div>
            <div class="detail-item"><div class="detail-label">Duration</div><div class="detail-val">${job.duration_ms != null ? `${job.duration_ms} ms` : "—"}</div></div>
          </div>
          ${
            job.error
              ? `<div><span class="modal-section-label">Lỗi thực thi</span><pre class="code-block code-block-error">${escapeHtml(job.error)}</pre></div>`
              : ""
          }
          <div><span class="modal-section-label">Nhật ký từng bước</span>${logsHtml}</div>
          <div><span class="modal-section-label">Input</span><pre class="code-block">${escapeHtml(JSON.stringify(job.input, null, 2))}</pre></div>
          <div><span class="modal-section-label">Config Snapshot</span><pre class="code-block">${escapeHtml(JSON.stringify(job.config_snapshot, null, 2))}</pre></div>
          <div><span class="modal-section-label">Output</span><pre class="code-block">${escapeHtml(JSON.stringify(job.output, null, 2))}</pre></div>
        `,
        footerHtml: `<button type="button" class="btn btn-outlined" id="jd-close">Đóng</button>`,
        onMount: () => {
          document.getElementById("jd-close")?.addEventListener("click", closeModal);
        },
      });
    } catch (err) {
      handleRequestError(err);
    }
  }

  /* ---------- Run / Enqueue Playground ---------- */
  function readFileAsBase64(file) {
    return new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => {
        const str = String(reader.result || "");
        const idx = str.indexOf(",");
        resolve(idx >= 0 ? str.slice(idx + 1) : str);
      };
      reader.onerror = () => reject(new Error("Không thể đọc tệp PDF"));
      reader.readAsDataURL(file);
    });
  }

  async function buildRunPayload() {
    const mode = document.getElementById("run-input-mode").value;
    let inputObj = {};

    if (mode === "file_upload") {
      const file = document.getElementById("run-pdf-file").files?.[0];
      if (!file) throw new Error("Vui lòng chọn tệp PDF");
      const b64 = await readFileAsBase64(file);
      inputObj = { file_base64: b64, filename: file.name };
    } else if (mode === "file_url") {
      const url = document.getElementById("run-file-url").value.trim();
      if (!url) throw new Error("Vui lòng nhập URL tệp PDF");
      inputObj = { file_url: url };
    } else {
      try {
        inputObj = JSON.parse(document.getElementById("run-raw-json").value.trim() || "{}");
      } catch {
        throw new Error("JSON Input không hợp lệ");
      }
    }

    const payload = { input: inputObj };
    const extId = document.getElementById("run-external-id").value.trim();
    const cfgCode = document.getElementById("run-config-code").value;

    if (extId) payload.external_id = extId;
    if (cfgCode) payload.config_code = cfgCode;
    return payload;
  }

  async function submitServiceRun(mode) {
    const serviceCode = document.getElementById("run-service-code").value;
    if (!serviceCode) {
      showToast("Chưa chọn dịch vụ", "error");
      return;
    }

    const btnAsync = document.getElementById("btn-submit-async-job");
    const btnSync = document.getElementById("btn-submit-sync-job");
    const activeBtn = mode === "sync" ? btnSync : btnAsync;
    const origAsyncHtml = btnAsync.innerHTML;
    const origSyncHtml = btnSync.innerHTML;
    let elapsedTimer = null;

    btnAsync.disabled = true;
    btnSync.disabled = true;
    activeBtn.setAttribute("aria-busy", "true");

    if (mode === "sync") {
      const startedAt = Date.now();
      const updateTimer = () => {
        const secs = Math.floor((Date.now() - startedAt) / 1000);
        btnSync.innerHTML = `<span class="spinner" aria-hidden="true"></span><span>Đang chạy (${secs}s)...</span>`;
      };
      updateTimer();
      elapsedTimer = window.setInterval(updateTimer, 1000);
    } else {
      btnAsync.innerHTML = `<span class="spinner" aria-hidden="true"></span><span>Đang gửi...</span>`;
    }

    try {
      const payload = await buildRunPayload();
      const endpoint =
        mode === "sync"
          ? `/services/${encodeURIComponent(serviceCode)}/run`
          : `/services/${encodeURIComponent(serviceCode)}/jobs`;
      const result = await apiFetch(endpoint, { method: "POST", body: payload });
      showToast(
        mode === "sync"
          ? `Hoàn tất chạy đồng bộ (${result.status})`
          : `Đã đưa job ${String(result.id).slice(0, 8)}… vào hàng đợi`,
        "success"
      );
      state.jobs.offset = 0;
      await loadJobs();
      if (mode === "sync" && result?.id) {
        await openJobDetailModal(result.id);
      }
    } catch (err) {
      handleRequestError(err);
    } finally {
      if (elapsedTimer !== null) {
        window.clearInterval(elapsedTimer);
      }
      btnAsync.innerHTML = origAsyncHtml;
      btnSync.innerHTML = origSyncHtml;
      activeBtn.removeAttribute("aria-busy");
      btnAsync.disabled = false;
      btnSync.disabled = false;
    }
  }

  /* ---------- Navigation ---------- */
  function setView(viewName) {
    if (!VIEW_TITLES[viewName]) return;
    state.view = viewName;

    document.querySelectorAll(".view-section").forEach((sec) => {
      sec.classList.toggle("hidden", sec.id !== `view-${viewName}`);
    });
    document.querySelectorAll("#sidebar-nav .nav-item[data-view]").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.view === viewName);
    });

    document.getElementById("page-title").textContent = VIEW_TITLES[viewName];
    closeSidebarMobile();
  }

  function closeSidebarMobile() {
    document.getElementById("sidebar")?.classList.remove("open");
    document.getElementById("sidebar-backdrop")?.classList.remove("open");
  }

  /* ---------- Event Wiring ---------- */
  function bindEvents() {
    // Login form
    const toggleKeyBtn = document.getElementById("btn-toggle-key");
    toggleKeyBtn?.addEventListener("click", () => {
      const input = document.getElementById("login-api-key");
      const show = input.type === "password";
      input.type = show ? "text" : "password";
      toggleKeyBtn.innerHTML = show ? ICONS.eyeOff : ICONS.eye;
      const label = show ? "Ẩn API Key" : "Hiện API Key";
      toggleKeyBtn.setAttribute("aria-label", label);
      toggleKeyBtn.setAttribute("title", label);
      toggleKeyBtn.setAttribute("aria-pressed", String(show));
    });

    document.getElementById("login-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const key = (document.getElementById("login-api-key").value || "").trim();
      const remember = document.getElementById("login-remember").checked;
      const submitBtn = document.getElementById("btn-login-submit");
      const errBox = document.getElementById("login-error");

      if (!key) {
        errBox.textContent = "Vui lòng nhập API Key";
        errBox.classList.remove("hidden");
        return;
      }

      errBox.classList.add("hidden");
      submitBtn.disabled = true;
      submitBtn.textContent = "Đang xác thực...";

      saveStoredKey(key, remember);
      try {
        await loadAllData();
        showAppShell();
      } catch (err) {
        saveStoredKey("", false);
        errBox.textContent = err?.message || "Đăng nhập thất bại";
        errBox.classList.remove("hidden");
      } finally {
        submitBtn.disabled = false;
        submitBtn.textContent = "Đăng nhập";
      }
    });

    document.getElementById("btn-logout")?.addEventListener("click", () => {
      logout();
    });

    // Sidebar navigation
    document.getElementById("sidebar-nav")?.addEventListener("click", (e) => {
      const btn = e.target.closest(".nav-item[data-view]");
      if (btn) setView(btn.dataset.view);
    });

    document.body.addEventListener("click", async (e) => {
      const copyBtn = e.target.closest("[data-copy-text]");
      if (copyBtn) {
        const text = copyBtn.dataset.copyText || "";
        if (!text) return;
        try {
          await copyToClipboard(text);
          copyBtn.innerHTML = ICONS.check;
          copyBtn.classList.add("is-copied");
          showToast("Đã sao chép", "success");
          window.setTimeout(() => {
            if (copyBtn.isConnected) {
              copyBtn.innerHTML = ICONS.copy;
              copyBtn.classList.remove("is-copied");
            }
          }, 1500);
        } catch {
          showToast("Không thể sao chép", "error");
        }
        return;
      }

      const gotoBtn = e.target.closest("[data-goto-view]");
      if (gotoBtn) {
        setView(gotoBtn.dataset.gotoView);
        return;
      }

      const detailBtn = e.target.closest("[data-job-detail]");
      if (detailBtn) {
        await openJobDetailModal(detailBtn.dataset.jobDetail);
        return;
      }

      const editProv = e.target.closest("[data-edit-provider]");
      if (editProv) {
        const found = state.providers.find((p) => p.id === editProv.dataset.editProvider);
        if (found) openProviderModal(found);
        return;
      }

      const delProv = e.target.closest("[data-delete-provider]");
      if (delProv) {
        if (!window.confirm("Bạn có chắc muốn xóa provider này?")) return;
        try {
          await apiFetch(`/providers/${delProv.dataset.deleteProvider}`, { method: "DELETE" });
          showToast("Đã xóa provider", "success");
          await loadAllData();
        } catch (err) {
          handleRequestError(err);
        }
        return;
      }

      const editCfg = e.target.closest("[data-edit-config]");
      if (editCfg) {
        const found = state.configs.find((c) => c.id === editCfg.dataset.editConfig);
        if (found) openConfigModal(found);
        return;
      }

      const defCfg = e.target.closest("[data-default-config]");
      if (defCfg) {
        try {
          await apiFetch(`/service-configs/${defCfg.dataset.defaultConfig}`, {
            method: "PATCH",
            body: { is_default: true },
          });
          showToast("Đã đặt làm cấu hình mặc định", "success");
          await loadAllData();
        } catch (err) {
          handleRequestError(err);
        }
        return;
      }

      const delCfg = e.target.closest("[data-delete-config]");
      if (delCfg) {
        if (!window.confirm("Bạn có chắc muốn xóa cấu hình này?")) return;
        try {
          await apiFetch(`/service-configs/${delCfg.dataset.deleteConfig}`, { method: "DELETE" });
          showToast("Đã xóa cấu hình", "success");
          await loadAllData();
        } catch (err) {
          handleRequestError(err);
        }
        return;
      }

      const editWh = e.target.closest("[data-edit-webhook]");
      if (editWh) {
        const found = state.webhooks.find((w) => w.id === editWh.dataset.editWebhook);
        if (found) openWebhookModal(found);
        return;
      }

      const delWh = e.target.closest("[data-delete-webhook]");
      if (delWh) {
        if (!window.confirm("Bạn có chắc muốn xóa webhook này?")) return;
        try {
          await apiFetch(`/webhooks/${delWh.dataset.deleteWebhook}`, { method: "DELETE" });
          showToast("Đã xóa webhook", "success");
          await loadAllData();
        } catch (err) {
          handleRequestError(err);
        }
        return;
      }

      const delJob = e.target.closest("[data-delete-job]");
      if (delJob) {
        if (!window.confirm("Xóa job và toàn bộ logs liên quan?")) return;
        try {
          await apiFetch(`/jobs/${delJob.dataset.deleteJob}`, { method: "DELETE" });
          showToast("Đã xóa job", "success");
          await loadJobs();
        } catch (err) {
          handleRequestError(err);
        }
      }
    });

    // Header & Sidebar mobile
    document.getElementById("btn-toggle-sidebar")?.addEventListener("click", () => {
      document.getElementById("sidebar")?.classList.toggle("open");
      document.getElementById("sidebar-backdrop")?.classList.toggle("open");
    });
    document.getElementById("sidebar-backdrop")?.addEventListener("click", closeSidebarMobile);
    document.getElementById("btn-refresh")?.addEventListener("click", async () => {
      try {
        await loadAllData();
        showToast("Đã làm mới dữ liệu");
      } catch (err) {
        handleRequestError(err);
      }
    });

    // Modal close
    document.getElementById("modal-close")?.addEventListener("click", closeModal);
    document.getElementById("modal-overlay")?.addEventListener("click", (e) => {
      if (e.target.id === "modal-overlay") closeModal();
    });
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape") closeModal();
    });

    // Create buttons
    document.getElementById("btn-new-provider")?.addEventListener("click", () => openProviderModal(null));
    document.getElementById("btn-new-config")?.addEventListener("click", () => openConfigModal(null));
    document.getElementById("btn-preview-catalog")?.addEventListener("click", openCatalogPreviewModal);
    document.getElementById("btn-new-webhook")?.addEventListener("click", () => openWebhookModal(null));

    // Filters
    document.getElementById("filter-provider-type")?.addEventListener("change", renderProviders);
    document.getElementById("filter-provider-active")?.addEventListener("change", renderProviders);
    document.getElementById("filter-config-service")?.addEventListener("change", renderConfigs);
    document.getElementById("filter-config-active")?.addEventListener("change", renderConfigs);
    document.getElementById("filter-webhook-service")?.addEventListener("change", renderWebhooks);
    document.getElementById("filter-webhook-active")?.addEventListener("change", renderWebhooks);

    document.getElementById("btn-apply-job-filter")?.addEventListener("click", () => {
      state.jobs.offset = 0;
      loadJobs().catch(handleRequestError);
    });
    document.getElementById("btn-jobs-prev")?.addEventListener("click", () => {
      state.jobs.offset = Math.max(0, state.jobs.offset - state.jobs.limit);
      loadJobs().catch(handleRequestError);
    });
    document.getElementById("btn-jobs-next")?.addEventListener("click", () => {
      state.jobs.offset += state.jobs.limit;
      loadJobs().catch(handleRequestError);
    });
    document.getElementById("chk-auto-refresh")?.addEventListener("change", (e) => {
      if (state.autoRefreshTimer) {
        window.clearInterval(state.autoRefreshTimer);
        state.autoRefreshTimer = null;
      }
      if (e.target.checked) {
        state.autoRefreshTimer = window.setInterval(() => {
          if (state.apiKey) loadJobs().catch(handleRequestError);
        }, 5000);
      }
    });

    // Playground mode toggle & submit
    document.getElementById("run-service-code")?.addEventListener("change", syncRunConfigs);
    document.getElementById("run-input-mode")?.addEventListener("change", (e) => {
      const mode = e.target.value;
      document.getElementById("run-input-file-upload-row").classList.toggle("hidden", mode !== "file_upload");
      document.getElementById("run-input-url-row").classList.toggle("hidden", mode !== "file_url");
      document.getElementById("run-input-json-row").classList.toggle("hidden", mode !== "raw_json");
    });
    document.getElementById("btn-submit-async-job")?.addEventListener("click", () => submitServiceRun("async"));
    document.getElementById("btn-submit-sync-job")?.addEventListener("click", () => submitServiceRun("sync"));
  }

  /* ---------- Init ---------- */
  async function init() {
    syncDynamicYear();
    bindEvents();

    if (!state.apiKey) {
      showLoginScreen();
      return;
    }

    try {
      await loadAllData();
      showAppShell();
    } catch (err) {
      saveStoredKey("", false);
      showLoginScreen(err?.status === 401 ? "" : err?.message || "");
    }
  }

  document.addEventListener("DOMContentLoaded", init);
})();
