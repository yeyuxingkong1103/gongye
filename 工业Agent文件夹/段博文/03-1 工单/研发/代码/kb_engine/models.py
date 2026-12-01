# -*- coding: utf-8 -*-
"""数据模型：资产、解析块、文档、知识条目、切块、图谱与复核任务。

全部使用 dataclass，避免在流水线各阶段传递裸 dict 导致字段漂移；
统一提供 to_dict()，方便直接写入 JSON / SQLite / MongoDB。
"""
from dataclasses import dataclass, field, asdict
from typing import Any, Dict, List, Optional


@dataclass
class AssetRecord:
    """资产台账一条记录（对应 MySQL `kb_asset` 表）。"""
    asset_id: str                 # 唯一资产 ID
    rel_path: str                 # 相对源仓库路径
    file_name: str                # 文件名
    file_ext: str                 # 扩展名（.md/.pdf/.docx/.xlsx/.png）
    biz_category: str             # 业务分类（八大目录）
    size_bytes: int               # 文件大小
    source_hash: str              # 源文件 SHA256，用于溯源
    repo_commit: str              # 源仓库 Commit SHA
    parser: str = ""             # 实际使用的解析器
    page_count: int = 0           # 页码/页数
    status: str = "pending"       # pending/parsed/failed
    elapsed_ms: float = 0.0       # 单文件解析耗时
    error_type: str = ""          # 失败类型

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ParsedBlock:
    """解析后的结构化块：标题/段落/表格/图片/图纸。"""
    block_id: str
    block_type: str               # heading/paragraph/table/image/drawing
    text: str                     # 纯文本内容
    page: int = 0                 # 页码（1 起）
    section: str = ""             # 所属章节路径
    table: Optional[List[List[str]]] = None   # 表格二维数据
    image_path: str = ""          # 图片切片路径
    bbox: Optional[List[float]] = None        # 版面坐标 [x0,y0,x1,y1]
    meta: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ParsedDocument:
    """一份文档的解析结果。"""
    doc_id: str
    asset_id: str
    title: str
    doc_type: str                 # md/pdf/docx/xlsx/image
    blocks: List[ParsedBlock] = field(default_factory=list)
    meta: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        return data


@dataclass
class KnowledgeItem:
    """标准化知识条目：故障案例 / 点检规则 / 备件 / 制度条款 / 设备台账。"""
    item_id: str
    item_type: str                # fault_case/check_rule/spare_part/policy/device/emergency
    title: str
    fields: Dict[str, Any]        # 业务字段（现象/根因/措施/阈值/库存等）
    source_doc_id: str
    source_anchor: str            # 章节或案例编号
    evidence: str                 # 原文证据片段
    confidence: float             # 抽取置信度 0~1
    needs_review: bool = False    # 低置信度标记，进入人工复核队列
    entities: List[str] = field(default_factory=list)   # 设备/部件/故障码等实体

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class Chunk:
    """向量库的一条切块。"""
    chunk_id: str
    doc_id: str
    asset_id: str
    strategy: str                 # fixed/anchor/parent/child
    text: str
    parent_id: str = ""           # Parent-Child 结构的父块 ID
    section: str = ""
    page: int = 0
    entity_id: str = ""           # 设备/部件/故障码实体
    memory_type: str = "long_term"
    meta: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class GraphNode:
    """图谱节点。"""
    node_id: str
    label: str                    # Device/Part/FaultCode/Cause/Action/Spare/Policy
    name: str
    props: Dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class GraphEdge:
    """图谱关系，必须携带来源证据。"""
    edge_id: str
    source: str
    target: str
    relation: str
    evidence: str
    doc_id: str = ""
    anchor: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class ReviewItem:
    """人工复核队列条目。"""
    item_id: str
    item_type: str
    reason: str
    payload: Dict[str, Any]
    confidence: float
    status: str = "pending"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
