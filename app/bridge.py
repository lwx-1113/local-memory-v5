"""多 AI 接入与网页版桥接器：生成 UTF-8 兼容 MCP 配置、IDE 规则引导与网页端导入导出。"""

from __future__ import annotations

import json
import re
import sys
import tomllib
from typing import Any

from .config import LAYER_LABELS, get_code_root
from .dream import infer_layer
from .lock import atomic_write_text
from .models import VALID_LAYERS, normalize_tags
from .security import SecretBlockedError
from .store import MemoryStore


_PROPOSAL_BLOCK_RE = re.compile(r"```(?:memory-proposals|memory|proposals)\s*([\s\S]*?)```", re.IGNORECASE)
_STRUCTURED_LINE_RE = re.compile(
    r"^[\-\*•\d\.、\s]*\[(identity|projects|experience)\]\s*([^|｜]+)[|｜]\s*([^|｜]*)[|｜]\s*(.+)$",
    re.IGNORECASE,
)


def format_toml_string(value: str) -> str:
    """
    安全序列化 TOML 字符串：
    - 无单引号及控制字符时优先使用 TOML 单引号字面量 '...'，避免 Windows 反斜杠触发非法转义；
    - 否则使用双引号并严格转义反斜杠、双引号与常见控制字符。
    """
    text = str(value)
    if "'" not in text and not any(ord(ch) < 0x20 or ord(ch) == 0x7F for ch in text):
        return f"'{text}'"
    escaped = (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\b", "\\b")
        .replace("\t", "\\t")
        .replace("\n", "\\n")
        .replace("\f", "\\f")
        .replace("\r", "\\r")
    )
    return f'"{escaped}"'


class MultiAIBridge:
    """负责多 AI 配置生成与网页版 AI（豆包/千问/GLM）上下文桥接。"""

    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    def generate_configs(self, write_files: bool = True) -> dict[str, Any]:
        """生成本机即用的 MCP 配置（显式开启 UTF-8 防中文路径乱码）及各 IDE 统一引导规则。"""
        root_str = str(self.store.paths.root)
        code_root_str = str(get_code_root())
        python_exe = sys.executable or "python"
        host = self.store.config["server"]["host"]
        port = self.store.config["server"]["port"]

        mcp_stdio_entry = {
            "command": python_exe,
            "args": ["-X", "utf8", "-m", "app.mcp_stdio", "--root", root_str],
            "env": {
                "PYTHONUTF8": "1",
                "PYTHONIOENCODING": "utf-8",
                "PYTHONPATH": code_root_str,
                "LOCAL_MEMORY_ROOT": root_str,
            },
        }
        mcp_json = {"mcpServers": {"local-memory-v5": mcp_stdio_entry}}
        mcp_http_url = f"http://{host}:{port}/mcp"

        # 生成 Codex 专用 TOML 配置（严格转义 Windows 路径并通过 tomllib 强校验）
        codex_mcp_toml = (
            "# Local Memory V5 (stdio)\n"
            "[mcp_servers.local-memory-v5]\n"
            f"command = {format_toml_string(python_exe)}\n"
            f'args = ["-X", "utf8", "-m", "app.mcp_stdio", "--root", {format_toml_string(root_str)}]\n\n'
            "[mcp_servers.local-memory-v5.env]\n"
            'PYTHONUTF8 = "1"\n'
            'PYTHONIOENCODING = "utf-8"\n'
            f"PYTHONPATH = {format_toml_string(code_root_str)}\n"
            f"LOCAL_MEMORY_ROOT = {format_toml_string(root_str)}\n"
        )
        # 写入前强制用 Python 内置 tomllib 校验语法，彻底杜绝非法转义
        tomllib.loads(codex_mcp_toml)

        master_path = str(self.store.paths.master_rules)
        ide_rule_body = (
            "# 本地共享记忆系统统一引导规则（Local Memory V5）\n\n"
            f"1. 启动任何任务前，请优先调用 MCP 工具 `memory_get_bootstrap`，或阅读本地最高规则文件：`{master_path}`。\n"
            "2. 严禁默认加载 `memory/99_archive/` 归档冷存，除非我明确要求追溯历史归档。\n"
            "3. 需要检索历史经验或项目细节时，使用 `memory_search` + `memory_read`。\n"
            "4. 写入记忆遵守分级规范：身份偏好与历史经验调用 `memory_propose` 进待审核队列；"
            "当前项目进度更新可传 `direct_if_allowed=true` 立即生效（已有项目必须传 `action=\"update\"` 与 `target_id` 防重复建卡，系统自动保留撤回快照）。\n"
            "5. 「存档」与「读档」：我说「存档」时直接更新记忆库对应项目卡（≤120 行、零敏感信息）并调用 `memory_log_session`，"
            "**严禁再往业务项目目录写入 `HANDOFF.md`**；我说「读档」时优先从记忆库读取当前项目最新进度并确认后再执行。\n"
            "6. 阶段性任务完成后，调用 `memory_log_session` 沉淀 3~8 条精炼结论，严禁写入 API Key/密码等敏感信息。\n"
        )

        # 同时给出一份适用于 Windows 计划任务的独立命令参考（不自动写入系统计划任务）
        dream_cli_cmd = (
            f'cmd /c "chcp 65001 >nul && set PYTHONUTF8=1 && set PYTHONIOENCODING=utf-8 && '
            f'set PYTHONPATH={code_root_str} && "{python_exe}" -X utf8 -m app.cli --root "{root_str}" dream"'
        )

        # 给其他本地 Agent（Claude Code / Cursor / Windsurf / Codex / Cline / Trae 等）的万能自助接入提示词
        mcp_config_path = str(self.store.paths.adapters_generated_dir / "mcp_config.json")
        codex_toml_path = str(self.store.paths.adapters_generated_dir / "codex_mcp_config.toml")
        claude_rule_path = str(self.store.paths.adapters_generated_dir / "CLAUDE.md")
        agent_onboarding_prompt = (
            "请帮我把你（当前 AI 客户端/Agent）接入我本机的「本地共享记忆系统（Local Memory V5）」。请严格按以下步骤执行：\n\n"
            "### 1. 本机记忆库信息（请直接读取，不要猜路径）\n"
            f"- 记忆库根目录：`{root_str}`\n"
            f"- 统一最高规则：`{master_path}`\n"
            f"- JSON 格式 MCP 配置源：`{mcp_config_path}`（适用于 Antigravity / Claude / Cursor 等）\n"
            f"- TOML 格式 MCP 配置源：`{codex_toml_path}`（适用于 Codex `config.toml` 等 TOML 客户端）\n"
            f"- 引导规则模板：`{claude_rule_path}`（通用 Markdown 规则）\n"
            f"- 可选本地 HTTP MCP 端点：`{mcp_http_url}`（仅作备选，优先使用 stdio 模式）\n\n"
            "### 2. 你需要完成的接入任务\n"
            "1. **接入 MCP Server（优先 stdio 模式）**：\n"
            "   - 找到你当前客户端对应的全局 MCP 配置文件路径。\n"
            f"   - 若你的配置为 JSON，读取 `{mcp_config_path}` 并将 `local-memory-v5` 合并进去。\n"
            f"   - **若你的配置为 TOML（例如 Codex 的 `config.toml`）**：请直接参考 `{codex_toml_path}` 合并；"
            "所有 Windows 反斜杠路径必须使用 **TOML 单引号字面量 `'...'`**（或在双引号中将 `\\` 写成 `\\\\`），"
            "严禁把 `E:\\...` 裸写在双引号中导致转义报错！\n"
            "   - **特别注意**：必须完整保留 `env` 中的 `PYTHONUTF8`、`PYTHONIOENCODING`、`PYTHONPATH`、`LOCAL_MEMORY_ROOT` 四个环境变量（因为路径含中文且需要跨目录运行）。\n"
            "2. **接入自动规则（让以后每次新对话自动生效）**：\n"
            "   - 找到你当前客户端对应的全局规则 / System Prompt / 用户指令文件（例如 `CLAUDE.md`、`AGENTS.md`、`.cursorrules`、全局 Rules 等）。\n"
            "   - 在末尾追加一条「本地共享记忆库（Local Memory V5）」规则：\n"
            "     - 涉及我的长期偏好、历史经验或延续项目时，优先调用 `memory_get_bootstrap` 读取活跃上下文，**严禁默认加载 `99_archive/` 归档冷存**；需要历史细节时再按需调用 `memory_search` 和 `memory_read`。\n"
            "     - 遵守分级写入防污染：身份偏好变更、历史有效经验、修改/删除已有记忆一律调用 `memory_propose` 进待审核队列；仅更新当前项目进度与交接状态时可使用 `memory_propose(layer=\"projects\", direct_if_allowed=true)` 直写活跃层（带待复核与一键撤回保护）。\n"
            "     - 重要阶段完成后调用 `memory_log_session` 沉淀 3~8 条精炼结论。\n"
            "     - 严禁向记忆库写入任何真实 API Key、Token、密码、私钥或敏感证件号。\n"
            f"   - 如果你当前客户端不支持 MCP，则改为在规则中指示你直接读取 `{master_path}` 与 `memory/01_identity/`、`memory/02_projects/`（绝不读 `99_archive/`）。\n\n"
            "### 3. 安全与校验要求（必须遵守）\n"
            "- **先查后改**：动手修改任何文件前，先用大白话列出你打算修改哪些文件路径、以及具体要新增什么内容，等我回复确认后再执行。\n"
            "- **只备份合并，严禁覆盖**：修改任何已有配置或规则文件前先创建 `.bak` 备份，只做增量合并，完整保留我原本的其他配置与规则。\n"
            "- **写入后强制语法自检**：\n"
            "  - 若修改了 JSON 文件，请用 `json.loads()` 校验完整文件语法；\n"
            "  - 若修改了 TOML 文件（如 `config.toml`），请用 Python 3.11+ 内置的 `tomllib.loads()` 对完整文件做一次只读语法校验；若校验失败必须立即用 `.bak` 自动回滚，绝不留下损坏的配置文件。\n"
            "- **完成后说明**：改完并校验配置格式无误后，明确告诉我是否需要重启客户端，以及重启后如何验证连接成功。\n"
        )

        if write_files:
            gen_dir = self.store.paths.adapters_generated_dir
            gen_dir.mkdir(parents=True, exist_ok=True)
            atomic_write_text(gen_dir / "mcp_config.json", json.dumps(mcp_json, ensure_ascii=False, indent=2) + "\n")
            atomic_write_text(gen_dir / "codex_mcp_config.toml", codex_mcp_toml)
            atomic_write_text(gen_dir / "CLAUDE.md", ide_rule_body)
            atomic_write_text(gen_dir / "GEMINI.md", ide_rule_body)
            atomic_write_text(gen_dir / ".cursorrules", ide_rule_body)
            atomic_write_text(gen_dir / "AGENT_ONBOARDING_PROMPT.md", agent_onboarding_prompt)

        return {
            "workspace_root": root_str,
            "master_rules_path": master_path,
            "mcp_stdio_json": json.dumps(mcp_json, ensure_ascii=False, indent=2),
            "mcp_codex_toml": codex_mcp_toml,
            "mcp_http_url": mcp_http_url,
            "ide_rule_markdown": ide_rule_body,
            "agent_onboarding_prompt": agent_onboarding_prompt,
            "dream_cli_command": dream_cli_cmd,
            "generated_dir": str(self.store.paths.adapters_generated_dir),
        }

    def export_web_context(
        self,
        *,
        layers: list[str] | None = None,
        doc_ids: list[str] | None = None,
        max_chars: int = 8000,
    ) -> dict[str, Any]:
        """为网页版 AI（豆包 / 千问 / GLM / DeepSeek）拼装精简、可直接复制的上下文提示词包。"""
        selected_docs: list[dict[str, Any]] = []
        if doc_ids:
            for did in doc_ids:
                doc = self.store.get_memory(did, touch_access=False)
                if doc:
                    selected_docs.append(doc)
        else:
            target_layers = [l for l in (layers or ["identity", "projects"]) if l in VALID_LAYERS]
            if not target_layers:
                target_layers = ["identity", "projects"]
            for layer in target_layers:
                selected_docs.extend(self.store.list_memories(layer=layer, include_archive=False))

        lines: list[str] = [
            "以下是我的【本地共享记忆上下文（Local Memory V5）】，请先阅读并严格遵守规则后再开始协作：",
            "",
            "### 协作规则",
            "1. 全程使用简体中文，结论先行，贴合下方用户画像与沟通偏好。",
            "2. 不要在回答中暴露或要求我提供真实 API Key、密码等敏感凭据。",
            "3. 当我让你总结本次对话值得沉淀的记忆时，请严格使用以下格式输出代码块，方便我一键导入本地记忆库：",
            "```memory-proposals",
            "- [projects] 项目标题 | 标签1,标签2 | 当前状态、关键决策与下一步待办",
            "- [experience] 经验标题 | 标签1,标签2 | 可复用的方法论或踩坑结论",
            "- [identity] 偏好标题 | 标签1,标签2 | 长期生效的个人偏好变更",
            "```",
            "",
        ]

        grouped: dict[str, list[dict[str, Any]]] = {"identity": [], "projects": [], "experience": []}
        for d in selected_docs:
            if d.get("layer") in grouped:
                grouped[d["layer"]].append(d)

        for layer in ("identity", "projects", "experience"):
            docs = grouped[layer]
            if not docs:
                continue
            lines.append(f"### {LAYER_LABELS[layer]}")
            for d in docs:
                tags_text = f"（标签：{'、'.join(d['tags'])}）" if d.get("tags") else ""
                lines.append(f"#### {d['title']}{tags_text}")
                lines.append(d["content"].strip())
                lines.append("")

        prompt_text = "\n".join(lines).strip()
        truncated = False
        if max_chars > 0 and len(prompt_text) > max_chars:
            prompt_text = prompt_text[: max_chars - 24] + "\n\n…（已按字数预算截断）"
            truncated = True

        return {
            "included_count": len(selected_docs),
            "char_count": len(prompt_text),
            "truncated": truncated,
            "prompt": prompt_text,
        }

    def import_web_summary(
        self,
        raw_text: str,
        *,
        source_agent: str = "web_ai",
        default_layer: str = "experience",
    ) -> dict[str, Any]:
        """解析用户从网页版 AI 粘贴回来的记忆要点，自动校验安全并批量导入待审核队列。"""
        text = (raw_text or "").strip()
        if not text:
            raise ValueError("粘贴内容不能为空")
        if default_layer != "auto" and default_layer not in VALID_LAYERS:
            default_layer = "auto"

        parsed_items: list[dict[str, Any]] = []
        blocks = _PROPOSAL_BLOCK_RE.findall(text)
        target_text = "\n".join(blocks) if blocks else text

        for raw_line in target_text.splitlines():
            line = raw_line.strip()
            if not line or line.startswith("```"):
                continue
            m = _STRUCTURED_LINE_RE.match(line)
            if m:
                layer = m.group(1).lower()
                title = m.group(2).strip()
                tags = normalize_tags(m.group(3))
                content = m.group(4).strip()
                if title and content:
                    parsed_items.append(
                        {"layer": layer, "title": title, "tags": tags or [source_agent], "content": content}
                    )
                continue

            # 兼容普通要点行（如 "- xxx" 或 "1. xxx"）
            cleaned = re.sub(r"^[\-\*•\d\.、\s]+", "", line).strip()
            if len(cleaned) < 8:
                continue
            if "：" in cleaned and 3 <= len(cleaned.split("：", 1)[0]) <= 32:
                title, body = cleaned.split("：", 1)
                title = title.strip()
                content = body.strip() or cleaned
            else:
                m_colon = re.search(r":(?![\\/])", cleaned)
                if m_colon and 3 <= len(cleaned[: m_colon.start()].strip()) <= 32:
                    title = cleaned[: m_colon.start()].strip()
                    content = cleaned[m_colon.end() :].strip() or cleaned
                else:
                    title = cleaned[:28].strip()
                    content = cleaned
            inferred = infer_layer(cleaned) if default_layer == "auto" else default_layer
            parsed_items.append(
                {
                    "layer": inferred if inferred in VALID_LAYERS else "experience",
                    "title": title,
                    "tags": [source_agent, "网页导入"],
                    "content": content,
                }
            )

        if not parsed_items:
            raise ValueError("未解析出有效记忆条目（请至少包含 8 个字符以上的有效要点，或使用 memory-proposals 格式）。")

        created: list[dict[str, Any]] = []
        blocked: list[dict[str, str]] = []
        for item in parsed_items[:20]:
            try:
                res = self.store.propose_change(
                    action="create",
                    layer=item["layer"],
                    title=item["title"],
                    content=item["content"],
                    tags=item["tags"],
                    importance=3,
                    reason=f"从网页版 AI（{source_agent}）粘贴解析导入",
                    source_agent=source_agent,
                    direct_if_allowed=False,
                )
                created.append(res["proposal"])
            except SecretBlockedError as exc:
                blocked.append({"title": item["title"], "error": str(exc)})

        return {
            "imported_count": len(created),
            "blocked_count": len(blocked),
            "proposals": created,
            "blocked": blocked,
            "message": f"成功导入 {len(created)} 条待审核记忆"
            + (f"，另有 {len(blocked)} 条因包含敏感信息被安全拦截。" if blocked else "。"),
        }
