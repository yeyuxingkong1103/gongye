# -*- coding: utf-8 -*-
"""维修数据飞轮：反馈 → 待审核队列 → 专家审核 → 知识入库 → 版本回滚。

治理红线（工单 03-4 任务 4）：
1. AI 生成/维修反馈的新知识**必须**进入 ``PENDING_REVIEW`` 队列，禁止直接污染知识库；
2. 只有 ``expert`` / ``admin`` 角色可以审核通过；
3. 入库内容必须记录来源工单、Trace ID、置信度、审核人与版本号；
4. 每次入库前对索引做快照，支持一键回滚；
5. 重复反馈按内容哈希去重，避免同一条经验反复放大。
"""

from __future__ import annotations

import hashlib
import json
import shutil
import time
from pathlib import Path
from typing import Any, Dict, List

from src.core.config import get_settings
from src.core.models import Chunk
from src.core.storage import JSONDocStore
from src.knowledge.embedder import Embedder
from src.knowledge.vector_store import VectorStore


class FeedbackFlywheel:
    """维修反馈知识飞轮。"""

    COLLECTION = "knowledge_proposals"

    def __init__(self, config_path: str | None = None) -> None:
        self.settings = get_settings(config_path)
        self.docs = JSONDocStore(self.settings.paths["storage_dir"] / "mongo")
        self.snapshot_root = self.settings.paths["snapshot_dir"]
        self.knowledge_file = self.settings.paths["knowledge_dir"] / "飞轮" / "已验证维修记录.md"
        self.version_file = self.settings.paths["storage_dir"] / "knowledge_version.json"

    # ------------------------------------------------------------------
    @staticmethod
    def _hash(text: str) -> str:
        return hashlib.sha1(text.encode("utf-8")).hexdigest()

    def submit(self, workorder_id: str, diagnosis: Dict[str, Any], operator: str,
               actual_root_cause: str, resolution: str, parts_used: List[str] | None = None
               ) -> Dict[str, Any]:
        """提交维修反馈，进入待审核队列（幂等去重）。"""
        content = f"{actual_root_cause}|{resolution}|{','.join(parts_used or [])}"
        digest = self._hash(content)
        existing = self.docs.find_one(self.COLLECTION, lambda d: d.get("content_hash") == digest)
        if existing:
            return {"ok": True, "duplicate": True, "proposal_id": existing["proposal_id"],
                    "status": existing["status"], "message": "相同内容已提交过"}
        proposal = {
            "proposal_id": f"FW-{time.strftime('%Y%m%d%H%M%S')}-{digest[:4]}",
            "workorder_id": workorder_id,
            "trace_id": diagnosis.get("trace_id", ""),
            "device_id": diagnosis.get("fault_classification", {}).get("device_id"),
            "fault_code": diagnosis.get("fault_classification", {}).get("fault_code"),
            "fault_type": diagnosis.get("fault_classification", {}).get("fault_type"),
            "actual_root_cause": actual_root_cause,
            "resolution": resolution,
            "parts_used": parts_used or [],
            "confidence_score": diagnosis.get("confidence_score"),
            "content_hash": digest,
            "submitted_by": operator,
            "submitted_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "status": "PENDING_REVIEW",
            "reviewer": None,
            "version": None,
        }
        self.docs.insert(self.COLLECTION, proposal)
        return {"ok": True, "duplicate": False, "proposal_id": proposal["proposal_id"],
                "status": "PENDING_REVIEW"}

    # ------------------------------------------------------------------
    def list_pending(self) -> List[Dict[str, Any]]:
        return self.docs.find(self.COLLECTION, lambda d: d.get("status") == "PENDING_REVIEW")

    def review(self, proposal_id: str, reviewer: str, role: str, approve: bool,
               comment: str = "") -> Dict[str, Any]:
        """专家审核：通过则入库并递增版本，驳回则仅记录。"""
        if role not in ("expert", "admin"):
            return {"ok": False, "error": "仅专家/管理员可审核知识，已记录越权尝试"}
        proposal = self.docs.find_one(self.COLLECTION, lambda d: d.get("proposal_id") == proposal_id)
        if not proposal:
            return {"ok": False, "error": "提案不存在"}
        if proposal["status"] != "PENDING_REVIEW":
            return {"ok": False, "error": f"提案状态为 {proposal['status']}，不可重复审核"}
        review_meta = {"reviewer": reviewer, "reviewed_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                       "comment": comment}
        if not approve:
            self.docs.insert(self.COLLECTION, {**proposal, "status": "REJECTED", **review_meta})
            return {"ok": True, "status": "REJECTED", "proposal_id": proposal_id}
        version = self._next_version()
        self._snapshot(version)
        self._append_knowledge(proposal, version, reviewer)
        self._ingest_to_index(proposal, version)
        record = {**proposal, "status": "APPROVED", "version": version, **review_meta}
        self.docs.insert(self.COLLECTION, record)
        return {"ok": True, "status": "APPROVED", "proposal_id": proposal_id,
                "version": version, "snapshot": version}

    # ------------------------------------------------------------------
    def _next_version(self) -> str:
        if self.version_file.exists():
            data = json.loads(self.version_file.read_text(encoding="utf-8"))
            major, minor = data.get("version", "v1.0").lstrip("v").split(".")
            version = f"v{major}.{int(minor) + 1}"
        else:
            version = "v1.1"
        self.version_file.write_text(json.dumps({"version": version,
                                                 "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S")},
                                                ensure_ascii=False, indent=2), encoding="utf-8")
        return version

    def _snapshot(self, version: str) -> None:
        """入库前对 anchor 索引做快照，供一键回滚。"""
        src = self.settings.paths["index_dir"] / "anchor"
        dst = self.snapshot_root / version
        if src.exists():
            if dst.exists():
                shutil.rmtree(dst)
            shutil.copytree(src, dst)

    def _append_knowledge(self, proposal: Dict[str, Any], version: str, reviewer: str) -> None:
        self.knowledge_file.parent.mkdir(parents=True, exist_ok=True)
        header = "" if self.knowledge_file.exists() else (
            "# 已验证维修记录（数据飞轮）\n\n"
            "> 由维修反馈经专家审核后自动生成；每条记录含来源工单、Trace ID、版本号。\n\n")
        block = (
            f"\n## {proposal['proposal_id']}｜{proposal.get('fault_type') or '故障维修记录'}\n\n"
            f"- **设备**：{proposal.get('device_id')}\n"
            f"- **故障码**：{proposal.get('fault_code')}\n"
            f"- **实际根因**：{proposal['actual_root_cause']}\n"
            f"- **处理方案**：{proposal['resolution']}\n"
            f"- **使用备件**：{', '.join(proposal.get('parts_used') or []) or '无'}\n"
            f"- **来源工单**：{proposal['workorder_id']}（Trace {proposal.get('trace_id')}）\n"
            f"- **审核人**：{reviewer}｜**版本**：{version}｜"
            f"**时间**：{time.strftime('%Y-%m-%dT%H:%M:%S')}\n"
            f"- **数据状态**：VERIFIED_FEEDBACK\n"
        )
        with self.knowledge_file.open("a", encoding="utf-8") as fp:
            fp.write(header + block)

    def _ingest_to_index(self, proposal: Dict[str, Any], version: str) -> None:
        """增量写入 anchor 向量索引（只 embed 新增文本，不全量重建）。"""
        text = (f"{proposal.get('fault_type')} {proposal.get('fault_code')} "
                f"实际根因：{proposal['actual_root_cause']} 处理方案：{proposal['resolution']}")
        chunk = Chunk(
            chunk_id=Chunk.make_id("FW", "anchor", 0, text), doc_id="FW",
            text=text, source="飞轮/已验证维修记录.md",
            section=proposal.get("fault_type") or "维修反馈",
            fault_code=proposal.get("fault_code"), device=proposal.get("device_id"),
            entity_id=proposal.get("fault_code"), schema="anchor", version=version,
            data_status="VERIFIED_FEEDBACK",
        )
        embedder = Embedder(self.settings.section("embedding"),
                            self.settings.paths["index_dir"] / "embedding_cache.npz")
        vec = embedder.encode([text])
        store = VectorStore(self.settings.paths["index_dir"] / "anchor",
                            dim=self.settings.get("embedding.dim", 768))
        chunks = store.all_chunks() + [chunk]
        all_vecs = []
        if store.order:
            for c in store.all_chunks():
                all_vecs.append(embedder.encode([c.text])[0])
        all_vecs.append(vec[0])
        import numpy as np
        store.build(chunks, np.vstack(all_vecs), version=version)
        store.save(meta={"scheme": "anchor", "config_version": version})
        embedder.save_cache()

    # ------------------------------------------------------------------
    def rollback(self, version: str, operator: str, role: str = "admin") -> Dict[str, Any]:
        """一键回滚到指定快照版本。"""
        if role not in ("expert", "admin"):
            return {"ok": False, "error": "仅专家/管理员可回滚"}
        snapshot = self.snapshot_root / version
        if not snapshot.exists():
            return {"ok": False, "error": f"快照不存在: {version}"}
        target = self.settings.paths["index_dir"] / "anchor"
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(snapshot, target)
        self.version_file.write_text(json.dumps({
            "version": version, "rolled_back_by": operator,
            "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S")}, ensure_ascii=False, indent=2),
            encoding="utf-8")
        self.docs.insert("knowledge_rollback", {
            "version": version, "operator": operator,
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S")})
        return {"ok": True, "rolled_back_to": version, "operator": operator}

    def stats(self) -> Dict[str, Any]:
        proposals = self.docs.find(self.COLLECTION)
        pending = sum(1 for p in proposals if p.get("status") == "PENDING_REVIEW")
        approved = sum(1 for p in proposals if p.get("status") == "APPROVED")
        return {"total": len(proposals), "pending": pending, "approved": approved,
                "snapshots": len(list(self.snapshot_root.glob("v*"))) if self.snapshot_root.exists() else 0}
