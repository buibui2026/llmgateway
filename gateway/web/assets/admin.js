"use strict";

const elements = {
  message: document.getElementById("message"),
  loginPanel: document.getElementById("login-panel"),
  loginForm: document.getElementById("login-form"),
  loginButton: document.getElementById("login-button"),
  dashboard: document.getElementById("dashboard"),
  accountId: document.getElementById("account-id"),
  roleLabel: document.getElementById("role-label"),
  logoutButton: document.getElementById("logout-button"),
  keyForm: document.getElementById("key-form"),
  keyName: document.getElementById("key-name"),
  keyModel: document.getElementById("key-model"),
  keyCreateButton: document.getElementById("key-create-button"),
  keyStatus: document.getElementById("key-status"),
  keysRefreshButton: document.getElementById("keys-refresh-button"),
  keysList: document.getElementById("keys-list"),
  newKeyPanel: document.getElementById("new-key-panel"),
  newKeyValue: document.getElementById("new-key-value"),
  copyKeyButton: document.getElementById("copy-key-button"),
  hideKeyButton: document.getElementById("hide-key-button"),
  billingRefreshButton: document.getElementById("billing-refresh-button"),
  confirmedAmount: document.getElementById("confirmed-amount"),
  pendingCount: document.getElementById("pending-count"),
  usageStatus: document.getElementById("usage-status"),
  usageBuckets: document.getElementById("usage-buckets"),
  requestKeyFilter: document.getElementById("request-key-filter"),
  requestsStatus: document.getElementById("requests-status"),
  requestsList: document.getElementById("requests-list"),
  requestsPreviousButton: document.getElementById("requests-previous-button"),
  requestsNextButton: document.getElementById("requests-next-button"),
  requestsPageLabel: document.getElementById("requests-page-label"),
  requestDetail: document.getElementById("request-detail"),
  refreshButton: document.getElementById("refresh-button"),
  alertsList: document.getElementById("alerts-list"),
  previousButton: document.getElementById("previous-button"),
  nextButton: document.getElementById("next-button"),
  pageLabel: document.getElementById("page-label"),
};

const state = {
  session: null, keys: [], keySubmission: null,
  requestPage: 0, requestCursors: [null], requestNextCursor: null, loadingRequests: false,
  page: 0, cursors: [null], nextCursor: null, loading: false,
};
const roles = { user: "账户用户", tenant_admin: "租户管理员", platform_admin: "平台管理员" };
const scopes = { tenant: "租户预算", account: "账户预算", key: "Key 预算" };

function message(text, type = "info") {
  elements.message.textContent = text;
  elements.message.dataset.type = type;
}

function sectionMessage(element, text, type = "info") {
  element.textContent = text;
  element.dataset.type = type;
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    credentials: "same-origin",
    cache: "no-store",
    ...options,
    headers: { Accept: "application/json", ...options.headers },
  });
  if (response.status === 204) return null;
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const error = new Error(payload?.error?.message || `请求失败 (${response.status})`);
    error.status = response.status;
    throw error;
  }
  return payload;
}

function showLogin(text = "请登录后使用网关控制台。") {
  state.session = null;
  state.keys = [];
  state.keySubmission = null;
  state.requestPage = 0;
  state.requestCursors = [null];
  state.requestNextCursor = null;
  state.page = 0;
  state.cursors = [null];
  state.nextCursor = null;
  elements.loginPanel.hidden = false;
  elements.dashboard.hidden = true;
  elements.keysList.replaceChildren();
  elements.keyModel.replaceChildren();
  elements.requestKeyFilter.replaceChildren();
  elements.keyName.value = "";
  elements.usageBuckets.replaceChildren();
  elements.requestsList.replaceChildren();
  elements.requestDetail.hidden = true;
  elements.requestDetail.replaceChildren();
  elements.confirmedAmount.textContent = "—";
  elements.pendingCount.textContent = "—";
  hideSecret();
  elements.alertsList.replaceChildren();
  elements.loginForm.elements.password.value = "";
  message(text);
}

function showDashboard(identity) {
  state.session = identity;
  state.keys = [];
  state.requestPage = 0;
  state.requestCursors = [null];
  state.requestNextCursor = null;
  state.page = 0;
  state.cursors = [null];
  elements.loginPanel.hidden = true;
  elements.dashboard.hidden = false;
  elements.accountId.textContent = identity.account_id;
  elements.roleLabel.textContent = roles[identity.role] || identity.role;
  hideSecret();
  message("");
}

function hideSecret() {
  elements.newKeyValue.textContent = "";
  elements.newKeyPanel.hidden = true;
}

function formatDate(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("zh-CN", {
    dateStyle: "medium", timeStyle: "short",
  }).format(date);
}

function addText(parent, tag, className, value) {
  const node = document.createElement(tag);
  node.className = className;
  node.textContent = value;
  parent.append(node);
  return node;
}

function keyLabel(keyId) {
  const key = state.keys.find((item) => item.id === keyId);
  return key ? `${key.name} (${key.prefix})` : keyId;
}

function renderKeys() {
  const selectedFilter = elements.requestKeyFilter.value;
  elements.keysList.replaceChildren();
  elements.keyModel.replaceChildren();
  elements.requestKeyFilter.replaceChildren();
  const all = document.createElement("option");
  all.value = "";
  all.textContent = "全部 Key";
  elements.requestKeyFilter.append(all);
  const prompt = document.createElement("option");
  prompt.value = "";
  prompt.textContent = "选择授权模型";
  elements.keyModel.append(prompt);
  const aliases = new Set();
  for (const key of state.keys) {
    const row = document.createElement("div");
    row.className = "key-row";
    addText(row, "strong", "", key.name);
    addText(row, "small", "", `${key.prefix}… · ${key.status} · ${key.id}`);
    addText(row, "small", "", `模型：${key.allowed_models.join("、") || "无"}`);
    elements.keysList.append(row);
    const option = document.createElement("option");
    option.value = key.id;
    option.textContent = keyLabel(key.id);
    elements.requestKeyFilter.append(option);
    if (key.status === "active") {
      for (const alias of key.allowed_models) aliases.add(alias);
    }
  }
  for (const alias of [...aliases].sort()) {
    const option = document.createElement("option");
    option.value = alias;
    option.textContent = alias;
    elements.keyModel.append(option);
  }
  elements.keyModel.disabled = aliases.size === 0;
  elements.keyCreateButton.disabled = aliases.size === 0;
  if (state.keys.length === 0) {
    addText(elements.keysList, "p", "section-note", "本账户暂无 Key；请联系管理员授予初始模型。 ");
  }
  if ([...elements.requestKeyFilter.options].some((option) => option.value === selectedFilter)) {
    elements.requestKeyFilter.value = selectedFilter;
  }
}

async function loadKeys(preserveStatus = false) {
  if (!state.session) return;
  sectionMessage(elements.keyStatus, "正在读取 Key…");
  elements.keysRefreshButton.disabled = true;
  try {
    const rows = [];
    let cursor = null;
    for (let page = 0; page < 20; page += 1) {
      const query = new URLSearchParams({ account_id: state.session.account_id, limit: "100" });
      if (cursor) query.set("cursor", cursor);
      const payload = await api(`/admin/v1/keys?${query}`);
      rows.push(...payload.data);
      cursor = payload.next_cursor;
      if (!cursor) break;
    }
    if (cursor) throw new Error("Key 数量超过页面读取上限");
    state.keys = rows;
    renderKeys();
    if (!preserveStatus) {
      sectionMessage(elements.keyStatus, rows.length ? "" : "暂无可继承的模型授权。");
    }
  } catch (error) {
    if (error.status === 401) showLogin("会话已结束，请重新登录。");
    else sectionMessage(elements.keyStatus, `读取 Key 失败：${error.message}`, "error");
  } finally {
    elements.keysRefreshButton.disabled = false;
  }
}

function renderBuckets(rows, currency) {
  elements.usageBuckets.replaceChildren();
  if (rows.length === 0) {
    addText(elements.usageBuckets, "p", "section-note", "暂无已确认的消费记录。");
    return;
  }
  for (const row of rows) {
    const item = document.createElement("div");
    item.className = "bucket-row";
    addText(item, "span", "",
      `${keyLabel(row.group_key)} · 输入 ${row.input_uncached} / 缓存读 ${row.input_cache_read} / 缓存写 ${row.input_cache_write} / 输出 ${row.output}`);
    addText(item, "strong", "", `${currency} ${row.confirmed_amount}`);
    elements.usageBuckets.append(item);
  }
}

async function loadUsage() {
  if (!state.session) return;
  sectionMessage(elements.usageStatus, "正在读取账本…");
  elements.billingRefreshButton.disabled = true;
  try {
    const summary = await api("/admin/v1/usage/summary?currency=CNY");
    elements.confirmedAmount.textContent = `${summary.currency} ${summary.confirmed_amount}`;
    elements.pendingCount.textContent = String(summary.pending_attempt_count);
    renderBuckets(summary.buckets, summary.currency);
    sectionMessage(elements.usageStatus, "");
  } catch (error) {
    if (error.status === 401) showLogin("会话已结束，请重新登录。");
    else sectionMessage(elements.usageStatus, `读取账本失败：${error.message}`, "error");
  } finally {
    elements.billingRefreshButton.disabled = false;
  }
}

function renderRequests(rows) {
  elements.requestsList.replaceChildren();
  if (rows.length === 0) {
    const empty = document.createElement("div");
    empty.className = "panel empty";
    empty.textContent = "当前筛选下没有请求记录。";
    elements.requestsList.append(empty);
    return;
  }
  for (const row of rows) {
    const card = document.createElement("article");
    card.className = "panel request-card";
    addText(card, "h3", "", row.request_id);
    addText(card, "p", "", `${formatDate(row.created_at)} · ${row.model_alias} · ${row.status}`);
    addText(card, "p", "", `Key：${keyLabel(row.key_id)}`);
    const amounts = row.attempts.map((attempt) =>
      `${attempt.usage_status} ${attempt.currency || ""} ${attempt.billable_amount ?? "待核对"}`);
    addText(card, "p", "", `尝试：${amounts.join("；") || "无"}`);
    const button = addText(card, "button", "button text-button", "查看请求详情");
    button.type = "button";
    button.addEventListener("click", () => showRequestDetail(row.request_id));
    elements.requestsList.append(card);
  }
}

async function showRequestDetail(requestId) {
  if (!state.session) return;
  sectionMessage(elements.requestsStatus, "正在读取请求详情…");
  try {
    const row = await api(`/admin/v1/requests/${encodeURIComponent(requestId)}`);
    elements.requestDetail.replaceChildren();
    addText(elements.requestDetail, "h3", "", `请求 ${row.request_id}`);
    addText(elements.requestDetail, "p", "", `${row.model_alias} · ${row.status} · ${formatDate(row.created_at)}`);
    addText(elements.requestDetail, "p", "", `Key：${keyLabel(row.key_id)}`);
    for (const attempt of row.attempts) {
      const detail = document.createElement("div");
      detail.className = "key-row";
      addText(detail, "strong", "", `尝试 ${attempt.attempt_id}`);
      addText(detail, "p", "", `${attempt.status} · 用量 ${attempt.usage_status} · ${attempt.currency || ""} ${attempt.billable_amount ?? "待核对"}`);
      addText(detail, "p", "", `价格版本：${attempt.price_version || "无"}`);
      addText(detail, "p", "", `usage：${attempt.usage ? JSON.stringify(attempt.usage) : "待核对"}`);
      elements.requestDetail.append(detail);
    }
    const close = addText(elements.requestDetail, "button", "button secondary", "关闭详情");
    close.type = "button";
    close.addEventListener("click", () => {
      elements.requestDetail.hidden = true;
      elements.requestDetail.replaceChildren();
    });
    elements.requestDetail.hidden = false;
    sectionMessage(elements.requestsStatus, "");
  } catch (error) {
    if (error.status === 401) showLogin("会话已结束，请重新登录。");
    else sectionMessage(elements.requestsStatus, `读取详情失败：${error.message}`, "error");
  }
}

async function loadRequests() {
  if (!state.session || state.loadingRequests) return;
  state.loadingRequests = true;
  elements.requestsList.setAttribute("aria-busy", "true");
  elements.requestsPreviousButton.disabled = true;
  elements.requestsNextButton.disabled = true;
  sectionMessage(elements.requestsStatus, "正在读取请求…");
  try {
    const query = new URLSearchParams({ limit: "20" });
    const cursor = state.requestCursors[state.requestPage];
    if (cursor) query.set("cursor", cursor);
    if (elements.requestKeyFilter.value) query.set("key_id", elements.requestKeyFilter.value);
    const payload = await api(`/admin/v1/requests?${query}`);
    renderRequests(payload.data);
    state.requestNextCursor = payload.next_cursor;
    elements.requestsPageLabel.textContent = `第 ${state.requestPage + 1} 页`;
    sectionMessage(elements.requestsStatus, "");
  } catch (error) {
    if (error.status === 401) showLogin("会话已结束，请重新登录。");
    else sectionMessage(elements.requestsStatus, `读取请求失败：${error.message}`, "error");
  } finally {
    state.loadingRequests = false;
    elements.requestsList.setAttribute("aria-busy", "false");
    elements.requestsPreviousButton.disabled = !state.session || state.requestPage === 0;
    elements.requestsNextButton.disabled = !state.session || !state.requestNextCursor;
  }
}

async function loadDashboardData() {
  await loadKeys();
  if (!state.session) return;
  await Promise.all([loadUsage(), loadRequests(), loadPage()]);
}

function renderAlerts(rows) {
  elements.alertsList.replaceChildren();
  if (rows.length === 0) {
    const empty = document.createElement("div");
    empty.className = "panel empty";
    empty.textContent = "当前范围内没有预算阈值告警。";
    elements.alertsList.append(empty);
    return;
  }
  for (const alert of rows) {
    const card = document.createElement("article");
    card.className = "panel alert-card";
    const top = document.createElement("div");
    top.className = "alert-top";
    const heading = document.createElement("div");
    addText(heading, "h3", "alert-type", scopes[alert.scope_type] || "预算告警");
    addText(heading, "span", "alert-id", alert.scope_id);
    top.append(heading);
    addText(top, "time", "alert-time", formatDate(alert.created_at))
      .dateTime = alert.created_at;
    card.append(top);
    const period = `${formatDate(alert.period_start)} 至 ${formatDate(alert.period_end)}`;
    if ("limit" in alert) {
      addText(card, "p", "alert-detail",
        `账期 ${period} · ${alert.currency} 限额 ${alert.limit} · 已用 ${alert.spent} · 在途 ${alert.held} · 本次预留 ${alert.requested}`);
    } else {
      addText(card, "p", "alert-detail", `账期 ${period} · 租户预算达到阈值，金额仅管理员可见。`);
    }
    elements.alertsList.append(card);
  }
}

async function loadPage() {
  if (!state.session || state.loading) return;
  state.loading = true;
  elements.alertsList.setAttribute("aria-busy", "true");
  elements.refreshButton.disabled = true;
  elements.previousButton.disabled = true;
  elements.nextButton.disabled = true;
  try {
    const cursor = state.cursors[state.page];
    const query = new URLSearchParams({ limit: "20" });
    if (cursor) query.set("cursor", cursor);
    const payload = await api(`/admin/v1/budget-alerts?${query}`);
    renderAlerts(payload.data);
    state.nextCursor = payload.next_cursor;
    elements.pageLabel.textContent = `第 ${state.page + 1} 页`;
    message("");
  } catch (error) {
    if (error.status === 401) showLogin("会话已结束，请重新登录。");
    else message(`读取提醒失败：${error.message}`, "error");
  } finally {
    state.loading = false;
    elements.alertsList.setAttribute("aria-busy", "false");
    elements.refreshButton.disabled = false;
    elements.previousButton.disabled = !state.session || state.page === 0;
    elements.nextButton.disabled = !state.session || !state.nextCursor;
  }
}

elements.loginForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  elements.loginButton.disabled = true;
  message("正在登录…");
  try {
    const form = elements.loginForm.elements;
    const identity = await api("/admin/v1/session", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ username: form.username.value.trim(), password: form.password.value }),
    });
    elements.loginForm.reset();
    showDashboard(identity);
    await loadDashboardData();
  } catch (error) {
    elements.loginForm.elements.password.value = "";
    message(`登录失败：${error.message}`, "error");
  } finally {
    elements.loginButton.disabled = false;
  }
});

elements.keyForm.addEventListener("submit", async (event) => {
  event.preventDefault();
  if (!state.session) return;
  const name = elements.keyName.value.trim();
  const alias = elements.keyModel.value;
  if (!name || !alias) {
    sectionMessage(elements.keyStatus, "请填写名称并选择授权模型。", "error");
    return;
  }
  const fingerprint = JSON.stringify({ name, alias });
  if (!state.keySubmission || state.keySubmission.fingerprint !== fingerprint) {
    state.keySubmission = { fingerprint, idempotencyKey: crypto.randomUUID() };
  }
  elements.keyCreateButton.disabled = true;
  sectionMessage(elements.keyStatus, "正在签发 Key…");
  try {
    const created = await api("/admin/v1/keys", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": state.session.csrf_token,
        "Idempotency-Key": state.keySubmission.idempotencyKey,
      },
      body: JSON.stringify({ name, allowed_models: [alias] }),
    });
    state.keySubmission = null;
    hideSecret();
    if (created.key) {
      elements.newKeyValue.textContent = created.key;
      elements.newKeyPanel.hidden = false;
      sectionMessage(elements.keyStatus, `已签发 ${created.id}。请立即保存明文 Key。`);
    } else {
      sectionMessage(elements.keyStatus,
        "创建请求已完成，但明文仅在首次响应中返回。请使用新名称重新签发。", "error");
    }
    elements.keyForm.reset();
    await loadKeys(true);
  } catch (error) {
    if (error.status === 401) showLogin("会话已结束，请重新登录。");
    else sectionMessage(elements.keyStatus, `签发失败：${error.message}`, "error");
  } finally {
    elements.keyCreateButton.disabled = !state.session || elements.keyModel.disabled;
  }
});

elements.keysRefreshButton.addEventListener("click", async () => {
  await loadKeys();
  state.requestPage = 0;
  state.requestCursors = [null];
  await loadRequests();
});

elements.copyKeyButton.addEventListener("click", async () => {
  if (elements.newKeyPanel.hidden) return;
  try {
    await navigator.clipboard.writeText(elements.newKeyValue.textContent);
    sectionMessage(elements.keyStatus, "Key 已复制。请保存在本机安全位置。");
  } catch (_error) {
    sectionMessage(elements.keyStatus, "复制失败，请手动保存页面中显示的 Key。", "error");
  }
});

elements.hideKeyButton.addEventListener("click", hideSecret);

elements.billingRefreshButton.addEventListener("click", async () => {
  state.requestPage = 0;
  state.requestCursors = [null];
  await Promise.all([loadUsage(), loadRequests()]);
});

elements.requestKeyFilter.addEventListener("change", () => {
  state.requestPage = 0;
  state.requestCursors = [null];
  elements.requestDetail.hidden = true;
  elements.requestDetail.replaceChildren();
  loadRequests();
});

elements.requestsPreviousButton.addEventListener("click", () => {
  if (state.requestPage > 0) {
    state.requestPage -= 1;
    loadRequests();
  }
});

elements.requestsNextButton.addEventListener("click", () => {
  if (state.requestNextCursor) {
    state.requestPage += 1;
    state.requestCursors[state.requestPage] = state.requestNextCursor;
    loadRequests();
  }
});

elements.logoutButton.addEventListener("click", async () => {
  if (!state.session) return;
  elements.logoutButton.disabled = true;
  try {
    await api("/admin/v1/session", {
      method: "DELETE", headers: { "X-CSRF-Token": state.session.csrf_token },
    });
    showLogin("已退出管理会话。");
  } catch (error) {
    if (error.status === 401) showLogin("会话已结束，请重新登录。");
    else message(`退出失败：${error.message}`, "error");
  } finally {
    elements.logoutButton.disabled = false;
  }
});

elements.refreshButton.addEventListener("click", () => {
  state.page = 0;
  state.cursors = [null];
  loadPage();
});

elements.previousButton.addEventListener("click", () => {
  if (state.page > 0) {
    state.page -= 1;
    loadPage();
  }
});

elements.nextButton.addEventListener("click", () => {
  if (state.nextCursor) {
    state.page += 1;
    state.cursors[state.page] = state.nextCursor;
    loadPage();
  }
});

setInterval(() => {
  if (state.session && state.page === 0 && document.visibilityState === "visible") loadPage();
}, 30000);

(async () => {
  message("正在检查管理会话…");
  try {
    showDashboard(await api("/admin/v1/session"));
    await loadDashboardData();
  } catch (error) {
    showLogin(error.status === 401 ? "请登录后使用网关控制台。" :
      `管理服务暂不可用：${error.message}`);
  }
})();
