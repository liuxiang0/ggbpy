#!/usr/bin/env python3
"""Agent 基准自检：参考解、候选命令、缺任务、坏输入、数据集与报告。"""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.bench import dataset, load_predictions, run_benchmark, to_markdown  # noqa: E402
from agent.errors import AgentError  # noqa: E402
from agent.eval.tasks import TASKS  # noqa: E402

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


def raises_code(fn, code: str) -> bool:
    try:
        fn()
    except AgentError as exc:
        return exc.code == code
    except Exception:
        return False
    return False


def main() -> int:
    reference = run_benchmark()
    check("参考解 total=50", reference.total == 50, str(reference.total))
    check("参考解 50/50", reference.passed == 50 and reference.failed == 0,
          "%d/%d" % (reference.passed, reference.total))
    check("参考解 mode=reference", reference.mode == "reference", reference.mode)
    check("耗时 p50 <= p95", reference.p50_ms <= reference.p95_ms,
          "%.2f/%.2f" % (reference.p50_ms, reference.p95_ms))
    check("平均命令数 > 0", reference.mean_commands > 0, str(reference.mean_commands))

    predictions = {task["id"]: task["commands"] for task in TASKS}
    candidate = run_benchmark(predictions)
    check("候选参考命令 50/50", candidate.passed == 50 and candidate.mode == "predictions",
          "%d/%d" % (candidate.passed, candidate.total))

    broken = dict(predictions)
    broken["midpoint"] = ["A=(0,0)"]
    bad = run_benchmark(broken)
    bad_row = next(row for row in bad.rows if row.task_id == "midpoint")
    check("坏候选通过 49/50", bad.passed == 49 and bad.failed == 1,
          "%d/%d" % (bad.passed, bad.total))
    check("坏候选标出 midpoint", not bad_row.ok, bad_row.error)

    partial = {key: value for key, value in predictions.items() if key != "midpoint"}
    missing = run_benchmark(partial)
    missing_row = next(row for row in missing.rows if row.task_id == "midpoint")
    check("缺任务按失败计", missing.passed == 49 and missing_row.missing,
          str(missing_row.missing))

    with tempfile.TemporaryDirectory() as tmp:
        unknown = Path(tmp) / "unknown.jsonl"
        unknown.write_text('{"task_id": "not-a-task", "commands": []}\n', encoding="utf-8")
        check("未知 task_id 报 E_BAD_ARGS",
              raises_code(lambda: load_predictions(str(unknown)), "E_BAD_ARGS"))

        malformed = Path(tmp) / "bad.jsonl"
        malformed.write_text('{"task_id": "midpoint", "commands": "A=(0,0)"}\n', encoding="utf-8")
        check("非数组 commands 报 E_BAD_ARGS",
              raises_code(lambda: load_predictions(str(malformed)), "E_BAD_ARGS"))

    data = dataset()
    check("数据集 50 条", data["count"] == 50 and len(data["tasks"]) == 50,
          str(data["count"]))
    check("数据集含题面/检查", all("prompt" in task and "checks" in task
                                   for task in data["tasks"]))

    text = to_markdown(bad)
    check("Markdown 报告含失败任务", "失败任务" in text and "midpoint" in text, "")
    check("报告可 JSON 序列化", isinstance(json.dumps(bad.as_dict(), ensure_ascii=False), str))

    print("\n=== 结果: %d 通过 / %d 失败 ===" % (PASS, FAIL))
    if FAILED:
        print("失败项: " + ", ".join(FAILED))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
