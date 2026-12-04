"""配置加载、校验与路径管理模块（纯 Python 标准库）。"""

from __future__ import annotations

import copy
import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse


DEFAULT_CONFIG: dict[str, Any] = {
    "version": "5.0",
    "server": {
        "host": "127.0.0.1",
        "port": 18765,
    },
    "cold_thresholds_days": {
        "projects": 30,
        "experience": 90,
    },
    "cold_experience_max_access_count": 3,
    "duplicate_similarity_threshold": 0.78,
    "auto_dream": {
        "enabled": True,
        "interval_hours": 24,
    },
    "git_auto_snapshot": True,
    "security": {
        "block_secrets": True,
    },
    "ollama": {
        "enabled": False,
        "base_url": "http://127.0.0.1:11434",
        "model": "qwen2.5:7b",
        "timeout_seconds": 30,
    },
}

ALLOWED_LOCAL_HOSTS = {"127.0.0.1", "localhost", "::1"}

LAYER_DIRS = {
    "identity": "01_identity",
    "projects": "02_projects",
    "experience": "03_experience",
}

LAYER_LABELS = {
    "identity": "核心偏好与身份",
    "projects": "项目与任务上下文",
    "experience": "历史有效经验",
    "archive": "归档冷存",
}


def deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    """递归合并配置字典，缺失项自动补齐默认值。"""
    result = copy.deepcopy(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(result.get(key), dict):
            result[key] = deep_merge(result[key], value)
        else:
            result[key] = copy.deepcopy(value)
    return result


def validate_local_host(host: str) -> str:
    """强制服务绑定仅限本机回环地址，防止暴露到局域网/公网。"""
    cleaned = (host or "127.0.0.1").strip().lower()
    if cleaned not in ALLOWED_LOCAL_HOSTS:
        raise ValueError(f"安全限制：服务仅允许绑定本地地址 {sorted(ALLOWED_LOCAL_HOSTS)}，拒绝使用 {host!r}")
    return "127.0.0.1" if cleaned == "localhost" else cleaned


def validate_ollama_url(url: str) -> str:
    """离线边界校验：本地 Ollama 接口仅允许访问本机回环地址。"""
    cleaned = (url or "http://127.0.0.1:11434").strip().rstrip("/")
    parsed = urlparse(cleaned)
    if parsed.scheme not in {"http", "https"}:
        raise ValueError("Ollama 地址必须为 http 或 https 协议")
    hostname = (parsed.hostname or "").lower()
    if hostname not in ALLOWED_LOCAL_HOSTS:
        raise ValueError(
            f"离线边界限制：Ollama 地址仅允许指向本机（127.0.0.1/localhost），检测到 {hostname!r}"
        )
    return cleaned


@dataclass(frozen=True)
class WorkspacePaths:
    """统一管理记忆库根目录及各子目录路径。"""

    root: Path

    @property
    def config_file(self) -> Path:
        return self.root / "config.json"

    @property
    def master_rules(self) -> Path:
        return self.root / "MASTER_RULES.md"

    @property
    def memory_dir(self) -> Path:
        return self.root / "memory"

    @property
    def identity_dir(self) -> Path:
        return self.memory_dir / LAYER_DIRS["identity"]

    @property
    def projects_dir(self) -> Path:
        return self.memory_dir / LAYER_DIRS["projects"]

    @property
    def experience_dir(self) -> Path:
        return self.memory_dir / LAYER_DIRS["experience"]

    @property
    def archive_dir(self) -> Path:
        return self.memory_dir / "99_archive"

    @property
    def queue_dir(self) -> Path:
        return self.root / "queue"

    @property
    def pending_dir(self) -> Path:
        return self.queue_dir / "pending"

    @property
    def sessions_dir(self) -> Path:
        return self.queue_dir / "sessions"

    @property
    def sessions_processed_dir(self) -> Path:
        return self.sessions_dir / "processed"

    @property
    def rejected_dir(self) -> Path:
        return self.queue_dir / "rejected"

    @property
    def revisions_dir(self) -> Path:
        return self.queue_dir / "revisions"

    @property
    def runtime_dir(self) -> Path:
        return self.root / "runtime"

    @property
    def index_db(self) -> Path:
        return self.runtime_dir / "index.sqlite3"

    @property
    def lock_file(self) -> Path:
        return self.runtime_dir / "memory.lock"

    @property
    def pid_file(self) -> Path:
        return self.runtime_dir / "server.pid"

    @property
    def dream_reports_dir(self) -> Path:
        return self.runtime_dir / "dream_reports"

    @property
    def adapters_dir(self) -> Path:
        return self.root / "adapters"

    @property
    def adapters_generated_dir(self) -> Path:
        return self.adapters_dir / "generated"

    def layer_dir(self, layer: str) -> Path:
        if layer not in LAYER_DIRS:
            raise ValueError(f"无效记忆层级: {layer}")
        return self.memory_dir / LAYER_DIRS[layer]

    def ensure_dirs(self) -> None:
        for d in [
            self.identity_dir,
            self.projects_dir,
            self.experience_dir,
            self.archive_dir,
            self.pending_dir,
            self.sessions_dir,
            self.sessions_processed_dir,
            self.rejected_dir,
            self.revisions_dir,
            self.runtime_dir,
            self.dream_reports_dir,
            self.adapters_generated_dir,
        ]:
            d.mkdir(parents=True, exist_ok=True)


def get_code_root() -> Path:
    """返回程序代码架子所在根目录。"""
    return Path(__file__).resolve().parent.parent


def get_pointer_file() -> Path:
    """返回本机当前记忆目录指针文件（不入 Git，仅存本机路径与最近使用列表）。"""
    env_ptr = (os.environ.get("LOCAL_MEMORY_POINTER_FILE") or "").strip()
    if env_ptr:
        return Path(env_ptr).expanduser().resolve()
    return (Path.home() / ".local-memory-v5" / "workspace.json").resolve()


def _path_key(p: str | Path) -> str:
    norm = os.path.normpath(str(p))
    return norm.lower() if os.name == "nt" else norm


def load_workspace_pointer() -> dict[str, Any]:
    """读取本机目录指针与最近使用的记忆文件夹列表。"""
    ptr = get_pointer_file()
    if not ptr.exists():
        return {"active_root": None, "recent_roots": []}
    try:
        data = json.loads(ptr.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            return {"active_root": None, "recent_roots": []}
    except Exception:
        return {"active_root": None, "recent_roots": []}

    active_raw = str(data.get("active_root") or "").strip()
    active_root = str(Path(active_raw).expanduser().resolve()) if active_raw else None

    recent: list[str] = []
    seen: set[str] = set()
    for item in data.get("recent_roots") or []:
        raw = str(item or "").strip()
        if not raw:
            continue
        resolved = str(Path(raw).expanduser().resolve())
        k = _path_key(resolved)
        if k not in seen:
            seen.add(k)
            recent.append(resolved)

    if active_root and _path_key(active_root) not in seen:
        recent.insert(0, active_root)
    return {"active_root": active_root, "recent_roots": recent}


def save_workspace_pointer(active_root: str | Path, *, max_recent: int = 8) -> dict[str, Any]:
    """原子更新本机当前记忆目录指针与最近使用历史。"""
    resolved = str(Path(active_root).expanduser().resolve())
    current = load_workspace_pointer()
    recent: list[str] = [resolved]
    seen: set[str] = {_path_key(resolved)}

    for item in current.get("recent_roots") or []:
        k = _path_key(item)
        if k not in seen:
            seen.add(k)
            recent.append(item)
        if len(recent) >= max_recent:
            break

    payload = {"active_root": resolved, "recent_roots": recent}
    ptr = get_pointer_file()
    ptr.parent.mkdir(parents=True, exist_ok=True)
    tmp = ptr.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, ptr)
    return payload


def resolve_root(root: str | Path | None = None) -> Path:
    """解析记忆库根目录，优先级：参数 > 环境变量 > 本机指针文件 > 代码架子目录。"""
    if root is not None:
        return Path(root).expanduser().resolve()
    env_root = (os.environ.get("LOCAL_MEMORY_ROOT") or "").strip()
    if env_root:
        return Path(env_root).expanduser().resolve()
    ptr = load_workspace_pointer()
    if ptr.get("active_root"):
        return Path(ptr["active_root"]).expanduser().resolve()
    return get_code_root()


def load_config(paths: WorkspacePaths) -> dict[str, Any]:
    """读取并校验配置，不存在时自动写入默认配置。"""
    if not paths.config_file.exists():
        cfg = copy.deepcopy(DEFAULT_CONFIG)
        save_config(paths, cfg)
        return cfg
    raw = json.loads(paths.config_file.read_text(encoding="utf-8"))
    cfg = deep_merge(DEFAULT_CONFIG, raw if isinstance(raw, dict) else {})
    cfg["server"]["host"] = validate_local_host(cfg["server"]["host"])
    cfg["server"]["port"] = int(cfg["server"]["port"])
    if not (1024 <= cfg["server"]["port"] <= 65535):
        raise ValueError(f"端口必须在 1024-65535 之间，当前值: {cfg['server']['port']}")
    cfg["ollama"]["base_url"] = validate_ollama_url(cfg["ollama"]["base_url"])
    return cfg


def save_config(paths: WorkspacePaths, config: dict[str, Any]) -> dict[str, Any]:
    """校验并持久化配置文件。"""
    merged = deep_merge(DEFAULT_CONFIG, config)
    merged["server"]["host"] = validate_local_host(merged["server"]["host"])
    merged["server"]["port"] = int(merged["server"]["port"])
    if not (1024 <= merged["server"]["port"] <= 65535):
        raise ValueError(f"端口必须在 1024-65535 之间，当前值: {merged['server']['port']}")
    merged["ollama"]["base_url"] = validate_ollama_url(merged["ollama"]["base_url"])
    merged["cold_thresholds_days"]["projects"] = max(1, int(merged["cold_thresholds_days"]["projects"]))
    merged["cold_thresholds_days"]["experience"] = max(1, int(merged["cold_thresholds_days"]["experience"]))
    merged["auto_dream"]["interval_hours"] = max(1, int(merged["auto_dream"]["interval_hours"]))
    merged["duplicate_similarity_threshold"] = min(
        0.99, max(0.4, float(merged["duplicate_similarity_threshold"]))
    )
    paths.root.mkdir(parents=True, exist_ok=True)
    tmp_path = paths.config_file.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(merged, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_path, paths.config_file)
    return merged
