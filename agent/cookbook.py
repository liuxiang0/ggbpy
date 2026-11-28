"""给 Agent 的构造手册：常用模式与错误规避（MCP resource `ggbpy://cookbook`）。"""

COOKBOOK = """# ggbpy 构造手册（Agent 用）

## 推荐流程
1. `ggb_validate` 试跑全部命令，检查 `data.valid` 与 `data.results`（外层 ok 现在与 valid 对齐）。
2. `ggb_batch(atomic=true)` 一次提交。
3. `ggb_inspect` 看对象/错误，`ggb_render` 出 SVG。
4. 失败时按 `error.details.line/command` 修，不要整段重试。

## 语法硬规则
- 点不能参与 + - * / 四则运算。`D=(A+2*(C-A))/3` 会报“元组后有多余内容”。
- 定比分点用 `Dilate`：
  - `D=Dilate[C, 2/3, A]` 表示 A + 2/3·(C-A)，即 AD:DC=2:1。
  - `E=Dilate[B, 2/3, C]` 表示 C + 2/3·(B-C)。
- `Segment[A,B]` 是线段；过两点的**无限直线**用 `Line[A,B]`；射线用 `Ray[A,B]`。
- 交点：`F=Intersect[l1, l2]`，参数必须是已存在的对象（或受支持的嵌套命令）。
- 中点：`M=Midpoint[A,B]`；垂线：`Perpendicular[A, l]`；垂足：`Foot[A, l]`。
- 圆：`c=Circle[A, 3]` / `Circle[A, B]`；多边形：`Polygon[A,B,C]`。
- 标签区分大小写；不要重复已有标签。

## 常用模板
- 三角形 + 三边 + 定比点 + 延长线交点：
  A=(0,0), B=(4,0), C=(1,3),
  D=Dilate[C,2/3,A], E=Dilate[B,2/3,C],
  l_DE=Line[D,E], l_AB=Line[A,B], F=Intersect[l_DE,l_AB]
- 垂足：`H=Foot[P, l]`；垂线：`m=Perpendicular[P, l]`。
- 圆与直线交点：先建 `c=Circle[O,r]`、`l=Line[A,B]`，再 `Intersect[c,l]`。

## 渲染约定
- 未明确说“不要坐标系”时，`ggb_render` 默认显示完整坐标系。
- 用户说“不要 y 轴”时，传 `axes=["x","z"]`（3D）或 `axes=["x"]`（2D）；其他轴继续显示。
- 用户说“不要坐标系”时，传 `axes=[]`。
- 默认 `fit=true`，视口自动包住有效图形；用户给出明确 view 时以 view 为准。

## Figure-as-Code
- 需要可审阅/可重放的构造文本时，用 `ggb_export {format:"ggc"}`；它不替代 `.ggk`（图片/网格/宏仍用 `.ggk`）。
- `ggb_replay {data}` 事务式重建；`ggb_diff {other}` 的方向是 other → current，新增对象报 added。
- `.ggc` 保留 label/defn/deps/style/view；自由数值当前值仍以 `.ggk` 为准。

## 错误码速查
- E_GEOMETRY：几何条件不成立/点做算术；看 hint。
- E_NOT_FOUND：对象没建出来；先看上一行。
- E_VALIDATION：ggb_validate 有失败行；看 data.results。
- E_LABEL_EXISTS：换标签或 inspect。
"""
