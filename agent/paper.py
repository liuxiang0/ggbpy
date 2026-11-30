"""论文配图流水线：声明式 spec → 构造 → SVG/PNG + LaTeX/Markdown 片段。

定位：把 ggbpy 当作「数学建模/论文插图引擎」，不承诺出版级排版；
标题、图注、LaTeX 环境由本模块生成，正文排版交给 LaTeX/Word。
"""

from __future__ import annotations

import base64
import html
import json
import re
import textwrap
from pathlib import Path
from typing import Any, Dict, List, Optional

from .errors import AgentError
from .render import _to_png
from .session import AgentSession

PAPER_VERSION = 1
DEFAULT_WIDTH = 900
DEFAULT_HEIGHT = 560
MAX_PAPER_BYTES = 8_000_000
_ALLOWED = {
    "commands", "title", "caption", "filename", "width", "height",
    "view", "fit", "axes", "mode", "yaw", "pitch",
}
_OUT_EXT = {"svg": ".svg", "png": ".png"}


def _bad(msg: str, hint: str = "") -> AgentError:
    return AgentError("E_BAD_ARGS", msg, hint=hint)


def _basename(name: Any) -> str:
    raw = name if isinstance(name, str) and name.strip() else "figure"
    raw = Path(raw).name
    raw = re.sub(r"\.(svg|png)$", "", raw, flags=re.I)
    raw = re.sub(r"[^A-Za-z0-9_.-]+", "_", raw).strip("._")
    return raw or "figure"


def _wrap_caption(text: str, width: int) -> List[str]:
    if not text:
        return []
    max_chars = max(20, int((width - 32) / 7.2))
    if " " in text:
        return textwrap.wrap(text, width=max_chars) or [text]
    return [text[i:i + max_chars] for i in range(0, len(text), max_chars)]


def _decorate_svg(svg: str, title: str, caption: str, width: int, height: int) -> tuple[str, int, int]:
    pad = 14
    title_lines = [title] if title else []
    caption_lines = _wrap_caption(caption, width + 2 * pad)
    top = 16 + (28 * len(title_lines) if title_lines else 0)
    bottom = 16 + (18 * len(caption_lines) if caption_lines else 0)
    out_w, out_h = width + 2 * pad, height + top + bottom

    start = svg.find("<svg")
    if start < 0:
        return svg, width, height
    gt = svg.find(">", start)
    end = svg.rfind("</svg>")
    if gt < 0 or end < 0:
        return svg, width, height
    body = svg[gt + 1:end]

    parts = [
        '<?xml version="1.0" encoding="utf-8"?>\n',
        '<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d">'
        % (out_w, out_h, out_w, out_h),
        '<rect width="100%" height="100%" fill="#ffffff"/>',
    ]
    for i, line in enumerate(title_lines):
        parts.append(
            '<text x="%d" y="%d" text-anchor="middle" font-family="Georgia, \'Times New Roman\', SimSun, \'WenQuanYi Zen Hei\', serif" '
            'font-size="20" font-weight="700" fill="#111111">%s</text>'
            % (out_w // 2, 28 + i * 28, html.escape(line))
        )
    parts.append('<g transform="translate(%d,%d)">' % (pad, top))
    parts.append(body)
    parts.append("</g>")
    for i, line in enumerate(caption_lines):
        parts.append(
            '<text x="%d" y="%d" text-anchor="middle" font-family="Georgia, \'Times New Roman\', SimSun, \'WenQuanYi Zen Hei\', serif" '
            'font-size="13" fill="#444444">%s</text>'
            % (out_w // 2, top + height + 22 + i * 18, html.escape(line))
        )
    parts.append("</svg>")
    return "".join(parts), out_w, out_h


def _latex(filename: str, fmt: str, caption: str, title: str) -> str:
    path = filename + _OUT_EXT[fmt]
    lines = ["\\begin{figure}[htbp]", "  \\centering",
             "  \\includegraphics[width=\\linewidth]{%s}" % path]
    if caption:
        lines.append("  \\caption{%s}" % caption)
    lines.append("\\end{figure}")
    return "\n".join(lines)


def build(spec: Any, session: Optional[AgentSession] = None,
          fmt: str = "svg", filename: Optional[str] = None) -> Dict[str, Any]:
    """执行声明式 spec，返回 SVG/PNG、LaTeX 与 Markdown 片段。

    spec 字段：commands（必填）、title、caption、filename、width、height、
    view、fit、axes、mode、yaw、pitch。
    """
    if not isinstance(spec, dict):
        raise _bad("spec 必须是对象")
    extra = sorted(set(spec) - _ALLOWED)
    if extra:
        raise _bad("未知 spec 字段: " + ", ".join(extra), "允许: " + ", ".join(sorted(_ALLOWED)))
    commands = spec.get("commands")
    if (not isinstance(commands, list) or not commands
            or any(not isinstance(c, str) or not c.strip() for c in commands)):
        raise _bad("commands 必须是非空字符串数组")

    fmt = (fmt or "svg").lower()
    if fmt not in ("svg", "png"):
        raise _bad("format 必须是 svg 或 png")
    title = spec.get("title", "")
    caption = spec.get("caption", "")
    if not isinstance(title, str) or not isinstance(caption, str):
        raise _bad("title/caption 必须是字符串")

    width = spec.get("width", DEFAULT_WIDTH)
    height = spec.get("height", DEFAULT_HEIGHT)
    for key, value in (("width", width), ("height", height)):
        if isinstance(value, bool) or not isinstance(value, int) or not (100 <= value <= 4000):
            raise _bad("%s 必须是 100–4000 的整数" % key)
    view = spec.get("view")
    if view is not None:
        if (not isinstance(view, list) or len(view) != 4
                or any(isinstance(v, bool) or not isinstance(v, (int, float)) for v in view)):
            raise _bad("view 必须是 [xmin,xmax,ymin,ymax] 四个数")
    fit = spec.get("fit", True)
    if not isinstance(fit, bool):
        raise _bad("fit 必须是布尔值")
    axes = spec.get("axes")
    if axes is not None and (not isinstance(axes, list)
                             or any(not isinstance(a, str) for a in axes)):
        raise _bad("axes 必须是字符串数组")
    mode = spec.get("mode")
    if mode is not None and (not isinstance(mode, str) or mode.lower() not in ("2d", "3d")):
        raise _bad("mode 必须是 2d 或 3d")
    yaw, pitch = spec.get("yaw"), spec.get("pitch")
    for key, value in (("yaw", yaw), ("pitch", pitch)):
        if value is not None and (isinstance(value, bool) or not isinstance(value, (int, float))):
            raise _bad("%s 必须是数值" % key)

    target = session if session is not None else AgentSession()
    result = target.batch(commands, atomic=True)
    rendered = target.render(fmt="svg", view=view, width=width, height=height,
                             mode=mode, yaw=yaw, pitch=pitch, axes=axes, fit=fit)
    svg, out_w, out_h = _decorate_svg(rendered["svg"], title, caption, width, height)
    if len(svg.encode("utf-8")) > MAX_PAPER_BYTES:
        raise AgentError("E_LIMIT", "配图 SVG 超过 %d 字节" % MAX_PAPER_BYTES)
    base = _basename(filename if filename is not None else spec.get("filename", "figure"))
    payload: Dict[str, Any] = {
        "format": fmt,
        "width": out_w,
        "height": out_h,
        "commands": len(commands),
        "created": result.get("created", []),
        "state": target.status(),
        "latex": _latex(base, fmt, caption, title),
        "markdown": "![%s](%s)" % (title or base, base + _OUT_EXT[fmt]),
    }
    if fmt == "png":
        png = _to_png(svg, out_w, out_h)
        if len(png) > MAX_PAPER_BYTES:
            raise AgentError("E_LIMIT", "配图 PNG 超过 %d 字节" % MAX_PAPER_BYTES)
        payload.update({"mimeType": "image/png", "base64": base64.b64encode(png).decode("ascii"),
                        "bytes": len(png)})
    else:
        payload.update({"mimeType": "image/svg+xml", "svg": svg,
                        "bytes": len(svg.encode("utf-8"))})
    return payload


def save(spec: Any, out: str, fmt: Optional[str] = None) -> Dict[str, Any]:
    """CLI 辅助：按扩展名推断格式并写文件。"""
    path = Path(out)
    target = (fmt or path.suffix.lstrip(".") or "svg").lower()
    result = build(spec, fmt=target, filename=path.stem)
    if target == "png":
        path.write_bytes(base64.b64decode(result["base64"]))
    else:
        path.write_text(result["svg"], encoding="utf-8")
    result["path"] = str(path)
    return result


def main(argv: Optional[List[str]] = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="ggbpy 论文配图：spec JSON → SVG/PNG")
    parser.add_argument("spec", help="spec JSON 文件")
    parser.add_argument("-o", "--out", default="figure.svg", help="输出文件（.svg/.png）")
    parser.add_argument("--format", choices=("svg", "png"), help="覆盖输出格式")
    args = parser.parse_args(argv)
    spec = json.loads(Path(args.spec).read_text(encoding="utf-8"))
    result = save(spec, args.out, args.format)
    print("配图: %s (%dx%d, %d bytes)" % (result["path"], result["width"],
                                          result["height"], result["bytes"]))
    print(result["latex"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
