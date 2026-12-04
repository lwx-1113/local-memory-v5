"""梦境整理引擎（Dream Engine）：离线会话提炼、去重合并建议、温和冷热归档与可选本地 Ollama 增强。"""

from __future__ import annotations

import difflib
import json
import re
import shutil
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import validate_ollama_url
from .lock import atomic_write_text, workspace_lock
from .models import MemoryDoc, now_iso, parse_iso
from .security import SecretBlockedError
from .store import MemoryStore


_NOISE_PATTERNS = re.compile(
    r"^(?:好的|收到|明白|谢谢|感谢|ok|okay|thanks|thank you|嗯+|行|可以|没问题)[!！。.,，\s]*$",
    re.IGNORECASE,
)

_IDENTITY_HINTS = ("偏好", "习惯", "风格", "一律", "原则", "不要", "始终", "我是", "我的身份", "长期")
_PROJECT_HINTS = ("项目", "任务", "进度", "下一步", "待办", "里程碑", "上线", "开发", "需求", "当前状态", "版本")


def _bigrams(text: str) -> set[str]:
    clean = re.sub(r"\s+", "", (text or "").lower())
    if len(clean) < 2:
        return {clean} if clean else set()
    return {clean[i : i + 2] for i in range(len(clean) - 1)}


def compute_similarity(doc_a: MemoryDoc, doc_b: MemoryDoc) -> float:
    """离线综合相似度：中文 bigram Jaccard (60%) + 标题与正文 SequenceMatcher (40%)。"""
    text_a = f"{doc_a.title}\n{doc_a.content}"
    text_b = f"{doc_b.title}\n{doc_b.content}"
    bg_a = _bigrams(text_a)
    bg_b = _bigrams(text_b)
    if not bg_a or not bg_b:
        return 0.0
    jaccard = len(bg_a & bg_b) / max(1, len(bg_a | bg_b))
    seq_ratio = difflib.SequenceMatcher(None, text_a[:1200].lower(), text_b[:1200].lower()).ratio()
    return round(0.6 * jaccard + 0.4 * seq_ratio, 4)


def infer_layer(text: str) -> str:
    if any(k in text for k in _IDENTITY_HINTS):
        return "identity"
    if any(k in text for k in _PROJECT_HINTS):
        return "projects"
    return "experience"


def _make_short_title(text: str, fallback: str) -> str:
    clean = re.sub(r"^[\-\*\d\.、\s]+", "", text.strip())
    for sep in ("：", "。", "！", "!", "\n", "，"):
        if sep in clean:
            head = clean.split(sep, 1)[0].strip()
            if 4 <= len(head) <= 36:
                return head
    # 仅在英文冒号后不是反斜杠/斜杠时（排除 C:\、E:\、http://）才按英文冒号截标题
    m = re.search(r":(?![\\/])", clean)
    if m:
        head = clean[: m.start()].strip()
        if 4 <= len(head) <= 36:
            return head
    return clean[:32].strip() or fallback


class DreamEngine:
    """负责后台与手动“做梦”整理：提炼会话、检测重复碎片、温和冷热归档并产出中文报告。"""

    def __init__(self, store: MemoryStore) -> None:
        self.store = store

    def _try_ollama_extract(self, session: dict[str, Any]) -> list[dict[str, Any]] | None:
        """可选本地 Ollama 增强（默认关闭，严格限制仅本机 127.0.0.1/localhost）。"""
        ollama_cfg = self.store.config.get("ollama", {})
        if not ollama_cfg.get("enabled", False):
            return None
        try:
            base_url = validate_ollama_url(ollama_cfg.get("base_url", "http://127.0.0.1:11434"))
            model = str(ollama_cfg.get("model") or "qwen2.5:7b")
            timeout = max(5, int(ollama_cfg.get("timeout_seconds", 30)))
            prompt = (
                "请从以下会话摘要中提取最多5条高价值、可长期复用的记忆条目，过滤闲聊和临时噪声。"
                "严格输出 JSON 数组，每项包含字段: layer(identity|projects|experience), title, tags(数组), content。\n\n"
                f"主题: {session.get('topic', '')}\n"
                f"摘要: {session.get('summary', '')}\n"
                f"要点: {json.dumps(session.get('highlights', []), ensure_ascii=False)}\n"
            )
            body = json.dumps(
                {"model": model, "prompt": prompt, "stream": False, "format": "json"},
                ensure_ascii=False,
            ).encode("utf-8")
            req = urllib.request.Request(
                f"{base_url}/api/generate",
                data=body,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = json.loads(resp.read().decode("utf-8"))
            parsed = json.loads(raw.get("response", "[]"))
            if isinstance(parsed, dict) and isinstance(parsed.get("items"), list):
                parsed = parsed["items"]
            if not isinstance(parsed, list):
                return None
            valid: list[dict[str, Any]] = []
            for item in parsed[:5]:
                if not isinstance(item, dict):
                    continue
                layer = item.get("layer") if item.get("layer") in ("identity", "projects", "experience") else "experience"
                content = str(item.get("content") or "").strip()
                title = str(item.get("title") or "").strip() or _make_short_title(content, session.get("topic", "会话提炼"))
                if len(content) >= 8:
                    valid.append(
                        {
                            "layer": layer,
                            "title": title,
                            "tags": item.get("tags") or ["梦境提炼", "Ollama"],
                            "content": content,
                        }
                    )
            return valid
        except (ValueError, OSError, urllib.error.URLError, json.JSONDecodeError, TimeoutError):
            return None

    def _rule_extract_session(self, session: dict[str, Any]) -> list[dict[str, Any]]:
        """100% 纯离线本地规则提炼会话高价值要点，自动过滤短噪声。"""
        candidates: list[str] = []
        highlights = session.get("highlights") or []
        if isinstance(highlights, list):
            for h in highlights:
                line = str(h).strip()
                if line:
                    candidates.append(line)

        summary = str(session.get("summary") or "").strip()
        if summary:
            # 按行或列表项切分
            lines = [ln.strip() for ln in summary.splitlines() if ln.strip()]
            if len(lines) > 1:
                candidates.extend(lines)
            elif not candidates:
                candidates.append(summary)

        topic = str(session.get("topic") or "会话提炼").strip()
        extracted: list[dict[str, Any]] = []
        seen_norm: set[str] = set()
        for raw in candidates:
            cleaned = re.sub(r"^[\-\*•\d\.、\s]+", "", raw).strip()
            if len(cleaned) < 10 or _NOISE_PATTERNS.match(cleaned):
                continue
            norm_key = re.sub(r"\s+", "", cleaned.lower())
            if norm_key in seen_norm:
                continue
            seen_norm.add(norm_key)
            layer = infer_layer(f"{topic} {cleaned}")
            title = _make_short_title(cleaned, topic)
            extracted.append(
                {
                    "layer": layer,
                    "title": title,
                    "tags": ["会话提炼", session.get("source_agent") or "ai"],
                    "content": cleaned,
                }
            )
            if len(extracted) >= 8:
                break
        return extracted

    def run(self, trigger: str = "manual", *, now: datetime | None = None) -> dict[str, Any]:
        """执行一次完整的离线梦境整理，返回结构化统计与中文摘要报告。"""
        self.store.reload_config()
        current_time = now or datetime.now().astimezone()
        if current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=timezone.utc)

        cfg = self.store.config
        proj_cold_days = int(cfg.get("cold_thresholds_days", {}).get("projects", 30))
        exp_cold_days = int(cfg.get("cold_thresholds_days", {}).get("experience", 90))
        exp_max_hits = int(cfg.get("cold_experience_max_access_count", 3))
        sim_threshold = float(cfg.get("duplicate_similarity_threshold", 0.78))

        # 1. 整理前先做本地 Git 快照（优雅降级，无 git 绝不阻塞）
        if cfg.get("git_auto_snapshot", True):
            snap = self.store.git.create_snapshot(f"pre-dream ({trigger})")
        else:
            snap = None

        snapshot_info = {
            "available": snap.available if snap else self.store.git.is_available(),
            "created": snap.created if snap else False,
            "commit_hash": snap.commit_hash if snap else None,
            "message": snap.message if snap else "配置已关闭自动 Git 快照",
        }

        stats = {
            "sessions_processed": 0,
            "session_proposals_created": 0,
            "session_secrets_blocked": 0,
            "merge_proposals_created": 0,
            "archive_proposals_created": 0,
            "ollama_used": False,
        }
        details: list[str] = []

        existing_pending = self.store.list_proposals()
        existing_archive_targets = {
            p.get("target_id") for p in existing_pending if p.get("action") == "archive" and p.get("target_id")
        }
        existing_merge_pairs = {
            tuple(sorted(p.get("related_ids") or []))
            for p in existing_pending
            if p.get("action") == "merge" and p.get("related_ids")
        }
        existing_titles = {
            (p.get("layer"), (p.get("title") or "").strip().lower())
            for p in existing_pending
            if p.get("action") == "create"
        }

        # 2. 处理 queue/sessions/*.json
        session_files = sorted(self.store.paths.sessions_dir.glob("*.json"))
        for sf in session_files:
            try:
                session_data = json.loads(sf.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue

            ollama_items = self._try_ollama_extract(session_data)
            if ollama_items is not None:
                stats["ollama_used"] = True
                items = ollama_items
                extract_mode = "本地 Ollama 提炼"
            else:
                items = self._rule_extract_session(session_data)
                extract_mode = "离线规则提炼"

            for item in items:
                key = (item["layer"], item["title"].strip().lower())
                if key in existing_titles:
                    continue
                try:
                    self.store.propose_change(
                        action="create",
                        layer=item["layer"],
                        title=item["title"],
                        content=item["content"],
                        tags=item.get("tags"),
                        importance=3,
                        reason=f"梦境整理（{extract_mode}）自会话 {session_data.get('session_id', sf.stem)}",
                        source_agent=str(session_data.get("source_agent") or "dream_engine"),
                        direct_if_allowed=False,
                        metadata={"session_id": session_data.get("session_id", sf.stem)},
                    )
                    existing_titles.add(key)
                    stats["session_proposals_created"] += 1
                except SecretBlockedError:
                    stats["session_secrets_blocked"] += 1
                    details.append(f"会话 {sf.stem} 中有片段命中敏感信息拦截，已跳过入队。")

            # 移入 processed 防止重复处理
            with workspace_lock(self.store.paths.lock_file):
                dest = self.store.paths.sessions_processed_dir / sf.name
                shutil.move(str(sf), str(dest))
            stats["sessions_processed"] += 1

        # 3. 活跃记忆去重检测（projects / experience）
        all_active_docs = [d for d in self.store._scan_all_docs() if not d.archived]
        for layer_name in ("projects", "experience"):
            layer_docs = [d for d in all_active_docs if d.layer == layer_name]
            n = len(layer_docs)
            for i in range(n):
                for j in range(i + 1, n):
                    a, b = layer_docs[i], layer_docs[j]
                    pair_key = tuple(sorted([a.id, b.id]))
                    if pair_key in existing_merge_pairs:
                        continue
                    sim = compute_similarity(a, b)
                    if sim >= sim_threshold:
                        # 保留较新或更重要的一条为主文档
                        primary, secondary = (a, b) if (a.importance, a.updated_at) >= (b.importance, b.updated_at) else (b, a)
                        merged_tags = sorted(set(primary.tags + secondary.tags))
                        merged_content = (
                            f"{primary.content}\n\n"
                            f"---\n"
                            f"<!-- 以下补充合并自 {secondary.id}（{secondary.title}） -->\n"
                            f"{secondary.content}"
                        )
                        try:
                            self.store.propose_change(
                                action="merge",
                                layer=layer_name,
                                target_id=primary.id,
                                related_ids=[primary.id, secondary.id],
                                title=primary.title,
                                content=merged_content,
                                tags=merged_tags,
                                importance=max(primary.importance, secondary.importance),
                                reason=f"梦境整理检测到重复碎片：与「{secondary.title}」综合相似度达 {int(sim * 100)}%，建议合并并归档冗余条目。",
                                source_agent="dream_engine",
                                direct_if_allowed=False,
                                metadata={"similarity": sim},
                            )
                            existing_merge_pairs.add(pair_key)
                            stats["merge_proposals_created"] += 1
                            details.append(f"发现疑似重复记忆：「{primary.title}」与「{secondary.title}」（相似度 {int(sim * 100)}%）。")
                        except SecretBlockedError:
                            continue

        # 4. 温和冷热扫描（核心身份与 pinned 永不自动归档，只生成归档建议进待审队列）
        for doc in all_active_docs:
            if doc.layer == "identity" or doc.pinned:
                continue
            if doc.id in existing_archive_targets:
                continue

            last_active = max(parse_iso(doc.updated_at), parse_iso(doc.last_accessed_at))
            idle_days = int((current_time - last_active).total_seconds() // 86400)

            should_suggest = False
            reason = ""
            if doc.layer == "projects" and idle_days >= proj_cold_days:
                should_suggest = True
                reason = f"该项目已连续 {idle_days} 天未更新或未被检索命中（阈值 {proj_cold_days} 天），建议移入 99_archive 深层冷存（可随时一键还原）。"
            elif doc.layer == "experience" and idle_days >= exp_cold_days and doc.access_count < exp_max_hits:
                should_suggest = True
                reason = (
                    f"该历史经验已连续 {idle_days} 天未触发且累计访问仅 {doc.access_count} 次"
                    f"（阈值 {exp_cold_days} 天 / 访问<{exp_max_hits} 次），建议移入 99_archive 深层冷存。"
                )

            if should_suggest:
                self.store.propose_change(
                    action="archive",
                    layer=doc.layer,
                    target_id=doc.id,
                    title=doc.title,
                    content=doc.content,
                    tags=doc.tags,
                    importance=doc.importance,
                    reason=reason,
                    source_agent="dream_engine",
                    direct_if_allowed=False,
                    metadata={"idle_days": idle_days, "access_count": doc.access_count},
                )
                existing_archive_targets.add(doc.id)
                stats["archive_proposals_created"] += 1
                details.append(f"建议冷存归档：「{doc.title}」（已静默 {idle_days} 天）。")

        # 5. 保存中文梦境报告
        report_id = f"dream_{current_time.strftime('%Y%m%d_%H%M%S')}"
        created_at = current_time.isoformat(timespec="seconds")
        summary_lines = [
            f"# 梦境整理报告（{report_id}）",
            f"- 执行时间：{created_at}",
            f"- 触发方式：{trigger}",
            f"- Git 快照：{snapshot_info['message']}",
            f"- 处理会话：{stats['sessions_processed']} 条（生成新记忆建议 {stats['session_proposals_created']} 条）",
            f"- 去重合并建议：{stats['merge_proposals_created']} 条",
            f"- 温和归档建议：{stats['archive_proposals_created']} 条",
        ]
        if details:
            summary_lines.append("\n## 关键发现")
            for line in details:
                summary_lines.append(f"- {line}")
        else:
            summary_lines.append("\n> 本次巡检记忆库状态健康整洁，未产生新的整理建议。")

        report = {
            "report_id": report_id,
            "created_at": created_at,
            "trigger": trigger,
            "snapshot": snapshot_info,
            "stats": stats,
            "details": details,
            "markdown": "\n".join(summary_lines),
        }
        report_path = self.store.paths.dream_reports_dir / f"{report_id}.json"
        atomic_write_text(report_path, json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        return report

    def list_reports(self, limit: int = 15) -> list[dict[str, Any]]:
        reports: list[dict[str, Any]] = []
        if not self.store.paths.dream_reports_dir.exists():
            return reports
        for p in sorted(self.store.paths.dream_reports_dir.glob("*.json"), reverse=True)[: max(1, int(limit))]:
            try:
                reports.append(json.loads(p.read_text(encoding="utf-8")))
            except (OSError, json.JSONDecodeError):
                continue
        return reports

    def should_run_scheduled(self, *, now: datetime | None = None) -> bool:
        """判断是否已超过配置周期，需要后台自动跑一次梦境整理。"""
        cfg = self.store.config.get("auto_dream", {})
        if not cfg.get("enabled", True):
            return False
        interval_hours = max(1, int(cfg.get("interval_hours", 24)))
        reports = self.list_reports(limit=1)
        if not reports:
            return True
        last_dt = parse_iso(reports[0].get("created_at"))
        current = now or datetime.now().astimezone()
        if current.tzinfo is None:
            current = current.replace(tzinfo=timezone.utc)
        elapsed_hours = (current - last_dt).total_seconds() / 3600.0
        return elapsed_hours >= interval_hours
