"""多 AI 桥接测试：UTF-8 MCP 配置生成与网页版 AI 导入导出。"""

from __future__ import annotations

import json
import shutil
import tempfile
import tomllib
import unittest
from pathlib import Path

from app.bridge import MultiAIBridge, format_toml_string
from app.config import get_code_root
from app.store import MemoryStore


class TestMultiAIBridge(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = Path(tempfile.mkdtemp(prefix="桥接测试_"))
        self.store = MemoryStore(self.tmpdir)
        self.store.ensure_initialized(seed_defaults=True)
        self.bridge = MultiAIBridge(self.store)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_generated_mcp_config_has_utf8_env(self) -> None:
        cfg = self.bridge.generate_configs(write_files=True)
        parsed = json.loads(cfg["mcp_stdio_json"])
        entry = parsed["mcpServers"]["local-memory-v5"]
        self.assertEqual(entry["env"]["PYTHONUTF8"], "1")
        self.assertEqual(entry["env"]["PYTHONIOENCODING"], "utf-8")
        self.assertEqual(entry["env"]["PYTHONPATH"], str(get_code_root()))
        self.assertEqual(entry["env"]["LOCAL_MEMORY_ROOT"], str(self.tmpdir.resolve()))
        self.assertTrue((self.store.paths.adapters_generated_dir / "CLAUDE.md").exists())
        self.assertTrue((self.store.paths.adapters_generated_dir / "GEMINI.md").exists())
        self.assertTrue((self.store.paths.adapters_generated_dir / "codex_mcp_config.toml").exists())
        self.assertTrue((self.store.paths.adapters_generated_dir / "AGENT_ONBOARDING_PROMPT.md").exists())
        self.assertIn("memory_get_bootstrap", cfg["agent_onboarding_prompt"])
        self.assertIn("PYTHONUTF8", cfg["agent_onboarding_prompt"])
        self.assertIn("tomllib.loads()", cfg["agent_onboarding_prompt"])

        # 严格用 Python 内置 tomllib 解析生成的 Codex TOML，验证中文与反斜杠路径一字不差
        toml_text = (self.store.paths.adapters_generated_dir / "codex_mcp_config.toml").read_text(encoding="utf-8")
        toml_data = tomllib.loads(toml_text)
        srv = toml_data["mcp_servers"]["local-memory-v5"]
        expected_root = str(self.tmpdir.resolve())
        self.assertEqual(srv["args"][-1], expected_root)
        self.assertEqual(srv["env"]["PYTHONPATH"], str(get_code_root()))
        self.assertEqual(srv["env"]["LOCAL_MEMORY_ROOT"], expected_root)
        self.assertEqual(srv["env"]["PYTHONUTF8"], "1")
        self.assertEqual(srv["env"]["PYTHONIOENCODING"], "utf-8")

    def test_format_toml_string_special_windows_paths(self) -> None:
        samples = [
            r"E:\ai_workspace\本地记忆",
            r"C:\Users\O'Brien\My Projects\本地记忆",
            r'D:\path with "quotes"\test\n_dir',
        ]
        for s in samples:
            serialized = format_toml_string(s)
            parsed = tomllib.loads(f"p = {serialized}\n")
            self.assertEqual(parsed["p"], s)

    def test_web_ai_export_and_import(self) -> None:
        exported = self.bridge.export_web_context(layers=["identity", "projects"])
        self.assertGreaterEqual(exported["included_count"], 2)
        self.assertIn("memory-proposals", exported["prompt"])

        web_reply = """
这是本次与豆包讨论后沉淀的记忆建议：
```memory-proposals
- [projects] 记忆系统网页桥接验证 | 豆包,桥接 | 已验证一键复制上下文和粘贴导入待审队列。
- [experience] 网页 AI 输出约定 | 提示词,规范 | 约定固定代码块后，纯本地正则即可稳定解析无需再调大模型。
- [experience] 含敏感词测试 | 安全 | 这里故意夹带 sk-1234567890abcdefghijklmnop 应被拦截。
```
"""
        imported = self.bridge.import_web_summary(web_reply, source_agent="豆包", default_layer="auto")
        self.assertEqual(imported["imported_count"], 2)
        self.assertEqual(imported["blocked_count"], 1)
        proposals = self.store.list_proposals()
        titles = [p["title"] for p in proposals]
        self.assertIn("记忆系统网页桥接验证", titles)
        self.assertIn("网页 AI 输出约定", titles)


if __name__ == "__main__":
    unittest.main()
