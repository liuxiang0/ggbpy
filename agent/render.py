"""2D/3D 渲染适配：SVG 走内核导出器，PNG 依赖可选 cairosvg。

MCP 工具只返回内容，不写文件路径；2D 默认使用会话视口，3D 用正交投影
（yaw/pitch）。PNG 缺失依赖时明确返回 ``E_UNSUPPORTED``，不静默降级。
"""

from __future__ import annotations

import base64
import importlib.util
import math
from typing import Any, Dict, List, Optional, Tuple

from kernel.construction import Construction
from kernel.elements import GeoError
from kernel.svg_io import export_svg, export_svg3d

from .errors import AgentError, classify

DEFAULT_VIEW: Tuple[float, float, float, float] = (-10.0, 10.0, -7.0, 7.0)
DEFAULT_WIDTH = 1000
DEFAULT_HEIGHT = 700
DEFAULT_YAW = -0.62
DEFAULT_PITCH = -0.52
MIN_SIZE = 100
MAX_SIZE = 3000


def _number(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise AgentError("E_BAD_ARGS", "%s 必须是数值" % name)
    number = float(value)
    if not math.isfinite(number):
        raise AgentError("E_BAD_ARGS", "%s 必须是有限数" % name)
    return number


def normalize_view(view: Any) -> Tuple[float, float, float, float]:
    """校验 [xmin,xmax,ymin,ymax]；返回 float 四元组。"""
    if view is None:
        return DEFAULT_VIEW
    if not isinstance(view, (list, tuple)) or len(view) != 4:
        raise AgentError(
            "E_BAD_ARGS",
            "view 必须是 [xmin,xmax,ymin,ymax] 四个数",
            hint="示例: [-10, 10, -7, 7]",
        )
    xmin, xmax, ymin, ymax = (
        _number(value, "view[%d]" % index) for index, value in enumerate(view)
    )
    if xmax <= xmin or ymax <= ymin:
        raise AgentError("E_BAD_ARGS", "view 必须满足 xmax>xmin 且 ymax>ymin")
    return (xmin, xmax, ymin, ymax)


def _size(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise AgentError("E_BAD_ARGS", "%s 必须是整数" % name)
    if value < MIN_SIZE or value > MAX_SIZE:
        raise AgentError(
            "E_BAD_ARGS",
            "%s 超出范围（%d–%d）" % (name, MIN_SIZE, MAX_SIZE),
        )
    return value


def _to_png(svg: str, width: int, height: int) -> bytes:
    if importlib.util.find_spec("cairosvg") is None:
        raise AgentError(
            "E_UNSUPPORTED",
            "PNG 渲染需要可选依赖 cairosvg",
            hint="安装 `pip install cairosvg`，或改用 format=\"svg\"",
        )
    import cairosvg

    try:
        return cairosvg.svg2png(
            bytestring=svg.encode("utf-8"), output_width=width, output_height=height
        )
    except Exception as exc:  # cairosvg 内部错误不应伪装成参数错误
        raise AgentError("E_INTERNAL", "PNG 渲染失败: " + str(exc)) from exc


def render(
    cons: Construction,
    fmt: str = "svg",
    view: Any = None,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    mode: Optional[str] = None,
    yaw: Optional[float] = None,
    pitch: Optional[float] = None,
) -> Dict[str, Any]:
    """渲染当前构造；返回可直接放进 MCP content 的文本/图片数据。"""
    if not isinstance(fmt, str) or fmt.lower() not in ("svg", "png"):
        raise AgentError("E_BAD_ARGS", "format 必须是 svg 或 png")
    fmt = fmt.lower()
    w = _size(width, "width")
    h = _size(height, "height")

    if mode is None:
        mode = "3d" if yaw is not None or pitch is not None else "2d"
    if not isinstance(mode, str) or mode.lower() not in ("2d", "3d"):
        raise AgentError("E_BAD_ARGS", "mode 必须是 2d 或 3d")
    mode = mode.lower()

    try:
        if mode == "3d":
            yaw_v = DEFAULT_YAW if yaw is None else _number(yaw, "yaw")
            pitch_v = DEFAULT_PITCH if pitch is None else _number(pitch, "pitch")
            svg = export_svg3d(cons, w, h, yaw_v, pitch_v)
            view_out: Optional[List[float]] = None
        else:
            view_t = normalize_view(view)
            svg = export_svg(cons, view_t, w, h)
            view_out = list(view_t)
    except GeoError as exc:
        raise classify(exc) from exc

    common: Dict[str, Any] = {
        "mode": mode,
        "width": w,
        "height": h,
        "view": view_out,
    }
    if fmt == "png":
        png = _to_png(svg, w, h)
        return {
            "format": "png",
            "mimeType": "image/png",
            "base64": base64.b64encode(png).decode("ascii"),
            "bytes": len(png),
            **common,
        }
    return {
        "format": "svg",
        "mimeType": "image/svg+xml",
        "svg": svg,
        "bytes": len(svg.encode("utf-8")),
        **common,
    }
