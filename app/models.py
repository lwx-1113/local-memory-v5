"""记忆文档与待审核提案的数据模型、YAML Frontmatter 序列化与反序列化。"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VALID_LAYERS = ("identity", "projects", "experience")
VALID_ACTIONS = ("create", "update", "merge", "archive", "delete")
VALID_REVIEW_STATUSES = ("verified", "unverified")

_ID_SAFE_RE = re.compile(r"[^a-zA-Z0-9_-]+")
_FRONTMATTER_SEP = "---"


def now_iso() -> str:
    """返回带本地时区偏移的 ISO8601 时间戳。"""
    return datetime.now().astimezone().isoformat(timespec="seconds")


def parse_iso(value: str | None) -> datetime:
    """解析 ISO8601 时间戳，容错回退到当前时间。"""
    if not value:
        return datetime.now(timezone.utc)
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.now().astimezone().tzinfo)
        return dt
    except ValueError:
        return datetime.now(timezone.utc)


def generate_doc_id(layer: str, title: str) -> str:
    """根据层级与标题生成安全、稳定的唯一文档 ID。"""
    prefix_map = {"identity": "id", "projects": "proj", "experience": "exp"}
    prefix = prefix_map.get(layer, "mem")
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    ascii_slug = _ID_SAFE_RE.sub("_", title.strip().lower()).strip("_")[:24]
    digest = hashlib.sha1(f"{layer}:{title}:{ts}:{now_iso()}".encode("utf-8")).hexdigest()[:6]
    if ascii_slug:
        return f"{prefix}_{ts}_{ascii_slug}_{digest}"
    return f"{prefix}_{ts}_{digest}"


def sanitize_id(raw_id: str) -> str:
    """严格校验文档或提案 ID，彻底杜绝路径穿越。"""
    cleaned = (raw_id or "").strip()
    if not cleaned or "/" in cleaned or "\\" in cleaned or ".." in cleaned:
        raise ValueError(f"非法 ID: {raw_id!r}")
    if not re.fullmatch(r"[A-Za-z0-9_.-]{1,120}", cleaned):
        raise ValueError(f"ID 包含非法字符: {raw_id!r}")
    return cleaned


def normalize_tags(tags: Any) -> list[str]:
    """规范化标签列表，自动去空白与去重。"""
    if not tags:
        return []
    if isinstance(tags, str):
        items = re.split(r"[,，、;；]+", tags)
    elif isinstance(tags, (list, tuple, set)):
        items = [str(x) for x in tags]
    else:
        items = [str(tags)]
    result: list[str] = []
    seen: set[str] = set()
    for item in items:
        t = item.strip().lstrip("#")
        if t and t.lower() not in seen:
            seen.add(t.lower())
            result.append(t)
    return result


def _format_yaml_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, list):
        return json.dumps(value, ensure_ascii=False)
    text = str(value)
    # 含特殊字符或前后空格时用 JSON 双引号安全转义（合法 YAML 1.2 子集）
    if (
        text == ""
        or text.strip() != text
        or any(ch in text for ch in (":", "#", "\n", "\r", '"', "'", "[", "]", "{", "}"))
        or text.lower() in {"true", "false", "null", "none", "~"}
    ):
        return json.dumps(text, ensure_ascii=False)
    return text


def _parse_yaml_value(raw: str) -> Any:
    val = raw.strip()
    if val == "":
        return ""
    if val.lower() == "true":
        return True
    if val.lower() == "false":
        return False
    if val.lower() in {"null", "none", "~"}:
        return None
    if val.startswith("[") and val.endswith("]"):
        try:
            parsed = json.loads(val)
            if isinstance(parsed, list):
                return parsed
        except json.JSONDecodeError:
            inner = val[1:-1].strip()
            if not inner:
                return []
            return [item.strip().strip('"').strip("'") for item in inner.split(",") if item.strip()]
    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
        try:
            return json.loads(val)
        except json.JSONDecodeError:
            return val[1:-1]
    if re.fullmatch(r"-?\d+", val):
        return int(val)
    if re.fullmatch(r"-?\d+\.\d+", val):
        return float(val)
    return val


def parse_frontmatter(markdown_text: str) -> tuple[dict[str, Any], str]:
    """解析 Markdown 顶部 YAML Frontmatter，返回 (meta, body)。"""
    text = markdown_text.lstrip("\ufeff")
    lines = text.splitlines()
    if not lines or lines[0].strip() != _FRONTMATTER_SEP:
        return {}, text.strip()

    end_idx = -1
    for i in range(1, len(lines)):
        if lines[i].strip() == _FRONTMATTER_SEP:
            end_idx = i
            break
    if end_idx == -1:
        return {}, text.strip()

    meta: dict[str, Any] = {}
    for line in lines[1:end_idx]:
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or ":" not in line:
            continue
        key, raw_val = line.split(":", 1)
        meta[key.strip()] = _parse_yaml_value(raw_val)

    body = "\n".join(lines[end_idx + 1 :]).strip()
    return meta, body


@dataclass
class MemoryDoc:
    """标准记忆文档模型（映射到单条本地 Markdown 文件）。"""

    id: str
    title: str
    layer: str
    content: str
    tags: list[str] = field(default_factory=list)
    importance: int = 3
    pinned: bool = False
    review_status: str = "verified"
    source_agent: str = "user"
    created_at: str = field(default_factory=now_iso)
    updated_at: str = field(default_factory=now_iso)
    last_accessed_at: str = field(default_factory=now_iso)
    access_count: int = 1
    archived: bool = False
    archived_at: str | None = None
    file_path: str | None = None

    def __post_init__(self) -> None:
        self.id = sanitize_id(self.id)
        if self.layer not in VALID_LAYERS:
            raise ValueError(f"无效层级: {self.layer}")
        self.title = (self.title or self.id).strip()
        self.tags = normalize_tags(self.tags)
        self.importance = max(1, min(5, int(self.importance)))
        self.pinned = bool(self.pinned) or (self.layer == "identity")
        if self.review_status not in VALID_REVIEW_STATUSES:
            self.review_status = "verified"
        self.access_count = max(0, int(self.access_count))
        self.content = (self.content or "").strip()

    def to_markdown(self) -> str:
        """序列化为带 YAML Frontmatter 的人类可读 Markdown 文本。"""
        fields: list[tuple[str, Any]] = [
            ("id", self.id),
            ("title", self.title),
            ("layer", self.layer),
            ("tags", self.tags),
            ("importance", self.importance),
            ("pinned", self.pinned),
            ("review_status", self.review_status),
            ("source_agent", self.source_agent),
            ("created_at", self.created_at),
            ("updated_at", self.updated_at),
            ("last_accessed_at", self.last_accessed_at),
            ("access_count", self.access_count),
        ]
        if self.archived:
            fields.append(("archived", True))
            if self.archived_at:
                fields.append(("archived_at", self.archived_at))
        header_lines = [_FRONTMATTER_SEP]
        for k, v in fields:
            header_lines.append(f"{k}: {_format_yaml_value(v)}")
        header_lines.append(_FRONTMATTER_SEP)
        return "\n".join(header_lines) + "\n\n" + self.content + "\n"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "layer": self.layer,
            "content": self.content,
            "tags": list(self.tags),
            "importance": self.importance,
            "pinned": self.pinned,
            "review_status": self.review_status,
            "source_agent": self.source_agent,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "last_accessed_at": self.last_accessed_at,
            "access_count": self.access_count,
            "archived": self.archived,
            "archived_at": self.archived_at,
            "file_path": self.file_path,
        }

    @classmethod
    def from_file(cls, path: Path, inferred_layer: str, archived: bool = False) -> "MemoryDoc":
        raw_text = path.read_text(encoding="utf-8")
        meta, body = parse_frontmatter(raw_text)
        doc_id = str(meta.get("id") or path.stem)
        layer = str(meta.get("layer") or inferred_layer)
        if layer not in VALID_LAYERS:
            layer = inferred_layer
        title = str(meta.get("title") or path.stem)
        ts = now_iso()
        return cls(
            id=doc_id,
            title=title,
            layer=layer,
            content=body,
            tags=normalize_tags(meta.get("tags")),
            importance=int(meta.get("importance", 3)),
            pinned=bool(meta.get("pinned", layer == "identity")),
            review_status=str(meta.get("review_status") or "verified"),
            source_agent=str(meta.get("source_agent") or "user"),
            created_at=str(meta.get("created_at") or ts),
            updated_at=str(meta.get("updated_at") or ts),
            last_accessed_at=str(meta.get("last_accessed_at") or meta.get("updated_at") or ts),
            access_count=int(meta.get("access_count", 1)),
            archived=archived or bool(meta.get("archived", False)),
            archived_at=str(meta["archived_at"]) if meta.get("archived_at") else None,
            file_path=str(path),
        )


@dataclass
class PendingProposal:
    """待审核提案模型（对应 queue/pending/<proposal_id>.json）。"""

    proposal_id: str
    action: str
    layer: str
    title: str
    content: str
    reason: str
    source_agent: str = "ai"
    target_id: str | None = None
    related_ids: list[str] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    importance: int = 3
    pinned: bool = False
    created_at: str = field(default_factory=now_iso)
    status: str = "pending"
    metadata: dict[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.proposal_id = sanitize_id(self.proposal_id)
        if self.action not in VALID_ACTIONS:
            raise ValueError(f"无效提案动作: {self.action}")
        if self.layer not in VALID_LAYERS:
            raise ValueError(f"无效提案层级: {self.layer}")
        if self.target_id:
            self.target_id = sanitize_id(self.target_id)
        self.related_ids = [sanitize_id(rid) for rid in (self.related_ids or [])]
        self.tags = normalize_tags(self.tags)
        self.importance = max(1, min(5, int(self.importance)))
        self.pinned = bool(self.pinned) or (self.layer == "identity")

    def to_dict(self) -> dict[str, Any]:
        return {
            "proposal_id": self.proposal_id,
            "action": self.action,
            "layer": self.layer,
            "target_id": self.target_id,
            "related_ids": list(self.related_ids),
            "title": self.title,
            "tags": list(self.tags),
            "importance": self.importance,
            "pinned": self.pinned,
            "content": self.content,
            "reason": self.reason,
            "source_agent": self.source_agent,
            "created_at": self.created_at,
            "status": self.status,
            "metadata": dict(self.metadata),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "PendingProposal":
        return cls(
            proposal_id=str(data["proposal_id"]),
            action=str(data["action"]),
            layer=str(data["layer"]),
            target_id=data.get("target_id"),
            related_ids=list(data.get("related_ids") or []),
            title=str(data.get("title") or ""),
            tags=normalize_tags(data.get("tags")),
            importance=int(data.get("importance", 3)),
            pinned=bool(data.get("pinned", False)),
            content=str(data.get("content") or ""),
            reason=str(data.get("reason") or ""),
            source_agent=str(data.get("source_agent") or "ai"),
            created_at=str(data.get("created_at") or now_iso()),
            status=str(data.get("status") or "pending"),
            metadata=dict(data.get("metadata") or {}),
        )
