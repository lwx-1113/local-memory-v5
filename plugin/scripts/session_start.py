"""
Antigravity SessionStart 钩子：
1. 快速探测本地记忆控制台（默认 127.0.0.1:18765）；若未启动，以彻底脱离父进程的无窗口方式后台拉起；
2. 极速读取当前活跃记忆文件夹的开机简报（自动排除 99_archive 归档冷存），注入新对话起步上下文；
3. 全程设置严格短超时保护（默认 <= 1.8 秒必返回），任何异常静默放行，绝不拖慢或卡死新对话。
"""

from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any


PLUGIN_DIR = Path(__file__).resolve().parent.parent
RUNTIME_CFG = PLUGIN_DIR / "plugin_runtime.json"


def _load_runtime_cfg() -> dict[str, Any]:
    if not RUNTIME_CFG.is_file():
        return {}
    try:
        data = json.loads(RUNTIME_CFG.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _is_port_open(host: str, port: int, timeout: float = 0.2) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def _spawn_console_detached(code_root: Path, python_exe: str) -> None:
    """以彻底脱离父进程的方式后台静默拉起控制台（不继承 stdio、不弹黑框、不等待退出）。"""
    py_path = Path(python_exe) if python_exe else Path(sys.executable)
    if os.name == "nt":
        pyw = py_path.with_name("pythonw.exe")
        exe = str(pyw if pyw.is_file() else py_path)
    else:
        exe = str(py_path)

    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    existing_py = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{code_root}{os.pathsep}{existing_py}" if existing_py else str(code_root)
    # 清除固定目录覆写，确保控制台跟随本机 workspace.json 指针
    env.pop("LOCAL_MEMORY_ROOT", None)

    cmd = [exe, "-X", "utf8", "-m", "app.launcher", "start", "--no-browser"]
    popen_kwargs: dict[str, Any] = {
        "cwd": str(code_root),
        "env": env,
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.DEVNULL,
        "stderr": subprocess.DEVNULL,
        "close_fds": True,
    }
    if os.name == "nt":
        detached = getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
        new_group = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
        no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        popen_kwargs["creationflags"] = detached | new_group | no_window
    else:
        popen_kwargs["start_new_session"] = True

    try:
        subprocess.Popen(cmd, **popen_kwargs)
    except Exception:
        pass


def _emit(payload: dict[str, Any]) -> None:
    raw = json.dumps(payload, ensure_ascii=False)
    sys.stdout.buffer.write((raw + "\n").encode("utf-8"))
    sys.stdout.buffer.flush()


def main() -> None:
    started = time.monotonic()
    cfg = _load_runtime_cfg()
    budget = float(cfg.get("hook_budget_seconds", 1.8))
    deadline = started + max(0.5, min(budget, 2.0))

    code_root_str = str(cfg.get("code_root") or "").strip()
    if not code_root_str:
        _emit({})
        return

    code_root = Path(code_root_str)
    if not code_root.is_dir():
        _emit({})
        return

    if str(code_root) not in sys.path:
        sys.path.insert(0, str(code_root))

    try:
        from app.config import WorkspacePaths, load_config, resolve_root
        from app.store import MemoryStore

        active_root = resolve_root(None)
        paths = WorkspacePaths(root=active_root)
        app_cfg = load_config(paths) if paths.config_file.is_file() else {"server": {"host": "127.0.0.1", "port": 18765}}
        host = str(app_cfg.get("server", {}).get("host") or "127.0.0.1")
        port = int(app_cfg.get("server", {}).get("port") or 18765)

        # 1. 若控制台未监听且时间充裕，后台静默拉起（彻底脱离父进程）
        if bool(cfg.get("auto_start_console", True)) and time.monotonic() < deadline - 0.35:
            if not _is_port_open(host, port, timeout=0.2):
                _spawn_console_detached(code_root, str(cfg.get("python_exe") or sys.executable))

        # 2. 若距离超时仍有余量，快速读取活跃记忆开机简报并立即释放连接
        if time.monotonic() >= deadline - 0.15:
            _emit({})
            return

        store = MemoryStore(active_root)
        try:
            max_chars = int(cfg.get("bootstrap_max_chars", 4500))
            boot = store.get_bootstrap(max_chars=max_chars)
            brief = str(boot.get("bootstrap_markdown") or "").strip()
        finally:
            store.close()

        if not brief:
            _emit({})
            return

        header = (
            f"[Local Memory V5 插件已自动载入当前活跃记忆]\n"
            f"- 当前记忆目录：{active_root}\n"
            f"- 本地中文控制台：http://{host}:{port}（可在页面顶栏随时切换或新建记忆文件夹）\n\n"
        )
        _emit(
            {
                "injectSteps": [
                    {
                        "systemMessage": {
                            "systemMessage": header + brief,
                        }
                    }
                ]
            }
        )
    except Exception:
        # 任何异常均优雅放行，严禁阻断新会话启动
        _emit({})


if __name__ == "__main__":
    main()
