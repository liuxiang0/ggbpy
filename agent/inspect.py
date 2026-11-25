"""语义 inspect：给 Agent 的结构化视图，不返回前端 draw() payload。"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Dict, Iterable, List, Optional, Sequence

from kernel.construction import Construction
from kernel.elements import GeoElement
from .errors import AgentError

BASE_FIELDS = ("label", "kind", "free", "error")
VALUE_FIELDS = ("defn", "deps", "value", "style")
DEFAULT_INCLUDE = ("defn", "deps", "value", "style")


def digest(cons: Construction) -> str:
    """构造摘要：只看标签+defn，顺序稳定，便于跨调用比对。"""
    raw = "\n".join(
        "%s\t%s" % (lab, cons.elements[lab].defn) for lab in cons.order
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def _dep_labels(el: GeoElement) -> List[str]:
    out: List[str] = []
    for dep in el.deps:
        lab = getattr(dep, "label", "")
        if lab:
            out.append(lab)
    return out


def _value_of(el: GeoElement) -> Any:
    kind = el.kind
    if kind == "point":
        z = getattr(el, "z", None)
        if z is None:
            return [float(el.x), float(el.y)]
        return [float(el.x), float(el.y), float(z)]
    if kind == "complex":
        return [float(getattr(el, "re", 0.0)), float(getattr(el, "im", 0.0))]
    if kind == "vector":
        return [float(getattr(el, "dx", 0.0)), float(getattr(el, "dy", 0.0))]
    if kind in ("number", "boolean"):
        value = getattr(el, "value", None)
        if isinstance(value, (int, float, bool)):
            return value
        return None
    if kind == "text":
        return getattr(el, "text", None)
    # 列表/表格等：只暴露简单值，复杂对象退回标签引用，避免 payload 爆炸
    value = getattr(el, "value", None)
    if isinstance(value, (int, float, bool, str)) or value is None:
        return value
    if isinstance(value, (list, tuple)):
        return [getattr(v, "label", v) if not isinstance(v, (int, float, bool, str)) else v
                for v in value]
    return None


def _style_of(el: GeoElement) -> Dict[str, Any]:
    return {
        "color": getattr(el, "color", None),
        "visible": bool(getattr(el, "visible", True)),
        "locked": bool(getattr(el, "locked", False)),
        "wire": bool(getattr(el, "wire", False)),
    }


def _row(el: GeoElement, include: Sequence[str]) -> Dict[str, Any]:
    row: Dict[str, Any] = {
        "label": el.label,
        "kind": el.kind,
        "free": bool(el.free),
        "error": el.error,
    }
    if "defn" in include:
        row["defn"] = el.defn
    if "deps" in include:
        row["deps"] = _dep_labels(el)
    if "value" in include:
        row["value"] = _value_of(el)
    if "style" in include:
        row["style"] = _style_of(el)
    return row


def summary(cons: Construction) -> Dict[str, Any]:
    kinds: Dict[str, int] = {}
    errors: List[str] = []
    for lab in cons.order:
        el = cons.elements[lab]
        kinds[el.kind] = kinds.get(el.kind, 0) + 1
        if el.error:
            errors.append(lab)
    return {
        "count": len(cons.order),
        "free": sum(1 for lab in cons.order if cons.elements[lab].free),
        "derived": sum(1 for lab in cons.order if not cons.elements[lab].free),
        "kinds": kinds,
        "errors": errors,
    }


def inspect(
    cons: Construction,
    labels: Optional[Iterable[str]] = None,
    include: Optional[Iterable[str]] = None,
) -> Dict[str, Any]:
    wanted = list(labels) if labels is not None else list(cons.order)
    inc = list(include) if include is not None else list(DEFAULT_INCLUDE)
    unknown = [k for k in inc if k not in VALUE_FIELDS]
    if unknown:
        raise AgentError(
            "E_BAD_ARGS",
            "inspect.include 含未知字段: " + ", ".join(unknown),
            hint="可选: " + ", ".join(VALUE_FIELDS),
        )
    rows: List[Dict[str, Any]] = []
    missing: List[str] = []
    for lab in wanted:
        el = cons.elements.get(lab)
        if el is None:
            missing.append(lab)
            continue
        rows.append(_row(el, inc))
    if missing:
        raise AgentError(
            "E_NOT_FOUND",
            "找不到对象: " + ", ".join(missing),
            hint="用 ggb_inspect 不带 labels 获取当前全部标签",
            details={"labels": missing},
        )
    return {
        "elements": rows,
        "summary": summary(cons),
        "digest": digest(cons),
    }


def to_json(data: Any) -> str:
    return json.dumps(data, ensure_ascii=False, sort_keys=True)
