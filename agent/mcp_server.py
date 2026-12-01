"""ggbpy Agent MCP 服务（stdio + Streamable HTTP）。

启动：
    python -m agent.mcp_server --transport stdio
    python -m agent.mcp_server --transport streamable-http --port 8091

协议：JSON-RPC 2.0。stdio 一行一条；HTTP 走 ``POST /mcp``，stdout 只写协议，
日志走 stderr。支持 initialize / tools/list / tools/call / resources/list /
resources/read / ping。
"""

from __future__ import annotations

import argparse
import contextlib
import ipaddress
import json
import os
import sys
from typing import Any, Dict, Optional, TextIO

from . import __version__
from .errors import AgentError
from .schema import TOOL_DEFS
from .cookbook import COOKBOOK
from .session import AgentSession
from .tools import call_tool

SERVER_NAME = "ggbpy-agent"
DEFAULT_PROTOCOL = "2025-06-18"
SUPPORTED_PROTOCOLS = ("2024-11-05", "2025-03-26", "2025-06-18")

RESOURCES = [
    {"uri": "ggbpy://state", "name": "当前构造", "mimeType": "application/json",
     "description": "语义 inspect：元素、计数、digest（无 draw() payload）"},
    {"uri": "ggbpy://trace", "name": "Construction Protocol", "mimeType": "application/json",
     "description": "按创建顺序的 label/defn/deps/free 步骤"},
    {"uri": "ggbpy://commands", "name": "命令目录", "mimeType": "application/json",
     "description": "190 条命令的名称/显示名/签名/别名"},
    {"uri": "ggbpy://tools", "name": "MCP 工具 schema", "mimeType": "application/json",
     "description": "tools/list 的同一份静态定义"},
    {"uri": "ggbpy://cookbook", "name": "Agent 构造手册", "mimeType": "text/markdown",
     "description": "推荐流程、语法硬规则、常用模板、渲染/坐标轴约定"},
    {"uri": "ggbpy://render/current.svg", "name": "当前 2D 渲染", "mimeType": "image/svg+xml",
     "description": "当前构造的 SVG 预览（与会话默认视口一致）"},
    {"uri": "ggbpy://figure/current.ggc", "name": "当前 Figure-as-Code", "mimeType": "application/json",
     "description": "可重放/可 diff 的 .ggc 构造文本"},
]


def _ok(req_id: Any, result: Dict[str, Any]) -> Dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _err(req_id: Any, code: int, message: str, data: Any = None) -> Dict[str, Any]:
    error: Dict[str, Any] = {"code": code, "message": message}
    if data is not None:
        error["data"] = data
    return {"jsonrpc": "2.0", "id": req_id, "error": error}


def _read_resource(session: AgentSession, uri: str) -> Dict[str, Any]:
    if uri == "ggbpy://state":
        payload = session.inspect()
    elif uri == "ggbpy://trace":
        payload = session.trace(False)
    elif uri == "ggbpy://commands":
        payload = session.commands(None, 190)
    elif uri == "ggbpy://tools":
        payload = {"tools": TOOL_DEFS}
    elif uri == "ggbpy://cookbook":
        return {
            "contents": [{
                "uri": uri,
                "mimeType": "text/markdown",
                "text": COOKBOOK,
            }]
        }
    elif uri == "ggbpy://render/current.svg":
        rendered = session.render(fmt="svg")
        return {
            "contents": [{
                "uri": uri,
                "mimeType": "image/svg+xml",
                "text": rendered["svg"],
            }]
        }
    elif uri == "ggbpy://figure/current.ggc":
        exported = session.export("ggc")
        return {
            "contents": [{
                "uri": uri,
                "mimeType": "application/json",
                "text": exported["data"],
            }]
        }
    else:
        raise AgentError("E_NOT_FOUND", "未知 resource: " + uri,
                         hint="可用: " + ", ".join(r["uri"] for r in RESOURCES))
    return {
        "contents": [{
            "uri": uri,
            "mimeType": "application/json",
            "text": json.dumps(payload, ensure_ascii=False),
        }]
    }


def dispatch(session: AgentSession, request: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(request, dict):
        return _err(None, -32600, "Invalid Request: 必须是 JSON 对象")
    method = request.get("method")
    req_id = request.get("id")
    params = request.get("params") or {}
    if not isinstance(method, str):
        return _err(req_id, -32600, "Invalid Request: 缺少 method")
    if not isinstance(params, dict):
        return _err(req_id, -32602, "Invalid params: params 必须是对象")

    # 通知没有 id，不返回响应
    if req_id is None:
        if method == "notifications/initialized":
            return None
        if method == "notifications/cancelled":
            return None
        return None

    if method == "initialize":
        requested = params.get("protocolVersion")
        version = requested if requested in SUPPORTED_PROTOCOLS else DEFAULT_PROTOCOL
        return _ok(req_id, {
            "protocolVersion": version,
            "capabilities": {
                "tools": {"listChanged": False},
                "resources": {"subscribe": False, "listChanged": False},
            },
            "serverInfo": {"name": SERVER_NAME, "version": __version__},
            "instructions": "ggbpy 几何工具服务（21 工具）。不确定命令时先调用 ggb_commands（或读 ggbpy://cookbook 的图元速查与全量索引），再 ggb_validate（检查 data.valid），再 ggb_batch(atomic)。3D 立方体用 Cube[点,点]，不要手工拼 8 个顶点/12 条棱；最后 ggb_inspect / ggb_trace / ggb_render；论文配图用 ggb_paper（spec → SVG/PNG + LaTeX）。需要可重放文本时用 ggb_export(ggc) / ggb_replay / ggb_diff。默认 fit=true、显示完整坐标系；用户明确说不要某轴时才传 axes 排除。",
        })
    if method == "ping":
        return _ok(req_id, {})
    if method == "tools/list":
        return _ok(req_id, {"tools": TOOL_DEFS})
    if method == "tools/call":
        name = params.get("name")
        if not isinstance(name, str) or not name:
            return _err(req_id, -32602, "Invalid params: 缺少 tool name")
        envelope = call_tool(session, name, params.get("arguments"))
        content = [{"type": "text", "text": json.dumps(envelope, ensure_ascii=False)}]
        structured = envelope
        data = envelope.get("data") if isinstance(envelope.get("data"), dict) else {}
        if envelope.get("ok") and data.get("format") == "png" and data.get("base64"):
            # 图片走 MCP image content；文本/structuredContent 去掉 base64，避免重复传输。
            slim_data = {k: v for k, v in data.items() if k != "base64"}
            slim = dict(envelope)
            slim["data"] = slim_data
            content = [
                {"type": "text", "text": json.dumps(slim, ensure_ascii=False)},
                {"type": "image", "data": data["base64"], "mimeType": "image/png"},
            ]
            structured = slim
        return _ok(req_id, {
            "content": content,
            "structuredContent": structured,
            "isError": not envelope.get("ok", False),
        })
    if method == "resources/list":
        return _ok(req_id, {"resources": RESOURCES})
    if method == "resources/read":
        uri = params.get("uri")
        if not isinstance(uri, str) or not uri:
            return _err(req_id, -32602, "Invalid params: 缺少 uri")
        try:
            return _ok(req_id, _read_resource(session, uri))
        except AgentError as exc:
            return _err(req_id, -32602, exc.message, exc.to_dict())
    if method == "logging/setLevel":
        return _ok(req_id, {})
    return _err(req_id, -32601, "Method not found: " + method)


def serve_stdio(session: AgentSession, stdin: Optional[TextIO] = None,
                stdout: Optional[TextIO] = None) -> int:
    inp = stdin if stdin is not None else sys.stdin
    out = stdout if stdout is not None else sys.stdout
    for raw in inp:
        raw = raw.strip()
        if not raw:
            continue
        try:
            request = json.loads(raw)
        except json.JSONDecodeError as exc:
            response: Optional[Dict[str, Any]] = _err(None, -32700, "Parse error: " + str(exc))
            request = None
        else:
            # 工具/内核可能 print；stdout 必须只保留协议，统一重定向到 stderr
            with contextlib.redirect_stdout(sys.stderr):
                response = dispatch(session, request)
        if response is not None:
            out.write(json.dumps(response, ensure_ascii=False) + "\n")
            out.flush()
    return 0


def _is_loopback(host: str) -> bool:
    if host in ("localhost", ""):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def main(argv: Optional[list] = None) -> int:
    parser = argparse.ArgumentParser(description="ggbpy Agent MCP server")
    parser.add_argument("--transport", choices=["stdio", "streamable-http"], default="stdio")
    parser.add_argument("--host", default="127.0.0.1",
                        help="HTTP 绑定地址（默认仅本机）")
    parser.add_argument("--port", type=int, default=8091,
                        help="HTTP 端口；0 表示随机端口（默认 8091）")
    parser.add_argument("--token", default=os.environ.get("GGBPY_AGENT_TOKEN"),
                        help="HTTP Bearer token；也可用 GGBPY_AGENT_TOKEN")
    parser.add_argument("--cors-origin", default="*",
                        help="CORS 允许的 Origin（默认 *；浏览器客户端需要）")
    parser.add_argument("--session-ttl", type=int, default=21600,
                        help="HTTP 会话空闲 TTL 秒（默认 6 小时）")
    parser.add_argument("--max-sessions", type=int, default=24,
                        help="HTTP 会话上限（默认 24）")
    parser.add_argument("--version", action="store_true")
    args = parser.parse_args(argv)
    if args.version:
        print(SERVER_NAME + " " + __version__)
        return 0
    if args.port < 0 or args.port > 65535:
        parser.error("--port 必须在 0–65535")
    if args.token == "":
        args.token = None
    if args.transport == "streamable-http":
        if not _is_loopback(args.host) and not args.token:
            parser.error("非回环地址必须设置 --token（或 GGBPY_AGENT_TOKEN）")
        from .http_transport import run_http
        return run_http(
            host=args.host,
            port=args.port,
            token=args.token,
            cors_origin=args.cors_origin,
            session_ttl=args.session_ttl,
            max_sessions=args.max_sessions,
        )
    session = AgentSession()
    try:
        return serve_stdio(session)
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main())
