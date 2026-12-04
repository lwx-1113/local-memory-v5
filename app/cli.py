"""命令行入口：支持 init / serve / mcp / dream / reindex / doctor / stop。"""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import urllib.error
import urllib.request
from pathlib import Path

from .bridge import MultiAIBridge
from .config import resolve_root
from .dream import DreamEngine
from .mcp_stdio import serve_stdio
from .server import run_server
from .store import MemoryStore


def _ensure_utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def cmd_init(root: Path) -> int:
    store = MemoryStore(root)
    res = store.ensure_initialized(seed_defaults=True)
    bridge = MultiAIBridge(store)
    cfg_info = bridge.generate_configs(write_files=True)
    print(json.dumps({"init": res, "generated_dir": cfg_info["generated_dir"]}, ensure_ascii=False, indent=2))
    return 0


def cmd_dream(root: Path) -> int:
    store = MemoryStore(root)
    store.ensure_initialized(seed_defaults=False)
    engine = DreamEngine(store)
    report = engine.run(trigger="cli")
    print(report["markdown"])
    return 0


def cmd_reindex(root: Path) -> int:
    store = MemoryStore(root)
    count = store.rebuild_index()
    print(f"索引重建完成，共索引 {count} 条记忆文档。")
    return 0


def cmd_stop(root: Path) -> int:
    store = MemoryStore(root)
    host = store.config["server"]["host"]
    port = store.config["server"]["port"]
    url = f"http://{host}:{port}/api/system/shutdown"
    req = urllib.request.Request(url, data=b"{}", headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=3) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            print(data.get("message", "已通知服务安全关闭。"))
            return 0
    except Exception:
        pass

    pid_file = store.paths.pid_file
    if pid_file.exists():
        try:
            pid = int(pid_file.read_text(encoding="utf-8").strip())
            os.kill(pid, signal.SIGTERM)
            pid_file.unlink(missing_ok=True)
            print(f"已停止后台服务进程（PID={pid}）。")
            return 0
        except Exception as exc:
            print(f"未检测到运行中的本地服务（清理旧 PID 失败：{exc}）。")
            return 1
    print("当前未检测到运行中的本地记忆控制台服务。")
    return 0


def cmd_doctor(root: Path) -> int:
    store = MemoryStore(root)
    store.ensure_initialized(seed_defaults=True)
    host = store.config["server"]["host"]
    port = store.config["server"]["port"]

    server_running = False
    try:
        with urllib.request.urlopen(f"http://{host}:{port}/api/health", timeout=1.5) as resp:
            server_running = resp.status == 200
    except Exception:
        server_running = False

    git_status = store.git.list_snapshots(limit=5)
    report = {
        "python": sys.version.split()[0],
        "root": str(store.paths.root),
        "master_rules_exists": store.paths.master_rules.exists(),
        "index_db_exists": store.paths.index_db.exists(),
        "server_url": f"http://{host}:{port}",
        "server_running": server_running,
        "stats": store.get_stats(),
        "git_available": git_status["available"],
        "git_notice": git_status["notice"],
        "recent_snapshots": len(git_status["snapshots"]),
    }
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def main() -> None:
    _ensure_utf8_console()
    parser = argparse.ArgumentParser(description="Local Memory V5 CLI")
    parser.add_argument("--root", type=str, default=None, help="记忆库根目录")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("init", help="初始化记忆库、索引与多 AI 桥接模板")

    p_serve = sub.add_parser("serve", help="启动本地 127.0.0.1 Web 控制台与 MCP HTTP 服务")
    p_serve.add_argument("--host", type=str, default=None)
    p_serve.add_argument("--port", type=int, default=None)
    p_serve.add_argument("--no-scheduler", action="store_true")

    sub.add_parser("mcp", help="启动标准 MCP stdio 服务")
    sub.add_parser("dream", help="手动执行一次离线梦境整理")
    sub.add_parser("reindex", help="从 Markdown 文件全量重建 SQLite FTS5 索引")
    sub.add_parser("doctor", help="检查环境、索引、Git 快照与端口状态")
    sub.add_parser("stop", help="安全停止运行中的本地控制台服务")

    args = parser.parse_args()
    root = resolve_root(args.root)

    if args.command == "init":
        raise SystemExit(cmd_init(root))
    if args.command == "serve":
        run_server(root, host=args.host, port=args.port, enable_scheduler=not args.no_scheduler)
        raise SystemExit(0)
    if args.command == "mcp":
        raise SystemExit(serve_stdio(root))
    if args.command == "dream":
        raise SystemExit(cmd_dream(root))
    if args.command == "reindex":
        raise SystemExit(cmd_reindex(root))
    if args.command == "doctor":
        raise SystemExit(cmd_doctor(root))
    if args.command == "stop":
        raise SystemExit(cmd_stop(root))


if __name__ == "__main__":
    main()
