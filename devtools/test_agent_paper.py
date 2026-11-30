#!/usr/bin/env python3
"""论文配图流水线：spec → SVG/PNG + LaTeX/Markdown。"""

from __future__ import annotations

import base64
import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.paper import build, save  # noqa: E402
from agent.sdk import GGBSession  # noqa: E402
from agent.session import AgentSession  # noqa: E402
from agent.tools import TOOL_NAMES, call_tool  # noqa: E402

PASS = 0
FAIL = 0
FAILED: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  OK   %s%s" % (name, ("  [%s]" % detail) if detail else ""))
    else:
        FAIL += 1
        FAILED.append(name)
        print("  FAIL %s%s" % (name, ("  [%s]" % detail) if detail else ""))


def raises_code(fn, code: str):
    try:
        fn()
        return False, "no error"
    except Exception as exc:  # noqa: BLE001
        got = getattr(exc, "code", None) or getattr(exc, "message", "")
        return code in str(got), str(exc)


SPEC = {
    "commands": ["A=(0,0)", "B=(4,0)", "C=(0,3)", "t=Polygon[A,B,C]",
                 "f(x)=x^2/8"],
    "title": "三角形与函数",
    "caption": "图 1：三角形 ABC 与函数 f(x)=x^2/8 的示意图。",
    "width": 640,
    "height": 420,
}


def main() -> int:
    result = build(SPEC, fmt="svg")
    svg = result["svg"]
    check("SVG 返回", result["format"] == "svg" and svg.startswith("<?xml"), str(result["format"]))
    check("标题写入 SVG", "三角形与函数" in svg)
    check("图注写入 SVG", "图 1" in svg)
    check("画布扩展（标题/图注边距）", result["width"] > 640 and result["height"] > 420,
          "%dx%d" % (result["width"], result["height"]))
    check("LaTeX 片段含 includegraphics", "\\includegraphics" in result["latex"])
    check("LaTeX 片段含 caption", "\\caption{" in result["latex"])
    check("Markdown 片段", result["markdown"].startswith("!["))

    png = build(SPEC, fmt="png")
    raw = base64.b64decode(png["base64"])
    check("PNG 有效", png["format"] == "png" and raw.startswith(b"\x89PNG\r\n\x1a\n"),
          "bytes=%d" % len(raw))

    # 3D
    spec3d = dict(SPEC, commands=["A=(0,0,0)", "B=(4,0,0)", "C=(0,3,2)", "t=Polygon[A,B,C]"],
                  mode="3d", title="3D 配图")
    r3d = build(spec3d, fmt="svg")
    check("3D 配图", r3d["format"] == "svg" and "3D 配图" in r3d["svg"])

    # 只显示 x 轴
    spec_axes = dict(SPEC, axes=["x"])
    ra = build(spec_axes, fmt="svg")
    check("axes 透传", 'data-axes="x"' in ra["svg"], ra["svg"][:120])

    # 非法 spec
    ok, detail = raises_code(lambda: build({"commands": []}), "E_BAD_ARGS")
    check("空 commands 被拒", ok, detail)
    ok, detail = raises_code(lambda: build(dict(SPEC, width=50)), "E_BAD_ARGS")
    check("非法 width 被拒", ok, detail)
    ok, detail = raises_code(lambda: build(dict(SPEC, view=[1, 2, 3])), "E_BAD_ARGS")
    check("非法 view 被拒", ok, detail)
    ok, detail = raises_code(lambda: build(dict(SPEC, mode="4d")), "E_BAD_ARGS")
    check("非法 mode 被拒", ok, detail)
    ok, detail = raises_code(lambda: build(dict(SPEC, unexpected=1)), "E_BAD_ARGS")
    check("未知 spec 字段被拒", ok, detail)

    # 命令失败：不污染当前会话
    session = AgentSession()
    session.apply("P=(1,1)")
    ok, detail = raises_code(lambda: build({"commands": ["Q=Segment[P,Z]"]}, session=session),
                             "E_NOT_FOUND")
    check("构造失败返回错误", ok, detail)
    check("构造失败不改会话", session.inspect()["summary"]["count"] == 1,
          str(session.inspect()["summary"]["count"]))

    # MCP 工具
    tool = call_tool(AgentSession(), "ggb_paper",
                     {"spec": SPEC, "format": "svg", "filename": "demo"})
    check("ggb_paper 工具 SVG", tool.get("ok") is True
          and "三角形与函数" in tool.get("data", {}).get("svg", ""), str(tool)[:100])
    tool_png = call_tool(AgentSession(), "ggb_paper", {"spec": SPEC, "format": "png"})
    raw_tool = base64.b64decode(tool_png.get("data", {}).get("base64", ""))
    check("ggb_paper 工具 PNG", tool_png.get("ok") is True
          and raw_tool.startswith(b"\x89PNG\r\n\x1a\n"), str(tool_png)[:100])
    check("工具总数 21", len(TOOL_NAMES) == 21, str(len(TOOL_NAMES)))

    # SDK
    sdk = GGBSession()
    sdk_result = sdk.paper(SPEC, fmt="svg")
    check("SDK paper()", sdk_result["format"] == "svg" and sdk.count == 5, str(sdk.count))

    # CLI 写文件
    with tempfile.TemporaryDirectory() as td:
        spec_path = Path(td) / "spec.json"
        out_path = Path(td) / "figure.svg"
        spec_path.write_text(json.dumps(SPEC, ensure_ascii=False), encoding="utf-8")
        proc = subprocess.run([sys.executable, "-B", "-m", "agent.paper", str(spec_path),
                               "-o", str(out_path)], cwd=str(ROOT),
                              capture_output=True, text=True, timeout=60)
        check("CLI 生成 SVG", proc.returncode == 0 and out_path.is_file()
              and "三角形与函数" in out_path.read_text(encoding="utf-8"),
              (proc.stderr or proc.stdout)[-120:])
        check("CLI 打印 LaTeX", "\\includegraphics" in proc.stdout)

    # 标题转义 + 长图注换行
    escaped = build(dict(SPEC, title="A < B & C", caption="长图注 " * 60), fmt="svg")
    check("标题 HTML 转义", "A &lt; B &amp; C" in escaped["svg"]
          and "A < B & C" not in escaped["svg"])
    check("长图注换行", escaped["svg"].count('font-size="13"') > 1,
          str(escaped["svg"].count('font-size="13"')))

    print("\n=== 结果: %d 通过 / %d 失败 ===" % (PASS, FAIL))
    if FAILED:
        print("失败项: " + ", ".join(FAILED))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
