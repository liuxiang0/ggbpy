"""AgentSession：进程内几何会话。

一个 Session 包一个 ``Construction``，所有工具调用串行化（RLock）。
批量默认原子：先快照 + 压一次撤销，任一行失败即恢复快照并还原撤销栈；
``ggb_validate`` 只在快照上试跑，绝不改变会话状态。
"""

from __future__ import annotations

import threading
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

from kernel import commands as C
from kernel.construction import Construction
from kernel.elements import GeoError

from .errors import AgentError, classify, from_message
from .inspect import digest, inspect as inspect_impl, summary
from .trace import trace as trace_impl

MAX_BATCH = 200
MAX_LINE = 4000
MAX_ELEMENTS = 5000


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
            "limits": {"batch": MAX_BATCH, "elements": MAX_ELEMENTS, "line": MAX_LINE},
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
