"""仓储、中文 FTS5 索引、分级审核、精准一键撤回与并发安全测试。"""

from __future__ import annotations

import shutil
import tempfile
import threading
import unittest
from pathlib import Path

from app.store import MemoryStore


class TestStoreAndIndex(unittest.TestCase):
    def setUp(self) -> None:
        # 刻意使用包含中文的临时目录，验证 Windows 中文路径兼容性
        self.tmpdir = Path(tempfile.mkdtemp(prefix="本地记忆测试_"))
        self.store = MemoryStore(self.tmpdir)
        self.store.ensure_initialized(seed_defaults=True)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_chinese_fts_search_and_archive_isolation(self) -> None:
        doc = self.store.direct_save_memory(
            layer="experience",
            title="离线中文检索二元组分词踩坑记录",
            content="在纯标准库环境下，采用中文二元组分词配合 SQLite FTS5 可以高效检索任意中文短语。",
            tags=["中文检索", "SQLite"],
            importance=4,
        )
        hits = self.store.search("二元组分词")
        self.assertTrue(any(h["id"] == doc["id"] for h in hits))

        # 归档后默认检索不应出现，开启 include_archive 才出现
        self.store.archive_memory(doc["id"])
        hits_active = self.store.search("二元组分词", include_archive=False)
        self.assertFalse(any(h["id"] == doc["id"] for h in hits_active))

        hits_all = self.store.search("二元组分词", include_archive=True)
        self.assertTrue(any(h["id"] == doc["id"] for h in hits_all))

        # 一键还原后重新出现在活跃层
        restored = self.store.restore_memory(doc["id"])
        self.assertFalse(restored["archived"])
        hits_after = self.store.search("二元组分词", include_archive=False)
        self.assertTrue(any(h["id"] == doc["id"] for h in hits_after))

    def test_tiered_write_and_true_one_click_revert(self) -> None:
        # 1. 核心身份与经验变更即使传 direct_if_allowed=True 也强制进待审队列
        res_id = self.store.propose_change(
            action="create",
            layer="identity",
            title="新增写作偏好",
            content="技术文档一律给出可验证命令。",
            source_agent="claude",
            direct_if_allowed=True,
        )
        self.assertEqual(res_id["mode"], "pending")

        res_exp = self.store.propose_change(
            action="create",
            layer="experience",
            title="并发锁经验",
            content="Windows 跨进程需结合 msvcrt 文件锁与原子写。",
            source_agent="gemini",
            direct_if_allowed=True,
        )
        self.assertEqual(res_exp["mode"], "pending")

        # 2. 更新已有项目进度：直写活跃层 + 带待复核标记 + 精准一键撤回上一版
        orig = self.store.direct_save_memory(
            layer="projects",
            title="AI 记忆库一期",
            content="原始状态：已完成需求设计，等待开发。",
            tags=["一期"],
            importance=4,
        )
        updated = self.store.propose_change(
            action="update",
            layer="projects",
            target_id=orig["id"],
            title="AI 记忆库一期（AI改写）",
            content="AI 第一次直写：已完成后端编码。",
            source_agent="gemini",
            direct_if_allowed=True,
        )
        self.assertEqual(updated["mode"], "direct_unverified")
        self.assertEqual(updated["memory"]["review_status"], "unverified")
        self.assertTrue(updated["memory"]["has_revert_snapshot"])

        # 连续第二次 AI 直写，撤回时仍应精准还原到最早人工确认的那一版
        self.store.propose_change(
            action="update",
            layer="projects",
            target_id=orig["id"],
            title="AI 记忆库一期（第二次直写）",
            content="AI 第二次直写：准备上线。",
            source_agent="claude",
            direct_if_allowed=True,
        )

        reverted = self.store.revert_unverified(orig["id"])
        self.assertTrue(reverted["reverted"])
        self.assertEqual(reverted["action"], "restored_previous_version")
        self.assertEqual(reverted["memory"]["title"], "AI 记忆库一期")
        self.assertIn("原始状态：已完成需求设计", reverted["memory"]["content"])
        self.assertEqual(reverted["memory"]["review_status"], "verified")
        self.assertFalse(reverted["memory"]["has_revert_snapshot"])

        # 3. 新建未复核项目文档并撤回：应从活跃层移除并备份至 rejected
        draft_res = self.store.propose_change(
            action="create",
            layer="projects",
            title="临时新建草稿项目",
            content="这是 AI 自动创建的新项目草稿。",
            source_agent="cursor",
            direct_if_allowed=True,
        )
        draft_id = draft_res["memory"]["id"]
        revert_new = self.store.revert_unverified(draft_id)
        self.assertEqual(revert_new["action"], "removed_new_draft")
        self.assertIsNone(self.store.get_memory(draft_id, touch_access=False))
        self.assertTrue(Path(revert_new["backup_path"]).exists())

    def test_concurrent_writes(self) -> None:
        errors: list[Exception] = []

        def worker(idx: int) -> None:
            try:
                self.store.direct_save_memory(
                    layer="experience",
                    title=f"并发写入测试条目 {idx}",
                    content=f"这是第 {idx} 个并发线程写入的中文测试记忆内容。",
                    tags=["并发", f"t{idx}"],
                )
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i,)) for i in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(errors, [])
        found = self.store.search("并发写入测试条目", limit=20)
        self.assertEqual(len(found), 8)


if __name__ == "__main__":
    unittest.main()
