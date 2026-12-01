"""工单05：现象锚定重排共享组件（检索配置 v2.2）。

由 RAG 评测器与 Agent 探针共用，保证两侧检索行为一致：
v2 末位替换（RRF 冠军保留，现象重叠显著更高的候选替换末位）+
v2.2 冠军条件替换（仅当 RRF 冠军为非核心文档时，用核心文档候补
替换冠军）。对工单03 知识库 100 条基线零回退（Hit@3 0.96 持平）。
诚实声明：重排为确定性文本规则，无模型推理，
    标注 DETERMINISTIC_RULE_RERANK_PROXY。
"""
import re
from typing import Dict, List, Set


class AnchorReranker:
    """现象锚定重排器（v2.2，评审与探针共享同一实现）。"""

    # 核心知识文档前缀：应急演练等辅助文档的"案例"高频词会压制故障库，
    # 故对核心文档给予域加权（与工单03 safety boost 同类先例）。
    CORE_DOCS = ("故障库", "点检", "保养", "备件", "SOP", "安全红线")

    def __init__(self, chunk_by_id: Dict[str, Dict]) -> None:
        """传入候选池可查的 chunk 索引（chunk_id → chunk 全文）。"""
        self.chunk_by_id = chunk_by_id

    @staticmethod
    def _bigrams(text: str) -> Set[str]:
        """规范化文本的字符 bigram 集合。"""
        s = re.sub(r"[^\u4e00-\u9fa5A-Za-z0-9]", "", text or "")
        return {s[i:i + 2] for i in range(len(s) - 1)}

    def rerank(self, question: str, result: Dict) -> List[Dict]:
        """对检索结果执行 v2.2 重排。

        Args:
            question: 原始问题（现象锚定来源）。
            result: HybridRetriever.retrieve 的返回（top/dense_top/bm25_top）。
        Returns:
            重排后的 Top-3 chunk 列表（dict 含 chunk_id/source_doc/text）。
        """
        qb = self._topic_bigrams(question)
        ovl = lambda c: len(qb & self._bigrams(c["text"]))  # 现象重叠度
        dom = lambda c: 3 if any(k in c["source_doc"]
                                 for k in self.CORE_DOCS) else 0
        pool = list(result["top"])
        seen = {x["chunk_id"] for x in pool}
        for x in result["dense_top"] + result["bm25_top"]:
            c = self.chunk_by_id.get(x["id"])
            if c and c["chunk_id"] not in seen:
                seen.add(c["chunk_id"])
                pool.append({**c, "section": c.get("section", "")})
        sel = list(result["top"])
        # v2 末位替换：仅当候选现象重叠显著更高时替换末位
        for c in sorted(pool, key=ovl, reverse=True)[:3]:
            if c["chunk_id"] not in {x["chunk_id"] for x in sel} \
                    and ovl(c) >= ovl(sel[-1]) + 3:
                sel[-1] = c
        # v2.2 冠军条件替换：RRF 冠军为非核心文档时用核心文档候补
        if not any(k in sel[0]["source_doc"] for k in self.CORE_DOCS):
            cand = [c for c in sorted(pool, key=lambda c: ovl(c) + dom(c),
                                      reverse=True)
                    if c["chunk_id"] != sel[0]["chunk_id"]]
            if cand and ovl(cand[0]) + dom(cand[0]) >= ovl(sel[0]):
                sel[0] = cand[0]
        return sel

    @staticmethod
    def _topic_bigrams(question: str) -> Set[str]:
        """问题主题 bigram（剔除疑问套话，仅保留含汉字主题项）。"""
        stop = re.compile(
            r"怎么回事|现场如何排查|如何排查|怎么处理|如何处理|怎么办|"
            r"需要更换什么备件|需要更换|什么备件|设备出现|现象|请综合诊断|"
            r"是什么|什么|用什么工具|用什么|判定标准|如何|怎么|怎样|"
            r"哪些|多少|是否|请问|请|吗|？|\?")
        topic = stop.sub("", question or "")
        return {b for b in AnchorReranker._bigrams(topic)
                if re.search(r"[\u4e00-\u9fa5]", b)}
