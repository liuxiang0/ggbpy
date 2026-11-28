"""2D/3D 渲染适配：SVG 走内核导出器，PNG 用 cairosvg 或 ImageMagick。

MCP 工具只返回内容，不写文件路径；2D 默认使用会话视口，3D 用正交投影
（yaw/pitch）。PNG 依次尝试 cairosvg → ImageMagick convert/magick；都不可用时
明确返回 ``E_UNSUPPORTED``，不静默降级。
"""

from __future__ import annotations

import base64
import importlib.util
import math
import shutil
import subprocess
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


def normalize_axes(axes: Any, mode: str) -> Tuple[str, ...]:
    """归一化坐标轴集合：默认全部；只保留当前维度支持的轴。"""
    if axes is None:
        raw = ["x", "y"] if mode == "2d" else ["x", "y", "z"]
    elif isinstance(axes, str):
        low = axes.strip().lower()
        if low in ("", "all"):
            raw = ["x", "y", "z"]
        elif low in ("none", "off", "false"):
            raw = []
        else:
            raw = [part for part in low.replace(",", " ").split() if part]
    elif isinstance(axes, (list, tuple)):
        raw = list(axes)
    else:
        raise AgentError("E_BAD_ARGS", "axes 必须是数组或字符串")
    allowed = ("x", "y") if mode == "2d" else ("x", "y", "z")
    out: List[str] = []
    for item in raw:
        if not isinstance(item, str) or item.strip().lower() not in ("x", "y", "z"):
            raise AgentError("E_BAD_ARGS", "axes 只能包含 x/y/z", hint="例如 axes=[\"x\",\"z\"]")
        name = item.strip().lower()
        if name in allowed and name not in out:
            out.append(name)
    return tuple(out)


def _fit_view(cons: Construction, width: int, height: int,
              axes: Tuple[str, ...]) -> Optional[Tuple[float, float, float, float]]:
    """按有限对象包围盒自动取景；显示坐标系时把原点纳入视野。"""
    xs: List[float] = []
    ys: List[float] = []
    for el in cons.elements.values():
        if getattr(el, "visible", True) is False:
            continue
        kind = getattr(el, "kind", "")
        if kind == "point":
            if getattr(el, "z", None) is not None:
                continue
            xs.append(float(el.x)); ys.append(float(el.y))
        elif kind == "segment":
            xs.extend([float(el.x1), float(el.x2)]); ys.extend([float(el.y1), float(el.y2)])
        elif kind in ("circle", "arc", "sector", "semicircle"):
            cx, cy, r = float(getattr(el, "cx", 0)), float(getattr(el, "cy", 0)), float(getattr(el, "r", 0))
            xs.extend([cx - r, cx + r]); ys.extend([cy - r, cy + r])
        elif kind == "polygon":
            xs.extend(float(v) for v in getattr(el, "xs", []))
            ys.extend(float(v) for v in getattr(el, "ys", []))
        elif kind in ("text", "label") and hasattr(el, "x") and hasattr(el, "y"):
            xs.append(float(el.x)); ys.append(float(el.y))
    if not xs:
        return None
    if axes:
        xs.extend([0.0, 0.0]); ys.extend([0.0, 0.0])
    pad = 0.08
    xmin, xmax = min(xs), max(xs)
    ymin, ymax = min(ys), max(ys)
    dx = max(xmax - xmin, 1.0) * (1.0 + 2.0 * pad)
    dy = max(ymax - ymin, 1.0) * (1.0 + 2.0 * pad)
    target = float(width) / float(height)
    if dx / dy < target:
        dx = dy * target
    else:
        dy = dx / target
    cx = (xmin + xmax) / 2.0
    cy = (ymin + ymax) / 2.0
    return (cx - dx / 2.0, cx + dx / 2.0, cy - dy / 2.0, cy + dy / 2.0)


def _size(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise AgentError("E_BAD_ARGS", "%s 必须是整数" % name)
    if value < MIN_SIZE or value > MAX_SIZE:
        raise AgentError(
            "E_BAD_ARGS",
            "%s 超出范围（%d–%d）" % (name, MIN_SIZE, MAX_SIZE),
        )
    return value


PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
PNG_TIMEOUT = 30


def _png_with_convert(svg: str, width: int, height: int) -> Optional[bytes]:
    """用 ImageMagick 的 convert/magick 从 stdin 转 PNG；不可用返回 None。"""
    exe = shutil.which("convert") or shutil.which("magick")
    if exe is None:
        return None
    try:
        proc = subprocess.run(
            [exe, "svg:-", "png:-"],
            input=svg.encode("utf-8"),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=PNG_TIMEOUT,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise AgentError("E_INTERNAL", "ImageMagick PNG 渲染失败: " + str(exc)) from exc
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip().splitlines()
        message = detail[-1] if detail else "unknown error"
        raise AgentError(
            "E_INTERNAL",
            "ImageMagick PNG 渲染失败: " + message,
            hint="检查 ImageMagick 的 SVG delegate/安全策略，或安装 cairosvg",
        )
    if not proc.stdout.startswith(PNG_MAGIC):
        raise AgentError("E_INTERNAL", "ImageMagick 未返回有效 PNG")
    return proc.stdout


def _to_png(svg: str, width: int, height: int) -> bytes:
    failures: List[str] = []
    if importlib.util.find_spec("cairosvg") is not None:
        try:
            import cairosvg

            return cairosvg.svg2png(
                bytestring=svg.encode("utf-8"), output_width=width, output_height=height
            )
        except Exception as exc:  # 继续尝试 ImageMagick，避免单后端故障
            failures.append("cairosvg: " + str(exc))

    converted = _png_with_convert(svg, width, height)
    if converted is not None:
        return converted

    if failures:
        raise AgentError(
            "E_INTERNAL",
            "PNG 渲染失败: " + "; ".join(failures),
            hint="安装 cairosvg 或 ImageMagick，或改用 format=\"svg\"",
        )
    raise AgentError(
        "E_UNSUPPORTED",
        "PNG 渲染需要 cairosvg 或 ImageMagick（convert/magick）",
        hint="安装 `pip install cairosvg` 或系统 ImageMagick，或改用 format=\"svg\"",
    )


def render(
    cons: Construction,
    fmt: str = "svg",
    view: Any = None,
    width: int = DEFAULT_WIDTH,
    height: int = DEFAULT_HEIGHT,
    mode: Optional[str] = None,
    yaw: Optional[float] = None,
    pitch: Optional[float] = None,
    axes: Any = None,
    fit: bool = True,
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
    axis_set = normalize_axes(axes, mode)

    try:
        if mode == "3d":
            yaw_v = DEFAULT_YAW if yaw is None else _number(yaw, "yaw")
            pitch_v = DEFAULT_PITCH if pitch is None else _number(pitch, "pitch")
            svg = export_svg3d(cons, w, h, yaw_v, pitch_v, axes=axis_set)
            view_out: Optional[List[float]] = None
        else:
            if view is not None:
                view_t = normalize_view(view)
            elif fit:
                fitted = _fit_view(cons, w, h, axis_set)
                view_t = fitted if fitted is not None else DEFAULT_VIEW
            else:
                view_t = DEFAULT_VIEW
            svg = export_svg(cons, view_t, w, h, axes=axis_set, grid=bool(axis_set))
            view_out = list(view_t)
    except GeoError as exc:
        raise classify(exc) from exc

    common: Dict[str, Any] = {
        "mode": mode,
        "width": w,
        "height": h,
        "view": view_out,
        "axes": list(axis_set),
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
