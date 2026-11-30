#!/usr/bin/env python3
"""不变量判卷（ggb_verify）自检。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.errors import AgentError  # noqa: E402
from agent.schema import TOOL_DEFS  # noqa: E402
from agent.sdk import GGBSession  # noqa: E402
from agent.session import AgentSession  # noqa: E402
from agent.tools import call_tool  # noqa: E402
from agent.verify import KINDS, verify_checks  # noqa: E402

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


def raises_code(fn, code: str) -> tuple[bool, str]:
    try:
        fn()
    except AgentError as exc:
        return exc.code == code, "%s: %s" % (exc.code, exc.message)
    except Exception as exc:  # noqa: BLE001
        return False, "%s: %s" % (exc.__class__.__name__, exc)
    return False, "未抛错"


def main() -> int:
    s = AgentSession()
    s.batch([
        "A=(0,0)", "B=(4,0)", "C=(4,3)", "D=(0,3)",
        "M=Midpoint[A,C]", "l=Length[Segment[A,B]]",
        "b=AreParallel[Segment[A,B],Segment[C,D]]",
        "E=(2,0)",
    ])
    checks = [
        {"kind": "exists", "label": "A"},
        {"kind": "value", "label": "l", "expected": 4},
        {"kind": "point", "label": "M", "expected": [2, 1.5]},
        {"kind": "distance", "points": ["A", "B"], "expected": 4},
        {"kind": "angle", "points": ["A", "B", "C"], "expected": 90},
        {"kind": "midpoint", "point": "M", "a": "A", "b": "C"},
        {"kind": "collinear", "points": ["A", "E", "B"]},
        {"kind": "parallel", "a": ["A", "B"], "b": ["C", "D"]},
        {"kind": "perpendicular", "a": ["A", "B"], "b": ["B", "C"]},
        {"kind": "concyclic", "points": ["A", "B", "C", "D"]},
        {"kind": "boolean", "label": "b", "expected": True},
    ]
    result = verify_checks(s.cons, checks)
    check("11 个不变量检查全部通过", result["all_passed"] and result["passed"] == 11,
          str(result["passed"]))
    check("concyclic/parallel/perpendicular 均通过",
          all(x["ok"] for x in result["results"]), str([x for x in result["results"] if not x["ok"]]))

    wrong = verify_checks(s.cons, [{"kind": "value", "label": "l", "expected": 5}])
    check("错误期望值判失败", not wrong["all_passed"] and wrong["failed"] == 1)
    missing = verify_checks(s.cons, [{"kind": "exists", "label": "Z"}])
    check("缺对象判失败（不抛工具错误）",
          not missing["all_passed"] and missing["results"][0]["ok"] is False)
    bad_kind, detail = raises_code(
        lambda: verify_checks(s.cons, [{"kind": "nope"}]), "E_BAD_ARGS")
    check("未知检查类型 E_BAD_ARGS", bad_kind, detail)
    bad_tol, detail = raises_code(
        lambda: verify_checks(s.cons, checks, tol=1.0), "E_BAD_ARGS")
    check("非法 tol E_BAD_ARGS", bad_tol, detail)

    tool_ok = call_tool(s, "ggb_verify", {"checks": checks})
    check("ggb_verify 工具返回 all_passed", tool_ok["ok"] is True
          and tool_ok["data"]["all_passed"] is True)
    tool_bad = call_tool(s, "ggb_verify", {"checks": [{"kind": "value", "label": "l", "expected": 5}]})
    check("ggb_verify 失败仍返回 ok=true + all_passed=false",
          tool_bad["ok"] is True and tool_bad["data"]["all_passed"] is False)

    names = [t["name"] for t in TOOL_DEFS]
    check("工具总数 20 且含 ggb_verify",
          len(names) == 20 and "ggb_verify" in names, str(len(names)))
    check("检查类型齐备", set(KINDS) == {
        "exists", "point", "value", "boolean", "distance", "angle",
        "midpoint", "collinear", "parallel", "perpendicular", "concyclic"})

    sdk = GGBSession()
    sdk.run("A=(0,0)", "B=(4,0)", "l=Length[Segment[A,B]]")
    check("SDK.verify 可用", sdk.verify([{"kind": "value", "label": "l", "expected": 4}])["all_passed"])

    loose = verify_checks(s.cons, [{"kind": "value", "label": "l", "expected": 4.000001}], tol=1e-5)
    strict = verify_checks(s.cons, [{"kind": "value", "label": "l", "expected": 4.000001}], tol=1e-9)
    check("tol 控制松紧", loose["all_passed"] and not strict["all_passed"])
    check("boolean 错误期望判失败",
          not verify_checks(s.cons, [{"kind": "boolean", "label": "b", "expected": False}])["all_passed"])

    print("\n=== 结果: %d 通过 / %d 失败 ===" % (PASS, FAIL))
    if FAILED:
        print("失败项: " + ", ".join(FAILED))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
