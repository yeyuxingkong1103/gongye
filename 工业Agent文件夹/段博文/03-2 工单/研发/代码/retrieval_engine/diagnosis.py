# -*- coding: utf-8 -*-
"""诊断答案编排：把召回证据拼成带引用、带安全提示的结构化回答。

上下文压缩策略（Token 成本优化的关键）：
- 基线链路把固定切块 Top-3 全文塞进 Prompt（平均 400+ 字/块）；
- 增强链路只喂父块前 320 字，并要求答案按“结论 / 依据 / 处置”三段输出，
  Prompt 模板同时从 420 token 精简到 360 token，双管齐下压成本。

Token 计量口径见 utils.estimate_tokens：中文按字、英文数字按词、标点按 0.5，
基线与增强使用同一口径，比较相对下降比例是公平的。
"""
from typing import Dict, List

from . import config
from .models import DiagnosisResult, FusedHit
from .utils import estimate_tokens

SAFETY_NOTICE = ("涉及停送电、高处作业、有限空间作业须执行工作票/操作票与挂牌上锁（LOTO），"
                 "由持证人员监护；本回答仅用于辅助诊断，现场处置以设备手册与安全规程为准。")


class DiagnosisComposer:
    """答案拼装器。"""

    MAX_CONTEXT_CHARS = 320

    def compose(self, query: str, hits: List[FusedHit], rewrite_tokens: int = 0,
                latency_ms: float = 0.0, stage_ms: Dict[str, float] = None,
                cache_hit: bool = False, blocked: bool = False) -> DiagnosisResult:
        """生成结构化诊断答案与引用列表。"""
        citations = []
        context_parts = []
        for rank, hit in enumerate(hits, start=1):
            chunk = hit.meta.get("chunk", {})
            meta = chunk.get("meta", {}) or {}
            title = meta.get("doc_title") or chunk.get("section") or "未命名资料"
            excerpt = hit.text[:self.MAX_CONTEXT_CHARS]
            context_parts.append(excerpt)
            citations.append({
                "rank": rank, "doc_id": hit.doc_id, "title": title,
                "section": hit.section, "item_id": meta.get("item_id", ""),
                "score": round(hit.rerank_score, 4),
                "features": hit.features,
            })
        context_tokens = sum(estimate_tokens(text) for text in context_parts)
        answer = self._answer_text(query, hits, citations, blocked)
        return DiagnosisResult(
            answer=answer,
            citations=citations,
            safety_notice=SAFETY_NOTICE,
            context_tokens=context_tokens,
            rewrite_tokens=rewrite_tokens,
            total_tokens=config.TOKEN_ENHANCED_PROMPT + context_tokens + rewrite_tokens,
            latency_ms=round(latency_ms, 2),
            stage_ms=stage_ms or {},
            cache_hit=cache_hit,
            blocked=blocked,
        )

    @staticmethod
    def _answer_text(query: str, hits: List[FusedHit], citations: List[Dict], blocked: bool) -> str:
        """按“结论 / 依据 / 处置”三段生成答案，所有结论都挂引用编号。"""
        if not hits:
            return ("【结论】知识库中未检索到与该问题直接相关的资料。\n"
                    "【建议】请补充设备名称、故障现象或报警代码；必要时联系电气/机械专业工程师现场确认。")
        head = citations[0]
        lines = [
            f"【结论】最匹配的资料为《{head['title']}》「{head['section']}」"
            f"{'（条目 ' + head['item_id'] + '）' if head['item_id'] else ''}，引用 [1]。",
            "【依据】" + hits[0].text.replace("\n", "；")[:220],
        ]
        if len(hits) > 1:
            others = "、".join(f"《{c['title']}》「{c['section']}」[{c['rank']}]" for c in citations[1:])
            lines.append(f"【交叉印证】{others}，可用于二次确认。")
        lines.append("【处置】先按 [1] 的步骤排查；若涉及停电、验电、挂牌上锁，先办票再作业，"
                     "处理后回填工单并记录根因与服务时长（MTTR）。")
        if blocked:
            lines.insert(0, "【安全提示】输入中包含疑似越权或危险指令片段，已按安全策略过滤，"
                            "仅将剩余文本用作检索关键词。")
        return "\n".join(lines)
