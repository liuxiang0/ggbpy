"""MCP tool 调度：参数校验 + 统一 Envelope + 稳定错误码。"""

from __future__ import annotations

import sys
import traceback
from typing import Any, Callable, Dict, List, Optional

from .errors import AgentError
from .schema import TOOL_DEFS
from .session import AgentSession
from . import paper as paper_mod

TOOL_NAMES = [t["name"] for t in TOOL_DEFS]


def _reject_unknown(args: Dict[str, Any], allowed: List[str]) -> None:
    extra = sorted(set(args) - set(allowed))
    if extra:
        raise AgentError("E_BAD_ARGS", "未知参数: " + ", ".join(extra),
                         hint="允许: " + ", ".join(allowed))


def _need_str(args: Dict[str, Any], key: str) -> str:
    value = args.get(key)
    if not isinstance(value, str) or not value.strip():
        raise AgentError("E_BAD_ARGS", "%s 必须是非空字符串" % key)
    return value


def _opt_bool(args: Dict[str, Any], key: str, default: bool = False) -> bool:
    value = args.get(key, default)
    if not isinstance(value, bool):
        raise AgentError("E_BAD_ARGS", "%s 必须是布尔值" % key)
    return value


def _opt_int(args: Dict[str, Any], key: str, default: int) -> int:
    value = args.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise AgentError("E_BAD_ARGS", "%s 必须是整数" % key)
    return value


def _opt_str_list(args: Dict[str, Any], key: str) -> Optional[List[str]]:
    value = args.get(key)
    if value is None:
        return None
    if not isinstance(value, list) or any(not isinstance(v, str) for v in value):
        raise AgentError("E_BAD_ARGS", "%s 必须是字符串数组" % key)
    return value


def _opt_number(args: Dict[str, Any], key: str) -> Optional[float]:
    value = args.get(key)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AgentError("E_BAD_ARGS", "%s 必须是数值" % key)
    return float(value)


def _tool_session(session: AgentSession, args: Dict[str, Any]) -> Dict[str, Any]:
    _reject_unknown(args, [])
    return session.status()


def _tool_apply(session: AgentSession, args: Dict[str, Any]) -> Dict[str, Any]:
    _reject_unknown(args, ["command", "dry_run"])
    return session.apply(_need_str(args, "command"), _opt_bool(args, "dry_run"))


def _tool_batch(session: AgentSession, args: Dict[str, Any]) -> Dict[str, Any]:
    _reject_unknown(args, ["commands", "script", "atomic", "dry_run"])
    has_list = "commands" in args
    has_script = "script" in args
    if has_list == has_script:
        raise AgentError("E_BAD_ARGS", "commands 与 script 必须二选一")
    payload = args["script"] if has_script else args["commands"]
    return session.batch(payload, _opt_bool(args, "atomic", True), _opt_bool(args, "dry_run"))


def _tool_validate(session: AgentSession, args: Dict[str, Any]) -> Dict[str, Any]:
    _reject_unknown(args, ["commands", "script"])
    if "commands" not in args and "script" not in args:
        raise AgentError("E_BAD_ARGS", "需要 commands 或 script")
    payload = args.get("script") if "script" in args else args.get("commands")
    return session.validate(payload)


def _tool_inspect(session: AgentSession, args: Dict[str, Any]) -> Dict[str, Any]:
    _reject_unknown(args, ["labels", "include"])
    labels = _opt_str_list(args, "labels")
    include = _opt_str_list(args, "include")
    return session.inspect(labels, include)


def _tool_trace(session: AgentSession, args: Dict[str, Any]) -> Dict[str, Any]:
    _reject_unknown(args, ["include_styles"])
    return session.trace(_opt_bool(args, "include_styles"))


def _tool_move(session: AgentSession, args: Dict[str, Any]) -> Dict[str, Any]:
    _reject_unknown(args, ["label", "x", "y", "z"])
    z = args.get("z")
    if z is not None and (isinstance(z, bool) or not isinstance(z, (int, float))):
        raise AgentError("E_BAD_ARGS", "z 必须是数值")
    x, y = args.get("x"), args.get("y")
    for name, value in (("x", x), ("y", y)):
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise AgentError("E_BAD_ARGS", "%s 必须是数值" % name)
    return session.move(_need_str(args, "label"), x, y, z)


def _tool_undo(session: AgentSession, args: Dict[str, Any]) -> Dict[str, Any]:
    _reject_unknown(args, [])
    return session.undo()


def _tool_redo(session: AgentSession, args: Dict[str, Any]) -> Dict[str, Any]:
    _reject_unknown(args, [])
    return session.redo()


def _tool_checkpoint(session: AgentSession, args: Dict[str, Any]) -> Dict[str, Any]:
    _reject_unknown(args, ["action", "id"])
    action = args.get("action")
    if not isinstance(action, str) or action not in ("save", "restore", "list"):
        raise AgentError("E_BAD_ARGS", "action 必须是 save / restore / list")
    checkpoint_id = args.get("id")
    if checkpoint_id is not None and not isinstance(checkpoint_id, str):
        raise AgentError("E_BAD_ARGS", "id 必须是字符串")
    return session.checkpoint(action, checkpoint_id)


def _tool_render(session: AgentSession, args: Dict[str, Any]) -> Dict[str, Any]:
    _reject_unknown(args, ["format", "mode", "view", "width", "height", "yaw", "pitch", "axes", "fit"])
    fmt = args.get("format", "svg")
    if not isinstance(fmt, str):
        raise AgentError("E_BAD_ARGS", "format 必须是 svg 或 png")
    mode = args.get("mode")
    if mode is not None and (not isinstance(mode, str) or mode.lower() not in ("2d", "3d")):
        raise AgentError("E_BAD_ARGS", "mode 必须是 2d 或 3d")
    view = args.get("view")
    if view is not None:
        if not isinstance(view, (list, tuple)) or len(view) != 4:
            raise AgentError("E_BAD_ARGS", "view 必须是 [xmin,xmax,ymin,ymax] 四个数")
    return session.render(
        fmt=fmt,
        view=view,
        width=_opt_int(args, "width", 1000),
        height=_opt_int(args, "height", 700),
        mode=mode,
        yaw=_opt_number(args, "yaw"),
        pitch=_opt_number(args, "pitch"),
        axes=args.get("axes"),
        fit=_opt_bool(args, "fit", True),
    )


def _tool_paper(session: AgentSession, args: Dict[str, Any]) -> Dict[str, Any]:
    _reject_unknown(args, ["spec", "format", "filename"])
    spec = args.get("spec")
    if not isinstance(spec, dict):
        raise AgentError("E_BAD_ARGS", "spec 必须是对象")
    fmt = args.get("format", "svg")
    if not isinstance(fmt, str):
        raise AgentError("E_BAD_ARGS", "format 必须是 svg 或 png")
    filename = args.get("filename")
    if filename is not None and not isinstance(filename, str):
        raise AgentError("E_BAD_ARGS", "filename 必须是字符串")
    return paper_mod.build(spec, session=session, fmt=fmt, filename=filename)


def _tool_export(session: AgentSession, args: Dict[str, Any]) -> Dict[str, Any]:
    _reject_unknown(args, ["format"])
    return session.export(_need_str(args, "format"))


def _tool_load(session: AgentSession, args: Dict[str, Any]) -> Dict[str, Any]:
    _reject_unknown(args, ["data", "format"])
    fmt = args.get("format")
    if fmt is not None and not isinstance(fmt, str):
        raise AgentError("E_BAD_ARGS", "format 必须是 ggk/ggb/json")
    return session.load(_need_str(args, "data"), fmt)


def _tool_replay(session: AgentSession, args: Dict[str, Any]) -> Dict[str, Any]:
    _reject_unknown(args, ["data"])
    return session.replay(_need_str(args, "data"))


def _tool_diff(session: AgentSession, args: Dict[str, Any]) -> Dict[str, Any]:
    _reject_unknown(args, ["other"])
    return session.diff(_need_str(args, "other"))


def _tool_clear(session: AgentSession, args: Dict[str, Any]) -> Dict[str, Any]:
    _reject_unknown(args, ["confirm"])
    if "confirm" not in args:
        raise AgentError("E_BAD_ARGS", "clear 必须显式传 confirm=true")
    return session.clear(_opt_bool(args, "confirm"))


def _tool_prove(session: AgentSession, args: Dict[str, Any]) -> Dict[str, Any]:
    _reject_unknown(args, ["kind", "labels"])
    kind = _need_str(args, "kind")
    labels = args.get("labels")
    if not isinstance(labels, list):
        raise AgentError("E_BAD_ARGS", "labels 必须是数组")
    return session.prove(kind, labels)


def _tool_check_proof(session: AgentSession, args: Dict[str, Any]) -> Dict[str, Any]:
    _reject_unknown(args, ["certificate"])
    return session.verify_proof(args.get("certificate"))


def _tool_verify(session: AgentSession, args: Dict[str, Any]) -> Dict[str, Any]:
    _reject_unknown(args, ["checks", "tol"])
    checks = args.get("checks")
    if not isinstance(checks, list):
        raise AgentError("E_BAD_ARGS", "checks 必须是数组")
    tol = _opt_number(args, "tol")
    return session.verify(checks, 1e-7 if tol is None else tol)


def _tool_commands(session: AgentSession, args: Dict[str, Any]) -> Dict[str, Any]:
    _reject_unknown(args, ["query", "limit"])
    query = args.get("query")
    if query is not None and not isinstance(query, str):
        raise AgentError("E_BAD_ARGS", "query 必须是字符串")
    return session.commands(query, _opt_int(args, "limit", 190))


HANDLERS: Dict[str, Callable[[AgentSession, Dict[str, Any]], Dict[str, Any]]] = {
    "ggb_session": _tool_session,
    "ggb_apply": _tool_apply,
    "ggb_batch": _tool_batch,
    "ggb_validate": _tool_validate,
    "ggb_inspect": _tool_inspect,
    "ggb_trace": _tool_trace,
    "ggb_move": _tool_move,
    "ggb_undo": _tool_undo,
    "ggb_redo": _tool_redo,
    "ggb_checkpoint": _tool_checkpoint,
    "ggb_render": _tool_render,
    "ggb_paper": _tool_paper,
    "ggb_export": _tool_export,
    "ggb_load": _tool_load,
    "ggb_replay": _tool_replay,
    "ggb_diff": _tool_diff,
    "ggb_verify": _tool_verify,
    "ggb_prove": _tool_prove,
    "ggb_check_proof": _tool_check_proof,
    "ggb_clear": _tool_clear,
    "ggb_commands": _tool_commands,
}


def _safe_state(session: AgentSession) -> Dict[str, Any]:
    try:
        return session.status()
    except Exception:  # 防御：状态读取失败不应掩盖原始工具错误
        return {"count": -1, "digest": "", "undo_depth": -1, "redo_depth": -1,
                "message": "", "limits": {}}


def call_tool(session: AgentSession, name: str, args: Any = None) -> Dict[str, Any]:
    """执行工具并返回 Envelope；不向 MCP 层抛业务异常。"""
    if args is None:
        args = {}
    if not isinstance(args, dict):
        err = AgentError("E_BAD_ARGS", "arguments 必须是对象")
        return {"ok": False, "error": err.to_dict(), "state": _safe_state(session)}
    handler = HANDLERS.get(name)
    if handler is None:
        err = AgentError("E_UNKNOWN_COMMAND", "未知工具: " + str(name),
                         hint="可用工具: " + ", ".join(TOOL_NAMES))
        return {"ok": False, "error": err.to_dict(), "state": _safe_state(session)}
    try:
        data = handler(session, args)
        created = data.get("created", []) if isinstance(data, dict) else []
        state = data.get("state") if isinstance(data, dict) else None
        if not isinstance(state, dict):
            state = _safe_state(session)
        if name == "ggb_validate" and isinstance(data, dict) and data.get("valid") is False:
            failed = [r for r in data.get("results", []) if not r.get("ok")]
            first = failed[0] if failed else {}
            err = AgentError(
                "E_VALIDATION",
                "预校验未通过：%d 条命令失败" % len(failed),
                hint="查看 data.results；修正失败行后重试，或直接 ggb_batch 获取逐行错误",
                details={"failed": len(failed), "first": first},
            )
            return {"ok": False, "error": err.to_dict(), "data": data,
                    "created": created, "state": state, "warnings": []}
        return {"ok": True, "data": data, "created": created, "state": state, "warnings": []}
    except AgentError as exc:
        return {"ok": False, "error": exc.to_dict(), "state": _safe_state(session)}
    except Exception as exc:  # 防御：适配层未预期异常转 E_INTERNAL，不拖垮 MCP 连接
        print("[agent] tool %s failed: %r" % (name, exc), file=sys.stderr)
        traceback.print_exc(file=sys.stderr)
        err = AgentError("E_INTERNAL", exc.__class__.__name__ + ": " + str(exc))
        return {"ok": False, "error": err.to_dict(), "state": _safe_state(session)}
