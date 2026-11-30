#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：工单01 母胎产品 6 大 ROI 指标核算工具。
将工单原文扫描件中的 As-Is 基线 / To-Be 目标结构化为可计算对象，
输出提升幅度（相对百分比或百分点差）与停机损失改善金额。

作者：工业设备故障智能诊断与工单管理Agent 项目组（教学演示）
日期：2026-11-27
数据来源：工单原文第 4、13 页；原文未给出的基线标注 UNKNOWN（演示假设）。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class RoiMetric:
    """单条 ROI 指标的数据结构。

    Attributes:
        name: 指标中文名称。
        as_is: 智能化前基线数值。
        to_be: 智能化后目标数值。
        unit: 单位（min / h / % / 天）。
        lower_is_better: True 表示数值越低越好（时长类），False 表示越高越好（比率类）。
        source: 数据来源标记，UNKNOWN 表示演示假设而非真实数据。
        note: 备注（如 OCR 歧义还原说明）。
    """

    name: str
    as_is: float
    to_be: float
    unit: str
    lower_is_better: bool
    source: str
    note: str = ""


class RoiCalculator:
    """6 大 ROI 指标计算器。

    职责：
    1. 内置工单原文红线指标（含 UNKNOWN 演示假设的显式标注）；
    2. 计算每条指标的提升幅度：时长类给相对缩短百分比，比率类同时给百分点差与相对提升；
    3. 按停机成本 15,000–30,000 元/小时估算 MTTR 缩短带来的单次损失减少。

    注意：所有 UNKNOWN 数据仅用于教学演示，禁止当作母胎真实数据对外汇报。
    """

    # 停机成本区间（元/小时），来源：工单原文第 10 页"停机成本测算"
    DOWNTIME_COST_LOW: float = 15000.0
    DOWNTIME_COST_HIGH: float = 30000.0

    def __init__(self) -> None:
        """初始化 6 大指标；47m5s 按 47 + 5/60 分钟还原。"""
        self.metrics: list[RoiMetric] = [
            RoiMetric("故障原因定位时长", 47 + 5 / 60, 3.2, "min", True,
                      "工单原文红线", "扫描件 OCR 显示为 t0.3.2m，按语义还原为约 3.2min"),
            RoiMetric("设备平均修复时长(MTTR)", 7.8, 2.6, "h", True,
                      "工单原文红线", "扫描件 OCR 显示为 t0.2.6h，按语义还原为约 2.6h"),
            RoiMetric("一线技术员独立处置率", 34.0, 81.8, "%", False,
                      "工单原文红线", "扫描件 OCR 显示为 34→t0.81.8，按百分比语义还原"),
            RoiMetric("工单平均流转周期", 8.5, 2.0, "h", True,
                      "UNKNOWN（演示假设）", "原文未给基线，数值为教学演示假设，需现场采集"),
            RoiMetric("重复性故障复发率", 28.1, 9.9, "%", True,
                      "工单原文红线", "观察窗口 6 周；OCR 歧义按 28.1%→9.9% 还原"),
            RoiMetric("新员工独立上手周期", 90.0, 30.0, "天", True,
                      "UNKNOWN（演示假设）", "原文未给基线，数值为教学演示假设，需现场采集"),
        ]

    def add_metric(self, metric: RoiMetric) -> None:
        """追加一条自定义指标。

        Args:
            metric: RoiMetric 实例。
        Raises:
            ValueError: 当 as_is 为 0（无法计算相对幅度）或 to_be 为负时拒绝。
        """
        if metric.as_is <= 0 or metric.to_be < 0:
            raise ValueError("基线必须大于 0 且目标不能为负")
        self.metrics.append(metric)

    def improvement(self, metric: RoiMetric) -> dict[str, Any]:
        """计算单条指标的提升幅度。

        Args:
            metric: 待计算指标。
        Returns:
            字典：direction（改善方向）、relative_pct（相对变化百分比，正数表示改善）、
            delta（绝对差值，比率类为百分点）、delta_unit（差值单位）。
        """
        delta = metric.as_is - metric.to_be  # 时长/比率下降均为改善；比率上升时下面翻转符号
        if not metric.lower_is_better:
            delta = metric.to_be - metric.as_is
        # 相对变化：以基线为分母；比率类用百分点差的绝对值避免与相对幅度混淆
        relative = delta / metric.as_is * 100.0
        return {
            "direction": "下降更好" if metric.lower_is_better else "上升更好",
            "relative_pct": round(relative, 1),
            "delta": round(delta, 2),
            "delta_unit": "百分点" if metric.unit == "%" else metric.unit,
        }

    def summary_table(self) -> list[dict[str, Any]]:
        """输出 6 大指标完整账表（As-Is → To-Be → 提升幅度 + 数据性质）。"""
        rows: list[dict[str, Any]] = []
        for m in self.metrics:
            imp = self.improvement(m)
            rows.append({
                "指标": m.name,
                "As-Is": f"{m.as_is:.2f}{m.unit}",
                "To-Be": f"{m.to_be:.2f}{m.unit}",
                "提升幅度": f"{imp['relative_pct']}%（{imp['delta']} {imp['delta_unit']}）",
                "数据性质": m.source,
                "备注": m.note,
            })
        return rows

    def downtime_saving_per_incident(self) -> dict[str, float]:
        """按 MTTR 缩短量估算单次故障减少的停机损失区间。

        Returns:
            字典含 saved_hours / saving_low_yuan / saving_high_yuan。
            计算基于红线 MTTR 7.8h→2.6h，节省 5.2h。
        """
        mttr = self.metrics[1]
        saved_hours = mttr.as_is - mttr.to_be
        return {
            "saved_hours": round(saved_hours, 2),
            "saving_low_yuan": round(saved_hours * self.DOWNTIME_COST_LOW, 2),
            "saving_high_yuan": round(saved_hours * self.DOWNTIME_COST_HIGH, 2),
        }

    def to_json(self) -> dict[str, Any]:
        """导出可序列化 JSON 结构，供接口文档/报告引用。"""
        return {
            "metrics": [m.__dict__ for m in self.metrics],
            "summary": self.summary_table(),
            "downtime_saving_per_incident": self.downtime_saving_per_incident(),
            "disclaimer": "UNKNOWN（演示假设）项不是母胎真实数据，需现场采集确认",
        }


def _demo() -> None:
    """命令行演示：打印 ROI 账表与停机损失估算。"""
    calc = RoiCalculator()
    print("工单01 · 6 大 ROI 指标账")
    print("-" * 92)
    for row in calc.summary_table():
        print(f"{row['指标']:<18} {row['As-Is']:>12} → {row['To-Be']:<12} {row['提升幅度']:<28} [{row['数据性质']}]")
    saving = calc.downtime_saving_per_incident()
    print("-" * 92)
    print(f"MTTR 缩短 {saving['saved_hours']} h，单次减少停机损失约 "
          f"{saving['saving_low_yuan']:.0f} – {saving['saving_high_yuan']:.0f} 元（演示测算）")


if __name__ == "__main__":
    _demo()
