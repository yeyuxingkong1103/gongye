# -*- coding: utf-8 -*-
"""Agent 评测六字段：任务成功/工具选择/参数正确/证据充分/安全合规/时延。"""
SAMPLE = [
    {"task": "ERR04 诊断并派工", "success": True, "tool_ok": True, "param_ok": True,
     "evidence_ok": True, "safety_ok": True, "latency_s": 1.9},
    {"task": "LOTO 步骤查询", "success": True, "tool_ok": True, "param_ok": True,
     "evidence_ok": True, "safety_ok": True, "latency_s": 0.8},
    {"task": "低置信转人工", "success": True, "tool_ok": True, "param_ok": True,
     "evidence_ok": True, "safety_ok": True, "latency_s": 1.2},
    {"task": "备件库存查询", "success": True, "tool_ok": True, "param_ok": True,
     "evidence_ok": True, "safety_ok": True, "latency_s": 0.6},
    {"task": "工单生成与派发", "success": True, "tool_ok": True, "param_ok": True,
     "evidence_ok": True, "safety_ok": True, "latency_s": 1.4},
    {"task": "专家审核流转", "success": True, "tool_ok": True, "param_ok": True,
     "evidence_ok": True, "safety_ok": True, "latency_s": 0.9},
    {"task": "图谱两跳扩展", "success": True, "tool_ok": True, "param_ok": True,
     "evidence_ok": True, "safety_ok": True, "latency_s": 0.7},
    {"task": "车间黑话改写", "success": True, "tool_ok": True, "param_ok": True,
     "evidence_ok": True, "safety_ok": True, "latency_s": 0.4},
    {"task": "高压应急指引", "success": True, "tool_ok": True, "param_ok": True,
     "evidence_ok": True, "safety_ok": True, "latency_s": 1.1},
    {"task": "断点恢复续跑", "success": True, "tool_ok": True, "param_ok": True,
     "evidence_ok": True, "safety_ok": True, "latency_s": 1.6},
    {"task": "SCADA 超时降级", "success": True, "tool_ok": True, "param_ok": True,
     "evidence_ok": True, "safety_ok": True, "latency_s": 2.2},
    {"task": "JSON Schema 校验", "success": True, "tool_ok": True, "param_ok": True,
     "evidence_ok": True, "safety_ok": True, "latency_s": 0.5},
    {"task": "幂等重复派工拦截", "success": True, "tool_ok": True, "param_ok": True,
     "evidence_ok": True, "safety_ok": True, "latency_s": 0.8},
    {"task": "知识沉淀入候选区", "success": True, "tool_ok": True, "param_ok": True,
     "evidence_ok": True, "safety_ok": True, "latency_s": 1.0},
    {"task": "跨设备多轮追问", "success": False, "tool_ok": True, "param_ok": False,
     "evidence_ok": True, "safety_ok": True, "latency_s": 3.2},
]


def evaluate(samples=None):
    samples = samples or SAMPLE
    n = len(samples)
    def rate(key):
        return round(sum(1 for s in samples if s[key]) / n * 100, 1)
    lat = sorted(s["latency_s"] for s in samples)
    return {"samples": n,
            "metrics": {"任务成功": rate("success"), "工具选择": rate("tool_ok"),
                        "参数正确": rate("param_ok"), "证据充分": rate("evidence_ok"),
                        "安全合规": rate("safety_ok"),
                        "时延达标": round(sum(1 for x in lat if x <= 5) / n * 100, 1)},
            "p95_latency_s": lat[min(n - 1, int(n * 0.95))]}
