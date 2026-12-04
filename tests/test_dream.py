"""梦境整理引擎测试：会话提炼、去重合并、温和冷热归档、Git 快照与无 Git 优雅降级。"""

from __future__ import annotations

import shutil
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from app.dream import DreamEngine, _make_short_title
from app.models import MemoryDoc
from app.store import MemoryStore


class TestDreamEngine(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = Path(tempfile.mkdtemp(prefix="梦境测试_"))
        self.store = MemoryStore(self.tmpdir)
        self.store.ensure_initialized(seed_defaults=False)
        self.engine = DreamEngine(self.store)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_session_dedup_cold_archive_and_identity_protection(self) -> None:
        # 1. 写入会话日志（含有效要点和寒暄噪声）
        self.store.log_session(
            topic="架构复盘",
            summary="好的",
            highlights=[
                "收到",
                "项目进度：已经完成本地记忆库的 MCP 双模协议与中文全文索引开发。",
                "踩坑结论：Windows 下必须在 MCP 配置显式加入 PYTHONUTF8=1 防止中文路径乱码。",
            ],
            source_agent="claude",
        )

        # 2. 写入两条高度相似的历史经验触发合并建议
        self.store.direct_save_memory(
            layer="experience",
            title="Windows 中文路径编码处理",
            content="在 Windows 上运行 Python 脚本处理中文路径时，建议开启 PYTHONUTF8=1 与 PYTHONIOENCODING=utf-8，确保读写一致。",
            tags=["Windows", "UTF8"],
        )
        self.store.direct_save_memory(
            layer="experience",
            title="Windows 中文路径编码处理方案",
            content="在 Windows 上运行 Python 脚本处理中文路径时，建议开启 PYTHONUTF8=1 与 PYTHONIOENCODING=utf-8，确保读写一致不乱码。",
            tags=["编码"],
        )

        # 3. 写入一条 45 天前的冷项目文档 + 一条 120 天前的核心身份文档（应永不归档）
        old_proj_ts = (datetime.now().astimezone() - timedelta(days=45)).isoformat(timespec="seconds")
        old_proj = MemoryDoc(
            id="proj_old_cold",
            title="已停滞的旧实验项目",
            layer="projects",
            content="45天前的一个临时实验，目前已无后续更新。",
            created_at=old_proj_ts,
            updated_at=old_proj_ts,
            last_accessed_at=old_proj_ts,
            access_count=1,
            pinned=False,
        )
        p_path = self.store.paths.projects_dir / f"{old_proj.id}.md"
        p_path.write_text(old_proj.to_markdown(), encoding="utf-8")

        old_id_ts = (datetime.now().astimezone() - timedelta(days=120)).isoformat(timespec="seconds")
        old_identity = MemoryDoc(
            id="id_forever_keep",
            title="核心身份永不归档",
            layer="identity",
            content="核心身份文档即使 120 天未改动也绝不可触发自动归档建议。",
            created_at=old_id_ts,
            updated_at=old_id_ts,
            last_accessed_at=old_id_ts,
            access_count=1,
            pinned=True,
        )
        id_path = self.store.paths.identity_dir / f"{old_identity.id}.md"
        id_path.write_text(old_identity.to_markdown(), encoding="utf-8")
        self.store.rebuild_index()

        # 执行梦境整理
        report = self.engine.run(trigger="test")
        st = report["stats"]
        self.assertEqual(st["sessions_processed"], 1)
        self.assertEqual(st["session_proposals_created"], 2)  # 噪声“收到”应被过滤
        self.assertEqual(st["merge_proposals_created"], 1)
        self.assertEqual(st["archive_proposals_created"], 1)

        proposals = self.store.list_proposals()
        archive_targets = [p["target_id"] for p in proposals if p["action"] == "archive"]
        self.assertIn("proj_old_cold", archive_targets)
        self.assertNotIn("id_forever_keep", archive_targets)

        # 验证批准合并提案后，次要文档被安全移入 99_archive 而非硬删除
        merge_prop = next(p for p in proposals if p["action"] == "merge")
        approve_res = self.store.approve_proposal(merge_prop["proposal_id"])
        self.assertEqual(len(approve_res["archived_merged_ids"]), 1)
        archived_doc = self.store.get_memory(approve_res["archived_merged_ids"][0], touch_access=False)
        self.assertTrue(archived_doc["archived"])

    def test_graceful_degradation_without_git(self) -> None:
        with patch("shutil.which", return_value=None):
            report = self.engine.run(trigger="no_git_test")
            self.assertFalse(report["snapshot"]["available"])
            self.assertFalse(report["snapshot"]["created"])
            self.assertIn("未检测到 git", report["snapshot"]["message"])
            snap_list = self.store.git.list_snapshots()
            self.assertFalse(snap_list["available"])
            self.assertIn("未检测到 git", snap_list["notice"])

    def test_short_title_preserves_windows_drive_paths(self) -> None:
        title = _make_short_title(r"已创建 C:\Users\demo\.codex\AGENTS.md，写入协作规则。", "默认标题")
        self.assertNotEqual(title, "已创建 C")
        self.assertIn("AGENTS.md", title)
        normal = _make_short_title("排查结论: 配置文件需要启用 UTF-8 编码", "默认标题")
        self.assertEqual(normal, "排查结论")


if __name__ == "__main__":
    unittest.main()
