#!/usr/bin/env python3
"""Agent 调用契约回归：validate 信封、错误 hint、坏 batch 回滚、修正 batch。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.cookbook import COOKBOOK  # noqa: E402
from agent.session import AgentSession  # noqa: E402
from agent.tools import call_tool  # noqa: E402

PASS = 0
FAIL = 0
FAILED: list[str] = []

BAD = [
    "A = (0, 0)",
    "B = (4, 0)",
    "C = (1, 3)",
    "D = (A + 2*(C - A))/3",
    "E = (C + 2*(B - C))/3",
    "s_AC = Segment[A, C]",
    "s_BC = Segment[B, C]",
    "s_AB = Segment[A, B]",
    "l_DE = Line[D, E]",
    "F = Intersect[l_DE, Line[A, B]]",
]

GOOD = [
    "A = (0, 0)",
    "B = (4, 0)",
    "C = (1, 3)",
    "D = Dilate[C, 2/3, A]",
    "E = Dilate[B, 2/3, C]",
    "s_AC = Segment[A, C]",
    "s_BC = Segment[B, C]",
    "s_AB = Segment[A, B]",
    "l_DE = Line[D, E]",
    "l_AB = Line[A, B]",
    "F = Intersect[l_DE, l_AB]",
]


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
    session = AgentSession()
    validated = call_tool(session, "ggb_validate", {"commands": BAD})
    data = validated.get("data", {})
    results = data.get("results", [])
    check("validate 失败时外层 ok=false", validated.get("ok") is False, str(validated.get("ok")))
    check("validate 错误码 E_VALIDATION",
          validated.get("error", {}).get("code") == "E_VALIDATION",
          str(validated.get("error", {}).get("code")))
    check("validate data.valid=false", data.get("valid") is False, str(data.get("valid")))
    check("失败行号=4", results and results[3].get("no") == 4, str(results[3].get("no") if results else None))
    check("点算术错误码 E_GEOMETRY",
          results[3].get("error", {}).get("code") == "E_GEOMETRY",
          str(results[3].get("error", {}).get("code")))
    check("点算术 hint 指向 Dilate",
          "Dilate" in (results[3].get("error", {}).get("hint") or ""),
          str(results[3].get("error", {}).get("hint")))
    check("缺失点 hint 指向前一行",
          "上一条" in (results[8].get("error", {}).get("hint") or ""),
          str(results[8].get("error", {}).get("hint")))

    failed_batch = call_tool(session, "ggb_batch", {"commands": BAD, "atomic": True})
    check("坏 batch 外层 ok=false", failed_batch.get("ok") is False, str(failed_batch.get("ok")))
    check("坏 batch details.line=4",
          failed_batch.get("error", {}).get("details", {}).get("line") == 4,
          str(failed_batch.get("error", {}).get("details", {}).get("line")))
    check("坏 batch 完全回滚", session.status()["count"] == 0, str(session.status()["count"]))

    good = call_tool(session, "ggb_batch", {"commands": GOOD, "atomic": True})
    check("修正 batch ok=true", good.get("ok") is True, str(good.get("error")))
    created = good.get("data", {}).get("created", [])
    check("修正 batch 创建 D/E/F", all(x in created for x in ("D", "E", "F")), str(created))
    f_value = call_tool(session, "ggb_inspect", {"labels": ["F"]})["data"]["elements"][0]["value"]
    check("F 交点 x=16/3", abs(f_value[0] - 16.0 / 3.0) < 1e-9, str(f_value))
    check("手册含 Dilate 规则", "Dilate" in COOKBOOK and "元组后有多余内容" in COOKBOOK)
    check("手册含坐标轴约定", "axes" in COOKBOOK and "不要 y 轴" in COOKBOOK)
    check("手册含 3D 图元速查（Cube）", "### 3D 图元" in COOKBOOK and "Cube[点, 点]" in COOKBOOK)
    check("手册含全量命令索引", "## 全量命令索引" in COOKBOOK and "Cube[点, 点]" in COOKBOOK)

    print("\n=== 结果: %d 通过 / %d 失败 ===" % (PASS, FAIL))
    if FAILED:
        print("失败项: " + ", ".join(FAILED))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
