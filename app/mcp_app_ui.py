"""
Antigravity 原生 MCP App（SEP-1865）自包含中文面板生成器。
- 100% 纯离线单文件 HTML，零外部脚本/字体/样式请求，完全符合 default-src 'none' 隔离 CSP；
- 通过标准 JSON-RPC 2.0 postMessage 协议完成 ui/initialize、ping 与 tools/call 通信；
- 自动响应宿主 theme 与 styles.variables（明暗主题自适应），支持 global 左侧边栏与 aux_pane 右侧面板。
"""

from __future__ import annotations

MCP_APP_URI = "ui://local-memory-v5/console.html"
MCP_APP_MIME = "text/html;profile=mcp-app"


def build_mcp_app_html() -> str:
    """返回自包含单文件 HTML，供 ui://local-memory-v5/console.html 资源输出。"""
    return """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>本地共享记忆库 · Local Memory V5</title>
<style>
  :root {
    --bg: var(--color-background-primary, #181a1f);
    --bg-2: var(--color-background-secondary, #20232a);
    --bg-3: var(--color-background-tertiary, #282c34);
    --fg: var(--color-text-primary, #e6e8ec);
    --fg-2: var(--color-text-secondary, #9aa3b2);
    --border: var(--color-border-primary, rgba(255, 255, 255, 0.12));
    --accent: var(--color-ring-primary, #3b82f6);
    --accent-bg: rgba(59, 130, 246, 0.16);
    --ok: var(--color-text-success, #22c55e);
    --ok-bg: rgba(34, 197, 94, 0.16);
    --warn: var(--color-text-warning, #f59e0b);
    --warn-bg: rgba(245, 158, 11, 0.16);
    --danger: var(--color-text-danger, #ef4444);
    --danger-bg: rgba(239, 68, 68, 0.16);
    --font: var(--font-sans, "Microsoft YaHei UI", "PingFang SC", system-ui, -apple-system, sans-serif);
    --mono: ui-monospace, "Cascadia Code", Consolas, monospace;
    --radius: 10px;
  }
  [data-theme="light"] {
    --bg: var(--color-background-primary, #f6f7f9);
    --bg-2: var(--color-background-secondary, #ffffff);
    --bg-3: var(--color-background-tertiary, #eef1f6);
    --fg: var(--color-text-primary, #1b2230);
    --fg-2: var(--color-text-secondary, #5b6578);
    --border: var(--color-border-primary, rgba(15, 23, 42, 0.12));
  }
  * { box-sizing: border-box; }
  html, body {
    margin: 0; padding: 0; height: 100%;
    background: var(--bg); color: var(--fg);
    font-family: var(--font); font-size: 13.5px; line-height: 1.5;
  }
  .shell { display: flex; flex-direction: column; height: 100vh; min-height: 520px; }
  .topbar {
    display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 10px;
    padding: 10px 16px; background: var(--bg-2); border-bottom: 1px solid var(--border);
  }
  .brand { display: flex; align-items: center; gap: 10px; min-width: 0; }
  .brand-badge {
    width: 30px; height: 30px; border-radius: 8px;
    background: linear-gradient(135deg, #3b82f6, #6366f1); color: #fff;
    display: grid; place-items: center; font-weight: 700; font-size: 13px; flex-shrink: 0;
  }
  .brand-title { font-weight: 700; font-size: 14.5px; }
  .brand-path {
    font-family: var(--mono); font-size: 11.5px; color: var(--fg-2);
    max-width: 440px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
  }
  .top-actions { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; }
  .navbar {
    display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px;
    padding: 8px 16px; background: var(--bg-2); border-bottom: 1px solid var(--border);
  }
  .nav-tabs { display: flex; gap: 6px; flex-wrap: wrap; }
  .nav-tab {
    border: 1px solid transparent; background: transparent; color: var(--fg-2);
    padding: 6px 12px; border-radius: 8px; cursor: pointer; font: inherit; font-weight: 500;
    display: inline-flex; align-items: center; gap: 6px;
  }
  .nav-tab:hover { background: var(--bg-3); color: var(--fg); }
  .nav-tab.active { background: var(--accent-bg); color: var(--accent); border-color: rgba(59,130,246,0.35); }
  .stats-strip { display: flex; gap: 12px; font-size: 12px; color: var(--fg-2); flex-wrap: wrap; }
  .stats-strip strong { color: var(--fg); margin-left: 3px; }
  .badge {
    font-size: 11px; padding: 1px 7px; border-radius: 999px;
    background: var(--bg-3); color: var(--fg); font-weight: 600;
  }
  .badge-warn { background: var(--warn-bg); color: var(--warn); }
  .main { flex: 1; overflow: auto; padding: 14px 16px; }
  .view { display: none; height: 100%; }
  .view.active { display: flex; flex-direction: column; gap: 12px; }
  .toolbar { display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; }
  .pill-tabs { display: flex; gap: 6px; flex-wrap: wrap; }
  .pill-tab {
    border: 1px solid var(--border); background: var(--bg-2); color: var(--fg-2);
    padding: 4px 10px; border-radius: 999px; font-size: 12px; cursor: pointer;
  }
  .pill-tab.active { background: var(--accent); color: #fff; border-color: var(--accent); }
  .search-row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  input[type="text"], input[type="search"], select, textarea {
    background: var(--bg-3); color: var(--fg); border: 1px solid var(--border);
    border-radius: 8px; padding: 7px 10px; font: inherit; outline: none;
  }
  input:focus, select:focus, textarea:focus { border-color: var(--accent); }
  textarea { width: 100%; font-family: var(--mono); font-size: 12.5px; resize: vertical; }
  .btn {
    border: 1px solid var(--border); background: var(--bg-3); color: var(--fg);
    padding: 6px 12px; border-radius: 8px; cursor: pointer; font: inherit; font-weight: 500;
    font-size: 12.5px; transition: opacity 0.15s;
  }
  .btn:hover { opacity: 0.9; }
  .btn:disabled { opacity: 0.5; cursor: not-allowed; }
  .btn-primary { background: var(--accent); color: #fff; border-color: transparent; }
  .btn-ok { background: var(--ok); color: #fff; border-color: transparent; }
  .btn-warn { background: var(--warn); color: #111; border-color: transparent; }
  .btn-danger { background: var(--danger-bg); color: var(--danger); border-color: rgba(239,68,68,0.35); }
  .btn-sm { padding: 4px 9px; font-size: 12px; }
  .split {
    display: grid; grid-template-columns: minmax(240px, 340px) minmax(0, 1fr);
    gap: 12px; flex: 1; min-height: 360px;
  }
  .panel {
    background: var(--bg-2); border: 1px solid var(--border); border-radius: var(--radius);
    padding: 12px; display: flex; flex-direction: column; gap: 10px; min-height: 0;
  }
  .list-scroll { overflow-y: auto; flex: 1; display: flex; flex-direction: column; gap: 8px; }
  .mem-item {
    border: 1px solid var(--border); border-radius: 8px; padding: 9px 10px;
    background: var(--bg); cursor: pointer; display: flex; flex-direction: column; gap: 4px;
  }
  .mem-item.selected { border-color: var(--accent); background: var(--accent-bg); }
  .mem-item-head { display: flex; justify-content: space-between; align-items: center; gap: 6px; font-weight: 600; }
  .mem-item-meta { display: flex; gap: 6px; flex-wrap: wrap; font-size: 11.5px; color: var(--fg-2); }
  .mem-snippet { font-size: 12px; color: var(--fg-2); overflow: hidden; display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; }
  .tag { font-size: 11px; padding: 1px 6px; border-radius: 999px; background: var(--bg-3); color: var(--fg-2); }
  .tag-accent { background: var(--accent-bg); color: var(--accent); }
  .tag-warn { background: var(--warn-bg); color: var(--warn); }
  .form-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
  .field { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: var(--fg-2); }
  .field-wide { grid-column: span 2; }
  .banner {
    display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;
    padding: 9px 11px; border-radius: 8px; background: var(--warn-bg); border: 1px solid rgba(245,158,11,0.4);
    font-size: 12.5px;
  }
  .alert-danger {
    display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px;
    padding: 9px 11px; border-radius: 8px; background: var(--danger-bg); color: var(--danger);
    border: 1px solid rgba(239,68,68,0.4); font-size: 12.5px;
  }
  .row { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 8px; }
  .row-left { display: flex; align-items: center; flex-wrap: wrap; gap: 8px; }
  .two-col { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }
  .card {
    background: var(--bg); border: 1px solid var(--border); border-radius: 9px;
    padding: 12px; display: flex; flex-direction: column; gap: 8px;
  }
  .muted { color: var(--fg-2); font-size: 12px; }
  .empty { text-align: center; padding: 28px 12px; color: var(--fg-2); font-size: 13px; }
  .hidden { display: none !important; }
  .modal-bg {
    position: fixed; inset: 0; background: rgba(0, 0, 0, 0.55);
    display: flex; align-items: center; justify-content: center; padding: 16px; z-index: 90;
  }
  .modal {
    width: 100%; max-width: 580px; background: var(--bg-2); border: 1px solid var(--border);
    border-radius: 12px; padding: 16px; display: flex; flex-direction: column; gap: 12px;
    box-shadow: 0 20px 50px rgba(0, 0, 0, 0.4);
  }
  .ws-item {
    display: flex; justify-content: space-between; align-items: center; gap: 8px;
    padding: 8px 10px; border: 1px solid var(--border); border-radius: 8px; background: var(--bg);
  }
  .ws-item.cur { border-color: var(--accent); background: var(--accent-bg); }
  .ws-path { font-family: var(--mono); font-size: 12px; word-break: break-all; }
  .toast {
    position: fixed; right: 16px; bottom: 16px; z-index: 100;
    padding: 9px 14px; border-radius: 8px; background: #111827; color: #fff;
    font-size: 12.5px; box-shadow: 0 10px 26px rgba(0, 0, 0, 0.35); max-width: 380px;
  }
  .toast.ok { background: #15803d; }
  .toast.err { background: #b91c1c; }
  pre.report {
    margin: 0; white-space: pre-wrap; font-family: var(--font); font-size: 12.5px;
    background: var(--bg-3); padding: 9px; border-radius: 8px;
  }
  @media (max-width: 780px) {
    .split, .two-col { grid-template-columns: 1fr; }
    .brand-path { max-width: 240px; }
  }
</style>
</head>
<body>
<div class="shell">
  <header class="topbar">
    <div class="brand">
      <div class="brand-badge">M5</div>
      <div>
        <div class="brand-title">本地共享记忆库 V5 · 纯离线原生面板</div>
        <div class="brand-path" id="topPath">正在连接本地记忆库...</div>
      </div>
    </div>
    <div class="top-actions">
      <button class="btn btn-primary" id="btnOpenWs" type="button">📂 切换 / 新建记忆文件夹</button>
      <button class="btn" id="btnDreamTop" type="button">立即做梦整理</button>
      <button class="btn" id="btnRefresh" type="button">刷新</button>
    </div>
  </header>

  <nav class="navbar">
    <div class="nav-tabs">
      <button class="nav-tab active" data-view="memories" type="button">记忆库 <span class="badge" id="bActive">0</span></button>
      <button class="nav-tab" data-view="pending" type="button">待审核 <span class="badge badge-warn" id="bPending">0</span></button>
      <button class="nav-tab" data-view="bridge" type="button">网页 AI 桥接</button>
      <button class="nav-tab" data-view="dream" type="button">梦境与快照</button>
    </div>
    <div class="stats-strip">
      <span>身份<strong id="sId">0</strong></span>
      <span>项目<strong id="sProj">0</strong></span>
      <span>经验<strong id="sExp">0</strong></span>
      <span>待复核<strong id="sUnv">0</strong></span>
      <span>归档<strong id="sArc">0</strong></span>
    </div>
  </nav>

  <main class="main">
    <!-- 视图 1：记忆库 -->
    <section class="view active" id="view-memories">
      <div class="toolbar">
        <div class="pill-tabs" id="layerTabs">
          <button class="pill-tab active" data-layer="all" type="button">全部活跃</button>
          <button class="pill-tab" data-layer="identity" type="button">核心身份</button>
          <button class="pill-tab" data-layer="projects" type="button">项目上下文</button>
          <button class="pill-tab" data-layer="experience" type="button">历史经验</button>
          <button class="pill-tab" data-layer="unverified" type="button">待复核</button>
          <button class="pill-tab" data-layer="archive" type="button">归档冷存</button>
        </div>
        <div class="search-row">
          <input type="search" id="qInput" placeholder="搜索中文关键词、标题或标签..." style="width:210px" />
          <label class="muted"><input type="checkbox" id="qArchive" /> 含归档</label>
          <button class="btn btn-primary btn-sm" id="btnNewMem" type="button">+ 新建记忆</button>
        </div>
      </div>

      <div class="split">
        <div class="panel">
          <div class="list-scroll" id="memList"><div class="empty">正在加载记忆...</div></div>
        </div>
        <div class="panel" style="overflow:auto">
          <div class="row">
            <strong id="edTitleHead">选择一条记忆查看或编辑</strong>
            <span class="muted" id="edMeta"></span>
          </div>
          <div class="banner hidden" id="unvBanner">
            <span>该条目为 AI 直写更新（待复核），可确认通过或精准撤回上一版。</span>
            <div class="row-left">
              <button class="btn btn-ok btn-sm" id="btnVerify" type="button">确认通过</button>
              <button class="btn btn-warn btn-sm" id="btnRevert" type="button">撤回上一版</button>
            </div>
          </div>
          <form id="memForm" style="display:flex;flex-direction:column;gap:9px;flex:1">
            <input type="hidden" id="fId" />
            <div class="form-grid">
              <label class="field field-wide">标题<input type="text" id="fTitle" required placeholder="输入清晰简洁的记忆标题" /></label>
              <label class="field">分层
                <select id="fLayer">
                  <option value="identity">01 · 核心偏好与身份</option>
                  <option value="projects">02 · 项目与任务上下文</option>
                  <option value="experience">03 · 历史有效经验</option>
                </select>
              </label>
              <label class="field">重要度
                <select id="fImp">
                  <option value="5">5 · 极高</option>
                  <option value="4">4 · 高</option>
                  <option value="3" selected>3 · 中</option>
                  <option value="2">2 · 低</option>
                  <option value="1">1 · 参考</option>
                </select>
              </label>
              <label class="field field-wide">标签（逗号分隔）<input type="text" id="fTags" placeholder="例如：架构, 避坑, 偏好" /></label>
            </div>
            <label class="muted"><input type="checkbox" id="fPinned" /> 置顶保护（永不自动建议归档）</label>
            <label class="field" style="flex:1">正文（Markdown）
              <textarea id="fContent" rows="11" required placeholder="输入透明 Markdown 记忆内容..."></textarea>
            </label>
            <div class="alert-danger hidden" id="secAlert">
              <span id="secAlertMsg"></span>
              <button class="btn btn-warn btn-sm" id="btnRedact" type="button">一键脱敏敏感词</button>
            </div>
            <div class="row">
              <div class="row-left">
                <button class="btn btn-sm hidden" id="btnArchive" type="button">移入归档</button>
                <button class="btn btn-sm hidden" id="btnRestore" type="button">一键还原</button>
              </div>
              <button class="btn btn-primary" type="submit">保存记忆</button>
            </div>
          </form>
        </div>
      </div>
    </section>

    <!-- 视图 2：待审核 -->
    <section class="view" id="view-pending">
      <div class="row">
        <div>
          <strong>待审核队列（防污染保护）</strong>
          <div class="muted">各 AI 提交的长期记忆变更、去重合并建议与归档建议均在此审核，支持先改字再通过。</div>
        </div>
        <button class="btn btn-sm" id="btnReloadPending" type="button">刷新队列</button>
      </div>
      <div id="pendingList" class="list-scroll"></div>
    </section>

    <!-- 视图 3：网页 AI 桥接 -->
    <section class="view" id="view-bridge">
      <div class="two-col">
        <div class="panel">
          <strong>1. 一键打包上下文发给网页版 AI（豆包 / 千问 / GLM）</strong>
          <div class="row-left">
            <label class="muted"><input type="checkbox" class="blayer" value="identity" checked /> 核心身份</label>
            <label class="muted"><input type="checkbox" class="blayer" value="projects" checked /> 活跃项目</label>
            <label class="muted"><input type="checkbox" class="blayer" value="experience" /> 历史经验</label>
            <button class="btn btn-sm" id="btnGenExp" type="button">生成</button>
            <button class="btn btn-primary btn-sm" id="btnCopyExp" type="button">复制全文</button>
          </div>
          <textarea id="expText" rows="15" readonly placeholder="点击生成上下文包..."></textarea>
        </div>
        <div class="panel">
          <strong>2. 粘贴网页 AI 总结导入待审核队列</strong>
          <div class="row-left">
            <input type="text" id="impAgent" value="网页AI" style="width:120px" placeholder="来源 AI" />
            <select id="impLayer">
              <option value="auto" selected>自动分类</option>
              <option value="projects">项目上下文</option>
              <option value="experience">历史经验</option>
              <option value="identity">核心身份</option>
            </select>
            <button class="btn btn-primary btn-sm" id="btnImpRun" type="button">解析导入待审</button>
          </div>
          <textarea id="impText" rows="15" placeholder="粘贴网页 AI 返回的 memory-proposals 代码块或分条要点..."></textarea>
        </div>
      </div>
    </section>

    <!-- 视图 4：梦境与快照 -->
    <section class="view" id="view-dream">
      <div class="row">
        <div>
          <strong>离线梦境整理与本机 Git 快照</strong>
          <div class="muted">纯离线提炼会话、检查重复碎片与温和冷热归档建议，整理前自动做本机快照。</div>
        </div>
        <div class="row-left">
          <button class="btn btn-sm" id="btnReindex" type="button">重建检索索引</button>
          <button class="btn btn-primary btn-sm" id="btnDreamNow" type="button">立即执行梦境整理</button>
        </div>
      </div>
      <div class="two-col">
        <div class="panel"><strong>最近整理报告</strong><div id="dreamList" class="list-scroll"></div></div>
        <div class="panel"><strong>本机 Git 快照</strong><div class="muted" id="gitMsg"></div><div id="snapList" class="list-scroll"></div></div>
      </div>
    </section>
  </main>
</div>

<!-- 切换 / 新建记忆文件夹弹窗 -->
<div class="modal-bg hidden" id="wsModal">
  <div class="modal">
    <div class="row">
      <strong>📂 切换或新建本地记忆文件夹</strong>
      <button class="btn btn-sm" id="btnCloseWs" type="button">关闭</button>
    </div>
    <div class="card">
      <span class="muted">当前正在使用：</span>
      <div class="ws-path" id="wsCurPath">-</div>
    </div>
    <div class="card" style="border-color:rgba(59,130,246,0.45)">
      <div class="row-left">
        <button class="btn btn-primary" id="btnPickNative" type="button">📂 打开系统窗口选择 / 新建文件夹</button>
      </div>
      <span class="muted">由独立子进程弹出置顶系统选择框（窗口内自带“新建文件夹”按钮），选完自动热切换。</span>
    </div>
    <form id="wsForm" style="display:flex;flex-direction:column;gap:8px">
      <label class="field">或者直接输入本地文件夹路径（不存在可自动新建）
        <input type="text" id="wsInput" placeholder="例如：D:\\我的AI记忆库 或 E:\\项目记忆" />
      </label>
      <div class="row">
        <label class="muted"><input type="checkbox" id="wsCreate" checked /> 不存在时自动新建并初始化</label>
        <button class="btn" type="submit">切换 / 新建</button>
      </div>
    </form>
    <div>
      <div class="muted" style="margin-bottom:6px">最近使用过的记忆文件夹（随时一键切回原有记忆库）：</div>
      <div id="wsRecent" style="display:flex;flex-direction:column;gap:6px;max-height:190px;overflow:auto"></div>
    </div>
  </div>
</div>

<div class="toast hidden" id="toast"></div>

<script>
(function () {
  "use strict";

  const $ = (s) => document.querySelector(s);
  const $$ = (s) => Array.from(document.querySelectorAll(s));

  const state = {
    view: "memories",
    layer: "all",
    q: "",
    incArchive: false,
    memories: [],
    selected: null,
    proposals: [],
    reports: [],
    snapshots: { available: false, notice: "", snapshots: [] },
    workspace: { active_root: "", recent_roots: [] },
    stats: {},
  };

  let rpcId = 1;
  const pendingRpc = new Map();
  let connected = false;

  function applyHostContext(ctx) {
    if (!ctx) return;
    if (ctx.theme) {
      document.documentElement.setAttribute("data-theme", ctx.theme);
      document.documentElement.style.colorScheme = ctx.theme;
    }
    const vars = ctx.styles && ctx.styles.variables;
    if (vars && typeof vars === "object") {
      for (const [k, v] of Object.entries(vars)) {
        if (typeof v === "string") document.documentElement.style.setProperty(k, v);
      }
    }
  }

  function postRpc(msg) {
    window.parent.postMessage(msg, "*");
  }

  function sendRequest(method, params) {
    return new Promise((resolve, reject) => {
      const id = rpcId++;
      const timer = setTimeout(() => {
        pendingRpc.delete(id);
        reject(new Error("MCP App 请求超时：" + method));
      }, 190000);
      pendingRpc.set(id, { resolve, reject, timer });
      postRpc({ jsonrpc: "2.0", id, method, params: params || {} });
    });
  }

  async function callTool(name, args) {
    const res = await sendRequest("tools/call", { name, arguments: args || {} });
    if (res && res.isError) {
      const txt = (res.content && res.content[0] && res.content[0].text) || "操作失败";
      const err = new Error(txt);
      err.structured = res.structuredContent || null;
      throw err;
    }
    if (res && res.structuredContent !== undefined) return res.structuredContent;
    const txt = res && res.content && res.content[0] && res.content[0].text;
    if (txt) {
      try { return JSON.parse(txt); } catch (_) { return { text: txt }; }
    }
    return {};
  }

  window.addEventListener("message", (event) => {
    const msg = event.data;
    if (!msg || typeof msg !== "object" || msg.jsonrpc !== "2.0") return;

    // 响应宿主 ping 或请求
    if (msg.id !== undefined && msg.method) {
      if (msg.method === "ping") {
        postRpc({ jsonrpc: "2.0", id: msg.id, result: {} });
      } else {
        postRpc({ jsonrpc: "2.0", id: msg.id, error: { code: -32601, message: "Method not found" } });
      }
      return;
    }

    // 处理我方发出的请求回包
    if (msg.id !== undefined && pendingRpc.has(msg.id)) {
      const entry = pendingRpc.get(msg.id);
      pendingRpc.delete(msg.id);
      clearTimeout(entry.timer);
      if (msg.error) entry.reject(new Error(msg.error.message || "RPC 错误"));
      else entry.resolve(msg.result);
      return;
    }

    // 处理宿主通知
    if (msg.method === "ui/notifications/host-context-changed") {
      applyHostContext(msg.params);
    } else if (msg.method === "ui/notifications/tool-result") {
      const sc = msg.params && msg.params.structuredContent;
      if (sc && sc.workspace) {
        hydrateDashboard(sc);
      }
    }
  });

  let toastTimer = null;
  function toast(text, kind) {
    const el = $("#toast");
    el.textContent = text;
    el.className = "toast" + (kind ? " " + kind : "");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.add("hidden"), 3200);
  }

  function esc(s) {
    return String(s || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");
  }

  function renderStats(st) {
    if (!st) return;
    state.stats = st;
    $("#bActive").textContent = st.total_active ?? 0;
    $("#bPending").textContent = st.pending_proposals ?? 0;
    $("#sId").textContent = st.identity ?? 0;
    $("#sProj").textContent = st.projects ?? 0;
    $("#sExp").textContent = st.experience ?? 0;
    $("#sUnv").textContent = st.unverified ?? 0;
    $("#sArc").textContent = st.archive ?? 0;
  }

  function renderWorkspace() {
    const cur = state.workspace.active_root || "-";
    $("#topPath").textContent = "数据目录：" + cur;
    $("#wsCurPath").textContent = cur;
    const rec = state.workspace.recent_roots || [];
    const box = $("#wsRecent");
    if (!rec.length) {
      box.innerHTML = '<div class="muted">暂无历史记录</div>';
      return;
    }
    box.innerHTML = rec.map((p) => {
      const isCur = p.toLowerCase() === cur.toLowerCase();
      return `<div class="ws-item ${isCur ? "cur" : ""}">
        <span class="ws-path">${esc(p)}</span>
        ${isCur ? '<span class="tag tag-accent">当前使用</span>' : `<button class="btn btn-sm ws-go" data-path="${esc(p)}" type="button">一键切换</button>`}
      </div>`;
    }).join("");
    box.querySelectorAll(".ws-go").forEach((b) => {
      b.addEventListener("click", () => doSwitchWs(b.dataset.path, false));
    });
  }

  function renderMemories() {
    const box = $("#memList");
    if (!state.memories.length) {
      box.innerHTML = '<div class="empty">当前筛选下暂无记忆条目。</div>';
      return;
    }
    box.innerHTML = state.memories.map((d) => {
      const sel = state.selected && state.selected.id === d.id;
      const tags = (d.tags || []).slice(0, 3).map((t) => `<span class="tag">#${esc(t)}</span>`).join("");
      const unv = d.review_status === "unverified" ? '<span class="tag tag-warn">待复核</span>' : "";
      const snip = d.snippet || (d.content || "").slice(0, 110);
      return `<div class="mem-item ${sel ? "selected" : ""}" data-id="${esc(d.id)}">
        <div class="mem-item-head">
          <span>${esc(d.title)}</span>
          <span class="tag tag-accent">${esc(d.layer_label || d.layer)}</span>
        </div>
        <div class="mem-item-meta">${unv}${tags}<span>重要度 ${d.importance}/5</span></div>
        <div class="mem-snippet">${esc(snip)}</div>
      </div>`;
    }).join("");
    box.querySelectorAll(".mem-item").forEach((el) => {
      el.addEventListener("click", () => {
        const found = state.memories.find((x) => x.id === el.dataset.id);
        if (found) fillEditor(found);
      });
    });
  }

  function fillEditor(doc) {
    state.selected = doc || null;
    $("#secAlert").classList.add("hidden");
    if (!doc) {
      $("#edTitleHead").textContent = "新建记忆";
      $("#edMeta").textContent = "保存后写入本地透明 Markdown";
      $("#fId").value = "";
      $("#fTitle").value = "";
      $("#fLayer").value = "projects";
      $("#fImp").value = "3";
      $("#fTags").value = "";
      $("#fPinned").checked = false;
      $("#fContent").value = "";
      $("#unvBanner").classList.add("hidden");
      $("#btnArchive").classList.add("hidden");
      $("#btnRestore").classList.add("hidden");
      renderMemories();
      return;
    }
    $("#edTitleHead").textContent = doc.title;
    $("#edMeta").textContent = `ID: ${doc.id} · 更新: ${(doc.updated_at || "").slice(0, 19).replace("T", " ")}`;
    $("#fId").value = doc.id;
    $("#fTitle").value = doc.title || "";
    $("#fLayer").value = doc.layer || "experience";
    $("#fImp").value = String(doc.importance || 3);
    $("#fTags").value = (doc.tags || []).join(", ");
    $("#fPinned").checked = Boolean(doc.pinned);
    $("#fContent").value = doc.content || "";
    $("#unvBanner").classList.toggle("hidden", doc.review_status !== "unverified");
    $("#btnRevert").classList.toggle("hidden", !doc.has_revert_snapshot);
    $("#btnArchive").classList.toggle("hidden", Boolean(doc.archived));
    $("#btnRestore").classList.toggle("hidden", !doc.archived);
    renderMemories();
  }

  function renderPending() {
    const box = $("#pendingList");
    if (!state.proposals.length) {
      box.innerHTML = '<div class="empty">当前待审核队列为空，一切干净有序。</div>';
      return;
    }
    box.innerHTML = state.proposals.map((p) => `
      <div class="card" data-pid="${esc(p.proposal_id)}">
        <div class="row">
          <div class="row-left">
            <span class="tag tag-warn">${esc(p.action)}</span>
            <strong>${esc(p.title)}</strong>
          </div>
          <span class="muted">来源：${esc(p.source_agent)}</span>
        </div>
        <div class="muted">理由：${esc(p.reason || "无")}</div>
        <div class="form-grid">
          <label class="field">标题<input type="text" class="p-title" value="${esc(p.title)}" /></label>
          <label class="field">分层
            <select class="p-layer">
              <option value="identity" ${p.layer === "identity" ? "selected" : ""}>核心身份</option>
              <option value="projects" ${p.layer === "projects" ? "selected" : ""}>项目上下文</option>
              <option value="experience" ${p.layer === "experience" ? "selected" : ""}>历史经验</option>
            </select>
          </label>
        </div>
        <textarea class="p-content" rows="4">${esc(p.content || "")}</textarea>
        <div class="row-left">
          <button class="btn btn-ok btn-sm p-ok" type="button">审核通过</button>
          <button class="btn btn-danger btn-sm p-no" type="button">驳回</button>
        </div>
      </div>
    `).join("");

    box.querySelectorAll(".card").forEach((card) => {
      const pid = card.dataset.pid;
      card.querySelector(".p-ok").addEventListener("click", async () => {
        try {
          await callTool("app_review_proposal", {
            proposal_id: pid,
            decision: "approve",
            overrides: {
              title: card.querySelector(".p-title").value.trim(),
              layer: card.querySelector(".p-layer").value,
              content: card.querySelector(".p-content").value,
            },
          });
          toast("已审核通过并入库", "ok");
          await reloadDashboard();
        } catch (e) { toast(e.message, "err"); }
      });
      card.querySelector(".p-no").addEventListener("click", async () => {
        try {
          await callTool("app_review_proposal", { proposal_id: pid, decision: "reject" });
          toast("已驳回该提案", "ok");
          await reloadDashboard();
        } catch (e) { toast(e.message, "err"); }
      });
    });
  }

  function renderDream() {
    const dbox = $("#dreamList");
    if (!state.reports.length) {
      dbox.innerHTML = '<div class="empty">尚无整理报告，点右上角可立即执行。</div>';
    } else {
      dbox.innerHTML = state.reports.map((r) => `
        <div class="card">
          <div class="row"><strong>${esc(r.report_id)}</strong><span class="muted">${esc(r.created_at)}</span></div>
          <pre class="report">${esc(r.markdown)}</pre>
        </div>
      `).join("");
    }
    $("#gitMsg").textContent = state.snapshots.notice || "";
    const snaps = state.snapshots.snapshots || [];
    $("#snapList").innerHTML = snaps.length
      ? snaps.map((s) => `<div class="ws-item"><span><strong>${esc(s.hash)}</strong> ${esc(s.message)}</span><span class="muted">${esc(s.date)}</span></div>`).join("")
      : '<div class="empty">暂无本地 Git 快照。</div>';
  }

  function hydrateDashboard(data) {
    if (!data) return;
    if (data.workspace) {
      state.workspace = data.workspace;
      renderWorkspace();
    }
    if (data.stats) renderStats(data.stats);
    if (Array.isArray(data.memories)) {
      state.memories = data.memories;
      const curId = state.selected && state.selected.id;
      const keep = curId ? state.memories.find((m) => m.id === curId) : state.memories[0];
      fillEditor(keep || null);
    }
    if (Array.isArray(data.proposals)) {
      state.proposals = data.proposals;
      renderPending();
    }
    if (Array.isArray(data.reports)) state.reports = data.reports;
    if (data.snapshots) state.snapshots = data.snapshots;
    renderDream();
  }

  async function reloadDashboard() {
    const data = await callTool("app_get_dashboard", {
      layer: state.layer,
      query: state.q,
      include_archive: state.incArchive || state.layer === "archive",
    });
    hydrateDashboard(data);
  }

  async function doSwitchWs(pathStr, createIfMissing) {
    if (!pathStr || !pathStr.trim()) {
      toast("请先输入本地文件夹路径", "err");
      return;
    }
    try {
      toast("正在安全释放旧索引并切换记忆文件夹...");
      const res = await callTool("app_workspace_manage", {
        action: "switch",
        path: pathStr.trim(),
        create_if_missing: Boolean(createIfMissing),
      });
      $("#wsModal").classList.add("hidden");
      state.selected = null;
      await reloadDashboard();
      toast((res.created ? "已新建并切换到：" : "已切换到：") + res.active_root, "ok");
    } catch (e) { toast(e.message, "err"); }
  }

  async function doPickWs() {
    try {
      toast("已弹出置顶系统文件夹选择窗口...");
      const res = await callTool("app_workspace_manage", { action: "pick" });
      if (res.cancelled) {
        toast("已取消选择文件夹");
        return;
      }
      $("#wsModal").classList.add("hidden");
      state.selected = null;
      await reloadDashboard();
      toast((res.created ? "已新建并切换到：" : "已切换到：") + res.active_root, "ok");
    } catch (e) { toast(e.message, "err"); }
  }

  async function doDream() {
    try {
      toast("正在执行离线梦境整理...");
      const res = await callTool("app_workspace_manage", { action: "dream" });
      await reloadDashboard();
      const st = (res.report && res.report.stats) || {};
      toast(`整理完成：新建议 ${st.session_proposals_created || 0}、合并 ${st.merge_proposals_created || 0}、归档 ${st.archive_proposals_created || 0}`, "ok");
    } catch (e) { toast(e.message, "err"); }
  }

  function bindUI() {
    $$(".nav-tab").forEach((btn) => {
      btn.addEventListener("click", () => {
        state.view = btn.dataset.view;
        $$(".nav-tab").forEach((b) => b.classList.toggle("active", b === btn));
        $$(".view").forEach((v) => v.classList.toggle("active", v.id === "view-" + state.view));
        if (state.view === "bridge" && !$("#expText").value) $("#btnGenExp").click();
      });
    });

    $$("#layerTabs .pill-tab").forEach((tab) => {
      tab.addEventListener("click", () => {
        $$("#layerTabs .pill-tab").forEach((t) => t.classList.remove("active"));
        tab.classList.add("active");
        state.layer = tab.dataset.layer;
        reloadDashboard().catch((e) => toast(e.message, "err"));
      });
    });

    let qTimer = null;
    $("#qInput").addEventListener("input", (e) => {
      state.q = e.target.value;
      clearTimeout(qTimer);
      qTimer = setTimeout(() => reloadDashboard().catch((err) => toast(err.message, "err")), 240);
    });
    $("#qArchive").addEventListener("change", (e) => {
      state.incArchive = e.target.checked;
      reloadDashboard().catch((err) => toast(err.message, "err"));
    });

    $("#btnNewMem").addEventListener("click", () => fillEditor(null));
    $("#btnRefresh").addEventListener("click", () => reloadDashboard().then(() => toast("已刷新", "ok")).catch((e) => toast(e.message, "err")));
    $("#btnReloadPending").addEventListener("click", () => reloadDashboard().catch((e) => toast(e.message, "err")));
    $("#btnDreamTop").addEventListener("click", doDream);
    $("#btnDreamNow").addEventListener("click", doDream);

    $("#btnOpenWs").addEventListener("click", () => {
      $("#wsModal").classList.remove("hidden");
      renderWorkspace();
    });
    $("#btnCloseWs").addEventListener("click", () => $("#wsModal").classList.add("hidden"));
    $("#wsModal").addEventListener("click", (e) => { if (e.target.id === "wsModal") $("#wsModal").classList.add("hidden"); });
    $("#btnPickNative").addEventListener("click", doPickWs);
    $("#wsForm").addEventListener("submit", (e) => {
      e.preventDefault();
      doSwitchWs($("#wsInput").value, $("#wsCreate").checked);
    });

    $("#memForm").addEventListener("submit", async (e) => {
      e.preventDefault();
      try {
        const tags = $("#fTags").value.split(/[,，]/).map((s) => s.trim()).filter(Boolean);
        const res = await callTool("app_save_memory", {
          action: "save",
          doc_id: $("#fId").value || null,
          title: $("#fTitle").value.trim(),
          layer: $("#fLayer").value,
          importance: Number($("#fImp").value || 3),
          tags,
          pinned: $("#fPinned").checked,
          content: $("#fContent").value,
        });
        $("#secAlert").classList.add("hidden");
        state.selected = res.memory || null;
        await reloadDashboard();
        toast("记忆已保存", "ok");
      } catch (err) {
        if (err.structured && err.structured.code === "SECRET_BLOCKED") {
          $("#secAlertMsg").textContent = err.message;
          $("#secAlert").classList.remove("hidden");
        }
        toast(err.message, "err");
      }
    });

    $("#btnRedact").addEventListener("click", async () => {
      try {
        const res = await callTool("app_save_memory", { action: "redact", content: $("#fContent").value });
        $("#fContent").value = res.text || "";
        $("#secAlert").classList.add("hidden");
        toast("已脱敏敏感词，可重新保存", "ok");
      } catch (e) { toast(e.message, "err"); }
    });

    $("#btnArchive").addEventListener("click", async () => {
      if (!state.selected) return;
      try {
        await callTool("app_save_memory", { action: "archive", doc_id: state.selected.id });
        toast("已移入 99_archive 冷存", "ok");
        await reloadDashboard();
      } catch (e) { toast(e.message, "err"); }
    });
    $("#btnRestore").addEventListener("click", async () => {
      if (!state.selected) return;
      try {
        await callTool("app_save_memory", { action: "restore", doc_id: state.selected.id });
        toast("已还原回活跃层", "ok");
        await reloadDashboard();
      } catch (e) { toast(e.message, "err"); }
    });
    $("#btnVerify").addEventListener("click", async () => {
      if (!state.selected) return;
      try {
        await callTool("app_save_memory", { action: "verify", doc_id: state.selected.id });
        toast("已确认通过", "ok");
        await reloadDashboard();
      } catch (e) { toast(e.message, "err"); }
    });
    $("#btnRevert").addEventListener("click", async () => {
      if (!state.selected) return;
      try {
        await callTool("app_save_memory", { action: "revert", doc_id: state.selected.id });
        toast("已撤回上一版", "ok");
        await reloadDashboard();
      } catch (e) { toast(e.message, "err"); }
    });

    $("#btnReindex").addEventListener("click", async () => {
      try {
        const res = await callTool("app_workspace_manage", { action: "rebuild_index" });
        toast("索引重建完成，共 " + (res.indexed_count || 0) + " 条", "ok");
      } catch (e) { toast(e.message, "err"); }
    });

    $("#btnGenExp").addEventListener("click", async () => {
      try {
        const layers = $$(".blayer:checked").map((el) => el.value);
        const res = await callTool("app_workspace_manage", { action: "bridge_export", layers });
        $("#expText").value = res.prompt || "";
        toast("已生成上下文包", "ok");
      } catch (e) { toast(e.message, "err"); }
    });
    $("#btnCopyExp").addEventListener("click", async () => {
      const txt = $("#expText").value;
      if (!txt) return;
      try {
        await navigator.clipboard.writeText(txt);
        toast("已复制到剪贴板", "ok");
      } catch (_) {
        $("#expText").select();
        document.execCommand("copy");
        toast("已复制到剪贴板", "ok");
      }
    });
    $("#btnImpRun").addEventListener("click", async () => {
      const text = $("#impText").value.trim();
      if (!text) return toast("请先粘贴总结文本", "err");
      try {
        const res = await callTool("app_workspace_manage", {
          action: "bridge_import",
          text,
          source_agent: $("#impAgent").value.trim() || "web_ai",
          default_layer: $("#impLayer").value,
        });
        $("#impText").value = "";
        await reloadDashboard();
        toast(res.message || "已导入待审队列", "ok");
      } catch (e) { toast(e.message, "err"); }
    });
  }

  async function boot() {
    bindUI();
    try {
      const initRes = await sendRequest("ui/initialize", {
        appInfo: { name: "local-memory-v5", version: "5.2.0" },
        appCapabilities: {},
        protocolVersion: "2026-01-26",
      });
      connected = true;
      if (initRes && initRes.hostContext) applyHostContext(initRes.hostContext);
      postRpc({ jsonrpc: "2.0", method: "ui/notifications/initialized", params: {} });
      await reloadDashboard();
    } catch (err) {
      $("#topPath").textContent = "连接宿主失败：" + err.message;
      toast("初始化失败：" + err.message, "err");
    }
  }

  boot();
})();
</script>
</body>
</html>
"""
