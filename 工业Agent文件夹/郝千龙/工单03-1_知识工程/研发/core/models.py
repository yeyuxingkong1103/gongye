# -*- coding: utf-8 -*-
"""领域数据模型：文档资产、结构化块、知识切片、检索结果。

统一使用 dataclass，保证跨模块传递的对象字段稳定、可序列化、可追溯。
所有模型均可通过 ``to_dict()`` 落库（SQLite / JSONL / MongoDB 兼容）。
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional


# ---------------------------------------------------------------------------
# 知识工程
# ---------------------------------------------------------------------------
@dataclass
class DocAsset:
    """文档资产台账记录（对应 MySQL ``asset_registry`` 表）。"""

    asset_id: str                      # 唯一资产 ID（如 AST-0001）
    file_name: str                     # 文件名
    rel_path: str                      # 相对知识库根目录的路径
    category: str                      # 业务分类（制度文件/故障库/...）
    file_type: str                     # md / pdf / png ...
    size_bytes: int
    sha256: str                        # 来源哈希，用于溯源与幂等
    commit_sha: str = "unknown"        # 来源仓库 Commit SHA
    page_count: int = 0                # 页数（Markdown 按章节计 1）
    parse_status: str = "pending"      # pending / success / failed
    parser: str = ""                   # 解析器名称与版本
    created_at: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class Block:
    """解析后的结构化块：保留标题层级、表格、图片与页码信息。"""

    block_id: str
    doc_id: str
    block_type: str                    # heading / paragraph / table / image / code
    text: str
    section: str = ""                  # 所属章节标题（最近一级标题）
    level: int = 0                     # 标题级别，其他块为 0
    page: int = 1
    order: int = 0
    meta: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class Chunk:
    """知识切片：向量库与 BM25 的统一数据单元。

    元数据字段严格对齐工单 03-1 要求：
    source / section / page / device / fault_code / component_id /
    memory_type / entity_id / parent_id / chunk_type。
    """

    chunk_id: str
    doc_id: str
    text: str
    source: str                        # 源文件名
    section: str = ""
    page: int = 1
    device: Optional[str] = None
    fault_code: Optional[str] = None
    component_id: Optional[str] = None
    memory_type: str = "long_term"     # 长期记忆载体
    entity_id: Optional[str] = None
    chunk_type: str = "child"          # parent / child
    parent_id: Optional[str] = None
    schema: str = "fixed"              # fixed / anchor / parent_child
    version: str = "v1"
    data_status: str = "REAL"          # REAL / SYNTHETIC_SUPPLEMENT
    extra: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @staticmethod
    def make_id(doc_id: str, schema: str, index: int, text: str) -> str:
        """生成稳定 Chunk ID（文档+方案+序号+文本哈希），保证幂等写入。"""
        digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]
        return f"{doc_id}-{schema}-{index:04d}-{digest}"


@dataclass
class RetrievedChunk:
    """检索结果（含各路分数，便于白盒观测与评测）。"""

    chunk: Chunk
    score: float = 0.0                 # 最终融合分数
    dense_score: Optional[float] = None
    bm25_score: Optional[float] = None
    rerank_score: Optional[float] = None
    dense_rank: Optional[int] = None
    bm25_rank: Optional[int] = None
    source_type: str = "KNOWLEDGE"     # KNOWLEDGE / MEMORY / GRAPH

    def to_dict(self) -> Dict[str, Any]:
        return {
            "chunk_id": self.chunk.chunk_id,
            "text": self.chunk.text,
            "source": self.chunk.source,
            "section": self.chunk.section,
            "score": round(self.score, 6),
            "dense_score": None if self.dense_score is None else round(self.dense_score, 6),
            "bm25_score": None if self.bm25_score is None else round(self.bm25_score, 6),
            "rerank_score": None if self.rerank_score is None else round(self.rerank_score, 6),
            "source_type": self.source_type,
            "metadata": {
                "device": self.chunk.device,
                "fault_code": self.chunk.fault_code,
                "component_id": self.chunk.component_id,
                "entity_id": self.chunk.entity_id,
                "data_status": self.chunk.data_status,
            },
        }


# ---------------------------------------------------------------------------
# 诊断 Agent
# ---------------------------------------------------------------------------
@dataclass
class Evidence:
    """证据条目：严格区分历史知识、图谱、实时数据、记忆。"""

    source: str
    section: str = ""
    evidence_type: str = "HISTORICAL_CASE"   # HISTORICAL_CASE / GRAPH / SCADA / MEMORY
    metric: Optional[str] = None
    value: Optional[Any] = None
    unit: Optional[str] = None
    quality: Optional[str] = None
    data_status: str = "REAL"                # REAL / MOCK / SYNTHETIC_SUPPLEMENT
    match_rate: Optional[float] = None

    def to_dict(self) -> Dict[str, Any]:
        return {k: v for k, v in asdict(self).items() if v is not None}


@dataclass
class DiagnosticsResult:
    """诊断 Agent 的六要素结构化输出（对齐 EAM 契约）。"""

    fault_classification: Dict[str, Any]
    confidence_score: float
    evidence_sources: List[Dict[str, Any]]
    repair_steps_with_safety: List[Dict[str, Any]]
    required_spares: List[Dict[str, Any]]
    estimated_hours_and_level: Dict[str, Any]
    confidence_detail: Dict[str, Any] = field(default_factory=dict)
    safety_check: Dict[str, Any] = field(default_factory=dict)
    need_human_review: bool = False
    review_reason: str = ""
    trace_id: str = ""
    generator_backend: str = "rule_based"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def to_json(self, indent: int = 2) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False, indent=indent)
