#!/usr/bin/env python3
"""Agent 适配层单测（P0 第一批）。

用法：python3 -B devtools/test_agent.py
覆盖：Session 原子批/试跑/inspect/trace/move/undo/clear、命令目录、
checkpoint/render/export/load、内核 discard_last_history、stdio MCP。
"""
from __future__ import annotations

import base64
import http.client
import importlib.util
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.errors import AgentError  # noqa: E402
from agent.session import AgentSession, MAX_PAYLOAD  # noqa: E402
from kernel.construction import Construction  # noqa: E402

PASS = 0
FAIL = 0
FAILED = []


def check(name, ok, detail=""):
    global PASS, FAIL
    if ok:
        PASS += 1
        print("  OK   " + name + (("  [" + detail + "]") if detail else ""))
    else:
        FAIL += 1
        FAILED.append(name)
        print("  FAIL " + name + "  " + detail)


def raises_code(fn, expected):
    try:
        fn()
    except AgentError as exc:
        return exc.code == expected, exc.code + ":" + exc.message
    except Exception as exc:  # 测试断言：非 AgentError 也要报出
        return False, repr(exc)
    return False, "no error"


print("=== A. Session：apply / 状态 / digest ===")
s = AgentSession()
r = s.apply("A=(1,1)")
check("apply 成功创建 1 个对象", r["state"]["count"] == 1, str(r["state"]["count"]))
check("apply 返回 created=[A]", r["created"] == ["A"], str(r["created"]))
check("digest 稳定且非空", len(r["state"]["digest"]) == 16, r["state"]["digest"])

print("\n=== B. 原子 batch / undo / redo ===")
s = AgentSession()
r = s.batch(["A=(1,1)", "B=(2,2)", "s=Segment[A,B]"], atomic=True)
check("原子 batch 创建 3 个对象", r["state"]["count"] == 3, str(r["state"]["count"]))
check("原子 batch created 含 s", "s" in r["created"], str(r["created"]))
s.undo()
check("batch 整体只占一个撤销步（undo 后回到 0）", s.status()["count"] == 0,
      str(s.status()["count"]))
s.redo()
check("redo 恢复 batch 的 3 个对象", s.status()["count"] == 3, str(s.status()["count"]))

print("\n=== C. 原子失败：回滚 + 撤销栈还原 ===")
s = AgentSession()
ok, detail = raises_code(
    lambda: s.batch(["A=(1,1)", "B=(2,2)", "C=Segment[A,D]"], atomic=True),
    "E_NOT_FOUND",
)
check("失败行返回 E_NOT_FOUND", ok, detail)
check("失败后构造回滚为空", s.status()["count"] == 0, str(s.status()["count"]))
check("失败后撤销栈也还原（0 步）", s.status()["undo_depth"] == 0,
      str(s.status()["undo_depth"]))
r2 = s.apply("D=(3,3)")
check("失败后仍可继续 apply", r2["state"]["count"] == 1, str(r2["state"]["count"]))

print("\n=== D. 非原子 batch（与 /api/batch 一致） ===")
s = AgentSession()
r = s.batch(["A=(1,1)", "B=Bad[D]"], atomic=False)
bad = [x for x in r["results"] if not x["ok"]]
check("非原子模式保留错误行结果", len(bad) == 1 and bad[0]["error"]["code"], str(bad))
check("非原子模式成功行保留", s.status()["count"] == 1, str(s.status()["count"]))

print("\n=== E. validate：试跑不改状态/历史 ===")
s = AgentSession()
s.apply("A=(1,1)")
depth0 = s.status()["undo_depth"]
r = s.validate(["B=(2,2)", "s=Segment[A,B]"])
check("validate 预测 B/s", set(r["created"]) == {"B", "s"}, str(r["created"]))
check("validate 不改变对象数", s.status()["count"] == 1, str(s.status()["count"]))
check("validate 不产生撤销步", s.status()["undo_depth"] == depth0,
      str(s.status()["undo_depth"]))
check("validate 后 B 可正常创建", s.apply("B=(2,2)")["state"]["count"] == 2, "")

print("\n=== F. inspect / trace / move ===")
s = AgentSession()
s.batch(["A=(1,1)", "B=(2,2)", "s=Segment[A,B]"])
r = s.inspect(["A"])
row = r["elements"][0]
check("inspect 点值为 [x,y]", row["value"] == [1.0, 1.0], str(row["value"]))
check("inspect 不含 draw() 的 seg 字段", "seg" not in row, str(sorted(row)))
tr = s.trace()
check("trace 步骤数 = 3", len(tr["steps"]) == 3, str(len(tr["steps"])))
check("trace 线段 deps = [A,B]", tr["steps"][2]["deps"] == ["A", "B"],
      str(tr["steps"][2]["deps"]))
s.move("A", 5, 5)
val = s.inspect(["A"])["elements"][0]["value"]
check("move 后点坐标更新", val == [5.0, 5.0], str(val))
s.undo()
val = s.inspect(["A"])["elements"][0]["value"]
check("undo 后 move 被还原", val == [1.0, 1.0], str(val))

print("\n=== G. clear 安全确认 + 命令目录 ===")
s = AgentSession()
s.apply("A=(1,1)")
ok, detail = raises_code(lambda: s.clear(), "E_BAD_ARGS")
check("clear 缺 confirm 被拒", ok, detail)
check("被拒后对象仍在", s.status()["count"] == 1, str(s.status()["count"]))
s.clear(True)
check("clear(confirm=true) 清空", s.status()["count"] == 0, str(s.status()["count"]))
cat = s.commands(None, 190)
check("命令目录覆盖 190 条", cat["total"] >= 190, str(cat["total"]))
seg = [c for c in cat["commands"] if c["name"] == "segment"]
check("segment 签名可用", bool(seg) and "Segment[" in seg[0]["signature"],
      seg[0]["signature"] if seg else "missing")

print("\n=== H. 内核 discard_last_history ===")
c = Construction()
c.process("A=(1,1)")
check("process 后撤销栈 1 步", len(c._undo) == 1, str(len(c._undo)))
check("discard_last_history 返回 True", c.discard_last_history() is True, "")
check("discard 后撤销栈 0 步", len(c._undo) == 0, str(len(c._undo)))
check("discard 后 undo 返回 False", c.undo() is False, "")


print("\n=== J. checkpoint 保存/恢复/列表 ===")
s = AgentSession()
s.batch(["A=(1,1)", "B=(2,2)", "s=Segment[A,B]"])
cp = s.checkpoint("save", "base")
check("checkpoint save 返回 id", cp["id"] == "base", str(cp.get("id")))
check("checkpoint 记录 3 个对象", cp["checkpoints"][0]["count"] == 3,
      str(cp["checkpoints"]))
s.apply("C=(3,3)")
s.checkpoint("restore", "base")
check("restore 回到 3 个对象", s.status()["count"] == 3, str(s.status()["count"]))
s.undo()
check("restore 本身可 undo", s.status()["count"] == 4, str(s.status()["count"]))
ok, detail = raises_code(lambda: s.checkpoint("restore", "missing"), "E_NOT_FOUND")
check("restore 不存在 id 报 E_NOT_FOUND", ok, detail)
ok, detail = raises_code(lambda: s.checkpoint("save", "bad id"), "E_BAD_ARGS")
check("checkpoint id 含空格被拒", ok, detail)
check("checkpoint list 含 base",
      any(x["id"] == "base" for x in s.checkpoint("list")["checkpoints"]), "")

print("\n=== K. render：2D/3D ===")
s = AgentSession()
s.batch(["A=(1,1)", "B=(4,2)", "s=Segment[A,B]"])
r = s.render()
check("render 默认 SVG", r["format"] == "svg" and "<svg" in r["svg"], r["format"])
v = r["view"]
check("render 默认自动取景含原点/对象",
      v[0] <= 0 <= v[1] and v[2] <= 0 <= v[3] and v[1] >= 4 and v[3] >= 2, str(v))
check("render 默认 axes=x,y", r["axes"] == ["x", "y"] and 'data-axes="x,y"' in r["svg"], str(r["axes"]))
r2 = s.render(view=[-2, 6, -1, 5], width=400, height=300)
check("render 自定义视口/尺寸", r2["view"] == [-2.0, 6.0, -1.0, 5.0]
      and r2["width"] == 400 and r2["height"] == 300, str(r2["view"]))
ok, detail = raises_code(lambda: s.render(view=[1, 1, 0, 2]), "E_BAD_ARGS")
check("render 非法 view 报 E_BAD_ARGS", ok, detail)
s3 = AgentSession()
s3.batch(["A=(1,1,1)", "B=(4,2,2)", "s=Segment[A,B]"])
r3 = s3.render(mode="3d")
check("3D render 成功", r3["mode"] == "3d" and "<svg" in r3["svg"], r3["mode"])
check("3D 默认 axes=x,y,z",
      r3["axes"] == ["x", "y", "z"] and 'data-axes="x,y,z"' in r3["svg"], str(r3["axes"]))
r4 = s3.render(yaw=-0.5)
check("传 yaw 自动推断 3D", r4["mode"] == "3d", r4["mode"])
r5 = s.render(axes=["x"], width=400, height=300)
check("2D 只显示 x 轴", r5["axes"] == ["x"]
      and 'data-axes="x"' in r5["svg"] and ">y</text>" not in r5["svg"], str(r5["axes"]))
r6 = s.render(axes=[], width=400, height=300)
check("2D 关闭坐标系", r6["axes"] == [] and "ggb-axes" not in r6["svg"], str(r6["axes"]))
r7 = s3.render(mode="3d", axes=["x", "z"])
check("3D 隐藏 y 轴保留 x/z", r7["axes"] == ["x", "z"]
      and 'data-axes="x,z"' in r7["svg"] and ">y</text>" not in r7["svg"], str(r7["axes"]))

PNG_BACKEND = bool(importlib.util.find_spec("cairosvg")
                   or shutil.which("convert") or shutil.which("magick"))
if PNG_BACKEND:
    png2 = s.render(fmt="png", width=320, height=200)
    raw2 = base64.b64decode(png2["base64"])
    check("2D PNG 有效（PNG 魔数/尺寸）",
          png2["format"] == "png" and png2["width"] == 320 and png2["height"] == 200
          and raw2.startswith(b"\x89PNG\r\n\x1a\n") and len(raw2) > 1000,
          "bytes=%d" % len(raw2))
    png3 = s3.render(fmt="png", width=320, height=200, mode="3d")
    raw3 = base64.b64decode(png3["base64"])
    check("3D PNG 有效（PNG 魔数）",
          png3["format"] == "png" and raw3.startswith(b"\x89PNG\r\n\x1a\n")
          and len(raw3) > 1000, "bytes=%d" % len(raw3))
else:
    ok, detail = raises_code(lambda: s.render(fmt="png"), "E_UNSUPPORTED")
    check("无 PNG 后端时明确 E_UNSUPPORTED", ok, detail)
    ok, detail = raises_code(lambda: s3.render(fmt="png"), "E_UNSUPPORTED")
    check("无 PNG 后端时 3D 也 E_UNSUPPORTED", ok, detail)

print("\n=== L. export / load ===")
s = AgentSession()
s.batch(["A=(1,1)", "B=(4,2)", "s=Segment[A,B]"])
before_digest = s.status()["digest"]
g = s.export("ggk")
check("export ggk 返回 JSON", g["mimeType"] == "application/json" and g["data"].startswith("{"),
      g["mimeType"])
check("export ggk JSON 可解析", json.loads(g["data"])["order"] == ["A", "B", "s"], "")
b = s.export("ggb")
check("export ggb 返回 XML", b["mimeType"] == "application/xml" and b["data"].startswith("<?xml"),
      b["mimeType"])
ok, detail = raises_code(lambda: s.export("pdf"), "E_BAD_ARGS")
check("export 未知格式被拒", ok, detail)
s.clear(True)
s.load(g["data"])
check("load ggk 恢复对象数", s.status()["count"] == 3, str(s.status()["count"]))
check("load ggk 恢复 digest", s.status()["digest"] == before_digest, s.status()["digest"])
s2 = AgentSession()
r = s2.load(b["data"])
check("load ggb 恢复对象", r["count"] == 3 and r["format"] == "ggb", str(r))
bad_before = s2.status()["digest"]
ok, detail = raises_code(lambda: s2.load('{"format":"ggk","order":["X"],"defns":{}}'), "E_PARSE")
check("load 结构损坏报 E_PARSE", ok, detail)
check("load 失败不改变会话", s2.status()["digest"] == bad_before, "")
ok, detail = raises_code(lambda: s2.load("not-a-file"), "E_PARSE")
check("load 未知格式报 E_PARSE", ok, detail)
ok, detail = raises_code(lambda: s2.load("x" * (MAX_PAYLOAD + 1)), "E_LIMIT")
check("load 超 5MB 报 E_LIMIT", ok, detail)


def _mcp_call(proc, obj):
    proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
    proc.stdin.flush()
    line = proc.stdout.readline()
    if not line:
        raise RuntimeError("MCP server 无响应；stderr=" + proc.stderr.read())
    return json.loads(line)


print("\n=== M. stdio MCP：15 工具 / initialize / tools/call / resources ===")
proc = subprocess.Popen(
    [sys.executable, "-B", "-m", "agent.mcp_server", "--transport", "stdio"],
    cwd=str(ROOT), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
    stderr=subprocess.PIPE, text=True,
)
try:
    init = _mcp_call(proc, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                            "params": {"protocolVersion": "2025-06-18",
                                       "capabilities": {},
                                       "clientInfo": {"name": "test", "version": "0"}}})
    check("MCP initialize 返回 serverInfo", init.get("result", {}).get("serverInfo", {}).get("name")
          == "ggbpy-agent", str(init)[:160])
    proc.stdin.write(json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}) + "\n")
    proc.stdin.flush()
    listed = _mcp_call(proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}})
    names = [t["name"] for t in listed.get("result", {}).get("tools", [])]
    check("MCP tools/list 共 15 个工具", len(names) == 15, str(len(names)))
    check("MCP tools/list 含 4 个 M1 工具", all(n in names for n in (
        "ggb_checkpoint", "ggb_render", "ggb_export", "ggb_load")), str(names))
    called = _mcp_call(proc, {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                              "params": {"name": "ggb_apply",
                                         "arguments": {"command": "A=(1,1)"}}})
    env = called.get("result", {}).get("structuredContent", {})
    check("MCP tools/call 返回 ok", env.get("ok") is True and env.get("state", {}).get("count") == 1,
          str(env)[:160])
    called_cp = _mcp_call(proc, {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                                 "params": {"name": "ggb_checkpoint",
                                            "arguments": {"action": "save", "id": "m1"}}})
    env_cp = called_cp.get("result", {}).get("structuredContent", {})
    check("MCP checkpoint save", env_cp.get("ok") is True
          and env_cp.get("data", {}).get("id") == "m1", str(env_cp)[:160])
    called_render = _mcp_call(proc, {"jsonrpc": "2.0", "id": 5, "method": "tools/call",
                                     "params": {"name": "ggb_render",
                                                "arguments": {"format": "svg",
                                                              "width": 320, "height": 200}}})
    env_render = called_render.get("result", {}).get("structuredContent", {})
    check("MCP render SVG", env_render.get("ok") is True
          and "<svg" in env_render.get("data", {}).get("svg", ""), str(env_render)[:120])
    png_call = _mcp_call(proc, {"jsonrpc": "2.0", "id": 51, "method": "tools/call",
                                "params": {"name": "ggb_render",
                                           "arguments": {"format": "png",
                                                         "width": 160, "height": 100}}})
    png_result = png_call.get("result", {})
    png_content = png_result.get("content", [])
    if PNG_BACKEND:
        check("MCP PNG 走 image content",
              any(item.get("type") == "image" and item.get("mimeType") == "image/png"
                  for item in png_content), str(png_result)[:120])
    else:
        check("无 PNG 后端时 MCP 返回 isError", png_result.get("isError") is True,
              str(png_result)[:120])
    res = _mcp_call(proc, {"jsonrpc": "2.0", "id": 6, "method": "resources/list", "params": {}})
    uris = [x["uri"] for x in res.get("result", {}).get("resources", [])]
    check("MCP resources/list 含 state/render",
          "ggbpy://state" in uris and "ggbpy://render/current.svg" in uris, str(uris))
    read = _mcp_call(proc, {"jsonrpc": "2.0", "id": 7, "method": "resources/read",
                            "params": {"uri": "ggbpy://render/current.svg"}})
    svg_text = read.get("result", {}).get("contents", [{}])[0].get("text", "")
    check("MCP 读取 render resource", svg_text.startswith("<?xml"), svg_text[:40])
finally:
    proc.stdin.close()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:  # 测试收尾：超时强制结束，避免挂住检测
        proc.kill()
        proc.wait(timeout=5)
    err = proc.stderr.read()
    if proc.returncode != 0:
        print("  MCP stderr:\n" + err)

def _start_http(*extra):
    proc = subprocess.Popen(
        [sys.executable, "-B", "-m", "agent.mcp_server", "--transport", "streamable-http",
         "--host", "127.0.0.1", "--port", "0"] + list(extra),
        cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
    )
    port = None
    for _ in range(50):
        line = proc.stderr.readline()
        if not line:
            break
        match = re.search(r"127\.0\.0\.1:(\d+)/mcp", line)
        if match:
            port = int(match.group(1))
            break
    if port is None:
        proc.kill()
        raise RuntimeError("HTTP MCP 未启动：" + proc.stderr.read())
    return proc, port


def _http(port, method, path, payload=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=8)
    body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    merged = {"Content-Type": "application/json", "Accept": "application/json"}
    merged.update(headers or {})
    conn.request(method, path, body=body, headers=merged)
    response = conn.getresponse()
    raw = response.read().decode("utf-8")
    hd = {key.lower(): value for key, value in response.getheaders()}
    status = response.status
    conn.close()
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        data = raw
    return status, hd, data, raw


def _stop(proc):
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)


print("\n=== N. Streamable HTTP MCP ===")
http_proc, http_port = _start_http()
try:
    init_req = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                           "clientInfo": {"name": "http-test", "version": "0"}}}
    status, hd, data, raw = _http(http_port, "POST", "/mcp", init_req)
    sid = hd.get("mcp-session-id")
    check("HTTP initialize 200", status == 200, str(status))
    check("HTTP initialize 返回 serverInfo",
          data.get("result", {}).get("serverInfo", {}).get("name") == "ggbpy-agent", raw[:100])
    check("HTTP 返回 Mcp-Session-Id", bool(sid), str(sid))
    status, hd, data, raw = _http(
        http_port, "POST", "/mcp",
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"Mcp-Session-Id": sid},
    )
    check("HTTP notification 202", status == 202, str(status))
    status, hd, data, raw = _http(
        http_port, "POST", "/mcp",
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        {"Mcp-Session-Id": sid},
    )
    check("HTTP tools/list 15 工具", len(data.get("result", {}).get("tools", [])) == 15, raw[:80])
    status, hd, data, raw = _http(
        http_port, "POST", "/mcp",
        {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
         "params": {"name": "ggb_apply", "arguments": {"command": "A=(1,1)"}}},
        {"Mcp-Session-Id": sid},
    )
    check("HTTP tools/call 返回 ok",
          data.get("result", {}).get("structuredContent", {}).get("state", {}).get("count") == 1,
          raw[:120])
    status, hd, data, raw = _http(
        http_port, "POST", "/mcp",
        {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
         "params": {"name": "ggb_session", "arguments": {}}},
    )
    check("HTTP 无 session header 落到 default",
          data.get("result", {}).get("structuredContent", {}).get("data", {}).get("count") == 1,
          raw[:120])
    status, hd, data, raw = _http(
        http_port, "POST", "/mcp",
        {"jsonrpc": "2.0", "id": 5, "method": "tools/list", "params": {}},
        {"Mcp-Session-Id": sid, "Accept": "text/event-stream"},
    )
    check("HTTP Accept SSE 返回 event-stream",
          status == 200 and "text/event-stream" in hd.get("content-type", ""),
          hd.get("content-type", ""))
    check("HTTP SSE 含 data 事件", raw.startswith("event: message") and "data:" in raw, raw[:60])
    status, hd, data, raw = _http(http_port, "OPTIONS", "/mcp")
    check("HTTP CORS preflight 204", status == 204 and hd.get("access-control-allow-origin") == "*",
          str(status))
    check("HTTP CORS 暴露 Mcp-Session-Id",
          "Mcp-Session-Id" in hd.get("access-control-expose-headers", ""),
          hd.get("access-control-expose-headers", ""))
    status, hd, data, raw = _http(http_port, "GET", "/healthz")
    check("HTTP /healthz ok", status == 200 and data.get("ok") is True, raw[:80])
    status, hd, data, raw = _http(http_port, "GET", "/mcp", headers={"Mcp-Session-Id": sid})
    check("HTTP GET /mcp 405", status == 405, str(status))
    status, hd, data, raw = _http(
        http_port, "POST", "/mcp",
        {"jsonrpc": "2.0", "id": 9, "method": "tools/list", "params": {}},
        {"Mcp-Session-Id": "does-not-exist"},
    )
    check("HTTP 未知会话 404", status == 404, str(status))
    status, hd, data, raw = _http(http_port, "DELETE", "/mcp", headers={"Mcp-Session-Id": sid})
    check("HTTP DELETE 会话 200", status == 200, str(status))
    status, hd, data, raw = _http(
        http_port, "POST", "/mcp",
        {"jsonrpc": "2.0", "id": 10, "method": "tools/list", "params": {}},
        {"Mcp-Session-Id": sid},
    )
    check("HTTP 删除后 404", status == 404, str(status))
finally:
    _stop(http_proc)

print("\n=== O. HTTP Bearer token ===")
token_proc, token_port = _start_http("--token", "secret")
try:
    req = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
           "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                      "clientInfo": {"name": "token-test", "version": "0"}}}
    check("HTTP token 缺失 401",
          _http(token_port, "POST", "/mcp", req)[0] == 401)
    check("HTTP token 错误 401",
          _http(token_port, "POST", "/mcp", req,
                {"Authorization": "Bearer wrong"})[0] == 401)
    check("HTTP token 正确 200",
          _http(token_port, "POST", "/mcp", req,
                {"Authorization": "Bearer secret"})[0] == 200)
finally:
    _stop(token_proc)

print("\n=== 结果: %d 通过 / %d 失败 ===" % (PASS, FAIL))
if FAILED:
    print("失败项: " + ", ".join(FAILED))
sys.exit(0 if FAIL == 0 else 1)
