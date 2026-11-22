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

    populateSelect(document.getElementById("qm-service-code"), services, {
      emptyLabel: services.length ? null : "(Chưa có dịch vụ)",
    });
    populateSelect(
      document.getElementById("qm-provider-id"),
      state.providers.map((p) => ({
        value: p.id,
        label: `${p.name} (${p.code})${p.is_active ? "" : " [tắt]"}`,
      })),
      { emptyLabel: state.providers.length ? null : "(Chưa có provider)" }
    );
    syncQuickModelConfigs();

    populateSelect(document.getElementById("run-service-code"), services, {
      emptyLabel: services.length ? null : "(Chưa có dịch vụ)",
    });
    syncRunConfigs();
  }

  function syncQuickModelConfigs() {
    const svc = document.getElementById("qm-service-code")?.value || "";
    const cfgSelect = document.getElementById("qm-config-code");
    const matching = state.configs.filter((c) => c.service_code === svc);
    populateSelect(
      cfgSelect,
      matching.map((c) => ({
        value: c.code,
        label: `${c.code}${c.is_default ? " (mặc định)" : ""} — ${c.model}`,
      })),
      { emptyLabel: "Mặc định" }
    );

    const selectedCode = cfgSelect?.value || "";
    const activeCfg =
      matching.find((c) => c.code === selectedCode) || matching.find((c) => c.is_default) || matching[0];
    if (activeCfg) {
      const provSel = document.getElementById("qm-provider-id");
      const modelInput = document.getElementById("qm-model");
      const thinkInput = document.getElementById("qm-thinking");
      if (provSel && Array.from(provSel.options).some((o) => o.value === activeCfg.provider_id)) {
        provSel.value = activeCfg.provider_id;
      }
      if (modelInput) modelInput.value = activeCfg.model || "";
      if (thinkInput) thinkInput.value = activeCfg.default_thinking || "";
    }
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
      recentBody.innerHTML = `<tr><td colspan="5" class="empty-row">Chưa có job nào.</td></tr>`;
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
          <button type="button" class="btn btn-outline btn-sm" data-job-detail="${escapeHtml(job.id)}">Chi tiết</button>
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
      tbody.innerHTML = `<tr><td colspan="7" class="empty-row">Không có provider nào.</td></tr>`;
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
              ? `<code>${escapeHtml(p.key_hint)}</code>`
              : '<span class="badge badge-warn">Chưa có key</span>'
          }
        </td>
        <td>${boolBadge(p.is_active)}</td>
        <td class="col-actions">
          <div class="cell-actions">
            <button type="button" class="btn btn-outline btn-sm" data-edit-provider="${escapeHtml(p.id)}">Sửa</button>
            <button type="button" class="btn btn-danger btn-sm" data-delete-provider="${escapeHtml(p.id)}">Xóa</button>
          </div>
        </td>
      </tr>`
      )
      .join("");
  }

  function openProviderModal(existing = null) {
    const isEdit = Boolean(existing);
    const providerTypes = knownProviderTypes();
    openModal({
      title: isEdit ? `Cập nhật Provider: ${existing.code}` : "Thêm nhà cung cấp AI",
      bodyHtml: `
        <form id="provider-form" class="form-stack" style="padding:0">
          <div class="form-row">
            <label class="field">
              <span>Mã (code)</span>
              <input type="text" id="pf-code" value="${escapeHtml(existing?.code || "")}" ${isEdit ? "disabled" : "required"} placeholder="VD: gemini, openrouter" />
            </label>
            <label class="field">
              <span>Tên hiển thị</span>
              <input type="text" id="pf-name" value="${escapeHtml(existing?.name || "")}" required />
            </label>
          </div>
          <div class="form-row">
            <label class="field">
              <span>Loại provider</span>
              <input type="text" id="pf-type" list="provider-type-options" value="${escapeHtml(existing?.provider_type || providerTypes[0] || "")}" required />
              <datalist id="provider-type-options">
                ${providerTypes.map((t) => `<option value="${escapeHtml(t)}"></option>`).join("")}
              </datalist>
            </label>
            <label class="field">
              <span>Base URL</span>
              <input type="text" id="pf-base-url" value="${escapeHtml(existing?.base_url || "")}" placeholder="https://..." />
            </label>
          </div>
          <label class="field">
            <span>API Key ${isEdit ? "(để trống nếu giữ nguyên)" : ""}</span>
            <input type="password" id="pf-api-key" placeholder="Nhập API Key" autocomplete="new-password" />
          </label>
          ${
            isEdit && existing.has_api_key
              ? `<label class="checkbox-inline"><input type="checkbox" id="pf-clear-key" /><span>Xóa API Key đang lưu</span></label>`
              : ""
          }
          <label class="field">
            <span>Extra Config (JSON)</span>
            <textarea id="pf-extra-config" rows="4">${escapeHtml(JSON.stringify(existing?.extra_config || {}, null, 2))}</textarea>
          </label>
          <label class="checkbox-inline">
            <input type="checkbox" id="pf-active" ${existing ? (existing.is_active ? "checked" : "") : "checked"} />
            <span>Kích hoạt</span>
          </label>
        </form>
      `,
      footerHtml: `
        <button type="button" class="btn btn-secondary btn-sm" id="pf-cancel">Hủy</button>
        <button type="submit" form="provider-form" class="btn btn-primary btn-sm">${isEdit ? "Lưu thay đổi" : "Tạo mới"}</button>
      `,
      onMount: () => {
        document.getElementById("pf-cancel")?.addEventListener("click", closeModal);
        document.getElementById("provider-form")?.addEventListener("submit", async (e) => {
          e.preventDefault();
          let extraConfig = {};
          try {
            extraConfig = JSON.parse(document.getElementById("pf-extra-config").value.trim() || "{}");
          } catch {
            showToast("Extra Config không phải JSON hợp lệ", "error");
            return;
          }

          const rawKey = document.getElementById("pf-api-key").value;
          const clearKey = document.getElementById("pf-clear-key")?.checked || false;

          try {
            if (isEdit) {
              const payload = {
                name: document.getElementById("pf-name").value.trim(),
                provider_type: document.getElementById("pf-type").value.trim(),
                base_url: document.getElementById("pf-base-url").value.trim() || null,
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
                provider_type: document.getElementById("pf-type").value.trim(),
                base_url: document.getElementById("pf-base-url").value.trim() || null,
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
      tbody.innerHTML = `<tr><td colspan="7" class="empty-row">Không có cấu hình nào.</td></tr>`;
      return;
    }

    tbody.innerHTML = list
      .map(
        (c) => `
      <tr>
        <td>
          <strong>${escapeHtml(c.service_code)}</strong> / <code>${escapeHtml(c.code)}</code>
          ${c.is_default ? '<span class="badge badge-info" style="margin-left:4px">Mặc định</span>' : ""}
        </td>
        <td>${escapeHtml(c.name)}</td>
        <td><code>${escapeHtml(c.pipeline_type)}</code></td>
        <td>
          ${
            c.provider
              ? `${escapeHtml(c.provider.name)} <span class="cell-sub">${escapeHtml(c.provider.code)}</span>`
              : `<code>${escapeHtml(c.provider_id)}</code>`
          }
        </td>
        <td>
          <code>${escapeHtml(c.model)}</code>
          <span class="cell-sub">thinking: ${escapeHtml(c.default_thinking || "mặc định")}</span>
        </td>
        <td>${boolBadge(c.is_active)}</td>
        <td class="col-actions">
          <div class="cell-actions">
            ${
              !c.is_default
                ? `<button type="button" class="btn btn-outline btn-sm" data-default-config="${escapeHtml(c.id)}">Đặt mặc định</button>`
                : ""
            }
            <button type="button" class="btn btn-outline btn-sm" data-edit-config="${escapeHtml(c.id)}">Sửa</button>
            <button type="button" class="btn btn-danger btn-sm" data-delete-config="${escapeHtml(c.id)}">Xóa</button>
          </div>
        </td>
      </tr>`
      )
      .join("");
  }

  function openConfigModal(existing = null) {
    const isEdit = Boolean(existing);
    const services = knownServiceCodes();
    const pipelines = knownPipelineTypes();

    openModal({
      title: isEdit ? `Sửa cấu hình: ${existing.service_code}/${existing.code}` : "Thêm cấu hình dịch vụ",
      wide: true,
      bodyHtml: `
        <form id="config-form" class="form-stack" style="padding:0">
          <div class="form-row">
            <label class="field">
              <span>Dịch vụ</span>
              <input type="text" id="cf-service-code" list="service-code-options" value="${escapeHtml(existing?.service_code || services[0] || "")}" ${isEdit ? "disabled" : "required"} />
              <datalist id="service-code-options">
                ${services.map((s) => `<option value="${escapeHtml(s)}"></option>`).join("")}
              </datalist>
            </label>
            <label class="field">
              <span>Mã preset</span>
              <input type="text" id="cf-code" value="${escapeHtml(existing?.code || "")}" ${isEdit ? "disabled" : "required"} />
            </label>
          </div>
          <div class="form-row">
            <label class="field">
              <span>Tên hiển thị</span>
              <input type="text" id="cf-name" value="${escapeHtml(existing?.name || "")}" required />
            </label>
            <label class="field">
              <span>Pipeline Type</span>
              <input type="text" id="cf-pipeline" list="pipeline-options" value="${escapeHtml(existing?.pipeline_type || pipelines[0] || "")}" required />
              <datalist id="pipeline-options">
                ${pipelines.map((p) => `<option value="${escapeHtml(p)}"></option>`).join("")}
              </datalist>
            </label>
          </div>
          <div class="form-row">
            <label class="field">
              <span>Provider</span>
              <select id="cf-provider-id" required>
                ${state.providers
                  .map(
                    (p) =>
                      `<option value="${escapeHtml(p.id)}" ${existing?.provider_id === p.id ? "selected" : ""}>${escapeHtml(p.name)} (${escapeHtml(p.code)})</option>`
                  )
                  .join("")}
              </select>
            </label>
            <label class="field">
              <span>Model</span>
              <input type="text" id="cf-model" value="${escapeHtml(existing?.model || "")}" required />
            </label>
          </div>
          <div class="form-row">
            <label class="field">
              <span>Thinking mặc định</span>
              <input type="text" id="cf-thinking" value="${escapeHtml(existing?.default_thinking || "")}" placeholder="minimal / low / medium / high / 0" />
            </label>
            <div class="field" style="justify-content:flex-end;gap:8px">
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
          <label class="field">
            <span>Config (JSON)</span>
            <textarea id="cf-config" rows="8">${escapeHtml(JSON.stringify(existing?.config || {}, null, 2))}</textarea>
          </label>
        </form>
      `,
      footerHtml: `
        <button type="button" class="btn btn-secondary btn-sm" id="cf-cancel">Hủy</button>
        <button type="submit" form="config-form" class="btn btn-primary btn-sm">${isEdit ? "Lưu thay đổi" : "Tạo cấu hình"}</button>
      `,
      onMount: () => {
        document.getElementById("cf-cancel")?.addEventListener("click", closeModal);
        document.getElementById("config-form")?.addEventListener("submit", async (e) => {
          e.preventDefault();
          let cfgObj = {};
          try {
            cfgObj = JSON.parse(document.getElementById("cf-config").value.trim() || "{}");
          } catch {
            showToast("Trường Config không phải JSON hợp lệ", "error");
            return;
          }

          const basePayload = {
            name: document.getElementById("cf-name").value.trim(),
            pipeline_type: document.getElementById("cf-pipeline").value.trim(),
            provider_id: document.getElementById("cf-provider-id").value,
            model: document.getElementById("cf-model").value.trim(),
            default_thinking: document.getElementById("cf-thinking").value.trim() || null,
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
                  service_code: document.getElementById("cf-service-code").value.trim(),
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
      tbody.innerHTML = `<tr><td colspan="6" class="empty-row">Không có webhook nào.</td></tr>`;
      return;
    }

    tbody.innerHTML = list
      .map(
        (w) => `
      <tr>
        <td>${w.service_code ? `<code>${escapeHtml(w.service_code)}</code>` : '<span class="badge badge-info">Toàn cục</span>'}</td>
        <td><code>${escapeHtml(w.url)}</code></td>
        <td>${(w.events || []).map((ev) => `<span class="badge badge-muted" style="margin-right:4px">${escapeHtml(ev)}</span>`).join("")}</td>
        <td>${boolBadge(w.has_secret, "Đã cấu hình", "Không ký")}</td>
        <td>${boolBadge(w.is_active)}</td>
        <td class="col-actions">
          <div class="cell-actions">
            <button type="button" class="btn btn-outline btn-sm" data-edit-webhook="${escapeHtml(w.id)}">Sửa</button>
            <button type="button" class="btn btn-danger btn-sm" data-delete-webhook="${escapeHtml(w.id)}">Xóa</button>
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
    const services = knownServiceCodes();

    openModal({
      title: isEdit ? "Cập nhật Webhook" : "Thêm Webhook",
      bodyHtml: `
        <form id="webhook-form" class="form-stack" style="padding:0">
          <label class="field">
            <span>Phạm vi dịch vụ (để trống = toàn cục)</span>
            <input type="text" id="wf-service-code" list="wh-service-options" value="${escapeHtml(existing?.service_code || "")}" />
            <datalist id="wh-service-options">
              ${services.map((s) => `<option value="${escapeHtml(s)}"></option>`).join("")}
            </datalist>
          </label>
          <label class="field">
            <span>Callback URL</span>
            <input type="url" id="wf-url" value="${escapeHtml(existing?.url || "")}" required placeholder="https://..." />
          </label>
          <label class="field">
            <span>Secret HMAC-SHA256 ${isEdit ? "(để trống nếu giữ nguyên)" : ""}</span>
            <input type="password" id="wf-secret" placeholder="Nhập secret" autocomplete="new-password" />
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
        <button type="button" class="btn btn-secondary btn-sm" id="wf-cancel">Hủy</button>
        <button type="submit" form="webhook-form" class="btn btn-primary btn-sm">${isEdit ? "Lưu thay đổi" : "Tạo Webhook"}</button>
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
      tbody.innerHTML = `<tr><td colspan="9" class="empty-row">Chưa có job nào.</td></tr>`;
    } else {
      tbody.innerHTML = items
        .map(
          (j) => `
        <tr>
          <td>
            <code title="${escapeHtml(j.id)}">${escapeHtml(String(j.id).slice(0, 8))}…</code>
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
              <button type="button" class="btn btn-outline btn-sm" data-job-detail="${escapeHtml(j.id)}">Chi tiết</button>
              <button type="button" class="btn btn-danger btn-sm" data-delete-job="${escapeHtml(j.id)}">Xóa</button>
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
          : `<p style="margin:6px 0 0;color:var(--text-muted);font-size:13px">Chưa có log bước xử lý nào.</p>`;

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
              ? `<div><strong>Lỗi thực thi</strong><pre class="code-block" style="background:#450a0a;color:#fecaca">${escapeHtml(job.error)}</pre></div>`
              : ""
          }
          <div><strong>Nhật ký từng bước</strong>${logsHtml}</div>
          <div><strong>Input</strong><pre class="code-block">${escapeHtml(JSON.stringify(job.input, null, 2))}</pre></div>
          <div><strong>Config Snapshot</strong><pre class="code-block">${escapeHtml(JSON.stringify(job.config_snapshot, null, 2))}</pre></div>
          <div><strong>Output</strong><pre class="code-block">${escapeHtml(JSON.stringify(job.output, null, 2))}</pre></div>
        `,
        footerHtml: `<button type="button" class="btn btn-secondary btn-sm" id="jd-close">Đóng</button>`,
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
    } else if (mode === "file_path") {
      const fp = document.getElementById("run-file-path").value.trim();
      if (!fp) throw new Error("Vui lòng nhập đường dẫn tệp");
      inputObj = { file_path: fp };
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
    btnAsync.disabled = true;
    btnSync.disabled = true;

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
    document.getElementById("btn-toggle-key")?.addEventListener("click", (e) => {
      const input = document.getElementById("login-api-key");
      const show = input.type === "password";
      input.type = show ? "text" : "password";
      e.target.textContent = show ? "Ẩn" : "Hiện";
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

    // Quick Model form
    document.getElementById("qm-service-code")?.addEventListener("change", syncQuickModelConfigs);
    document.getElementById("qm-config-code")?.addEventListener("change", syncQuickModelConfigs);
    document.getElementById("quick-model-form")?.addEventListener("submit", async (e) => {
      e.preventDefault();
      const svc = document.getElementById("qm-service-code").value;
      const cfgCode = document.getElementById("qm-config-code").value;
      const payload = {
        provider_id: document.getElementById("qm-provider-id").value,
        model: document.getElementById("qm-model").value.trim(),
        default_thinking: document.getElementById("qm-thinking").value.trim() || null,
      };
      if (cfgCode) payload.config_code = cfgCode;
      try {
        await apiFetch(`/services/${encodeURIComponent(svc)}/model`, { method: "PATCH", body: payload });
        showToast("Đã cập nhật model", "success");
        await loadAllData();
      } catch (err) {
        handleRequestError(err);
      }
    });

    // Playground mode toggle & submit
    document.getElementById("run-service-code")?.addEventListener("change", syncRunConfigs);
    document.getElementById("run-input-mode")?.addEventListener("change", (e) => {
      const mode = e.target.value;
      document.getElementById("run-input-file-upload-row").classList.toggle("hidden", mode !== "file_upload");
      document.getElementById("run-input-url-row").classList.toggle("hidden", mode !== "file_url");
      document.getElementById("run-input-path-row").classList.toggle("hidden", mode !== "file_path");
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
