"""Antigravity 原生 MCP App（左侧边栏/右侧面板）协议、零外链与界面工具自动化测试。"""

from __future__ import annotations

import os
import re
import tempfile
import unittest
from pathlib import Path

from app.config import save_workspace_pointer
from app.mcp_app_ui import MCP_APP_MIME, MCP_APP_URI
from app.mcp_core import MCPHandler
from app.store import MemoryStore


class TestMCPApp(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="mcp_app_test_")
        self.base = Path(self._tmp.name)
        self.dir_a = self.base / "记忆库A"
        self.dir_b = self.base / "记忆库B"
        self.ptr = self.base / "ptr" / "workspace.json"
        self._old_ptr = os.environ.get("LOCAL_MEMORY_POINTER_FILE")
        self._old_root = os.environ.get("LOCAL_MEMORY_ROOT")
        os.environ["LOCAL_MEMORY_POINTER_FILE"] = str(self.ptr)
        os.environ.pop("LOCAL_MEMORY_ROOT", None)

        self.store = MemoryStore(self.dir_a)
        self.store.ensure_initialized(seed_defaults=True)
        save_workspace_pointer(self.dir_a)
        self.handler = MCPHandler(self.store, follow_pointer=True)

    def tearDown(self) -> None:
        self.handler.store.close()
        if self._old_ptr is None:
            os.environ.pop("LOCAL_MEMORY_POINTER_FILE", None)
        else:
            os.environ["LOCAL_MEMORY_POINTER_FILE"] = self._old_ptr
        if self._old_root is None:
            os.environ.pop("LOCAL_MEMORY_ROOT", None)
        else:
            os.environ["LOCAL_MEMORY_ROOT"] = self._old_root
        self._tmp.cleanup()

    def test_mcp_app_manifest_entrypoints_and_zero_external_links(self) -> None:
        tools_resp = self.handler.handle_request({"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}})
        tools = {t["name"]: t for t in tools_resp["result"]["tools"]}

        self.assertIn("open_memory_console", tools)
        meta = tools["open_memory_console"]["_meta"]
        self.assertEqual(meta["ui"]["resourceUri"], MCP_APP_URI)
        entrypoints = meta["com.google.antigravity/ui"]["entrypoints"]
        types = {ep["type"] for ep in entrypoints}
        self.assertEqual(types, {"global", "aux_pane"})

        for hidden_name in ("app_get_dashboard", "app_save_memory", "app_review_proposal", "app_workspace_manage"):
            self.assertIn(hidden_name, tools)
            self.assertEqual(tools[hidden_name]["_meta"]["ui"]["visibility"], ["app"])

        res_list = self.handler.handle_request({"jsonrpc": "2.0", "id": 2, "method": "resources/list", "params": {}})
        res_map = {r["uri"]: r for r in res_list["result"]["resources"]}
        self.assertIn(MCP_APP_URI, res_map)
        self.assertEqual(res_map[MCP_APP_URI]["mimeType"], MCP_APP_MIME)

        read_resp = self.handler.handle_request(
            {"jsonrpc": "2.0", "id": 3, "method": "resources/read", "params": {"uri": MCP_APP_URI}}
        )
        html = read_resp["result"]["contents"][0]["text"]
        self.assertEqual(read_resp["result"]["contents"][0]["mimeType"], MCP_APP_MIME)
        self.assertIn("ui/initialize", html)
        self.assertIn("ui/notifications/initialized", html)
        self.assertIn("切换 / 新建记忆文件夹", html)

        # 严格校验单文件 HTML 100% 离线零外部 URL
        ext_urls = re.findall(r"https?://(?!127\.0\.0\.1|localhost)", html, flags=re.IGNORECASE)
        self.assertEqual(ext_urls, [], f"MCP App HTML 包含外部链接: {ext_urls}")

    def test_open_console_and_app_tools_workflow(self) -> None:
        # 1. 空参数调用入口工具（模拟点击左侧边栏 global 入口）
        open_resp = self.handler.handle_request(
            {"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "open_memory_console", "arguments": {}}}
        )
        sc = open_resp["result"]["structuredContent"]
        self.assertEqual(Path(sc["workspace"]["active_root"]).resolve(), self.dir_a.resolve())
        self.assertGreaterEqual(sc["stats"]["total_active"], 3)

        # 2. 通过 app_save_memory 新增记忆
        save_resp = self.handler.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {
                    "name": "app_save_memory",
                    "arguments": {
                        "action": "save",
                        "title": "侧边栏测试记忆",
                        "layer": "projects",
                        "content": "从左侧边栏面板写入的测试项目",
                        "tags": ["面板"],
                        "importance": 4,
                    },
                },
            }
        )
        saved_mem = save_resp["result"]["structuredContent"]["memory"]
        self.assertEqual(saved_mem["title"], "侧边栏测试记忆")

        # 3. 通过 app_workspace_manage 新建并热切换到 dir_b，验证旧库句柄已释放
        sw_resp = self.handler.handle_request(
            {
                "jsonrpc": "2.0",
                "id": 12,
                "method": "tools/call",
                "params": {
                    "name": "app_workspace_manage",
                    "arguments": {
                        "action": "switch",
                        "path": str(self.dir_b),
                        "create_if_missing": True,
                    },
                },
            }
        )
        sw_sc = sw_resp["result"]["structuredContent"]
        self.assertTrue(sw_sc["created"])
        self.assertEqual(Path(sw_sc["active_root"]).resolve(), self.dir_b.resolve())
        self.assertTrue((self.dir_b / "MASTER_RULES.md").is_file())

        old_db = self.dir_a / "runtime" / "index.sqlite3"
        renamed = self.dir_a / "runtime" / "index.sqlite3.baktest"
        old_db.rename(renamed)
        renamed.rename(old_db)


if __name__ == "__main__":
    unittest.main()
