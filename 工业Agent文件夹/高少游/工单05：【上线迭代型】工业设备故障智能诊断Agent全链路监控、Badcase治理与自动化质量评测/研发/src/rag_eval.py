# -*- coding: utf-8 -*-
"""RAG 评测：context recall / precision / faithfulness / answer relevancy。"""
import json, re
from collections import Counter


def _tokens(text):
    return set(re.findall(r"[\u4e00-\u9fa5]{2}|[A-Za-z]{2,}\d*|\d+", text))


def context_recall(recs, gt):
    text = "".join(r["text"] for r in recs)
    ents = [e for e in gt.get("key_entities", []) if e]
    sec = gt.get("expected_section", "")
    if sec and sec in text:
        return 1.0
    return 1.0 if sum(1 for e in ents if e in text) >= max(2, len(ents) - 1) else 0.0


def context_precision(recs, gt):
    """前 3 条中“相关”的占比：同文档 / 含目标章节 / 命中任一关键实体。"""
    if not recs:
        return 0.0
    doc = gt.get("expected_doc")
    ents = [e for e in gt.get("key_entities", []) if e]
    sec = gt.get("expected_section", "")
    hits = 0
    for r in recs:
        text = r["text"]
        if (doc and r["meta"].get("doc_name") == doc) or (sec and sec in text) or any(e in text for e in ents):
            hits += 1
    return hits / len(recs)


def faithfulness(answer, recs):
    ctx = _tokens("".join(r["text"] for r in recs))
    ans = _tokens(answer)
    if not ans:
        return 0.0
    return len(ans & ctx) / len(ans)


def answer_relevancy(answer, query, gt=None, recs=None):
    """实体覆盖 0.7 + 意图词命中 0.3（离线裁判口径，详见 04_评估结果说明）。
    分母只统计“检索上下文可回答”的实体，避免知识库缺失实体反向惩罚答案。"""
    ents = [e for e in (gt or {}).get("key_entities", []) if e]
    codes = re.findall(r"ERR\s?\d{1,2}|\bBF\b", query, re.I)
    ents = ents + codes
    if recs:
        ctx = "".join(r["text"] for r in recs)
        usable = [e for e in ents if e in ctx]
        ents = usable or ents
    if not ents:
        return 0.6
    cover = sum(1 for e in ents if e in answer) / len(ents)
    intent = 1.0 if any(w in answer for w in ["排查", "处理", "更换", "检查", "步骤", "确认"]) else 0.5
    return round(0.7 * cover + 0.3 * intent, 3)


def evaluate(records):
    res = [{"context_recall": context_recall(r["recs"], r["gt"]),
            "context_precision": context_precision(r["recs"], r["gt"]),
            "faithfulness": faithfulness(r["answer"], r["recs"]),
            "answer_relevancy": answer_relevancy(r["answer"], r["query"], r["gt"], r["recs"])} for r in records]
    keys = res[0].keys() if res else []
    return {"samples": len(res), "metrics": {k: round(sum(x[k] for x in res) / max(1, len(res)) * 100, 1) for k in keys}}
