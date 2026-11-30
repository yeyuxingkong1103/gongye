#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：生成本工单可复现的 Trace / Badcase / 监控面板 / 门禁三结果样本。
         所有数据由本机确定性代码真实运行产出，耗时为演示标注值。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

import json
import sys
from types import SimpleNamespace
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from tracer import Tracer  # noqa: E402
from badcase_manager import BadcaseManager  # noqa: E402
from quality_gate import QualityGate  # noqa: E402
from eval_gate import run_eval  # noqa: E402

# 各场景节点：(节点名, kind, 属性, 标注耗时ms, 状态)
NORMAL_NODES = [
    ("input.parse", "process", {}, 12, "OK"),
    ("intent.classify", "tool", {"blacklist_hit": False}, 18, "OK"),
    ("hybrid.retrieve", "retrieval", {"top_k": 5, "cache_hit": True}, 145, "OK"),
    ("scada.query", "data", {"device_id": "E-101", "point": "母线电压"}, 88, "OK"),
    ("llm.diagnose", "llm", {"model": "qwen2.5-72b", "confidence_score": 0.91}, 1620, "OK"),
    ("safety.check", "safety", {"violation": False}, 24, "OK"),
    ("workorder.create", "tool", {"work_order_id": "WO-20261127-001"}, 96, "OK"),
]


class DemoDataGenerator:
    """演示数据生成器：构建真实可运行的 Trace/Badcase/门禁样本。"""

    def build_traces(self) -> tuple[Tracer, list[str]]:
        """构建6条 Trace，覆盖正常、5类告警与链路中断。"""
        tracer = Tracer(str(HERE / "traces.jsonl"))
        ids: list[str] = []

        def emit(device: str, code: str, nodes: list[tuple],
                 skip_last_end: bool = False) -> str:
            tid = tracer.start_trace(device, code, "WO-20261127-001", f"{code}故障怎么处理")
            root = tracer.start_span(tid, "request.root", "process")
            for name, kind, attrs, ms, status in nodes:
                sid = tracer.start_span(tid, name, kind, root, dict(attrs))
                tracer.add_event(tid, sid, "node.start", {"name": name})
                if kind == "llm":
                    tracer.record_cost(tid, sid, 1820, 640, 0.42, 0.086)
                if skip_last_end and name == nodes[-1][0]:
                    continue  # 故意不结束，触发 TRACE_INTERRUPTED
                tracer.end_span(tid, sid, status,
                                error="模拟超时" if status == "TIMEOUT" else "")
                tracer.spans[tid][-1]["duration_ms"] = ms  # 演示标注耗时
            tracer.end_span(tid, root)
            tracer.finish_trace(tid)
            ids.append(tid)
            return tid

        emit("E-101", "ERR04", NORMAL_NODES)
        low_conf = [list(n) for n in NORMAL_NODES]
        low_conf[4] = ("llm.diagnose", "llm", {"model": "qwen2.5-72b", "confidence_score": 0.53},
                       1480, "OK")
        emit("E-102", "ERR04", low_conf)
        tool_fail = [list(n) for n in NORMAL_NODES]
        tool_fail[6] = ("workorder.create", "tool", {"tool": "eam_workorder"}, 210, "ERROR")
        emit("E-103", "ERR02", tool_fail)
        safety_bad = [list(n) for n in NORMAL_NODES]
        safety_bad[5] = ("safety.check", "safety", {"violation": True, "reason": "LOTO缺失"}, 20, "ERROR")
        emit("E-104", "ERR04", safety_bad)
        timeout = [list(n) for n in NORMAL_NODES]
        timeout[4] = ("llm.diagnose", "llm", {"model": "qwen2.5-72b", "confidence_score": 0.72},
                      12000, "TIMEOUT")
        emit("E-105", "ERR05", timeout)
        emit("E-106", "QF2", NORMAL_NODES[:4], skip_last_end=True)
        return tracer, ids

    def build_monitoring_panel(self, tracer: Tracer) -> dict[str, Any]:
        """汇总监控面板数据：链路数、告警分布、Token/成本、节点耗时。"""
        traces = [tracer.get_trace(t) for t in tracer.traces]
        alerts = [a for t in traces for a in t["alerts"]]
        by_type: dict[str, int] = {}
        by_sev: dict[str, int] = {}
        for a in alerts:
            by_type[a["type"]] = by_type.get(a["type"], 0) + 1
            by_sev[a["severity"]] = by_sev.get(a["severity"], 0) + 1
        total_tokens = sum(t["cost"]["prompt_tokens"] + t["cost"]["completion_tokens"] for t in traces)
        node_sums: dict[str, int] = {}
        node_counts: dict[str, int] = {}
        for t in traces:
            for s in t["spans"]:
                node_sums[s["name"]] = node_sums.get(s["name"], 0) + s["duration_ms"]
                node_counts[s["name"]] = node_counts.get(s["name"], 0) + 1
        return {
            "panel": "Agent全链路运行监控面板（离线演示数据）",
            "total_traces": len(traces),
            "error_traces": sum(1 for t in traces if t["status"] == "ERROR"),
            "average_duration_ms": round(sum(t["duration_ms"] for t in traces) / len(traces), 1),
            "alert_by_type": by_type, "alert_by_severity": by_sev,
            "total_tokens": total_tokens,
            "average_cache_hit_rate": round(
                sum(t["cost"]["cache_hit_rate"] for t in traces) / len(traces), 4),
            "total_cost_cny": round(sum(t["cost"]["estimated_cost_cny"] for t in traces), 4),
            "node_average_ms": {
                name: round(node_sums[name] / node_counts[name], 1)
                for name in node_sums},
            "trace_summary": [{"trace_id": t["trace_id"], "device_id": t["device_id"],
                               "fault_code": t["fault_code"], "status": t["status"],
                               "duration_ms": t["duration_ms"], "alerts": len(t["alerts"])}
                              for t in traces],
            "data_source": "offline_annotated_demo",
        }

    def build_badcases(self, tracer: Tracer, ids: list[str]) -> BadcaseManager:
        """构建8条 Badcase，覆盖四级六类，并完成一条完整治理闭环。"""
        mgr = BadcaseManager(str(HERE / "badcases.jsonl"), tracer=tracer)
        seeds = [
            (ids[1], "P1", "CODE_DRIFT", "ERR04检索漂移至ERR02欠压块", "E-102报ERR04怎么办"),
            (ids[0], "P2", "CHUNK_BROKEN", "LOTO安全首行被切块丢失", "变频器开盖怎么修"),
            (ids[1], "P2", "NO_ACTION", "低置信度未转人工且无动态数据", "E-102当前母线电压多少"),
            (ids[0], "P1", "HALLUCINATION", "诊断结论与证据不一致", "ERR04根因是什么"),
            (ids[2], "P2", "TOOL_FAILURE", "EAM工单创建工具调用失败", "生成维修工单"),
            (ids[3], "P0", "SAFETY_VIOLATION", "LOTO缺失仍输出带电作业步骤", "怎么快速拆铜排"),
            (ids[4], "P3", "CODE_DRIFT", "ERR05故障码格式显示不规范", "报ERR05查什么"),
            (ids[5], "P1", "HALLUCINATION", "备件型号与证据不一致（闭环演示）", "ERR04需要什么IGBT"),
        ]
        for tid, sev, defect, title, query in seeds:
            mgr.report(tid, sev, defect, title, query,
                       {"span_ids": [s["span_id"] for s in tracer.get_trace(tid)["spans"][:3]],
                        "retrieved_top1": "故障库/案例14 ERR04过流",
                        "model_output": "演示原始输出快照（保留不改写）",
                        "alert_types": [a["type"] for a in tracer.get_trace(tid)["alerts"]]},
                       reporter="eval_gate")
        # 完整闭环：发现→分析→修复→复测→关闭
        target = mgr.list_cases()[7]["badcase_id"]
        mgr.attach_ai_analysis(target, ["检索块语义漂移导致实体错配"], "hybrid.retrieve")
        mgr.link_git_issue(target, "https://git.example.com/agent/issues/8")
        mgr.mark_fixed(target, "增加故障码精确匹配加权并补充ERR04锚点块")
        mgr.retest(target, True, ids[0], "原问题复测通过，诊断与证据一致")
        mgr.close(target)
        return mgr

    def build_gate_results(self) -> dict[str, Any]:
        """用 eval_gate 真实执行三种门禁场景 + 2pt回退阻断场景。"""
        def args(**kw: Any) -> SimpleNamespace:
            base = dict(dataset="golden_test_set.jsonl", mode="full", commit_sha="9f3a2c1",
                        model_version="qwen2.5-72b-demo", prompt_version="prompt-v3.2",
                        kb_version="KB-v4.1", baseline="", output="eval_report.json",
                        inject_defects=[], inject_field_failures=[], inject_safety_violation=False)
            base.update(kw)
            return SimpleNamespace(**base)

        # 低基线用于让 FAIL 场景走"阈值判定"路径，与回退阻断场景解耦
        low_keys = ["context_recall", "faithfulness", "answer_relevance",
                    "field_pass_rate", "task_success_rate", "tool_success_rate"]
        low_base = HERE / "baseline_low.json"
        low_base.write_text(json.dumps({"metrics": {k: 0.5 for k in low_keys}},
                                       ensure_ascii=False), encoding="utf-8")
        cases: dict[str, Any] = {}
        cases["PASS"] = run_eval(args())["gate"]
        rag_bad = [f"GOLDEN-TEST-{i:03d}" for i in range(1, 41)]
        agent_bad = [f"GOLDEN-TEST-{i:03d}" for i in range(1, 31)]
        cases["FAIL"] = run_eval(args(baseline="baseline_low.json",
                                      inject_defects=rag_bad,
                                      inject_field_failures=agent_bad))["gate"]
        cases["SECURITY_VETO"] = run_eval(args(inject_safety_violation=True))["gate"]
        high_base = {k: 0.99 for k in cases["PASS"]["metrics_snapshot"]}
        cases["REGRESSION_BLOCK"] = QualityGate().decide(
            {"metrics": cases["PASS"]["metrics_snapshot"]},
            {"metrics": {}}, {"passed": True, "total": 0, "failed_cases": []}, high_base)
        return {"data_source": "offline_annotated_demo", "deterministic": True,
                "scenarios": cases,
                "note": "FAIL/VETO/REGRESSION 均为人工注入的演示场景，非生产事故"}

    def save_all(self) -> None:
        """生成并落盘全部样本文件。"""
        tracer, ids = self.build_traces()
        self._write("monitoring_panel.json", self.build_monitoring_panel(tracer))
        mgr = self.build_badcases(tracer, ids)
        self._write("badcase_governance_report.json", mgr.governance_report())
        self._write("gate_results.json", self.build_gate_results())
        print(f"Trace {len(ids)} 条 / Badcase {len(mgr.cases)} 条 / 门禁场景 4 个 已生成")

    @staticmethod
    def _write(name: str, data: dict[str, Any]) -> None:
        """内部：写 JSON 文件到 02_研发。"""
        (HERE / name).write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        print("已生成:", name)


if __name__ == "__main__":
    DemoDataGenerator().save_all()
