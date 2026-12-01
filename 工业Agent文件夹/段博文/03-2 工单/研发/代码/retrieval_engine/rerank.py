# -*- coding: utf-8 -*-
"""混合精排：七维特征加权打分。

精排公式（中文拆解）：
    score = 0.17*Dense + 0.18*BM25 + 0.15*Exact + 0.07*Graph
          + 0.03*Section + 0.20*Authority + 0.20*ItemAlign
- Dense：语义相似度，按本批候选最大值归一化到 0~1；
- BM25：关键词匹配强度，同样归一化；
- Exact：工业实体命中（故障码/型号/元件编号）占实体总数比例 55%，
  加上查询词覆盖率 45%，解决“型号对不上但语义相近”的误召回；
- Graph：图谱路名次折算 1/(1+rank)，作为旁证；
- Section：查询词在章节标题中的覆盖，标题命中通常意味着“答非所问”风险更低；
- Authority：来源权威度。同一条知识常以 repo 原稿 + 生成的 docx/pdf 副本共存，
  repo 原稿 1.0、图纸 0.90、生成的 docx/xlsx 0.70、跨页 PDF 0.55、界面截图 0.50。
  没有这一维时，跨页 PDF 副本会与原文互相挤占 Top-K，造成“内容对、出处错”；
- ItemAlign：实体编码与知识条目主键（item_id / entity_id）对齐，
  例如设备码 EJ2-A01-M-003 正好是该台账条目的主键后缀，属于强证据。

权重是超参，可在 config.RERANK_WEIGHTS 调整，本文件不写死。
"""
from typing import Dict, List

from . import config
from .models import FusedHit
from .utils import tokenize

# 来源权威度：数值越高越可信（越接近原始知识资产）
AUTHORITY = (
    ("repo/", 1.00),
    ("drawings/", 0.90),
    ("generated/xlsx/", 0.70),
    ("generated/docx/", 0.70),
    ("generated/pdf/", 0.55),
    ("images/", 0.50),
)


class HybridReranker:
    """对 RRF 候选做二次打分。"""

    def __init__(self, weights: Dict[str, float] = None) -> None:
        self.weights = weights or dict(config.RERANK_WEIGHTS)

    def score_all(self, fused: List[FusedHit], query: str, entities: List[str]) -> List[FusedHit]:
        """就地写入 features / rerank_score，并按分数倒序返回。"""
        if not fused:
            return []
        max_dense = max((h.meta["scores"].get("dense", 0.0) for h in fused), default=0.0) or 1.0
        max_bm25 = max((h.meta["scores"].get("bm25", 0.0) for h in fused), default=0.0) or 1.0
        q_tokens = {tok for tok in tokenize(query) if len(tok) >= 2}
        entity_list = [e.lower() for e in entities]
        for hit in fused:
            chunk = hit.meta.get("chunk", {})
            text = hit.text.lower()
            section = (hit.section or "").lower()
            dense = hit.meta["scores"].get("dense", 0.0) / max_dense
            bm25 = hit.meta["scores"].get("bm25", 0.0) / max_bm25
            entity_hit = sum(1 for ent in entity_list if ent and ent in text)
            entity_feat = entity_hit / len(entity_list) if entity_list else 0.0
            coverage = (sum(1 for tok in q_tokens if tok in text) / len(q_tokens)) if q_tokens else 0.0
            exact = 0.55 * entity_feat + 0.45 * min(coverage * 1.6, 1.0)
            graph = 1.0 / (1.0 + hit.graph_rank) if hit.graph_rank else 0.0
            section_feat = (sum(1 for tok in q_tokens if tok in section) / len(q_tokens)) if q_tokens else 0.0
            authority = self._authority(chunk)
            item_align = self._item_align(chunk, entity_list)
            hit.features = {
                "dense": round(dense, 4), "bm25": round(bm25, 4), "exact": round(exact, 4),
                "graph": round(graph, 4), "section": round(section_feat, 4),
                "authority": round(authority, 4), "item_align": round(item_align, 4),
            }
            hit.rerank_score = round(
                self.weights["dense"] * dense + self.weights["bm25"] * bm25
                + self.weights["exact"] * exact + self.weights["graph"] * graph
                + self.weights["section"] * section_feat + self.weights["authority"] * authority
                + self.weights["item_align"] * item_align, 6)
        return sorted(fused, key=lambda h: h.rerank_score, reverse=True)

    @staticmethod
    def _authority(chunk: Dict) -> float:
        """按相对路径判断来源权威度。"""
        rel_path = ((chunk.get("meta") or {}).get("rel_path") or "").lower()
        for prefix, score in AUTHORITY:
            if rel_path.startswith(prefix):
                return score
        return 0.70

    @staticmethod
    def _item_align(chunk: Dict, entities: List[str]) -> float:
        """实体编码是否命中该条目的主键，命中比例作为特征。"""
        if not entities:
            return 0.0
        meta = chunk.get("meta") or {}
        keys = [str(meta.get("item_id", "")).upper(), str(chunk.get("entity_id", "")).upper()]
        keys = [key for key in keys if key]
        hits = sum(1 for ent in entities if any(ent.upper() in key for key in keys))
        return min(hits / len(entities), 1.0)
