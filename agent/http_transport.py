"""MCP Streamable HTTP 传输（M2，标准库实现，无额外依赖）。

端点：
    POST   /mcp        JSON-RPC（application/json 或 text/event-stream）
    GET    /mcp        405（本服务不主动推送，客户端应使用 POST）
    DELETE /mcp        结束会话
    GET    /healthz    健康检查（不鉴权）
    GET    /           服务信息

会话：initialize 返回 ``Mcp-Session-Id``；后续请求带该头。为兼容不保存
会话头的本地客户端，initialize 的会话同时成为 default 会话，无头请求会
落到 default（单用户本地模式）。多客户端并发请各自保存 header。

安全：默认只绑 127.0.0.1；``--token`` 开启 Bearer 鉴权。非回环地址必须
设置 token（由 CLI 强制）。
"""

from __future__ import annotations

import hmac
import json
import sys
import threading
import time
import traceback
import uuid
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from . import __version__
from .mcp_server import dispatch
from .session import AgentSession

MAX_BODY = 6_000_000


@dataclass
class _Entry:
    sid: str
    session: AgentSession
    last_used: float
    lock: threading.RLock = field(default_factory=threading.RLock)


class SessionStore:
    """线程安全的会话表；TTL + 上限淘汰，initialize 的会话设为 default。"""

    def __init__(self, max_sessions: int = 24, ttl: int = 21600) -> None:
        self._sessions: Dict[str, _Entry] = {}
        self._lock = threading.Lock()
        self._max_sessions = max(1, int(max_sessions))
        self._ttl = max(1, int(ttl))
        self._default_sid: Optional[str] = None

    def _gc_locked(self, now: float) -> None:
        expired = [sid for sid, entry in self._sessions.items()
                   if now - entry.last_used > self._ttl]
        for sid in expired:
            del self._sessions[sid]
            if self._default_sid == sid:
                self._default_sid = None

    def _create_locked(self) -> _Entry:
        if len(self._sessions) >= self._max_sessions:
            oldest = min(self._sessions, key=lambda sid: self._sessions[sid].last_used)
            del self._sessions[oldest]
            if self._default_sid == oldest:
                self._default_sid = None
        sid = uuid.uuid4().hex
        entry = _Entry(sid=sid, session=AgentSession(), last_used=time.time())
        self._sessions[sid] = entry
        return entry

    def create(self) -> _Entry:
        with self._lock:
            self._gc_locked(time.time())
            return self._create_locked()

    def get(self, sid: str) -> Optional[_Entry]:
        with self._lock:
            self._gc_locked(time.time())
            entry = self._sessions.get(sid)
            if entry is not None:
                entry.last_used = time.time()
            return entry

    def get_or_create_default(self) -> _Entry:
        with self._lock:
            self._gc_locked(time.time())
            if self._default_sid is not None:
                entry = self._sessions.get(self._default_sid)
                if entry is not None:
                    entry.last_used = time.time()
                    return entry
            entry = self._create_locked()
            self._default_sid = entry.sid
            return entry

    def set_default(self, sid: str) -> None:
        with self._lock:
            if sid in self._sessions:
                self._default_sid = sid

    def delete(self, sid: str) -> bool:
        with self._lock:
            if sid not in self._sessions:
                return False
            del self._sessions[sid]
            if self._default_sid == sid:
                self._default_sid = None
            return True

    def count(self) -> int:
        with self._lock:
            self._gc_locked(time.time())
            return len(self._sessions)


def _jsonrpc_error(code: int, message: str) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": None, "error": {"code": code, "message": message}}


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "ggbpy-agent/" + __version__
    timeout = 30

    # -- 基础输出 -----------------------------------------------------
    def _cors_headers(self) -> List[Tuple[str, str]]:
        origin = getattr(self.server, "cors_origin", "*")
        headers = [
            ("Access-Control-Allow-Origin", origin),
            ("Access-Control-Allow-Methods", "POST, GET, DELETE, OPTIONS"),
            ("Access-Control-Allow-Headers",
             "Content-Type, Authorization, Mcp-Session-Id, MCP-Protocol-Version, Last-Event-ID"),
            ("Access-Control-Expose-Headers", "Mcp-Session-Id"),
            ("Access-Control-Max-Age", "600"),
        ]
        if origin != "*":
            headers.append(("Vary", "Origin"))
        return headers

    def _send(self, status: int, body: bytes, content_type: str,
              extra: Optional[List[Tuple[str, str]]] = None,
              close: bool = False) -> None:
        self.send_response(status)
        for key, value in self._cors_headers():
            self.send_header(key, value)
        for key, value in (extra or []):
            self.send_header(key, value)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        if close:
            self.send_header("Connection", "close")
            self.close_connection = True
        self.end_headers()
        if body:
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError):
                self.close_connection = True

    def _send_json(self, status: int, payload: Dict[str, Any],
                   extra: Optional[List[Tuple[str, str]]] = None) -> None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8", extra)

    def _send_sse(self, payload: Dict[str, Any],
                  extra: Optional[List[Tuple[str, str]]] = None) -> None:
        data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
        body = ("event: message\ndata: " + data + "\n\n").encode("utf-8")
        self._send(200, body, "text/event-stream; charset=utf-8",
                   (extra or []) + [("Cache-Control", "no-cache")], close=True)

    def _path(self) -> str:
        path = urlsplit(self.path).path
        return path.rstrip("/") or "/"

    def _authorize(self) -> bool:
        token = getattr(self.server, "token", None)
        if not token:
            return True
        provided = self.headers.get("Authorization", "")
        if hmac.compare_digest(provided, "Bearer " + token):
            return True
        self._send_json(401, _jsonrpc_error(-32001, "Unauthorized"),
                        [("WWW-Authenticate", "Bearer")])
        return False

    # -- HTTP 方法 ----------------------------------------------------
    def do_OPTIONS(self) -> None:  # noqa: N802
        if self._path() != "/mcp":
            self._send_json(404, _jsonrpc_error(-32600, "Not Found"))
            return
        self._send(204, b"", "text/plain; charset=utf-8")

    def do_GET(self) -> None:  # noqa: N802
        path = self._path()
        if path == "/healthz":
            self._send_json(200, {
                "ok": True,
                "service": "ggbpy-agent",
                "version": __version__,
                "sessions": self.server.store.count(),
            })
            return
        if path == "/":
            self._send_json(200, {
                "ok": True,
                "service": "ggbpy-agent",
                "version": __version__,
                "mcp": "/mcp",
                "health": "/healthz",
                "transport": "streamable-http",
            })
            return
        if path == "/mcp":
            if not self._authorize():
                return
            self._send_json(405, _jsonrpc_error(-32600, "Use POST for MCP requests"),
                            [("Allow", "POST, DELETE, OPTIONS")])
            return
        self._send_json(404, _jsonrpc_error(-32600, "Not Found"))

    def do_DELETE(self) -> None:  # noqa: N802
        if self._path() != "/mcp":
            self._send_json(404, _jsonrpc_error(-32600, "Not Found"))
            return
        if not self._authorize():
            return
        sid = self.headers.get("Mcp-Session-Id")
        if not sid:
            self._send_json(400, _jsonrpc_error(-32602, "缺少 Mcp-Session-Id"))
            return
        if not self.server.store.delete(sid):
            self._send_json(404, _jsonrpc_error(-32001, "Unknown session"))
            return
        self._send_json(200, {"ok": True})

    def do_POST(self) -> None:  # noqa: N802
        if self._path() != "/mcp":
            self._send_json(404, _jsonrpc_error(-32600, "Not Found"))
            return
        if not self._authorize():
            return

        length_raw = self.headers.get("Content-Length")
        if length_raw is None:
            self._send_json(411, _jsonrpc_error(-32600, "Content-Length required"))
            return
        try:
            length = int(length_raw)
        except ValueError:
            self._send_json(400, _jsonrpc_error(-32600, "Invalid Content-Length"))
            return
        if length < 0 or length > MAX_BODY:
            self._send_json(413, _jsonrpc_error(-32002, "Request body too large"))
            return
        raw = self.rfile.read(length)
        try:
            request = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            self._send_json(400, _jsonrpc_error(-32700, "Parse error: " + str(exc)))
            return
        if not isinstance(request, dict):
            self._send_json(400, _jsonrpc_error(-32600, "Invalid Request: 必须是 JSON 对象"))
            return

        is_initialize = request.get("method") == "initialize"
        sid_header = self.headers.get("Mcp-Session-Id")
        if is_initialize:
            entry = self.server.store.create()
            self.server.store.set_default(entry.sid)
        elif sid_header:
            entry = self.server.store.get(sid_header)
            if entry is None:
                self._send_json(404, _jsonrpc_error(-32001, "Unknown session"))
                return
        else:
            # 本地单用户兼容：没有 header 的请求落到 initialize 的 default 会话。
            entry = self.server.store.get_or_create_default()

        with entry.lock:
            try:
                response = dispatch(entry.session, request)
            except Exception:
                traceback.print_exc(file=sys.stderr)
                response = _jsonrpc_error(-32603, "Internal error")

        headers = [("Mcp-Session-Id", entry.sid)]
        if response is None:
            self._send(202, b"", "application/json; charset=utf-8", headers)
            return
        accept = self.headers.get("Accept", "")
        if "text/event-stream" in accept:
            self._send_sse(response, headers)
        else:
            self._send_json(200, response, headers)

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write("ggbpy-mcp-http: " + (fmt % args) + "\n")
        sys.stderr.flush()


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def _display_host(host: str) -> str:
    if host in ("0.0.0.0", "", "::"):
        host = "127.0.0.1"
    if ":" in host and not host.startswith("["):
        host = "[" + host + "]"
    return host


def run_http(host: str = "127.0.0.1", port: int = 8091,
             token: Optional[str] = None, cors_origin: str = "*",
             session_ttl: int = 21600, max_sessions: int = 24) -> int:
    store = SessionStore(max_sessions=max_sessions, ttl=session_ttl)
    server = _Server((host, port), _Handler)
    server.store = store  # type: ignore[attr-defined]
    server.token = token  # type: ignore[attr-defined]
    server.cors_origin = cors_origin  # type: ignore[attr-defined]
    actual_port = server.server_address[1]
    display = _display_host(host)
    print("ggbpy MCP Streamable HTTP listening on http://%s:%d/mcp"
          % (display, actual_port), file=sys.stderr, flush=True)
    print("health: http://%s:%d/healthz" % (display, actual_port),
          file=sys.stderr, flush=True)
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        return 130
    finally:
        server.server_close()
    return 0
