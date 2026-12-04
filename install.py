"""
Local Memory V5 一键安装器（100% 纯 Python 标准库，零第三方依赖）：
- 支持弹出系统原生置顶窗口选择已有本地记忆文件夹，或直接新建空文件夹；
- 支持命令行传入 --data-dir 供任意 AI Agent 全自动无交互安装；
- 自动初始化记忆目录与目录指针（~/.local-memory-v5/workspace.json）；
- 自动安装 Antigravity 原生插件（含 MCP + 规则 + 技能 + 防卡死 SessionStart 钩子）；
- 可选安全接入 Codex（先 .bak 备份 + TOML 安全转义 + tomllib.loads 强校验）。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import tomllib
from datetime import datetime
from pathlib import Path
from typing import Any

CODE_ROOT = Path(__file__).resolve().parent
if str(CODE_ROOT) not in sys.path:
    sys.path.insert(0, str(CODE_ROOT))

from app.bridge import MultiAIBridge, format_toml_string
from app.config import save_workspace_pointer
from app.folder_picker import pick_folder_via_subprocess, prepare_target_folder
from app.store import MemoryStore


def _ensure_utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def install_antigravity_plugin(
    *,
    code_root: Path,
    plugins_dir: Path,
    python_exe: str,
    auto_start_console: bool = True,
) -> Path:
    """将通用插件模板安装到 Antigravity 插件目录，并注入当前机器真实路径。"""
    tpl_dir = code_root / "plugin"
    if not tpl_dir.is_dir():
        raise FileNotFoundError(f"未找到插件模板目录：{tpl_dir}")

    target_dir = plugins_dir / "local-memory-v5"
    target_dir.mkdir(parents=True, exist_ok=True)

    # 复制静态模板文件（plugin.json, README.md, assets, rules, scripts, skills）
    for rel in (
        "plugin.json",
        "README.md",
        "assets/logo.png",
        "rules/AGENTS.md",
        "scripts/session_start.py",
        "skills/memory-ops/SKILL.md",
    ):
        src_file = tpl_dir / rel
        if src_file.is_file():
            dst_file = target_dir / rel
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src_file, dst_file)

    # 生成 mcp_config.json（不写死 LOCAL_MEMORY_ROOT，自动跟随 workspace.json 指针）
    mcp_cfg = {
        "mcpServers": {
            "local-memory-v5": {
                "command": python_exe,
                "args": ["-X", "utf8", "-m", "app.mcp_stdio"],
                "env": {
                    "PYTHONUTF8": "1",
                    "PYTHONIOENCODING": "utf-8",
                    "PYTHONPATH": str(code_root.resolve()),
                },
            }
        }
    }
    (target_dir / "mcp_config.json").write_text(
        json.dumps(mcp_cfg, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    # 生成 plugin_runtime.json（供 SessionStart Hook 定位代码架子与 Python）
    runtime_cfg = {
        "code_root": str(code_root.resolve()),
        "python_exe": python_exe,
        "auto_start_console": bool(auto_start_console),
        "bootstrap_max_chars": 4500,
        "hook_budget_seconds": 1.8,
    }
    (target_dir / "plugin_runtime.json").write_text(
        json.dumps(runtime_cfg, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    # 生成 hooks.json（短超时保护，Windows/Unix 通用命令）
    cmd_str = f'"{python_exe}" -X utf8 scripts/session_start.py'
    hooks_cfg = {
        "local-memory-session-start": {
            "enabled": True,
            "SessionStart": [
                {
                    "type": "command",
                    "command": cmd_str,
                    "timeout": 4,
                }
            ],
        }
    }
    (target_dir / "hooks.json").write_text(
        json.dumps(hooks_cfg, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return target_dir


def merge_codex_config(
    *,
    code_root: Path,
    codex_config_path: Path,
    python_exe: str,
) -> dict[str, Any]:
    """安全合并 local-memory-v5 到 Codex config.toml：先备份，再校验 tomllib，失败立即回滚。"""
    codex_config_path.parent.mkdir(parents=True, exist_ok=True)
    backup_path: Path | None = None
    existing_text = ""

    if codex_config_path.is_file():
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = codex_config_path.with_name(f"{codex_config_path.name}.bak_{stamp}")
        shutil.copy2(codex_config_path, backup_path)
        existing_text = codex_config_path.read_text(encoding="utf-8")
        # 校验原文件合法性
        tomllib.loads(existing_text)

    # 剥离旧的 [mcp_servers.local-memory-v5] 及 [mcp_servers.local-memory-v5.env] 节（若存在）
    block_re = re.compile(
        r"(?ms)^# Local Memory V5 \(stdio\)\r?\n|^\[mcp_servers\.local-memory-v5(?:\.env)?\]\r?\n.*?(?=^\[|\Z)"
    )
    cleaned = block_re.sub("", existing_text).rstrip()

    snippet = (
        "# Local Memory V5 (stdio)\n"
        "[mcp_servers.local-memory-v5]\n"
        f"command = {format_toml_string(python_exe)}\n"
        'args = ["-X", "utf8", "-m", "app.mcp_stdio"]\n\n'
        "[mcp_servers.local-memory-v5.env]\n"
        'PYTHONUTF8 = "1"\n'
        'PYTHONIOENCODING = "utf-8"\n'
        f"PYTHONPATH = {format_toml_string(str(code_root.resolve()))}\n"
    )
    merged = (cleaned + "\n\n" + snippet) if cleaned else snippet

    # 写入前强制使用 Python 标准库 tomllib 校验
    tomllib.loads(merged)
    try:
        codex_config_path.write_text(merged, encoding="utf-8")
        tomllib.loads(codex_config_path.read_text(encoding="utf-8"))
    except Exception:
        if backup_path and backup_path.is_file():
            shutil.copy2(backup_path, codex_config_path)
        raise

    return {"config_path": str(codex_config_path), "backup_path": str(backup_path) if backup_path else None}


def resolve_data_dir(args: argparse.Namespace) -> Path:
    if args.data_dir:
        return prepare_target_folder(args.data_dir, create_if_missing=True)

    # 交互/图形弹窗模式：弹出系统原生置顶文件夹选择器（支持直接新建文件夹）
    print("[1/3] 正在弹出系统文件夹选择窗口（可在窗口内直接选择已有文件夹或新建文件夹）...", flush=True)
    picked = pick_folder_via_subprocess(
        initial_dir=Path.home(),
        title="选择或新建你的本地记忆库文件夹（Local Memory V5）",
    )
    if picked.get("error"):
        raise RuntimeError(f"无法打开图形窗口：{picked['error']}。请改用 --data-dir 参数指定本地文件夹路径。")
    if picked.get("cancelled") or not picked.get("path"):
        raise SystemExit("已取消选择文件夹，安装中止。")
    return prepare_target_folder(str(picked["path"]), create_if_missing=True)


def main() -> None:
    _ensure_utf8_console()
    parser = argparse.ArgumentParser(description="Local Memory V5 一键安装器（纯离线零依赖）")
    parser.add_argument(
        "--data-dir",
        type=str,
        default=None,
        help="本地记忆数据存放文件夹路径（不存在则自动新建；省略时弹出图形化选择/新建窗口）",
    )
    parser.add_argument(
        "--skip-plugin",
        action="store_true",
        help="跳过安装 Antigravity 原生插件",
    )
    parser.add_argument(
        "--plugins-dir",
        type=str,
        default=None,
        help="自定义 Antigravity 插件根目录（默认 ~/.gemini/config/plugins）",
    )
    parser.add_argument(
        "--no-auto-console",
        action="store_true",
        help="禁用新会话启动时后台静默保活 18765 控制台",
    )
    parser.add_argument(
        "--codex",
        action="store_true",
        help="同时将 local-memory-v5 安全合并写入 ~/.codex/config.toml（自动备份+tomllib校验）",
    )
    parser.add_argument(
        "--codex-config",
        type=str,
        default=None,
        help="自定义 Codex config.toml 路径（默认 ~/.codex/config.toml）",
    )
    args = parser.parse_args()

    python_exe = str(Path(sys.executable).resolve())
    data_dir = resolve_data_dir(args)

    print(f"[初始化] 正在初始化本地记忆文件夹：{data_dir}", flush=True)
    store = MemoryStore(data_dir)
    try:
        store.ensure_initialized(seed_defaults=True)
        bridge = MultiAIBridge(store)
        bridge.generate_configs(write_files=True)
    finally:
        store.close()

    save_workspace_pointer(data_dir)
    print(f"[指针] 已记录当前活跃记忆目录：{data_dir}", flush=True)

    if not args.skip_plugin:
        plugins_root = Path(args.plugins_dir).expanduser().resolve() if args.plugins_dir else (Path.home() / ".gemini" / "config" / "plugins")
        installed_dir = install_antigravity_plugin(
            code_root=CODE_ROOT,
            plugins_dir=plugins_root,
            python_exe=python_exe,
            auto_start_console=not args.no_auto_console,
        )
        print(f"[插件] 已安装 Antigravity 原生插件：{installed_dir}", flush=True)

    if args.codex:
        codex_path = Path(args.codex_config).expanduser().resolve() if args.codex_config else (Path.home() / ".codex" / "config.toml")
        res = merge_codex_config(code_root=CODE_ROOT, codex_config_path=codex_path, python_exe=python_exe)
        print(f"[Codex] 已安全合并配置：{res['config_path']}（备份：{res['backup_path'] or '无'}）", flush=True)

    print("\n安装完成！", flush=True)
    print(f"- 代码架子目录：{CODE_ROOT}", flush=True)
    print(f"- 你的记忆目录：{data_dir}", flush=True)
    print("- 启动中文控制台：运行 启动记忆控制台.bat 或 python -X utf8 -m app.launcher start", flush=True)
    print("- 控制台地址：http://127.0.0.1:18765（顶栏可随时点击「切换记忆文件夹」选/建其他目录）", flush=True)


if __name__ == "__main__":
    main()
