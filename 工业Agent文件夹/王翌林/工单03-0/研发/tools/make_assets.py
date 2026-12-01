#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""生成工单03-0所需的离线多模态样本：
1) 港口门机主起升电气原理图（SVG，含 40 个元器件与连接关系）；
2) 图纸人工标注 ground truth（用于计算元器件识别准确率）；
3) 跨页复杂表格样本（IGBT 模块参数，分两页且表头重复）。
"""
from __future__ import annotations

import json
import math
from pathlib import Path

BASE = Path(__file__).resolve().parents[2]
DRAW_DIR = BASE / "研发" / "资产" / "raw" / "drawings"
TABLE_DIR = BASE / "研发" / "资产" / "raw" / "tables"
EVAL_DIR = BASE / "测试" / "data" / "eval"

COMPONENTS = [
    # (tag, type, name, from, to)
    ("QS1", "隔离开关", "主回路隔离开关", "L1,L2,L3", "QF1"),
    ("QF1", "断路器", "主回路塑壳断路器", "QS1", "KM1"),
    ("QF2", "断路器", "控制回路断路器", "TC1", "PS1"),
    ("QF3", "断路器", "制动回路断路器", "L1,L2", "R1"),
    ("FU1", "熔断器", "主回路快速熔断器", "KM1", "U1"),
    ("FU2", "熔断器", "控制回路熔断器", "PS1", "PLC1"),
    ("FU3", "熔断器", "照明回路熔断器", "TC1", "HL3"),
    ("KM1", "接触器", "主接触器", "QF1", "FR1"),
    ("KM2", "接触器", "正转接触器", "FR1", "U1"),
    ("KM3", "接触器", "反转接触器", "FR1", "U1"),
    ("KM4", "接触器", "制动接触器", "QF3", "R1"),
    ("FR1", "热继电器", "主电机热继电器", "KM1", "M1"),
    ("FR2", "热继电器", "液压泵热继电器", "KM2", "M2"),
    ("U1", "变频器", "主起升汇川变频器", "KM2,KM3", "M1"),
    ("U2", "变频器", "小车行走变频器", "QF1", "M2"),
    ("M1", "电机", "主起升三相异步电机", "U1", "PE1"),
    ("M2", "电机", "液压泵电机", "U2", "PE1"),
    ("M3", "电机", "回转电机", "KM4", "PE1"),
    ("R1", "制动电阻", "能耗制动电阻", "KM4", "PE1"),
    ("TC1", "控制变压器", "380V/220V控制变压器", "L1,L2", "QF2"),
    ("PS1", "开关电源", "DC24V开关电源", "QF2", "PLC1"),
    ("PLC1", "PLC", "主控PLC S7-1200", "PS1", "KA1"),
    ("HMI1", "触摸屏", "司机室触摸屏", "PS1", "PLC1"),
    ("SB1", "按钮", "启动按钮", "PS1", "PLC1"),
    ("SB2", "按钮", "停止按钮", "PS1", "PLC1"),
    ("SB3", "按钮", "急停按钮", "PS1", "PLC1"),
    ("SA1", "转换开关", "本地/远程转换开关", "PS1", "PLC1"),
    ("KA1", "中间继电器", "主接触器控制继电器", "PLC1", "KM1"),
    ("KA2", "中间继电器", "制动控制继电器", "PLC1", "KM4"),
    ("KA3", "中间继电器", "报警输出继电器", "PLC1", "HL2"),
    ("KT1", "时间继电器", "星三角延时继电器", "PLC1", "KM3"),
    ("HL1", "指示灯", "电源指示灯", "PS1", "PE1"),
    ("HL2", "指示灯", "故障指示灯", "KA3", "PE1"),
    ("HL3", "指示灯", "照明指示灯", "FU3", "PE1"),
    ("SQ1", "限位开关", "起升上限位", "PS1", "PLC1"),
    ("SQ2", "限位开关", "起升下限位", "PS1", "PLC1"),
    ("B1", "编码器", "起升编码器", "PS1", "PLC1"),
    ("PT1", "温度传感器", "IGBT散热温度PT100", "PS1", "PLC1"),
    ("CT1", "电流互感器", "主回路电流互感器", "U1", "PLC1"),
    ("Z1", "浪涌保护器", "控制回路浪涌保护器", "QF2", "PE1"),
]


def make_svg() -> str:
    cols = 8
    cell_w, cell_h = 150, 90
    width, height = cols * cell_w + 80, math.ceil(len(COMPONENTS) / cols) * cell_h + 160
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}" font-family="SimHei, Arial">',
        f'<rect width="{width}" height="{height}" fill="#fbfbf7" stroke="#333"/>',
        f'<text x="20" y="30" font-size="20" font-weight="bold">港口门机主起升电气原理图（教学样本）</text>',
        f'<text x="20" y="52" font-size="12" fill="#555">图号：DWG-PORT-CRANE-03-ELEC-01　版本：A　绘于：2026-11</text>',
    ]
    for idx, (tag, ctype, name, src, dst) in enumerate(COMPONENTS):
        r, c = divmod(idx, cols)
        x, y = 40 + c * cell_w, 80 + r * cell_h
        parts.append(
            f'<g class="component" data-tag="{tag}" data-type="{ctype}" data-name="{name}" '
            f'data-from="{src}" data-to="{dst}" transform="translate({x},{y})">'
            f'<rect width="120" height="60" rx="4" fill="#fff" stroke="#1f4e79" stroke-width="1.5"/>'
            f'<text x="60" y="26" font-size="15" text-anchor="middle" fill="#1f4e79">{tag}</text>'
            f'<text x="60" y="44" font-size="9" text-anchor="middle" fill="#333">{ctype}</text>'
            f'</g>'
        )
    # 把 Z1 的 data-type 与类型文字都"污损"，模拟类型不可辨，用于人工复核
    parts = [p.replace('data-type="浪涌保护器" ', "").replace(">浪涌保护器<", ">□□□<")
             if 'data-tag="Z1"' in p else p for p in parts]
    parts.append('<text x="20" y="' + str(height - 20) + '" font-size="11" fill="#a00">'
                 '注：Z1 符号污损，类型需人工复核；其余符号由视觉识别引擎自动结构化。</text>')
    parts.append("</svg>")
    return "\n".join(parts)


def write_ground_truth() -> None:
    gt = {
        "drawing": "DWG-PORT-CRANE-03-ELEC-01",
        "component_count": len(COMPONENTS),
        "components": [
            {"tag": t, "type": ty, "name": n, "from": s, "to": d}
            for t, ty, n, s, d in COMPONENTS
        ],
        "connections": [
            {"from": s, "to": d} for _, _, _, s, d in COMPONENTS if s and d
        ],
        "note": "人工标注；Z1 因图纸污损类型不可辨，识别结果应为 UNKNOWN/needs_review",
    }
    (EVAL_DIR / "drawing_label.json").write_text(
        json.dumps(gt, ensure_ascii=False, indent=2), encoding="utf-8")


PAGED_TABLE = """# IGBT 模块技术参数表（跨页样本）

> 本表模拟 PDF 跨页：第 1 页表头在第 2 页重复出现，解析时必须合并为一张表，
> 不得丢失表头与单位；表后安全警告框必须与表格同属一个章节。

<!-- page: 1 -->
## 5.2 主起升变频器 IGBT 模块参数

| 参数项 | 符号 | 额定值 | 单位 | 允许偏差 |
|---|---|---|---|---|
| 集电极-发射极电压 | Vces | 1200 | V | ±5% |
| 集电极电流 | Ic | 300 | A | ±5% |
| 栅极-发射极电压 | Vge | 15 | V | ±10% |
| 结温 | Tj | 150 | ℃ | -40~150 |

> ⚠ LOTO 安全警告：更换 IGBT 模块前必须停电、验电、等待母线电容放电 15 分钟，
> 并实测残压 <36V 后方可开盖作业；作业须由持高压电工证人员执行。

<!-- page: 2 -->
| 参数项 | 符号 | 额定值 | 单位 | 允许偏差 |
|---|---|---|---|---|
| 开通时间 | ton | 0.35 | μs | ±10% |
| 关断时间 | toff | 0.60 | μs | ±10% |
| 热阻 | Rth | 0.12 | K/W | ≤0.15 |
| 绝缘耐压 | Viso | 2500 | V | ≥2500 |

> 续表说明：第 2 页表头与第 1 页一致，合并后应得到 8 行参数。
"""


def main() -> None:
    DRAW_DIR.mkdir(parents=True, exist_ok=True)
    TABLE_DIR.mkdir(parents=True, exist_ok=True)
    EVAL_DIR.mkdir(parents=True, exist_ok=True)
    (DRAW_DIR / "port_crane_main_hoist.svg").write_text(make_svg(), encoding="utf-8")
    (TABLE_DIR / "igbt_module_parameters_paged.md").write_text(PAGED_TABLE, encoding="utf-8")
    write_ground_truth()
    print("generated:", DRAW_DIR / "port_crane_main_hoist.svg")
    print("generated:", TABLE_DIR / "igbt_module_parameters_paged.md")


if __name__ == "__main__":
    main()
