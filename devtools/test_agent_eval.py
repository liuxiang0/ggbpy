#!/usr/bin/env python3
"""黄金任务评测集自检：20 条任务全过 + 错误期望值必须被判失败。"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.eval.run import evaluate_task, run_all  # noqa: E402
from agent.eval.tasks import TASKS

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


def main() -> int:
    results = run_all()
    check("黄金任务共 20 条", len(results) == 20, str(len(results)))
    for result in results:
        bad = [c for c in result.checks if not c.ok]
        detail = result.error or "; ".join("%s: %s" % (c.label, c.detail) for c in bad)
        check("%s：%s" % (result.task_id, result.title), result.ok, detail)

    broken = dict(TASKS[0])
    broken["id"] = "mutant"
    broken["checks"] = [{"kind": "point", "label": "M", "value": [99, 99]}]
    mutant = evaluate_task(broken)
    check("错误期望值会被判失败", not mutant.ok,
          "unexpected pass" if mutant.ok else "correctly rejected")

    print("\n=== 结果: %d 通过 / %d 失败 ===" % (PASS, FAIL))
    if FAILED:
        print("失败项: " + ", ".join(FAILED))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
