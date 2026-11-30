"""ggbpy Python / Jupyter SDK.

`GGBSession` 是 `AgentSession` 的轻量人用封装：
- 进程内构造，不依赖 8090；
- `_repr_svg_` 让 Jupyter 直接显示图形；
- `save()` 可写 svg/png/ggc/ggk；
- 保留 `AgentSession` 的全部撤销、检查点、Figure 能力。

用法：
    from agent.sdk import GGBSession
    s = GGBSession()
    s.run("A=(0,0)", "B=(4,0)", "s=Segment[A,B]")
    s  # Jupyter 中显示 SVG
"""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Union

from .errors import AgentError
from .session import AgentSession


class GGBSession:
    """面向 Python/Jupyter 的会话封装。"""

    def __init__(self, session: Optional[AgentSession] = None):
        self.agent = session or AgentSession()

    # ---- 构造 ----
    def run(self, *commands: Union[str, Sequence[str]]) -> List[str]:
        """执行一条或多条命令；原子失败会回滚，返回新建对象标签。"""
        lines: List[str] = []
        for item in commands:
            if isinstance(item, str):
                lines.append(item)
            elif isinstance(item, (list, tuple)):
                lines.extend(str(x) for x in item)
            else:
                raise TypeError("命令必须是字符串或字符串序列")
        if not lines:
            return []
        return list(self.agent.batch(lines, atomic=True).get("created", []))

    def apply(self, command: str) -> Dict[str, Any]:
        return self.agent.apply(command)

    def batch(self, commands: Iterable[str], atomic: bool = True) -> Dict[str, Any]:
        return self.agent.batch(list(commands), atomic=atomic)

    # ---- 查询 / 编辑 ----
    def inspect(self, labels: Any = None, include: Any = None) -> Dict[str, Any]:
        return self.agent.inspect(labels, include)

    def trace(self) -> Dict[str, Any]:
        return self.agent.trace()

    def move(self, label: str, x: float, y: float, z: Optional[float] = None) -> Dict[str, Any]:
        return self.agent.move(label, x, y, z)

    def undo(self) -> bool:
        return self.agent.undo()

    def redo(self) -> bool:
        return self.agent.redo()

    def clear(self, confirm: bool = True) -> Dict[str, Any]:
        """清空当前构造；SDK 默认确认，避免在交互环境误清。"""
        return self.agent.clear(confirm=confirm)

    def checkpoint(self, action: str, checkpoint_id: Optional[str] = None) -> Dict[str, Any]:
        return self.agent.checkpoint(action, checkpoint_id)

    def verify(self, checks, tol=1e-7):
        return self.agent.verify(checks, tol)

    def prove(self, kind, labels):
        return self.agent.prove(kind, labels)

    def verify_proof(self, certificate):
        return self.agent.verify_proof(certificate)

    def commands(self, query: Optional[str] = None, limit: int = 500) -> List[Dict[str, Any]]:
        return list(self.agent.commands(query, limit)["commands"])

    # ---- 渲染 / 保存 ----
    def render(self, fmt: str = "svg", **kwargs: Any) -> Dict[str, Any]:
        return self.agent.render(fmt=fmt, **kwargs)

    def svg(self, **kwargs: Any) -> str:
        return self.render("svg", **kwargs)["svg"]

    def png(self, **kwargs: Any) -> bytes:
        return base64.b64decode(self.render("png", **kwargs)["base64"])

    def _repr_svg_(self) -> Optional[str]:
        try:
            return self.svg()
        except AgentError:
            return None

    def save(self, path: Union[str, Path], fmt: Optional[str] = None, **kwargs: Any) -> Path:
        """保存为 svg/png/ggc/ggk/json；格式默认按扩展名推断。"""
        target = Path(path).expanduser()
        suffix = (fmt or target.suffix.lstrip(".") or "svg").lower()
        target.parent.mkdir(parents=True, exist_ok=True)
        if suffix == "svg":
            target.write_text(self.svg(**kwargs), encoding="utf-8")
        elif suffix == "png":
            target.write_bytes(self.png(**kwargs))
        elif suffix in ("ggc", "ggk", "json"):
            target.write_text(str(self.agent.export(suffix)["data"]), encoding="utf-8")
        else:
            raise AgentError("E_BAD_ARGS", "不支持的保存格式: " + suffix)
        return target

    # ---- Figure-as-Code ----
    def to_ggc(self) -> str:
        return str(self.agent.export("ggc")["data"])

    def from_ggc(self, data: str) -> "GGBSession":
        self.agent.replay(data)
        return self

    def diff(self, other: str) -> Dict[str, Any]:
        return self.agent.diff(other)

    @classmethod
    def load_ggc(cls, data: str) -> "GGBSession":
        session = cls()
        session.from_ggc(data)
        return session

    # ---- 论文配图 ----
    def paper(self, spec: Dict[str, Any], fmt: str = "svg",
              filename: Optional[str] = None) -> Dict[str, Any]:
        from . import paper as paper_mod
        return paper_mod.build(spec, session=self.agent, fmt=fmt, filename=filename)

    # ---- 杂项 ----
    @property
    def count(self) -> int:
        return int(self.agent.inspect()["summary"]["count"])

    def __len__(self) -> int:
        return self.count

    def __repr__(self) -> str:
        summary = self.agent.inspect()["summary"]
        return "GGBSession(objects=%d, free=%d, errors=%d)" % (
            summary["count"], summary.get("free", 0), len(summary.get("errors", []))
        )

    def __enter__(self) -> "GGBSession":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        return None
