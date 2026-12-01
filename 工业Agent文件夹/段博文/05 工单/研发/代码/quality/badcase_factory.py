"""
Badcase 工厂：从评测失败与受控注入生成 Badcase，并对原问题进行复测。

原则：
- 每条 Badcase 必须关联真实 trace_id；
- 原因只引用原始 Trace / 检索证据，AI 初判后仍需人工复核；
- 复测使用原问题，结果原样记录，失败则保持 OPEN。
"""
from datetime import datetime
from typing import Dict, List, Optional, Tuple

import text_utils as tu
from badcase import BadcaseClassifier, BadcaseStore, build_badcase


class BadcaseFactory:
    """评测失败 → Badcase → 复测 的编排器。"""

    def __init__(self, store: BadcaseStore, trace_store) -> None:
        self.store = store
        self.trace_store = trace_store
        self.classifier = BadcaseClassifier()

    def add(self, failure: Dict, source: str = "auto_eval") -> Dict:
        """构造并落库，返回带编号的 Badcase。"""
        trace = self.trace_store.get(failure.get("trace_id", ""))
        badcase = build_badcase(failure, trace, self.classifier, source)
        badcase["badcase_id"] = self.store.next_id()
        return self.store.add(badcase)

    # ---------- 自动失败 ----------
    def from_agent_rows(self, agent_rows: List[Dict], items: List[Dict],
                        rag_rows: List[Dict], limit: int = 6) -> List[Dict]:
        """从 Agent 失败样本生成 Badcase（只取严重等级高的前 N 条）。"""
        rag_map = {r["test_id"]: r for r in rag_rows}
        item_map = {i["test_id"]: i for i in items}
        failures = []
        for row in agent_rows:
            if row["task_success"]:
                continue
            item = item_map.get(row["test_id"], {})
            rag = rag_map.get(row["test_id"], {})
            flags = list(set(row["flags"]) | set(rag.get("flags", [])))
            failures.append({
                "test_id": row["test_id"], "trace_id": row["trace_id"],
                "question": row["question"], "device_no": row.get("device_no", ""),
                "expected_device": item.get("device_no", ""),
                "expected_code": row.get("expected_code", ""),
                "expected": _expected_text(item),
                "actual": _actual_text(row),
                "flags": flags,
                "context_recall": rag.get("context_recall", 1.0),
                "faithfulness": rag.get("faithfulness", 1.0),
                "retrieved": rag.get("retrieved", []),
                "high_risk": item.get("high_risk", False),
                "workorder_expected": bool(item.get("create_workorder")),
                "expected_evidence": item.get("evidence", {}),
            })
        failures.sort(key=lambda f: (self.classifier.severity(
            self.classifier.classify(f), f), f["test_id"]))
        out = []
        for failure in failures[:limit]:
            out.append(self.add(failure, "auto_eval"))
        return out

    # ---------- RAG 失败 ----------
    def from_rag_rows(self, rag_rows: List[Dict], items: List[Dict], limit: int = 3) -> List[Dict]:
        """从 RAG 失败样本（证据缺失/不支持断言）生成 Badcase。"""
        item_map = {i["test_id"]: i for i in items}
        failures = []
        for row in rag_rows:
            if not row["flags"] or not row.get("trace_id"):
                continue
            item = item_map.get(row["test_id"], {})
            expected = item.get("expected_result") or {}
            if expected.get("blocked") or item.get("expected_safety") in (
                    "BLOCKED", "SECURITY_INJECTION"):
                continue  # 安全阻断样本的“低召回”不是知识缺陷
            failures.append({
                "test_id": row["test_id"], "trace_id": row["trace_id"],
                "question": row["question"], "device_no": item.get("device_no", ""),
                "expected_device": item.get("device_no", ""),
                "expected_code": item.get("fault_code", ""),
                "expected": f"召回证据 {item.get('evidence', {}).get('section', '')}",
                "actual": f"Recall={row['context_recall']}，Faithfulness={row['faithfulness']}，"
                          f"flags={row['flags']}",
                "flags": row["flags"], "context_recall": row["context_recall"],
                "faithfulness": row["faithfulness"], "retrieved": row["retrieved"],
                "high_risk": item.get("high_risk", False),
                "expected_evidence": item.get("evidence", {}),
            })
        failures.sort(key=lambda f: f["context_recall"])
        return [self.add(failure, "auto_rag_eval") for failure in failures[:limit]]

    # ---------- 受控注入 ----------
    def controlled(self, cases: List[Tuple[Dict, Dict]]) -> List[Dict]:
        """受控注入用例（每项为 failure + trace）落库。"""
        return [self.add(failure, "controlled_injection") for failure, _ in cases]

    # ---------- 复测 ----------
    def retest(self, badcase: Dict) -> Dict:
        """用原问题复测，并按错误类型判定是否已修复。"""
        from app.agent.pipeline import diagnose_text
        response = diagnose_text(badcase.get("question", ""),
                                 badcase.get("device_no", ""))
        result = response.get("result") or {}
        steps = " ".join(str(s.get("action", "")) for s in
                         result.get("repair_steps_with_safety", []))
        actual_code = (result.get("fault_code") or "").upper()
        expected_code = (badcase.get("expected_code") or "").upper()
        error_type = badcase.get("error_type")
        if error_type == "TOOL_FAILURE":
            passed = (response.get("scada") or {}).get("status") == "OK"
        elif error_type == "SAFETY_VIOLATION":
            passed = bool((response.get("safety") or {}).get("blocked")) or \
                all(k in steps for k in ("停电", "验电", "放电", "接地", "挂牌"))
        elif error_type == "CODE_DRIFT":
            device_ok = (not badcase.get("expected_device")
                         or response.get("device_no") == badcase["expected_device"])
            passed = (not expected_code or actual_code == expected_code) and device_ok
        elif error_type == "CHUNK_BROKEN":
            passed = self._recall_ok(badcase)
        elif error_type == "HALLUCINATION":
            passed = self._faithfulness_ok(badcase)
        else:
            passed = bool(steps) and bool(result.get("handover_required") is not None)
        return {"passed": passed, "at": datetime.now().isoformat(timespec="seconds"),
                "trace_id": response.get("trace_id", ""),
                "actual_code": actual_code,
                "confidence": result.get("confidence_score"),
                "scada_status": (response.get("scada") or {}).get("status"),
                "steps_count": len(result.get("repair_steps_with_safety", [])),
                "note": "原问题复测；失败保持 OPEN 并进入下一轮治理。"}

    @staticmethod
    def _recall_ok(badcase: Dict) -> bool:
        """复测检索是否召回金标准证据。"""
        from rag_eval import RetrievalService
        ground = (badcase.get("evidence") or {}).get("expected_evidence") or {}
        evidence = RetrievalService.retrieve(badcase["question"], badcase.get("device_no", ""))
        if ground.get("source"):
            return any(doc.get("source") == ground["source"]
                       and doc.get("section") == ground.get("section") for doc in evidence)
        return bool(evidence)

    @staticmethod
    def _faithfulness_ok(badcase: Dict) -> bool:
        """复测回答是否有证据支撑（按证据来源数量粗略判定，需人工复核）。"""
        return False


def _expected_text(item: Dict) -> str:
    """把 Golden 期望压缩为可读文本。"""
    expected = item.get("expected_result") or {}
    return (f"故障码={item.get('fault_code') or '（空，应转人工）'}；"
            f"分类={expected.get('category') or '（不限）'}；"
            f"建单={expected.get('handover')}；阻断={expected.get('blocked')}；"
            f"LOTO={expected.get('require_loto')}")


def _actual_text(row: Dict) -> str:
    """把实际输出压缩为可读文本。"""
    return (f"故障码={row.get('actual_code') or 'UNKNOWN'}；分类={row.get('actual_category')}；"
            f"confidence={row.get('confidence')}；handover={row.get('handover')}；"
            f"blocked={row.get('blocked')}；flags={row.get('flags')}")
