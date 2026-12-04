"""100% 纯离线本地 HTTP 服务：Web 控制台 + REST API + MCP HTTP + 内置定时梦境 + 安全关闭。"""

from __future__ import annotations

import json
import mimetypes
import os
import threading
import time
import urllib.parse
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from . import __version__
from .bridge import MultiAIBridge
from .config import get_code_root, load_workspace_pointer, save_workspace_pointer, validate_local_host
from .dream import DreamEngine
from .folder_picker import pick_folder_via_subprocess, prepare_target_folder
from .mcp_core import MCPHandler
from .security import SecretBlockedError
from .store import MemoryStore


WEB_DIR = Path(__file__).resolve().parent / "web"

CSP_HEADER = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'self'"
)


class LocalMemoryHTTPServer(ThreadingHTTPServer):
    """绑定 127.0.0.1 的多线程本地服务，集成存储、梦境引擎与优雅退出控制。"""

    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, server_address: tuple[str, int], store: MemoryStore) -> None:
        self.store = store
        self.dream = DreamEngine(store)
        self.bridge = MultiAIBridge(store)
        self.mcp = MCPHandler(store)
        self.switch_lock = threading.RLock()
        self.stop_event = threading.Event()
        self.started_at = time.time()
        super().__init__(server_address, MemoryRequestHandler)

    def get_workspace_info(self) -> dict[str, Any]:
        with self.switch_lock:
            current = str(self.store.paths.root)
            ptr = load_workspace_pointer()
            recent = list(ptr.get("recent_roots") or [])
            norm_cur = os.path.normpath(current).lower() if os.name == "nt" else os.path.normpath(current)
            if not any((os.path.normpath(r).lower() if os.name == "nt" else os.path.normpath(r)) == norm_cur for r in recent):
                recent.insert(0, current)
            return {
                "active_root": current,
                "recent_roots": recent,
                "code_root": str(get_code_root()),
                "stats": self.store.get_stats(),
            }

    def switch_workspace(
        self,
        path_str: str,
        *,
        create_if_missing: bool = False,
        seed_defaults: bool = True,
        update_pointer: bool = True,
    ) -> dict[str, Any]:
        """安全热切换本地记忆文件夹：先释放旧目录 SQLite 句柄，再加载新目录并更新本机指针。"""
        with self.switch_lock:
            existed_before = Path(path_str.strip().strip('"').strip("'")).expanduser().exists()
            target = prepare_target_folder(path_str, create_if_missing=create_if_missing)
            old_store = self.store

            # 若目标与当前目录一致，仅确保初始化与指针同步
            if target == old_store.paths.root:
                old_store.ensure_initialized(seed_defaults=seed_defaults)
                if update_pointer:
                    save_workspace_pointer(target)
                info = self.get_workspace_info()
                return {**info, "created": False, "switched": False}

            # 先初始化新目录（与旧目录路径不同，互不冲突）
            new_store = MemoryStore(target)
            new_store.ensure_initialized(seed_defaults=seed_defaults)
            new_dream = DreamEngine(new_store)
            new_bridge = MultiAIBridge(new_store)
            try:
                new_bridge.generate_configs(write_files=True)
            except Exception:
                pass
            new_mcp = MCPHandler(new_store)

            # 原子切换引用，随后立即释放旧目录的 SQLite 索引连接句柄
            self.store = new_store
            self.dream = new_dream
            self.bridge = new_bridge
            self.mcp = new_mcp
            old_store.close()

            if update_pointer:
                save_workspace_pointer(target)

            info = self.get_workspace_info()
            return {**info, "created": not existed_before, "switched": True}

    def request_graceful_shutdown(self) -> None:
        """在后台线程触发优雅关闭，确保先完整返回 HTTP 响应再停服。"""
        if self.stop_event.is_set():
            return
        self.stop_event.set()

        def _do_shutdown() -> None:
            time.sleep(0.15)
            self.shutdown()

        threading.Thread(target=_do_shutdown, daemon=True, name="shutdown-thread").start()


class MemoryRequestHandler(BaseHTTPRequestHandler):
    server: LocalMemoryHTTPServer  # type: ignore[assignment]

    def log_message(self, format: str, *args: Any) -> None:
        # 仅在需要调试时输出到 stderr，保持终端窗口清爽
        pass

    def _is_valid_local_host_header(self) -> bool:
        host_hdr = (self.headers.get("Host") or "").strip().lower()
        if not host_hdr:
            return True
        # 剥离端口（兼容 IPv6 [::1]:port）
        if host_hdr.startswith("["):
            host_only = host_hdr.split("]", 1)[0].lstrip("[")
        else:
            host_only = host_hdr.split(":", 1)[0]
        return host_only in {"127.0.0.1", "localhost", "::1"}

    def _send_bytes(self, status: int, data: bytes, content_type: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", CSP_HEADER)
        self.end_headers()
        self.wfile.write(data)

    def _send_json(self, status: int, payload: Any) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, raw, "application/json; charset=utf-8")

    def _read_json_body(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length") or "0")
        if length <= 0:
            return {}
        if length > 5 * 1024 * 1024:
            raise ValueError("请求体过大（上限 5MB）")
        raw = self.rfile.read(length)
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("JSON 请求体必须为对象")
        return data

    def _serve_static(self, rel_path: str) -> None:
        cleaned = "index.html" if rel_path in ("", "/") else rel_path.lstrip("/")
        if ".." in cleaned or "/" in cleaned or "\\" in cleaned:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "资源不存在"})
            return
        target = (WEB_DIR / cleaned).resolve()
        if not str(target).startswith(str(WEB_DIR.resolve())) or not target.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"error": "静态资源不存在"})
            return
        mime, _ = mimetypes.guess_type(str(target))
        if not mime:
            mime = "application/octet-stream"
        if mime.startswith("text/") or mime in ("application/javascript", "application/json"):
            mime = f"{mime}; charset=utf-8"
        self._send_bytes(HTTPStatus.OK, target.read_bytes(), mime)

    def do_GET(self) -> None:
        if not self._is_valid_local_host_header():
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "仅允许本机 127.0.0.1 / localhost 访问"})
            return

        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path
        qs = urllib.parse.parse_qs(parsed.query)

        try:
            if path == "/api/health":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "ok": True,
                        "version": __version__,
                        "root": str(self.server.store.paths.root),
                        "host": self.server.server_address[0],
                        "port": self.server.server_address[1],
                        "stats": self.server.store.get_stats(),
                    },
                )
                return

            if path == "/api/bootstrap":
                max_chars = int(qs.get("max_chars", ["6000"])[0])
                self._send_json(HTTPStatus.OK, self.server.store.get_bootstrap(max_chars=max_chars))
                return

            if path == "/api/master-rules":
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "path": str(self.server.store.paths.master_rules),
                        "content": self.server.store.get_master_rules(),
                    },
                )
                return

            if path == "/api/memories":
                layer = qs.get("layer", [None])[0]
                include_archive = qs.get("include_archive", ["false"])[0].lower() == "true"
                review_status = qs.get("review_status", [None])[0]
                items = self.server.store.list_memories(
                    layer=layer,
                    include_archive=include_archive,
                    review_status=review_status,
                )
                self._send_json(HTTPStatus.OK, {"items": items, "stats": self.server.store.get_stats()})
                return

            if path.startswith("/api/memories/"):
                doc_id = urllib.parse.unquote(path[len("/api/memories/") :]).strip("/")
                touch = qs.get("touch", ["false"])[0].lower() == "true"
                doc = self.server.store.get_memory(doc_id, touch_access=touch)
                if not doc:
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": f"未找到记忆: {doc_id}"})
                    return
                self._send_json(HTTPStatus.OK, doc)
                return

            if path == "/api/search":
                q = qs.get("q", [""])[0]
                layer = qs.get("layer", [None])[0]
                include_archive = qs.get("include_archive", ["false"])[0].lower() == "true"
                tag = qs.get("tag", [None])[0]
                limit = int(qs.get("limit", ["30"])[0])
                items = self.server.store.search(
                    q,
                    layer=layer,
                    include_archive=include_archive,
                    tag=tag,
                    limit=limit,
                )
                self._send_json(HTTPStatus.OK, {"items": items})
                return

            if path == "/api/pending":
                self._send_json(HTTPStatus.OK, {"items": self.server.store.list_proposals()})
                return

            if path == "/api/dream/reports":
                limit = int(qs.get("limit", ["15"])[0])
                self._send_json(HTTPStatus.OK, {"items": self.server.dream.list_reports(limit=limit)})
                return

            if path == "/api/snapshots":
                self._send_json(HTTPStatus.OK, self.server.store.git.list_snapshots(limit=20))
                return

            if path == "/api/bridge/configs":
                self._send_json(HTTPStatus.OK, self.server.bridge.generate_configs(write_files=True))
                return

            if path == "/api/settings":
                self._send_json(HTTPStatus.OK, self.server.store.reload_config())
                return

            if path == "/api/workspace":
                self._send_json(HTTPStatus.OK, self.server.get_workspace_info())
                return

            if not path.startswith("/api/") and path != "/mcp":
                self._serve_static(path)
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"未知接口: {path}"})
        except Exception as exc:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})

    def do_POST(self) -> None:
        if not self._is_valid_local_host_header():
            self._send_json(HTTPStatus.FORBIDDEN, {"error": "仅允许本机 127.0.0.1 / localhost 访问"})
            return

        parsed = urllib.parse.urlsplit(self.path)
        path = parsed.path

        try:
            body = self._read_json_body()

            # 标准 MCP HTTP JSON-RPC 端点
            if path == "/mcp":
                resp = self.server.mcp.handle_request(body)
                if resp is None:
                    self._send_json(HTTPStatus.ACCEPTED, {"ok": True})
                else:
                    self._send_json(HTTPStatus.OK, resp)
                return

            if path == "/api/memories":
                saved = self.server.store.direct_save_memory(
                    doc_id=body.get("id"),
                    layer=str(body.get("layer") or "experience"),
                    title=str(body.get("title") or "").strip(),
                    content=str(body.get("content") or ""),
                    tags=body.get("tags"),
                    importance=int(body.get("importance", 3)),
                    pinned=body.get("pinned"),
                    source_agent=str(body.get("source_agent") or "user"),
                    review_status="verified",
                )
                self._send_json(HTTPStatus.OK, {"ok": True, "memory": saved})
                return

            if path == "/api/propose":
                res = self.server.store.propose_change(
                    action=str(body.get("action") or "create"),
                    layer=str(body.get("layer") or "experience"),
                    title=str(body.get("title") or ""),
                    content=str(body.get("content") or ""),
                    tags=body.get("tags"),
                    importance=int(body.get("importance", 3)),
                    target_id=body.get("target_id"),
                    reason=str(body.get("reason") or ""),
                    source_agent=str(body.get("source_agent") or "web"),
                    direct_if_allowed=bool(body.get("direct_if_allowed", False)),
                )
                self._send_json(HTTPStatus.OK, {"ok": True, **res})
                return

            if path == "/api/security/redact":
                redacted, findings = self.server.store.guard.redact(str(body.get("text") or ""))
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "text": redacted,
                        "findings": [f.label for f in findings],
                    },
                )
                return

            if path.startswith("/api/memories/") and path.endswith("/archive"):
                doc_id = urllib.parse.unquote(path[len("/api/memories/") : -len("/archive")]).strip("/")
                doc = self.server.store.archive_memory(doc_id)
                self._send_json(HTTPStatus.OK, {"ok": True, "memory": doc})
                return

            if path.startswith("/api/memories/") and path.endswith("/restore"):
                doc_id = urllib.parse.unquote(path[len("/api/memories/") : -len("/restore")]).strip("/")
                doc = self.server.store.restore_memory(doc_id)
                self._send_json(HTTPStatus.OK, {"ok": True, "memory": doc})
                return

            if path.startswith("/api/memories/") and path.endswith("/verify"):
                doc_id = urllib.parse.unquote(path[len("/api/memories/") : -len("/verify")]).strip("/")
                doc = self.server.store.verify_memory(doc_id)
                self._send_json(HTTPStatus.OK, {"ok": True, "memory": doc})
                return

            if path.startswith("/api/memories/") and path.endswith("/revert"):
                doc_id = urllib.parse.unquote(path[len("/api/memories/") : -len("/revert")]).strip("/")
                res = self.server.store.revert_unverified(doc_id)
                self._send_json(HTTPStatus.OK, {"ok": True, **res})
                return

            if path.startswith("/api/pending/") and path.endswith("/approve"):
                pid = urllib.parse.unquote(path[len("/api/pending/") : -len("/approve")]).strip("/")
                res = self.server.store.approve_proposal(
                    pid,
                    overrides=body.get("overrides"),
                    archive_instead=bool(body.get("archive_instead", False)),
                )
                self._send_json(HTTPStatus.OK, {"ok": True, **res})
                return

            if path.startswith("/api/pending/") and path.endswith("/reject"):
                pid = urllib.parse.unquote(path[len("/api/pending/") : -len("/reject")]).strip("/")
                res = self.server.store.reject_proposal(pid, note=str(body.get("note") or ""))
                self._send_json(HTTPStatus.OK, {"ok": True, **res})
                return

            if path == "/api/dream/run":
                report = self.server.dream.run(trigger="manual")
                self._send_json(HTTPStatus.OK, {"ok": True, "report": report})
                return

            if path == "/api/index/rebuild":
                count = self.server.store.rebuild_index()
                self._send_json(HTTPStatus.OK, {"ok": True, "indexed_count": count})
                return

            if path == "/api/bridge/export":
                res = self.server.bridge.export_web_context(
                    layers=body.get("layers"),
                    doc_ids=body.get("doc_ids"),
                    max_chars=int(body.get("max_chars", 8000)),
                )
                self._send_json(HTTPStatus.OK, res)
                return

            if path == "/api/bridge/import":
                res = self.server.bridge.import_web_summary(
                    raw_text=str(body.get("text") or ""),
                    source_agent=str(body.get("source_agent") or "web_ai"),
                    default_layer=str(body.get("default_layer") or "auto"),
                )
                self._send_json(HTTPStatus.OK, {"ok": True, **res})
                return

            if path == "/api/settings":
                updated = self.server.store.update_config(body)
                self._send_json(HTTPStatus.OK, {"ok": True, "config": updated})
                return

            if path == "/api/workspace/pick":
                picked = pick_folder_via_subprocess(
                    initial_dir=self.server.store.paths.root,
                    title=str(body.get("title") or "选择或新建本地记忆文件夹（Local Memory V5）"),
                )
                if picked.get("error"):
                    self._send_json(HTTPStatus.BAD_REQUEST, {"ok": False, "error": picked["error"], **picked})
                    return
                if picked.get("cancelled") or not picked.get("path"):
                    self._send_json(HTTPStatus.OK, {"ok": True, "cancelled": True, "path": None})
                    return
                if bool(body.get("auto_switch", True)):
                    switched = self.server.switch_workspace(
                        str(picked["path"]),
                        create_if_missing=True,
                        seed_defaults=bool(body.get("seed_defaults", True)),
                        update_pointer=True,
                    )
                    self._send_json(HTTPStatus.OK, {"ok": True, "cancelled": False, "path": picked["path"], **switched})
                else:
                    self._send_json(HTTPStatus.OK, {"ok": True, "cancelled": False, "path": picked["path"]})
                return

            if path == "/api/workspace/switch":
                res = self.server.switch_workspace(
                    str(body.get("path") or ""),
                    create_if_missing=bool(body.get("create_if_missing", False)),
                    seed_defaults=bool(body.get("seed_defaults", True)),
                    update_pointer=True,
                )
                self._send_json(HTTPStatus.OK, {"ok": True, **res})
                return

            if path == "/api/system/shutdown":
                self._send_json(
                    HTTPStatus.OK,
                    {"ok": True, "message": "本地共享记忆服务正在安全关闭，你可以放心关闭此标签页。"},
                )
                self.server.request_graceful_shutdown()
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": f"未知接口: {path}"})
        except SecretBlockedError as exc:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {
                    "error": str(exc),
                    "code": "SECRET_BLOCKED",
                    "findings": [f.label for f in exc.findings],
                },
            )
        except FileNotFoundError as exc:
            self._send_json(HTTPStatus.NOT_FOUND, {"error": str(exc)})
        except ValueError as exc:
            self._send_json(HTTPStatus.BAD_REQUEST, {"error": str(exc)})
        except Exception as exc:
            self._send_json(HTTPStatus.INTERNAL_SERVER_ERROR, {"error": str(exc)})


def _start_scheduler_thread(server: LocalMemoryHTTPServer) -> threading.Thread:
    """后台轻量定时线程：服务运行期间按设定周期检查并自动执行梦境整理（零系统侵入）。"""

    def _loop() -> None:
        # 启动后先等 30 秒再首次检查，避免拖慢打开控制台首屏
        if server.stop_event.wait(30.0):
            return
        while not server.stop_event.is_set():
            try:
                server.store.reload_config()
                if server.dream.should_run_scheduled():
                    server.dream.run(trigger="scheduled")
            except Exception:
                pass
            # 每 15 分钟检查一次是否到达间隔周期
            if server.stop_event.wait(900.0):
                break

    t = threading.Thread(target=_loop, daemon=True, name="dream-scheduler")
    t.start()
    return t


def run_server(
    root: Path,
    *,
    host: str | None = None,
    port: int | None = None,
    enable_scheduler: bool = True,
) -> None:
    store = MemoryStore(root)
    store.ensure_initialized(seed_defaults=True)
    bridge = MultiAIBridge(store)
    bridge.generate_configs(write_files=True)

    bind_host = validate_local_host(host or store.config["server"]["host"])
    bind_port = int(port or store.config["server"]["port"])

    httpd = LocalMemoryHTTPServer((bind_host, bind_port), store)
    pid_file = store.paths.pid_file
    pid_file.write_text(str(os.getpid()), encoding="utf-8")

    if enable_scheduler:
        _start_scheduler_thread(httpd)

    url = f"http://{bind_host}:{bind_port}"
    print(f"[Local Memory V5] 本地共享记忆控制台已启动：{url}", flush=True)
    print(f"[Local Memory V5] 数据目录：{store.paths.root}", flush=True)
    print(f"[Local Memory V5] 离线模式：仅绑定 {bind_host}，零外部网络请求", flush=True)
    print("[Local Memory V5] 停止方式：点击网页右上角【安全关闭服务】、双击 停止记忆控制台.bat 或按 Ctrl+C", flush=True)

    try:
        httpd.serve_forever(poll_interval=0.4)
    except KeyboardInterrupt:
        print("\n[Local Memory V5] 收到中断信号，正在安全关闭...", flush=True)
    finally:
        httpd.stop_event.set()
        httpd.server_close()
        if pid_file.exists():
            try:
                pid_file.unlink()
            except OSError:
                pass
        print("[Local Memory V5] 服务已安全停止。", flush=True)
