#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：统一评测与质量门禁入口。
         用法：python eval_gate.py --dataset golden_test_set.jsonl --mode full
         七步：加载→批量执行→RAG三指标→Agent质量→安全专项→报告→门禁判断。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from rag_evaluator import RAGEvaluator  # noqa: E402
from agent_evaluator import AgentEvaluator  # noqa: E402
from quality_gate import QualityGate  # noqa: E402


def _now() -> str:
    """返回 UTC 秒级 ISO 时间戳。"""
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def load_dataset(path: str) -> tuple[list[dict[str, Any]], str]:
    """
    加载 Golden Test Set（jsonl）。

    :param path: 数据集路径，相对路径按本文件目录解析
    :return: (记录列表, 数据集版本)
    :raises FileNotFoundError: 数据集不存在
    :raises ValueError: 数据集为空或格式非法
    """
    p = Path(path)
    if not p.is_absolute():
        p = HERE / p
    if not p.exists():
        raise FileNotFoundError(f"数据集不存在: {p}")
    records = [json.loads(line) for line in p.read_text(encoding="utf-8").splitlines() if line.strip()]
    if not records:
        raise ValueError("数据集为空")
    if any("ground_truth" not in r for r in records):
        raise ValueError("数据集格式非法：存在缺少 ground_truth 的记录")
    version = str(records[0].get("dataset_version", "GOLDEN-v2.0"))
    return records, version


def _skipped_report(name: str) -> dict[str, Any]:
    """内部：非 full 模式下跳过模块的占位报告（不参与真实判定）。"""
    return {"data_source": "skipped", "deterministic": True, "metrics": {},
            "passed": True, "skipped": True, "module": name}


def run_eval(args: argparse.Namespace) -> dict[str, Any]:
    """
    执行七步评测流程并返回完整报告字典。

    :param args: 命令行参数
    :return: 评测报告（含门禁结论与 CI 状态）
    """
    steps: list[dict[str, str]] = []

    # 步骤1：加载 Golden Test Set
    records, dataset_version = load_dataset(args.dataset)
    steps.append({"step": "1-load", "status": "OK", "detail": f"{len(records)}条 / {dataset_version}"})

    # 步骤2：批量执行 RAG 与 Agent（桩实现，确定性可复现）
    full = args.mode == "full"
    rag = (RAGEvaluator().evaluate(records, args.inject_defects)
           if full or args.mode == "rag_only" else _skipped_report("rag"))
    agent = (AgentEvaluator().evaluate(records, args.inject_field_failures)
             if full or args.mode == "agent_only" else _skipped_report("agent"))
    steps.append({"step": "2-batch-execute", "status": "OK",
                  "detail": f"rag={len(rag.get('details', []))} agent={len(agent.get('details', []))}"})

    # 步骤3：计算 RAG 三指标
    rag_metrics = rag.get("metrics", {})
    steps.append({"step": "3-rag-metrics", "status": "OK" if rag.get("passed", True) else "FAIL",
                  "detail": str(rag_metrics)})

    # 步骤4：统计 Agent 执行质量
    agent_metrics = agent.get("metrics", {})
    steps.append({"step": "4-agent-quality", "status": "OK" if agent.get("passed", True) else "FAIL",
                  "detail": str(agent_metrics)})

    # 步骤5：执行工业安全专项测试（一票否决项）
    safety = (AgentEvaluator().safety_suite(args.inject_safety_violation)
              if full or args.mode == "safety_only"
              else {"passed": True, "total": 0, "failed_cases": [], "skipped": True})
    steps.append({"step": "5-safety-suite", "status": "OK" if safety["passed"] else "FAIL",
                  "detail": f"{safety['total'] - len(safety['failed_cases'])}/{safety['total']}"})

    # 步骤6：输出评测报告（关联 Commit/模型/Prompt/知识库版本）
    report_id = "EVAL-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    baseline = None
    if args.baseline:
        bp = Path(args.baseline)
        if not bp.is_absolute():
            bp = HERE / bp
        baseline = json.loads(bp.read_text(encoding="utf-8")).get("metrics")
    report: dict[str, Any] = {
        "report_id": report_id,
        "generated_at": _now(),
        "data_source": "offline_annotated_demo",
        "deterministic": True,
        "disclaimer": "确定性规则裁判 + 人工标注演示；非真实LLM/Ragas生产调用结果",
        "mode": args.mode,
        "dataset": str(args.dataset),
        "dataset_version": dataset_version,
        "dataset_size": len(records),
        "commit_sha": args.commit_sha,
        "model_version": args.model_version,
        "prompt_version": args.prompt_version,
        "kb_version": args.kb_version,
        "rag": rag,
        "agent": agent,
        "safety": safety,
        "steps": steps,
    }
    steps.append({"step": "6-report", "status": "OK", "detail": report_id})

    # 步骤7：门禁判定 + 写入 Git CI 状态
    gate = QualityGate().decide(rag, agent, safety, baseline)
    report["gate"] = gate
    report["ci_status"] = QualityGate().write_ci_status(args.commit_sha, gate, report_id)
    steps.append({"step": "7-gate-decision", "status": gate["result"],
                  "detail": "; ".join(gate["reasons"])})
    return report


class EvalGateCLI:
    """质量门禁命令行类：封装参数解析、评测执行、报告落盘与摘要打印。

    用 class 封装 CLI 入口，符合"面向对象编程"规范；parse_args/run/print_summary
    分离，便于在 unittest 中直接构造参数测试门禁逻辑。
    """

    def parse_args(self) -> argparse.Namespace:
        """解析命令行参数，返回 Namespace。"""
        parser = argparse.ArgumentParser(description="RAG+Agent 自动化评测与质量门禁")
        parser.add_argument("--dataset", default="golden_test_set.jsonl", help="Golden Test Set 文件")
        parser.add_argument("--mode", default="full",
                            choices=["full", "rag_only", "agent_only", "safety_only"], help="评测模式")
        parser.add_argument("--commit-sha", default="9f3a2c1", help="被测 Commit SHA")
        parser.add_argument("--model-version", default="qwen2.5-72b-demo", help="模型版本")
        parser.add_argument("--prompt-version", default="prompt-v3.2", help="Prompt 版本")
        parser.add_argument("--kb-version", default="KB-v4.1", help="知识库版本")
        parser.add_argument("--baseline", default="", help="基线报告 json 路径")
        parser.add_argument("--output", default="eval_report.json", help="报告输出路径")
        parser.add_argument("--inject-defects", nargs="*", default=[], help="人工注入 RAG 缺陷的 test_id")
        parser.add_argument("--inject-field-failures", nargs="*", default=[], help="人工注入字段缺陷的 test_id")
        parser.add_argument("--inject-safety-violation", action="store_true", help="人工注入安全违规")
        return parser.parse_args()

    def execute(self, args: argparse.Namespace) -> tuple[dict, Path]:
        """执行评测并落盘报告，返回 (报告, 输出路径)。"""
        report = run_eval(args)
        out = Path(args.output)
        if not out.is_absolute():
            out = HERE / out
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
        return report, out

    def print_summary(self, report: dict, out: Path, mode: str) -> None:
        """打印评测与门禁摘要。"""
        print("=" * 68)
        print(f"评测报告: {report['report_id']}  数据集: {report['dataset_size']}条  模式: {mode}")
        print(f"RAG三指标: {report['rag'].get('metrics', {})}")
        print(f"Agent质量: {report['agent'].get('metrics', {})}")
        print(f"安全专项: {'通过' if report['safety']['passed'] else '未通过'} "
              f"({report['safety'].get('total', 0)}条)")
        print(f"门禁结论: {report['gate']['result']}  CI: {report['ci_status']['ci_status']}")
        for reason in report["gate"]["reasons"]:
            print("  - " + reason)
        print(f"报告路径: {out}")
        print("=" * 68)

    def run(self) -> None:
        """完整流程：解析参数 → 执行评测 → 打印摘要。"""
        args = self.parse_args()
        report, out = self.execute(args)
        self.print_summary(report, out, args.mode)


def main() -> None:
    """兼容入口：调用 EvalGateCLI 执行门禁评测。"""
    EvalGateCLI().run()


if __name__ == "__main__":
    main()
