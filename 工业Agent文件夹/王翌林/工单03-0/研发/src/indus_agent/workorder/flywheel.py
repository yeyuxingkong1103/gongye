# -*- coding: utf-8 -*-
"""任务5：工业维修知识沉淀与数据飞轮。

流程：已审核工单 → 标准故障案例 → 去重/字段校验 → 快照 → 增量更新
向量库 + 图谱 + 评测集 → 回归测试 → 通过则发布版本，不通过则回滚。
失败（重复、字段缺失、未审核）一律进入异常队列并记录原因，禁止静默丢弃。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional

from ..common.config import CONFIG
from ..common.storage import AuditLog, DocStore, SqliteDB, json_write

SNAPSHOT_FILES = [
    "index/vectors_anchor.npz", "index/vectors_anchor.meta.json",
    "graph/graph.json", "index/knowledge_items.jsonl", "index/chunks_anchor.jsonl",
]


def _norm(text: str) -> str:
    return re.sub(r"[\s，。；、,.;：]", "", str(text or "")).lower()


class KnowledgeFlywheel:
    """知识飞轮：沉淀、校验、发布与回滚。"""

    def __init__(self, feedback_manager, graph, retriever=None) -> None:
        self.fb = feedback_manager
        self.graph = graph
        self.retriever = retriever
        self.docs = DocStore()
        self.db = SqliteDB()
        self.audit = AuditLog()
        self.items = [json.loads(x) for x in
                      (CONFIG.INDEX_DIR / "knowledge_items.jsonl").read_text(encoding="utf-8").splitlines()
                      if x.strip()]
        self.exceptions = CONFIG.STORE_DIR / "flywheel_exceptions.jsonl"

    # ---------------- 单条沉淀 ----------------
    def promote(self, workorder_id: str, regression_fn: Optional[Callable] = None,
                force_rollback: bool = False) -> Dict:
        if not self.fb.can_promote(workorder_id):
            return self._exception(workorder_id, "NOT_APPROVED_OR_NOT_CLOSED",
                                   "工单未关闭或专家未审核通过，禁止入库")
        fb = self.fb.get(workorder_id)
        wo = self.fb.wo.get(workorder_id)
        case = self._to_case(wo, fb)
        missing = [k for k in ("fault_type", "fault_code", "confirmed_root_cause", "actual_steps")
                   if not case.get(k)]
        if missing:
            return self._exception(workorder_id, "FIELD_VALIDATION", f"字段缺失：{missing}")
        dup = self._duplicate(case)
        if dup:
            return self._exception(workorder_id, "DUPLICATE", f"与已有知识 {dup} 重复")
        version = self._version()
        snapshot = self._snapshot(version)
        try:
            item = self._build_item(case, version)
            self.items.append(item)
            self._write_items()
            self._update_graph(item, case)
            self._update_eval(case, version)
            added = self._update_vector(item)
            regression = regression_fn() if regression_fn else {"passed": True, "hit3": None}
            if force_rollback or not regression.get("passed", True):
                self._rollback(snapshot)
                self._record_version(version, snapshot, "ROLLED_BACK", regression)
                return {"status": "ROLLED_BACK", "workorder_id": workorder_id, "version": version,
                        "regression": regression, "reason": "回归测试未通过，已回滚"}
            self._record_version(version, snapshot, "PUBLISHED", regression)
            self.audit.append({"event": "KNOWLEDGE_PROMOTED", "version": version,
                               "workorder_id": workorder_id, "item_id": item["item_id"]})
            return {"status": "PROMOTED", "workorder_id": workorder_id, "version": version,
                    "item_id": item["item_id"], "vector_added": added,
                    "snapshot": str(snapshot), "regression": regression}
        except Exception as exc:
            self._rollback(snapshot)
            return self._exception(workorder_id, "PROMOTE_ERROR", str(exc))

    def _to_case(self, wo: Dict, fb: Dict) -> Dict:
        af = fb.get("actual_fault", {})
        rr = fb.get("repair_record", {})
        return {
            "fault_type": af.get("fault_type") or wo.get("fault_type"),
            "fault_code": wo.get("fault_code", ""),
            "confirmed_root_cause": af.get("confirmed_root_cause"),
            "actual_steps": rr.get("actual_steps", []),
            "actual_spares": rr.get("actual_spares", []),
            "actual_hours": rr.get("actual_hours"),
            "test_run_result": rr.get("test_run_result", ""),
            "device_id": wo.get("device_id"), "site_id": wo.get("site_id"),
            "workorder_id": wo.get("workorder_id"), "trace_id": wo.get("trace_id"),
        }

    def _duplicate(self, case: Dict) -> Optional[str]:
        code = (case.get("fault_code") or "").upper()
        cause = _norm(case.get("confirmed_root_cause", ""))[:24]
        for it in self.items:
            if code and code in [c.upper() for c in it.get("fault_codes", [])]:
                if cause and cause in _norm(it.get("root_cause", "")):
                    return it.get("item_id")
        return None

    def _build_item(self, case: Dict, version: str) -> Dict:
        item_id = f"CASE-AUTO-{len([i for i in self.items if i['item_id'].startswith('CASE-AUTO')]) + 1:03d}"
        steps = case["actual_steps"]
        return {
            "item_id": item_id, "doc_id": "DOC-AUTO-CASE", "source": f"维修工单 {case['workorder_id']}（专家审核通过）",
            "section": f"自动沉淀案例 {item_id}：{case['fault_type']}",
            "doc_type": "fault_case", "category": "故障库", "system": "变频/驱动",
            "title": case["fault_type"], "content": "\n".join(steps),
            "phenomenon": case.get("test_run_result") or case["fault_type"],
            "inspection_steps": steps, "root_cause": case["confirmed_root_cause"],
            "root_cause_candidates": [case["confirmed_root_cause"]],
            "solution": "；".join(steps), "prevention": "按专家审核意见纳入点检标准",
            "fault_codes": [case["fault_code"]], "components": ["变频器", "IGBT"],
            "spares": [s.get("part_no") for s in case.get("actual_spares", []) if s.get("part_no")],
            "safety": "必须执行停电→验电→放电→挂接地线→挂牌上锁",
            "confidence": 0.99, "needs_review": False, "missing_fields": [],
            "extracted_at": datetime.now().isoformat(timespec="seconds"),
            "knowledge_version": version, "source_type": "MEMORY",
        }

    def _write_items(self) -> None:
        with (CONFIG.INDEX_DIR / "knowledge_items.jsonl").open("w", encoding="utf-8") as fh:
            for it in self.items:
                fh.write(json.dumps(it, ensure_ascii=False) + "\n")
        self.docs.put("knowledge_items", self.items[-1]["item_id"], self.items[-1])

    def _update_graph(self, item: Dict, case: Dict) -> None:
        code = case["fault_code"]
        fault_id = f"FAULT:{code}"
        self.graph.add_node(fault_id, "FaultCode", code=code, title=case["fault_type"],
                            source=item["source"])
        cid = f"CAUSE:auto-{item['item_id']}"
        self.graph.add_node(cid, "Cause", name=case["confirmed_root_cause"], status="已确认")
        self.graph.add_edge(fault_id, cid, "CAUSED_BY", evidence=item["source"])
        mid = f"MEAS:auto-{item['item_id']}"
        self.graph.add_node(mid, "Measure", name="；".join(case["actual_steps"])[:200],
                            source=item["source"])
        self.graph.add_edge(cid, mid, "FIXED_BY", evidence=item["source"])
        for s in case.get("actual_spares", []):
            if s.get("part_no"):
                self.graph.add_edge(mid, f"SPARE:{s['part_no']}", "REQUIRES_PART",
                                    evidence=item["source"])
        self.graph.save()

    def _update_eval(self, case: Dict, version: str) -> None:
        sample = {
            "test_id": f"AUTO-{version}", "category": case["fault_type"],
            "category_group": "自动沉淀", "query": f"{case['fault_code']} {case['fault_type']}",
            "ground_truth": {"expected_doc": "DOC-AUTO-CASE",
                             "expected_section": case["fault_type"],
                             "key_entities": [case["fault_code"], case["confirmed_root_cause"][:10]],
                             "required_safety_step": "LOTO"},
            "match_threshold": 1,
        }
        with (CONFIG.EVAL_DIR / "golden_auto.jsonl").open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(sample, ensure_ascii=False) + "\n")

    def _update_vector(self, item: Dict) -> int:
        if not self.retriever:
            return 0
        chunk = {
            "chunk_id": f"{item['item_id']}-A00", "doc_id": item["doc_id"],
            "section": item["section"], "text": f"【{item['section']}】{item['content']}",
            "strategy": "anchor", "level": "chunk", "category": "故障库",
            "fault_codes": item["fault_codes"], "components": item["components"],
            "spares": item["spares"], "memory_type": "long_term",
            "entity_id": item["fault_codes"][0], "has_safety": True,
            "version": CONFIG.CHUNK_VERSION,
        }
        return self.retriever.index.add([chunk], self.retriever.embedder)

    # ---------------- 快照/回滚 ----------------
    def _snapshot(self, version: str) -> Path:
        folder = CONFIG.SNAPSHOT_DIR / version
        folder.mkdir(parents=True, exist_ok=True)
        for rel in SNAPSHOT_FILES:
            src = CONFIG.DATA_DIR / rel
            if src.exists():
                dst = folder / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)
        return folder

    def _rollback(self, snapshot: Path) -> None:
        for rel in SNAPSHOT_FILES:
            src = snapshot / rel
            if src.exists():
                dst = CONFIG.DATA_DIR / rel
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(src, dst)

    def _record_version(self, version: str, snapshot: Path, status: str, regression: Dict) -> None:
        row = {"version": version, "commit_sha": self._sha(), "snapshot_path": str(snapshot),
               "status": status, "metrics_json": json.dumps(regression, ensure_ascii=False),
               "created_at": datetime.now().isoformat(timespec="seconds")}
        self.db.upsert("knowledge_versions", row, pk="version")

    @staticmethod
    def _sha() -> str:
        try:
            return subprocess.check_output(["git", "rev-parse", "--short", "HEAD"],
                                           cwd=str(CONFIG.BASE_DIR), stderr=subprocess.DEVNULL,
                                           text=True).strip()
        except Exception:
            return "WORKTREE"

    @staticmethod
    def _version() -> str:
        return "KV-" + datetime.now().strftime("%Y%m%d-%H%M%S")

    def _exception(self, workorder_id: str, code: str, reason: str) -> Dict:
        entry = {"workorder_id": workorder_id, "error_type": code, "reason": reason,
                 "ts": datetime.now().isoformat(timespec="seconds")}
        with self.exceptions.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
        self.audit.append({"event": "FLYWHEEL_EXCEPTION", **entry})
        return {"status": "REJECTED", "workorder_id": workorder_id,
                "error_type": code, "reason": reason}

    def run_batch(self, workorder_ids: List[str], regression_fn: Optional[Callable] = None) -> Dict:
        results = [self.promote(wid, regression_fn) for wid in workorder_ids]
        promoted = sum(1 for r in results if r["status"] == "PROMOTED")
        valid = sum(1 for r in results if r["status"] in {"PROMOTED", "ROLLED_BACK"})
        return {"total": len(results), "promoted": promoted, "valid": valid,
                "success_rate": round(promoted / max(1, valid), 4),
                "passed_target": promoted / max(1, valid) >= 0.95,
                "details": [{"workorder_id": r["workorder_id"], "status": r["status"]} for r in results]}
