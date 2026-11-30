"""AgentSession：进程内几何会话。

一个 Session 包一个 ``Construction``，所有工具调用串行化（RLock）。
批量默认原子：先快照 + 压一次撤销，任一行失败即恢复快照并还原撤销栈；
``ggb_validate`` 只在快照上试跑，绝不改变会话状态。
"""

from __future__ import annotations

import json
import re
import threading
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple
from xml.etree import ElementTree as ET

from kernel import commands as C
from kernel.construction import Construction
from kernel.elements import GeoError

from . import figure as figure_module
from . import render as render_module
from .errors import AgentError, classify, from_message
from .inspect import digest, inspect as inspect_impl, summary
from .trace import trace as trace_impl

MAX_BATCH = 200
MAX_LINE = 4000
MAX_ELEMENTS = 5000
MAX_PAYLOAD = 5_000_000
MAX_CHECKPOINTS = 20
_CHECKPOINT_ID = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")


def _lines(value: Any) -> List[Tuple[int, str]]:
    """把 script/commands 规范化为 [(行号, 去空白行)]，跳过空行与 # 注释。"""
    if isinstance(value, str):
        raw: Sequence[Any] = value.splitlines()
    elif isinstance(value, (list, tuple)):
        raw = list(value)
    else:
        raise AgentError("E_BAD_ARGS", "commands 必须是字符串脚本或字符串数组")
    out: List[Tuple[int, str]] = []
    for no, item in enumerate(raw, 1):
        if not isinstance(item, str):
            raise AgentError("E_BAD_ARGS", "第 %d 行不是字符串" % no)
        if "\n" in item or "\r" in item:
            raise AgentError("E_BAD_ARGS", "commands 数组的元素不能包含换行", details={"line": no})
        line = item.strip()
        if not line or line.startswith("#"):
            continue
        if len(line) > MAX_LINE:
            raise AgentError(
                "E_LIMIT",
                "单行命令过长（%d > %d）" % (len(line), MAX_LINE),
                details={"line": no},
            )
        out.append((no, line))
    if not out:
        raise AgentError("E_BAD_ARGS", "没有可执行命令（空行/注释不算）")
    if len(out) > MAX_BATCH:
        raise AgentError(
            "E_LIMIT",
            "单批命令过多（%d > %d）" % (len(out), MAX_BATCH),
            hint="拆成多次 ggb_batch，或先 checkpoint",
        )
    return out


def _labels(els: Iterable[Any]) -> List[str]:
    return [getattr(el, "label", "") for el in els if getattr(el, "label", "")]


class AgentSession:
    def __init__(self, construction: Optional[Construction] = None) -> None:
        self.cons = construction if construction is not None else Construction()
        self._lock = threading.RLock()
        self.view: Tuple[float, float, float, float] = render_module.DEFAULT_VIEW
        self._checkpoints: Dict[str, Dict[str, Any]] = {}
        self._checkpoint_seq = 0

    # ------------------------------------------------------------------
    # 状态
    # ------------------------------------------------------------------
    def status(self) -> Dict[str, Any]:
        return {
            "count": len(self.cons.order),
            "digest": digest(self.cons),
            "undo_depth": len(self.cons._undo),
            "redo_depth": len(self.cons._redo),
            "message": self.cons.message,
            "view": list(self.view),
            "checkpoints": len(self._checkpoints),
            "limits": {
                "batch": MAX_BATCH,
                "elements": MAX_ELEMENTS,
                "line": MAX_LINE,
                "payload": MAX_PAYLOAD,
                "checkpoints": MAX_CHECKPOINTS,
            },
        }

    def _ensure_capacity(self, adding: int) -> None:
        if len(self.cons.elements) + adding > MAX_ELEMENTS:
            raise AgentError(
                "E_LIMIT",
                "对象数将超过上限（%d + %d > %d）" % (len(self.cons.elements), adding, MAX_ELEMENTS),
                hint="清空部分对象或拆分会话",
            )

    # ------------------------------------------------------------------
    # 单条命令
    # ------------------------------------------------------------------
    def apply(self, command: str, dry_run: bool = False) -> Dict[str, Any]:
        if not isinstance(command, str) or not command.strip():
            raise AgentError("E_BAD_ARGS", "command 不能为空")
        line = command.strip()
        if len(line) > MAX_LINE:
            raise AgentError("E_LIMIT", "命令过长（%d > %d）" % (len(line), MAX_LINE))
        if dry_run:
            return self.validate([line])
        with self._lock:
            self._ensure_capacity(1)
            before = set(self.cons.order)
            message = self.cons.process(line)
            if message.startswith("错误:"):
                raise from_message(message)
            created = [lab for lab in self.cons.order if lab not in before]
            if len(self.cons.elements) > MAX_ELEMENTS:
                self.cons.undo()
                raise AgentError("E_LIMIT", "对象数超过上限 %d" % MAX_ELEMENTS)
            shown = message[3:].strip() if message.startswith("OK:") else message
            return {"message": shown or "OK", "created": created, "state": self.status()}

    # ------------------------------------------------------------------
    # 批量
    # ------------------------------------------------------------------
    def batch(self, commands: Any, atomic: bool = True, dry_run: bool = False) -> Dict[str, Any]:
        lines = _lines(commands)
        if dry_run:
            return self.validate([line for _, line in lines])
        with self._lock:
            self._ensure_capacity(len(lines))
            if atomic:
                return self._batch_atomic(lines)
            return self._batch_best_effort(lines)

    def _batch_atomic(self, lines: List[Tuple[int, str]]) -> Dict[str, Any]:
        snap = self.cons.snapshot()
        undo_before = list(self.cons._undo)
        redo_before = list(self.cons._redo)
        self.cons.push_history()
        results: List[Dict[str, Any]] = []
        created: List[str] = []
        try:
            for no, line in lines:
                try:
                    els = C.process_line(self.cons, line)
                except Exception as exc:  # 逐行失败：恢复快照并还原撤销栈，保证原子性
                    err = classify(exc)
                    err.details = dict(err.details or {})
                    err.details.update({"line": no, "command": line, "results": results})
                    self._restore_after_failure(snap, undo_before, redo_before)
                    raise err
                labels = _labels(els)
                created.extend(labels)
                results.append({
                    "no": no,
                    "line": line,
                    "ok": True,
                    "created": labels,
                    "message": ("已创建 " + ", ".join(labels)) if labels else "OK",
                })
                if len(self.cons.elements) > MAX_ELEMENTS:
                    self._restore_after_failure(snap, undo_before, redo_before)
                    raise AgentError(
                        "E_LIMIT",
                        "对象数超过上限 %d" % MAX_ELEMENTS,
                        details={"line": no, "command": line},
                    )
        except Exception:
            # 已在上面的分支恢复；这里只保证 restore 自身失败时也回滚历史
            raise
        return {
            "atomic": True,
            "results": results,
            "created": created,
            "message": "已执行 %d 条命令" % len(lines),
            "state": self.status(),
        }

    def _restore_after_failure(
        self,
        snap: List[tuple],
        undo_before: List[List[tuple]],
        redo_before: List[List[tuple]],
    ) -> None:
        try:
            self.cons.restore(snap)
        except Exception as exc:  # 恢复失败属于内部一致性错误，必须显式抛出
            raise AgentError("E_INTERNAL", "回滚快照失败: " + str(exc)) from exc
        self.cons._undo[:] = undo_before
        self.cons._redo[:] = redo_before

    def _batch_best_effort(self, lines: List[Tuple[int, str]]) -> Dict[str, Any]:
        self.cons.push_history()
        results: List[Dict[str, Any]] = []
        created: List[str] = []
        ok_count = 0
        for no, line in lines:
            try:
                els = C.process_line(self.cons, line)
            except Exception as exc:  # 非原子模式：单行失败不中断后续命令
                err = classify(exc)
                results.append({
                    "no": no, "line": line, "ok": False,
                    "error": err.to_dict(), "created": [],
                })
                continue
            labels = _labels(els)
            created.extend(labels)
            ok_count += 1
            results.append({
                "no": no, "line": line, "ok": True,
                "created": labels,
                "message": ("已创建 " + ", ".join(labels)) if labels else "OK",
            })
        return {
            "atomic": False,
            "ok_count": ok_count,
            "results": results,
            "created": created,
            "message": "已执行 %d/%d 条命令" % (ok_count, len(lines)),
            "state": self.status(),
        }

    # ------------------------------------------------------------------
    # 只读试跑
    # ------------------------------------------------------------------
    def validate(self, commands: Any) -> Dict[str, Any]:
        lines = _lines(commands)
        with self._lock:
            snap = self.cons.snapshot()
            undo_before = list(self.cons._undo)
            redo_before = list(self.cons._redo)
            results: List[Dict[str, Any]] = []
            created: List[str] = []
            ok = True
            try:
                for no, line in lines:
                    try:
                        els = C.process_line(self.cons, line)
                    except Exception as exc:  # 试跑失败只记录，不改变真实状态
                        err = classify(exc)
                        ok = False
                        results.append({
                            "no": no, "line": line, "ok": False,
                            "error": err.to_dict(), "created": [],
                        })
                        continue
                    labels = _labels(els)
                    created.extend(labels)
                    results.append({
                        "no": no, "line": line, "ok": True,
                        "created": labels,
                        "message": ("将创建 " + ", ".join(labels)) if labels else "OK",
                    })
            finally:
                try:
                    self.cons.restore(snap)
                except Exception as exc:  # 恢复失败属于内部一致性错误，必须显式抛出
                    raise AgentError("E_INTERNAL", "试跑后恢复失败: " + str(exc)) from exc
                self.cons._undo[:] = undo_before
                self.cons._redo[:] = redo_before
            return {
                "ok": ok,
                "valid": ok,
                "results": results,
                "created": created,
                "predicted_count": len(self.cons.order) + len(created),
                "state": self.status(),
            }

    # ------------------------------------------------------------------
    # 查询 / 编辑
    # ------------------------------------------------------------------
    def inspect(self, labels: Any = None, include: Any = None) -> Dict[str, Any]:
        if isinstance(labels, str):
            labels = [labels]
        elif labels is not None and not isinstance(labels, (list, tuple)):
            raise AgentError("E_BAD_ARGS", "labels 必须是字符串数组")
        if isinstance(include, str):
            include = [include]
        elif include is not None and not isinstance(include, (list, tuple)):
            raise AgentError("E_BAD_ARGS", "include 必须是字符串数组")
        with self._lock:
            return inspect_impl(self.cons, labels, include)

    def trace(self, include_styles: bool = False) -> Dict[str, Any]:
        with self._lock:
            return trace_impl(self.cons, include_styles)

    def figure(self, meta: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        with self._lock:
            return figure_module.to_figure(self.cons, self.view, meta)

    def replay(self, data: Any) -> Dict[str, Any]:
        """用 .ggc Figure 事务式替换当前构造；失败不改变当前会话。"""
        fig = figure_module.parse(data)
        with self._lock:
            cons, view = figure_module.replay(fig)
            labels = list(cons.order)
            self.cons = cons
            self.view = view
            self._checkpoints.clear()
            self._checkpoint_seq = 0
            return {
                "format": "ggc",
                "count": len(labels),
                "created": labels,
                "view": list(view),
                "state": self.status(),
            }

    def diff(self, other: Any) -> Dict[str, Any]:
        """当前 Figure 与另一个 .ggc 的结构差异。"""
        current = self.figure()
        # 方向：other -> current，便于把“当前新增/改动”报成 added/changed。
        return figure_module.diff(figure_module.parse(other), current)

    def move(self, label: str, x: float, y: float, z: Optional[float] = None) -> Dict[str, Any]:
        if not isinstance(label, str) or not label:
            raise AgentError("E_BAD_ARGS", "label 不能为空")
        try:
            fx, fy = float(x), float(y)
            fz = None if z is None else float(z)
        except (TypeError, ValueError) as exc:
            raise AgentError("E_BAD_ARGS", "x/y/z 必须是数值") from exc
        with self._lock:
            snap = self.cons.snapshot()
            undo_before = list(self.cons._undo)
            redo_before = list(self.cons._redo)
            self.cons.push_history()
            try:
                moved = self.cons.move(label, fx, fy, fz)
            except Exception as exc:  # move 的 GeoError 转为稳定码，并还原历史
                try:
                    self.cons.restore(snap)
                finally:
                    self.cons._undo[:] = undo_before
                    self.cons._redo[:] = redo_before
                raise classify(exc) from exc
            if not moved:
                self.cons.restore(snap)
                self.cons._undo[:] = undo_before
                self.cons._redo[:] = redo_before
                raise AgentError("E_STATE", "对象 %s 不能移动" % label)
            return {"label": label, "state": self.status()}

    def undo(self) -> Dict[str, Any]:
        with self._lock:
            changed = self.cons.undo()
            return {"changed": changed, "state": self.status()}

    def redo(self) -> Dict[str, Any]:
        with self._lock:
            changed = self.cons.redo()
            return {"changed": changed, "state": self.status()}

    def clear(self, confirm: bool = False) -> Dict[str, Any]:
        if confirm is not True:
            raise AgentError(
                "E_BAD_ARGS",
                "clear 会清空当前会话，必须传 confirm=true",
                hint="先 ggb_trace / ggb_export 备份，或直接 ggb_session 查看状态",
            )
        with self._lock:
            self.cons.clear()
            return {"cleared": True, "state": self.status()}

    # ------------------------------------------------------------------
    # 检查点
    # ------------------------------------------------------------------
    def _checkpoint_rows(self) -> List[Dict[str, Any]]:
        return [
            {"id": cid, "count": len(cp["snapshot"]), "digest": cp["digest"]}
            for cid, cp in self._checkpoints.items()
        ]

    def checkpoint(self, action: str, checkpoint_id: Optional[str] = None) -> Dict[str, Any]:
        """保存/恢复/列出检查点；restore 本身进撤销栈，可 undo。"""
        if action not in ("save", "restore", "list"):
            raise AgentError(
                "E_BAD_ARGS",
                "action 必须是 save / restore / list",
                hint="先 save 一个检查点，失败后 restore 回来",
            )
        with self._lock:
            if action == "list":
                return {
                    "action": "list",
                    "checkpoints": self._checkpoint_rows(),
                    "state": self.status(),
                }

            if action == "save":
                replaced = False
                if checkpoint_id is None:
                    if len(self._checkpoints) >= MAX_CHECKPOINTS:
                        raise AgentError(
                            "E_LIMIT",
                            "检查点过多（%d > %d）" % (len(self._checkpoints), MAX_CHECKPOINTS),
                            hint="先 restore/覆盖旧检查点，或开新会话",
                        )
                    self._checkpoint_seq += 1
                    cid = "cp%d" % self._checkpoint_seq
                    while cid in self._checkpoints:
                        self._checkpoint_seq += 1
                        cid = "cp%d" % self._checkpoint_seq
                else:
                    if not isinstance(checkpoint_id, str) or not _CHECKPOINT_ID.match(checkpoint_id):
                        raise AgentError(
                            "E_BAD_ARGS",
                            "id 只能包含字母/数字/下划线/点/连字符，长度 1–64",
                        )
                    cid = checkpoint_id
                    replaced = cid in self._checkpoints
                    if not replaced and len(self._checkpoints) >= MAX_CHECKPOINTS:
                        raise AgentError(
                            "E_LIMIT",
                            "检查点过多（%d > %d）" % (len(self._checkpoints), MAX_CHECKPOINTS),
                        )
                self._checkpoints[cid] = {
                    "snapshot": list(self.cons.snapshot()),
                    "digest": digest(self.cons),
                    "count": len(self.cons.order),
                }
                return {
                    "action": "save",
                    "id": cid,
                    "replaced": replaced,
                    "checkpoints": self._checkpoint_rows(),
                    "state": self.status(),
                }

            if not isinstance(checkpoint_id, str) or not checkpoint_id:
                raise AgentError("E_BAD_ARGS", "restore 需要 id",
                                 hint="先 ggb_checkpoint(action=\"list\") 查看")
            cp = self._checkpoints.get(checkpoint_id)
            if cp is None:
                raise AgentError(
                    "E_NOT_FOUND",
                    "检查点不存在: " + checkpoint_id,
                    details={"checkpoints": self._checkpoint_rows()},
                )
            # 恢复本身作为一步可撤销操作：先压入当前状态，再重放检查点。
            self.cons.push_history()
            try:
                self.cons.restore(cp["snapshot"])
            except Exception as exc:  # 检查点来自同一内核，失败属内部一致性错误
                raise AgentError("E_INTERNAL", "恢复检查点失败: " + str(exc)) from exc
            return {
                "action": "restore",
                "id": checkpoint_id,
                "checkpoints": self._checkpoint_rows(),
                "state": self.status(),
            }

    # ------------------------------------------------------------------
    # 渲染 / 导出 / 导入
    # ------------------------------------------------------------------
    def prove(self, kind: str, labels: Any) -> Dict[str, Any]:
        from .proof import build_certificate

        if not isinstance(labels, (list, tuple)):
            raise AgentError("E_BAD_ARGS", "labels 必须是数组")
        with self._lock:
            return build_certificate(self.cons, kind, list(labels))

    def verify_proof(self, certificate: Any) -> Dict[str, Any]:
        from .proof import verify_certificate

        with self._lock:
            return verify_certificate(self.cons, certificate)

    def verify(self, checks: Any, tol: float = 1e-7) -> Dict[str, Any]:
        """几何不变量判卷：返回 all_passed / passed / failed / results。"""
        from .verify import verify_checks

        with self._lock:
            return verify_checks(self.cons, checks, tol)

    def render(
        self,
        fmt: str = "svg",
        view: Any = None,
        width: int = render_module.DEFAULT_WIDTH,
        height: int = render_module.DEFAULT_HEIGHT,
        mode: Optional[str] = None,
        yaw: Optional[float] = None,
        pitch: Optional[float] = None,
        axes: Any = None,
        fit: bool = True,
    ) -> Dict[str, Any]:
        with self._lock:
            return render_module.render(
                self.cons,
                fmt=fmt,
                view=view if view is not None else (None if fit else self.view),
                width=width,
                height=height,
                mode=mode,
                yaw=yaw,
                pitch=pitch,
                axes=axes,
                fit=fit,
            )

    def export(self, fmt: str = "ggk") -> Dict[str, Any]:
        if not isinstance(fmt, str):
            raise AgentError("E_BAD_ARGS", "format 必须是 ggk/ggb/json/ggc")
        fmt = fmt.lower()
        if fmt not in ("ggk", "ggb", "json", "ggc"):
            raise AgentError("E_BAD_ARGS", "format 必须是 ggk/ggb/json/ggc")
        with self._lock:
            warnings: List[str] = []
            try:
                if fmt == "ggc":
                    data = figure_module.dumps(
                        figure_module.to_figure(self.cons, self.view))
                    mime = "application/json"
                elif fmt == "ggk":
                    data = self.cons.save_ggk(self.view)
                    mime = "application/json"
                elif fmt == "json":
                    data = self.cons.save_json()
                    mime = "application/json"
                else:
                    data = self.cons.save_ggb(warnings)
                    mime = "application/xml"
            except Exception as exc:
                raise classify(exc) from exc
            size = len(data.encode("utf-8"))
            if size > MAX_PAYLOAD:
                raise AgentError(
                    "E_LIMIT",
                    "导出内容过大（%d > %d 字节）" % (size, MAX_PAYLOAD),
                    hint="改用 ggb/ggk 并压缩图片，或拆分会话",
                )
            return {
                "format": fmt,
                "mimeType": mime,
                "data": data,
                "bytes": size,
                "warnings": warnings,
            }

    def load(self, data: str, fmt: Optional[str] = None) -> Dict[str, Any]:
        """事务式导入：先在临时 Construction 上解析，成功后才替换当前构造。"""
        if not isinstance(data, str) or not data.strip():
            raise AgentError("E_BAD_ARGS", "data 必须是非空字符串")
        size = len(data.encode("utf-8"))
        if size > MAX_PAYLOAD:
            raise AgentError(
                "E_LIMIT",
                "导入内容过大（%d > %d 字节）" % (size, MAX_PAYLOAD),
                hint="上限 5 MB；请拆分文件或压缩图片",
            )
        raw = data.strip()
        if fmt is None:
            if raw.startswith("{"):
                try:
                    head = json.loads(raw)
                except json.JSONDecodeError:
                    head = None
                fmt = "ggc" if isinstance(head, dict) and head.get("format") in (
                    "ggc", "ggbpy.figure") else "ggk"
            elif raw.startswith("<"):
                fmt = "ggb"
            else:
                raise AgentError(
                    "E_PARSE",
                    "无法识别格式（需 JSON .ggk/.ggc 或 XML .ggb）",
                    hint="JSON 以 { 开头，.ggb 以 < 开头",
                )
        elif not isinstance(fmt, str) or fmt.lower() not in ("ggk", "json", "ggb", "ggc"):
            raise AgentError("E_BAD_ARGS", "format 必须是 ggk/json/ggb/ggc")
        else:
            fmt = fmt.lower()

        fmt_out = fmt
        if fmt == "ggc":
            with self._lock:
                fig = figure_module.parse(raw)
                tmp, view = figure_module.replay(fig)
                self.cons = tmp
                self.view = view
                self._checkpoints.clear()
                self._checkpoint_seq = 0
                return {
                    "format": "ggc",
                    "count": len(self.cons.order),
                    "view": list(self.view),
                    "state": self.status(),
                }
        if fmt in ("ggk", "json"):
            fmt = "json"

        with self._lock:
            tmp = Construction()
            try:
                if fmt == "ggb":
                    tmp.load_ggb(data)
                    loaded_view = None
                else:
                    loaded_view = tmp.load_json(data)
            except AgentError:
                raise
            except json.JSONDecodeError as exc:
                raise AgentError("E_PARSE", "JSON 解析失败: " + str(exc)) from exc
            except ET.ParseError as exc:
                raise AgentError("E_PARSE", "XML 解析失败: " + str(exc)) from exc
            except GeoError as exc:
                raise classify(exc) from exc
            except (KeyError, TypeError, ValueError) as exc:
                raise AgentError("E_PARSE", "文件结构不完整: " + str(exc)) from exc
            except Exception as exc:
                raise AgentError("E_INTERNAL", "导入失败: " + str(exc)) from exc

            try:
                view = (
                    render_module.normalize_view(list(loaded_view))
                    if loaded_view is not None
                    else render_module.DEFAULT_VIEW
                )
            except AgentError:
                view = render_module.DEFAULT_VIEW

            self.cons = tmp
            self.view = view
            self._checkpoints.clear()
            self._checkpoint_seq = 0
            return {
                "format": fmt_out,
                "count": len(self.cons.order),
                "view": list(self.view),
                "state": self.status(),
            }

    # ------------------------------------------------------------------
    # 命令目录
    # ------------------------------------------------------------------
    def commands(self, query: Optional[str] = None, limit: int = 50) -> Dict[str, Any]:
        from kernel import registry, signatures

        try:
            limit = int(limit)
        except (TypeError, ValueError) as exc:
            raise AgentError("E_BAD_ARGS", "limit 必须是整数") from exc
        limit = max(1, min(limit, len(registry.COMMANDS)))
        aliases: Dict[str, List[str]] = {}
        for alias, name in registry.ALIASES.items():
            aliases.setdefault(name, []).append(alias)
        sigs = signatures.all_signatures(registry.COMMANDS.keys(), registry.DISPLAY_NAMES)
        q = (query or "").casefold().strip()
        entries: List[Dict[str, Any]] = []
        for name in registry.COMMANDS:
            display = registry.DISPLAY_NAMES.get(name, name)
            als = sorted(aliases.get(name, []))
            sig = sigs.get(name, display + "[…]")
            if q and q not in name.casefold() and q not in display.casefold() \
                    and q not in sig.casefold() and not any(q in a.casefold() for a in als):
                continue
            entries.append({
                "name": name,
                "display": display,
                "signature": sig,
                "result_kind": registry.RESULT_KINDS.get(name),
                "aliases": als,
            })
        return {
            "commands": entries[:limit],
            "total": len(entries),
            "returned": min(limit, len(entries)),
            "query": query or "",
        }
