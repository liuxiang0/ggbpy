#!/usr/bin/env python3
"""Python/Jupyter SDK（GGBSession）自检。"""

from __future__ import annotations

import base64
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.sdk import GGBSession  # noqa: E402

PASS = 0
FAIL = 0
FAILED: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    global PASS, FAIL
    if cond:
        PASS += 1
        print("  OK   %s%s" % (name, ("  [%s]" % detail) if detail else ""))
    else:
        FAIL += 1
        FAILED.append(name)
        print("  FAIL %s%s" % (name, ("  [%s]" % detail) if detail else ""))


def main() -> int:
    s = GGBSession()
    check("空会话 repr", "GGBSession(objects=0" in repr(s), repr(s))
    check("空会话 count=0", s.count == 0, str(s.count))

    created = s.run("A=(0,0)", "B=(4,0)", "C=(0,3)", "t=Polygon[A,B,C]")
    check("run 返回 created", created == ["A", "B", "C", "t"], str(created))
    check("run 后 count=4", s.count == 4, str(s.count))

    svg = s._repr_svg_()
    check("_repr_svg_ 返回 SVG", isinstance(svg, str) and svg.startswith("<?xml"), (svg or "")[:30])
    check("SVG 含默认坐标轴", 'data-axes="x,y"' in s.svg())
    raw = s.png(width=240, height=160)
    check("png 返回 PNG 魔数", raw.startswith(b"\x89PNG\r\n\x1a\n") and len(raw) > 1000,
          "bytes=%d" % len(raw))

    with tempfile.TemporaryDirectory(prefix=".sdk-test-", dir=ROOT) as tmp:
        p = s.save(Path(tmp) / "demo.svg")
        check("save svg", p.is_file() and p.read_text(encoding="utf-8").startswith("<?xml"))
        p = s.save(Path(tmp) / "demo.png")
        check("save png", p.is_file() and p.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))

    ggc = s.to_ggc()
    check("to_ggc 是 Figure JSON", '"format": "ggc"' in ggc and '"steps"' in ggc,
          "%d bytes" % len(ggc))
    s2 = GGBSession.load_ggc(ggc)
    check("load_ggc 对象数", s2.count == 4, str(s2.count))
    check("load_ggc digest 一致", s.inspect()["digest"] == s2.inspect()["digest"])
    check("自 diff equal", s2.diff(ggc)["equal"] is True, str(s2.diff(ggc))[:80])

    s.run("D=(2,2)")
    d = s.diff(ggc)
    check("diff 报 added D", d["added"] == ["D"], str(d.get("added")))

    s.checkpoint("save", "base")
    s.undo()
    check("undo 回 4 对象", s.count == 4, str(s.count))
    s.redo()
    check("redo 回 5 对象", s.count == 5, str(s.count))
    s.checkpoint("restore", "base")
    check("checkpoint restore 回 5", s.count == 5, str(s.count))

    one = s.inspect(["A"])
    check("inspect 指定对象", len(one["elements"]) == 1 and one["elements"][0]["label"] == "A",
          str(one)[:80])
    check("commands 目录非空", len(s.commands()) >= 190, str(len(s.commands())))

    with GGBSession() as ctx:
        ctx.run("P=(1,1)")
        check("context manager", ctx.count == 1, str(ctx.count))

    s.clear()
    check("clear 清空", s.count == 0, str(s.count))

    print("\n=== 结果: %d 通过 / %d 失败 ===" % (PASS, FAIL))
    if FAILED:
        print("失败项: " + ", ".join(FAILED))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
