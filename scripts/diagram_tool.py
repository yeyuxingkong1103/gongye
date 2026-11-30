#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=============================================================================
通用制图工具 diagram_tool.py
-----------------------------------------------------------------------------
用途：为 9 个工单的《设计》阶段批量生成两类图：
      (1) 流程图  (flowchart) —— 自上而下 / 自左向右的节点 + 连线箭头
      (2) 思维导图 (mindmap)  —— 中心主题 + 多级分支辐射

设计目标：
  - 零第三方依赖：仅用 Pillow(PIL) + 系统自带中文字体，避免 matplotlib 安装困难。
  - 可编辑源文件：每张 PNG 同步输出 Mermaid(.mmd) 源文本，可用 mermaid.live 二次编辑。
  - 配置驱动：图的节点/连线由一个 JSON 配置描述，新增图只需加配置，不改代码。

使用方式（命令行）：
  python diagram_tool.py <config.json> <output_dir>
  # 例：python diagram_tool.py 工单03-3_故障诊断Agent研发/01_设计/流程图/flow.json .

配置格式（JSON）：
  {
    "type": "flow",                      # flow 或 mindmap
    "title": "诊断Agent工作流",           # 图标题
    "filename": "diagnosis_flow",         # 输出文件名（不含扩展名）
    "direction": "TB",                    # flow 专用：TB(自上而下) 或 LR(自左向右)
    "nodes": [                            # flow 节点
      {"id": "n1", "label": "故障输入", "kind": "start"},
      {"id": "n2", "label": "黑话识别", "kind": "process"},
      {"id": "n3", "label": "低置信?", "kind": "decision"}
    ],
    "edges": [                            # flow 连线
      {"from": "n1", "to": "n2"},
      {"from": "n2", "to": "n3", "label": "yes"}
    ],
    "root": "工业知识工程",               # mindmap 专用：中心主题
    "branches": [                         # mindmap 专用：一级分支 -> 二级子节点
      {"name": "文档解析", "children": ["MinerU", "Qwen-VL", "OCR"]}
    ]
  }

作者：工业设备故障智能诊断与工单管理Agent 项目组
=============================================================================
"""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass, field
from typing import Any

from PIL import Image, ImageDraw, ImageFont


# -----------------------------------------------------------------------------
# 一、全局样式常量（集中管理，便于统一换肤）
# -----------------------------------------------------------------------------
class Theme:
    """配色与字体主题：所有绘图参数集中于此，符合中国工业软件深色顶栏风格。"""

    # 画布
    BG = (247, 249, 252)            # 浅灰蓝背景
    TITLE_COLOR = (26, 42, 70)      # 深蓝标题
    SUBTITLE_COLOR = (90, 104, 128)

    # 节点配色（按 kind 区分语义）
    NODE_FILL = {
        "start": (46, 125, 235),    # 开始/结束：蓝
        "end": (46, 175, 120),      # 结束：绿
        "process": (255, 255, 255), # 普通处理：白
        "decision": (255, 196, 84), # 判断：橙黄
        "safety": (214, 48, 49),    # 安全/红线：红
        "tool": (155, 103, 230),    # 工具调用：紫
        "data": (0, 176, 180),      # 数据/存储：青
    }
    NODE_TEXT = {
        "start": (255, 255, 255),
        "end": (255, 255, 255),
        "process": (32, 44, 68),
        "decision": (60, 40, 0),
        "safety": (255, 255, 255),
        "tool": (255, 255, 255),
        "data": (255, 255, 255),
    }
    BORDER = (200, 210, 226)
    EDGE_COLOR = (110, 125, 150)
    EDGE_LABEL_BG = (247, 249, 252)

    # 思维导图分支配色（最多 8 色循环）
    MIND_COLORS = [
        (46, 125, 235), (214, 48, 49), (46, 175, 120), (155, 103, 230),
        (230, 130, 40), (0, 176, 180), (220, 80, 140), (100, 110, 130),
    ]

    @staticmethod
    def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
        """加载系统中文字体：优先微软雅黑粗/常规，回退黑体，再回退默认。"""
        candidates = [
            "C:/Windows/Fonts/msyhbd.ttc" if bold else "C:/Windows/Fonts/msyh.ttc",
            "C:/Windows/Fonts/simhei.ttf",
            "C:/Windows/Fonts/simsun.ttc",
        ]
        for path in candidates:
            if os.path.exists(path):
                return ImageFont.truetype(path, size)
        return ImageFont.load_default()


# -----------------------------------------------------------------------------
# 二、数据结构
# -----------------------------------------------------------------------------
@dataclass
class Node:
    """流程图节点：id 唯一标识，label 显示文本，kind 决定配色语义。"""
    id: str
    label: str
    kind: str = "process"
    x: int = 0
    y: int = 0
    w: int = 0
    h: int = 0


@dataclass
class Edge:
    """流程图连线：from -> to，可带 label（如 yes/no）。"""
    src: str
    dst: str
    label: str = ""


# -----------------------------------------------------------------------------
# 三、通用绘图辅助函数
# -----------------------------------------------------------------------------
def _text_size(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont) -> tuple[int, int]:
    """精确测量文本像素尺寸（含中文）。"""
    bbox = draw.textbbox((0, 0), text, font=font)
    return bbox[2] - bbox[0], bbox[3] - bbox[1]


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.FreeTypeFont, max_w: int) -> list[str]:
    """按像素宽度对中文文本自动换行：逐字符累加，超宽则断行。"""
    lines: list[str] = []
    cur = ""
    for ch in text:
        if ch == "\n":
            lines.append(cur)
            cur = ""
            continue
        trial = cur + ch
        w, _ = _text_size(draw, trial, font)
        if w > max_w and cur:
            lines.append(cur)
            cur = ch
        else:
            cur = trial
    if cur:
        lines.append(cur)
    return lines or [""]


def _draw_title(draw: ImageDraw.ImageDraw, canvas_w: int, title: str) -> int:
    """在画布顶部居中绘制标题，返回标题占用高度。"""
    f = Theme.font(30, bold=True)
    draw.text((canvas_w // 2, 26), title, font=f, fill=Theme.TITLE_COLOR, anchor="mm")
    # 标题下划线
    draw.line([(60, 58), (canvas_w - 60, 58)], fill=(210, 220, 235), width=2)
    return 76


def _rounded_box(draw: ImageDraw.ImageDraw, box: tuple[int, int, int, int],
                 fill: tuple[int, int, int], outline: tuple[int, int, int],
                 radius: int = 12, width: int = 2) -> None:
    """绘制圆角矩形（兼容各版本 PIL）。"""
    try:
        draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)
    except TypeError:
        draw.rectangle(box, fill=fill, outline=outline, width=width)


# -----------------------------------------------------------------------------
# 四、流程图绘制
# -----------------------------------------------------------------------------
def draw_flow(cfg: dict[str, Any], out_dir: str) -> str:
    """
    绘制流程图并输出 PNG + Mermaid 源文件。
    采用"分层布局"：按 edges 的拓扑深度给节点分层，同层节点横向排列。
    """
    direction = cfg.get("direction", "TB").upper()
    nodes = [Node(**n) for n in cfg.get("nodes", [])]
    edges = [Edge(e["from"], e["to"], e.get("label", "")) for e in cfg.get("edges", [])]
    node_map = {n.id: n for n in nodes}

    # --- 拓扑分层：BFS 求每个节点到起点的最长路径深度 ---
    from collections import deque
    indeg = {n.id: 0 for n in nodes}
    adj: dict[str, list[str]] = {n.id: [] for n in nodes}
    for e in edges:
        if e.src in node_map and e.dst in node_map:
            adj[e.src].append(e.dst)
            indeg[e.dst] += 1
    layer: dict[str, int] = {n.id: 0 for n in nodes}
    visited: set[str] = set()
    queue = deque(n.id for n in nodes if indeg[n.id] == 0)
    while queue:                       # 真正的 BFS：逐层出队并把后继入队
        q = queue.popleft()
        if q in visited:
            continue
        visited.add(q)
        for nb in adj[q]:
            layer[nb] = max(layer[nb], layer[q] + 1)
            queue.append(nb)
    # 兜底：存在环或孤立节点时，未访问节点放到末层
    max_layer = max(layer.values(), default=0)
    for n in nodes:
        if n.id not in visited:
            layer[n.id] = max_layer + 1
            max_layer += 1

    # --- 计算节点尺寸（依据文本换行结果） ---
    probe = Image.new("RGB", (10, 10))
    pd = ImageDraw.Draw(probe)
    font = Theme.font(17)
    node_font = font
    pad_x, pad_y = 18, 14
    for n in nodes:
        lines = _wrap_text(pd, n.label, node_font, 190)
        n._lines = lines  # type: ignore[attr-defined]
        tw = max(_text_size(pd, ln, node_font)[0] for ln in lines)
        th = _text_size(pd, "Ag", node_font)[1] * len(lines)
        n.w = min(230, tw + pad_x * 2)
        n.h = max(52, th + pad_y * 2 + 6 * (len(lines) - 1))

    # --- 布局坐标 ---
    groups: dict[int, list[Node]] = {}
    for n in nodes:
        groups.setdefault(layer[n.id], []).append(n)
    max_per_layer = max((len(v) for v in groups.values()), default=1)
    gap_layer, gap_node = 110, 40
    top = 100
    if direction == "TB":
        canvas_w = max(900, max_per_layer * 250 + 160)
        canvas_h = top + (max_layer + 1) * gap_layer + 60
        for lay, items in groups.items():
            total_w = sum(n.w for n in items) + gap_node * (len(items) - 1)
            x = (canvas_w - total_w) // 2
            y = top + lay * gap_layer
            for n in items:
                n.x, n.y = x, y
                x += n.w + gap_node
    else:  # LR
        max_h = max((sum(n.h for n in v) + gap_node * (len(v) - 1) for v in groups.values()), default=1)
        canvas_h = max(560, max_h + 160)
        canvas_w = max(1000, (max_layer + 1) * 250 + 160)
        for lay, items in groups.items():
            total_h = sum(n.h for n in items) + gap_node * (len(items) - 1)
            y = (canvas_h - total_h) // 2 + 30
            x = 90 + lay * gap_layer
            for n in items:
                n.x, n.y = x, y
                y += n.h + gap_node

    img = Image.new("RGB", (canvas_w, canvas_h), Theme.BG)
    draw = ImageDraw.Draw(img)
    _draw_title(draw, canvas_w, cfg.get("title", "流程图"))

    # --- 先画连线（置于节点下层） ---
    def center(n: Node) -> tuple[int, int]:
        return n.x + n.w // 2, n.y + n.h // 2

    for e in edges:
        a, b = node_map.get(e.src), node_map.get(e.dst)
        if not a or not b:
            continue
        ax, ay = center(a)
        bx, by = center(b)
        # 判断连接方向，取节点边缘作为锚点
        if direction == "TB":
            if by > ay:
                p1, p2 = (ax, a.y + a.h), (bx, b.y)
            else:
                p1, p2 = (ax, a.y), (bx, b.y + b.h)
        else:
            if bx > ax:
                p1, p2 = (a.x + a.w, ay), (b.x, by)
            else:
                p1, p2 = (a.x, ay), (b.x + b.w, by)
        draw.line([p1, p2], fill=Theme.EDGE_COLOR, width=2)
        # 箭头
        import math
        ang = math.atan2(p2[1] - p1[1], p2[0] - p1[0])
        al = 9
        for da in (0.42, -0.42):
            draw.line(
                [p2, (p2[0] - al * math.cos(ang + da), p2[1] - al * math.sin(ang + da))],
                fill=Theme.EDGE_COLOR, width=2,
            )
        # 连线标签
        if e.label:
            mx, my = (p1[0] + p2[0]) // 2, (p1[1] + p2[1]) // 2
            lw, lh = _text_size(draw, e.label, Theme.font(14))
            _rounded_box(draw, (mx - lw // 2 - 5, my - lh // 2 - 3,
                                mx + lw // 2 + 5, my + lh // 2 + 3),
                         Theme.EDGE_LABEL_BG, Theme.BORDER, radius=5, width=1)
            draw.text((mx, my), e.label, font=Theme.font(14),
                      fill=Theme.SUBTITLE_COLOR, anchor="mm")

    # --- 再画节点 ---
    for n in nodes:
        fill = Theme.NODE_FILL.get(n.kind, Theme.NODE_FILL["process"])
        txt = Theme.NODE_TEXT.get(n.kind, Theme.NODE_TEXT["process"])
        box = (n.x, n.y, n.x + n.w, n.y + n.h)
        is_decision = n.kind == "decision"
        if is_decision:
            # 菱形（判断节点）
            cx, cy = n.x + n.w // 2, n.y + n.h // 2
            poly = [(cx, n.y), (n.x + n.w, cy), (cx, n.y + n.h), (n.x, cy)]
            draw.polygon(poly, fill=fill, outline=(180, 130, 0))
            draw.line(poly + [poly[0]], fill=(180, 130, 0), width=2)
        else:
            _rounded_box(draw, box, fill, Theme.BORDER, radius=12,
                         width=2 if n.kind != "process" else 1)
        # 文本（垂直居中）
        lines: list[str] = getattr(n, "_lines", [n.label])
        lh = _text_size(draw, "Ag", node_font)[1] + 6
        total_h = lh * len(lines)
        ty = n.y + (n.h - total_h) // 2
        for ln in lines:
            lw, _ = _text_size(draw, ln, node_font)
            draw.text((n.x + (n.w - lw) // 2, ty), ln, font=node_font, fill=txt)
            ty += lh

    # --- 图例 ---
    legend_y = canvas_h - 30
    lx = 60
    for kind, label in [("start", "起止"), ("process", "处理"), ("decision", "判断"),
                        ("tool", "工具调用"), ("data", "数据存储"), ("safety", "安全红线")]:
        c = Theme.NODE_FILL[kind]
        draw.rounded_rectangle((lx, legend_y - 6, lx + 14, legend_y + 6), radius=3, fill=c)
        draw.text((lx + 20, legend_y), label, font=Theme.font(13),
                  fill=Theme.SUBTITLE_COLOR, anchor="lm")
        lx += 22 + _text_size(draw, label, Theme.font(13))[0] + 18

    path = os.path.join(out_dir, cfg.get("filename", "flow") + ".png")
    img.save(path, optimize=True)

    # --- 同步输出 Mermaid 源文件 ---
    mmd = ["flowchart " + ("TB" if direction == "TB" else "LR")]
    for n in nodes:
        shape = {"start": "([%s])", "end": "([%s])", "decision": "{%s}", "safety": "[[%s]]",
                 "tool": "[/%s/]", "data": "[(%s)]", "process": "[%s]"}.get(n.kind, "[%s]")
        mmd.append(f'  {n.id}{shape % n.label}')
    for e in edges:
        mmd.append(f'  {e.src} -->|{e.label}| {e.dst}' if e.label else f'  {e.src} --> {e.dst}')
    mmd_path = os.path.join(out_dir, cfg.get("filename", "flow") + ".mmd")
    with open(mmd_path, "w", encoding="utf-8") as f:
        f.write("\n".join(mmd) + "\n")

    return path


# -----------------------------------------------------------------------------
# 五、思维导图绘制
# -----------------------------------------------------------------------------
def draw_mindmap(cfg: dict[str, Any], out_dir: str) -> str:
    """
    绘制思维导图：中心主题 + 左右交替的一级分支 + 二级子节点。
    采用辐射曲线连接，配色按分支循环。
    """
    root = cfg.get("root", "中心主题")
    branches = cfg.get("branches", [])
    title = cfg.get("title", "思维导图")

    canvas_w, canvas_h = 1400, 900
    img = Image.new("RGB", (canvas_w, canvas_h), Theme.BG)
    draw = ImageDraw.Draw(img)
    _draw_title(draw, canvas_w, title)

    cx, cy = canvas_w // 2, 430
    root_font = Theme.font(26, bold=True)
    branch_font = Theme.font(19, bold=True)
    leaf_font = Theme.font(16)

    # 中心节点
    rw, rh = 210, 76
    _rounded_box(draw, (cx - rw // 2, cy - rh // 2, cx + rw // 2, cy + rh // 2),
                 (26, 42, 70), (20, 30, 50), radius=30, width=2)
    draw.text((cx, cy), root, font=root_font, fill=(255, 255, 255), anchor="mm")

    n = len(branches)
    # 左右分支数量均分
    left_n = n // 2
    for i, br in enumerate(branches):
        color = Theme.MIND_COLORS[i % len(Theme.MIND_COLORS)]
        side = -1 if i < left_n else 1  # -1 左, 1 右
        # 纵向均匀分布（留出边距）
        slot = (canvas_h - 200) / max(n, 1)
        by = 130 + slot * (i if i < left_n else i - left_n) + slot / 2
        bx = cx + side * 330

        children = br.get("children", [])
        # 一级分支节点
        name = br.get("name", "")
        bw, _ = _text_size(draw, name, branch_font)
        bw = max(120, bw + 40)
        bh = 48
        _rounded_box(draw, (bx - bw // 2, by - bh // 2, bx + bw // 2, by + bh // 2),
                     color, color, radius=16, width=1)
        draw.text((bx, by), name, font=branch_font, fill=(255, 255, 255), anchor="mm")

        # 中心 -> 一级分支 的贝塞尔近似曲线
        start = (cx + side * rw // 2, cy)
        end = (bx - side * bw // 2, by)
        mid_x = (start[0] + end[0]) // 2
        draw.line([start, (mid_x, start[1]), (mid_x, end[1]), end],
                  fill=color, width=3, joint="curve")

        # 二级子节点
        ly0 = by - (len(children) - 1) * 26
        for j, child in enumerate(children):
            ly = ly0 + j * 52
            lx = bx + side * 190
            lw, _ = _text_size(draw, child, leaf_font)
            lw = max(90, lw + 26)
            lh2 = 38
            _rounded_box(draw, (lx - lw // 2, ly - lh2 // 2, lx + lw // 2, ly + lh2 // 2),
                         (255, 255, 255), color, radius=10, width=2)
            draw.text((lx, ly), child, font=leaf_font, fill=(50, 60, 80), anchor="mm")
            draw.line([(bx + side * bw // 2, by), (lx - side * lw // 2, ly)],
                      fill=color, width=2)

    path = os.path.join(out_dir, cfg.get("filename", "mindmap") + ".png")
    img.save(path, optimize=True)

    # --- 同步输出 Mermaid mindmap 源文件 ---
    mmd = ["mindmap", f"  root(({root}))"]
    for br in branches:
        mmd.append(f"    {br.get('name', '')}")
        for child in br.get("children", []):
            mmd.append(f"      {child}")
    mmd_path = os.path.join(out_dir, cfg.get("filename", "mindmap") + ".mmd")
    with open(mmd_path, "w", encoding="utf-8") as f:
        f.write("\n".join(mmd) + "\n")

    return path


# -----------------------------------------------------------------------------
# 六、入口
# -----------------------------------------------------------------------------
def main() -> None:
    if len(sys.argv) < 3:
        print("用法: python diagram_tool.py <config.json> <output_dir>")
        sys.exit(1)
    cfg_path, out_dir = sys.argv[1], sys.argv[2]
    os.makedirs(out_dir, exist_ok=True)
    with open(cfg_path, encoding="utf-8") as f:
        cfg = json.load(f)
    kind = cfg.get("type", "flow")
    if kind == "flow":
        p = draw_flow(cfg, out_dir)
    elif kind == "mindmap":
        p = draw_mindmap(cfg, out_dir)
    else:
        raise ValueError(f"未知图类型: {kind}")
    print("生成成功:", p)


if __name__ == "__main__":
    main()
