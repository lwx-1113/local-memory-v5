"""标准 MCP（Model Context Protocol）JSON-RPC 2.0 核心协议路由。"""

from __future__ import annotations

import json
import os
import urllib.request
from pathlib import Path
from typing import Any

from . import __version__
from .bridge import MultiAIBridge
from .config import load_workspace_pointer, resolve_root, save_workspace_pointer
from .dream import DreamEngine
from .folder_picker import pick_folder_via_subprocess, prepare_target_folder
from .mcp_app_ui import MCP_APP_MIME, MCP_APP_URI, build_mcp_app_html
from .security import SecretBlockedError
from .store import MemoryStore


MCP_TOOLS: list[dict[str, Any]] = [
    {
        "name": "memory_get_bootstrap",
        "description": (
            "获取本地共享记忆库的启动上下文：包含 MASTER_RULES 核心纪律、01_identity 核心身份与偏好、"
            "02_projects 活跃项目摘要及 03_experience 经验目录。自动排除 99_archive 冷存，适合任何 AI 启动任务时首选调用。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "max_chars": {
                    "type": "integer",
                    "description": "最大返回字符数（默认 6000）",
                    "default": 6000,
                }
            },
        },
    },
    {
        "name": "memory_search",
        "description": "使用离线中文 FTS5 索引检索记忆库。默认仅搜索活跃层，严禁无故开启 include_archive。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "中文或英文搜索关键词"},
                "layer": {
                    "type": "string",
                    "enum": ["all", "identity", "projects", "experience", "archive"],
                    "description": "限定层级（默认 all，且默认不含 archive）",
                    "default": "all",
                },
                "include_archive": {
                    "type": "boolean",
                    "description": "是否包含 99_archive 深层归档（默认 false）",
                    "default": False,
                },
                "tag": {"type": "string", "description": "可选标签过滤"},
                "limit": {"type": "integer", "description": "最大返回条数（默认 10）", "default": 10},
            },
            "required": ["query"],
        },
    },
    {
        "name": "memory_read",
        "description": "按文档 ID 读取单条完整记忆正文，并自动更新该记忆的访问热度与时间戳。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "doc_id": {"type": "string", "description": "记忆文档 ID"}
            },
            "required": ["doc_id"],
        },
    },
    {
        "name": "memory_propose",
        "description": (
            "向本地共享记忆库提交新增或更新。遵守分级防污染策略："
            "identity/experience 及修改删除操作一律进入待审核队列；"
            "仅 layer='projects' 且 direct_if_allowed=true 时可直写活跃层（自动备份上一版供用户一键撤回，并带待复核标记）。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["create", "update", "archive"],
                    "default": "create",
                },
                "layer": {
                    "type": "string",
                    "enum": ["identity", "projects", "experience"],
                },
                "title": {"type": "string", "description": "简洁明确的记忆标题"},
                "content": {"type": "string", "description": "精炼的 Markdown 正文内容"},
                "tags": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "关键词标签列表",
                },
                "importance": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 5,
                    "default": 3,
                },
                "target_id": {
                    "type": "string",
                    "description": "更新或归档已有记忆时的目标文档 ID",
                },
                "reason": {"type": "string", "description": "变更理由说明"},
                "source_agent": {
                    "type": "string",
                    "description": "当前调用方模型/客户端名称（如 gemini / claude / cursor / glm）",
                    "default": "mcp_agent",
                },
                "direct_if_allowed": {
                    "type": "boolean",
                    "description": "仅对 projects 生效：是否直接写入活跃层并打“待复核”标记以便立即切换模型",
                    "default": False,
                },
            },
            "required": ["layer", "title", "content"],
        },
    },
    {
        "name": "memory_log_session",
        "description": "在阶段性任务或会话结束时记录 3~8 条高价值摘要至暂存区，供梦境整理引擎提炼并生成待审建议。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "topic": {"type": "string", "description": "本次会话主题"},
                "summary": {"type": "string", "description": "精炼会话总结"},
                "highlights": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "关键事实、决策或踩坑要点列表",
                },
                "source_agent": {"type": "string", "default": "mcp_agent"},
            },
            "required": ["summary"],
        },
    },
    {
        "name": "memory_run_dream",
        "description": "手动触发一次离线梦境整理（处理会话暂存、去重检测、温和冷热归档建议并创建 Git 快照）。",
        "inputSchema": {
            "type": "object",
            "properties": {},
        },
    },
    {
        "name": "open_memory_console",
        "title": "本地记忆库",
        "description": "在 Antigravity 左侧边栏或右侧面板中打开本地共享记忆库 V5 可视化中文面板（浏览记忆、审核提案、梦境整理与切换/新建本地记忆文件夹）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "layer": {
                    "type": "string",
                    "enum": ["all", "identity", "projects", "experience", "unverified", "archive"],
                    "default": "all",
                }
            },
        },
        "_meta": {
            "ui": {"resourceUri": MCP_APP_URI},
            "ui/resourceUri": MCP_APP_URI,
            "com.google.antigravity/ui": {
                "entrypoints": [
                    {"type": "global", "title": "本地记忆库"},
                    {"type": "aux_pane", "title": "本地记忆库"},
                ]
            },
        },
    },
    {
        "name": "app_get_dashboard",
        "description": "仅供本地记忆库 MCP App 面板内部读取仪表盘数据（模型不可见）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "layer": {"type": "string", "default": "all"},
                "query": {"type": "string", "default": ""},
                "include_archive": {"type": "boolean", "default": False},
            },
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "app_save_memory",
        "description": "仅供本地记忆库 MCP App 面板内部执行记忆保存、脱敏、归档、还原、确认或撤回（模型不可见）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["save", "redact", "archive", "restore", "verify", "revert"]},
                "doc_id": {"type": ["string", "null"]},
                "title": {"type": "string"},
                "layer": {"type": "string"},
                "content": {"type": "string"},
                "tags": {"type": "array", "items": {"type": "string"}},
                "importance": {"type": "integer"},
                "pinned": {"type": "boolean"},
            },
            "required": ["action"],
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "app_review_proposal",
        "description": "仅供本地记忆库 MCP App 面板内部审核待审提案（模型不可见）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "proposal_id": {"type": "string"},
                "decision": {"type": "string", "enum": ["approve", "reject"]},
                "overrides": {"type": "object"},
                "note": {"type": "string"},
            },
            "required": ["proposal_id", "decision"],
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
    {
        "name": "app_workspace_manage",
        "description": "仅供本地记忆库 MCP App 面板内部切换/新建记忆文件夹、梦境整理与网页 AI 桥接（模型不可见）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["pick", "switch", "dream", "rebuild_index", "bridge_export", "bridge_import"],
                },
                "path": {"type": "string"},
                "create_if_missing": {"type": "boolean", "default": False},
                "layers": {"type": "array", "items": {"type": "string"}},
                "text": {"type": "string"},
                "source_agent": {"type": "string"},
                "default_layer": {"type": "string"},
            },
            "required": ["action"],
        },
        "_meta": {"ui": {"visibility": ["app"]}},
    },
]


MCP_RESOURCES: list[dict[str, Any]] = [
    {
        "uri": "memory://master-rules",
        "name": "MASTER_RULES.md",
        "description": "本地共享记忆系统统一最高规则（所有 AI 启动前必读）",
        "mimeType": "text/markdown",
    },
    {
        "uri": "memory://bootstrap",
        "name": "Active Memory Bootstrap",
        "description": "当前活跃层记忆引导摘要（自动排除 99_archive）",
        "mimeType": "text/markdown",
    },
    {
        "uri": MCP_APP_URI,
        "name": "Local Memory V5 Console",
        "description": "本地共享记忆库 V5 纯离线中文交互面板（支持左侧边栏与右侧面板）",
        "mimeType": MCP_APP_MIME,
        "_meta": {"ui": {"prefersBorder": False}},
    },
]


class MCPHandler:
    """无状态 JSON-RPC 2.0 请求处理器，复用于 stdio 与本地 HTTP MCP。"""

    def __init__(self, store: MemoryStore, *, follow_pointer: bool = False) -> None:
        self.store = store
        self.dream = DreamEngine(store)
        self.bridge = MultiAIBridge(store)
        self.follow_pointer = follow_pointer

    def _sync_workspace_if_needed(self) -> None:
        """当启用目录指针跟随模式时，若用户在控制台切换了记忆文件夹，自动释放旧连接并热切换。"""
        if not self.follow_pointer:
            return
        try:
            target = resolve_root(None)
            if target != self.store.paths.root and target.exists() and target.is_dir():
                old_store = self.store
                new_store = MemoryStore(target)
                new_store.ensure_initialized(seed_defaults=False)
                self.store = new_store
                self.dream = DreamEngine(new_store)
                self.bridge = MultiAIBridge(new_store)
                old_store.close()
        except Exception:
            pass

    def _get_workspace_snapshot(self) -> dict[str, Any]:
        current = str(self.store.paths.root)
        ptr = load_workspace_pointer()
        recent = list(ptr.get("recent_roots") or [])
        norm_cur = os.path.normpath(current).lower() if os.name == "nt" else os.path.normpath(current)
        if not any((os.path.normpath(r).lower() if os.name == "nt" else os.path.normpath(r)) == norm_cur for r in recent):
            recent.insert(0, current)
        return {"active_root": current, "recent_roots": recent}

    def _notify_local_http_console_switch(self, target: Path) -> None:
        """若本机 18765 浏览器控制台也在运行，顺带异步热同步其当前目录（失败忽略，不阻塞）。"""
        try:
            host = str(self.store.config.get("server", {}).get("host") or "127.0.0.1")
            port = int(self.store.config.get("server", {}).get("port") or 18765)
            body = json.dumps({"path": str(target), "create_if_missing": False}).encode("utf-8")
            req = urllib.request.Request(
                f"http://{host}:{port}/api/workspace/switch",
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=0.35):
                pass
        except Exception:
            pass

    def _switch_store_to(self, path_str: str, *, create_if_missing: bool) -> dict[str, Any]:
        raw = (path_str or "").strip().strip('"').strip("'")
        existed_before = Path(raw).expanduser().exists() if raw else False
        target = prepare_target_folder(path_str, create_if_missing=create_if_missing)
        old_store = self.store
        if target != old_store.paths.root:
            new_store = MemoryStore(target)
            new_store.ensure_initialized(seed_defaults=True)
            new_dream = DreamEngine(new_store)
            new_bridge = MultiAIBridge(new_store)
            try:
                new_bridge.generate_configs(write_files=True)
            except Exception:
                pass
            self.store = new_store
            self.dream = new_dream
            self.bridge = new_bridge
            old_store.close()
        else:
            old_store.ensure_initialized(seed_defaults=True)
        save_workspace_pointer(target)
        self._notify_local_http_console_switch(target)
        ws = self._get_workspace_snapshot()
        return {**ws, "created": not existed_before, "stats": self.store.get_stats()}

    def _build_dashboard_payload(
        self,
        *,
        layer: str = "all",
        query: str = "",
        include_archive: bool = False,
    ) -> dict[str, Any]:
        q = (query or "").strip()
        if q:
            items = self.store.search(
                q,
                layer="all" if layer == "unverified" else layer,
                include_archive=bool(include_archive or layer == "archive"),
                limit=40,
            )
            if layer == "unverified":
                items = [d for d in items if d.get("review_status") == "unverified"]
        else:
            if layer == "unverified":
                items = self.store.list_memories(layer="all", include_archive=False, review_status="unverified")
            else:
                items = self.store.list_memories(
                    layer=layer,
                    include_archive=bool(include_archive or layer == "archive"),
                )
        return {
            "workspace": self._get_workspace_snapshot(),
            "stats": self.store.get_stats(),
            "memories": items,
            "proposals": self.store.list_proposals(),
            "reports": self.dream.list_reports(limit=10),
            "snapshots": self.store.git.list_snapshots(limit=15),
        }

    def handle_request(self, payload: dict[str, Any]) -> dict[str, Any] | None:
        """处理单条 JSON-RPC 请求；对于通知（无 id）返回 None。"""
        self._sync_workspace_if_needed()
        if not isinstance(payload, dict):
            return self._error(None, -32600, "Invalid Request")

        req_id = payload.get("id")
        method = payload.get("method")
        params = payload.get("params") or {}

        # JSON-RPC 通知无需响应
        if method and method.startswith("notifications/"):
            return None
        if req_id is None and method == "initialized":
            return None

        try:
            if method == "initialize":
                client_ver = params.get("protocolVersion") or "2024-11-05"
                return self._ok(
                    req_id,
                    {
                        "protocolVersion": client_ver,
                        "capabilities": {
                            "tools": {"listChanged": False},
                            "resources": {"subscribe": False, "listChanged": False},
                            "extensions": {
                                "io.modelcontextprotocol/ui": {
                                    "mimeTypes": [MCP_APP_MIME],
                                }
                            },
                        },
                        "serverInfo": {
                            "name": "local-memory-v5",
                            "version": __version__,
                        },
                    },
                )
            if method == "ping":
                return self._ok(req_id, {})
            if method == "tools/list":
                return self._ok(req_id, {"tools": MCP_TOOLS})
            if method == "tools/call":
                return self._handle_tool_call(req_id, params)
            if method == "resources/list":
                return self._ok(req_id, {"resources": MCP_RESOURCES})
            if method == "resources/read":
                return self._handle_resource_read(req_id, params)
            return self._error(req_id, -32601, f"Method not found: {method}")
        except SecretBlockedError as exc:
            return self._ok(
                req_id,
                {
                    "isError": True,
                    "content": [{"type": "text", "text": str(exc)}],
                    "structuredContent": {
                        "code": "SECRET_BLOCKED",
                        "findings": [f.label for f in exc.findings],
                    },
                },
            )
        except Exception as exc:
            return self._error(req_id, -32000, str(exc))

    def _handle_tool_call(self, req_id: Any, params: dict[str, Any]) -> dict[str, Any]:
        name = params.get("name")
        args = params.get("arguments") or {}
        if not isinstance(args, dict):
            return self._error(req_id, -32602, "Tool arguments must be an object")

        if name == "memory_get_bootstrap":
            res = self.store.get_bootstrap(max_chars=int(args.get("max_chars", 6000)))
            return self._tool_result(req_id, res["bootstrap_markdown"], structured=res)

        if name == "memory_search":
            items = self.store.search(
                query=str(args.get("query") or ""),
                layer=args.get("layer"),
                include_archive=bool(args.get("include_archive", False)),
                tag=args.get("tag"),
                limit=int(args.get("limit", 10)),
            )
            return self._tool_result(req_id, json.dumps(items, ensure_ascii=False, indent=2), structured={"items": items})

        if name == "memory_read":
            doc_id = str(args.get("doc_id") or "").strip()
            doc = self.store.get_memory(doc_id, touch_access=True)
            if not doc:
                return self._ok(
                    req_id,
                    {"isError": True, "content": [{"type": "text", "text": f"未找到记忆文档：{doc_id}"}]},
                )
            return self._tool_result(req_id, json.dumps(doc, ensure_ascii=False, indent=2), structured=doc)

        if name == "memory_propose":
            res = self.store.propose_change(
                action=str(args.get("action") or "create"),
                layer=str(args.get("layer") or ""),
                title=str(args.get("title") or ""),
                content=str(args.get("content") or ""),
                tags=args.get("tags"),
                importance=int(args.get("importance", 3)),
                target_id=args.get("target_id"),
                reason=str(args.get("reason") or ""),
                source_agent=str(args.get("source_agent") or "mcp_agent"),
                direct_if_allowed=bool(args.get("direct_if_allowed", False)),
            )
            return self._tool_result(req_id, json.dumps(res, ensure_ascii=False, indent=2), structured=res)

        if name == "memory_log_session":
            res = self.store.log_session(
                topic=str(args.get("topic") or "会话摘要"),
                summary=str(args.get("summary") or ""),
                highlights=args.get("highlights"),
                source_agent=str(args.get("source_agent") or "mcp_agent"),
            )
            return self._tool_result(req_id, json.dumps(res, ensure_ascii=False, indent=2), structured=res)

        if name == "memory_run_dream":
            report = self.dream.run(trigger="mcp")
            return self._tool_result(req_id, report["markdown"], structured=report)

        if name == "open_memory_console":
            layer = str(args.get("layer") or "all")
            dash = self._build_dashboard_payload(layer=layer, query="", include_archive=(layer == "archive"))
            st = dash["stats"]
            summary_txt = (
                f"已打开本地共享记忆库 V5 面板（当前目录：{dash['workspace']['active_root']}，"
                f"活跃记忆 {st['total_active']} 条，待审核 {st['pending_proposals']} 条）。"
            )
            return self._tool_result(req_id, summary_txt, structured=dash)

        if name == "app_get_dashboard":
            dash = self._build_dashboard_payload(
                layer=str(args.get("layer") or "all"),
                query=str(args.get("query") or ""),
                include_archive=bool(args.get("include_archive", False)),
            )
            return self._tool_result(req_id, json.dumps({"ok": True}, ensure_ascii=False), structured=dash)

        if name == "app_save_memory":
            action = str(args.get("action") or "")
            if action == "save":
                saved = self.store.direct_save_memory(
                    doc_id=args.get("doc_id") or None,
                    layer=str(args.get("layer") or "experience"),
                    title=str(args.get("title") or "").strip(),
                    content=str(args.get("content") or ""),
                    tags=args.get("tags"),
                    importance=int(args.get("importance", 3)),
                    pinned=args.get("pinned"),
                    source_agent="user",
                    review_status="verified",
                )
                return self._tool_result(req_id, "已保存记忆", structured={"ok": True, "memory": saved})
            if action == "redact":
                redacted, findings = self.store.guard.redact(str(args.get("content") or ""))
                return self._tool_result(
                    req_id,
                    "已脱敏敏感词",
                    structured={"ok": True, "text": redacted, "findings": [f.label for f in findings]},
                )
            doc_id = str(args.get("doc_id") or "").strip()
            if action == "archive":
                doc = self.store.archive_memory(doc_id)
                return self._tool_result(req_id, "已移入归档", structured={"ok": True, "memory": doc})
            if action == "restore":
                doc = self.store.restore_memory(doc_id)
                return self._tool_result(req_id, "已还原记忆", structured={"ok": True, "memory": doc})
            if action == "verify":
                doc = self.store.verify_memory(doc_id)
                return self._tool_result(req_id, "已确认通过", structured={"ok": True, "memory": doc})
            if action == "revert":
                res = self.store.revert_unverified(doc_id)
                return self._tool_result(req_id, "已撤回上一版", structured={"ok": True, **res})
            return self._error(req_id, -32602, f"Unsupported app_save_memory action: {action}")

        if name == "app_review_proposal":
            pid = str(args.get("proposal_id") or "").strip()
            decision = str(args.get("decision") or "")
            if decision == "approve":
                res = self.store.approve_proposal(pid, overrides=args.get("overrides"))
                return self._tool_result(req_id, "已审核通过", structured={"ok": True, **res})
            if decision == "reject":
                res = self.store.reject_proposal(pid, note=str(args.get("note") or ""))
                return self._tool_result(req_id, "已驳回提案", structured={"ok": True, **res})
            return self._error(req_id, -32602, f"Unsupported decision: {decision}")

        if name == "app_workspace_manage":
            action = str(args.get("action") or "")
            if action == "pick":
                picked = pick_folder_via_subprocess(
                    initial_dir=self.store.paths.root,
                    title="选择或新建本地记忆文件夹（Local Memory V5）",
                )
                if picked.get("error"):
                    return self._ok(
                        req_id,
                        {"isError": True, "content": [{"type": "text", "text": str(picked["error"])}]},
                    )
                if picked.get("cancelled") or not picked.get("path"):
                    return self._tool_result(req_id, "已取消选择", structured={"ok": True, "cancelled": True})
                switched = self._switch_store_to(str(picked["path"]), create_if_missing=True)
                return self._tool_result(
                    req_id,
                    f"已切换到 {switched['active_root']}",
                    structured={"ok": True, "cancelled": False, **switched},
                )
            if action == "switch":
                switched = self._switch_store_to(
                    str(args.get("path") or ""),
                    create_if_missing=bool(args.get("create_if_missing", False)),
                )
                return self._tool_result(
                    req_id,
                    f"已切换到 {switched['active_root']}",
                    structured={"ok": True, **switched},
                )
            if action == "dream":
                report = self.dream.run(trigger="mcp_app")
                return self._tool_result(req_id, report["markdown"], structured={"ok": True, "report": report})
            if action == "rebuild_index":
                cnt = self.store.rebuild_index()
                return self._tool_result(req_id, f"已重建索引 {cnt} 条", structured={"ok": True, "indexed_count": cnt})
            if action == "bridge_export":
                res = self.bridge.export_web_context(layers=args.get("layers"))
                return self._tool_result(req_id, res.get("prompt", ""), structured={"ok": True, **res})
            if action == "bridge_import":
                res = self.bridge.import_web_summary(
                    raw_text=str(args.get("text") or ""),
                    source_agent=str(args.get("source_agent") or "web_ai"),
                    default_layer=str(args.get("default_layer") or "auto"),
                )
                return self._tool_result(req_id, res.get("message", "已导入"), structured={"ok": True, **res})
            return self._error(req_id, -32602, f"Unsupported app_workspace_manage action: {action}")

        return self._error(req_id, -32602, f"Unknown tool: {name}")

    def _handle_resource_read(self, req_id: Any, params: dict[str, Any]) -> dict[str, Any]:
        uri = str(params.get("uri") or "")
        if uri == "memory://master-rules":
            return self._ok(
                req_id,
                {
                    "contents": [
                        {
                            "uri": uri,
                            "mimeType": "text/markdown",
                            "text": self.store.get_master_rules(),
                        }
                    ]
                },
            )
        if uri == "memory://bootstrap":
            boot = self.store.get_bootstrap()
            return self._ok(
                req_id,
                {
                    "contents": [
                        {
                            "uri": uri,
                            "mimeType": "text/markdown",
                            "text": boot["bootstrap_markdown"],
                        }
                    ]
                },
            )
        if uri == MCP_APP_URI:
            return self._ok(
                req_id,
                {
                    "contents": [
                        {
                            "uri": uri,
                            "mimeType": MCP_APP_MIME,
                            "text": build_mcp_app_html(),
                            "_meta": {"ui": {"prefersBorder": False}},
                        }
                    ]
                },
            )
        return self._error(req_id, -32602, f"Unknown resource URI: {uri}")

    @staticmethod
    def _tool_result(req_id: Any, text: str, structured: dict[str, Any] | None = None) -> dict[str, Any]:
        result: dict[str, Any] = {"content": [{"type": "text", "text": text}]}
        if structured is not None:
            result["structuredContent"] = structured
        return MCPHandler._ok(req_id, result)

    @staticmethod
    def _ok(req_id: Any, result: dict[str, Any]) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "result": result}

    @staticmethod
    def _error(req_id: Any, code: int, message: str) -> dict[str, Any]:
        return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}
