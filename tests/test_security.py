"""敏感信息拦截器（Secret Guard）测试。"""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from app.security import SecretBlockedError, SecretGuard
from app.store import MemoryStore


class TestSecurityGuard(unittest.TestCase):
    def setUp(self) -> None:
        self.guard = SecretGuard()
        self.tmpdir = Path(tempfile.mkdtemp(prefix="安全测试_"))
        self.store = MemoryStore(self.tmpdir)
        self.store.ensure_initialized(seed_defaults=False)

    def tearDown(self) -> None:
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_block_common_secrets(self) -> None:
        samples = [
            "测试密钥 sk-1234567890abcdefghijklmnop",
            "GitHub 令牌 ghp_1234567890abcdefghijklmno12345",
            "数据库地址 postgres://admin:SuperSecret99@127.0.0.1:5432/mydb",
            "配置项 api_key=MyVerySecretValue998877",
            "-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEAtEstKeyDataHere123456\n-----END RSA PRIVATE KEY-----",
        ]
        for s in samples:
            with self.subTest(sample=s[:25]):
                findings = self.guard.scan(s)
                self.assertTrue(len(findings) >= 1)
                with self.assertRaises(SecretBlockedError):
                    self.store.direct_save_memory(
                        layer="experience",
                        title="含敏感信息测试",
                        content=s,
                    )

    def test_redact_and_allow_clean_text(self) -> None:
        raw = "请将 DEEPSEEK_API_KEY 设为环境变量，禁止写入真实值 sk-1234567890abcdefghijklmnop。"
        redacted, findings = self.guard.redact(raw)
        self.assertTrue(len(findings) >= 1)
        self.assertIn("[REDACTED]", redacted)
        self.assertNotIn("sk-1234567890", redacted)

        # 脱敏后允许正常写入
        saved = self.store.direct_save_memory(
            layer="experience",
            title="环境变量规范",
            content=redacted,
        )
        self.assertIn("[REDACTED]", saved["content"])


if __name__ == "__main__":
    unittest.main()
