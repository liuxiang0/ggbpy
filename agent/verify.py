"""几何不变量校验：给 Agent/判卷器一组可机检的几何事实。

检查项是数据，不是自然语言：
- exists / point / value / boolean
- distance / angle / midpoint
- collinear / parallel / perpendicular / concyclic

所有坐标/数值检查都带容差；缺对象时返回“该检查失败”，不抛工具错误。
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .errors import AgentError

DEFAULT_TOL = 1e-7
MAX_CHECKS = 100
KINDS = (
    "exists", "point", "value", "boolean",
    "distance", "angle", "midpoint",
    "collinear", "parallel", "perpendicular", "concyclic",
)


def _label(check: Dict[str, Any], key: str) -> str:
    value = check.get(key)
    if not isinstance(value, str) or not value:
        raise AgentError("E_BAD_ARGS", "检查项 %s 必须是非空字符串" % key)
    return value


def _labels(check: Dict[str, Any], key: str, minimum: int = 2) -> List[str]:
    value = check.get(key)
    if not isinstance(value, (list, tuple)) or len(value) < minimum:
        raise AgentError("E_BAD_ARGS", "检查项 %s 至少需要 %d 个标签" % (key, minimum))
    if not all(isinstance(x, str) and x for x in value):
        raise AgentError("E_BAD_ARGS", "检查项 %s 必须全是标签字符串" % key)
    return list(value)


def _number(check: Dict[str, Any], key: str) -> float:
    value = check.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AgentError("E_BAD_ARGS", "检查项 %s 必须是数字" % key)
    return float(value)


def _point(cons: Any, label: str) -> Tuple[float, float, Optional[float]]:
    el = cons.elements.get(label)
    if el is None:
        raise KeyError("对象不存在: " + label)
    if el.kind != "point":
        raise ValueError("对象不是点: " + label)
    return (float(el.x), float(el.y), None if el.z is None else float(el.z))


def _vec(a: Tuple[float, float, Optional[float]],
         b: Tuple[float, float, Optional[float]]) -> Tuple[float, float, float]:
    az = 0.0 if a[2] is None else a[2]
    bz = 0.0 if b[2] is None else b[2]
    return (b[0] - a[0], b[1] - a[1], bz - az)


def _norm(v: Tuple[float, float, float]) -> float:
    return math.sqrt(v[0] * v[0] + v[1] * v[1] + v[2] * v[2])


def _cross(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> Tuple[float, float, float]:
    return (a[1] * b[2] - a[2] * b[1],
            a[2] * b[0] - a[0] * b[2],
            a[0] * b[1] - a[1] * b[0])


def _dot(a: Tuple[float, float, float], b: Tuple[float, float, float]) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def _distance(a: Tuple[float, float, Optional[float]],
              b: Tuple[float, float, Optional[float]]) -> float:
    return _norm(_vec(a, b))


def _circle_center(p1, p2, p3) -> Optional[Tuple[float, float, float]]:
    (x1, y1, _), (x2, y2, _), (x3, y3, _) = p1, p2, p3
    d = 2.0 * (x1 * (y2 - y3) + x2 * (y3 - y1) + x3 * (y1 - y2))
    if abs(d) <= 1e-12:
        return None
    s1, s2, s3 = x1 * x1 + y1 * y1, x2 * x2 + y2 * y2, x3 * x3 + y3 * y3
    ux = (s1 * (y2 - y3) + s2 * (y3 - y1) + s3 * (y1 - y2)) / d
    uy = (s1 * (x3 - x2) + s2 * (x1 - x3) + s3 * (x2 - x1)) / d
    return (ux, uy, math.hypot(x1 - ux, y1 - uy))


def _compare(actual: float, expected: float, tol: float) -> bool:
    return abs(actual - expected) <= tol * max(1.0, abs(expected), abs(actual))


def _run_check(cons: Any, check: Dict[str, Any], tol: float) -> Dict[str, Any]:
    kind = check.get("kind")
    if kind not in KINDS:
        raise AgentError("E_BAD_ARGS", "未知检查类型: %s" % kind,
                         hint="可用类型: " + ", ".join(KINDS))
    result: Dict[str, Any] = {"kind": kind, "expected": check.get("expected")}
    try:
        if kind == "exists":
            label = _label(check, "label")
            result["ok"] = label in cons.elements
            result["actual"] = label in cons.elements
        elif kind == "point":
            label = _label(check, "label")
            p = _point(cons, label)
            exp = check.get("expected")
            if not isinstance(exp, (list, tuple)) or len(exp) not in (2, 3):
                raise AgentError("E_BAD_ARGS", "point.expected 必须是 [x,y] 或 [x,y,z]")
            actual = [p[0], p[1]] + ([p[2]] if p[2] is not None else [])
            ok = len(actual) == len(exp)
            if ok:
                ok = all(_compare(float(a), float(e), tol) for a, e in zip(actual, exp))
            result.update(ok=ok, actual=actual)
        elif kind == "value":
            label = _label(check, "label")
            el = cons.elements.get(label)
            if el is None:
                raise KeyError("对象不存在: " + label)
            actual = float(el.value)
            expected = _number(check, "expected")
            result.update(ok=_compare(actual, expected, tol), actual=actual)
        elif kind == "boolean":
            label = _label(check, "label")
            el = cons.elements.get(label)
            if el is None:
                raise KeyError("对象不存在: " + label)
            actual = bool(el.value)
            expected = check.get("expected")
            if not isinstance(expected, bool):
                raise AgentError("E_BAD_ARGS", "boolean.expected 必须是 true/false")
            result.update(ok=actual is expected, actual=actual)
        elif kind == "distance":
            a, b = _labels(check, "points", 2)[:2]
            actual = _distance(_point(cons, a), _point(cons, b))
            expected = _number(check, "expected")
            result.update(ok=_compare(actual, expected, tol), actual=actual)
        elif kind == "angle":
            a, b, c = _labels(check, "points", 3)[:3]
            pa, pb, pc = _point(cons, a), _point(cons, b), _point(cons, c)
            va, vc = _vec(pb, pa), _vec(pb, pc)
            la, lc = _norm(va), _norm(vc)
            if la <= 1e-12 or lc <= 1e-12:
                raise ValueError("角度检查遇到重合点")
            cos = max(-1.0, min(1.0, _dot(va, vc) / (la * lc)))
            actual = math.degrees(math.acos(cos))
            expected = _number(check, "expected")
            result.update(ok=_compare(actual, expected, tol), actual=actual)
        elif kind == "midpoint":
            m, a, b = _label(check, "point"), _label(check, "a"), _label(check, "b")
            pa, pb = _point(cons, a), _point(cons, b)
            pm = _point(cons, m)
            expected = ((pa[0] + pb[0]) / 2.0, (pa[1] + pb[1]) / 2.0)
            ok = _compare(pm[0], expected[0], tol) and _compare(pm[1], expected[1], tol)
            result.update(ok=ok, actual=[pm[0], pm[1]])
        elif kind == "collinear":
            labels = _labels(check, "points", 3)
            ps = [_point(cons, label) for label in labels]
            ok = True
            for i in range(1, len(ps) - 1):
                va = _vec(ps[0], ps[i])
                vb = _vec(ps[0], ps[i + 1])
                if _norm(_cross(va, vb)) > tol * max(1.0, _norm(va) * _norm(vb)):
                    ok = False
                    break
            result["ok"] = ok
        elif kind in ("parallel", "perpendicular"):
            a = _labels(check, "a", 2)[:2]
            b = _labels(check, "b", 2)[:2]
            va = _vec(_point(cons, a[0]), _point(cons, a[1]))
            vb = _vec(_point(cons, b[0]), _point(cons, b[1]))
            if _norm(va) <= 1e-12 or _norm(vb) <= 1e-12:
                raise ValueError("方向向量退化")
            if kind == "parallel":
                ok = _norm(_cross(va, vb)) <= tol * max(1.0, _norm(va) * _norm(vb))
            else:
                ok = abs(_dot(va, vb)) <= tol * max(1.0, _norm(va) * _norm(vb))
            result["ok"] = ok
        elif kind == "concyclic":
            labels = _labels(check, "points", 4)[:4]
            ps = [_point(cons, label) for label in labels]
            circle = _circle_center(ps[0], ps[1], ps[2])
            if circle is None:
                result["ok"] = False
            else:
                cx, cy, r = circle
                rr = math.hypot(ps[3][0] - cx, ps[3][1] - cy)
                result["ok"] = abs(rr - r) <= tol * max(1.0, r)
        else:  # pragma: no cover - KINDS 已覆盖
            raise AgentError("E_BAD_ARGS", "未实现的检查类型: " + kind)
    except (KeyError, ValueError) as exc:
        result.update(ok=False, detail=str(exc))
    return result


def verify_checks(cons: Any, checks: Any, tol: float = DEFAULT_TOL) -> Dict[str, Any]:
    if not isinstance(checks, (list, tuple)) or not checks:
        raise AgentError("E_BAD_ARGS", "checks 必须是非空数组")
    if len(checks) > MAX_CHECKS:
        raise AgentError("E_LIMIT", "检查项过多（%d > %d）" % (len(checks), MAX_CHECKS))
    if isinstance(tol, bool) or not isinstance(tol, (int, float)):
        raise AgentError("E_BAD_ARGS", "tol 必须是数字")
    tol = float(tol)
    if not (1e-12 <= tol <= 1e-2):
        raise AgentError("E_BAD_ARGS", "tol 必须在 [1e-12, 1e-2]")
    results = []
    for check in checks:
        if not isinstance(check, dict):
            raise AgentError("E_BAD_ARGS", "每个检查项必须是对象")
        results.append(_run_check(cons, check, tol))
    passed = sum(1 for item in results if item.get("ok"))
    return {
        "all_passed": passed == len(results),
        "passed": passed,
        "failed": len(results) - passed,
        "total": len(results),
        "tolerance": tol,
        "results": results,
    }
