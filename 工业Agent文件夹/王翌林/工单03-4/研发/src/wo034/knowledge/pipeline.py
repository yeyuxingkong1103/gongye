# -*- coding: utf-8 -*-
"""知识沉淀流水线：审核通过工单 -> 案例 -> 去重/校验 -> 快照 -> 增量更新 -> 回归 -> 回滚。

工程红线：
1. 未经专家审核通过的工单不得入库；
2. 更新前必须建快照，版本号关联 Commit SHA；
3. 回归不通过自动回滚，失败案例进入异常队列，不静默丢弃。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, List, Optional

from ..common.config import CONFIG
from ..common.errors import NotFound
from ..common.events import EventBus
from ..common.rbac import Actor, RBAC
from ..common.storage.layers import LayeredStore
from ..common.utils import (git_sha, jsonl_append, jsonl_read, json_write, now_iso)
from ..workorder.constants import STATUS_CLOSED
from ..workorder.service import WorkOrderService
from .distiller import CaseDistiller
from .golden import GoldenSet
from .graph_store import GraphStore
from .vector_store import NumpyVectorStore


class KnowledgePipeline:
    """工业维修知识沉淀与数据飞轮。"""

    def __init__(self, store: LayeredStore, workorder_service: WorkOrderService,
                 events: Optional[EventBus] = None, rbac: Optional[RBAC] = None,
                 base_dir: Optional[Path] = None) -> None:
        self.store = store
        self.wo = workorder_service
        self.events = events or EventBus(store)
        self.rbac = rbac or RBAC()
        self.distiller = CaseDistiller()
        base = Path(base_dir) if base_dir else CONFIG.KNOWLEDGE_DIR
        snapshots = (Path(base_dir) / "snapshots") if base_dir else CONFIG.SNAPSHOT_DIR
        self.vector = NumpyVectorStore(base / "vectors" / "cases.json")
        self.graph = GraphStore(base / "graph" / "graph.json")
        self.golden = GoldenSet(incremental=base / "golden_incremental.jsonl")
        self.snapshot_dir = snapshots
        self.snapshot_dir.mkdir(parents=True, exist_ok=True)
        self.registry_path = base / "versions.jsonl"
        self.queue_path = base / "exceptions.jsonl"
        self._seed_baseline()

    # ---------------- 基线 ----------------
    def _seed_baseline(self) -> None:
        if self.vector.cases:
            return
        seed_path = CONFIG.CONFIG_DIR / "mock" / "knowledge_seed.jsonl"
        for case in jsonl_read(seed_path):
            self.vector.add(case)
            self.graph.add_case(case)
        if not self.registry_path.exists():
            jsonl_append(self.registry_path, [{
                "version": "v0.1.0", "parent": None, "action": "baseline",
                "commit_sha": "baseline", "case_id": None,
                "created_at": now_iso(), "snapshot": None,
                "note": "03-2/03-3 既有案例基线（3 条）"}])

    def current_version(self) -> str:
        for row in reversed(jsonl_read(self.registry_path)):
            if row.get("action") in ("baseline", "ingest", "rollback"):
                return row["version"]
        return "v0.1.0"

    @staticmethod
    def bump_version(version: str) -> str:
        try:
            major, minor, patch = version.lstrip("v").split(".")
            return f"v{int(major)}.{int(minor)}.{int(patch) + 1}"
        except Exception:
            return "v0.1.1"

    # ---------------- 入库 ----------------
    def ingest(self, workorder_id: str, actor: Actor,
               commit_sha: str = "") -> Dict:
        wo = self.store.mysql.get(workorder_id)
        if not wo:
            raise NotFound(f"工单不存在: {workorder_id}")
        self.rbac.check(actor, "knowledge.publish", site=wo.get("site_id", ""))
        payload = wo.get("payload") or {}
        feedback = payload.get("feedback") or {}
        review_status = (feedback.get("expert_review") or {}).get("status")
        if wo["status"] != STATUS_CLOSED or review_status != "APPROVED":
            reason = (f"未满足入库条件：状态={wo['status']}，专家审核={review_status}；"
                      f"未经审核通过的数据不得进入知识库")
            self._queue(workorder_id, "NOT_APPROVED", reason, payload)
            return {"status": "REJECTED", "reason": reason, "workorder_id": workorder_id}

        version = self.bump_version(self.current_version())
        commit = commit_sha or git_sha(CONFIG.BASE_DIR)
        case = self.distiller.build(wo, feedback, version, commit)
        ok, errors = self.distiller.validate(case)
        if not ok:
            self._queue(workorder_id, "FIELD_VALIDATION_FAILED", "; ".join(errors[:6]),
                        {"case": case, "errors": errors})
            return {"status": "REJECTED", "reason": "字段完整性/证据校验失败",
                    "errors": errors, "workorder_id": workorder_id}

        duplicate = self._find_duplicate(case)
        if duplicate.get("duplicate"):
            self._queue(workorder_id, "DUPLICATE", duplicate["reason"],
                        {"case": case, "duplicate_of": duplicate.get("case_id")})
            return {"status": "REJECTED", "reason": duplicate["reason"],
                    "duplicate_of": duplicate.get("case_id"),
                    "workorder_id": workorder_id}

        snapshot = self._snapshot(version, case)
        self.vector.add(case)
        graph_result = self.graph.add_case(case)
        sample = self.golden.add_case(case)
        regression = self.golden.evaluate(self.vector)
        if not regression["passed"]:
            self._restore(snapshot)
            self._registry({
                "version": snapshot["version"], "parent": version, "action": "rollback",
                "commit_sha": commit, "case_id": case["case_id"],
                "workorder_id": workorder_id, "regression": regression["hit_at_3"],
                "snapshot": snapshot["path"], "created_at": now_iso(),
                "note": "回归测试未通过，已回滚至上一版本"})
            self._queue(workorder_id, "REGRESSION_FAILED",
                        f"回归 hit@3={regression['hit_at_3']} < {regression['threshold']}",
                        {"case": case, "regression": regression})
            self.events.emit("knowledge.rolled_back", workorder_id,
                             {"version": version, "regression": regression["hit_at_3"]})
            return {"status": "ROLLED_BACK", "version": version,
                    "regression": regression, "workorder_id": workorder_id}

        self._registry({
            "version": version, "parent": snapshot["parent"], "action": "ingest",
            "commit_sha": commit, "case_id": case["case_id"],
            "workorder_id": workorder_id, "snapshot": snapshot["path"],
            "regression": regression["hit_at_3"], "created_at": now_iso()})
        self._mark_workorder(workorder_id, case, version, commit, actor)
        self.store.mongo.insert("knowledge_cases", {**case, "snapshot": snapshot["path"]})
        self.events.emit("knowledge.version_created", workorder_id,
                         {"version": version, "case_id": case["case_id"],
                          "commit_sha": commit, "regression": regression["hit_at_3"]},
                         actor=actor.user_id)
        return {"status": "PUBLISHED", "version": version, "case": case,
                "sample": sample, "regression": regression,
                "graph": graph_result, "workorder_id": workorder_id}

    def _find_duplicate(self, case: Dict) -> Dict:
        for item in self.vector.cases.values():
            if (item.get("case") or {}).get("workorder_id") == case.get("workorder_id"):
                return {"duplicate": True, "case_id": (item.get("case") or {}).get("case_id"),
                        "reason": "该工单已沉淀，禁止重复入库"}
        nearest = self.vector.max_similarity(case)
        if nearest.get("score", 0) >= CONFIG.DEDUP_THRESHOLD:
            return {"duplicate": True, "case_id": nearest.get("case_id"),
                    "reason": f"与既有案例 {nearest['case_id']} 相似度 "
                              f"{nearest['score']} ≥ {CONFIG.DEDUP_THRESHOLD}"}
        return {"duplicate": False}

    # ---------------- 快照 / 回滚 ----------------
    def _snapshot(self, version: str, case: Dict) -> Dict:
        parent = self.current_version()
        path = self.snapshot_dir / f"{version}__{now_iso().replace(':', '').replace('+', '_')}.json"
        snapshot = {"version": parent, "parent": parent, "vector": self.vector.snapshot(),
                    "graph": self.graph.snapshot(), "golden": self.golden.snapshot(),
                    "case_id": case["case_id"], "created_at": now_iso(),
                    "path": str(path)}
        json_write(path, snapshot)
        return snapshot

    def _restore(self, snapshot: Dict) -> None:
        self.vector.restore(snapshot["vector"])
        self.graph.restore(snapshot["graph"])
        self.golden.restore(snapshot["golden"])

    def rollback(self, target_version: Optional[str] = None) -> Dict:
        entries = jsonl_read(self.registry_path)
        current = self.current_version()
        ingests = [e for e in reversed(entries) if e.get("action") == "ingest" and e.get("snapshot")]
        if target_version is None:
            if not ingests:
                raise NotFound("没有可回滚的增量版本")
            entry = ingests[0]
        else:
            entry = next((e for e in ingests if e.get("parent") == target_version), None)
            if entry is None:
                entry = next((e for e in ingests if e.get("version") == target_version), None)
        if not entry:
            raise NotFound(f"版本 {target_version} 无可用快照")
        target_version = target_version or entry["parent"] or "v0.1.0"
        snapshot = json.loads(Path(entry["snapshot"]).read_text(encoding="utf-8"))
        self._restore(snapshot)
        record = {"version": target_version, "parent": current, "action": "rollback",
                  "commit_sha": git_sha(CONFIG.BASE_DIR), "case_id": None,
                  "snapshot": entry["snapshot"], "created_at": now_iso(),
                  "note": f"手动回滚 {current} -> {target_version}"}
        self._registry(record)
        self.events.emit("knowledge.rolled_back", "",
                         {"from": current, "to": target_version})
        return {"status": "ROLLED_BACK", "from": current, "to": target_version,
                "snapshot": entry["snapshot"]}

    def _registry(self, record: Dict) -> None:
        jsonl_append(self.registry_path, [record])

    def _queue(self, workorder_id: str, reason_code: str, reason: str,
               payload: Dict) -> None:
        record = {"exception_id": f"EX-{len(jsonl_read(self.queue_path)) + 1:04d}",
                  "workorder_id": workorder_id, "reason_code": reason_code,
                  "reason": reason, "payload": payload, "status": "PENDING_REVIEW",
                  "created_at": now_iso()}
        jsonl_append(self.queue_path, [record])
        self.events.emit("knowledge.rejected", workorder_id, record)

    def _mark_workorder(self, workorder_id: str, case: Dict, version: str,
                        commit: str, actor: Actor) -> None:
        self.wo.update_payload(workorder_id, {
            "knowledge": {"status": "PUBLISHED", "version": version,
                          "case_id": case["case_id"], "commit_sha": commit,
                          "published_at": now_iso()}},
            actor, "knowledge_ingest", f"案例 {case['case_id']} 已发布 {version}")

    # ---------------- 查询 ----------------
    def versions(self) -> List[Dict]:
        return jsonl_read(self.registry_path)

    def exceptions(self, limit: int = 100) -> List[Dict]:
        return jsonl_read(self.queue_path, limit=limit)

    def search(self, query: str, top_k: int = 3) -> List[Dict]:
        return self.vector.search(query, top_k)

    def stats(self) -> Dict:
        return {"current_version": self.current_version(),
                "vector": self.vector.stats(), "graph": self.graph.stats(),
                "golden_samples": len(self.golden.samples()),
                "versions": len(jsonl_read(self.registry_path)),
                "exceptions": len(jsonl_read(self.queue_path)),
                "regression_threshold": CONFIG.KNOWLEDGE_REGRESSION_THRESHOLD}
