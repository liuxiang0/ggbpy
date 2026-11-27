#!/usr/bin/env python3
"""share/*.ggk 真实数据回归：加载、无错误、往返 digest、MCP 工具渲染。

这 5 个示例是用户放在 share/ 下的真实数据；本测试不修改它们。
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.session import AgentSession  # noqa: E402
from agent.tools import call_tool  # noqa: E402

PASS = 0
FAIL = 0
FAILED: list[str] = []

SAMPLES = {
    "3D_House.ggk": 56,
    "bike.ggk": 79,
    "cat_garden.ggk": 97,
    "ggbpy.ggk": 51,
    "ggbpy1.ggk": 15,
}

# 可视快照：至少出现一种绘图图元，避免“空 SVG 也算通过”
DRAW_TAGS = ("<path", "<polygon", "<polyline", "<circle", "<line", "<ellipse", "<rect")


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  OK   %s%s" % (name, ("  [%s]" % detail) if detail else ""))
    else:
        FAIL += 1
        FAILED.append(name)
        print("  FAIL %s%s" % (name, ("  [%s]" % detail) if detail else ""))


def main() -> int:
    shared = ROOT / "share"
    for filename, expected in SAMPLES.items():
        path = shared / filename
        check("%s 存在" % filename, path.is_file())
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")

        session = AgentSession()
        loaded = call_tool(session, "ggb_load", {"data": text, "format": "ggk"})
        check("%s 通过 ggb_load 载入（%d 对象）" % (filename, expected),
              loaded.get("ok") is True and loaded.get("data", {}).get("count") == expected,
              str(loaded.get("data", {}).get("count")))

        inspected = call_tool(session, "ggb_inspect", {})
        errors = inspected.get("data", {}).get("summary", {}).get("errors")
        check("%s 无错误元素" % filename, errors == [], str(errors))

        exported = call_tool(session, "ggb_export", {"format": "ggk"})
        payload = exported.get("data") or {}
        check("%s 可导出 ggk" % filename,
              exported.get("ok") is True
              and isinstance(payload, dict)
              and payload.get("format") == "ggk"
              and isinstance(payload.get("data"), str),
              str(exported)[:100])

        session2 = AgentSession()
        reloaded = call_tool(session2, "ggb_load",
                             {"data": payload.get("data", ""), "format": "ggk"})
        same = (reloaded.get("ok") is True
                and session.inspect()["digest"] == session2.inspect()["digest"])
        check("%s 往返 digest 一致" % filename, same,
              "%s -> %s" % (session.inspect()["digest"], session2.inspect()["digest"]))

        has3d = any(el["kind"] == "geo3d" for el in session.inspect()["elements"])
        rendered = call_tool(session, "ggb_render",
                             {"format": "svg", "mode": "3d" if has3d else "2d",
                              "width": 640, "height": 400})
        svg = rendered.get("data", {}).get("svg", "")
        check("%s ggb_render 返回 SVG" % filename,
              rendered.get("ok") is True and svg.startswith("<?xml") and "</svg>" in svg,
              "len=%d mode=%s" % (len(svg), "3d" if has3d else "2d"))

        if filename in ("cat_garden.ggk", "3D_House.ggk"):
            check("%s 可视快照含绘图图元" % filename,
                  len(svg) > 1000 and any(tag in svg for tag in DRAW_TAGS),
                  "len=%d" % len(svg))

    print("\n=== 结果: %d 通过 / %d 失败 ===" % (PASS, FAIL))
    if FAILED:
        print("失败项: " + ", ".join(FAILED))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
