"""Construction Protocol：把当前 DAG 导出为可重放的步骤序列。"""

from __future__ import annotations

from typing import Any, Dict, List

from kernel.construction import Construction
from .inspect import digest, summary


def _deps(el) -> List[str]:
    return [getattr(d, "label", "") for d in el.deps if getattr(d, "label", "")]


def _style(el) -> Dict[str, Any]:
    return {
        "color": getattr(el, "color", None),
        "visible": bool(getattr(el, "visible", True)),
        "locked": bool(getattr(el, "locked", False)),
        "wire": bool(getattr(el, "wire", False)),
    }


def trace(cons: Construction, include_styles: bool = False) -> Dict[str, Any]:
    steps: List[Dict[str, Any]] = []
    for i, lab in enumerate(cons.order, 1):
        el = cons.elements[lab]
        step: Dict[str, Any] = {
            "index": i,
            "label": el.label,
            "kind": el.kind,
            "free": bool(el.free),
            "defn": el.defn,
            "deps": _deps(el),
        }
        if include_styles:
            step["style"] = _style(el)
        steps.append(step)
    return {
        "version": 1,
        "steps": steps,
        "summary": summary(cons),
        "digest": digest(cons),
    }
