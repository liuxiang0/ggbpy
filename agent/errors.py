"""Agent 适配层：稳定错误码与异常分类。

内核仍以中文异常文本（``GeoError``）为主；适配层负责把文本收敛为
稳定的 ``E_*`` 码，供 Agent/MCP 客户端做程序化重试与修复。分类规则
保持保守：无法判断时归为 ``E_GEOMETRY``，只有非 GeoError 才进
``E_INTERNAL``。
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from kernel.elements import GeoError

# 12 个稳定错误码（与 AGENT_ARCHITECTURE.md §3.6 对齐）
ERROR_CODES: Dict[str, str] = {
    "E_PARSE": "JSON/命令文本无法解析",
    "E_UNKNOWN_COMMAND": "未知工具或命令",
    "E_BAD_ARGS": "参数缺失、类型不对或取值非法",
    "E_LABEL_EXISTS": "对象标签已存在",
    "E_NOT_FOUND": "标签/对象不存在",
    "E_DEPENDENCY": "依赖缺失或依赖图不一致",
    "E_GEOMETRY": "几何条件不成立（无交点/退化/平行等）",
    "E_STATE": "当前状态不允许该操作（锁定/派生/历史为空等）",
    "E_LIMIT": "超过批量/元素/长度上限",
    "E_UNSUPPORTED": "内核暂不支持该能力",
    "E_SECURITY": "路径/脚本/URL 等安全策略拒绝",
    "E_INTERNAL": "适配层内部错误",
}


class AgentError(Exception):
    """带稳定码的适配层异常。"""

    def __init__(
        self,
        code: str,
        message: str,
        hint: Optional[str] = None,
        details: Optional[Dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.code = code if code in ERROR_CODES else "E_INTERNAL"
        self.message = message
        self.hint = hint
        self.details = details

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"code": self.code, "message": self.message}
        if self.hint:
            out["hint"] = self.hint
        if self.details:
            out["details"] = self.details
        return out


# 顺序有意义：先匹配更具体的语义，再落到宽泛类别。
_RULES = (
    ("E_LABEL_EXISTS", ("已存在",)),
    ("E_NOT_FOUND", ("找不到", "不存在")),
    ("E_LIMIT", ("超过", "太多", "上限", "用尽")),
    ("E_UNSUPPORTED", ("暂不支持", "不支持")),
    ("E_STATE", ("已锁定", "不能直接", "派生对象", "当前状态", "不可移动", "不可删除")),
    ("E_BAD_ARGS", (
        "需要", "必须", "参数", "格式", "无法解析", "无效", "应为", "请输入",
        "不能为空", "至少要", "至少需要",
    )),
    ("E_GEOMETRY", (
        "未定义", "无交点", "没有交点", "平行", "垂直", "退化", "不共线",
        "无法计算", "没有根", "不在", "无法确定", "无法求", "重合",
    )),
)


def classify(exc: BaseException) -> AgentError:
    """把内核异常/文本转成 AgentError（不改变原始消息）。"""
    if isinstance(exc, AgentError):
        return exc
    msg = str(exc) or exc.__class__.__name__
    if isinstance(exc, GeoError):
        for code, keys in _RULES:
            if any(k in msg for k in keys):
                return AgentError(code, msg)
        return AgentError("E_GEOMETRY", msg)
    return AgentError("E_INTERNAL", msg)


def from_message(message: str) -> AgentError:
    """分类内核 ``process()`` 返回的 ``"错误: ..."`` 文本。"""
    text = message[3:].strip() if message.startswith("错误:") else message.strip()
    return classify(GeoError(text) if text else GeoError("未知错误"))
