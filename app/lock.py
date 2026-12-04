"""跨进程文件锁与原子写文件工具（Windows / POSIX 通用，支持同线程安全重入）。"""

from __future__ import annotations

import os
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

if os.name == "nt":
    import msvcrt
else:
    import fcntl


_THREAD_LOCKS: dict[str, threading.RLock] = {}
_THREAD_LOCKS_GUARD = threading.Lock()
_THREAD_LOCAL = threading.local()


def _get_thread_lock(lock_path: Path) -> threading.RLock:
    key = str(lock_path.resolve())
    with _THREAD_LOCKS_GUARD:
        lock = _THREAD_LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _THREAD_LOCKS[key] = lock
        return lock


def _get_reentry_depths() -> dict[str, int]:
    depths = getattr(_THREAD_LOCAL, "lock_depths", None)
    if depths is None:
        depths = {}
        _THREAD_LOCAL.lock_depths = depths
    return depths


@contextmanager
def workspace_lock(lock_path: Path, timeout_seconds: float = 15.0) -> Iterator[None]:
    """同时提供同线程安全重入 + 多线程互斥 + 跨进程文件独占锁，保障多 Agent 并发安全。"""
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    key = str(lock_path.resolve())
    depths = _get_reentry_depths()
    current_depth = depths.get(key, 0)

    # 同线程已持有该锁，直接重入放行（避免 Windows msvcrt 对新句柄自锁）
    if current_depth > 0:
        depths[key] = current_depth + 1
        try:
            yield
        finally:
            depths[key] -= 1
        return

    tlock = _get_thread_lock(lock_path)
    deadline = time.monotonic() + timeout_seconds

    acquired_thread = tlock.acquire(timeout=timeout_seconds)
    if not acquired_thread:
        raise TimeoutError(f"等待内存锁超时（{timeout_seconds}s）")

    fh = None
    file_locked = False
    try:
        fh = open(lock_path, "a+b")
        fh.seek(0)
        if lock_path.stat().st_size == 0:
            fh.write(b"0")
            fh.flush()
        while True:
            try:
                fh.seek(0)
                if os.name == "nt":
                    msvcrt.locking(fh.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                file_locked = True
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise TimeoutError(f"等待跨进程文件锁超时（{timeout_seconds}s）：{lock_path}")
                time.sleep(0.05)

        depths[key] = 1
        try:
            yield
        finally:
            depths.pop(key, None)
    finally:
        if fh is not None:
            try:
                if file_locked:
                    fh.seek(0)
                    if os.name == "nt":
                        msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
            finally:
                fh.close()
        tlock.release()


def atomic_write_text(path: Path, content: str) -> None:
    """原子写入 UTF-8 文本文件，避免并发或异常中断导致文件截断。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(f".{path.name}.{os.getpid()}.{threading.get_ident()}.tmp")
    try:
        tmp_path.write_text(content, encoding="utf-8", newline="\n")
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass
        raise
