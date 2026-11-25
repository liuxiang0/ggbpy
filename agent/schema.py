"""MCP tools/list 的静态 schema（v0）。

只覆盖第一批工具；render/export/load/checkpoint 在后续批次加入。
schema 是给客户端的提示，真正的类型校验在 agent/tools.py。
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
        "description": "执行单条 ggbpy 命令（如 A=(1,1) / s=Segment[A,B]）。dry_run=true 只试跑不改变状态。",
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
        "description": "批量执行命令。默认 atomic=true：任一行失败整体回滚并还原撤销栈；atomic=false 与 /api/batch 一致（错误行继续）。",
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
        "name": "ggb_commands",
        "description": "检索命令目录（名称/显示名/别名/签名），用于发现 190 条命令。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "大小写不敏感的子串"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 190, "default": 50},
            },
            "additionalProperties": False,
        },
    },
]
