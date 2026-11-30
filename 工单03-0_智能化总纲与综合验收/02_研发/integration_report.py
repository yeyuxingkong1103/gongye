#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=============================================================================
模块用途：工单03-0 端到端综合验收报告生成器（IntegrationReport）
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
说明：汇总流水线轨迹、15动作核验、9条一票否决核验与验收矩阵，
      输出 Markdown + JSON 双格式报告，作为工单03四子工单合并验收证据。
=============================================================================
"""
from __future__ import annotations

import json
import os
from datetime import datetime
from typing import Any


class IntegrationReport:
    """端到端综合验收报告生成器：负责报告组装、序列化与落盘。"""

    def __init__(self, project_name: str = "工单03-0 智能化总纲与综合验收") -> None:
        """初始化报告生成器，project_name 用于报告标题。"""
        self.project_name = project_name

    def build(self, run_result: dict[str, Any], veto_report: dict[str, Any],
              action_report: dict[str, Any], matrix: dict[str, Any]) -> dict[str, Any]:
        """
        组装完整验收报告数据对象。
        参数：run_result 流水线结果；veto_report 否决核验；action_report 动作核验；matrix 验收矩阵。
        返回：含 overall_passed 总判定的报告字典。
        """
        overall = bool(action_report["passed"] and veto_report["passed"])
        return {
            "project": self.project_name,
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "case": run_result.get("case", "UNKNOWN"),
            "environment": run_result.get("environment", "UNKNOWN"),
            "data_disclaimer": run_result.get("data_disclaimer", "UNKNOWN"),
            "question": run_result.get("question", ""),
            "overall_passed": overall,
            "conclusion": "通过：四子工单端到端综合验收合格"
            if overall else "不通过：存在未完成动作或触发一票否决项",
            "action_report": action_report,
            "veto_report": veto_report,
            "matrix": matrix,
            "traces": run_result.get("traces", []),
        }

    def to_markdown(self, report: dict[str, Any]) -> str:
        """将报告对象渲染为 Markdown 文本，便于人工审阅与归档。"""
        lines = [
            f"# {report['project']} —— 端到端综合验收报告", "",
            f"- 生成时间：{report['generated_at']}",
            f"- 综合案例：{report['case']}",
            f"- 运行环境：{report['environment']}（{report['data_disclaimer']}）",
            f"- 技师提问：{report['question']}",
            f"- **总判定：{'通过' if report['overall_passed'] else '不通过'}**",
            f"- 结论：{report['conclusion']}", "",
            "## 一、15 动作逐条核验", "",
            "| 序号 | 动作 | 模块 | 判定 | 关键判据 |",
            "|---|---|---|---|---|",
        ]
        for item in report["action_report"]["items"]:
            lines.append(
                f"| {item['action_id']} | {item['name']} | {item['module']} | "
                f"{'通过' if item['passed'] else '未通过'} | {item['criterion']} |"
            )
        lines += ["", "## 二、9 条一票否决核验", "",
                  "| 编号 | 否决项 | 判定 | 说明 |", "|---|---|---|---|"]
        for item in report["veto_report"]["items"]:
            lines.append(
                f"| {item['item_id']} | {item['name']} | "
                f"{'通过' if item['passed'] else '触发否决'} | {item['reason']} |"
            )
        lines += ["", "## 三、综合验收矩阵", "",
                  "| 指标 | 目标 | 实际 | 数据来源 | 达标 |", "|---|---|---|---|---|"]
        for row in report["matrix"]["rows"]:
            lines.append(
                f"| {row['metric']} | {row['target']} | {row['actual']} | "
                f"{row['source']} | {'是' if row['met'] else '否/待测'} |"
            )
        lines += ["", "> 注：" + report["matrix"]["note"], ""]
        return "\n".join(lines)

    def save(self, report: dict[str, Any], output_dir: str) -> tuple[str, str]:
        """
        将报告写入输出目录（自动创建目录）。
        参数：report 报告对象；output_dir 目标目录。
        返回：(json路径, markdown路径)。
        """
        os.makedirs(output_dir, exist_ok=True)
        json_path = os.path.join(output_dir, "综合验收报告.json")
        md_path = os.path.join(output_dir, "综合验收报告.md")
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=2)
        with open(md_path, "w", encoding="utf-8") as f:
            f.write(self.to_markdown(report))
        return json_path, md_path
