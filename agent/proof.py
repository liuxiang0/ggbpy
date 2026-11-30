"""Proof-carrying Geometry：结论 + 可复查的符号证书。

证书不替代 `kernel/prover.py`，而是把它的结论、符号多项式、自由符号、
构造摘要和构造步骤固定成 JSON；`verify_certificate` 在同一构造上重算并比对。
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional

from .errors import AgentError
from .inspect import digest

PROOF_FORMAT = "ggbpy.proof"
PROOF_VERSION = 1
MAX_PROOF_BYTES = 500_000
GOALS = {
    "parallel": (2, 2),
    "perpendicular": (2, 2),
    "collinear": (3, 3),
    "concyclic": (4, 4),
    "congruent": (2, 2),
    "concurrent": (3, 3),
}
STATUS = {True: "proved", False: "disproved", None: "unknown"}


def _labels(goal: Dict[str, Any]) -> List[str]:
    labels = goal.get("labels")
    if not isinstance(labels, (list, tuple)) or not labels:
        raise AgentError("E_BAD_ARGS", "goal.labels 必须是非空数组")
    if not all(isinstance(x, str) and x for x in labels):
        raise AgentError("E_BAD_ARGS", "goal.labels 必须全是标签字符串")
    return list(labels)


def _steps(cons: Any, sg: Any, labels: List[str]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    seen = set()
    for lab in labels:
        el = cons.elements.get(lab)
        if el is None or lab in seen:
            continue
        seen.add(lab)
        item: Dict[str, Any] = {"label": lab, "kind": el.kind, "defn": el.defn}
        if el.kind == "point":
            p = sg.point(lab)
            if p:
                item["symbolic"] = [str(p[0]), str(p[1])]
        elif el.kind in ("segment", "line", "ray", "vector"):
            # 把线类对象的端点/方向引用也放进证书，便于人工复查
            from kernel.prover import _args_of, _cmd_of

            args = _args_of(_cmd_of(el.defn))
            item["refs"] = args
        out.append(item)
    return out


def _normalized(conclusion: Any) -> Optional[str]:
    if conclusion is None:
        return None
    try:
        import sympy

        return str(sympy.expand(conclusion))
    except Exception:  # pragma: no cover - sympy 对极端表达式失败时保留原文
        return str(conclusion)


def build_certificate(cons: Any, kind: str, labels: List[str]) -> Dict[str, Any]:
    if kind not in GOALS:
        raise AgentError("E_BAD_ARGS", "未知证明目标: " + str(kind),
                         hint="可用: " + ", ".join(GOALS))
    if len(labels) != GOALS[kind][0]:
        raise AgentError("E_BAD_ARGS", "%s 需要 %d 个标签" % (kind, GOALS[kind][0]))
    for lab in labels:
        if lab not in cons.elements:
            raise AgentError("E_NOT_FOUND", "对象不存在: " + lab)

    from kernel.prover import SymbolicGeo

    sg = SymbolicGeo(cons)
    try:
        conclusion = sg.conclusion(kind, labels)
        result = sg.prove(kind, labels)
    except Exception as exc:  # 符号化失败转成 unknown，不伪装成 proved
        return {
            "format": PROOF_FORMAT, "version": PROOF_VERSION,
            "goal": {"kind": kind, "labels": labels},
            "status": "unknown", "conclusion": None, "normalized": None,
            "detail": "符号化失败: " + str(exc), "free_symbols": [],
            "nondegenerate": [],
            "construction_digest": digest(cons),
            "steps": _steps(cons, sg, labels),
        }
    free = sorted(str(s) for s in conclusion.free_symbols) if conclusion is not None else []
    return {
        "format": PROOF_FORMAT,
        "version": PROOF_VERSION,
        "goal": {"kind": kind, "labels": labels},
        "status": STATUS.get(result.value, "unknown"),
        "conclusion": None if conclusion is None else str(conclusion),
        "normalized": _normalized(conclusion),
        "detail": result.detail,
        "free_symbols": free,
        "nondegenerate": list(getattr(sg, "ndg", [])),
        "construction_digest": digest(cons),
        "steps": _steps(cons, sg, labels),
    }


def parse_certificate(data: Any) -> Dict[str, Any]:
    if isinstance(data, str):
        if len(data.encode("utf-8")) > MAX_PROOF_BYTES:
            raise AgentError("E_LIMIT", "证书过大")
        try:
            data = json.loads(data)
        except Exception as exc:
            raise AgentError("E_BAD_ARGS", "证书不是合法 JSON: " + str(exc)) from exc
    if not isinstance(data, dict):
        raise AgentError("E_BAD_ARGS", "证书必须是对象或 JSON 文本")
    if data.get("format") != PROOF_FORMAT:
        raise AgentError("E_BAD_ARGS", "不是 ggbpy.proof 证书")
    if data.get("version") != PROOF_VERSION:
        raise AgentError("E_BAD_ARGS", "不支持的证书版本: " + str(data.get("version")))
    goal = data.get("goal")
    if not isinstance(goal, dict) or goal.get("kind") not in GOALS:
        raise AgentError("E_BAD_ARGS", "证书 goal 非法")
    _labels(goal)
    return data


def verify_certificate(cons: Any, data: Any) -> Dict[str, Any]:
    cert = parse_certificate(data)
    kind = cert["goal"]["kind"]
    labels = _labels(cert["goal"])
    if cert.get("construction_digest") != digest(cons):
        return {"ok": False, "reason": "construction changed",
                "expected_digest": cert.get("construction_digest"),
                "actual_digest": digest(cons)}
    recomputed = build_certificate(cons, kind, labels)
    same_status = cert.get("status") == recomputed["status"]
    same_conclusion = cert.get("conclusion") == recomputed["conclusion"]
    ok = bool(same_status and same_conclusion)
    return {
        "ok": ok,
        "matches": ok,
        "reason": "ok" if ok else "certificate does not match construction",
        "status": recomputed["status"],
        "detail": recomputed["detail"],
        "conclusion": recomputed["conclusion"],
    }
