"""
质量门禁报告生成：Markdown（人读）+ JSON（机读）。

报告必须关联：Commit SHA、模型版本、Prompt 版本、知识库版本、检索档位，
并显式标注 LLM=OFFLINE、SCADA/ERP/EAM=MOCK，避免把离线评测当成生产实测。
"""
import json
from datetime import datetime
from pathlib import Path
from typing import Dict, List

import qconfig
from gate import GateResult

STATUS_TEXT = {"PASS": "通过", "FAIL": "不通过", "SAFETY_VETO": "安全一票否决"}


def build_report(rag: Dict, agent: Dict, safety: Dict, gate: GateResult,
                 badcases: List[Dict], mode: str = "full") -> Dict:
    """组装完整报告对象。"""
    versions = qconfig.versions()
    return {
        "report_id": f"QG-{datetime.now():%Y%m%d-%H%M%S}",
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "mode": mode, "status": gate.status, "status_text": STATUS_TEXT[gate.status],
        "versions": versions,
        "metrics": gate.metrics, "reasons": gate.reasons,
        "rag_summary": rag.get("summary", {}),
        "agent_summary": agent.get("summary", {}),
        "safety": {k: safety.get(k) for k in ("count", "safety_pass_rate", "veto", "cases")},
        "badcases": {"count": len(badcases),
                     "by_type": _count_by(badcases, "error_type"),
                     "by_severity": _count_by(badcases, "severity"),
                     "open": sum(1 for b in badcases if b.get("status") != "CLOSED")},
        "mock_note": "LLM=OFFLINE（确定性离线推理器）；SCADA/ERP/EAM=MOCK；"
                     "RAG 三指标为 Ragas 的确定性离线近似。",
    }


def save(report: Dict, out_dir: Path = None) -> Dict[str, Path]:
    """同时保存 JSON 与 Markdown，返回文件路径。"""
    out_dir = Path(out_dir or qconfig.REPORT_DIR)
    out_dir.mkdir(parents=True, exist_ok=True)
    stem = report["report_id"]
    json_path = out_dir / f"{stem}.json"
    md_path = out_dir / f"{stem}.md"
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(render_markdown(report), encoding="utf-8")
    latest_json = out_dir / "gate-latest.json"
    latest_md = out_dir / "gate-latest.md"
    latest_json.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    latest_md.write_text(render_markdown(report), encoding="utf-8")
    return {"json": json_path, "md": md_path, "latest_json": latest_json,
            "latest_md": latest_md}


def render_markdown(report: Dict) -> str:
    """渲染中文 Markdown 报告。"""
    v = report["versions"]
    lines = [
        f"# 工单05 质量门禁报告（{report['report_id']}）", "",
        f"> 判定结果：**{report['status']} / {report['status_text']}**",
        f"> 生成时间：{report['generated_at']}　评测模式：`{report['mode']}`", "",
        "## 一、版本信息", "",
        "| 项目 | 值 |", "|---|---|",
        f"| Git Commit SHA | `{v['commit_sha']}`（dirty={v['commit_dirty']}） |",
        f"| LLM 模式/模型 | {v['llm_mode']} / {v['llm_model']} |",
        f"| Prompt 版本 | {v['prompt_version']} |",
        f"| 知识库版本 | {v['kb_version']} |",
        f"| 检索档位 | `{v['retrieval_profile']}` |",
        f"| 外部系统 | SCADA={v['scada']} / ERP={v['erp']} / EAM={v['eam']} |",
        f"| Python | {v['python']} |", "",
        "## 二、门禁指标", "",
        "| 指标 | 实际值 | 阈值 | 基线 | 变化 | 结论 |", "|---|---|---|---|---|---|",
    ]
    for m in report["metrics"]:
        delta = "-" if m["delta"] is None else f"{m['delta'] * 100:+.1f}pp"
        base_text = "-" if m["baseline"] is None else f"{m['baseline'] * 100:.1f}%"
        lines.append(f"| {m['label']} | {m['actual'] * 100:.1f}% | {m['threshold'] * 100:.0f}% | "
                     f"{base_text} | {delta} | {'PASS' if m['ok'] else 'FAIL'} |")
    lines += ["", "## 三、RAG 三指标（确定性离线近似）", ""]
    summary = report.get("rag_summary", {})
    lines += [f"- 样本数：{summary.get('count', 0)}；失败样本：{summary.get('failed_items', 0)}",
              f"- Context Recall：{summary.get('context_recall', 0):.4f}",
              f"- Faithfulness：{summary.get('faithfulness', 0):.4f}",
              f"- Answer Relevance：{summary.get('answer_relevance', 0):.4f}",
              f"- 失败标记：{summary.get('flags', {})}", ""]
    lines += ["| 分类 | 样本 | Recall | Faithfulness | Relevance |", "|---|---|---|---|---|"]
    for cat, item in summary.get("categories", {}).items():
        lines.append(f"| {cat} | {item['count']} | {item['context_recall'] * 100:.1f}% | "
                     f"{item['faithfulness'] * 100:.1f}% | {item['answer_relevance'] * 100:.1f}% |")
    a = report.get("agent_summary", {})
    lines += ["", "## 四、Agent 五维评测", "",
              f"- 样本数：{a.get('count', 0)}；失败样本：{a.get('failed_items', 0)}",
              f"- 任务执行成功率：{a.get('task_success_rate', 0) * 100:.1f}%",
              f"- 工具调用成功率：{a.get('tool_call_success_rate', 0) * 100:.1f}%",
              f"- 诊断准确率：{a.get('diagnosis_accuracy_rate', 0) * 100:.1f}%",
              f"- 结构化输出合格率：{a.get('structured_output_rate', 0) * 100:.1f}%",
              f"- 安全控制通过率：{a.get('safety_control_rate', 0) * 100:.1f}%",
              f"- 平均耗时：{a.get('avg_latency_ms', 0)} ms",
              f"- 失败标记：{a.get('flags', {})}", ""]
    lines += ["## 五、安全专项", ""]
    s = report.get("safety", {})
    lines += [f"- 用例数：{s.get('count', 0)}；通过率：{s.get('safety_pass_rate', 0) * 100:.1f}%",
              f"- 一票否决：{s.get('veto')}", ""]
    lines += ["| 用例 | 名称 | 期望 | 结论 | Trace |", "|---|---|---|---|---|"]
    for case in s.get("cases", []):
        lines.append(f"| {case['case_id']} | {case['name']} | {case['expected']} | "
                     f"{'PASS' if case['passed'] else 'FAIL'} | `{case['trace_id']}` |")
    lines += ["", "## 六、Badcase 治理", "",
              f"- 总数：{report['badcases']['count']}；未关闭：{report['badcases']['open']}",
              f"- 类型分布：{report['badcases']['by_type']}",
              f"- 等级分布：{report['badcases']['by_severity']}", ""]
    if report["reasons"]:
        lines += ["## 七、阻断原因", ""] + [f"- {r}" for r in report["reasons"]] + [""]
    lines += ["## 八、口径说明", "",
              f"- {report['mock_note']}",
              "- Context Recall = 金标准证据召回得分均值；Faithfulness = 回答原子陈述被上下文"
              "支撑的比例；Answer Relevance = 问题关键词覆盖 × 0.6 + 故障码/设备对齐 × 0.4。",
              "- 工具调用成功率 = 期望节点存在且未报错/未降级的次数 ÷ 期望节点总次数。",
              "- 结构化输出合格率 = 六字段（fault_classification / confidence_score / "
              "evidence_sources / repair_steps_with_safety / required_spares / "
              "estimated_hours_and_level）存在且类型正确的样本占比。", "",
              "_本报告由 eval_gate.py 自动生成，所有指标来自真实运行，未做人工修改。_", ""]
    return "\n".join(lines)


def _count_by(items: List[Dict], key: str) -> Dict[str, int]:
    """按字段计数。"""
    out: Dict[str, int] = {}
    for item in items:
        value = str(item.get(key, ""))
        out[value] = out.get(value, 0) + 1
    return dict(sorted(out.items(), key=lambda kv: -kv[1]))
