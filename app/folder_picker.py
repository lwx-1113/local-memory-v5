"""独立子进程原生文件夹选择器：防 Web 线程卡死，强制弹窗置顶（纯 Python 标准库）。"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

from .config import get_code_root


def _is_unsafe_root(path: Path) -> bool:
    """防止误把整个磁盘根目录（如 C:\\ 或 /）当成记忆库目录。"""
    resolved = path.resolve()
    return resolved == resolved.parent


def prepare_target_folder(path_str: str, *, create_if_missing: bool = False) -> Path:
    """校验并按需创建目标记忆库文件夹。"""
    raw = (path_str or "").strip().strip('"').strip("'")
    if not raw:
        raise ValueError("请输入或选择一个有效的本地文件夹路径")
    target = Path(raw).expanduser().resolve()
    if _is_unsafe_root(target):
        raise ValueError(f"安全限制：不能直接选择磁盘根目录（{target}），请在其中选择一个子文件夹或新建文件夹")
    if target.exists():
        if not target.is_dir():
            raise ValueError(f"目标路径是文件而非文件夹：{target}")
        return target
    if not create_if_missing:
        raise FileNotFoundError(f"文件夹不存在：{target}（如需新建请勾选或使用新建模式）")
    target.mkdir(parents=True, exist_ok=True)
    return target


def pick_folder_via_subprocess(
    initial_dir: str | Path | None = None,
    *,
    title: str = "选择或新建本地记忆文件夹（Local Memory V5）",
    timeout: int = 180,
) -> dict[str, Any]:
    """
    通过独立 Python 子进程弹出系统原生文件夹选择器（支持窗口内直接新建文件夹）。
    绝不在 Web 服务线程中直接调用 tkinter，防止 Windows 线程冲突与服务崩溃。
    """
    cmd = [sys.executable, "-X", "utf8", "-m", "app.folder_picker", "--title", title]
    if initial_dir:
        init_path = Path(initial_dir).expanduser()
        if init_path.exists() and init_path.is_dir():
            cmd.extend(["--initial-dir", str(init_path)])

    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    code_root = str(get_code_root())
    existing_py = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{code_root}{os.pathsep}{existing_py}" if existing_py else code_root

    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=timeout,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {"cancelled": True, "path": None, "error": "等待选择文件夹超时，请重新点击按钮"}
    except Exception as exc:
        return {"cancelled": True, "path": None, "error": f"拉起文件夹选择器失败：{exc}"}

    stdout = (proc.stdout or "").strip()
    if stdout:
        # 取最后一行 JSON，避免 Tcl/Tk 警告干扰解析
        for line in reversed(stdout.splitlines()):
            line = line.strip()
            if line.startswith("{") and line.endswith("}"):
                try:
                    data = json.loads(line)
                    selected = data.get("path")
                    return {
                        "cancelled": bool(data.get("cancelled", not bool(selected))),
                        "path": str(Path(selected).resolve()) if selected else None,
                        "error": data.get("error"),
                    }
                except json.JSONDecodeError:
                    pass

    stderr = (proc.stderr or "").strip()
    return {
        "cancelled": True,
        "path": None,
        "error": stderr or f"文件夹选择器异常退出（code={proc.returncode}）",
    }


def _run_tk_dialog(initial_dir: str | None, title: str) -> dict[str, Any]:
    """在独立子进程主线程内执行 tkinter 文件夹选择弹窗并强制置顶。"""
    try:
        import tkinter as tk
        from tkinter import filedialog
    except Exception as exc:
        return {"cancelled": True, "path": None, "error": f"当前 Python 环境缺少 tkinter 图形组件：{exc}"}

    root = None
    try:
        root = tk.Tk()
        root.withdraw()
        # 强制窗口置顶并获取焦点，防止弹窗藏在浏览器后面
        root.attributes("-topmost", True)
        root.update_idletasks()
        root.lift()
        try:
            root.focus_force()
        except Exception:
            pass

        kwargs: dict[str, Any] = {
            "parent": root,
            "title": title,
            "mustexist": False,
        }
        if initial_dir and Path(initial_dir).is_dir():
            kwargs["initialdir"] = initial_dir

        selected = filedialog.askdirectory(**kwargs)
        if not selected:
            return {"cancelled": True, "path": None, "error": None}
        return {"cancelled": False, "path": str(Path(selected).resolve()), "error": None}
    except Exception as exc:
        return {"cancelled": True, "path": None, "error": str(exc)}
    finally:
        if root is not None:
            try:
                root.destroy()
            except Exception:
                pass


def main() -> None:
    parser = argparse.ArgumentParser(description="Local Memory V5 Native Folder Picker")
    parser.add_argument("--initial-dir", type=str, default=None)
    parser.add_argument("--title", type=str, default="选择或新建本地记忆文件夹（Local Memory V5）")
    args = parser.parse_args()
    result = _run_tk_dialog(args.initial_dir, args.title)
    sys.stdout.write(json.dumps(result, ensure_ascii=False) + "\n")
    sys.stdout.flush()


if __name__ == "__main__":
    main()
