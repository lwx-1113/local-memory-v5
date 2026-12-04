"""标准 MCP（Model Context Protocol）JSON-RPC 2.0 核心协议路由。"""

from __future__ import annotations

import json
from typing import Any

from . import __version__
from .config import resolve_root
from .dream import DreamEngine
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
]


class MCPHandler:
    """无状态 JSON-RPC 2.0 请求处理器，复用于 stdio 与本地 HTTP MCP。"""

    def __init__(self, store: MemoryStore, *, follow_pointer: bool = False) -> None:
        self.store = store
        self.dream = DreamEngine(store)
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
                old_store.close()
        except Exception:
            pass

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
