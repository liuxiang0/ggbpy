# ggbpy Agent 架构设计（MCP 优先）

> 状态：**v0.1 设计稿 + v0 首批实现**（2026-11-25） · 范围：设计与首批实现说明
> 目标：让 LLM/Agent 通过 **MCP（Model Context Protocol）** 安全、可验证地构建、检查、渲染几何
> 读者：内核/服务端/前端开发者，以及 DSH、Claude Desktop、Cursor 等 MCP 客户端集成方

---

## 0. 摘要

ggbpy 已经是一个 **API-first 的确定性几何内核**：190 条命令、237 个别名、DAG 增量重算、快照撤销、2245 条断言（1927 平台 + 312 Agent）。它缺的不是几何能力，而是一层 **Agent Adapter**。

本设计选择：

1. **MCP 优先**：先做本地 `stdio` MCP server，把内核包装成一组稳定、可发现、可验证的工具。
2. **进程内内核**：MCP server 直接 `import kernel`，不经过 8090 HTTP；没有端口、没有鉴权、没有网络抖动。
3. **可验证闭环**：每次构造都走 `validate → apply/batch → inspect → render → verify`，失败可回滚。
4. **薄适配层**：新增 `agent/` 包，不改内核语义；只补 `inspect`、`trace`、`render`、原子 batch 等适配能力。
5. **六方向渐进**：MCP → Construction Protocol / SDK → 判卷 / 证明 → 建模配图，每一阶段都可单独交付。

一句话：**把 ggbpy 做成 Agent-native 的几何工具服务，而不是“带聊天框的 GeoGebra”。**

### 0.1 实现状态（2026-11-26）

- 已落地 `agent/` 包：`AgentSession`、语义 `inspect`、`trace`、**21 个工具**、stdio + Streamable HTTP MCP、**13 个错误码**、**91 条单测**（`devtools/test_agent.py`）+ **17 条契约断言**（`devtools/test_agent_contract.py`）+ **50 条黄金任务**（`agent/eval`）+ **5 个 share 示例 32 条断言**（`devtools/test_share_ggk.py`）+ **Figure-as-Code 29 条断言**（`devtools/test_agent_figure.py`）+ **SDK 21 条断言**（`devtools/test_agent_sdk.py`）+ **不变量判卷 13 条断言**（`devtools/test_agent_verify.py`）+ **Proof-carrying 17 条断言**（`devtools/test_agent_proof.py`）+ **论文配图 25 条断言**（`devtools/test_agent_paper.py`）+ **基准 15 条断言**（`devtools/test_agent_bench.py`）。
- 已补内核 `Construction.discard_last_history()`；`ggb_move` 进撤销历史。
- M1 已完成：`ggb_checkpoint` / `ggb_render` / `ggb_export` / `ggb_load`，SVG 2D/3D 可视。
- M2 HTTP 已完成（2026-11-26）：`POST /mcp`、`Mcp-Session-Id`、SSE、CORS、Bearer token、`/healthz`。
- 尚未实现（M3）：100+ 条更大规模评测、3D 证明、更完整的 Jupyter notebook 示例。

---

## 1. 背景与约束

### 1.1 已有能力（实测）

| 能力 | 事实 | 对 Agent 的价值 |
|---|---|---|
| 纯 Python 内核 | `kernel/` 可脱离 FastAPI；`Construction().process("A=(1,1)")` 进程内可用 | headless、可嵌入、可单测 |
| 命令语言 | `COMMANDS=190`、`ALIASES=237`，`SPECS` 单一来源 | LLM 生成结构化文本的天然接口 |
| DAG | 对象 = `(deps, compute_fn)`；拖自由点沿拓扑序增量重算 | 结果确定、可解释、可回放 |
| 撤销 | 快照式；`UNDO_LIMIT=200`；`snapshot()/restore()` | Agent 可回滚错误构造 |
| 序列化 | `.ggk`（JSON）、`.ggb`（XML）、`.ggs`（脚本） | 可持久化、可交换、可回归 |
| 渲染 | `kernel/svg_io.py:17 export_svg`、`:536 export_svg3d` | 2D/3D 视觉反馈 |
| 质量 | 11 步检测、2245 断言（含 Agent 312） | 适配层可复用同一套回归门禁 |

### 1.2 为什么是 MCP，而不是“让 Agent 点 GUI”

- **GUI 代理慢且脆**：截图、定位按钮、等待动画，每一步都可能失败；ggbpy 的 API 优势完全浪费。
- **MCP 是标准工具面**：客户端只需发现 `tools/list`，就能调用；不绑定某个模型或框架。
- **进程内执行快**：一次 `ggb_apply` 是函数调用，不是 HTTP 往返。
- **可验证**：工具返回结构化状态，Verifier 可以程序化检查，不依赖“看起来对”。

### 1.3 目标 / 非目标

**目标（v0）**

- 一个本地 MCP server，支持 `stdio`，可被 DSH / Claude Desktop / Cursor 启动。
- 15 个左右的高层工具，覆盖“构造—检查—渲染—回滚—导入导出”。
- 原子 batch、结构化错误、语义 `inspect`、SVG/PNG 渲染、Construction Trace。
- 50 条黄金任务的评测骨架。
- 对现有内核零破坏；所有新增代码在 `agent/`，检测仍全绿。

**非目标（v0）**

- 不做 GUI 点击代理。
- 不做多租户云服务、计费、账号体系。
- 不做完整 GeoGebra 功能对齐。
- 不把 190 条命令逐条手工写 schema；先覆盖 Top 40 + 通用 `ggb_apply`。
- 不在 v0 做形式化证明证书（方向 5 后续）。

### 1.4 术语

| 术语 | 含义 |
|---|---|
| Session | 一个独立的 `Construction` 实例及其撤销栈、检查点 |
| Tool | MCP 暴露的可调用函数，如 `ggb_batch` |
| Resource | MCP 只读资源，如 `ggbpy://state` |
| Prompt | MCP 预置提示模板，如 `construct` |
| Trace | 构造协议：按创建顺序记录 `label/defn/deps/free` |
| Verifier | 程序化检查器：不变量、依赖一致性、Proof |
| Digest | 构造状态摘要（label+defn 的 SHA-256），用于比对/缓存 |

---

## 2. 总体架构

```text
┌────────────────────┐        MCP / JSON-RPC (stdio)        ┌─────────────────────┐
│  Agent / LLM       │ ───────────────────────────────────▶ │  ggbpy MCP server   │
│  DSH / Claude / …  │ ◀─────────────────────────────────── │  agent/mcp_server.py│
└────────────────────┘   tools / resources / prompts        └──────────┬──────────┘
                                                                        │ in-process
                                                              ┌─────────▼──────────┐
                                                              │ AgentSession       │
                                                              │ Construction + lock│
                                                              │ checkpoints        │
                                                              └─────────┬──────────┘
                                        ┌───────────────────────────────┼───────────────────────────────┐
                                  ┌─────▼─────┐                  ┌──────▼──────┐                  ┌─────▼─────┐
                                  │ inspect   │                  │  render     │                  │  trace    │
                                  │ 语义状态  │                  │ SVG / PNG   │                  │ 构造协议  │
                                  └───────────┘                  └─────────────┘                  └───────────┘
```

### 2.1 三种部署形态

| 形态 | 传输 | 适用 | 状态 |
|---|---|---|---|
| **A. 本地 stdio**（推荐） | 标准输入/输出，一行一个 JSON-RPC | 单用户、DSH/Claude Desktop 本地 | v0 主目标 |
| **B. Streamable HTTP** | `POST /mcp` + SSE，`Mcp-Session-Id` | 团队共享、远程 Agent、多会话 | v1 |
| **C. Python SDK** | 直接 `import agent` | Jupyter、脚本、评测 | 已完成（方向 3，2026-11-30） |

v0 只做 A；B/C 复用同一个 `AgentSession` 和工具 handler，避免两套逻辑。

### 2.2 一次工具调用的数据流

```text
LLM 生成 {name:"ggb_batch", arguments:{commands:[...]}}
  → MCP server 校验 JSON / schema
  → AgentSession 加锁
  → 记录 checkpoint
  → kernel 逐行执行（process_line）
  → 成功：返回 created + state_digest
  → 失败：restore(checkpoint)，返回带 code/hint/line 的错误
  → 释放锁
```

---

## 3. MCP 服务详细设计

### 3.1 协议与传输

- **协议**：MCP / JSON-RPC 2.0；版本在 `initialize` 握手中协商，服务端返回自身支持的版本。
- **stdio**：每条消息一行 UTF-8 JSON；**stdout 只写协议消息**，日志走 stderr。
- **生命周期**：

```text
client → initialize {protocolVersion, capabilities, clientInfo}
server → {protocolVersion, capabilities:{tools,resources,prompts}, serverInfo}
client → notifications/initialized
client → tools/list
server → {tools:[...]}
client → tools/call {name, arguments}
server → {content:[...], structuredContent?:{...}, isError?:false}
```

- **Streamable HTTP（M2 已实现）**：单端点 `POST /mcp`，支持 `Accept: application/json` 或 `text/event-stream`；`Mcp-Session-Id` 映射到 `AgentSession`；Bearer token 鉴权；`DELETE /mcp` 结束会话，`GET /healthz` 健康检查。
- **取消/超时**：尊重 `notifications/cancelled`；工具级超时（构造 10s、渲染 30s、导入 60s）。

### 3.2 进程与会话模型

**v0 推荐：一个 MCP server 进程 = 一个 Agent 会话 = 一个 `Construction`。**

理由：stdio 客户端通常按会话拉起服务器；这样不需要 `session_id`，也不会串状态。

```text
process
  └── AgentSession (1)
        ├── Construction (elements, order, undo/redo)
        ├── checkpoints: dict[id, snapshot]
        ├── lock: RLock
        └── view: (xmin,xmax,ymin,ymax)
```

- 所有工具调用在 session 锁内串行执行；渲染可释放锁后执行（只读快照）。
- HTTP 模式：`Mcp-Session-Id` 映射会话，服务端 `MAX_SESSIONS=24`、`TTL=6h`；无 header 的请求落到最近初始化的 default 会话（本地单用户兼容）；`DELETE /mcp` 显式结束。
- **不共享** `Construction` 给不同客户端；跨会话只读资源（命令目录、schema）可共享。
- 会话结束：清理 checkpoints；不持久化（除非客户端显式 `ggb_export`）。

### 3.3 工具清单（v0：21 个，已全部实现）

| # | 工具 | 作用 | 关键参数 | 返回 |
|---|---|---|---|---|
| 1 | `ggb_session` | 会话信息 | — | `version, count, undo_depth, redo_depth, view, limits` |
| 2 | `ggb_apply` | 执行单条命令 | `command` | `created, message, state_digest` |
| 3 | `ggb_batch` | 批量执行（默认原子） | `commands[], atomic=true, dry_run=false` | `results[], created[], rolled_back` |
| 4 | `ggb_validate` | 只校验不提交 | `commands[]` | `ok, errors[], predicted_labels[]` |
| 5 | `ggb_inspect` | 语义状态查询 | `labels?[], include?[]` | `elements[], summary, state_digest` |
| 6 | `ggb_move` | 移动自由点/滑块 | `label, x, y, z?` | `ok, element, state_digest` |
| 7 | `ggb_undo` | 撤销 | `steps?=1` | `ok, undone, state_digest` |
| 8 | `ggb_redo` | 重做 | `steps?=1` | `ok, redone, state_digest` |
| 9 | `ggb_checkpoint` | 保存/恢复/列出检查点 | `action: save\|restore\|list, id?` | `id, checkpoints?, state_digest` |
| 10 | `ggb_render` | 渲染 SVG/PNG | `view?, format?, width?, height?, yaw?, pitch?, axes?, fit?` | `content`（text 或 image） |
| 11 | `ggb_export` | 导出 `.ggk/.ggb/.json/.ggc` | `format` | `data, mimeType, bytes` |
| 12 | `ggb_load` | 导入 `.ggk/.ggb/.ggc` | `data, format?` | `count, state_digest` |
| 13 | `ggb_clear` | 清空构造 | `keep_history?=false` | `ok` |
| 14 | `ggb_commands` | 命令目录/搜索 | `query?, category?, limit?` | `commands[], total` |
| 15 | `ggb_trace` | 构造协议 | `include_styles?=false` | `steps[], digest` |
| 16 | `ggb_replay` | `.ggc` 事务式重建 | `data` | `count, created, view, state` |
| 17 | `ggb_diff` | 当前 Figure 与另一个 `.ggc` 比较 | `other` | `added/removed/changed/order/view` |
| 18 | `ggb_verify` | 几何不变量判卷 | `checks[], tol?` | `all_passed, passed, failed, results[]` |
| 19 | `ggb_prove` | 关系证明并生成证书 | `kind, labels[]` | `certificate, status` |
| 20 | `ggb_check_proof` | 校验证明证书 | `certificate` | `ok, matches, status, reason` |
| 21 | `ggb_paper` | 论文配图（标题/图注/LaTeX） | `spec, format?, filename?` | `svg/PNG, latex, markdown` |

> **21 个工具均已实现**（M0 的 #1–8、#13–15；M1 的 #9–#12；M3 的 #16–#17；方向 4 的 #18；方向 5 的 #19–#20；方向 6 的 #21，2026-11-30）。
> v1 增加：`ggb_locus`、`ggb_animate`。
> `ggb_apply` 保留为“逃生口”：190 条命令中未单独建模的，都由它执行。

#### 3.3.1 关键工具语义

**`ggb_batch`（原子性）**

- 默认 `atomic=true`：先 `snapshot`，`push_history()` 一次；逐行 `commands.process_line`；任一行抛错 → `restore(snapshot)` + 丢弃本次历史 → 返回错误（含行号、原命令、kernel 消息、修复 hint）。
- `atomic=false`：保留现有 `/api/batch` 语义（错误行继续、部分成功）。
- `dry_run=true`：在快照上执行，返回 `created/errors` 后恢复；不提交、不压历史。
- 外部副作用（宏、图片仓库）目前**不保证**随 `restore` 回滚；v0 对这类命令标记 `side_effects:true`，dry-run 拒绝。

**`ggb_inspect`（语义状态）**

不返回 `/api/state` 的 `draw()` 大 payload，只返回 Agent 需要的字段：

```json
{
  "summary": {"count": 5, "free": 2, "derived": 3, "errors": 0, "kinds": {"point": 3, "segment": 2}},
  "elements": [
    {"label": "A", "kind": "point", "defn": "A=(1,1)", "free": true, "deps": [],
     "visible": true, "locked": false, "error": null, "value": [1, 1]},
    {"label": "M", "kind": "point", "defn": "M=Midpoint[A,B]", "free": false, "deps": ["A", "B"],
     "visible": true, "locked": false, "error": null, "value": [3, 1.5]}
  ],
  "state_digest": "sha256:…"
}
```

- `labels` 为空 = 全部；`include` 可选 `defn/deps/value/style/bbox`。
- 值只对可求值对象返回；函数不采样，避免上下文爆炸。

**`ggb_render`**

- 2D：`svg_io.export_svg(cons, view, width, height, axes, grid)`。
- 3D：`svg_io.export_svg3d(cons, width, height, yaw, pitch, axes=…)`。
- `format=svg` → MCP `text` content；`format=png` → MCP `image` content（base64）。
- PNG 依赖可选 `cairosvg`，否则回退 ImageMagick `convert`/`magick`；都不可用时返回明确 `E_UNSUPPORTED` + hint，不静默降级。
- `axes` 默认 `x/y`（2D）或 `x/y/z`（3D）；只隐藏显式排除的轴；空数组关闭坐标系。
- `fit=true`（默认）时 2D 按有限对象包围盒自动取景并把原点纳入视野；3D 内部自动取景并把轴端点纳入包围盒；显式 `view` 优先。
- 2D 默认绘制网格、刻度、轴标签与箭头；3D 默认绘制 x/y/z 轴、箭头与标签。

**`ggb_export`**

- `ggk`：`Construction.save_ggk(view)`；`json`：`save_json()`；`ggb`：`save_ggb()`；`ggc`：Figure-as-Code（见 3.3.2）。
- 返回文本/base64，不写任意文件路径；避免 Agent 获得文件系统写能力。

**`ggb_load`**

- 接受 `data` 字符串；`format` 自动识别（`{` → `.ggk` 或 `.ggc`，`<` → ggb XML）。
- 大小上限 5 MB；`.ggk/.ggb` 在**临时 `Construction`** 上完成，`.ggc` 先 replay 到临时构造，成功后才替换会话，失败不改变现有构造。
- 导入后清空撤销/重做与 checkpoints，避免跨文档回滚；`view` 随 `.ggk/.ggc` 恢复。

**M1 实现约定（2026-11-26）**

- `ggb_checkpoint`：id 限 `[A-Za-z0-9_.-]{1,64}`，最多 20 个；`restore` 先 `push_history()`，因此可 `undo` 回到恢复前。
- `ggb_render`：默认 `fit=true` + 完整坐标系；`mode` 省略时传 yaw/pitch 即 3D；`axes` 只保留显式列出的轴（2D 过滤 z）；PNG 依次尝试 cairosvg → ImageMagick convert/magick；都缺失才返回 `E_UNSUPPORTED`。
- `ggb_export`：`ggk` 带视口、`json` 纯内核格式、`ggb` XML、`ggc` Figure；只返回文本（≤5 MB），不写路径。
- MCP `resources/read ggbpy://render/current.svg` 返回当前 2D SVG 文本。

**`ggb_commands`**

- 数据源：`COMMANDS`、`ALIASES`、`DISPLAY_NAMES`、`RESULT_KINDS`、`all_signatures`。
- 返回：`name, aliases, display, signature, result_kind, category, schema_ref`。
- 搜索：名称/别名/中文名子串；`limit` 默认 20，最大 100。
- 190 条全量目录通过 Resource `ggbpy://commands` 提供，不塞进每次 prompt。

**`ggb_trace`**

```json
{
  "version": 1,
  "digest": "sha256:…",
  "steps": [
    {"i": 1, "label": "A", "kind": "point", "free": true, "defn": "A=(1,1)", "deps": []},
    {"i": 2, "label": "B", "kind": "point", "free": true, "defn": "B=(5,2)", "deps": []},
    {"i": 3, "label": "M", "kind": "point", "free": false, "defn": "M=Midpoint[A,B]", "deps": ["A","B"]}
  ]
}
```

这是方向 2（Figure-as-Code）的种子：可回放、可 diff、可入 git、可作为评测基准。

### 3.3.3 3D 拾取与标签（2026-12-01）

- **拾取**：`hitObject3d` 在原有 点/多面体边/平面边框/球线框/线段 之外，补齐 立方体/多面体/平面/多边形/截面 的**面内部**命中、球体屏幕轮廓、`line2d/line3d`、`vector2d`、`circle2d/circle3d`、`polygon2d/section`、`polyline2d/curve3d`；点击实体面与拖动入口 `hitObjectForDrag3d` 行为一致。
- **标签**：`scene3d` 为非点 3D 对象绘制标签（多面体/立方体取顶点质心、球/圆取中心、线段取中点、多边形取质心等），选中对象橙色加粗；点标签保持原样。
- **调试/验收**：`window.__ggbpyDebug` 新增 `hitObject3dAt/hitObjectForDrag3dAt/selected3dLabel/labels3d`；3D 浏览器矩阵新增 G5 段（实体面拾取、点拾取、标签存在、点击选中、画布像素），共 165 条断言。

### 3.4 工具 Schema 规范

- 使用 JSON Schema（draft 2020-12），`type:"object"`，`additionalProperties:false`。
- 参数描述必须写清：坐标系统（2D `(x,y)`，3D `(x,y,z)`）、单位、默认值、标签冲突行为。
- 标签：优先使用调用方给出的 label；未给则由内核自动生成；冲突返回 `E_LABEL_EXISTS` + `candidates`，**不静默改名**。
- 示例（`ggb_batch`）：

```json
{
  "name": "ggb_batch",
  "description": "批量执行 ggbpy 命令；默认原子，失败整体回滚。每行一条命令，# 开头为注释。",
  "inputSchema": {
    "type": "object",
    "properties": {
      "commands": {"type": "array", "items": {"type": "string"}, "minItems": 1, "maxItems": 200},
      "atomic": {"type": "boolean", "default": true},
      "dry_run": {"type": "boolean", "default": false}
    },
    "required": ["commands"],
    "additionalProperties": false
  }
}
```

- 示例（`ggb_render`）：

```json
{
  "name": "ggb_render",
  "description": "把当前构造渲染为 SVG 或 PNG。2D 默认当前视口；3D 用 yaw/pitch 正交投影。",
  "inputSchema": {
    "type": "object",
    "properties": {
      "format": {"type": "string", "enum": ["svg", "png"], "default": "svg"},
      "view": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4},
      "width": {"type": "integer", "minimum": 100, "maximum": 3000, "default": 1000},
      "height": {"type": "integer", "minimum": 100, "maximum": 3000, "default": 700},
      "yaw": {"type": "number", "default": -0.62},
      "pitch": {"type": "number", "default": 0.42}
    },
    "additionalProperties": false
  }
}
```

- **生成策略**：
  - 第一层：Top 40 命令手工 schema（点/线/圆/多边形/交点/中点/平行垂直/切线/测量/变换/滑块）。
  - 第二层：其余命令从 `SPECS` + `SIGNATURES` + `RESULT_KINDS` 自动生成“宽松 schema”（参数多为 `string`），由 `ggb_apply` 执行。
  - 第三层：未来给 `SPECS` 增加可选 `params` 元数据，做到 100% 结构化；不破坏现有注册表。

### 3.3.2 Figure-as-Code（`.ggc`）

`.ggc` 是面向审阅/版本控制/重放的 JSON 构造文本，**不替代 `.ggk`**（图片、网格、宏、自由数值当前值仍由 `.ggk` 承载）。

```json
{
  "format": "ggc",
  "version": 1,
  "view": [-6, 6, -4, 5],
  "meta": {},
  "steps": [
    {"label": "A", "kind": "point", "free": true, "defn": "A=(0,0)", "deps": [],
     "style": {"color": "#1a1a1a", "visible": true, "locked": false, "wire": false}}
  ],
  "digest": "…"
}
```

- `to_figure` / `dumps`：从 `Construction` 生成；`style` 含 color/visible/locked/wire。
- `parse`：严格校验 format/version/非空 steps/label 唯一/defn/deps/style/view；拒绝未知字段。
- `replay`：新建 `Construction` 逐条 `process_internal(defn)`，恢复样式与视口；事务式，失败不改当前会话。
- `diff(other)`：方向 `other → current`，返回 `added/removed/changed(defn/style/deps)/order_changed/view_changed/equal/digest`。
- 上限 5 MB、步数受内核限制；暂不承载图片/网格/宏/自由数值当前值。

### 3.5 统一返回 Envelope

成功：

```json
{
  "ok": true,
  "data": {"created": ["A", "B"], "message": "已创建 A, B"},
  "created": ["A", "B"],
  "state": {"count": 2, "digest": "sha256:…"},
  "warnings": [],
  "meta": {"ms": 2.3}
}
```

失败：

```json
{
  "ok": false,
  "error": {
    "code": "E_GEOMETRY",
    "message": "圆与直线没有交点",
    "hint": "检查圆心/半径；可先 ggb_inspect 看对象",
    "line": 3,
    "command": "C=Intersect[c, l]",
    "candidates": []
  }
}
```

- MCP `tools/call`：成功 `isError:false`，失败 `isError:true`；`content` 里放人类可读文本，`structuredContent` 放 envelope（客户端支持时）。
- `state.digest`：`sha256` over `json.dumps([(label, defn)...], ensure_ascii=False)`；用于验证“构造没变”和缓存。
- 错误必须可行动：`code` 稳定、`hint` 给出下一步、`candidates` 给候选标签/命令。

### 3.6 错误码

| code | 触发 | 典型 hint |
|---|---|---|
| `E_PARSE` | 命令语法错误 | 看 `ggb_commands` 的 signature |
| `E_UNKNOWN_COMMAND` | 未知命令/别名 | 用 `ggb_commands(query=…)` 搜索 |
| `E_BAD_ARGS` | 参数个数/类型不对 | 检查签名中的 `?`（可选）与 `…`（追加） |
| `E_LABEL_EXISTS` | 标签冲突 | 换 label，或用 `candidates` |
| `E_NOT_FOUND` | 引用不存在的对象 | 先 `ggb_inspect` |
| `E_DEPENDENCY` | 依赖/循环/删被引用对象 | 先解除依赖或换构造顺序 |
| `E_GEOMETRY` | 退化、无交点、无解 | 移动/调整自由对象后重试 |
| `E_VALIDATION` | `ggb_validate` 有失败行 | 看 `data.results`；修正失败行 |
| `E_STATE` | 无效检查点/空撤销栈 | `ggb_checkpoint(action="list")` |
| `E_LIMIT` | 元素/批量/体积超限 | 拆批、清空、减少采样 |
| `E_UNSUPPORTED` | PNG 依赖缺失、未实现 | 安装可选依赖或换 SVG |
| `E_SECURITY` | 不可信模式禁用命令 | 用允许的构造命令 |
| `E_INTERNAL` | 未预期异常 | 记录 `trace_id`，报告 issue |

> v0 的 kernel 仍返回 `"错误: …"` 字符串；适配层先做**分类器**（前缀/关键词/命令上下文），逐步在 kernel 内部引入稳定错误码，避免一次性大改。

### 3.7 Resources（只读）

| URI | 内容 | 用途 |
|---|---|---|
| `ggbpy://state` | 同 `ggb_inspect` 摘要（不含大 payload） | 客户端侧上下文 |
| `ggbpy://commands` | 命令目录 JSON（190 条） | 工具发现/检索 |
| `ggbpy://commands/{name}` | 单命令 signature/schema/示例 | 精确调用前查阅 |
| `ggbpy://trace` | 当前 Construction Trace | 解释/回放/评测 |
| `ggbpy://cookbook` | Agent 构造手册 | 语法硬规则/常用模板/坐标轴约定 |
| `ggbpy://render/current.svg` | 当前 2D SVG 文本 | 轻量预览 |
| `ggbpy://schema/{tool}` | 工具 JSON Schema | 客户端自检 |

- Resource 必须**只读**；写操作只能走工具。
- 大对象（SVG/PNG）建议用工具返回，Resource 仅保留当前/最近一次，避免内存膨胀。

### 3.8 Prompts（预置提示）

| 名称 | 用途 | 关键内容 |
|---|---|---|
| `construct` | 从自然语言到构造计划 | 坐标系、标签策略、先 validate 再 batch、失败回滚、最多 200 行 |
| `repair` | 根据错误修复 | 错误码、行号、当前 inspect、候选命令；禁止盲目重试 |
| `explain` | 解释构造 | 用 `ggb_trace` 的 deps 讲“为什么这个点在这里” |

Prompt 只放**稳定规则**；动态状态通过 Resource/工具注入，避免 prompt 过期。

### 3.9 Agent 工作流（必须遵守）

```text
1. ggb_commands(query)             # 找命令
2. ggb_validate(commands)          # 干跑
3. ggb_batch(commands, atomic)     # 提交
4. ggb_inspect(labels)             # 看语义状态
5. ggb_render(format="svg")        # 看视觉结果（可选）
6. verifier: 不变量/依赖/Proof      # 程序化检查
7. 失败 → ggb_checkpoint(restore)  # 回到干净状态，再 repair
```

硬规则：

- 不允许“先执行再看”；批量前必须 `validate`（或 `dry_run`）。
- 一次 batch ≤ 200 行；单会话元素 ≤ 5000（适配层限流）。
- 标签冲突必须显式处理；不自动改名。
- 不把用户文本拼进 shell/文件路径；命令只走内核解析。
- 任何“看起来对”都要用 inspect/verifier 复核；LLM 不是裁判。

### 3.10 与现有内核/API 的映射

| MCP 工具 | 内核/服务端实现 |
|---|---|
| `ggb_apply` | `Construction.process(command)`（含撤销/错误回滚） |
| `ggb_batch` | `push_history()` + `commands.process_line()` + `snapshot/restore` |
| `ggb_validate` | 同上，dry-run + restore；外部副作用命令拒绝 |
| `ggb_inspect` | 新增 `agent/inspect.py`：遍历 `cons.order`，读 `el.label/kind/defn/free/deps/error/visible/locked` + 可求值 `value` |
| `ggb_move` | `Construction.move(label, x, y, z)` |
| `ggb_undo/redo` | `Construction.undo()/redo()` |
| `ggb_checkpoint` | `Construction.snapshot()/restore()` + session 字典 |
| `ggb_render` | `kernel.svg_io.export_svg/export_svg3d` |
| `ggb_export` | `Construction.save_ggk/save_json/save_ggb` |
| `ggb_load` | `Construction.load_json/load_ggb` |
| `ggb_clear` | `Construction.clear()` |
| `ggb_commands` | `COMMANDS/ALIASES/DISPLAY_NAMES/RESULT_KINDS/all_signatures` |
| `ggb_trace` | 新增 `agent/trace.py`：`order` + `defn` + `deps` |
| `ggb_session` | session 字段计数 |

**内核小改动（P0 需要）**

- `Construction.discard_last_history()`：原子 batch 失败回滚后，去掉刚压入的那条撤销记录，避免“撤销后还是同一状态”的困惑。
- 可选 `Construction.inspect_element(label)`：统一读取字段，避免适配层直接摸私有属性。
- 这两项都是向后兼容的小方法，需补单测并跑全量。

### 3.11 实现骨架

```text
agent/
  __init__.py
  mcp_server.py      # stdio 传输 / JSON-RPC 分发 / SDK 适配
  stdio_loop.py      # 零依赖 fallback：逐行 JSON-RPC（可选）
  session.py         # AgentSession：Construction + lock + checkpoints + digest
  tools.py           # 21 个工具 handler + 描述
  schema.py          # tool schema / command catalog / Top40 手工 schema
  errors.py          # AgentError / 错误分类器 / code 映射
  inspect.py         # 语义状态
  render.py          # SVG/PNG（PNG 可选依赖）
  trace.py           # Construction Trace
  limits.py          # 元素/批量/超时限制
  tests/
    test_schema.py
    test_tools.py
    test_protocol.py
    test_atomic.py
```

启动：

```bash
python -m agent.mcp_server --transport stdio
# 可选
python -m agent.mcp_server --transport streamable-http --host 127.0.0.1 --port 8091 --token-file .mcp-token
```

依赖策略：

- **核心零新增依赖**：stdio + JSON-RPC 可以用标准库实现。
- **推荐**：官方 `mcp` Python SDK（放 `requirements-agent.txt`，不污染主 `requirements.txt`）；业务 handler 不依赖 SDK 具体类，便于替换。
- **PNG 可选**：`cairosvg` 优先，否则 ImageMagick `convert`/`magick`；都缺失时明确报错。
- `requirements-agent.txt` 建议：`mcp>=1.0`、`cairosvg>=2.7`（均 optional extra）。

### 3.12 客户端配置

通用 stdio 配置（键名以客户端文档为准）：

```json
{
  "mcpServers": {
    "ggbpy": {
      "command": "python",
      "args": ["-m", "agent.mcp_server", "--transport", "stdio"],
      "cwd": "/path/to/ggbpy",
      "env": {"PYTHONPATH": "/path/to/ggbpy"}
    }
  }
}
```

- DSH / Claude Desktop / Cursor 均支持 stdio MCP；DSH 的具体配置键以当前版本为准。
- 不要把 8090 HTTP 暴露给公网；stdio 模式根本不监听端口。

#### 3.12.1 Streamable HTTP 配置（M2）

```bash
# 仅本机（默认）
python3 -m agent.mcp_server --transport streamable-http --port 8091

# 需要远程/多客户端时：必须 token，并限制 CORS
python3 -m agent.mcp_server --transport streamable-http \
  --host 0.0.0.0 --port 8091 --token "$GGBPY_AGENT_TOKEN" \
  --cors-origin https://your-client.example
```

- **客户端 URL**：`http://127.0.0.1:8091/mcp`（Streamable HTTP；不是 `/sse`）。
- **鉴权**：`Authorization: Bearer <token>`；`--token` 或环境变量 `GGBPY_AGENT_TOKEN`；非回环地址无 token 会拒绝启动。
- **会话**：`initialize` 响应带 `Mcp-Session-Id`，后续请求带上；不带 header 的请求落到最近初始化的 default 会话（本地单用户兼容）。`DELETE /mcp` 结束会话，`GET /healthz` 健康检查。
- **SSE**：`Accept: text/event-stream` 时按 `event: message` + `data:` 返回；默认 JSON。
- **CORS**：`--cors-origin` 默认 `*`（本地方便）；公网部署务必改成具体 Origin，并暴露/允许 `Mcp-Session-Id`、`Authorization`。
- **llama-ui**：Settings → MCP Servers → Add New Server → URL 填上述 `/mcp`；只有 llama-server 启动时带 `--webui-mcp-proxy` 才勾 **Use llama server proxy**，否则不要勾。
- `--session-ttl`（默认 21600 秒）、`--max-sessions`（默认 24）控制资源。

#### 3.12.2 Python / Jupyter SDK（M3）

```python
from agent.sdk import GGBSession

s = GGBSession()
s.run("A=(0,0)", "B=(4,0)", "s=Segment[A,B]")
s                 # Jupyter 通过 _repr_svg_ 直接显示
s.png()           # bytes
s.save("figure.png")
s.to_ggc()        # Figure-as-Code
```

- 封装 `AgentSession`：`run/apply/batch/inspect/trace/move/undo/redo/clear/checkpoint/commands`。
- `_repr_svg_()` 让 Jupyter 直接显示；`svg()/png()` 返回文本/字节。
- `save(path)` 按扩展名写 `svg/png/ggc/ggk/json`；`load_ggc()`/`from_ggc()` 支持 Figure 往返。
- `devtools/test_agent_sdk.py`：21 条断言；已接入 `run_scope agent` 与全量第 11 步。

#### 3.12.3 论文配图引擎（方向 6）

```bash
python3 -m agent.paper spec.json -o figure.svg
python3 -m agent.paper spec.json -o figure.png
```

spec 字段：`commands`（必填）、`title`、`caption`、`filename`、`width`、`height`、`view`、`fit`、`axes`、`mode`、`yaw`、`pitch`。输出带标题/图注的 SVG 或 PNG，并附 LaTeX `figure` 环境与 Markdown 图片片段；MCP 用 `ggb_paper`，SDK 用 `GGBSession.paper(spec)`。`devtools/test_agent_paper.py`：25 条断言。

### 3.13 安全模型

| 风险 | 措施 |
|---|---|
| 无鉴权（现有 HTTP） | stdio 只在本机；HTTP 模式强制 Bearer token + `127.0.0.1` |
| 任意命令/脚本 | 不可信模式禁用 `SetScript`、宏、`Image` URL；命令 allowlist |
| 文件读写 | 工具不接收任意路径；`load` 只收数据字符串；导出返回内容 |
| SSRF/外部资源 | 若 `Image`/导入会触网，默认拒绝或白名单 |
| 资源耗尽 | 元素上限 5000、batch 200、payload 5 MB、渲染超时 |
| Prompt 注入 | 用户文本只作为数据；不拼接 shell/SQL；标签不参与代码执行 |
| 供应链 | `mcp`/`cairosvg` 固定版本；可选依赖不进入核心 |

### 3.14 观测与调试

- stderr 结构化日志：`{ts, tool, ms, ok, code, digest, session}`。
- `--trace`：打印每条命令与耗时；不打印敏感内容。
- `ggb_session` 返回 `version/limits/backend`；`ggb_checkpoint(list)` 可查。
- 回放：`ggb_trace` + `ggb_batch` 可重建；用于 bug 复现和评测。
- 指标：工具调用数、p50/p95、错误码分布、batch 回滚率、渲染耗时。

### 3.15 测试策略

| 层 | 内容 | 工具 |
|---|---|---|
| 单元 | schema 生成、错误分类、inspect、trace、checkpoint | pytest / 现有 devtools |
| 协议 | initialize / tools/list / tools/call / resources/read / 非法 JSON / 未知工具 | MCP 客户端或 stdio 脚本 |
| 集成 | 50 条黄金任务：构造→inspect→render→不变量 | `agent/eval` runner |
| 基准 | 参考解/外部候选命令、缺任务、指标、JSON/Markdown | `python3 -m agent.bench` |
| SDK | `GGBSession` / `_repr_svg_` / save / load_ggc | `devtools/test_agent_sdk.py` |
| 不变量 | `ggb_verify`：11 种几何检查 + 容差 | `devtools/test_agent_verify.py` |
| 证明 | `ggb_prove` 证书 + digest/篡改校验 | `devtools/test_agent_proof.py` |
| 配图 | `ggb_paper`：标题/图注/LaTeX + PNG | `devtools/test_agent_paper.py` |
| 回归 | 现有 1927 断言不倒退 | `run_all_detection.sh` |
| 安全 | 不可信模式禁用命令、超限、路径拒绝 | 单测 |

**不变量判卷（方向 4，2026-11-30）**

- `agent/verify.py`：`ggb_verify` 的检查器，支持 `exists / point / value / boolean / distance / angle / midpoint / collinear / parallel / perpendicular / concyclic`；默认 `tol=1e-7`。
- 缺对象或检查不成立时返回 `ok=false` 的**检查项结果**，工具本身仍成功；非法 kind/tol 才报 `E_BAD_ARGS`。
- `devtools/test_agent_verify.py`：**13 条断言**，覆盖 11 种检查、错误期望、缺对象、容差、工具与 SDK。

**黄金任务集（50 条，M2）**

- `agent/eval/tasks.py`：每题含自然语言题面、参考 `commands`、可机检 `checks`、渲染模式；覆盖 2D 构造/度量、变换、函数、3D 度量，全部跑 SVG。
- `agent/eval/run.py`：`python3 -m agent.eval.run`（人读）/ `--json`（报告）/ `--task id`；`evaluate_task(task, commands=...)` 可换成模型输出复用同一组不变量。
- `devtools/test_agent_eval.py`：50 任务 + 任务数 + 错误期望拒绝 = **52 断言**；已接入 `run_scope agent` 与全量第 11 步。

**Agent 基准（Phase C，2026-11-30）**

- `agent/bench.py`：对 50 条黄金任务跑参考解或外部候选命令；候选格式 JSONL/JSON（`{"task_id","commands"}`），缺任务按失败计，未知 id 直接报错。
- 指标：`passed/failed/pass_rate`、p50/p95 毫秒、平均命令数、逐任务 checks/SVG 字符数；输出 JSON 或 Markdown。
- CLI：`python3 -m agent.bench`、`--predictions p.jsonl`、`--json`、`--out`、`--export-dataset`。
- `devtools/test_agent_bench.py`：**15 条断言**，覆盖参考解 50/50、坏候选、缺任务、非法输入、数据集与报告。

**真实示例回归（5 个 share/*.ggk，M2）**

- `devtools/test_share_ggk.py`：`3D_House` / `bike` / `cat_garden` / `ggbpy` / `ggbpy1` 五个真实 `.ggk`，逐项验证 `ggb_load` 计数、无错误元素、`ggb_export → ggb_load` digest 往返、`ggb_render` SVG；`cat_garden` 与 `3D_House` 另验绘图图元可视快照。
- 5 个示例共 298 个对象；`.ggk` 为主数据格式，`.ggb` 仅保留 legacy 兼容。

**v0 验收**

- 客户端可完成：`initialize → tools/list(21) → batch(10 条) → inspect → render SVG → undo/redo → checkpoint/restore → 原子回滚`。
- 50 条黄金任务已全部通过（50/50）；5 个 share 示例 32 条断言通过；`run_scope agent` 同时覆盖 91 条单测；`GGBSession` 21 条 SDK 断言通过；不变量判卷 13 条断言通过；Proof-carrying 17 条断言通过；论文配图 25 条断言通过；基准 15 条断言通过。
- 新代码不改变内核既有行为；`run_all_detection.sh` 11/11、2245 断言全绿。
- 所有错误带 `code + hint`；无裸异常栈返回给模型。

### 3.16 MCP 分阶段交付

| 阶段 | 内容 | 验收 |
|---|---|---|
| **M0**（1–2 天，已完成 2026-11-25） | `agent/` 骨架、Session、`apply/batch/validate/inspect/undo/redo/clear`、stdio | 本地客户端可构造 10 条命令 |
| **M1**（已完成 2026-11-26） | `render/export/load/checkpoint`；15 工具全通 | SVG 2D/3D 可视；64 条 Agent 单测 |
| **M2**（HTTP + 评测 + PNG 已完成 2026-11-27） | Streamable HTTP + token、50 条黄金任务、5 个 share 示例回归、PNG（cairosvg/ImageMagick）已落地；日志/指标待做 | 远程客户端可用；50/50 + 5/5 报告 |
| **M3** | `verify/prove`、Jupyter SDK、论文配图（已完成 2026-11-30） | 方向 4/5/6 已完成 |

---

## 4. 六个方向的路线图

| # | 方向 | 首个可交付 | 依赖 | 验收信号 |
|---|---|---|---|---|
| 1 | **MCP 几何工具服务** | `agent/` M1+M2+M3+方向4/5/6，21 工具 stdio / HTTP | 无 | 外部 Agent 能构造+渲染+回滚 |
| 2 | **Construction Protocol / Figure-as-Code** | `ggb_trace` + `.ggc` + `ggb_replay` + `ggb_diff`（已落地） | inspect/trace | 同 trace 重放得到同 digest；可 diff |
| 3 | **Python/Jupyter SDK** | `GGBSession` + `_repr_svg_` + 示例 notebook（已完成 2026-11-30） | Session | `import agent.sdk` 直接画图/验证 |
| 4 | **不变量自动判卷** | `ggb_verify` + 13 条判卷断言（已完成 2026-11-30） | inspect/trace/verifier | 能区分“构造”与“测量” |
| 5 | **Proof-carrying Geometry** | `ggb_prove` + 证书 JSON + `ggb_check_proof`（已完成 2026-11-30） | `kernel/prover.py` | 结论 + 可检查的证明步骤 |
| 6 | **数学建模/论文配图引擎** | `agent/paper.py` + `ggb_paper`（已完成 2026-11-30） | render/MCP | UltraMath 任务可自动出图 |

### 4.1 建议顺序（按“可验证的杠杆”排序）

```text
Phase A（基础设施）
  1 MCP v0  →  2 Trace  →  3 SDK
Phase B（可验证）
  4 判卷  →  5 Proof
Phase C（应用）
  6 建模配图 + 基准/数据集
```

理由：

- 1 是入口，2/3 是“可复现/可编程”的基础；没有 trace，判卷和证明都缺输入。
- 4 比 5 更容易落地、教学价值更直接；5 依赖 `Prove` 的稳定性。
- 6 可以并行做“轻量版”：不等待 4/5，先用 MCP + render 产出配图。

### 4.2 每方向的边界

- **2 Trace**：只记录 `label/defn/deps/free`，不承诺跨版本 100% 重放；格式带 `version`。
- **3 SDK**：不引入新内核；只是 `AgentSession` 的 Pythonic 包装。
- **4 判卷**：先做几何不变量（等长、共线、共点、平行、垂直、相切、面积），不做自然语言评分。
- **5 Proof**：先支持 `Prove` 已有关系；证书是“步骤 + 检查结果”，不冒充形式化证明器。
- **6 配图**：先 2D SVG，3D 正交；不承诺出版级排版，交给 LaTeX/前端。

---

## 5. 风险与开放问题

| 风险 | 影响 | 缓解 |
|---|---|---|
| `mcp` SDK 版本/离线安装 | 无法启动 | 零依赖 stdio fallback；可选依赖隔离 |
| 190 命令 schema 爆炸 | 模型选错工具 | Top40 + `ggb_commands` 检索 + `ggb_apply` 逃生口 |
| 错误码分类不准 | 修复循环低效 | 先启发式，逐步在 kernel 引入稳定 code；保留原始消息 |
| 原子回滚不覆盖外部副作用 | 宏/图片残留 | v0 标记并拒绝 dry-run；后续事务化 |
| 3D/PNG 视觉弱 | 3D 任务失败 | 先 2D；3D 用正交 SVG；PNG 可选 |
| 标签/中文/希腊字母规则 | 冲突/非法标签 | 以内核规则为准；冲突显式报错 |
| `.ggb` 保真度 | 导入丢样式 | 文档标注限制；以 `.ggk` 为主格式 |
| 安全（脚本/URL） | 本地信任边界 | 不可信模式禁用；HTTP 加 token |
| 品牌/许可 | 法务风险 | 不复制 GeoGebra 代码/素材；产品名用 ggbpy，不用 “GGB” 混淆 |

**开放问题**

1. MCP server 放主仓库 `agent/`，还是独立包？——建议主仓库，便于共用检测；依赖走 optional extra。
2. 一个 server 一会话，还是 HTTP 多会话？——v0 一进程一会话；v1 再共享。
3. PNG 用 `cairosvg` 还是 Playwright？——优先 `cairosvg`，系统有 ImageMagick 时回退 `convert`/`magick`；不引入浏览器依赖。
4. 是否为 190 条命令全量生成 schema？——先 Top40，剩余宽松 schema + `ggb_apply`。
5. 是否把 `server/` 的会话管理复用到 HTTP 模式？——是，但 MCP 会话要独立锁。
6. 评测任务放仓库还是独立数据集？——先仓库 `agent/eval/`，后续可发布。

---

## 6. 附录

### A. `ggb_apply` Schema

```json
{
  "name": "ggb_apply",
  "description": "执行一条 ggbpy 命令并返回创建的对象。失败时原子回滚，不改变构造。",
  "inputSchema": {
    "type": "object",
    "properties": {
      "command": {"type": "string", "minLength": 1, "maxLength": 2000},
      "dry_run": {"type": "boolean", "default": false}
    },
    "required": ["command"],
    "additionalProperties": false
  }
}
```

### B. `ggb_inspect` Schema

```json
{
  "name": "ggb_inspect",
  "description": "查询构造的语义状态（不返回渲染 payload）。labels 为空表示全部。",
  "inputSchema": {
    "type": "object",
    "properties": {
      "labels": {"type": "array", "items": {"type": "string"}, "maxItems": 500},
      "include": {
        "type": "array",
        "items": {"type": "string", "enum": ["defn", "deps", "value", "style", "bbox"]},
        "default": ["defn", "deps"]
      }
    },
    "additionalProperties": false
  }
}
```

### C. 黄金任务模板

```yaml
id: midpoints-parallelogram
text: "任意四边形 ABCD，取四边中点 E,F,G,H，验证 EFGH 是平行四边形。"
commands:
  - "A=(0,0)"
  - "B=(4,0)"
  - "C=(5,3)"
  - "D=(1,2)"
  - "E=Midpoint[A,B]"
  - "F=Midpoint[B,C]"
  - "G=Midpoint[C,D]"
  - "H=Midpoint[D,A]"
checks:
  - "AreParallel[Segment[E,F], Segment[H,G]] == true"
  - "AreParallel[Segment[F,G], Segment[E,H]] == true"
step_budget: 12
```

### D. 术语与参考

- MCP：Model Context Protocol（JSON-RPC 2.0；tools/resources/prompts）。
- JSON Schema：draft 2020-12。
- 参考实现：`mcp` Python SDK（官方）；stdio 传输规范；Streamable HTTP 传输规范。
- 内核入口：`kernel/construction.py`（`process/snapshot/restore/save_ggk/load_json`）、`kernel/svg_io.py`、`kernel/registry.py`、`kernel/signatures.py`。

---

## 7. 下一步（P0 实施清单）

- [x] `agent/session.py`：`AgentSession` + 锁 + digest + checkpoint。
- [x] `agent/inspect.py` / `agent/trace.py`：语义状态与构造协议。
- [x] `agent/render.py`：SVG 2D/3D + 可选 PNG。
- [x] `agent/tools.py`：21 工具（apply/batch/validate/inspect/move/undo/redo/checkpoint/render/export/load/replay/diff/verify/prove/check_proof/paper/clear/commands/trace/session）。
- [x] `agent/mcp_server.py`：stdio JSON-RPC，`initialize/tools/list/tools/call/resources`。
- [x] `agent/errors.py`：13 个错误码 + 分类器 + 可执行 hint。
- [x] 内核补 `discard_last_history()`（含单测）。
- [x] 50 条黄金任务（50/50）+ 5 个 share 示例（32 断言）+ 91 条单测 + 17 条契约断言 + 52 条评测断言 + 21 条 SDK 断言 + 15 条基准断言。
- [x] 跑 `run_all_detection.sh`（代码改动）：11/11、2245 断言全绿（2026-11-30）。

> P0 + M1 + M2 + M3 SDK（HTTP + 黄金任务 + share 回归 + PNG + GGBSession）已落地（2026-11-30）。MCP 工具名、错误码、Schema 在 v0 内保持稳定；后续是更大规模评测与 3D 证明。
