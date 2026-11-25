#!/usr/bin/env python3
"""Agent 适配层单测（P0 第一批）。

用法：python3 -B devtools/test_agent.py
覆盖：Session 原子批/试跑/inspect/trace/move/undo/clear、命令目录、
内核 discard_last_history、stdio MCP 初始化与 tools/call。
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.errors import AgentError  # noqa: E402
from agent.session import AgentSession  # noqa: E402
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


def _mcp_call(proc, obj):
    proc.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n")
    proc.stdin.flush()
    line = proc.stdout.readline()
    if not line:
        raise RuntimeError("MCP server 无响应；stderr=" + proc.stderr.read())
    return json.loads(line)


print("\n=== I. stdio MCP：initialize / tools/list / tools/call ===")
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
    check("MCP tools/list 含 ggb_apply/ggb_batch", "ggb_apply" in names and "ggb_batch" in names,
          str(names))
    called = _mcp_call(proc, {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                              "params": {"name": "ggb_apply",
                                         "arguments": {"command": "A=(1,1)"}}})
    env = called.get("result", {}).get("structuredContent", {})
    check("MCP tools/call 返回 ok", env.get("ok") is True and env.get("state", {}).get("count") == 1,
          str(env)[:160])
    res = _mcp_call(proc, {"jsonrpc": "2.0", "id": 4, "method": "resources/list", "params": {}})
    uris = [x["uri"] for x in res.get("result", {}).get("resources", [])]
    check("MCP resources/list 含 ggbpy://state", "ggbpy://state" in uris, str(uris))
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

print("\n=== 结果: %d 通过 / %d 失败 ===" % (PASS, FAIL))
if FAILED:
    print("失败项: " + ", ".join(FAILED))
sys.exit(0 if FAIL == 0 else 1)
