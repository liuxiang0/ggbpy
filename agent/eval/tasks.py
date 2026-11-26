"""20 条黄金任务：自然语言题面 + 参考构造 + 可机检不变量。

用途：
- 固定 Agent 工具面的回归基线（构造、数值、3D、渲染）；
- 作为评测集，后续可把参考 ``commands`` 换成模型输出，复用同一组 ``checks``。

每条任务只依赖命令语言，不依赖 8090；``render`` 决定验收时是否要求 SVG。
"""

from __future__ import annotations

import math
from typing import Any, Dict, List


def _task(
    task_id: str,
    title: str,
    prompt: str,
    commands: List[str],
    checks: List[Dict[str, Any]],
    render: str = "2d",
) -> Dict[str, Any]:
    return {
        "id": task_id,
        "title": title,
        "prompt": prompt,
        "commands": commands,
        "checks": checks,
        "render": render,
    }


TASKS: List[Dict[str, Any]] = [
    _task(
        "midpoint",
        "线段中点",
        "给定 A(0,0)、B(4,6)，求线段 AB 的中点 M 的坐标。",
        ["A=(0,0)", "B=(4,6)", "M=Midpoint[A,B]"],
        [{"kind": "point", "label": "M", "value": [2, 3]}],
    ),
    _task(
        "segment_length",
        "线段长度",
        "求 A(0,0) 到 B(3,4) 的线段长度。",
        ["A=(0,0)", "B=(3,4)", "s=Segment[A,B]", "L=Length[s]"],
        [{"kind": "number", "label": "L", "value": 5}],
    ),
    _task(
        "distance",
        "两点距离",
        "求 A(0,0) 与 B(3,4) 的距离。",
        ["A=(0,0)", "B=(3,4)", "d=Distance[A,B]"],
        [{"kind": "number", "label": "d", "value": 5}],
    ),
    _task(
        "circle_circumference",
        "圆周长",
        "以 O(0,0) 为圆心、半径 2 作圆，求其周长。",
        ["O=(0,0)", "c=Circle[O,2]", "C=Circumference[c]"],
        [{"kind": "number", "label": "C", "value": 4 * math.pi}],
    ),
    _task(
        "circle_area",
        "圆面积",
        "以 O(0,0) 为圆心、半径 2 作圆，求其面积。",
        ["O=(0,0)", "c=Circle[O,2]", "A=Area[c]"],
        [{"kind": "number", "label": "A", "value": 4 * math.pi}],
    ),
    _task(
        "triangle_area",
        "三角形面积",
        "求顶点为 (0,0)、(4,0)、(0,3) 的三角形面积。",
        ["tri=Polygon[(0,0),(4,0),(0,3)]", "A=Area[tri]"],
        [{"kind": "number", "label": "A", "value": 6}],
    ),
    _task(
        "triangle_perimeter",
        "三角形周长",
        "求顶点为 (0,0)、(4,0)、(0,3) 的三角形周长。",
        ["tri=Polygon[(0,0),(4,0),(0,3)]", "P=Perimeter[tri]"],
        [{"kind": "number", "label": "P", "value": 12}],
    ),
    _task(
        "line_intersection",
        "两直线交点",
        "求直线 y=x 与直线 x+y=2 的交点。",
        [
            "l1=Line[(0,0),(2,2)]",
            "l2=Line[(0,2),(2,0)]",
            "P=Intersect[l1,l2]",
        ],
        [{"kind": "point", "label": "P", "value": [1, 1]}],
    ),
    _task(
        "perpendicular_line",
        "过点作垂线",
        "过 A(2,0) 作 x 轴的垂线，并求它与 y=1 的交点。",
        [
            "ax=Line[(0,0),(1,0)]",
            "A=(2,0)",
            "p=PerpendicularLine[A,ax]",
            "Q=Intersect[p,Line[(0,1),(1,1)]]",
        ],
        [{"kind": "point", "label": "Q", "value": [2, 1]}],
    ),
    _task(
        "perpendicular_bisector",
        "垂直平分线",
        "作 A(0,0)、B(4,0) 的垂直平分线，并求它与 x 轴的交点。",
        [
            "A=(0,0)",
            "B=(4,0)",
            "pb=PerpendicularBisector[A,B]",
            "Q=Intersect[pb,Line[(0,0),(1,0)]]",
        ],
        [{"kind": "point", "label": "Q", "value": [2, 0]}],
    ),
    _task(
        "angle",
        "角度",
        "求 ∠ABC，其中 A(1,0)、B(0,0)、C(0,1)。",
        ["A=(1,0)", "B=(0,0)", "C=(0,1)", "ang=Angle[A,B,C]"],
        [{"kind": "number", "label": "ang", "value": 90}],
    ),
    _task(
        "regular_polygon",
        "正多边形面积",
        "以 A(0,0)、B(1,0) 为相邻顶点作正方形，求其面积。",
        ["A=(0,0)", "B=(1,0)", "poly=RegularPolygon[A,B,4]", "ar=Area[poly]"],
        [{"kind": "number", "label": "ar", "value": 1}],
    ),
    _task(
        "centroid",
        "三角形重心",
        "求顶点为 (0,0)、(4,0)、(0,3) 的三角形重心 G。",
        ["tri=Polygon[(0,0),(4,0),(0,3)]", "G=Centroid[tri]"],
        [{"kind": "point", "label": "G", "value": [4 / 3, 1]}],
    ),
    _task(
        "translate",
        "平移",
        "把 A(1,2) 按向量 (3,-1) 平移，求像点 T。",
        ["A=(1,2)", "T=Translate[A,(3,-1)]"],
        [{"kind": "point", "label": "T", "value": [4, 1]}],
    ),
    _task(
        "rotate",
        "旋转",
        "把 A(2,0) 绕原点 O(0,0) 逆时针旋转 90°，求像点 R。",
        ["A=(2,0)", "O=(0,0)", "R=Rotate[A,90,O]"],
        [{"kind": "point", "label": "R", "value": [0, 2]}],
    ),
    _task(
        "reflect",
        "轴对称",
        "把 A(2,3) 关于 x 轴反射，求像点 R。",
        ["A=(2,3)", "ax=Line[(0,0),(1,0)]", "R=Reflect[A,ax]"],
        [{"kind": "point", "label": "R", "value": [2, -3]}],
    ),
    _task(
        "dilate",
        "位似",
        "以原点 O(0,0) 为中心、比例 3 把 A(2,0) 放大，求像点 D。",
        ["A=(2,0)", "O=(0,0)", "D=Dilate[A,3,O]"],
        [{"kind": "point", "label": "D", "value": [6, 0]}],
        render="2d",
    ),
    _task(
        "function_value",
        "函数求值",
        "定义 f(x)=x^2，求 f(3)。",
        ["f(x)=x^2", "v=f(3)"],
        [{"kind": "number", "label": "v", "value": 9}],
    ),
    _task(
        "distance_3d",
        "三维两点距离",
        "求 A(0,0,0) 与 B(3,4,12) 的空间距离。",
        ["A=(0,0,0)", "B=(3,4,12)", "d=Distance[A,B]"],
        [{"kind": "number", "label": "d", "value": 13}],
        render="3d",
    ),
    _task(
        "sphere_volume",
        "球体积",
        "以 O(0,0,0) 为球心、半径 2 作球，求其体积。",
        ["O=(0,0,0)", "S=Sphere[O,2]", "V=Volume[S]"],
        [{"kind": "number", "label": "V", "value": 32 * math.pi / 3}],
        render="3d",
    ),
]
