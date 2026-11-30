#!/usr/bin/env python3
"""Proof-carrying Geometry：证书生成与复查。"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from agent.errors import AgentError  # noqa: E402
from agent.proof import build_certificate, parse_certificate, verify_certificate  # noqa: E402
from agent.schema import TOOL_DEFS  # noqa: E402
from agent.sdk import GGBSession  # noqa: E402
from agent.session import AgentSession  # noqa: E402
from agent.tools import call_tool  # noqa: E402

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


def raises_code(fn, code: str) -> tuple[bool, str]:
    try:
        fn()
    except AgentError as exc:
        return exc.code == code, "%s: %s" % (exc.code, exc.message)
    except Exception as exc:  # noqa: BLE001
        return False, "%s: %s" % (exc.__class__.__name__, exc)
    return False, "未抛错"


def main() -> int:
    s = AgentSession()
    s.batch([
        "A=(0,0)", "B=(4,0)", "C=(2,3)",
        "D=Midpoint[A,B]", "E=Midpoint[A,C]",
        "s1=Segment[D,E]", "s2=Segment[B,C]",
    ])
    cert = build_certificate(s.cons, "parallel", ["s1", "s2"])
    check("中点定理 parallel 证书为 proved", cert["status"] == "proved", cert["detail"][:60])
    check("证书含 conclusion/normalized/steps",
          bool(cert["conclusion"]) and bool(cert["normalized"]) and len(cert["steps"]) == 2)
    check("证书 construction_digest 可复查",
          isinstance(cert["construction_digest"], str) and len(cert["construction_digest"]) == 16)
    check("证书可被 verify_certificate 复查", verify_certificate(s.cons, cert)["ok"] is True)

    json_cert = json.dumps(cert, ensure_ascii=False)
    check("证书 JSON 往返", parse_certificate(json_cert)["status"] == "proved")

    col = build_certificate(s.cons, "collinear", ["A", "D", "B"])
    check("collinear 证书为 proved", col["status"] == "proved", col["detail"][:60])

    bad = build_certificate(s.cons, "concyclic", ["A", "B", "C", "D"])
    check("错误命题为 disproved", bad["status"] == "disproved", bad["detail"][:60])

    tampered = dict(cert)
    tampered["status"] = "disproved"
    check("篡改状态被拒绝", verify_certificate(s.cons, tampered)["ok"] is False)

    s2 = AgentSession()
    s2.batch(["A=(0,0)", "B=(4,0)", "C=(2,3)", "D=(5,5)"])
    check("构造变化后证书失效",
          verify_certificate(s2.cons, cert)["ok"] is False)

    bad_kind, detail = raises_code(
        lambda: build_certificate(s.cons, "nope", ["s1", "s2"]), "E_BAD_ARGS")
    check("未知证明目标 E_BAD_ARGS", bad_kind, detail)
    missing, detail = raises_code(
        lambda: build_certificate(s.cons, "parallel", ["s1", "Z"]), "E_NOT_FOUND")
    check("缺对象 E_NOT_FOUND", missing, detail)
    wrong_n, detail = raises_code(
        lambda: build_certificate(s.cons, "parallel", ["s1"]), "E_BAD_ARGS")
    check("标签数不符 E_BAD_ARGS", wrong_n, detail)

    tool = call_tool(s, "ggb_prove", {"kind": "parallel", "labels": ["s1", "s2"]})
    check("ggb_prove 工具返回证书", tool["ok"] is True and tool["data"]["status"] == "proved")
    checked = call_tool(s, "ggb_check_proof", {"certificate": tool["data"]})
    check("ggb_check_proof 工具通过", checked["ok"] is True and checked["data"]["ok"] is True)
    bad_check = call_tool(s, "ggb_check_proof", {"certificate": tampered})
    check("ggb_check_proof 拒绝篡改", bad_check["ok"] is True and bad_check["data"]["ok"] is False)

    names = [x["name"] for x in TOOL_DEFS]
    check("工具总数 21 且含 prove/check_proof",
          len(names) == 21 and "ggb_prove" in names and "ggb_check_proof" in names, str(len(names)))

    sdk = GGBSession()
    sdk.run("A=(0,0)", "B=(4,0)", "C=(2,3)", "D=Midpoint[A,B]", "E=Midpoint[A,C]",
            "s1=Segment[D,E]", "s2=Segment[B,C]")
    sdk_cert = sdk.prove("parallel", ["s1", "s2"])
    check("SDK.prove/verify_proof 可用",
          sdk_cert["status"] == "proved" and sdk.verify_proof(sdk_cert)["ok"] is True)

    print("\n=== 结果: %d 通过 / %d 失败 ===" % (PASS, FAIL))
    if FAILED:
        print("失败项: " + ", ".join(FAILED))
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
