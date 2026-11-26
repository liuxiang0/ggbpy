"""黄金任务 runner：在进程内跑参考构造，校验不变量并渲染 SVG。

只依赖 ``AgentSession``，不启动 8090；后续若要把参考 ``commands`` 换成
模型输出，直接给 ``evaluate_task(task, commands=...)`` 传入候选命令即可。
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional, Sequence

from ..errors import AgentError
from ..session import AgentSession
from .tasks import TASKS

DEFAULT_TOL = 1e-9


@dataclass
class CheckResult:
    label: str
    kind: str
    ok: bool
    expected: Any = None
    actual: Any = None
    detail: str = ""


@dataclass
class TaskResult:
    task_id: str
    title: str
    ok: bool
    checks: List[CheckResult] = field(default_factory=list)
    error: str = ""
    digest: str = ""
    svg_chars: int = 0

    def as_dict(self) -> Dict[str, Any]:
        return asdict(self)


def _num(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _close(actual: Any, expected: Any, tol: float) -> bool:
    a, b = _num(actual), _num(expected)
    return a is not None and b is not None and abs(a - b) <= tol


def _check(spec: Dict[str, Any], row: Optional[Dict[str, Any]]) -> CheckResult:
    label = str(spec.get("label", ""))
    kind = str(spec.get("kind", "number"))
    expected = spec.get("value")
    tol = float(spec.get("tol", DEFAULT_TOL))
    if row is None:
        return CheckResult(label, kind, False, expected, None, "对象不存在")
    actual = row.get("value")
    if kind == "point":
        exp = list(expected) if isinstance(expected, (list, tuple)) else []
        act = list(actual) if isinstance(actual, (list, tuple)) else []
        ok = len(exp) == len(act) and len(exp) in (2, 3) and all(
            _close(a, b, tol) for a, b in zip(act, exp)
        )
    elif kind == "number":
        ok = _close(actual, expected, tol)
    elif kind == "boolean":
        ok = isinstance(actual, bool) and isinstance(expected, bool) and actual is expected
    else:
        return CheckResult(label, kind, False, expected, actual, "未知检查类型")
    detail = "" if ok else "expected=%r actual=%r tol=%g" % (expected, actual, tol)
    return CheckResult(label, kind, ok, expected, actual, detail)


def evaluate_task(
    task: Dict[str, Any],
    commands: Optional[Sequence[str]] = None,
) -> TaskResult:
    """跑一条任务；``commands`` 为空时用参考构造，否则用候选命令。"""
    task_id = str(task.get("id", "?"))
    title = str(task.get("title", task_id))
    lines = list(commands if commands is not None else task.get("commands", []))
    session = AgentSession()
    try:
        batch = session.batch(lines, atomic=True)
        results = batch.get("results", [])
        failed = [r for r in results if not r.get("ok")]
        if failed:
            first = failed[0]
            return TaskResult(
                task_id,
                title,
                False,
                error="第 %s 条失败: %s" % (first.get("no"), first.get("message", "")),
            )

        data = session.inspect()
        rows = {row["label"]: row for row in data.get("elements", [])}
        checks = [_check(spec, rows.get(str(spec.get("label", ""))))
                  for spec in task.get("checks", [])]
        ok = all(c.ok for c in checks)
        svg_chars = 0
        if ok and task.get("render"):
            mode = task["render"] if task["render"] in ("2d", "3d") else None
            svg = session.render("svg", mode=mode)
            text = svg.get("svg", "")
            svg_chars = len(text)
            if not text.startswith("<?xml") and "<svg" not in text:
                return TaskResult(task_id, title, False, checks, "渲染结果不是 SVG")
        return TaskResult(
            task_id, title, ok, checks, "", data.get("digest", ""), svg_chars
        )
    except AgentError as exc:
        return TaskResult(task_id, title, False, error="%s: %s" % (exc.code, exc.message))
    except Exception as exc:  # pragma: no cover - 防御 runner 自身异常
        return TaskResult(task_id, title, False, error="%s: %s" % (type(exc).__name__, exc))


def run_all(tasks: Optional[Sequence[Dict[str, Any]]] = None) -> List[TaskResult]:
    return [evaluate_task(task) for task in (tasks if tasks is not None else TASKS)]


def _summary(results: Sequence[TaskResult]) -> Dict[str, Any]:
    passed = sum(1 for r in results if r.ok)
    return {
        "total": len(results),
        "passed": passed,
        "failed": len(results) - passed,
        "results": [r.as_dict() for r in results],
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="ggbpy Agent 黄金任务 runner")
    parser.add_argument("--json", action="store_true", help="输出 JSON")
    parser.add_argument("--task", action="append", default=[], help="只跑指定 id（可多次）")
    args = parser.parse_args(argv)

    selected = TASKS
    if args.task:
        wanted = set(args.task)
        selected = [t for t in TASKS if t["id"] in wanted]
        missing = wanted - {t["id"] for t in selected}
        if missing:
            parser.error("未知任务: " + ", ".join(sorted(missing)))

    results = run_all(selected)
    summary = _summary(results)
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        for r in results:
            mark = "OK  " if r.ok else "FAIL"
            print("%s %-24s %s" % (mark, r.task_id, r.title))
            if not r.ok:
                print("     " + (r.error or "; ".join(
                    "%s: %s" % (c.label, c.detail) for c in r.checks if not c.ok
                )))
        print("\n=== 黄金任务: %d/%d 通过 ===" % (summary["passed"], summary["total"]))
    return 0 if summary["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
