"""工单05 · 任务2.2：RAG 自动化评测（三指标确定性实现）。

诚实降级声明：
- 本机未安装 Ragas / TruLens / DeepEval，也无 LLM 裁判用于批量评测。
  三指标用**可复现的确定性规则**实现，是代理指标，不是原工具分数：
  1) Context Recall  = 标准答案关键实体在 Top-k 检索文本中的命中比例（分母=实体数）
  2) Faithfulness    = 答案 claim 逐字出现在「检索文本 + 红线原文」支撑集中的比例（分母=claim 数）
  3) Answer Relevance= query 与答案的字符哈希向量余弦相似度（hash embedding 降级，非语义模型）
- 每条保存真实检索结果/实际答案/分数；不达标样本自动生成 Badcase 并关联 Trace。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

_HERE = Path(__file__).resolve().parent
_ROOT = _HERE.parents[1]
for _p in (str(_ROOT), str(_HERE)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from common.config import ARTIFACTS, MOCK  # noqa: E402
from common.retrieval import cosine, hash_embed  # noqa: E402

import badcase  # noqa: E402
import golden  # noqa: E402
from pipeline import SAFETY_SUPPORT, _norm, pipeline  # noqa: E402

REPORT_FILE = ARTIFACTS / "wo05_rag_eval.json"
METRICS = ("context_recall", "faithfulness", "answer_relevance")
# 本工单自定目标（实测口径，非母胎设定）：三项必须同时达标，不可一项抵消另一项
TARGETS = {"context_recall": 0.60, "faithfulness": 0.80, "answer_relevance": 0.18}


def context_recall(item: dict, top: list) -> float:
    gt = item.get("ground_truth", {}) or {}
    ents = [ _norm(e) for e in gt.get("key_entities", []) if len(_norm(e)) >= 2 ]
    if not ents:
        return 0.0
    # Context = 送入 LLM 的完整上下文（正文 + 章节标题 + 文档名），不只是正文
    ctx = _norm(" ".join(c.text + " " + c.section + " " + c.doc for c, _ in top))
    return round(sum(1 for e in ents if e in ctx) / len(ents), 4)


def faithfulness(answer: dict, top: list) -> float:
    claims = [c for c in answer.get("claims", []) if _norm(c)]
    if not claims:
        return 0.0
    support = _norm(" ".join(c.text for c, _ in top)) + "|" + SAFETY_SUPPORT
    return round(sum(1 for c in claims if _norm(c) in support) / len(claims), 4)


def answer_relevance(query: str, answer: dict) -> float:
    return round(max(0.0, min(1.0, cosine(hash_embed(query), hash_embed(answer.get("answer", ""))))), 4)


def score_item(item: dict, run: dict | None = None) -> dict:
    r = run or pipeline(item)
    sc = {
        "context_recall": context_recall(item, r["top"]),
        "faithfulness": faithfulness(r["answer"], r["top"]),
        "answer_relevance": answer_relevance(r["query"], r["answer"]),
    }
    ok = all(sc[m] >= TARGETS[m] for m in METRICS)
    return {
        "test_id": item.get("test_id", ""), "category": item.get("category", ""),
        "query": r["query"], "scores": sc, "pass": ok,
        "retrieved": [{"chunk_id": c.chunk_id, "doc": c.doc, "section": c.section,
                       "score": s, "text": c.text[:140]} for c, s in r["top"]],
        "answer": r["answer"]["answer"][:300], "claims": r["answer"]["claims"],
        "grounded": r["answer"]["grounded"],
        "data_status": (item.get("ground_truth", {}) or {}).get("data_status", MOCK),
    }


def _failed_type(rec: dict) -> tuple[str, str]:
    sc = rec["scores"]
    if sc["faithfulness"] < TARGETS["faithfulness"]:
        return "HALLUCINATION", "P1"
    if sc["context_recall"] < TARGETS["context_recall"]:
        return "CODE_DRIFT", "P2"
    return "NO_ACTION", "P3"


def evaluate(dataset: str | Path | list[dict] | None = None, *, auto_badcase: bool = True) -> dict:
    items = (golden.load_golden(dataset) if isinstance(dataset, (str, Path)) or dataset is None
             else dataset)
    records = [score_item(it) for it in items]
    overall = {m: round(sum(r["scores"][m] for r in records) / max(1, len(records)), 4) for m in METRICS}
    cats: dict[str, dict] = {}
    for r in records:
        cats.setdefault(r["category"], []).append(r)
    by_category = {
        c: {"n": len(rs), "pass": sum(1 for x in rs if x["pass"]),
            **{m: round(sum(x["scores"][m] for x in rs) / len(rs), 4) for m in METRICS}}
        for c, rs in cats.items()
    }
    generated = []
    if auto_badcase:
        for r in records:
            if r["pass"]:
                continue
            typ, sev = _failed_type(r)
            bc = badcase.create_badcase(
                r["query"], typ, severity=sev, source="RAG 自动评测",
                note=f"test_id={r['test_id']} 三指标未同时达标",
                evidence={"scores": r["scores"], "targets": TARGETS,
                          "retrieved": r["retrieved"][:3], "answer": r["answer"],
                          "data_status": r["data_status"]},
            )
            generated.append({"badcase_id": bc["badcase_id"], "test_id": r["test_id"], "type": typ})
    result = {
        "engine": "wo05-deterministic-rag-eval",
        "degraded": True,
        "degraded_note": "未安装 Ragas/TruLens/DeepEval；三指标为确定性代理实现，非原工具分数。",
        "metric_definitions": {
            "context_recall": "GT关键实体在Top3检索文本中的命中数/实体数",
            "faithfulness": "答案claim逐字命中(检索文本∪红线原文)数/claim数",
            "answer_relevance": "cosine(hash_embed(query), hash_embed(answer))，hash向量降级",
        },
        "targets": TARGETS, "dataset_size": len(items),
        "overall": overall, "passed": sum(1 for r in records if r["pass"]),
        "by_category": by_category, "records": records,
        "auto_badcases": generated, "auto_badcase_count": len(generated),
        "data_status": MOCK,
    }
    REPORT_FILE.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def analysis(result: dict | None = None) -> dict:
    r = result or (json.loads(REPORT_FILE.read_text(encoding="utf-8")) if REPORT_FILE.exists() else None)
    if not r:
        return {"status": "NOT_RUN"}
    return {k: v for k, v in r.items() if k != "records"}
