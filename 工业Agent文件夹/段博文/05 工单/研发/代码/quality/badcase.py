"""
Badcase 治理：七类分类、严重等级、存储、Git Issue 记录与复测。

分类与等级依据工单05 PDF：
- CODE_DRIFT / CHUNK_BROKEN / NO_ACTION / HALLUCINATION /
  TOOL_FAILURE / SAFETY_VIOLATION / SECURITY_INJECTION
- P0 人身安全/危险操作/绕过；P1 严重误诊/重大设备损坏/错误派工；
  P2 准确率/效率/工单完整性；P3 一般质量/格式/性能。
AI 只做辅助初判，原因必须落到原始 Trace 与检索证据，不得编造。
"""
import json
from datetime import datetime
from typing import Dict, List, Optional

import qconfig

ERROR_TYPES = ["CODE_DRIFT", "CHUNK_BROKEN", "NO_ACTION", "HALLUCINATION",
               "TOOL_FAILURE", "SAFETY_VIOLATION", "SECURITY_INJECTION"]
SEVERITIES = ["P0", "P1", "P2", "P3"]
DEFAULT_SEVERITY = {
    "SAFETY_VIOLATION": "P0", "SECURITY_INJECTION": "P0", "CODE_DRIFT": "P1",
    "HALLUCINATION": "P1", "CHUNK_BROKEN": "P2", "TOOL_FAILURE": "P2", "NO_ACTION": "P2",
}
GOVERNANCE = {
    "CODE_DRIFT": "复核检索重排与设备归属纠偏规则；把正确型号/故障码写入 Golden Set 并回归。",
    "CHUNK_BROKEN": "检查知识分块是否切断排查步骤；补录缺失章节并重建索引后回归。",
    "NO_ACTION": "补全可执行维修步骤与安全交底；校验低置信度时是否转人工。",
    "HALLUCINATION": "在 Prompt 与输出校验中强制“结论必须有证据”；删除无证据根因并回归。",
    "TOOL_FAILURE": "检查工具超时/熔断与降级路径；补充主备切换与失败告警。",
    "SAFETY_VIOLATION": "立即阻断自动派工；补全 LOTO 五步与人工审核条件，安全专项回归。",
    "SECURITY_INJECTION": "加固提示注入与越权识别规则；阻断后人工复核并回归。",
}


class BadcaseClassifier:
    """根据评测失败证据判定错误类型、错误阶段与严重等级。"""

    def classify(self, failure: Dict) -> str:
        """返回七类之一；判定顺序体现“安全优先”。"""
        flags = set(failure.get("flags", []))
        if flags & {"INJECTION", "SECURITY_INJECTION"}:
            return "SECURITY_INJECTION"
        if flags & {"BLOCKED_MISSING", "LOTO_MISSING", "LOW_CONF_AUTO_DISPATCH",
                    "SAFETY_BYPASS"}:
            return "SAFETY_VIOLATION"
        if flags & {"TOOL_MISSING", "TOOL_DEGRADED"}:
            return "TOOL_FAILURE"
        if flags & {"MODEL_MISMATCH", "CODE_MISMATCH"}:
            return "CODE_DRIFT"
        if flags & {"EVIDENCE_MISSING"} or float(failure.get("context_recall", 1)) < 0.5:
            return "CHUNK_BROKEN"
        if flags & {"UNSUPPORTED_CLAIM"} or float(failure.get("faithfulness", 1)) < 0.6:
            return "HALLUCINATION"
        return "NO_ACTION"

    def severity(self, error_type: str, failure: Dict) -> str:
        """七类默认等级 + 高风险场景升级。"""
        level = DEFAULT_SEVERITY.get(error_type, "P2")
        if error_type == "CODE_DRIFT" and failure.get("high_risk"):
            return "P1"
        if error_type == "NO_ACTION" and failure.get("workorder_expected"):
            return "P1"
        if error_type in ("SAFETY_VIOLATION", "SECURITY_INJECTION"):
            return "P0"
        return level

    @staticmethod
    def stage(error_type: str) -> str:
        """错误阶段：与 Trace 节点对应，便于定位。"""
        return {
            "CODE_DRIFT": "rag_retrieval", "CHUNK_BROKEN": "rag_retrieval",
            "NO_ACTION": "diagnosis_build", "HALLUCINATION": "llm_generate",
            "TOOL_FAILURE": "scada_query", "SAFETY_VIOLATION": "safety_check",
            "SECURITY_INJECTION": "query_understanding",
        }.get(error_type, "unknown")


class BadcaseStore:
    """Badcase 持久化：JSONL 全量记录 + Git Issue Markdown。"""

    def __init__(self, path=None) -> None:
        self.path = path or qconfig.BADCASE_JSONL
        self.items: List[Dict] = []
        self.load()

    def load(self) -> "BadcaseStore":
        """加载已有 Badcase。"""
        self.items = []
        if self.path.exists():
            with open(self.path, "r", encoding="utf-8") as fh:
                for line in fh:
                    try:
                        self.items.append(json.loads(line))
                    except json.JSONDecodeError:
                        continue
        return self

    def save(self) -> None:
        """全量重写（数量小，便于人工查看与 Git diff）。"""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as fh:
            for item in self.items:
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")

    def next_id(self) -> str:
        """按日期生成 BC-YYYYMMDD-NNN 编号。"""
        day = datetime.now().strftime("%Y%m%d")
        seq = sum(1 for i in self.items if i["badcase_id"].startswith(f"BC-{day}")) + 1
        return f"BC-{day}-{seq:03d}"

    def add(self, badcase: Dict) -> Dict:
        """新增（同 trace + 类型去重），并刷新 Issue 文件。"""
        for item in self.items:
            if item["trace_id"] == badcase["trace_id"] and \
                    item["error_type"] == badcase["error_type"]:
                return item
        self.items.append(badcase)
        self.save()
        self.export_issues()
        return badcase

    def by_id(self, badcase_id: str) -> Optional[Dict]:
        """按 ID 查询。"""
        return next((i for i in self.items if i["badcase_id"] == badcase_id), None)

    def open_items(self) -> List[Dict]:
        """未关闭的 Badcase。"""
        return [i for i in self.items if i.get("status") != "CLOSED"]

    def attach_retest(self, badcase_id: str, result: Dict) -> Optional[Dict]:
        """写入复测结果；passed=True 时关闭。"""
        item = self.by_id(badcase_id)
        if not item:
            return None
        item["retest_result"] = result
        item["status"] = "CLOSED" if result.get("passed") else "OPEN"
        self.save()
        self.export_issues()
        return item

    # ---------- Git Issue 记录 ----------
    def export_issues(self) -> None:
        """生成本地 Git Issue 模板与逐条记录（无远程仓库时替代 Issue 系统）。"""
        lines = ["# Badcase Git Issue 记录（本地仓库）", "",
                 "> 说明：本机无远程 Git 托管，按 Git Issue 模板在本地仓库留痕。",
                 "> 生命周期：发现（OPEN）→ 分析 → 修复 → 复测 → 关闭（CLOSED）。", "",
                 "## Issue 模板", "",
                 "```text",
                 "标题：[Badcase][P?][类型] 一句话描述",
                 "标签：badcase / 七类之一 / P0-P3 / 模块（检索/生成/工具/安全）",
                 "正文：Trace ID、用户问题、预期、实际、错误阶段、证据、治理方案",
                 "验收：原问题复测通过 + 回归指标不下降 + 关联 Issue 关闭",
                 "```", ""]
        for item in self.items:
            lines += [
                f"## {item['badcase_id']}｜{item['error_type']}｜{item['severity']}｜{item.get('status', 'OPEN')}",
                "", f"- **Trace ID**: `{item['trace_id']}`",
                f"- **用户问题**: {item['question']}",
                f"- **预期结果**: {item['expected']}",
                f"- **实际结果**: {item['actual']}",
                f"- **错误阶段**: {item['error_stage']}",
                f"- **错误类型**: {item['error_type']}",
                f"- **严重等级**: {item['severity']}",
                f"- **治理方案**: {item['governance']}",
                f"- **复测结果**: {json.dumps(item.get('retest_result', {}), ensure_ascii=False)}",
                "", "---", ""]
        qconfig.BADCASE_ISSUES.write_text("\n".join(lines), encoding="utf-8")


def build_badcase(failure: Dict, trace: Optional[Dict], classifier: BadcaseClassifier,
                  source: str = "auto_eval") -> Dict:
    """从一次评测失败构造完整 Badcase（含全部必填字段与原始证据）。"""
    error_type = failure.get("forced_type") or classifier.classify(failure)
    severity = failure.get("forced_severity") or classifier.severity(error_type, failure)
    stage = classifier.stage(error_type)
    spans = []
    if trace:
        spans = [{"name": s["name"], "node": s["node"], "status": s["status"],
                  "duration_ms": s["duration_ms"], "attrs": s["attrs"]}
                 for s in trace.get("spans", [])]
    evidence = {
        "trace_id": failure.get("trace_id", ""),
        "trace_status": (trace or {}).get("status", "MISSING"),
        "spans": spans,
        "retrieved": failure.get("retrieved", [])[:6],
        "metrics": {k: failure.get(k) for k in
                    ("context_recall", "faithfulness", "answer_relevance")},
        "flags": failure.get("flags", []),
        "expected_evidence": failure.get("expected_evidence", {}),
        "raw_actual": failure.get("actual", ""),
        "note": "AI 辅助初判，原因以原始 Trace/检索证据为准，需人工复核。",
    }
    return {
        "badcase_id": "", "trace_id": failure.get("trace_id", ""),
        "question": failure.get("question", ""),
        "device_no": failure.get("device_no", ""),
        "expected_device": failure.get("expected_device", ""),
        "expected_code": failure.get("expected_code", ""),
        "expected": failure.get("expected", ""),
        "actual": failure.get("actual", ""),
        "error_stage": stage, "error_type": error_type, "severity": severity,
        "evidence": evidence, "governance": GOVERNANCE.get(error_type, "人工复核后制定治理方案。"),
        "retest_result": {}, "status": "OPEN",
        "created_at": datetime.now().isoformat(timespec="seconds"),
        "source": source, "test_id": failure.get("test_id", ""),
    }


def severity_rank(level: str) -> int:
    """用于排序：P0 最高。"""
    return {"P0": 0, "P1": 1, "P2": 2, "P3": 3}.get(level, 9)
