"""敏感信息拦截器（Secret Guard）：防止 API Key、私钥、密码等写入本地记忆库。"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class SecretFinding:
    rule_id: str
    label: str
    masked_preview: str


class SecretBlockedError(ValueError):
    """检测到敏感信息并阻止写入时抛出的异常。"""

    def __init__(self, findings: list[SecretFinding]) -> None:
        self.findings = findings
        labels = "、".join(sorted({f.label for f in findings}))
        super().__init__(f"安全拦截：检测到疑似敏感信息（{labels}），已阻止写入。请移除真实凭据或先执行脱敏。")


_SECRET_PATTERNS: list[tuple[str, str, re.Pattern[str]]] = [
    (
        "private_key_block",
        "私钥内容块",
        re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]{10,}?-----END [A-Z0-9 ]*PRIVATE KEY-----"),
    ),
    (
        "openai_or_deepseek_key",
        "OpenAI/DeepSeek/Anthropic 风格 API Key",
        re.compile(r"\b(?:sk-ant-[A-Za-z0-9_-]{20,}|sk-(?:proj-)?[A-Za-z0-9_-]{20,})\b"),
    ),
    (
        "google_api_key",
        "Google API Key",
        re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    ),
    (
        "github_token",
        "GitHub Token",
        re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{24,}\b"),
    ),
    (
        "aws_access_key",
        "AWS Access Key",
        re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    ),
    (
        "bearer_token",
        "Bearer Token",
        re.compile(r"\bBearer\s+[A-Za-z0-9._-]{24,}\b"),
    ),
    (
        "db_conn_password",
        "含明文密码的数据库连接串",
        re.compile(r"\b(?:postgres(?:ql)?|mysql|mongodb(?:\+srv)?|redis)://[^/\s:@]+:[^/\s@]{4,}@[^\s]+", re.IGNORECASE),
    ),
    (
        "kv_secret_assignment",
        "疑似明文密钥或密码赋值",
        re.compile(
            r"(?i)\b(?:api[_-]?key|secret[_-]?key|access[_-]?token|refresh[_-]?token|password|passwd|pwd)\s*[:=]\s*['\"]?"
            r"(?!\[REDACTED\]|your[_-]|xxx|placeholder|example|<|\$\{)([A-Za-z0-9!@#$%^&*._+-]{8,})['\"]?"
        ),
    ),
    (
        "cn_id_card",
        "疑似中国大陆身份证号",
        re.compile(r"(?<!\d)[1-9]\d{5}(?:19|20)\d{2}(?:0[1-9]|1[0-2])(?:0[1-9]|[12]\d|3[01])\d{3}[\dXx](?!\d)"),
    ),
]


def _mask(raw: str) -> str:
    if len(raw) <= 8:
        return "***"
    return f"{raw[:4]}...{raw[-3:]}"


class SecretGuard:
    """统一敏感信息扫描与脱敏器。"""

    def scan(self, *texts: str) -> list[SecretFinding]:
        joined = "\n".join(t for t in texts if t)
        if not joined:
            return []
        findings: list[SecretFinding] = []
        seen_keys: set[tuple[str, str]] = set()
        for rule_id, label, pattern in _SECRET_PATTERNS:
            for match in pattern.finditer(joined):
                raw = match.group(0)
                masked = _mask(raw)
                key = (rule_id, masked)
                if key not in seen_keys:
                    seen_keys.add(key)
                    findings.append(SecretFinding(rule_id=rule_id, label=label, masked_preview=masked))
        return findings

    def ensure_safe(self, *texts: str, enabled: bool = True) -> None:
        if not enabled:
            return
        findings = self.scan(*texts)
        if findings:
            raise SecretBlockedError(findings)

    def redact(self, text: str) -> tuple[str, list[SecretFinding]]:
        if not text:
            return text, []
        findings = self.scan(text)
        redacted = text
        for rule_id, _label, pattern in _SECRET_PATTERNS:
            if rule_id == "kv_secret_assignment":
                redacted = pattern.sub(
                    lambda m: m.group(0).replace(m.group(1), "[REDACTED]"),
                    redacted,
                )
            else:
                redacted = pattern.sub("[REDACTED]", redacted)
        return redacted, findings
