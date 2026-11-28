"""Construction Trace / Figure-as-Code（`.ggc`）。

`.ggc` 是比 `.ggk` 更面向审阅/版本控制的文本格式：按创建顺序保留
label/kind/defn/deps/style/view，可 replay 成新的 DAG，也可做结构 diff。
它不是 `.ggk` 的替代品：图片、网格、宏、自由数值当前值等仍由 `.ggk` 承载。
"""

from __future__ import annotations

import json
from typing import Any, Dict, List, Optional, Tuple

from kernel.construction import Construction
from kernel.elements import GeoError

from .errors import AgentError, classify
from .render import DEFAULT_VIEW, normalize_view
from .trace import trace

FIGURE_FORMAT = "ggc"
FIGURE_VERSION = 1
MAX_FIGURE_BYTES = 5_000_000
_ALLOWED_KEYS = {"format", "version", "view", "meta", "steps", "digest"}


def _style(step: Dict[str, Any]) -> Dict[str, Any]:
    style = step.get("style")
    return style if isinstance(style, dict) else {}


def to_figure(cons: Construction, view: Any = None,
              meta: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """把当前 Construction 导出为 Figure-as-Code。"""
    if view is None:
        view = DEFAULT_VIEW
    try:
        view_out = list(normalize_view(view))
    except AgentError:
        raise
    raw = trace(cons, include_styles=True)
    return {
        "format": FIGURE_FORMAT,
        "version": FIGURE_VERSION,
        "view": view_out,
        "meta": dict(meta or {}),
        "steps": raw["steps"],
        "digest": raw["digest"],
    }


def dumps(figure: Dict[str, Any]) -> str:
    """稳定、可读的 `.ggc` 文本（不排序 steps）。"""
    parsed = parse(figure)
    return json.dumps(parsed, ensure_ascii=False, indent=2) + "\n"


def _parse_obj(data: Any) -> Dict[str, Any]:
    if not isinstance(data, dict):
        raise AgentError("E_PARSE", "Figure 必须是 JSON 对象")
    unknown = sorted(set(data) - _ALLOWED_KEYS)
    if unknown:
        raise AgentError("E_BAD_ARGS", "Figure 含未知字段: " + ", ".join(unknown),
                         hint="允许: " + ", ".join(sorted(_ALLOWED_KEYS)))
    fmt = data.get("format")
    if fmt not in (FIGURE_FORMAT, "ggbpy.figure"):
        raise AgentError("E_PARSE", "不是 .ggc Figure（format=%r）" % (fmt,))
    if data.get("version") != FIGURE_VERSION:
        raise AgentError("E_PARSE", "不支持的 Figure 版本: %r" % (data.get("version"),))
    steps = data.get("steps")
    if not isinstance(steps, list) or not steps:
        raise AgentError("E_PARSE", "Figure.steps 必须是非空数组")
    seen = set()
    normalized: List[Dict[str, Any]] = []
    for i, step in enumerate(steps, 1):
        if not isinstance(step, dict):
            raise AgentError("E_PARSE", "第 %d 个 step 必须是对象" % i)
        label = step.get("label")
        defn = step.get("defn")
        if not isinstance(label, str) or not label:
            raise AgentError("E_PARSE", "第 %d 个 step 缺少 label" % i)
        if not isinstance(defn, str) or not defn.strip():
            raise AgentError("E_PARSE", "step %s 缺少 defn" % label)
        if label in seen:
            raise AgentError("E_PARSE", "Figure 中 label 重复: " + label)
        seen.add(label)
        deps = step.get("deps", [])
        if not isinstance(deps, list) or any(not isinstance(d, str) for d in deps):
            raise AgentError("E_PARSE", "step %s 的 deps 必须是字符串数组" % label)
        style = step.get("style", {})
        if not isinstance(style, dict):
            raise AgentError("E_PARSE", "step %s 的 style 必须是对象" % label)
        normalized.append({
            "index": i,
            "label": label,
            "kind": str(step.get("kind", "")),
            "free": bool(step.get("free", False)),
            "defn": defn,
            "deps": deps,
            "style": style,
        })
    try:
        view = list(normalize_view(data.get("view", DEFAULT_VIEW)))
    except AgentError as exc:
        raise AgentError("E_PARSE", "Figure.view 非法: " + exc.message) from exc
    meta = data.get("meta", {})
    if not isinstance(meta, dict):
        raise AgentError("E_PARSE", "Figure.meta 必须是对象")
    return {
        "format": FIGURE_FORMAT,
        "version": FIGURE_VERSION,
        "view": view,
        "meta": meta,
        "steps": normalized,
        "digest": str(data.get("digest", "")),
    }


def parse(data: Any) -> Dict[str, Any]:
    """解析 dict 或 `.ggc` JSON 文本。"""
    if isinstance(data, str):
        raw = data.strip()
        if not raw:
            raise AgentError("E_BAD_ARGS", "Figure 文本不能为空")
        if len(raw.encode("utf-8")) > MAX_FIGURE_BYTES:
            raise AgentError("E_LIMIT", "Figure 超过 5 MB 上限")
        try:
            data = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise AgentError("E_PARSE", "Figure JSON 解析失败: " + str(exc)) from exc
    return _parse_obj(data)


def replay(figure: Dict[str, Any]) -> Tuple[Construction, Tuple[float, float, float, float]]:
    """把 Figure 重放为新的 Construction；失败抛错，不接触调用方状态。"""
    parsed = parse(figure)
    cons = Construction()
    try:
        for step in parsed["steps"]:
            cons.process_internal(step["defn"])
            el = cons.elements.get(step["label"])
            if el is None:
                raise AgentError(
                    "E_PARSE",
                    "step %s 重放后未得到该 label" % step["label"],
                    hint="检查 defn 是否显式写出 label=...",
                )
            style = step["style"]
            if style.get("color") is not None:
                el.color = style["color"]
            if "visible" in style:
                el.visible = bool(style["visible"])
            if "locked" in style:
                el.locked = bool(style["locked"])
            if "wire" in style and hasattr(el, "wire"):
                el.wire = bool(style["wire"])
    except AgentError:
        raise
    except GeoError as exc:
        raise classify(exc) from exc
    except Exception as exc:
        raise AgentError("E_INTERNAL", "Figure 重放失败: " + str(exc)) from exc
    return cons, tuple(parsed["view"])


def diff(a: Dict[str, Any], b: Dict[str, Any]) -> Dict[str, Any]:
    """比较两个 Figure 的结构差异（按 label 对齐，不比较 floating 坐标）。"""
    left, right = parse(a), parse(b)
    la = {s["label"]: s for s in left["steps"]}
    lb = {s["label"]: s for s in right["steps"]}
    added = [lab for lab in lb if lab not in la]
    removed = [lab for lab in la if lab not in lb]
    changed: List[Dict[str, Any]] = []
    for lab in [s["label"] for s in left["steps"] if s["label"] in lb]:
        sa, sb = la[lab], lb[lab]
        fields = []
        if sa["defn"] != sb["defn"]:
            fields.append("defn")
        if sa["style"] != sb["style"]:
            fields.append("style")
        if sa["deps"] != sb["deps"]:
            fields.append("deps")
        if fields:
            changed.append({
                "label": lab,
                "fields": fields,
                "from": {"defn": sa["defn"], "style": sa["style"], "deps": sa["deps"]},
                "to": {"defn": sb["defn"], "style": sb["style"], "deps": sb["deps"]},
            })
    order_a = [s["label"] for s in left["steps"]]
    order_b = [s["label"] for s in right["steps"]]
    common_a = [lab for lab in order_a if lab in lb]
    common_b = [lab for lab in order_b if lab in la]
    view_changed = tuple(left["view"]) != tuple(right["view"])
    equal = (not added and not removed and not changed and not view_changed
             and common_a == common_b and left["digest"] == right["digest"])
    return {
        "equal": equal,
        "added": added,
        "removed": removed,
        "changed": changed,
        "order_changed": common_a != common_b,
        "view_changed": view_changed,
        "digest": {"a": left["digest"], "b": right["digest"]},
    }
