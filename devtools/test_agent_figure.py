#!/usr/bin/env python3
"""Figure-as-Code（.ggc）回归：trace、replay、diff、工具契约。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.errors import AgentError  # noqa: E402
from agent.figure import dumps, parse  # noqa: E402
from agent.schema import TOOL_DEFS  # noqa: E402
from agent.session import AgentSession  # noqa: E402
from agent.tools import call_tool, TOOL_NAMES  # noqa: E402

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
        return exc.code == code, exc.code
    except Exception as exc:  # 防御：非 AgentError 也记录
        return False, exc.__class__.__name__
    return False, "no error"


def main() -> int:
    s = AgentSession()
    s.batch(["A=(0,0)", "B=(4,0)", "C=(0,3)", "t=Polygon[A,B,C]"])
    s.view = (-6.0, 6.0, -4.0, 5.0)
    s.cons.elements["t"].color = "#ff0000"
    s.cons.elements["C"].visible = False

    fig = s.figure()
    check("Figure format=ggc", fig.get("format") == "ggc", str(fig.get("format")))
    check("Figure version=1", fig.get("version") == 1, str(fig.get("version")))
    check("Figure 保留 4 个步骤", len(fig.get("steps", [])) == 4, str(len(fig.get("steps", []))))
    check("Figure 保留视口", fig.get("view") == list(s.view), str(fig.get("view")))
    styles = {st["label"]: st.get("style", {}) for st in fig["steps"]}
    check("Figure 保留颜色", styles["t"].get("color") == "#ff0000", str(styles["t"]))
    check("Figure 保留可见性", styles["C"].get("visible") is False, str(styles["C"]))

    text = dumps(fig)
    parsed = parse(text)
    check("Figure 文本往返相等", parsed["steps"] == fig["steps"]
          and parsed["view"] == fig["view"])

    s2 = AgentSession()
    replayed = s2.replay(text)
    check("replay 重建对象数", replayed["count"] == 4, str(replayed["count"]))
    check("replay digest 一致", s2.inspect()["digest"] == s.inspect()["digest"],
          s2.inspect()["digest"])
    check("replay 恢复视口", replayed["view"] == list(s.view), str(replayed["view"]))
    check("replay 恢复颜色", s2.cons.elements["t"].color == "#ff0000")
    check("replay 恢复隐藏", s2.cons.elements["C"].visible is False)

    exported = s.export("ggc")
    check("export ggc 成功", exported["format"] == "ggc" and exported["data"].startswith("{"))
    s3 = AgentSession()
    loaded = s3.load(exported["data"], "ggc")
    check("load ggc 计数", loaded["count"] == 4 and loaded["format"] == "ggc")
    check("load ggc digest", s3.inspect()["digest"] == s.inspect()["digest"])
    s4 = AgentSession()
    auto = s4.load(exported["data"])
    check("load 自动识别 ggc", auto["format"] == "ggc"
          and s4.inspect()["digest"] == s.inspect()["digest"])

    check("当前 Figure 自 diff 相等", s.diff(fig)["equal"] is True, str(s.diff(fig)))
    s.move("A", 1.0, 1.0)
    moved = s.diff(fig)
    check("move 后 diff 不相等", moved["equal"] is False)
    check("move 后 changed 含 A", any(c["label"] == "A" for c in moved["changed"]),
          str(moved.get("changed"))[:80])

    s.apply("D=(2,2)")
    added = s.diff(fig)
    check("新增对象进入 added", added["added"] == ["D"], str(added["added"]))

    view_fig = parse(fig)
    view_fig["view"] = [-1.0, 1.0, -1.0, 1.0]
    check("view 改变被 diff 发现", s.diff(view_fig)["view_changed"] is True)

    bad_format = dict(fig); bad_format["format"] = "ggk"
    ok, detail = raises_code(lambda: s.replay(bad_format), "E_PARSE")
    check("非法 format 被拒", ok, detail)
    bad_version = dict(fig); bad_version["version"] = 99
    ok, detail = raises_code(lambda: s.replay(bad_version), "E_PARSE")
    check("非法 version 被拒", ok, detail)
    dup = json.loads(text)
    dup["steps"][1]["label"] = dup["steps"][0]["label"]
    ok, detail = raises_code(lambda: parse(dup), "E_PARSE")
    check("重复 label 被拒", ok, detail)

    before = s.inspect()["digest"]
    ok, detail = raises_code(lambda: s.replay(bad_format), "E_PARSE")
    check("replay 失败不改会话", ok and s.inspect()["digest"] == before, detail)

    env_export = call_tool(s, "ggb_export", {"format": "ggc"})
    check("工具 ggb_export(ggc)", env_export.get("ok") is True
          and env_export.get("data", {}).get("format") == "ggc")
    env_replay = call_tool(s2, "ggb_replay", {"data": env_export["data"]["data"]})
    check("工具 ggb_replay", env_replay.get("ok") is True
          and env_replay.get("data", {}).get("count") == s.status()["count"])
    env_diff = call_tool(s2, "ggb_diff", {"other": env_export["data"]["data"]})
    check("工具 ggb_diff 相等", env_diff.get("ok") is True
          and env_diff.get("data", {}).get("equal") is True)
    check("工具清单含 replay/diff", "ggb_replay" in TOOL_NAMES and "ggb_diff" in TOOL_NAMES
          and len(TOOL_DEFS) == 20, str(len(TOOL_DEFS)))

    print("\n=== 结果: %d 通过 / %d 失败 ===" % (PASS, FAIL))
    if FAILED:
        print("失败项: " + ", ".join(FAILED))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
