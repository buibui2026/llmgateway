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
  refreshButton: document.getElementById("refresh-button"),
  alertsList: document.getElementById("alerts-list"),
  previousButton: document.getElementById("previous-button"),
  nextButton: document.getElementById("next-button"),
  pageLabel: document.getElementById("page-label"),
};

const state = { session: null, page: 0, cursors: [null], nextCursor: null, loading: false };
const roles = { user: "账户用户", tenant_admin: "租户管理员", platform_admin: "平台管理员" };
const scopes = { tenant: "租户预算", account: "账户预算", key: "Key 预算" };

function message(text, type = "info") {
  elements.message.textContent = text;
  elements.message.dataset.type = type;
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

function showLogin(text = "请登录后查看预算提醒。") {
  state.session = null;
  state.page = 0;
  state.cursors = [null];
  state.nextCursor = null;
  elements.loginPanel.hidden = false;
  elements.dashboard.hidden = true;
  elements.alertsList.replaceChildren();
  elements.loginForm.elements.password.value = "";
  message(text);
}

function showDashboard(identity) {
  state.session = identity;
  state.page = 0;
  state.cursors = [null];
  elements.loginPanel.hidden = true;
  elements.dashboard.hidden = false;
  elements.accountId.textContent = identity.account_id;
  elements.roleLabel.textContent = roles[identity.role] || identity.role;
  message("");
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
    await loadPage();
  } catch (error) {
    elements.loginForm.elements.password.value = "";
    message(`登录失败：${error.message}`, "error");
  } finally {
    elements.loginButton.disabled = false;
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
    await loadPage();
  } catch (error) {
    showLogin(error.status === 401 ? "请登录后查看预算提醒。" :
      `管理服务暂不可用：${error.message}`);
  }
})();
