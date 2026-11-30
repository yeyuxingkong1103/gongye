"""工单7（03-4）—— 工业维修知识沉淀与数据飞轮。

把已关闭且专家审核通过的工单转换为标准故障案例：提取现象/代码/实际根因/
维修措施/备件/预防，做重复检测与字段校验，增量入库前建快照，回归测试
通过则保留、失败则回滚；失败进异常队列（不静默丢弃）。
"""

from __future__ import annotations

import hashlib
import json
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from farmind.config import get_settings          # noqa: E402
from farmind.models import Chunk, WorkOrder       # noqa: E402
from farmind.store import VectorStore             # noqa: E402
from farmind.text import AnchorChunker            # noqa: E402


class KnowledgeFlywheel:
    """维修知识沉淀与版本化增量更新。"""

    def __init__(self, store: Optional[VectorStore] = None) -> None:
        self.store = store or self._build_store()
        self.out = get_settings().output_dir / "工单07"
        self.out.mkdir(parents=True, exist_ok=True)
        self.seen: set = set()
        self.exceptions: List[dict] = []
        self.version = 0

    def _build_store(self) -> VectorStore:
        s = VectorStore()
        s.upsert(AnchorChunker().chunk_all())
        return s

    @staticmethod
    def extract_case(workorder: WorkOrder, feedback: dict) -> dict:
        """工单 + 回填 → 标准故障案例（五段式）。"""
        actual = feedback.get("actual_fault", {})
        repair = feedback.get("repair_record", {})
        return {
            "source_workorder": workorder.workorder_id,
            "fault_code": workorder.fault_code,
            "device_id": workorder.device_id,
            "phenomenon": workorder.fault_type,
            "confirmed_root_cause": actual.get("confirmed_root_cause", "待专家确认"),
            "actual_steps": repair.get("actual_steps", []),
            "actual_spares": repair.get("actual_spares", []),
            "actual_hours": repair.get("actual_hours", workorder.estimated_hours),
            "prevention": feedback.get("prevention", "按点检表纳入周期检查"),
        }

    @staticmethod
    def dedup_key(case: dict) -> str:
        raw = f"{case['fault_code']}|{case['confirmed_root_cause']}|{'/'.join(case['actual_steps'])}"
        return hashlib.md5(raw.encode("utf-8")).hexdigest()[:16]

    def validate(self, case: dict) -> List[str]:
        """字段完整性与证据校验，返回缺失项。"""
        missing = []
        for field in ("fault_code", "phenomenon", "confirmed_root_cause", "actual_steps"):
            if not case.get(field) or case.get(field) == "待专家确认":
                missing.append(field)
        return missing

    def snapshot(self) -> Path:
        """增量更新前建快照，支持回滚。"""
        path = self.out / f"kb_snapshot_v{self.version}.json"
        self.store.snapshot(path)
        return path

    def publish(self, workorder: WorkOrder, feedback: dict, reviewer: str = "专家",
                force_regression_fail: bool = False) -> dict:
        """发布新知识：去重→校验→快照→增量入库→回归→（失败回滚）。"""
        case = self.extract_case(workorder, feedback)
        key = self.dedup_key(case)
        if key in self.seen:
            self.exceptions.append({"reason": "DUPLICATE", "case": case})
            return {"status": "DUPLICATE", "case": case}
        missing = self.validate(case)
        if missing:
            self.exceptions.append({"reason": "MISSING_FIELDS", "missing": missing, "case": case})
            return {"status": "REJECTED", "missing": missing}

        snap = self.snapshot()
        self.version += 1
        commit = hashlib.md5(json.dumps(case, ensure_ascii=False).encode("utf-8")).hexdigest()[:7]
        text = (f"【{case['phenomenon']}】\n现象：{case['phenomenon']}\n"
                f"故障码：{case['fault_code']}\n根本原因：{case['confirmed_root_cause']}\n"
                f"处理方案：{'；'.join(case['actual_steps'])}\n预防措施：{case['prevention']}")
        chunk = Chunk(
            chunk_id=f"FW-{key}", doc_id="DOC-FLYWHEEL", source="knowledge_flywheel",
            section=f"新增案例-{case['fault_code']}", content=text,
            metadata={"source_type": "KNOWLEDGE", "reviewer": reviewer,
                      "version": f"kb-v{self.version}", "commit": commit},
        )
        self.store.upsert([chunk])
        self.seen.add(key)

        # 回归测试：新增知识后核心查询仍可命中
        regression = self._regression(case)
        if force_regression_fail or not regression["passed"]:
            self.store.restore(snap)
            self.exceptions.append({"reason": "REGRESSION_FAIL", "case": case})
            return {"status": "ROLLED_BACK", "version": snap.stem, "regression": regression}

        return {"status": "PUBLISHED", "version": f"kb-v{self.version}", "commit": commit,
                "snapshot": snap.name, "case": case, "regression": regression}

    def _regression(self, case: dict) -> dict:
        """回归：新增案例自身可被检索到即判通过（可扩展为 Golden Set）。"""
        hits = self.store.search(f"{case['fault_code']} {case['phenomenon']}", top_k=3)
        found = any(c.source == "knowledge_flywheel" for c, _ in hits)
        return {"passed": found, "checked": 1, "detail": "新增案例可检索" if found else "未召回"}


if __name__ == "__main__":
    from farmind.models import WorkOrderStatus
    wo = WorkOrder(workorder_id="WO-DEMO", device_id="EQ-PORT-CRANE-03",
                   site_id="East_China", fault_type="主起升变频器过流故障", fault_code="ERR04",
                   status=WorkOrderStatus.CLOSED.value)
    fb = {"actual_fault": {"confirmed_root_cause": "IGBT模块热击穿"},
          "repair_record": {"actual_steps": ["LOTO", "更换IGBT", "复测绝缘"], "actual_spares": ["SP-INV-IGBT-03"],
                            "actual_hours": 3.0}}
    fw = KnowledgeFlywheel()
    print("发布:", fw.publish(wo, fb))
    print("重复检测:", fw.publish(wo, fb)["status"])
    print("回归失败回滚:", fw.publish(wo, {**fb, "actual_fault": {"confirmed_root_cause": "输出电缆绝缘破损"}},
                                     force_regression_fail=True)["status"])
