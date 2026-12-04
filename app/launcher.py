"""Windows 傻瓜式启停入口：彻底避免 cmd.exe 中文编码与批处理括号解析问题。"""

from __future__ import annotations

import argparse
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

from .cli import cmd_stop
from .config import WorkspacePaths, load_config, resolve_root
from .server import run_server


def _ensure_utf8_console() -> None:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _is_healthy(url: str, timeout: float = 1.0) -> bool:
    try:
        with urllib.request.urlopen(f"{url}/api/health", timeout=timeout) as resp:
            return resp.status == 200
    except Exception:
        return False


def _open_browser_when_ready(url: str, no_browser: bool = False) -> None:
    if no_browser:
        return

    def _wait_and_open() -> None:
        for _ in range(40):
            if _is_healthy(url, timeout=0.5):
                try:
                    webbrowser.open(url)
                except Exception:
                    pass
                return
            time.sleep(0.25)

    threading.Thread(target=_wait_and_open, daemon=True, name="open-browser").start()


def cmd_start(root: Path, no_browser: bool = False) -> int:
    paths = WorkspacePaths(root=root)
    paths.ensure_dirs()
    cfg = load_config(paths)
    host = cfg["server"]["host"]
    port = cfg["server"]["port"]
    url = f"http://{host}:{port}"

    print("=" * 60, flush=True)
    print("  本地共享记忆系统（Local Memory V5）· 100% 纯离线模式", flush=True)
    print("=" * 60, flush=True)
    print(flush=True)

    if _is_healthy(url, timeout=1.0):
        print(f"[提示] 本地共享记忆控制台已在运行：{url}", flush=True)
        if not no_browser:
            print("[提示] 正在为你打开浏览器...", flush=True)
            try:
                webbrowser.open(url)
            except Exception:
                pass
        return 0

    print(f"[启动] 正在启动本地服务：{url}", flush=True)
    print(f"[目录] {paths.root}", flush=True)
    print("[提示] 服务就绪后将自动打开默认浏览器；请勿直接强制关闭此窗口。", flush=True)
    print("[停止] 可点击网页右上角【安全关闭服务】、双击「停止记忆控制台.bat」或按 Ctrl+C。", flush=True)
    print(flush=True)

    _open_browser_when_ready(url, no_browser=no_browser)
    run_server(root, host=host, port=port, enable_scheduler=True)
    return 0


def main() -> None:
    _ensure_utf8_console()
    parser = argparse.ArgumentParser(description="Local Memory V5 Launcher")
    parser.add_argument("action", choices=["start", "stop"])
    parser.add_argument("--root", type=str, default=None)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    root = resolve_root(args.root)
    if args.action == "start":
        raise SystemExit(cmd_start(root, no_browser=args.no_browser))
    raise SystemExit(cmd_stop(root))


if __name__ == "__main__":
    main()
