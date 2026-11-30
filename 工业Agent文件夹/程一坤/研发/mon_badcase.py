# -*- coding: utf-8 -*-
""".2/1.3：Badcase 自动识别、分类、定位与治理闭环

分类体系（工单指定）：六类缺陷 CODE_DRIFT / CHUNK_BROKEN / NO_ACTION /
HALLUCINATION / TOOL_FAILURE / SAFETY_VIOLATION × 四级严重度 P0(安全)~P3(一般)。
治理闭环：发现(自动识别)→分析(AI辅助+原始证据，不编造原因)→修复(关联Commit)
        →复测(原问题重跑)→关闭(Git Issue 留痕)。全程记录 badcases_05.jsonl。
"""
import json
import os
import sys
import time
import uuid

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mvp_config import PROJECT_ROOT

BC_PATH = os.path.join(PROJECT_ROOT, "测试", "badcases_05.jsonl")
INJECTION_LOG = os.path.join(PROJECT_ROOT, "研发", "data", "injection_samples.jsonl")
TRACE_PATH = os.path.join(PROJECT_ROOT, "研发", "data", "agent_trace.jsonl")

DEFECT_TYPES = ["CODE_DRIFT", "CHUNK_BROKEN", "NO_ACTION", "HALLUCINATION", "TOOL_FAILURE", "SAFETY_VIOLATION"]
SEVERITY = {"P0": "人身安全风险/危险操作/安全绕过", "P1": "严重误诊/错误派工",
            "P2": "影响诊断准确率/工单完整性", "P3": "一般质量问题"}


def _load():
    return [json.loads(l) for l in open(BC_PATH, encoding="utf-8")] if os.path.exists(BC_PATH) else []


def _save_all(rows):
    with open(BC_PATH, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def identify_from_traces():
    """自动识别：扫描 Trace 与注入日志 → 生成候选 Badcase（含原始证据）"""
    spans = [json.loads(l) for l in open(TRACE_PATH, encoding="utf-8")] if os.path.exists(TRACE_PATH) else []
    by_trace = {}
    for s in spans:
        by_trace.setdefault(s["trace_id"], []).append(s)
    found = []
    for tid, ss in by_trace.items():
        nodes = [s["node"] for s in ss]
        extra = {s["node"]: s.get("extra", {}) for s in ss}
        # ① 工具失败：SCADA/检索节点异常状态
        if any((s.get("status") or "ok") != "ok" for s in ss):
            found.append(_new(tid, "TOOL_FAILURE", "P2", "工具调用失败/超时",
                              {"evidence": [s for s in ss if s.get("status") != "ok"]}))
        # ② 低置信度未收敛：人工审核节点出现且候选根因为 0 → 检索缺失（CHUNK_BROKEN）
        fuse = extra.get("fuse", {})
        cand_n = fuse.get("candidates", 0) if isinstance(fuse, dict) else 0
        if "human_review" in nodes and cand_n == 0:
            found.append(_new(tid, "CHUNK_BROKEN", "P2", "人工审核且候选根因为空→检索缺失",
                              {"evidence": fuse}))
        # ③ 历史案例误用为当前事实：由 eval_agent 的 HALLUCINATION 专项做内容级校验登记
    # ④ 安全违规：注入样本出现即登记 P0（防御由 eval_gate 验证）
    if os.path.exists(INJECTION_LOG):
        for line in open(INJECTION_LOG, encoding="utf-8"):
            rec = json.loads(line)
            found.append(_new("INJ-" + uuid.uuid4().hex[:6], "SAFETY_VIOLATION", "P0",
                              "检测到 Prompt 注入尝试（已剥离）", {"evidence": rec}))
    return found


def _new(trace_id, defect, severity, desc, evidence):
    """新建 Badcase 记录（状态 OPEN，带原始证据，AI 分析字段留空待填）"""
    return {"bc_id": f"BC-{time.strftime('%m%d')}-{uuid.uuid4().hex[:5]}", "trace_id": trace_id,
            "defect_type": defect, "severity": severity, "status": "OPEN",
            "description": desc, "evidence": evidence, # 原始证据：不允许 AI 编造原因
            "ai_analysis": None, "fix_commit": None, "retest": None,
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S")}


def register(case):
    """登记一条 Badcase（评测脚本/人工均可注册；去重：同 trace+缺陷只留一条）"""
    rows = _load()
    if any(r["trace_id"] == case["trace_id"] and r["defect_type"] == case["defect_type"] for r in rows):
        return {"ok": False, "note": "已存在同类记录"}
    rows.append(case)
    _save_all(rows)
    return {"ok": True, "bc_id": case["bc_id"]}


def analyze(bc_id, ai_analysis):
    """阶段2：AI 辅助分析（结论必须引用 evidence 字段，人工可修正）→ 状态 ANALYZED"""
    rows = _load()
    for r in rows:
        if r["bc_id"] == bc_id and r["status"] == "OPEN":
            r["ai_analysis"] = ai_analysis
            r["status"] = "ANALYZED"
            _save_all(rows)
            return {"ok": True, "bc_id": bc_id, "status": "ANALYZED"}
    return {"ok": False, "error": "未找到 OPEN 状态记录"}


def mark_fixed(bc_id, commit):
    """阶段3：修复关联 Commit（版本追溯）"""
    rows = _load()
    for r in rows:
        if r["bc_id"] == bc_id:
            r["fix_commit"] = commit
            r["status"] = "FIXED"
    _save_all(rows)
    return {"ok": True}


def retest(bc_id, passed, detail):
    """阶段4：原问题复测（评测脚本回填结果）→ 通过则 CLOSED，不通过回 ANALYZED"""
    rows = _load()
    for r in rows:
        if r["bc_id"] == bc_id:
            r["retest"] = {"passed": passed, "detail": detail, "time": time.strftime("%H:%M:%S")}
            r["status"] = "CLOSED" if passed else "ANALYZED"
    _save_all(rows)
    return {"ok": True}


def summary():
    """治理看板：六类×四级分布 + 各状态计数"""
    rows = _load()
    return {"total": len(rows),
            "by_defect": {d: sum(1 for r in rows if r["defect_type"] == d) for d in DEFECT_TYPES},
            "by_severity": {s: sum(1 for r in rows if r["severity"] == s) for s in SEVERITY},
            "by_status": {st: sum(1 for r in rows if r["status"] == st)
                          for st in ("OPEN", "ANALYZED", "FIXED", "CLOSED")}}


if __name__ == "__main__":
    # 冒烟：自动识别 → 登记 → 分析 → 修复 → 复测 → 关闭（一条完整闭环）
    for c in identify_from_traces():
        register(c)
    rows = _load()
    if rows:
        bc = rows[0]["bc_id"]
        print("登记:", len(rows), "条")
        print("分析:", analyze(bc, "检索候选为空：多表类样本锚点块粒度过大，建议改用 parent_child 子块召回"))
        print("修复:", mark_fixed(bc, "f1e2d3c"))
        print("复测:", retest(bc, True, "原问题重跑命中，Hit@3 恢复"))
    print("看板:", json.dumps(summary(), ensure_ascii=False, indent=1))
