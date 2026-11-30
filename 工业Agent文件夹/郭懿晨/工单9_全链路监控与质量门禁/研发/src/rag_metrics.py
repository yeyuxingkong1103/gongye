"""工单9（05）—— RAG 自动化评测三项核心指标。

对应 Ragas 三类指标（确定性近似实现，离线可复现）：
- Context Recall：检索上下文覆盖 GroundTruth 关键实体的比例；
- Faithfulness：回答中的工业代码/关键术语是否被上下文支撑（防幻觉）；
- Answer Relevance：回答与问题的相关性。
"""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Callable, Dict, List

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from farmind.text import tokenize   # noqa: E402

CODE_PATTERN = re.compile(r"[A-Z]{2,}[-A-Z0-9]*\d*[A-Z0-9]*")

# 通用填充词（不计入忠实度统计，聚焦工业实质内容）
STOPWORDS = {"根据", "知识库", "检索", "结果", "建议", "如下", "针对", "设备", "问题",
             "处理", "检查", "进行", "相关", "依据", "当前", "说明", "结论", "现场",
             "实测", "专家", "复核", "故障", "排查", "维修", "步骤", "可能", "需要",
             "以下", "清晰", "请给", "回答", "用户", "背景", "参考", "首先", "然后"}

# 非故障代码的缩写（安全/制度术语，不参与代码支撑统计）
NON_CODE = {"LOTO", "SOP", "AI", "OK", "HMI", "MES", "ERP", "EAM", "SCADA"}


def _bigrams(text: str) -> set:
    t = re.sub(r"\s+", "", text.lower())
    return {t[i:i + 2] for i in range(len(t) - 1)}


class RagMetrics:
    """RAG 三项指标计算器。"""

    @staticmethod
    def context_recall(expected_entities: List[str], contexts: List[str]) -> float:
        """实体覆盖率（0-1）。"""
        if not expected_entities:
            return 1.0
        text = " ".join(contexts).lower()
        hit = sum(1 for e in expected_entities if e and e.lower() in text)
        return round(hit / len(expected_entities), 4)

    @staticmethod
    def faithfulness(answer: str, contexts: List[str]) -> float:
        """回答对上下文的忠实度：工业代码须被支撑 + 术语覆盖比例。"""
        if not answer:
            return 0.0
        ctx = " ".join(contexts).lower()
        codes = [c for c in CODE_PATTERN.findall(answer) if c not in NON_CODE]
        code_support = (sum(1 for c in codes if c.lower() in ctx) / len(codes)) if codes else 1.0
        # 只统计工业实质内容词（剔除通用填充词），聚焦回答是否被上下文支撑
        words = [w for w in tokenize(answer)
                 if len(w) >= 2 and not w.isascii() and w not in STOPWORDS]
        if words:
            term_frac = sum(1 for w in words if w in ctx) / len(words)
        else:
            term_frac = 1.0
        return round(0.5 * code_support + 0.5 * term_frac, 4)

    @staticmethod
    def answer_relevance(query: str, answer: str) -> float:
        """回答与问题的二元组相关性。"""
        qb = _bigrams(query)
        if not qb:
            return 0.0
        ab = _bigrams(answer)
        return round(len(qb & ab) / len(qb), 4)

    def evaluate(self, samples: List[dict],
                 retrieve: Callable[[str], List[str]],
                 answer_fn: Callable[[str, List[str]], str]) -> Dict:
        """批量评测，返回均值与逐条明细。"""
        details = []
        for s in samples:
            contexts = retrieve(s["query"])
            answer = answer_fn(s["query"], contexts)
            recall = self.context_recall(s.get("key_entities", []), contexts)
            faith = self.faithfulness(answer, contexts)
            rel = self.answer_relevance(s["query"], answer)
            details.append({"test_id": s["test_id"], "context_recall": recall,
                            "faithfulness": faith, "answer_relevance": rel})
        n = len(details) or 1
        return {
            "context_recall": round(sum(d["context_recall"] for d in details) / n, 4),
            "faithfulness": round(sum(d["faithfulness"] for d in details) / n, 4),
            "answer_relevance": round(sum(d["answer_relevance"] for d in details) / n, 4),
            "details": details,
        }
