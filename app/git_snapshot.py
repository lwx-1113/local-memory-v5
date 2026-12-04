"""本地 Git 快照管理器（含无 Git 时的优雅降级，绝不修改全局配置、不推送远端）。"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class SnapshotResult:
    available: bool
    created: bool
    commit_hash: str | None
    message: str


class GitSnapshotManager:
    """仅作用于记忆库根目录的本地 Git 快照封装。"""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def git_binary(self) -> str | None:
        return shutil.which("git")

    def is_available(self) -> bool:
        return self.git_binary() is not None

    def _run_git(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        git_bin = self.git_binary()
        if not git_bin:
            raise FileNotFoundError("未检测到 git 命令")
        env = os.environ.copy()
        env["LC_ALL"] = "C.UTF-8"
        return subprocess.run(
            [git_bin, "-c", "core.quotepath=false", *args],
            cwd=str(self.root),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env=env,
            timeout=20,
            check=False,
        )

    def ensure_repo(self) -> SnapshotResult:
        """若本机有 git 且当前目录未初始化仓库，则初始化局部仓库并设置局部提交身份。"""
        if not self.is_available():
            return SnapshotResult(
                available=False,
                created=False,
                commit_hash=None,
                message="本机未检测到 git 命令，已自动跳过 Git 快照（不影响记忆库读写与梦境整理）。",
            )
        git_dir = self.root / ".git"
        if not git_dir.exists():
            init_res = self._run_git(["init"])
            if init_res.returncode != 0:
                return SnapshotResult(
                    available=False,
                    created=False,
                    commit_hash=None,
                    message=f"本地 Git 初始化失败，已自动降级跳过：{init_res.stderr.strip()}",
                )
            # 仅设置当前仓库局部配置，绝不触碰用户全局 git config
            self._run_git(["config", "--local", "user.name", "LocalMemoryV5"])
            self._run_git(["config", "--local", "user.email", "local-memory@127.0.0.1"])
            self._run_git(["config", "--local", "core.quotepath", "false"])
        else:
            # 确保局部提交身份存在（即使未设置全局 user.name/email 也能正常 commit）
            name_check = self._run_git(["config", "--get", "user.name"])
            if name_check.returncode != 0 or not name_check.stdout.strip():
                self._run_git(["config", "--local", "user.name", "LocalMemoryV5"])
            email_check = self._run_git(["config", "--get", "user.email"])
            if email_check.returncode != 0 or not email_check.stdout.strip():
                self._run_git(["config", "--local", "user.email", "local-memory@127.0.0.1"])

        return SnapshotResult(available=True, created=False, commit_hash=self._head_hash(), message="本地 Git 快照就绪")

    def _head_hash(self) -> str | None:
        if not self.is_available() or not (self.root / ".git").exists():
            return None
        res = self._run_git(["rev-parse", "--short", "HEAD"])
        return res.stdout.strip() if res.returncode == 0 and res.stdout.strip() else None

    def create_snapshot(self, reason: str) -> SnapshotResult:
        """对 memory/、queue/、MASTER_RULES.md、config.json 等变更创建本地快照。"""
        ready = self.ensure_repo()
        if not ready.available:
            return ready

        add_targets = [
            p
            for p in ["MASTER_RULES.md", "config.json", ".gitignore", "memory", "queue"]
            if (self.root / p).exists()
        ]
        if not add_targets:
            return SnapshotResult(available=True, created=False, commit_hash=self._head_hash(), message="无快照目标")

        add_res = self._run_git(["add", "-A", "--", *add_targets])
        if add_res.returncode != 0:
            return SnapshotResult(
                available=True,
                created=False,
                commit_hash=self._head_hash(),
                message=f"Git 暂存跳过：{add_res.stderr.strip()}",
            )

        status_res = self._run_git(["status", "--porcelain", "--", *add_targets])
        if status_res.returncode == 0 and not status_res.stdout.strip():
            return SnapshotResult(
                available=True,
                created=False,
                commit_hash=self._head_hash(),
                message="当前无新增变更，无需重复快照",
            )

        commit_msg = f"auto-snapshot: {reason}"
        commit_res = self._run_git(["commit", "-m", commit_msg])
        if commit_res.returncode != 0:
            return SnapshotResult(
                available=True,
                created=False,
                commit_hash=self._head_hash(),
                message=f"Git 快照跳过：{commit_res.stderr.strip()}",
            )

        head = self._head_hash()
        return SnapshotResult(
            available=True,
            created=True,
            commit_hash=head,
            message=f"已创建本地 Git 快照 {head}",
        )

    def list_snapshots(self, limit: int = 20) -> dict[str, Any]:
        """列出最近的本地快照提交记录（供 Web 控制台展示）。"""
        if not self.is_available():
            return {
                "available": False,
                "notice": "本机未检测到 git 命令，已自动跳过 Git 快照；记忆库与梦境整理仍可正常使用。",
                "snapshots": [],
            }
        if not (self.root / ".git").exists():
            return {
                "available": True,
                "notice": "本地 Git 仓库尚未产生快照，首次初始化或执行梦境整理后会自动记录。",
                "snapshots": [],
            }
        res = self._run_git(
            [
                "log",
                f"-n{max(1, min(50, int(limit)))}",
                "--date=iso-strict",
                "--pretty=format:%h\t%ad\t%s",
            ]
        )
        if res.returncode != 0:
            return {
                "available": True,
                "notice": "尚无提交快照记录。",
                "snapshots": [],
            }
        items: list[dict[str, str]] = []
        for line in res.stdout.splitlines():
            parts = line.split("\t", 2)
            if len(parts) == 3:
                items.append({"hash": parts[0], "date": parts[1], "message": parts[2]})
        return {
            "available": True,
            "notice": "本地 Git 自动快照正常运行中（仅本机存储，不推送远端）。",
            "snapshots": items,
        }
