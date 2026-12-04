(function () {
  "use strict";

  const state = {
    view: "memories",
    layerFilter: "all",
    searchQuery: "",
    includeArchive: false,
    memories: [],
    selectedDoc: null,
    proposals: [],
    stats: {},
    workspace: { active_root: "", recent_roots: [] },
  };

  const $ = (sel) => document.querySelector(sel);
  const $$ = (sel) => Array.from(document.querySelectorAll(sel));

  const ACTION_LABELS = {
    create: "新增记忆",
    update: "修改记忆",
    merge: "去重合并建议",
    archive: "温和归档建议",
    delete: "归档移除建议",
  };

  let toastTimer = null;
  function showToast(msg, type = "") {
    const el = $("#toast");
    el.textContent = msg;
    el.className = "toast" + (type ? " " + type : "");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), 3200);
  }

  async function api(path, options = {}) {
    const opts = {
      method: options.method || "GET",
      headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    };
    if (options.body !== undefined) {
      opts.body = JSON.stringify(options.body);
    }
    const resp = await fetch(path, opts);
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      const err = new Error(data.error || `请求失败 (${resp.status})`);
      err.data = data;
      err.status = resp.status;
      throw err;
    }
    return data;
  }

  function escapeHtml(str) {
    return String(str || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function updateStatsUI(stats) {
    if (!stats) return;
    state.stats = stats;
    $("#badgeActive").textContent = stats.total_active ?? 0;
    $("#badgePending").textContent = stats.pending_proposals ?? 0;
    $("#badgeSessions").textContent = `${stats.unprocessed_sessions ?? 0} 待整理`;
    $("#statIdentity").textContent = stats.identity ?? 0;
    $("#statProjects").textContent = stats.projects ?? 0;
    $("#statExperience").textContent = stats.experience ?? 0;
    $("#statUnverified").textContent = stats.unverified ?? 0;
    $("#statArchive").textContent = stats.archive ?? 0;
  }

  function switchView(viewName) {
    state.view = viewName;
    $$(".nav-item").forEach((btn) => btn.classList.toggle("active", btn.dataset.view === viewName));
    $$(".view").forEach((sec) => sec.classList.toggle("active", sec.id === `view-${viewName}`));
    if (viewName === "memories") loadMemories();
    if (viewName === "pending") loadPending();
    if (viewName === "bridge") generateBridgeExport();
    if (viewName === "dream") loadDreamView();
    if (viewName === "settings") loadSettingsView();
  }

  async function loadHealth() {
    const data = await api("/api/health");
    updateStatsUI(data.stats);
    $("#statusSub").textContent = `监听 ${data.host}:${data.port} · 数据目录 ${data.root}`;
    const sbPath = $("#sidebarWsPath");
    if (sbPath) sbPath.textContent = data.root || "-";
  }

  function renderRecentWorkspaceList(containerSel) {
    const box = $(containerSel);
    if (!box) return;
    const current = state.workspace.active_root || "";
    const recents = state.workspace.recent_roots || [];
    if (!recents.length) {
      box.innerHTML = `<div class="muted">暂无历史记录。</div>`;
      return;
    }
    box.innerHTML = recents
      .map((p) => {
        const isCurrent = p.toLowerCase() === current.toLowerCase();
        return `
          <div class="ws-recent-item ${isCurrent ? "current" : ""}">
            <span class="ws-recent-path">${escapeHtml(p)}</span>
            ${
              isCurrent
                ? `<span class="pill pill-identity">当前使用</span>`
                : `<button class="btn btn-secondary btn-sm btn-switch-recent" data-path="${escapeHtml(p)}" type="button">一键切换</button>`
            }
          </div>
        `;
      })
      .join("");

    box.querySelectorAll(".btn-switch-recent").forEach((btn) => {
      btn.addEventListener("click", () => switchWorkspaceTo(btn.dataset.path, false));
    });
  }

  async function loadWorkspaceInfo() {
    const info = await api("/api/workspace");
    state.workspace = {
      active_root: info.active_root || "",
      recent_roots: info.recent_roots || [],
    };
    if ($("#wsCurrentPath")) $("#wsCurrentPath").textContent = state.workspace.active_root || "-";
    if ($("#settingsWsCurrent")) $("#settingsWsCurrent").textContent = state.workspace.active_root || "-";
    if ($("#sidebarWsPath")) $("#sidebarWsPath").textContent = state.workspace.active_root || "-";
    renderRecentWorkspaceList("#wsRecentList");
    renderRecentWorkspaceList("#settingsWsRecentList");
  }

  function openWorkspaceModal() {
    $("#workspaceModal").classList.remove("hidden");
    loadWorkspaceInfo().catch((err) => showToast(err.message, "error"));
  }

  function closeWorkspaceModal() {
    $("#workspaceModal").classList.add("hidden");
  }

  async function refreshAllAfterWorkspaceSwitch() {
    state.selectedDoc = null;
    await loadHealth();
    await loadWorkspaceInfo();
    if (state.view === "memories") {
      await loadMemories();
      if (state.memories.length) {
        await selectMemory(state.memories[0].id);
      } else {
        fillEditor(null);
      }
    } else if (state.view === "pending") {
      await loadPending();
    } else if (state.view === "bridge") {
      await generateBridgeExport();
    } else if (state.view === "dream") {
      await loadDreamView();
    } else if (state.view === "settings") {
      await loadSettingsView();
    }
  }

  async function switchWorkspaceTo(pathStr, createIfMissing) {
    const target = (pathStr || "").trim();
    if (!target) {
      showToast("请先输入或选择一个文件夹路径", "error");
      return;
    }
    try {
      showToast("正在安全切换本地记忆文件夹...");
      const res = await api("/api/workspace/switch", {
        method: "POST",
        body: { path: target, create_if_missing: Boolean(createIfMissing), seed_defaults: true },
      });
      await refreshAllAfterWorkspaceSwitch();
      closeWorkspaceModal();
      const tip = res.created ? `已新建并切换到记忆文件夹：${res.active_root}` : `已切换到记忆文件夹：${res.active_root}`;
      showToast(tip, "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function pickWorkspaceNative() {
    try {
      showToast("已弹出系统文件夹选择窗口（请留意置顶弹窗）...");
      const res = await api("/api/workspace/pick", {
        method: "POST",
        body: { auto_switch: true, seed_defaults: true },
      });
      if (res.cancelled) {
        showToast("已取消选择文件夹");
        return;
      }
      await refreshAllAfterWorkspaceSwitch();
      closeWorkspaceModal();
      const tip = res.created ? `已新建并切换到记忆文件夹：${res.active_root}` : `已切换到记忆文件夹：${res.active_root}`;
      showToast(tip, "success");
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function loadMemories() {
    const q = state.searchQuery.trim();
    let items = [];
    if (q) {
      const params = new URLSearchParams({
        q,
        layer: state.layerFilter === "unverified" ? "all" : state.layerFilter,
        include_archive: String(state.includeArchive || state.layerFilter === "archive"),
      });
      const res = await api(`/api/search?${params.toString()}`);
      items = res.items || [];
      if (state.layerFilter === "unverified") {
        items = items.filter((d) => d.review_status === "unverified");
      }
      await loadHealth();
    } else {
      const params = new URLSearchParams();
      if (state.layerFilter === "unverified") {
        params.set("layer", "all");
        params.set("review_status", "unverified");
      } else {
        params.set("layer", state.layerFilter);
        if (state.layerFilter === "archive") params.set("include_archive", "true");
      }
      const res = await api(`/api/memories?${params.toString()}`);
      items = res.items || [];
      updateStatsUI(res.stats);
    }
    state.memories = items;
    renderMemoryList();
  }

  function renderMemoryList() {
    const container = $("#memoryList");
    if (!state.memories.length) {
      container.innerHTML = `<div class="empty-hint">当前筛选下暂无记忆条目。</div>`;
      return;
    }
    container.innerHTML = state.memories
      .map((doc) => {
        const isSelected = state.selectedDoc && state.selectedDoc.id === doc.id;
        const layerClass = doc.archived ? "pill-archive" : `pill-${doc.layer}`;
        const snippet = doc.snippet || (doc.content || "").slice(0, 120);
        const tagsHtml = (doc.tags || [])
          .slice(0, 3)
          .map((t) => `<span class="pill">#${escapeHtml(t)}</span>`)
          .join("");
        const unverifiedHtml =
          doc.review_status === "unverified" ? `<span class="pill pill-unverified">待复核</span>` : "";
        const pinnedHtml = doc.pinned ? `<span class="pill">置顶</span>` : "";
        return `
          <div class="mem-card ${isSelected ? "selected" : ""}" data-id="${escapeHtml(doc.id)}">
            <div class="mem-card-title">
              <span>${escapeHtml(doc.title)}</span>
              <span class="pill ${layerClass}">${escapeHtml(doc.layer_label || doc.layer)}</span>
            </div>
            <div class="mem-card-meta">
              ${unverifiedHtml}${pinnedHtml}${tagsHtml}
              <span>重要度 ${doc.importance}/5</span>
            </div>
            <div class="mem-snippet">${escapeHtml(snippet)}</div>
          </div>
        `;
      })
      .join("");

    $$(".mem-card").forEach((card) => {
      card.addEventListener("click", () => selectMemory(card.dataset.id));
    });
  }

  async function selectMemory(docId) {
    const doc = await api(`/api/memories/${encodeURIComponent(docId)}`);
    state.selectedDoc = doc;
    renderMemoryList();
    fillEditor(doc);
  }

  function fillEditor(doc) {
    $("#secretAlert").classList.add("hidden");
    if (!doc) {
      $("#editorHeading").textContent = "新建记忆";
      $("#editId").value = "";
      $("#editTitle").value = "";
      $("#editLayer").value = state.layerFilter === "identity" || state.layerFilter === "projects" ? state.layerFilter : "experience";
      $("#editImportance").value = "3";
      $("#editTags").value = "";
      $("#editPinned").checked = $("#editLayer").value === "identity";
      $("#editContent").value = "";
      $("#editMeta").textContent = "保存后将在本地 memory/ 目录生成独立 Markdown 文件";
      $("#btnArchiveDoc").classList.add("hidden");
      $("#btnRestoreDoc").classList.add("hidden");
      $("#unverifiedBanner").classList.add("hidden");
      return;
    }

    $("#editorHeading").textContent = doc.archived ? `归档记忆（只读/可还原）· ${doc.id}` : `编辑记忆 · ${doc.id}`;
    $("#editId").value = doc.id;
    $("#editTitle").value = doc.title;
    $("#editLayer").value = doc.layer;
    $("#editImportance").value = String(doc.importance || 3);
    $("#editTags").value = (doc.tags || []).join(", ");
    $("#editPinned").checked = Boolean(doc.pinned);
    $("#editContent").value = doc.content || "";
    $("#editMeta").textContent = `来源：${doc.source_agent} · 更新：${doc.updated_at} · 命中 ${doc.access_count} 次`;

    $("#btnArchiveDoc").classList.toggle("hidden", Boolean(doc.archived));
    $("#btnRestoreDoc").classList.toggle("hidden", !doc.archived);

    const showUnverified = !doc.archived && doc.review_status === "unverified";
    $("#unverifiedBanner").classList.toggle("hidden", !showUnverified);
    $("#btnRevertDoc").classList.toggle("hidden", !doc.has_revert_snapshot);
  }

  async function handleSaveMemory(evt) {
    evt.preventDefault();
    $("#secretAlert").classList.add("hidden");
    const payload = {
      id: $("#editId").value || null,
      title: $("#editTitle").value.trim(),
      layer: $("#editLayer").value,
      importance: Number($("#editImportance").value || 3),
      tags: $("#editTags").value,
      pinned: $("#editPinned").checked,
      content: $("#editContent").value,
      source_agent: "user",
    };
    if (!payload.title || !payload.content.trim()) {
      showToast("请填写标题和正文内容", "error");
      return;
    }
    try {
      const res = await api("/api/memories", { method: "POST", body: payload });
      state.selectedDoc = res.memory;
      fillEditor(res.memory);
      await loadMemories();
      showToast("记忆已保存至本地 Markdown 文件", "success");
    } catch (err) {
      if (err.data && err.data.code === "SECRET_BLOCKED") {
        $("#secretAlertText").textContent = err.message;
        $("#secretAlert").classList.remove("hidden");
      }
      showToast(err.message, "error");
    }
  }

  async function loadPending() {
    const res = await api("/api/pending");
    state.proposals = res.items || [];
    await loadHealth();
    renderPendingList();
  }

  function renderPendingList() {
    const container = $("#pendingList");
    if (!state.proposals.length) {
      container.innerHTML = `<div class="empty-hint">待审核队列已清空，当前记忆库很干净。</div>`;
      return;
    }
    container.innerHTML = state.proposals
      .map((p) => {
        const actionLabel = ACTION_LABELS[p.action] || p.action;
        const pid = escapeHtml(p.proposal_id);
        return `
          <div class="proposal-card" data-pid="${pid}">
            <div class="proposal-head">
              <div>
                <span class="pill pill-unverified">${escapeHtml(actionLabel)}</span>
                <span class="pill pill-${escapeHtml(p.layer)}">${escapeHtml(p.layer_label || p.layer)}</span>
                <strong>${escapeHtml(p.title)}</strong>
              </div>
              <span class="muted">来源：${escapeHtml(p.source_agent)} · ${escapeHtml(p.created_at)}</span>
            </div>
            <div class="proposal-reason"><strong>提炼/建议理由：</strong>${escapeHtml(p.reason)}</div>
            <div class="form-grid">
              <label class="field">
                <span>标题（可直接修改后通过）</span>
                <input type="text" class="prop-title" value="${escapeHtml(p.title)}" />
              </label>
              <label class="field">
                <span>标签（逗号分隔）</span>
                <input type="text" class="prop-tags" value="${escapeHtml((p.tags || []).join(", "))}" />
              </label>
            </div>
            <label class="field">
              <span>正文内容</span>
              <textarea class="prop-content" rows="5">${escapeHtml(p.content)}</textarea>
            </label>
            <div class="row-actions">
              <button class="btn btn-success btn-sm btn-prop-approve" type="button">通过并入库</button>
              <button class="btn btn-secondary btn-sm btn-prop-archive" type="button">改为归档</button>
              <button class="btn btn-danger-ghost btn-sm btn-prop-reject" type="button">拒绝</button>
            </div>
          </div>
        `;
      })
      .join("");

    $$(".proposal-card").forEach((card) => {
      const pid = card.dataset.pid;
      const getOverrides = () => ({
        title: card.querySelector(".prop-title").value.trim(),
        tags: card.querySelector(".prop-tags").value,
        content: card.querySelector(".prop-content").value,
      });

      card.querySelector(".btn-prop-approve").addEventListener("click", async () => {
        try {
          const res = await api(`/api/pending/${encodeURIComponent(pid)}/approve`, {
            method: "POST",
            body: { overrides: getOverrides(), archive_instead: false },
          });
          showToast(res.message || "已通过", "success");
          await loadPending();
        } catch (err) {
          showToast(err.message, "error");
        }
      });

      card.querySelector(".btn-prop-archive").addEventListener("click", async () => {
        try {
          const res = await api(`/api/pending/${encodeURIComponent(pid)}/approve`, {
            method: "POST",
            body: { overrides: getOverrides(), archive_instead: true },
          });
          showToast(res.message || "已移入归档", "success");
          await loadPending();
        } catch (err) {
          showToast(err.message, "error");
        }
      });

      card.querySelector(".btn-prop-reject").addEventListener("click", async () => {
        try {
          const res = await api(`/api/pending/${encodeURIComponent(pid)}/reject`, {
            method: "POST",
            body: { note: "用户在 Web 控制台拒绝" },
          });
          showToast(res.message || "已拒绝");
          await loadPending();
        } catch (err) {
          showToast(err.message, "error");
        }
      });
    });
  }

  async function generateBridgeExport() {
    const layers = $$(".bridge-layer:checked").map((el) => el.value);
    const res = await api("/api/bridge/export", {
      method: "POST",
      body: { layers: layers.length ? layers : ["identity", "projects"] },
    });
    $("#bridgeExportText").value = res.prompt || "";
    $("#exportMeta").textContent = `已打包 ${res.included_count} 条记忆 · 共 ${res.char_count} 字` + (res.truncated ? "（已按预算截断）" : "");
  }

  async function copyText(text, okMsg) {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      showToast(okMsg, "success");
    } catch (_err) {
      const ta = document.createElement("textarea");
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      document.body.removeChild(ta);
      showToast(okMsg, "success");
    }
  }

  async function loadDreamView() {
    const [repRes, snapRes] = await Promise.all([api("/api/dream/reports"), api("/api/snapshots")]);
    await loadHealth();

    const reports = repRes.items || [];
    const repBox = $("#dreamReportsList");
    if (!reports.length) {
      repBox.innerHTML = `<div class="empty-hint">尚无梦境整理记录，点击“立即执行梦境整理”即可巡检。</div>`;
    } else {
      repBox.innerHTML = reports
        .map(
          (r) => `
          <div class="report-card">
            <div class="mem-card-meta">
              <strong>${escapeHtml(r.report_id)}</strong>
              <span>触发：${escapeHtml(r.trigger)}</span>
              <span>${escapeHtml(r.created_at)}</span>
            </div>
            <pre>${escapeHtml(r.markdown)}</pre>
          </div>
        `
        )
        .join("");
    }

    const noticeEl = $("#gitNotice");
    noticeEl.textContent = snapRes.notice || "";
    noticeEl.className = "notice-box" + (snapRes.available ? "" : " warn");

    const snapList = $("#snapshotList");
    const snaps = snapRes.snapshots || [];
    if (!snaps.length) {
      snapList.innerHTML = `<div class="empty-hint">暂无本地 Git 快照记录。</div>`;
    } else {
      snapList.innerHTML = snaps
        .map(
          (s) => `
          <div class="snapshot-item">
            <div>
              <span class="snapshot-hash">${escapeHtml(s.hash)}</span>
              <span>${escapeHtml(s.message)}</span>
            </div>
            <span class="muted">${escapeHtml(s.date)}</span>
          </div>
        `
        )
        .join("");
    }
  }

  async function runDreamNow() {
    try {
      showToast("正在执行离线梦境整理...");
      const res = await api("/api/dream/run", { method: "POST" });
      const st = res.report.stats;
      showToast(
        `梦境整理完成：新建议 ${st.session_proposals_created}、合并建议 ${st.merge_proposals_created}、归档建议 ${st.archive_proposals_created}`,
        "success"
      );
      await loadHealth();
      if (state.view === "dream") await loadDreamView();
      if (state.view === "pending") await loadPending();
    } catch (err) {
      showToast(err.message, "error");
    }
  }

  async function loadSettingsView() {
    const [cfg, bridgeCfg] = await Promise.all([
      api("/api/settings"),
      api("/api/bridge/configs"),
      loadWorkspaceInfo(),
    ]);
    $("#cfgAgentPrompt").value = bridgeCfg.agent_onboarding_prompt || "";
    $("#cfgMcpJson").value = bridgeCfg.mcp_stdio_json || "";
    $("#cfgCodexToml").value = bridgeCfg.mcp_codex_toml || "";
    $("#cfgHttpUrl").textContent = `本地 HTTP MCP 端点：${bridgeCfg.mcp_http_url}`;
    $("#cfgIdeRule").value = bridgeCfg.ide_rule_markdown || "";
    $("#cfgGenDir").textContent = `已同步生成至：${bridgeCfg.generated_dir}`;
    $("#cfgDreamCmd").value = bridgeCfg.dream_cli_command || "";

    $("#setColdProjects").value = cfg.cold_thresholds_days?.projects ?? 30;
    $("#setColdExp").value = cfg.cold_thresholds_days?.experience ?? 90;
    $("#setDupThreshold").value = cfg.duplicate_similarity_threshold ?? 0.78;
    $("#setDreamHours").value = cfg.auto_dream?.interval_hours ?? 24;
    $("#setAutoDream").checked = Boolean(cfg.auto_dream?.enabled ?? true);
    $("#setGitSnapshot").checked = Boolean(cfg.git_auto_snapshot ?? true);
    $("#setBlockSecrets").checked = Boolean(cfg.security?.block_secrets ?? true);
    $("#setOllamaEnabled").checked = Boolean(cfg.ollama?.enabled ?? false);
    $("#setOllamaUrl").value = cfg.ollama?.base_url ?? "http://127.0.0.1:11434";
    $("#setOllamaModel").value = cfg.ollama?.model ?? "qwen2.5:7b";
  }

  function bindEvents() {
    $$(".nav-item").forEach((btn) => {
      btn.addEventListener("click", () => switchView(btn.dataset.view));
    });

    $$("#layerTabs .tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        $$("#layerTabs .tab").forEach((t) => t.classList.remove("active"));
        tab.classList.add("active");
        state.layerFilter = tab.dataset.layer;
        loadMemories();
      });
    });

    let searchDebounce = null;
    $("#searchInput").addEventListener("input", (e) => {
      state.searchQuery = e.target.value;
      clearTimeout(searchDebounce);
      searchDebounce = setTimeout(loadMemories, 220);
    });

    $("#searchIncludeArchive").addEventListener("change", (e) => {
      state.includeArchive = e.target.checked;
      loadMemories();
    });

    $("#btnNewMemory").addEventListener("click", () => {
      state.selectedDoc = null;
      renderMemoryList();
      fillEditor(null);
      $("#editTitle").focus();
    });

    $("#memoryForm").addEventListener("submit", handleSaveMemory);

    $("#btnRedactContent").addEventListener("click", async () => {
      try {
        const res = await api("/api/security/redact", {
          method: "POST",
          body: { text: $("#editContent").value },
        });
        $("#editContent").value = res.text;
        $("#secretAlert").classList.add("hidden");
        showToast("已将敏感片段替换为 [REDACTED]，请重新点击保存", "success");
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    $("#btnArchiveDoc").addEventListener("click", async () => {
      if (!state.selectedDoc) return;
      try {
        const res = await api(`/api/memories/${encodeURIComponent(state.selectedDoc.id)}/archive`, { method: "POST" });
        state.selectedDoc = res.memory;
        fillEditor(res.memory);
        await loadMemories();
        showToast("已移入 99_archive 深层冷存（可随时一键还原）", "success");
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    $("#btnRestoreDoc").addEventListener("click", async () => {
      if (!state.selectedDoc) return;
      try {
        const res = await api(`/api/memories/${encodeURIComponent(state.selectedDoc.id)}/restore`, { method: "POST" });
        state.selectedDoc = res.memory;
        fillEditor(res.memory);
        await loadMemories();
        showToast("已一键还原回原活跃层", "success");
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    $("#btnVerifyDoc").addEventListener("click", async () => {
      if (!state.selectedDoc) return;
      try {
        const res = await api(`/api/memories/${encodeURIComponent(state.selectedDoc.id)}/verify`, { method: "POST" });
        state.selectedDoc = res.memory;
        fillEditor(res.memory);
        await loadMemories();
        showToast("已确认通过，状态已更新为正式记忆", "success");
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    $("#btnRevertDoc").addEventListener("click", async () => {
      if (!state.selectedDoc) return;
      if (!window.confirm("确定要撤回本次 AI 直写修改，精准还原回上一版内容吗？")) return;
      try {
        const res = await api(`/api/memories/${encodeURIComponent(state.selectedDoc.id)}/revert`, { method: "POST" });
        showToast(res.message || "已撤回上一版", "success");
        state.selectedDoc = res.memory || null;
        fillEditor(state.selectedDoc);
        await loadMemories();
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    $("#btnRefreshPending").addEventListener("click", loadPending);
    $("#btnRunDream").addEventListener("click", runDreamNow);
    $("#btnRunDream2").addEventListener("click", runDreamNow);

    $("#btnRebuildIndex").addEventListener("click", async () => {
      const res = await api("/api/index/rebuild", { method: "POST" });
      showToast(`索引重建完成，共索引 ${res.indexed_count} 条记忆`, "success");
    });

    $("#btnGenExport").addEventListener("click", generateBridgeExport);
    $("#btnCopyExport").addEventListener("click", () => copyText($("#bridgeExportText").value, "已复制上下文包，可直接粘贴到豆包/千问/GLM"));

    $("#btnImportSummary").addEventListener("click", async () => {
      const text = $("#bridgeImportText").value.trim();
      if (!text) {
        showToast("请先粘贴网页 AI 输出的总结要点", "error");
        return;
      }
      try {
        const res = await api("/api/bridge/import", {
          method: "POST",
          body: {
            text,
            source_agent: $("#importAgent").value.trim() || "web_ai",
            default_layer: $("#importLayer").value,
          },
        });
        $("#importResultMsg").textContent = res.message;
        $("#bridgeImportText").value = "";
        await loadHealth();
        showToast(res.message, "success");
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    $("#btnCopyAgentPrompt").addEventListener("click", () =>
      copyText($("#cfgAgentPrompt").value, "已复制万能接入提示词，直接发给其他本地 Agent 即可自动接入")
    );
    $("#btnCopyMcp").addEventListener("click", () => copyText($("#cfgMcpJson").value, "已复制 MCP JSON 配置"));
    $("#btnCopyCodexToml").addEventListener("click", () =>
      copyText($("#cfgCodexToml").value, "已复制 Codex 专用 TOML 配置（已做 Windows 路径转义保护）")
    );
    $("#btnCopyIdeRule").addEventListener("click", () => copyText($("#cfgIdeRule").value, "已复制 IDE 统一引导规则"));

    $("#settingsForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const payload = {
          cold_thresholds_days: {
            projects: Number($("#setColdProjects").value || 30),
            experience: Number($("#setColdExp").value || 90),
          },
          duplicate_similarity_threshold: Number($("#setDupThreshold").value || 0.78),
          auto_dream: {
            enabled: $("#setAutoDream").checked,
            interval_hours: Number($("#setDreamHours").value || 24),
          },
          git_auto_snapshot: $("#setGitSnapshot").checked,
          security: {
            block_secrets: $("#setBlockSecrets").checked,
          },
          ollama: {
            enabled: $("#setOllamaEnabled").checked,
            base_url: $("#setOllamaUrl").value.trim(),
            model: $("#setOllamaModel").value.trim(),
          },
        };
        await api("/api/settings", { method: "POST", body: payload });
        $("#settingsMsg").textContent = "配置已保存";
        showToast("设置已保存生效", "success");
      } catch (err) {
        showToast(err.message, "error");
      }
    });

    $("#btnOpenWorkspaceModal").addEventListener("click", openWorkspaceModal);
    $("#btnSidebarWorkspace").addEventListener("click", openWorkspaceModal);
    $("#btnCloseWsModal").addEventListener("click", closeWorkspaceModal);
    $("#workspaceModal").addEventListener("click", (e) => {
      if (e.target.id === "workspaceModal") closeWorkspaceModal();
    });
    $("#btnPickFolderNative").addEventListener("click", pickWorkspaceNative);
    $("#btnSettingsPickWs").addEventListener("click", pickWorkspaceNative);
    $("#btnSettingsOpenWsModal").addEventListener("click", openWorkspaceModal);
    $("#wsManualForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      await switchWorkspaceTo($("#wsPathInput").value, $("#wsCreateMissing").checked);
    });

    $("#btnShutdown").addEventListener("click", async () => {
      if (!window.confirm("确定要安全关闭本地共享记忆控制台服务吗？（不影响 MCP stdio 客户端读写）")) return;
      try {
        const res = await api("/api/system/shutdown", { method: "POST" });
        $("#offlinePill").textContent = "● 服务已安全关闭";
        $("#offlinePill").style.background = "#e5e7eb";
        $("#offlinePill").style.color = "#374151";
        showToast(res.message || "服务正在安全关闭", "success");
      } catch (err) {
        showToast(err.message, "error");
      }
    });
  }

  async function init() {
    bindEvents();
    try {
      await loadHealth();
      await loadWorkspaceInfo();
      await loadMemories();
      if (state.memories.length) {
        await selectMemory(state.memories[0].id);
      } else {
        fillEditor(null);
      }
    } catch (err) {
      showToast("初始化加载失败：" + err.message, "error");
    }
  }

  init();
})();
