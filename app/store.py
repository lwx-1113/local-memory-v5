"""透明本地记忆仓储：统一管理四层 Markdown 文件、待审核队列、会话捕获与精准一键撤回。"""

from __future__ import annotations

import json
import os
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import LAYER_DIRS, LAYER_LABELS, WorkspacePaths, get_code_root, load_config, save_config
from .git_snapshot import GitSnapshotManager
from .index_db import MemoryIndexDB
from .lock import atomic_write_text, workspace_lock
from .models import (
    VALID_ACTIONS,
    VALID_LAYERS,
    MemoryDoc,
    PendingProposal,
    generate_doc_id,
    normalize_tags,
    now_iso,
    sanitize_id,
)
from .security import SecretGuard


DEFAULT_INITIAL_MEMORIES: list[dict[str, Any]] = [
    {
        "id": "id_user_profile",
        "layer": "identity",
        "title": "用户画像与核心偏好",
        "tags": ["用户画像", "核心偏好"],
        "importance": 5,
        "pinned": True,
        "content": (
            "## 基本定位\n"
            "- 本文件存放你的长期身份、技术背景与通用工作偏好，所有 AI 启动时会自动加载。\n\n"
            "## 长期偏好（可直接点击右上角编辑完善）\n"
            "- 希望多个 AI（Gemini / Claude / GLM / 千问 / 豆包等）共享同一套事实上下文，切换模型无需重复交代背景。\n"
            "- 注重隐私与离线可控，所有记忆数据透明保存在本地 Markdown 文件中。"
        ),
    },
    {
        "id": "id_communication_style",
        "layer": "identity",
        "title": "沟通与工程协作风格",
        "tags": ["沟通风格", "协作规范"],
        "importance": 5,
        "pinned": True,
        "content": (
            "## 表达偏好\n"
            "- 全程使用简体中文交流、写注释和文档。\n"
            "- 结论先行，直接给可执行方案，不堆砌套话。\n\n"
            "## 工程原则\n"
            "- 涉及多文件重构或高风险操作前，先对齐方案再动手。\n"
            "- 绝不在代码或记忆库中保存真实 API Key、密码等敏感凭据。"
        ),
    },
    {
        "id": "proj_local_memory_v5",
        "layer": "projects",
        "title": "本地共享记忆系统（Local Memory V5）",
        "tags": ["本地记忆", "MCP", "多Agent"],
        "importance": 4,
        "pinned": False,
        "content": (
            "## 项目目标\n"
            "打造 100% 纯离线、零第三方依赖的多 AI 本地共享记忆库，支持本地 MCP 读写、全中文 Web 控制台、网页版 AI 快捷桥接与梦境整理引擎。\n\n"
            "## 当前状态\n"
            "- 已完成基础目录、规则文件、离线中文检索与控制台初始化。\n"
            "- 下一步：根据个人习惯补充核心偏好文档，并将 MCP 配置接入日常使用的 AI 客户端。"
        ),
    },
]


class MemoryStore:
    """多 Agent 与 Web 控制台共享的统一记忆仓储。"""

    def __init__(self, root: Path) -> None:
        self.paths = WorkspacePaths(root=root.resolve())
        self.paths.ensure_dirs()
        self.config = load_config(self.paths)
        self.guard = SecretGuard()
        self.git = GitSnapshotManager(self.paths.root)
        self.index = MemoryIndexDB(self.paths.index_db)

    def reload_config(self) -> dict[str, Any]:
        self.config = load_config(self.paths)
        return self.config

    def update_config(self, new_config: dict[str, Any]) -> dict[str, Any]:
        with workspace_lock(self.paths.lock_file):
            self.config = save_config(self.paths, new_config)
            return self.config

    def close(self) -> None:
        """安全释放底层 SQLite 索引句柄，便于热切换记忆库目录。"""
        try:
            self.index.close()
        except Exception:
            pass

    def _ensure_master_rules(self) -> None:
        """若新建的记忆文件夹中尚无 MASTER_RULES.md，则自动从程序架子复制标准规则。"""
        if self.paths.master_rules.exists():
            return
        template = get_code_root() / "MASTER_RULES.md"
        if template.is_file() and template.resolve() != self.paths.master_rules.resolve():
            atomic_write_text(self.paths.master_rules, template.read_text(encoding="utf-8"))
        else:
            atomic_write_text(
                self.paths.master_rules,
                "# 本地共享记忆系统统一最高规则（Local Memory V5）\n\n"
                "- 默认严禁加载 `memory/99_archive/` 归档冷存。\n"
                "- 核心身份、历史经验与删改记忆一律走待审核队列；仅项目进度支持 `direct_if_allowed=true` 直写并留存撤回快照（更新已有项目必须传 `action=\"update\"` 与 `target_id` 防重复建卡）。\n"
                "- 用户说「存档」时直接更新记忆库项目卡并调用 `memory_log_session`，严禁往业务项目目录写入 `HANDOFF.md`；说「读档」时优先从记忆库读取最新进度。\n"
                "- 严禁写入真实 API Key、Token、密码等敏感信息。\n",
            )

    def ensure_initialized(self, seed_defaults: bool = True) -> dict[str, Any]:
        """初始化目录、默认模板、FTS5 索引与本地 Git 快照仓库。"""
        with workspace_lock(self.paths.lock_file):
            self.paths.ensure_dirs()
            self._ensure_master_rules()
            self.config = load_config(self.paths)

            seeded: list[str] = []
            if seed_defaults and not self._has_any_markdown():
                ts = now_iso()
                for item in DEFAULT_INITIAL_MEMORIES:
                    doc = MemoryDoc(
                        id=item["id"],
                        title=item["title"],
                        layer=item["layer"],
                        content=item["content"],
                        tags=item["tags"],
                        importance=item["importance"],
                        pinned=item["pinned"],
                        review_status="verified",
                        source_agent="system_init",
                        created_at=ts,
                        updated_at=ts,
                        last_accessed_at=ts,
                        access_count=1,
                    )
                    target = self._doc_path(doc.layer, doc.id, archived=False)
                    doc.file_path = str(target)
                    atomic_write_text(target, doc.to_markdown())
                    seeded.append(doc.id)

            indexed_count = self.rebuild_index()
            snapshot = (
                self.git.create_snapshot("init-workspace")
                if self.config.get("git_auto_snapshot", True)
                else None
            )
            return {
                "seeded": seeded,
                "indexed_count": indexed_count,
                "git": {
                    "available": snapshot.available if snapshot else self.git.is_available(),
                    "created": snapshot.created if snapshot else False,
                    "commit_hash": snapshot.commit_hash if snapshot else None,
                    "message": snapshot.message if snapshot else "已禁用自动 Git 快照",
                },
            }

    def _has_any_markdown(self) -> bool:
        for layer in VALID_LAYERS:
            if any(self.paths.layer_dir(layer).glob("*.md")):
                return True
        if any(self.paths.archive_dir.rglob("*.md")):
            return True
        return False

    def _doc_path(self, layer: str, doc_id: str, archived: bool = False) -> Path:
        safe_id = sanitize_id(doc_id)
        if archived:
            return self.paths.archive_dir / LAYER_DIRS[layer] / f"{safe_id}.md"
        return self.paths.layer_dir(layer) / f"{safe_id}.md"

    def _revision_path(self, doc_id: str) -> Path:
        return self.paths.revisions_dir / f"{sanitize_id(doc_id)}.json"

    def _has_revision_snapshot(self, doc_id: str) -> bool:
        return self._revision_path(doc_id).exists()

    def _scan_all_docs(self) -> list[MemoryDoc]:
        docs: list[MemoryDoc] = []
        for layer in VALID_LAYERS:
            layer_dir = self.paths.layer_dir(layer)
            if not layer_dir.exists():
                continue
            for md_path in sorted(layer_dir.glob("*.md")):
                docs.append(MemoryDoc.from_file(md_path, inferred_layer=layer, archived=False))

        if self.paths.archive_dir.exists():
            for layer, dirname in LAYER_DIRS.items():
                arch_layer_dir = self.paths.archive_dir / dirname
                if not arch_layer_dir.exists():
                    continue
                for md_path in sorted(arch_layer_dir.glob("*.md")):
                    docs.append(MemoryDoc.from_file(md_path, inferred_layer=layer, archived=True))
            # 兼容用户手动放入 99_archive 根目录的 md 文件
            for md_path in sorted(self.paths.archive_dir.glob("*.md")):
                docs.append(MemoryDoc.from_file(md_path, inferred_layer="experience", archived=True))
        return docs

    def _find_doc_file(self, doc_id: str) -> tuple[MemoryDoc, Path] | None:
        safe_id = sanitize_id(doc_id)
        for layer in VALID_LAYERS:
            p = self._doc_path(layer, safe_id, archived=False)
            if p.exists():
                return MemoryDoc.from_file(p, inferred_layer=layer, archived=False), p
        for layer in VALID_LAYERS:
            p = self._doc_path(layer, safe_id, archived=True)
            if p.exists():
                return MemoryDoc.from_file(p, inferred_layer=layer, archived=True), p
        # 回退全扫描匹配 Frontmatter 中的 id
        for doc in self._scan_all_docs():
            if doc.id == safe_id and doc.file_path:
                return doc, Path(doc.file_path)
        return None

    def rebuild_index(self) -> int:
        with workspace_lock(self.paths.lock_file):
            docs = self._scan_all_docs()
            return self.index.rebuild(docs)

    def _enrich_doc_dict(self, doc: MemoryDoc) -> dict[str, Any]:
        data = doc.to_dict()
        data["layer_label"] = LAYER_LABELS["archive"] if doc.archived else LAYER_LABELS.get(doc.layer, doc.layer)
        data["has_revert_snapshot"] = self._has_revision_snapshot(doc.id)
        return data

    def list_memories(
        self,
        *,
        layer: str | None = None,
        include_archive: bool = False,
        review_status: str | None = None,
    ) -> list[dict[str, Any]]:
        docs = self._scan_all_docs()
        result: list[dict[str, Any]] = []
        for doc in docs:
            if layer == "archive":
                if not doc.archived:
                    continue
            elif layer and layer != "all":
                if doc.archived or doc.layer != layer:
                    continue
            elif not include_archive and doc.archived:
                continue

            if review_status and doc.review_status != review_status:
                continue
            result.append(self._enrich_doc_dict(doc))

        result.sort(key=lambda d: (not d["pinned"], -d["importance"], d["updated_at"]), reverse=False)
        # 按置顶优先、重要度降序、更新时间降序稳定排序
        result.sort(key=lambda d: d["updated_at"], reverse=True)
        result.sort(key=lambda d: d["importance"], reverse=True)
        result.sort(key=lambda d: d["pinned"], reverse=True)
        return result

    def get_memory(self, doc_id: str, *, touch_access: bool = True) -> dict[str, Any] | None:
        with workspace_lock(self.paths.lock_file):
            found = self._find_doc_file(doc_id)
            if not found:
                return None
            doc, path = found
            if touch_access and not doc.archived:
                doc.last_accessed_at = now_iso()
                doc.access_count += 1
                atomic_write_text(path, doc.to_markdown())
                self.index.upsert(doc)
            return self._enrich_doc_dict(doc)

    def search(
        self,
        query: str,
        *,
        layer: str | None = None,
        include_archive: bool = False,
        tag: str | None = None,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        # 若索引不存在则自动重建
        if not self.paths.index_db.exists():
            self.rebuild_index()
        items = self.index.search(
            query,
            layer=layer,
            include_archive=include_archive,
            tag=tag,
            limit=limit,
        )
        for item in items:
            item["layer_label"] = (
                LAYER_LABELS["archive"] if item["archived"] else LAYER_LABELS.get(item["layer"], item["layer"])
            )
            item["has_revert_snapshot"] = self._has_revision_snapshot(item["id"])
        return items

    def get_master_rules(self) -> str:
        if self.paths.master_rules.exists():
            return self.paths.master_rules.read_text(encoding="utf-8")
        return ""

    def get_bootstrap(self, max_chars: int = 6000) -> dict[str, Any]:
        """供 AI 启动时一次性读取：Master Rules + 核心身份全量 + 活跃项目摘要 + 高权经验目录（绝不含归档）。"""
        rules = self.get_master_rules()
        identity_docs = self.list_memories(layer="identity", include_archive=False)
        project_docs = self.list_memories(layer="projects", include_archive=False)
        exp_docs = self.list_memories(layer="experience", include_archive=False)
        pending = self.list_proposals()

        lines: list[str] = [
            "# 本地共享记忆启动上下文（Active Only · 已自动隔离 99_archive 冷存）",
            "",
            "## 1. 最高规则摘要（完整规则见 MASTER_RULES.md）",
            "- 严禁默认加载 99_archive/ 归档数据；需要历史溯源时再按需检索。",
            "- 核心身份与新经验变更请调用 memory_propose 提交待审；当前项目进度可使用 direct_if_allowed=true 直写活跃层（更新已有项目必须传 target_id + action='update'，严禁重复建卡）。",
            "- 用户说「存档」时直接更新记忆库项目卡并调用 memory_log_session，严禁往业务项目目录写入 HANDOFF.md；说「读档」时优先从记忆库读取最新进度。",
            "- 严禁写入任何 API Key、密码、Token、私钥等敏感凭据。",
            "",
            "## 2. 核心偏好与身份（01_identity）",
        ]
        for d in identity_docs:
            lines.append(f"### [{d['id']}] {d['title']}")
            lines.append(d["content"])
            lines.append("")

        lines.append("## 3. 活跃项目与任务上下文（02_projects）")
        if not project_docs:
            lines.append("- （暂无活跃项目）")
        for d in project_docs[:10]:
            flag = " [待复核]" if d["review_status"] == "unverified" else ""
            lines.append(f"### [{d['id']}] {d['title']}{flag} (更新于 {d['updated_at']})")
            lines.append(d["content"][:500] + ("…" if len(d["content"]) > 500 else ""))
            lines.append("")

        lines.append("## 4. 历史有效经验目录（03_experience · 按需 memory_read）")
        if not exp_docs:
            lines.append("- （暂无历史经验）")
        for d in exp_docs[:15]:
            tag_str = f" #{' #'.join(d['tags'])}" if d["tags"] else ""
            lines.append(f"- `{d['id']}` {d['title']}{tag_str}（重要度 {d['importance']}/5）")

        summary_markdown = "\n".join(lines)
        if max_chars > 0 and len(summary_markdown) > max_chars:
            summary_markdown = summary_markdown[: max_chars - 32] + "\n\n…（已按上下文预算截断，请按需调用 memory_search / memory_read）"

        return {
            "master_rules_path": str(self.paths.master_rules),
            "master_rules_excerpt": rules[:1200],
            "counts": {
                "identity": len(identity_docs),
                "projects": len(project_docs),
                "experience": len(exp_docs),
                "pending_proposals": len(pending),
                "unverified_projects": sum(1 for d in project_docs if d["review_status"] == "unverified"),
            },
            "bootstrap_markdown": summary_markdown,
        }

    def _ensure_content_safe(self, *texts: str) -> None:
        block = bool(self.config.get("security", {}).get("block_secrets", True))
        self.guard.ensure_safe(*texts, enabled=block)

    def _save_revision_baseline(
        self,
        *,
        doc_id: str,
        existed_before: bool,
        previous_markdown: str | None,
        previous_layer: str,
        source_agent: str,
        reason: str,
    ) -> None:
        """
        记录直写前的上一版快照以支持真正的一键撤回。
        若该文档已经处于未复核状态且已有基线快照，则保留最早的已确认基线，
        确保连续多次 AI 直写后点击“撤回”仍能干净还原回上次人工确认版本。
        """
        rev_path = self._revision_path(doc_id)
        if rev_path.exists():
            existing = json.loads(rev_path.read_text(encoding="utf-8"))
            existing["last_overwritten_at"] = now_iso()
            existing["last_source_agent"] = source_agent
            existing["last_reason"] = reason
            atomic_write_text(rev_path, json.dumps(existing, ensure_ascii=False, indent=2) + "\n")
            return

        payload = {
            "doc_id": doc_id,
            "existed_before": existed_before,
            "previous_layer": previous_layer,
            "previous_markdown": previous_markdown,
            "created_at": now_iso(),
            "source_agent": source_agent,
            "reason": reason,
        }
        atomic_write_text(rev_path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")

    def direct_save_memory(
        self,
        *,
        layer: str,
        title: str,
        content: str,
        tags: Any = None,
        importance: int = 3,
        pinned: bool | None = None,
        doc_id: str | None = None,
        source_agent: str = "user",
        review_status: str = "verified",
    ) -> dict[str, Any]:
        """用户本人在 Web 控制台直接新建或保存记忆。"""
        if layer not in VALID_LAYERS:
            raise ValueError(f"无效层级: {layer}")
        self._ensure_content_safe(title, content, " ".join(normalize_tags(tags)))

        with workspace_lock(self.paths.lock_file):
            ts = now_iso()
            existing_pair = self._find_doc_file(doc_id) if doc_id else None
            if existing_pair:
                old_doc, old_path = existing_pair
                new_id = old_doc.id
                created_at = old_doc.created_at
                access_count = old_doc.access_count
                archived = old_doc.archived
                archived_at = old_doc.archived_at
                final_pinned = old_doc.pinned if pinned is None else bool(pinned)
                if layer != old_doc.layer:
                    # 允许用户在控制台调整分类，原子迁移路径
                    new_path = self._doc_path(layer, new_id, archived=archived)
                    if old_path.exists() and old_path != new_path:
                        old_path.unlink()
                else:
                    new_path = old_path
            else:
                new_id = sanitize_id(doc_id) if doc_id else generate_doc_id(layer, title)
                created_at = ts
                access_count = 1
                archived = False
                archived_at = None
                final_pinned = (layer == "identity") if pinned is None else bool(pinned)
                new_path = self._doc_path(layer, new_id, archived=False)

            doc = MemoryDoc(
                id=new_id,
                title=title,
                layer=layer,
                content=content,
                tags=normalize_tags(tags),
                importance=importance,
                pinned=final_pinned,
                review_status=review_status,
                source_agent=source_agent,
                created_at=created_at,
                updated_at=ts,
                last_accessed_at=ts,
                access_count=access_count,
                archived=archived,
                archived_at=archived_at,
                file_path=str(new_path),
            )
            atomic_write_text(new_path, doc.to_markdown())
            if review_status == "verified":
                rev_path = self._revision_path(doc.id)
                if rev_path.exists():
                    rev_path.unlink()
            self.index.upsert(doc)
            return self._enrich_doc_dict(doc)

    def propose_change(
        self,
        *,
        action: str,
        layer: str,
        title: str,
        content: str,
        reason: str = "",
        tags: Any = None,
        importance: int = 3,
        pinned: bool = False,
        target_id: str | None = None,
        related_ids: list[str] | None = None,
        source_agent: str = "ai",
        direct_if_allowed: bool = False,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        多 Agent 统一写入入口（严格执行分级写入防污染策略）：
        - 仅当 layer == 'projects' 且 action in ('create', 'update') 且 direct_if_allowed=True 时，
          允许直写活跃层并标记 review_status='unverified'，同时在修改前保存上一版基线快照以支持真正的一键撤回。
        - 其余一切变更（身份偏好、历史经验、删除/归档/合并提案）全部进入 queue/pending/ 待人工审核。
        """
        if action not in VALID_ACTIONS:
            raise ValueError(f"不支持的动作: {action}")
        if layer not in VALID_LAYERS:
            raise ValueError(f"无效层级: {layer}")

        norm_tags = normalize_tags(tags)
        self._ensure_content_safe(title, content, reason, " ".join(norm_tags))

        with workspace_lock(self.paths.lock_file):
            # 分级直写通道：仅允许项目进度更新/新建，且绝不允许覆写归档或非项目文档
            if direct_if_allowed and layer == "projects" and action in ("create", "update"):
                ts = now_iso()
                existing_pair = self._find_doc_file(target_id) if target_id else None
                if existing_pair:
                    old_doc, old_path = existing_pair
                    if old_doc.layer != "projects" or old_doc.archived:
                        raise ValueError("分级写入保护：直写通道仅允许更新活跃的 projects 文档")
                    previous_md = old_path.read_text(encoding="utf-8")
                    self._save_revision_baseline(
                        doc_id=old_doc.id,
                        existed_before=True,
                        previous_markdown=previous_md,
                        previous_layer=old_doc.layer,
                        source_agent=source_agent,
                        reason=reason or "AI 直写更新项目进度",
                    )
                    new_doc = MemoryDoc(
                        id=old_doc.id,
                        title=title or old_doc.title,
                        layer="projects",
                        content=content,
                        tags=norm_tags or old_doc.tags,
                        importance=importance or old_doc.importance,
                        pinned=old_doc.pinned,
                        review_status="unverified",
                        source_agent=source_agent,
                        created_at=old_doc.created_at,
                        updated_at=ts,
                        last_accessed_at=ts,
                        access_count=old_doc.access_count,
                        file_path=str(old_path),
                    )
                    atomic_write_text(old_path, new_doc.to_markdown())
                    self.index.upsert(new_doc)
                    return {
                        "mode": "direct_unverified",
                        "message": "已直接更新项目上下文并保存上一版撤回快照（带“待复核”标记，可在控制台确认或一键撤回）。",
                        "memory": self._enrich_doc_dict(new_doc),
                    }
                else:
                    doc_id = sanitize_id(target_id) if target_id else generate_doc_id("projects", title)
                    target_path = self._doc_path("projects", doc_id, archived=False)
                    self._save_revision_baseline(
                        doc_id=doc_id,
                        existed_before=False,
                        previous_markdown=None,
                        previous_layer="projects",
                        source_agent=source_agent,
                        reason=reason or "AI 直写新建项目上下文",
                    )
                    new_doc = MemoryDoc(
                        id=doc_id,
                        title=title,
                        layer="projects",
                        content=content,
                        tags=norm_tags,
                        importance=importance,
                        pinned=bool(pinned),
                        review_status="unverified",
                        source_agent=source_agent,
                        created_at=ts,
                        updated_at=ts,
                        last_accessed_at=ts,
                        access_count=1,
                        file_path=str(target_path),
                    )
                    atomic_write_text(target_path, new_doc.to_markdown())
                    self.index.upsert(new_doc)
                    return {
                        "mode": "direct_unverified",
                        "message": "已新建活跃项目上下文（带“待复核”标记，可在控制台确认或一键撤回）。",
                        "memory": self._enrich_doc_dict(new_doc),
                    }

            # 其余情况一律进入待审核队列
            pid = f"prop_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')[:20]}"
            proposal = PendingProposal(
                proposal_id=pid,
                action=action,
                layer=layer,
                target_id=target_id,
                related_ids=related_ids or [],
                title=title,
                tags=norm_tags,
                importance=importance,
                pinned=pinned,
                content=content,
                reason=reason or f"来自 {source_agent} 的记忆变更建议",
                source_agent=source_agent,
                metadata=metadata or {},
            )
            prop_path = self.paths.pending_dir / f"{proposal.proposal_id}.json"
            atomic_write_text(prop_path, json.dumps(proposal.to_dict(), ensure_ascii=False, indent=2) + "\n")
            return {
                "mode": "pending",
                "message": "已提交至待审核队列，等待你在 Web 控制台审核确认。",
                "proposal": proposal.to_dict(),
            }

    def verify_memory(self, doc_id: str) -> dict[str, Any]:
        """人工确认通过某条待复核的活跃记忆，清除撤回快照。"""
        with workspace_lock(self.paths.lock_file):
            found = self._find_doc_file(doc_id)
            if not found:
                raise FileNotFoundError(f"未找到记忆文档: {doc_id}")
            doc, path = found
            doc.review_status = "verified"
            doc.updated_at = now_iso()
            atomic_write_text(path, doc.to_markdown())
            rev_path = self._revision_path(doc.id)
            if rev_path.exists():
                rev_path.unlink()
            self.index.upsert(doc)
            return self._enrich_doc_dict(doc)

    def revert_unverified(self, doc_id: str) -> dict[str, Any]:
        """
        真正的一键撤回：
        - 若修改前已存在文档，精确还原为修改前的完整 Markdown 原文；
        - 若是新建的未复核文档，安全移入 queue/rejected/ 并从活跃层与索引移除。
        """
        with workspace_lock(self.paths.lock_file):
            safe_id = sanitize_id(doc_id)
            rev_path = self._revision_path(safe_id)
            found = self._find_doc_file(safe_id)
            if not rev_path.exists():
                raise FileNotFoundError(f"未找到文档 {safe_id} 的撤回快照，无法自动还原上一版。")

            rev_data = json.loads(rev_path.read_text(encoding="utf-8"))
            existed_before = bool(rev_data.get("existed_before"))
            previous_markdown = rev_data.get("previous_markdown")
            prev_layer = rev_data.get("previous_layer") or "projects"

            if existed_before and isinstance(previous_markdown, str):
                target_path = found[1] if found else self._doc_path(prev_layer, safe_id, archived=False)
                atomic_write_text(target_path, previous_markdown)
                restored_doc = MemoryDoc.from_file(target_path, inferred_layer=prev_layer, archived=False)
                self.index.upsert(restored_doc)
                rev_path.unlink()
                return {
                    "reverted": True,
                    "action": "restored_previous_version",
                    "message": f"已精准撤回，{safe_id} 已还原为修改前的上一版内容。",
                    "memory": self._enrich_doc_dict(restored_doc),
                }

            # 若原本是新建文档，则安全移入 rejected 目录
            rejected_dest: str | None = None
            if found:
                _doc, cur_path = found
                ts = datetime.now().strftime("%Y%m%d_%H%M%S")
                dest = self.paths.rejected_dir / f"reverted_{safe_id}_{ts}.md"
                shutil.move(str(cur_path), str(dest))
                rejected_dest = str(dest)
            self.index.delete(safe_id)
            rev_path.unlink()
            return {
                "reverted": True,
                "action": "removed_new_draft",
                "message": f"已撤回未复核的新建项目文档 {safe_id}，原草稿已备份至 rejected 目录。",
                "backup_path": rejected_dest,
            }

    def list_proposals(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        if not self.paths.pending_dir.exists():
            return items
        for p in sorted(self.paths.pending_dir.glob("*.json"), reverse=True):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                data["layer_label"] = LAYER_LABELS.get(data.get("layer", ""), data.get("layer", ""))
                items.append(data)
            except (json.JSONDecodeError, OSError):
                continue
        return items

    def approve_proposal(
        self,
        proposal_id: str,
        *,
        overrides: dict[str, Any] | None = None,
        archive_instead: bool = False,
    ) -> dict[str, Any]:
        """人工审核【通过】（支持审核前微调标题/内容/标签，或直接转为归档）。"""
        safe_pid = sanitize_id(proposal_id)
        overrides = overrides or {}
        with workspace_lock(self.paths.lock_file):
            prop_path = self.paths.pending_dir / f"{safe_pid}.json"
            if not prop_path.exists():
                raise FileNotFoundError(f"待审核提案不存在: {safe_pid}")

            proposal = PendingProposal.from_dict(json.loads(prop_path.read_text(encoding="utf-8")))
            if "title" in overrides and overrides["title"] is not None:
                proposal.title = str(overrides["title"]).strip()
            if "content" in overrides and overrides["content"] is not None:
                proposal.content = str(overrides["content"]).strip()
            if "layer" in overrides and overrides["layer"] in VALID_LAYERS:
                proposal.layer = str(overrides["layer"])
            if "tags" in overrides and overrides["tags"] is not None:
                proposal.tags = normalize_tags(overrides["tags"])
            if "importance" in overrides and overrides["importance"] is not None:
                proposal.importance = max(1, min(5, int(overrides["importance"])))

            if proposal.action not in ("archive", "delete"):
                self._ensure_content_safe(proposal.title, proposal.content, " ".join(proposal.tags))

            result_info: dict[str, Any] = {"proposal_id": safe_pid, "action": proposal.action}

            if archive_instead or proposal.action == "archive":
                if proposal.target_id:
                    archived_doc = self._archive_unlocked(proposal.target_id)
                    result_info["memory"] = archived_doc
                    result_info["message"] = f"已归档记忆 {proposal.target_id} 至深层冷存。"
                else:
                    # 新建提案被直接选为“归档”时，直接存到 99_archive
                    ts = now_iso()
                    new_id = generate_doc_id(proposal.layer, proposal.title)
                    arch_path = self._doc_path(proposal.layer, new_id, archived=True)
                    doc = MemoryDoc(
                        id=new_id,
                        title=proposal.title,
                        layer=proposal.layer,
                        content=proposal.content,
                        tags=proposal.tags,
                        importance=proposal.importance,
                        pinned=False,
                        review_status="verified",
                        source_agent=proposal.source_agent,
                        created_at=ts,
                        updated_at=ts,
                        last_accessed_at=ts,
                        archived=True,
                        archived_at=ts,
                        file_path=str(arch_path),
                    )
                    atomic_write_text(arch_path, doc.to_markdown())
                    self.index.upsert(doc)
                    result_info["memory"] = self._enrich_doc_dict(doc)
                    result_info["message"] = f"已直接归档至 99_archive（{new_id}）。"

            elif proposal.action == "delete":
                # 绝不硬删除，安全归档代替硬删除
                if not proposal.target_id:
                    raise ValueError("删除提案缺少 target_id")
                archived_doc = self._archive_unlocked(proposal.target_id)
                result_info["memory"] = archived_doc
                result_info["message"] = f"安全防呆：已将 {proposal.target_id} 移入 99_archive 冷存（支持随时恢复）。"

            elif proposal.action == "merge":
                # 更新主文档，并将被合并的冗余文档安全归档
                ts = now_iso()
                primary_id = proposal.target_id or (proposal.related_ids[0] if proposal.related_ids else None)
                saved = self._upsert_verified_unlocked(
                    doc_id=primary_id,
                    layer=proposal.layer,
                    title=proposal.title,
                    content=proposal.content,
                    tags=proposal.tags,
                    importance=proposal.importance,
                    pinned=proposal.pinned,
                    source_agent=proposal.source_agent,
                )
                archived_others: list[str] = []
                for rid in proposal.related_ids:
                    if rid and rid != saved["id"] and self._find_doc_file(rid):
                        self._archive_unlocked(rid)
                        archived_others.append(rid)
                result_info["memory"] = saved
                result_info["archived_merged_ids"] = archived_others
                result_info["message"] = f"合并完成：保留 {saved['id']}，其余 {len(archived_others)} 条已归档冷存。"

            else:
                # create / update
                saved = self._upsert_verified_unlocked(
                    doc_id=proposal.target_id,
                    layer=proposal.layer,
                    title=proposal.title,
                    content=proposal.content,
                    tags=proposal.tags,
                    importance=proposal.importance,
                    pinned=proposal.pinned,
                    source_agent=proposal.source_agent,
                )
                result_info["memory"] = saved
                result_info["message"] = f"审核通过，已写入记忆 {saved['id']}。"

            prop_path.unlink()
            return result_info

    def _upsert_verified_unlocked(
        self,
        *,
        doc_id: str | None,
        layer: str,
        title: str,
        content: str,
        tags: list[str],
        importance: int,
        pinned: bool,
        source_agent: str,
    ) -> dict[str, Any]:
        ts = now_iso()
        found = self._find_doc_file(doc_id) if doc_id else None
        if found:
            old_doc, old_path = found
            final_id = old_doc.id
            created_at = old_doc.created_at
            access_count = old_doc.access_count
            new_path = self._doc_path(layer, final_id, archived=False)
            if old_path != new_path and old_path.exists():
                old_path.unlink()
        else:
            final_id = sanitize_id(doc_id) if doc_id else generate_doc_id(layer, title)
            created_at = ts
            access_count = 1
            new_path = self._doc_path(layer, final_id, archived=False)

        doc = MemoryDoc(
            id=final_id,
            title=title,
            layer=layer,
            content=content,
            tags=tags,
            importance=importance,
            pinned=pinned or (layer == "identity"),
            review_status="verified",
            source_agent=source_agent,
            created_at=created_at,
            updated_at=ts,
            last_accessed_at=ts,
            access_count=access_count,
            archived=False,
            archived_at=None,
            file_path=str(new_path),
        )
        atomic_write_text(new_path, doc.to_markdown())
        rev_path = self._revision_path(doc.id)
        if rev_path.exists():
            rev_path.unlink()
        self.index.upsert(doc)
        return self._enrich_doc_dict(doc)

    def reject_proposal(self, proposal_id: str, note: str = "") -> dict[str, Any]:
        safe_pid = sanitize_id(proposal_id)
        with workspace_lock(self.paths.lock_file):
            prop_path = self.paths.pending_dir / f"{safe_pid}.json"
            if not prop_path.exists():
                raise FileNotFoundError(f"待审核提案不存在: {safe_pid}")
            data = json.loads(prop_path.read_text(encoding="utf-8"))
            data["status"] = "rejected"
            data["rejected_at"] = now_iso()
            data["reject_note"] = note
            dest = self.paths.rejected_dir / f"{safe_pid}.json"
            atomic_write_text(dest, json.dumps(data, ensure_ascii=False, indent=2) + "\n")
            prop_path.unlink()
            return {"proposal_id": safe_pid, "status": "rejected", "message": "已拒绝该提案并归入审计记录。"}

    def archive_memory(self, doc_id: str) -> dict[str, Any]:
        with workspace_lock(self.paths.lock_file):
            return self._archive_unlocked(doc_id)

    def _archive_unlocked(self, doc_id: str) -> dict[str, Any]:
        found = self._find_doc_file(doc_id)
        if not found:
            raise FileNotFoundError(f"未找到记忆文档: {doc_id}")
        doc, old_path = found
        if doc.archived:
            return self._enrich_doc_dict(doc)
        ts = now_iso()
        doc.archived = True
        doc.archived_at = ts
        doc.updated_at = ts
        doc.pinned = False
        new_path = self._doc_path(doc.layer, doc.id, archived=True)
        doc.file_path = str(new_path)
        atomic_write_text(new_path, doc.to_markdown())
        if old_path.exists() and old_path != new_path:
            old_path.unlink()
        rev_path = self._revision_path(doc.id)
        if rev_path.exists():
            rev_path.unlink()
        self.index.upsert(doc)
        return self._enrich_doc_dict(doc)

    def restore_memory(self, doc_id: str) -> dict[str, Any]:
        """将已归档的记忆一键还原回原活跃层。"""
        with workspace_lock(self.paths.lock_file):
            found = self._find_doc_file(doc_id)
            if not found:
                raise FileNotFoundError(f"未找到记忆文档: {doc_id}")
            doc, old_path = found
            if not doc.archived:
                return self._enrich_doc_dict(doc)
            ts = now_iso()
            doc.archived = False
            doc.archived_at = None
            doc.updated_at = ts
            doc.last_accessed_at = ts
            doc.pinned = doc.layer == "identity"
            new_path = self._doc_path(doc.layer, doc.id, archived=False)
            doc.file_path = str(new_path)
            atomic_write_text(new_path, doc.to_markdown())
            if old_path.exists() and old_path != new_path:
                old_path.unlink()
            self.index.upsert(doc)
            return self._enrich_doc_dict(doc)

    def log_session(
        self,
        *,
        summary: str,
        source_agent: str = "ai",
        topic: str = "",
        highlights: list[str] | None = None,
    ) -> dict[str, Any]:
        """写入会话精炼摘要到 queue/sessions/，等待梦境整理引擎提炼。"""
        hl_list = [str(x).strip() for x in (highlights or []) if str(x).strip()]
        self._ensure_content_safe(topic, summary, "\n".join(hl_list))
        with workspace_lock(self.paths.lock_file):
            sid = f"sess_{datetime.now().strftime('%Y%m%d_%H%M%S_%f')[:20]}"
            payload = {
                "session_id": sid,
                "topic": (topic or "会话摘要").strip(),
                "source_agent": source_agent,
                "summary": (summary or "").strip(),
                "highlights": hl_list,
                "created_at": now_iso(),
            }
            path = self.paths.sessions_dir / f"{sid}.json"
            atomic_write_text(path, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
            return {
                "session_id": sid,
                "message": "已记录会话摘要，将在下次梦境整理时自动提取高价值记忆并进入待审核队列。",
                "session": payload,
            }

    def get_stats(self) -> dict[str, Any]:
        docs = self._scan_all_docs()
        pending = self.list_proposals()
        sessions = list(self.paths.sessions_dir.glob("*.json"))
        return {
            "identity": sum(1 for d in docs if not d.archived and d.layer == "identity"),
            "projects": sum(1 for d in docs if not d.archived and d.layer == "projects"),
            "experience": sum(1 for d in docs if not d.archived and d.layer == "experience"),
            "archive": sum(1 for d in docs if d.archived),
            "unverified": sum(1 for d in docs if not d.archived and d.review_status == "unverified"),
            "pending_proposals": len(pending),
            "unprocessed_sessions": len(sessions),
            "total_active": sum(1 for d in docs if not d.archived),
        }
