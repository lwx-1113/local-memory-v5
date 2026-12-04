"""热切换记忆文件夹、目录指针与 MCP 自动跟随切换的自动化测试。"""

from __future__ import annotations

import json
import os
import tempfile
import threading
import unittest
import urllib.request
from pathlib import Path

from app.config import load_workspace_pointer, resolve_root, save_workspace_pointer
from app.folder_picker import prepare_target_folder
from app.mcp_core import MCPHandler
from app.server import LocalMemoryHTTPServer
from app.store import MemoryStore


def _http_json(url: str, method: str = "GET", payload: dict | None = None) -> tuple[int, dict]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=5) as resp:
        return resp.status, json.loads(resp.read().decode("utf-8"))


class WorkspaceSwitchTest(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="mem_ws_switch_")
        self.base = Path(self._tmp.name)
        self.pointer_file = self.base / "pointer" / "workspace.json"
        self._old_ptr = os.environ.get("LOCAL_MEMORY_POINTER_FILE")
        self._old_root = os.environ.get("LOCAL_MEMORY_ROOT")
        os.environ["LOCAL_MEMORY_POINTER_FILE"] = str(self.pointer_file)
        os.environ.pop("LOCAL_MEMORY_ROOT", None)

    def tearDown(self) -> None:
        if self._old_ptr is None:
            os.environ.pop("LOCAL_MEMORY_POINTER_FILE", None)
        else:
            os.environ["LOCAL_MEMORY_POINTER_FILE"] = self._old_ptr
        if self._old_root is None:
            os.environ.pop("LOCAL_MEMORY_ROOT", None)
        else:
            os.environ["LOCAL_MEMORY_ROOT"] = self._old_root
        self._tmp.cleanup()

    def test_pointer_and_prepare_folder(self) -> None:
        dir_a = self.base / "库A"
        dir_b = self.base / "库B"
        created_a = prepare_target_folder(str(dir_a), create_if_missing=True)
        self.assertTrue(created_a.is_dir())

        with self.assertRaises(FileNotFoundError):
            prepare_target_folder(str(dir_b), create_if_missing=False)

        # 拒绝把磁盘根目录当记忆库
        drive_root = Path(self.base.anchor)
        with self.assertRaises(ValueError):
            prepare_target_folder(str(drive_root), create_if_missing=True)

        save_workspace_pointer(dir_a)
        self.assertEqual(resolve_root(), dir_a.resolve())
        ptr = load_workspace_pointer()
        self.assertEqual(ptr["active_root"], str(dir_a.resolve()))
        self.assertIn(str(dir_a.resolve()), ptr["recent_roots"])

    def test_http_hot_switch_releases_old_sqlite_and_keeps_recent(self) -> None:
        dir_a = self.base / "原记忆库"
        dir_b = self.base / "新建记忆库"
        dir_a.mkdir(parents=True, exist_ok=True)
        save_workspace_pointer(dir_a)

        store_a = MemoryStore(dir_a)
        store_a.ensure_initialized(seed_defaults=True)
        store_a.direct_save_memory(
            layer="projects",
            title="原库专属项目",
            content="这里是原记忆库 A 的独特标记内容",
            tags=["原库"],
        )

        httpd = LocalMemoryHTTPServer(("127.0.0.1", 0), store_a)
        port = httpd.server_address[1]
        th = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        th.start()
        base_url = f"http://127.0.0.1:{port}"
        try:
            code, ws = _http_json(f"{base_url}/api/workspace")
            self.assertEqual(code, 200)
            self.assertEqual(Path(ws["active_root"]).resolve(), dir_a.resolve())

            # 热切换到尚不存在的文件夹（自动新建）
            code, sw = _http_json(
                f"{base_url}/api/workspace/switch",
                method="POST",
                payload={"path": str(dir_b), "create_if_missing": True, "seed_defaults": True},
            )
            self.assertEqual(code, 200)
            self.assertTrue(sw["ok"])
            self.assertTrue(sw["created"])
            self.assertEqual(Path(sw["active_root"]).resolve(), dir_b.resolve())
            self.assertTrue((dir_b / "MASTER_RULES.md").is_file())
            self.assertIn(str(dir_a.resolve()), sw["recent_roots"])
            self.assertIn(str(dir_b.resolve()), sw["recent_roots"])

            # 验证旧目录 SQLite 句柄已释放：可无锁重命名旧索引文件后再改回
            old_db = dir_a / "runtime" / "index.sqlite3"
            tmp_db = dir_a / "runtime" / "index.sqlite3.renamed"
            old_db.rename(tmp_db)
            tmp_db.rename(old_db)

            # 一键切回原目录，原库专属项目完整保留
            code, back = _http_json(
                f"{base_url}/api/workspace/switch",
                method="POST",
                payload={"path": str(dir_a), "create_if_missing": False},
            )
            self.assertEqual(code, 200)
            self.assertEqual(Path(back["active_root"]).resolve(), dir_a.resolve())
            code, mems = _http_json(f"{base_url}/api/memories?layer=projects")
            titles = [m["title"] for m in mems["items"]]
            self.assertIn("原库专属项目", titles)
        finally:
            httpd.shutdown()
            httpd.server_close()
            httpd.store.close()
            th.join(timeout=3)

    def test_mcp_handler_follows_workspace_pointer(self) -> None:
        dir_a = self.base / "mcp_a"
        dir_b = self.base / "mcp_b"
        store_a = MemoryStore(dir_a)
        store_a.ensure_initialized(seed_defaults=True)
        store_a.direct_save_memory(layer="projects", title="MCP目录A项目", content="A专属内容")

        store_b = MemoryStore(dir_b)
        store_b.ensure_initialized(seed_defaults=True)
        store_b.direct_save_memory(layer="projects", title="MCP目录B项目", content="B专属内容")
        store_b.close()

        save_workspace_pointer(dir_a)
        handler = MCPHandler(store_a, follow_pointer=True)
        try:
            resp_a = handler.handle_request(
                {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "memory_get_bootstrap", "arguments": {}}}
            )
            self.assertIn("MCP目录A项目", resp_a["result"]["content"][0]["text"])

            # 模拟用户在控制台切换目录指针到 dir_b
            save_workspace_pointer(dir_b)
            resp_b = handler.handle_request(
                {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "memory_get_bootstrap", "arguments": {}}}
            )
            text_b = resp_b["result"]["content"][0]["text"]
            self.assertIn("MCP目录B项目", text_b)
            self.assertNotIn("MCP目录A项目", text_b)
        finally:
            handler.store.close()


if __name__ == "__main__":
    unittest.main()
