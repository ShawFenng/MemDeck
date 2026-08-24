"use strict";

const PALETTE = ["#ec4899", "#8b5cf6", "#f59e0b", "#10b981", "#3b82f6", "#ef4444", "#14b8a6", "#6366f1"];

const state = {
  page: 1, totalPages: 1, filter: "all", memories: [], selectedId: null,
  searchMode: false, searchTimer: null, config: null, dateFrom: "", dateTo: "",
};

function esc(s) {
  const d = document.createElement("div");
  d.textContent = s == null ? "" : String(s);
  return d.innerHTML.replace(/"/g, "&quot;").replace(/'/g, "&#39;");
}

function hashColor(name) {
  let h = 5381;
  for (let i = 0; i < name.length; i++) h = ((h << 5) + h + name.charCodeAt(i)) >>> 0;
  return PALETTE[h % PALETTE.length];
}

function fmtTime(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  return d.toLocaleString(undefined, { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
}

function categoryOf(mem) {
  return (state.config && mem.metadata && mem.metadata[state.config.category_key]) || "Other";
}

function toast(msg, type = "success") {
  const t = document.getElementById("toast");
  t.textContent = msg;
  t.className = "toast show " + type;
  setTimeout(() => t.classList.remove("show"), 2500);
}

async function jfetch(url, options) {
  const res = await fetch(url, options);
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const err = data.error || {};
    let msg = err.message || `HTTP ${res.status}`;
    if (err.detail) msg += ` — ${String(err.detail).slice(0, 200)}`;
    throw new Error(msg);
  }
  return data;
}

async function init() {
  let status;
  try {
    status = await jfetch("/api/setup/status");
  } catch (e) {
    toast("Cannot reach local server: " + e.message, "error");
    return;
  }
  if (status.needed) {
    renderSetup(status);
    return;
  }
  await enterApp();
}

function renderSetup(status) {
  const view = document.getElementById("setupView");
  view.hidden = false;
  const sel = document.getElementById("suBackend");
  sel.innerHTML = status.backends.map((b) => `<option value="${esc(b)}">${esc(b)}</option>`).join("");
  const p = status.prefilled || {};
  document.getElementById("suHost").value = p.host || "";
  document.getElementById("suUser").value = p.user_id || "";
  document.getElementById("suAgent").value = p.agent_id || "";
  document.getElementById("suCategoryKey").value = p.category_key || "category";

  function body() {
    return {
      backend: sel.value,
      host: document.getElementById("suHost").value.trim(),
      api_key: document.getElementById("suKey").value.trim(),
      user_id: document.getElementById("suUser").value.trim(),
      agent_id: document.getElementById("suAgent").value.trim(),
      category_key: document.getElementById("suCategoryKey").value.trim() || "category",
    };
  }
  function showMsg(text, ok) {
    const m = document.getElementById("suMsg");
    m.textContent = text;
    m.className = "setup-msg " + (ok ? "ok" : "err");
  }
  document.getElementById("suTestBtn").onclick = async () => {
    showMsg("Testing...", true);
    try {
      await jfetch("/api/setup/test", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body()) });
      showMsg("Connection OK", true);
    } catch (e) {
      showMsg("Failed: " + e.message, false);
    }
  };
  document.getElementById("suSaveBtn").onclick = async () => {
    try {
      await jfetch("/api/setup/complete", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body()) });
      view.hidden = true;
      await enterApp();
    } catch (e) {
      showMsg("Failed: " + e.message, false);
    }
  };
}

async function openSettings() {
  const view = document.getElementById("settingsView");
  const msg = document.getElementById("stMsg");
  let info;
  try {
    info = await jfetch("/api/settings");
  } catch (e) {
    toast("Cannot load settings: " + e.message, "error");
    return;
  }
  document.getElementById("stHost").value = info.host || "";
  document.getElementById("stCurrentKey").value = "";
  document.getElementById("stNewKey").value = "";
  const envPinned = info.api_key_source === "env";
  document.getElementById("stEnvHint").hidden = !envPinned;
  document.getElementById("stCurrentKey").disabled = envPinned;
  document.getElementById("stNewKey").disabled = envPinned;
  document.getElementById("stSaveBtn").disabled = envPinned;
  msg.textContent = "";
  msg.className = "setup-msg";
  view.hidden = false;
  document.getElementById("stCurrentKey").focus();
}

function closeSettings() {
  document.getElementById("settingsView").hidden = true;
}

async function saveApiKey() {
  const msg = document.getElementById("stMsg");
  const current = document.getElementById("stCurrentKey").value.trim();
  const next = document.getElementById("stNewKey").value.trim();
  if (!next) { msg.textContent = "New API key is required"; msg.className = "setup-msg err"; return; }
  if (!current) { msg.textContent = "Current API key is required"; msg.className = "setup-msg err"; return; }
  msg.textContent = "Updating...";
  msg.className = "setup-msg";
  try {
    await jfetch("/api/settings/api_key", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ current_api_key: current, new_api_key: next }),
    });
    closeSettings();
    toast("API key updated");
    state.config = await jfetch("/api/config");
    loadMemories();
  } catch (e) {
    msg.textContent = "Failed: " + e.message;
    msg.className = "setup-msg err";
  }
}

async function enterApp() {
  state.config = await jfetch("/api/config");
  document.getElementById("appView").hidden = false;
  document.getElementById("settingsBtn").addEventListener("click", openSettings);
  document.getElementById("stCancelBtn").addEventListener("click", closeSettings);
  document.getElementById("stSaveBtn").addEventListener("click", saveApiKey);
  document.getElementById("settingsView").addEventListener("click", (e) => {
    if (e.target === e.currentTarget) closeSettings();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !document.getElementById("settingsView").hidden) closeSettings();
  });

  const input = document.getElementById("searchInput");
  if (!state.config.capabilities.semantic_search) {
    input.disabled = true;
    input.placeholder = "Search not supported by this backend";
  } else {
    input.addEventListener("input", (e) => {
      clearTimeout(state.searchTimer);
      state.searchTimer = setTimeout(() => {
        const q = e.target.value.trim();
        if (q.length >= 2) { state.searchMode = true; doSearch(q); }
        else { state.searchMode = false; state.page = 1; loadMemories(); }
      }, 400);
    });
  }

  document.getElementById("dateFrom").addEventListener("change", (e) => { state.dateFrom = e.target.value; state.page = 1; loadMemories(); });
  document.getElementById("dateTo").addEventListener("change", (e) => { state.dateTo = e.target.value; state.page = 1; loadMemories(); });
  document.getElementById("dateClearBtn").addEventListener("click", () => {
    state.dateFrom = ""; state.dateTo = "";
    document.getElementById("dateFrom").value = "";
    document.getElementById("dateTo").value = "";
    document.querySelectorAll(".quick-btn").forEach((b) => b.classList.remove("active"));
    document.getElementById("dateClearBtn").disabled = true;
    state.page = 1; loadMemories();
  });
  document.querySelectorAll(".quick-btn").forEach((btn) =>
    btn.addEventListener("click", () => quickDate(btn.dataset.range, btn))
  );
  document.getElementById("prevBtn").addEventListener("click", () => { if (state.page > 1) { state.page--; loadMemories(); } });
  document.getElementById("nextBtn").addEventListener("click", () => { if (state.page < state.totalPages) { state.page++; loadMemories(); } });
  document.getElementById("newBtn").addEventListener("click", showNewMemory);
  document.getElementById("memoryList").addEventListener("click", (e) => {
    const card = e.target.closest(".memory-card");
    if (card) selectMemory(card.dataset.id);
  });
  document.getElementById("detailPanel").addEventListener("click", (e) => {
    const btn = e.target.closest("button[data-action]");
    if (!btn) return;
    if (btn.dataset.action === "save") saveMemory(btn.dataset.id);
    if (btn.dataset.action === "delete") deleteMemory(btn.dataset.id);
    if (btn.dataset.action === "create") createMemory();
  });

  loadMemories();
}

function quickDate(range, btn) {
  const today = new Date();
  const fmt = (d) => {
    const y = d.getFullYear();
    const m = String(d.getMonth() + 1).padStart(2, "0");
    const day = String(d.getDate()).padStart(2, "0");
    return `${y}-${m}-${day}`;
  };
  if (range === "today") { state.dateFrom = fmt(today); state.dateTo = fmt(today); }
  else if (range === "week") { const d = new Date(); d.setDate(d.getDate() - 6); state.dateFrom = fmt(d); state.dateTo = fmt(today); }
  else if (range === "month") { const d = new Date(); d.setDate(d.getDate() - 29); state.dateFrom = fmt(d); state.dateTo = fmt(today); }
  else { state.dateFrom = ""; state.dateTo = ""; }
  document.getElementById("dateFrom").value = state.dateFrom;
  document.getElementById("dateTo").value = state.dateTo;
  document.getElementById("dateClearBtn").disabled = !state.dateFrom && !state.dateTo;
  document.querySelectorAll(".quick-btn").forEach((b) => b.classList.remove("active"));
  if (btn) btn.classList.add("active");
  state.page = 1;
  loadMemories();
}

async function loadMemories() {
  const listEl = document.getElementById("memoryList");
  listEl.innerHTML = '<div class="loading"><span class="spinner"></span>Loading...</div>';
  try {
    const params = new URLSearchParams({ page: state.page, page_size: 50 });
    if (state.config.user_id) params.set("user_id", state.config.user_id);
    if (state.filter !== "all") params.set("category", state.filter);
    if (state.dateFrom) params.set("date_from", state.dateFrom);
    if (state.dateTo) params.set("date_to", state.dateTo);
    const data = await jfetch("/api/memories?" + params);
    state.memories = data.results || [];
    const total = data.total != null ? data.total : state.memories.length;
    state.totalPages = Math.max(1, Math.ceil(total / 50));
    renderChips();
    renderList();
    updatePagination(total);
  } catch (e) {
    listEl.innerHTML = `<div class="loading err">Load failed: ${esc(e.message)}</div>`;
  }
}

async function doSearch(q) {
  const listEl = document.getElementById("memoryList");
  listEl.innerHTML = '<div class="loading"><span class="spinner"></span>Searching...</div>';
  try {
    const params = new URLSearchParams({ q });
    if (state.config.user_id) params.set("user_id", state.config.user_id);
    const data = await jfetch("/api/search?" + params);
    state.memories = data.results || [];
    if (state.filter !== "all") {
      const key = state.config.category_key;
      state.memories = state.memories.filter((m) => (m.metadata || {})[key] === state.filter);
    }
    state.page = 1;
    state.totalPages = 1;
    renderChips();
    renderList();
    updatePagination(state.memories.length);
  } catch (e) {
    listEl.innerHTML = `<div class="loading err">Search failed: ${esc(e.message)}</div>`;
  }
}

function renderChips() {
  const row = document.getElementById("filterRow");
  const values = new Set(state.memories.map((m) => categoryOf(m)));
  const chips = ["all", ...values];
  if (!chips.includes(state.filter)) state.filter = "all";
  row.innerHTML = chips
    .map((c) => {
      const label = c === "all" ? "All" : c;
      const active = c === state.filter ? "active" : "";
      return `<span class="filter-chip ${active}" data-cat="${esc(c)}">${esc(label)}</span>`;
    })
    .join("");
  row.querySelectorAll(".filter-chip").forEach((chip) =>
    chip.addEventListener("click", () => {
      state.filter = chip.dataset.cat;
      state.page = 1;
      if (state.searchMode) doSearch(document.getElementById("searchInput").value.trim());
      else loadMemories();
    })
  );
}

function renderList() {
  const listEl = document.getElementById("memoryList");
  if (state.memories.length === 0) {
    listEl.innerHTML = '<div class="empty-state" style="padding:40px"><div class="empty-icon">&#128465;</div><div class="empty-text">No memories found</div></div>';
    return;
  }
  listEl.innerHTML = state.memories
    .map((m) => {
      const cat = categoryOf(m);
      const color = hashColor(cat);
      const active = m.id === state.selectedId ? "active" : "";
      const preview = String(m.content || "").replace(/\n/g, " ").slice(0, 80);
      return `<div class="memory-card ${active}" data-id="${esc(m.id)}">
        <span class="card-stripe" style="background:${color}"></span>
        <div class="memory-card-title">${esc(preview)}</div>
        <div class="memory-card-meta">
          <span class="strategy-tag" style="color:${color};background:${color}1f">${esc(cat)}</span>
          <span>${esc(fmtTime(m.created_at))}</span>
        </div>
      </div>`;
    })
    .join("");
}

function updatePagination(total) {
  document.getElementById("totalCount").textContent = total;
  document.getElementById("pageInfo").textContent = state.searchMode ? "search" : `${state.page}/${state.totalPages}`;
  document.getElementById("pageLabel").textContent = state.searchMode ? "Search results" : `Page ${state.page}`;
  document.getElementById("prevBtn").disabled = state.page <= 1 || state.searchMode;
  document.getElementById("nextBtn").disabled = state.page >= state.totalPages || state.searchMode;
}

async function selectMemory(id) {
  state.selectedId = id;
  renderList();
  const detail = document.getElementById("detailPanel");
  detail.innerHTML = '<div class="loading"><span class="spinner"></span>Loading...</div>';
  try {
    const mem = await jfetch(`/api/memories/${encodeURIComponent(id)}`);
    renderDetail(mem);
  } catch (e) {
    detail.innerHTML = `<div class="loading err">Load failed: ${esc(e.message)}</div>`;
  }
}

function renderDetail(mem) {
  const detail = document.getElementById("detailPanel");
  const cat = (mem.metadata || {})[state.config.category_key] || "Other";
  const color = hashColor(cat);
  detail.innerHTML = `
    <div class="detail-header">
      <div class="detail-title-area">
        <span class="strategy-tag" style="color:${color};background:${color}1f">${esc(cat)}</span>
        <div class="detail-label">Memory content</div>
      </div>
      <div class="detail-actions">
        <button class="btn btn-danger" data-action="delete" data-id="${esc(mem.id)}">Delete</button>
        <button class="btn btn-primary" data-action="save" data-id="${esc(mem.id)}">Save</button>
      </div>
    </div>
    <div class="form-group">
      <label for="memContent">Content</label>
      <textarea id="memContent">${esc(mem.content || "")}</textarea>
    </div>
    <div class="detail-label" style="margin-bottom:10px">Metadata</div>
    <div class="meta-grid">
      <div class="meta-card"><div class="meta-label">Memory ID</div><div class="meta-value">${esc(mem.id)}</div></div>
      <div class="meta-card"><div class="meta-label">Hash</div><div class="meta-value">${esc(mem.hash || "-")}</div></div>
      <div class="meta-card"><div class="meta-label">Created</div><div class="meta-value">${esc(fmtTime(mem.created_at))}</div></div>
      <div class="meta-card"><div class="meta-label">Updated</div><div class="meta-value">${esc(fmtTime(mem.updated_at))}</div></div>
      <div class="meta-card"><div class="meta-label">User ID</div><div class="meta-value">${esc(mem.user_id || "-")}</div></div>
      <div class="meta-card"><div class="meta-label">Agent ID</div><div class="meta-value">${esc(mem.agent_id || "-")}</div></div>
    </div>
    <div class="form-group">
      <label for="memMetadata">Metadata (JSON)</label>
      <textarea id="memMetadata" class="mono">${esc(JSON.stringify(mem.metadata || {}, null, 2))}</textarea>
    </div>`;
}

async function saveMemory(id) {
  let metadata;
  try {
    metadata = JSON.parse(document.getElementById("memMetadata").value);
  } catch (e) {
    toast("Metadata is not valid JSON", "error");
    return;
  }
  try {
    await jfetch(`/api/memories/${encodeURIComponent(id)}`, {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ content: document.getElementById("memContent").value, metadata }),
    });
    toast("Saved");
    loadMemories();
  } catch (e) {
    toast("Save failed: " + e.message, "error");
  }
}

async function deleteMemory(id) {
  if (!confirm("Delete this memory? This cannot be undone.")) return;
  try {
    await jfetch(`/api/memories/${encodeURIComponent(id)}`, { method: "DELETE", headers: { "Content-Type": "application/json" } });
    toast("Deleted");
    state.selectedId = null;
    document.getElementById("detailPanel").innerHTML =
      '<div class="empty-state"><div class="empty-icon">&#128173;</div><div class="empty-text">Select a memory to view details</div></div>';
    loadMemories();
  } catch (e) {
    toast("Delete failed: " + e.message, "error");
  }
}

function showNewMemory() {
  state.selectedId = null;
  renderList();
  document.getElementById("detailPanel").innerHTML = `
    <div class="detail-header">
      <div class="detail-title-area">
        <span class="strategy-tag" style="color:#8b5cf6;background:rgba(139,92,246,0.12)">New</span>
        <div class="detail-label">Create a memory</div>
      </div>
      <div class="detail-actions">
        <button class="btn btn-primary" data-action="create">Create</button>
      </div>
    </div>
    <div class="form-group">
      <label for="newContent">Content</label>
      <textarea id="newContent" placeholder="What should be remembered?"></textarea>
    </div>
    <div class="meta-grid">
      <div class="meta-card"><div class="meta-label">User ID</div>
        <input type="text" id="newUserId" value="${esc(state.config.user_id || "")}"></div>
      <div class="meta-card"><div class="meta-label">Agent ID</div>
        <input type="text" id="newAgentId" value="${esc(state.config.agent_id || "")}"></div>
    </div>`;
}

async function createMemory() {
  const content = document.getElementById("newContent").value.trim();
  if (!content) { toast("Content is required", "error"); return; }
  const body = { content };
  const uid = document.getElementById("newUserId").value.trim();
  const aid = document.getElementById("newAgentId").value.trim();
  if (uid) body.user_id = uid;
  if (aid) body.agent_id = aid;
  try {
    await jfetch("/api/memories", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    toast("Created");
    state.page = 1;
    loadMemories();
  } catch (e) {
    toast("Create failed: " + e.message, "error");
  }
}

document.addEventListener("DOMContentLoaded", init);
