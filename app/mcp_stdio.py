"""MCP stdio 服务入口（显式 UTF-8 字节流读写，兼容换行 JSON 与 Content-Length 两种帧协议）。"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from .config import resolve_root
from .mcp_core import MCPHandler
from .store import MemoryStore


def _read_message(stdin_buf) -> tuple[dict | None, str]:
    """从标准输入字节流读取下一条 JSON-RPC 消息，自动识别 newline 或 lsp-header 帧。"""
    while True:
        raw_line = stdin_buf.readline()
        if not raw_line:
            return None, "eof"
        stripped = raw_line.strip()
        if not stripped:
            continue

        # 兼容 Content-Length 头模式
        if stripped.lower().startswith(b"content-length:"):
            try:
                length = int(stripped.split(b":", 1)[1].strip())
            except ValueError:
                continue
            # 读掉剩余头部直到空行
            while True:
                hdr = stdin_buf.readline()
                if not hdr or hdr.strip() == b"":
                    break
            body = stdin_buf.read(length)
            if not body:
                return None, "eof"
            return json.loads(body.decode("utf-8")), "header"

        # 默认 MCP stdio 标准：单行 UTF-8 JSON
        return json.loads(stripped.decode("utf-8")), "line"


def _write_message(stdout_buf, payload: dict, framing: str) -> None:
    encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    if framing == "header":
        header = f"Content-Length: {len(encoded)}\r\n\r\n".encode("ascii")
        stdout_buf.write(header + encoded)
    else:
        stdout_buf.write(encoded + b"\n")
    stdout_buf.flush()


def serve_stdio(root: Path | None = None) -> int:
    # 未显式指定 --root 且未强设 LOCAL_MEMORY_ROOT 时，自动跟随本机 workspace.json 目录指针
    follow_pointer = root is None and not (os.environ.get("LOCAL_MEMORY_ROOT") or "").strip()
    store = MemoryStore(resolve_root(root))
    store.ensure_initialized(seed_defaults=True)
    handler = MCPHandler(store, follow_pointer=follow_pointer)

    stdin_buf = sys.stdin.buffer
    stdout_buf = sys.stdout.buffer

    while True:
        try:
            msg, framing = _read_message(stdin_buf)
        except json.JSONDecodeError as exc:
            err = {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": f"Parse error: {exc}"}}
            _write_message(stdout_buf, err, "line")
            continue

        if framing == "eof" or msg is None:
            break

        resp = handler.handle_request(msg)
        if resp is not None:
            _write_message(stdout_buf, resp, framing)
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Local Memory V5 MCP stdio server")
    parser.add_argument("--root", type=str, default=None, help="记忆库根目录路径")
    args = parser.parse_args()
    raise SystemExit(serve_stdio(Path(args.root) if args.root else None))


if __name__ == "__main__":
    main()
