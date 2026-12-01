# -*- coding: utf-8 -*-
"""数据模型：查询上下文、改写结果、召回命中、诊断答案与评测记录。"""
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List


@dataclass
class QueryContext:
    """一次查询的完整上下文。"""
    raw_query: str
    normalized_query: str = ""
    entities: List[str] = field(default_factory=list)
    jargon_hits: List[str] = field(default_factory=list)
    injection_blocked: bool = False
    rewrite_source: str = "rules"
    rewrite_ms: float = 0.0
    cache_hit: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class RewriteResult:
    """改写结果。"""
    normalized_query: str
    entities: List[str]
    jargon_hits: List[str]
    source: str
    blocked: bool = False
    note: str = ""
    rewrite_ms: float = 0.0

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class Hit:
    """单路召回命中（子块或固定块）。"""
    chunk_id: str
    parent_id: str
    text: str
    section: str
    doc_id: str
    rank: int
    score: float
    source: str            # dense / bm25 / graph
    meta: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class FusedHit:
    """融合后的候选（已按父块去重）。"""
    parent_id: str
    text: str
    section: str
    doc_id: str
    dense_rank: int = 0
    bm25_rank: int = 0
    graph_rank: int = 0
    rrf_score: float = 0.0
    rerank_score: float = 0.0
    features: Dict[str, float] = field(default_factory=dict)
    meta: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class DiagnosisResult:
    """最终诊断答案。"""
    answer: str
    citations: List[Dict[str, Any]]
    safety_notice: str
    context_tokens: int
    rewrite_tokens: int
    total_tokens: int
    latency_ms: float
    stage_ms: Dict[str, float] = field(default_factory=dict)
    cache_hit: bool = False
    blocked: bool = False

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
