"""MCP tools/list 的静态 schema（v0）。

覆盖 v0 的 21 个工具；schema 是给客户端的提示，真正的类型校验在
agent/tools.py。
"""

from __future__ import annotations

from typing import Any, Dict, List

TOOL_DEFS: List[Dict[str, Any]] = [
    {
        "name": "ggb_session",
        "description": "查看当前几何会话：对象数、撤销/重做深度、摘要 digest 与上限。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "ggb_apply",
        "description": "执行单条 ggbpy 命令（如 A=(1,1) / s=Segment[A,B]）。不确定命令时先用 ggb_commands 查签名；dry_run=true 只试跑不改变状态。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "command": {"type": "string", "description": "单行 ggbpy 命令"},
                "dry_run": {"type": "boolean", "default": False},
            },
            "required": ["command"],
            "additionalProperties": False,
        },
    },
    {
        "name": "ggb_batch",
        "description": "批量执行命令。不确定命令时先用 ggb_commands 查签名；默认 atomic=true：任一行失败整体回滚并还原撤销栈；atomic=false 与 /api/batch 一致（错误行继续）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "commands": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": 200,
                    "description": "命令数组；与 script 二选一",
                },
                "script": {"type": "string", "description": "多行命令脚本；与 commands 二选一"},
                "atomic": {"type": "boolean", "default": True},
                "dry_run": {"type": "boolean", "default": False},
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "ggb_validate",
        "description": "在快照上试跑命令，返回逐行结果与预计创建标签；不改变当前构造、不产生撤销步。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "commands": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 200},
            },
            "required": ["commands"],
            "additionalProperties": False,
        },
    },
    {
        "name": "ggb_inspect",
        "description": "语义查询：返回标签/kind/free/defn/deps/value/style/error，不含前端 draw() 大 payload。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "labels": {"type": "array", "items": {"type": "string"}, "description": "省略则返回全部"},
                "include": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["defn", "deps", "value", "style"]},
                    "description": "默认四项全含",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "ggb_trace",
        "description": "导出 Construction Protocol：按创建顺序返回 label/kind/defn/deps/free，可重放。",
        "inputSchema": {
            "type": "object",
            "properties": {"include_styles": {"type": "boolean", "default": False}},
            "additionalProperties": False,
        },
    },
    {
        "name": "ggb_move",
        "description": "拖动自由点/数值（对象必须 free 且未锁定）；返回新 digest。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "label": {"type": "string"},
                "x": {"type": "number"},
                "y": {"type": "number"},
                "z": {"type": "number", "description": "3D 点可选"},
            },
            "required": ["label", "x", "y"],
            "additionalProperties": False,
        },
    },
    {
        "name": "ggb_undo",
        "description": "撤销一步（命令粒度），返回是否发生变化。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "ggb_redo",
        "description": "重做一步，返回是否发生变化。",
        "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False},
    },
    {
        "name": "ggb_checkpoint",
        "description": "保存/恢复/列出构造检查点；restore 本身可 undo 回到恢复前状态。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["save", "restore", "list"]},
                "id": {
                    "type": "string",
                    "maxLength": 64,
                    "description": "save 可省略（自动 cpN）；restore 必填",
                },
            },
            "required": ["action"],
            "additionalProperties": False,
        },
    },
    {
        "name": "ggb_render",
        "description": "把当前构造渲染为 SVG 或 PNG。默认自动取景并显示完整 2D/3D 坐标系；用户明确说不要某轴时才用 axes 排除。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "format": {"type": "string", "enum": ["svg", "png"], "default": "svg"},
                "mode": {
                    "type": "string",
                    "enum": ["2d", "3d"],
                    "description": "省略时：传 yaw/pitch 即 3D，否则 2D",
                },
                "view": {
                    "type": "array",
                    "items": {"type": "number"},
                    "minItems": 4,
                    "maxItems": 4,
                    "description": "2D 视口 [xmin,xmax,ymin,ymax]",
                },
                "width": {"type": "integer", "minimum": 100, "maximum": 3000, "default": 1000},
                "height": {"type": "integer", "minimum": 100, "maximum": 3000, "default": 700},
                "yaw": {"type": "number", "description": "3D 水平角，默认 -0.62"},
                "pitch": {"type": "number", "description": "3D 俯仰角，默认 -0.52（负值为俯视）"},
                "axes": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["x", "y", "z"]},
                    "description": "要显示的坐标轴，默认全部；只隐藏用户明确排除的轴（如不要 y 轴传 [\"x\",\"z\"]；空数组表示不要坐标系）",
                },
                "fit": {
                    "type": "boolean",
                    "default": True,
                    "description": "2D 自动取景包住有效图形（含原点）；给 view 时以 view 为准",
                },
            },
            "additionalProperties": False,
        },
    },
    {
        "name": "ggb_paper",
        "description": "论文配图：按声明式 spec（commands/title/caption/axes/view/width/height）构造并输出带标题图注的 SVG/PNG，同时返回 LaTeX/Markdown 片段。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "spec": {
                    "type": "object",
                    "description": "commands（必填）、title、caption、filename、width、height、view、fit、axes、mode、yaw、pitch",
                    "properties": {
                        "commands": {"type": "array", "minItems": 1, "items": {"type": "string"}},
                        "title": {"type": "string"},
                        "caption": {"type": "string"},
                        "filename": {"type": "string"},
                        "width": {"type": "integer", "minimum": 100, "maximum": 4000},
                        "height": {"type": "integer", "minimum": 100, "maximum": 4000},
                        "view": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4},
                        "fit": {"type": "boolean"},
                        "axes": {"type": "array", "items": {"type": "string", "enum": ["x", "y", "z"]}},
                        "mode": {"type": "string", "enum": ["2d", "3d"]},
                        "yaw": {"type": "number"},
                        "pitch": {"type": "number"},
                    },
                    "required": ["commands"],
                },
                "format": {"type": "string", "enum": ["svg", "png"], "default": "svg"},
                "filename": {"type": "string", "description": "LaTeX/Markdown 中使用的文件名（不含扩展名）"},
            },
            "required": ["spec"],
            "additionalProperties": False,
        },
    },
    {
        "name": "ggb_export",
        "description": "导出当前构造为 .ggk/.ggb/.json/.ggc 文本；只返回内容，不写文件。",
        "inputSchema": {
            "type": "object",
            "properties": {"format": {"type": "string", "enum": ["ggk", "ggb", "json", "ggc"]}},
            "required": ["format"],
            "additionalProperties": False,
        },
    },
    {
        "name": "ggb_load",
        "description": "导入 .ggk/.ggb/.ggc 文本；先解析到临时构造，失败不改变当前会话。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "data": {"type": "string", "maxLength": 5000000, "description": "文件全文（≤5 MB）"},
                "format": {"type": "string", "enum": ["ggk", "ggb", "json", "ggc"], "description": "省略时自动识别"},
            },
            "required": ["data"],
            "additionalProperties": False,
        },
    },
    {
        "name": "ggb_replay",
        "description": "用 .ggc Figure-as-Code 文本重建当前构造（事务式；失败不改当前会话）。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "data": {"type": "string", "maxLength": 5000000, "description": ".ggc 全文（≤5 MB）"},
            },
            "required": ["data"],
            "additionalProperties": False,
        },
    },
    {
        "name": "ggb_diff",
        "description": "比较当前 Figure 与另一个 .ggc：added/removed/changed/order/view。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "other": {"type": "string", "maxLength": 5000000, "description": "另一个 .ggc 全文"},
            },
            "required": ["other"],
            "additionalProperties": False,
        },
    },
    {
        "name": "ggb_clear",
        "description": "清空当前会话。必须显式传 confirm=true，防止误清。",
        "inputSchema": {
            "type": "object",
            "properties": {"confirm": {"type": "boolean"}},
            "required": ["confirm"],
            "additionalProperties": False,
        },
    },
    {
        "name": "ggb_verify",
        "description": "按几何不变量判卷：exists/point/value/boolean/distance/angle/midpoint/collinear/parallel/perpendicular/concyclic。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "checks": {
                    "type": "array", "minItems": 1, "maxItems": 100,
                    "description": "检查项数组；每项含 kind 及对应字段",
                    "items": {"type": "object"},
                },
                "tol": {"type": "number", "minimum": 1e-12, "maximum": 1e-2, "default": 1e-7},
            },
            "required": ["checks"],
            "additionalProperties": False,
        },
    },
    {
        "name": "ggb_prove",
        "description": "Proof-carrying：对 parallel/perpendicular/collinear/concyclic/congruent/concurrent 生成带符号多项式的证书。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "kind": {"type": "string", "enum": ["parallel", "perpendicular", "collinear", "concyclic", "congruent", "concurrent"]},
                "labels": {"type": "array", "minItems": 2, "maxItems": 4, "items": {"type": "string"}},
            },
            "required": ["kind", "labels"],
            "additionalProperties": False,
        },
    },
    {
        "name": "ggb_check_proof",
        "description": "在当前构造上复查 ggb_prove 证书：构造摘要、结论与状态必须一致。",
        "inputSchema": {
            "type": "object",
            "properties": {"certificate": {"type": "object", "description": "ggb_prove 返回的证书，或 JSON 文本"}},
            "required": ["certificate"],
            "additionalProperties": False,
        },
    },
    {
        "name": "ggb_commands",
        "description": "检索命令目录（名称/显示名/别名/签名）。不确定命令时必须先查；省略 query 返回全部（最多 190），query 支持中文别名/用途关键词。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "大小写不敏感的子串"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 190, "default": 190},
            },
            "additionalProperties": False,
        },
    },
]
