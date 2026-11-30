"""Agent 基准：50 条黄金任务的参考解 vs 外部候选命令。

用法：
    python3 -m agent.bench                       # 参考解基线
    python3 -m agent.bench --predictions p.jsonl # 候选命令评测
    python3 -m agent.bench --json --out report.json
    python3 -m agent.bench --export-dataset dataset.json

predictions 每行一个对象：{"task_id": "midpoint", "commands": ["A=(0,0)", ...]}
也接受 JSON 数组或 {"predictions": [...]}。缺任务按失败计，未知 id 直接报错。
"""

from __future__ import annotations

import argparse
import json
import math
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

from .errors import AgentError
from .eval.run import evaluate_task
from .eval.tasks import TASKS

SUITE = "ggbpy-golden-50"
DATASET_FORMAT = "ggbpy.golden"
DATASET_VERSION = 1


@dataclass
class BenchRow:
    task_id: str
    title: str
    ok: bool
    ms: float
    commands: int
    checks_total: int
    checks_passed: int
    missing: bool = False
    error: str = ""
    digest: str = ""
    svg_chars: int = 0


@dataclass
class BenchReport:
    suite: str
    mode: str
    total: int
    passed: int
    failed: int
    pass_rate: float
    p50_ms: float
    p95_ms: float
    mean_commands: float
    rows: List[BenchRow]

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _percentile(values: Sequence[float], q: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil(q * len(ordered)) - 1))
    return ordered[idx]


def load_predictions(path: str) -> Dict[str, List[str]]:
    text = Path(path).read_text(encoding="utf-8")
    stripped = text.lstrip()
    if not stripped:
        data: Any = []
    elif stripped.startswith("["):
        data = json.loads(text)
    elif stripped.startswith("{"):
        obj = json.loads(text)
        data = obj.get("predictions", [obj])
    else:
        data = [json.loads(line) for line in text.splitlines() if line.strip()]
    if not isinstance(data, list):
        raise AgentError("E_BAD_ARGS", "predictions 必须是 JSON 数组或 JSONL")

    known = {task["id"] for task in TASKS}
    result: Dict[str, List[str]] = {}
    for item in data:
        if not isinstance(item, dict):
            raise AgentError("E_BAD_ARGS", "predictions 每项必须是对象")
        task_id = item.get("task_id")
        commands = item.get("commands")
        if not isinstance(task_id, str) or not task_id:
            raise AgentError("E_BAD_ARGS", "predictions 缺少 task_id")
        if task_id not in known:
            raise AgentError("E_BAD_ARGS", "未知 task_id: " + task_id)
        if task_id in result:
            raise AgentError("E_BAD_ARGS", "重复 task_id: " + task_id)
        if not isinstance(commands, list) or not all(isinstance(c, str) for c in commands):
            raise AgentError("E_BAD_ARGS", "commands 必须是字符串数组: " + task_id)
        result[task_id] = commands
    return result


def _row(task: Dict[str, Any], commands: List[str], missing: bool) -> BenchRow:
    start = time.perf_counter()
    evaluated = evaluate_task(task, commands)
    ms = (time.perf_counter() - start) * 1000
    checks_total = len(evaluated.checks)
    checks_passed = sum(1 for check in evaluated.checks if check.ok)
    error = "缺少预测" if missing else evaluated.error
    return BenchRow(
        task_id=evaluated.task_id,
        title=evaluated.title,
        ok=evaluated.ok and not missing,
        ms=round(ms, 2),
        commands=len(commands),
        checks_total=checks_total,
        checks_passed=checks_passed,
        missing=missing,
        error=error,
        digest=evaluated.digest,
        svg_chars=evaluated.svg_chars,
    )


def run_benchmark(predictions: Optional[Dict[str, List[str]]] = None) -> BenchReport:
    mode = "reference" if predictions is None else "predictions"
    rows: List[BenchRow] = []
    for task in TASKS:
        missing = predictions is not None and task["id"] not in predictions
        commands = list(task.get("commands", [])) if predictions is None else list(predictions.get(task["id"], []))
        row = _row(task, commands, missing)
        rows.append(row)

    passed = sum(1 for row in rows if row.ok)
    elapsed = [row.ms for row in rows]
    return BenchReport(
        suite=SUITE,
        mode=mode,
        total=len(rows),
        passed=passed,
        failed=len(rows) - passed,
        pass_rate=round(passed / len(rows), 4) if rows else 0.0,
        p50_ms=round(_percentile(elapsed, 0.50), 4),
        p95_ms=round(_percentile(elapsed, 0.95), 4),
        mean_commands=round(sum(row.commands for row in rows) / len(rows), 2) if rows else 0.0,
        rows=rows,
    )


def dataset() -> Dict[str, Any]:
    return {
        "format": DATASET_FORMAT,
        "version": DATASET_VERSION,
        "suite": SUITE,
        "count": len(TASKS),
        "tasks": TASKS,
    }


def to_markdown(report: BenchReport) -> str:
    lines = [
        "# ggbpy Agent 基准",
        "",
        "- 套件：`%s`" % report.suite,
        "- 模式：`%s`" % report.mode,
        "- 通过：**%d/%d**（%.1f%%）" % (report.passed, report.total, report.pass_rate * 100),
        "- 耗时：p50 %.1f ms，p95 %.1f ms" % (report.p50_ms, report.p95_ms),
        "- 平均命令数：%.2f" % report.mean_commands,
        "",
    ]
    failed = [row for row in report.rows if not row.ok]
    if not failed:
        lines.append("全部通过。")
        return "\n".join(lines) + "\n"
    lines.extend(["## 失败任务", "", "| task | 原因 |", "|---|---|"])
    for row in failed:
        reason = row.error or "未通过（无错误文本）"
        lines.append("| `%s` | %s |" % (row.task_id, reason.replace("|", "\\|")))
    return "\n".join(lines) + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="ggbpy Agent 基准（黄金任务 50 条）")
    parser.add_argument("--predictions", help="候选命令 JSONL/JSON；省略则跑参考解")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--out", help="写入文件（JSON 或 Markdown 由 --json 决定）")
    parser.add_argument("--export-dataset", metavar="FILE", help="导出数据集 JSON 后退出")
    args = parser.parse_args(argv)

    if args.export_dataset:
        Path(args.export_dataset).write_text(
            json.dumps(dataset(), ensure_ascii=False, indent=2), encoding="utf-8"
        )
        return 0

    predictions = load_predictions(args.predictions) if args.predictions else None
    report = run_benchmark(predictions)
    text = json.dumps(report.as_dict(), ensure_ascii=False, indent=2) if args.json else to_markdown(report)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
    else:
        print(text, end="" if text.endswith("\n") else "\n")
    return 0 if report.failed == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
