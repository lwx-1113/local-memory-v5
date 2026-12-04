"""MCP stdio/HTTP 协议、本地 REST API、零外链检查与安全关停端到端测试。"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from app.server import WEB_DIR, LocalMemoryHTTPServer
from app.store import MemoryStore


class TestMCPAndHTTP(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = Path(tempfile.mkdtemp(prefix="端到端测试_"))
        self.store = MemoryStore(self.tmpdir)
        self.store.ensure_initialized(seed_defaults=True)

        self.server = LocalMemoryHTTPServer(("127.0.0.1", 0), self.store)
        self.port = self.server.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.1}, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _req_json(self, path: str, method: str = "GET", body: dict | None = None, headers: dict | None = None) -> tuple[int, dict]:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        hdrs = {"Content-Type": "application/json", **(headers or {})}
        req = urllib.request.Request(f"{self.base_url}{path}", data=data, headers=hdrs, method=method)
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as err:
            return err.code, json.loads(err.read().decode("utf-8"))

    def test_web_assets_zero_external_links(self) -> None:
        """严格扫描前端 HTML/CSS/JS，确认 100% 纯离线零外部 CDN/网络链接。"""
        ext_url_re = re.compile(r"https?://(?!127\.0\.0\.1|localhost)", re.IGNORECASE)
        for asset in ["index.html", "style.css", "app.js"]:
            content = (WEB_DIR / asset).read_text(encoding="utf-8")
            matches = ext_url_re.findall(content)
            self.assertEqual(matches, [], f"{asset} 发现非法外链: {matches}")

        with urllib.request.urlopen(f"{self.base_url}/", timeout=5) as resp:
            self.assertEqual(resp.status, 200)
            csp = resp.headers.get("Content-Security-Policy", "")
            self.assertIn("default-src 'self'", csp)
            html = resp.read().decode("utf-8")
            self.assertIn("本地共享记忆库", html)
            self.assertIn('/favicon.ico', html)

        with urllib.request.urlopen(f"{self.base_url}/favicon.ico", timeout=5) as ico_resp:
            self.assertEqual(ico_resp.status, 200)
            ico_bytes = ico_resp.read()
            self.assertTrue(ico_bytes.startswith(b"\x00\x00\x01\x00"))

    def test_host_header_protection(self) -> None:
        code, data = self._req_json("/api/health", headers={"Host": "evil.example.com"})
        self.assertEqual(code, 403)
        self.assertIn("仅允许本机", data["error"])

    def test_mcp_http_and_rest_workflow(self) -> None:
        code, init_resp = self._req_json(
            "/mcp",
            method="POST",
            body={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
        )
        self.assertEqual(code, 200)
        self.assertEqual(init_resp["result"]["serverInfo"]["name"], "local-memory-v5")

        code, boot_resp = self._req_json(
            "/mcp",
            method="POST",
            body={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "memory_get_bootstrap", "arguments": {}},
            },
        )
        self.assertEqual(code, 200)
        self.assertIn("用户画像与核心偏好", boot_resp["result"]["content"][0]["text"])

    def test_mcp_stdio_subprocess_with_chinese_path(self) -> None:
        project_root = Path(__file__).resolve().parent.parent
        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONPATH"] = str(project_root)

        # 刻意从外部中文临时目录作为 cwd 启动，验证跨目录全局 MCP 调用零报错
        proc = subprocess.Popen(
            [sys.executable, "-X", "utf8", "-m", "app.mcp_stdio", "--root", str(self.tmpdir)],
            cwd=str(self.tmpdir),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=env,
        )
        try:
            requests = [
                {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2024-11-05"}},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {
                        "name": "memory_propose",
                        "arguments": {
                            "layer": "experience",
                            "title": "MCP stdio 中文写入测试",
                            "content": "通过标准输入输出通道写入中文记忆，UTF-8 无乱码。",
                            "source_agent": "antigravity",
                        },
                    },
                },
            ]
            payload = "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in requests).encode("utf-8")
            stdout, stderr = proc.communicate(payload, timeout=15)
            self.assertEqual(proc.returncode, 0, f"stderr: {stderr.decode('utf-8', errors='replace')}")
            lines = [json.loads(line) for line in stdout.decode("utf-8").splitlines() if line.strip()]
            self.assertEqual(len(lines), 3)
            self.assertEqual(lines[0]["id"], 1)
            tool_names = [t["name"] for t in lines[1]["result"]["tools"]]
            self.assertIn("memory_get_bootstrap", tool_names)
            self.assertIn("memory_propose", tool_names)
            self.assertEqual(lines[2]["result"]["structuredContent"]["mode"], "pending")
            self.assertEqual(lines[2]["result"]["structuredContent"]["proposal"]["title"], "MCP stdio 中文写入测试")
        finally:
            if proc.poll() is None:
                proc.kill()

    def test_graceful_shutdown_endpoint(self) -> None:
        code, data = self._req_json("/api/system/shutdown", method="POST", body={})
        self.assertEqual(code, 200)
        self.assertTrue(data["ok"])
        self.thread.join(timeout=3)
        self.assertFalse(self.thread.is_alive())


if __name__ == "__main__":
    unittest.main()
