"""工单02 可选 LLM 裁判（PDF F7 的 LLM Judge Prompt）。

对正式栈 100 条 Top-3 做语义命中/缺陷归类裁判，结果单独归档：
    data/artifacts/wo02_llm_judge.json

说明：
- 不替代确定性 doc 级 Hit@3 主指标；两者并列展示，避免 LLM 裁判的波动改写基线。
- 使用真实 DeepSeek（common.llm.chat，DEEPSEEK_API_KEY）；并发 8，失败重试。
- Top-3 来自正式栈 wo02_eval_official.json；回答为离线确定性摘录（不额外调用生成模型）。
"""
from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
import time
from pathlib import Path

WO = Path(__file__).resolve().parents[1]
DELIVERY = WO.parent
sys.path.insert(0, str(DELIVERY))
sys.path.insert(0, str(WO / "src"))

from common.llm import chat  # noqa: E402

ART = DELIVERY / "data" / "artifacts"
GOLDEN = DELIVERY / "data" / "golden_qa_v1.jsonl"
OFFICIAL = ART / "wo02_eval_official.json"
OUT = ART / "wo02_llm_judge.json"

PROMPT_VERSION = "wo02-llm-judge-v1"
PROMPT = """你是工业 RAG 系统的白盒评测裁判。请只依据给定材料判断，不要补充外部知识。
测试提问 Query: {query}
黄金标准 GroundTruth: {gt}
MVP Top-3 文本块:
{chunks}
MVP 生成回答: {answer}

【评判任务】
1. 检索命中：Top-3 中是否包含 GroundTruth 指定的《文档名》及对应章节核心内容？输出 hit=1 或 0。
2. 若 hit=0，选择缺陷类型：CODE_DRIFT（短码/型号混淆）、CHUNK_BROKEN（表格/上下文/安全提示被截断）、NO_ACTION（只有通用闲聊或缺乏工业操作规程）；若 hit=1，defect_type 必须为 NONE。
3. 只输出严格 JSON，不要 Markdown：{{"hit":0或1,"defect_type":"NONE|CODE_DRIFT|CHUNK_BROKEN|NO_ACTION","reason":"不超过80字"}}
"""


def _parse_json(text: str) -> dict:
    t = text.strip()
    if t.startswith("```"):
        t = re.sub(r"^```(?:json)?\s*", "", t)
        t = re.sub(r"\s*```$", "", t)
    a, b = t.find("{"), t.rfind("}")
    if a < 0 or b <= a:
        raise ValueError("未找到 JSON")
    return json.loads(t[a:b + 1])


def _norm_hit(v) -> bool:
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v != 0
    return str(v).strip().lower() in ("1", "true", "yes", "是", "命中")


def _norm_defect(v, hit: bool) -> str:
    if hit:
        return "NONE"
    s = str(v or "").strip().upper()
    return s if s in ("CODE_DRIFT", "CHUNK_BROKEN", "NO_ACTION") else "UNKNOWN"


def _messages(item: dict, rec: dict) -> list[dict]:
    top3 = rec.get("top3", [])
    chunks = "\n".join(
        f'[#{i}] 来源={c.get("source")} 章节={c.get("section")} 分数={c.get("score")}\n'
        f'{(c.get("text") or "")[:260]}'
        for i, c in enumerate(top3, 1)
    )
    answer = ("[离线确定性回答]\n" + ((top3[0].get("text") or "")[:300] if top3 else "无召回")
              + "\n（来源：" + "；".join(str(c.get("source")) for c in top3) + "）")
    gt = json.dumps(item["ground_truth"], ensure_ascii=False)
    return [{"role": "user", "content": PROMPT.format(
        query=item["query"], gt=gt, chunks=chunks, answer=answer)}]


def judge_one(item: dict, rec: dict) -> dict:
    base = {
        "test_id": item["test_id"], "category": item["category"],
        "query": item["query"],
        "deterministic_hit": bool(rec.get("hit")),
        "deterministic_strict_hit": bool(rec.get("strict_hit")),
        "llm_hit": None, "llm_defect": None, "llm_reason": "", "error": "",
        "judge_prompt_tokens": 0, "judge_completion_tokens": 0,
        "judge_latency_ms": 0, "judge_model": "",
    }
    for attempt in range(2):
        try:
            res = chat(_messages(item, rec), temperature=0.0, max_tokens=200, retries=1)
            obj = _parse_json(res["content"])
            hit = _norm_hit(obj.get("hit"))
            base.update({
                "llm_hit": hit,
                "llm_defect": _norm_defect(obj.get("defect_type"), hit),
                "llm_reason": str(obj.get("reason", ""))[:200],
                "judge_prompt_tokens": res.get("prompt_tokens", 0),
                "judge_completion_tokens": res.get("completion_tokens", 0),
                "judge_latency_ms": res.get("latency_ms", 0),
                "judge_model": res.get("model", ""),
                "error": "",
            })
            return base
        except Exception as e:  # noqa: BLE001
            base["error"] = f"{type(e).__name__}: {e}"[:300]
            if attempt == 0:
                time.sleep(0.5)
    return base


async def run(items: list[dict], official: dict, concurrency: int,
              existing: dict[str, dict] | None = None) -> list[dict]:
    sem = asyncio.Semaphore(concurrency)
    recs = {r["test_id"]: r for r in official.get("records", [])}

    async def worker(item: dict) -> dict:
        tid = item["test_id"]
        if existing and existing.get(tid, {}).get("llm_hit") is not None:
            return existing[tid]
        rec = recs.get(tid)
        if rec is None:
            return {"test_id": tid, "query": item["query"], "llm_hit": None,
                    "llm_defect": None, "llm_reason": "", "error": "无正式栈记录"}
        async with sem:
            return await asyncio.to_thread(judge_one, item, rec)

    return await asyncio.gather(*(worker(it) for it in items))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--concurrency", type=int, default=8)
    ap.add_argument("--resume", action="store_true")
    args = ap.parse_args()

    items = [json.loads(ln) for ln in GOLDEN.read_text(encoding="utf-8").splitlines()
             if ln.strip()]
    official = json.loads(OFFICIAL.read_text(encoding="utf-8"))
    existing = {}
    if args.resume and OUT.exists():
        prev = json.loads(OUT.read_text(encoding="utf-8"))
        existing = {r["test_id"]: r for r in prev.get("records", [])}

    t0 = time.perf_counter()
    records = asyncio.run(run(items, official, args.concurrency, existing or None))
    wall = time.perf_counter() - t0

    judged = [r for r in records if r.get("llm_hit") is not None]
    hits = sum(1 for r in judged if r["llm_hit"])
    defects: dict[str, int] = {}
    for r in judged:
        if not r["llm_hit"]:
            defects[r["llm_defect"]] = defects.get(r["llm_defect"], 0) + 1
    agree = sum(1 for r in judged if r["llm_hit"] == r["deterministic_hit"])
    tokens_p = sum(r.get("judge_prompt_tokens", 0) for r in judged)
    tokens_c = sum(r.get("judge_completion_tokens", 0) for r in judged)
    model = next((r.get("judge_model") for r in judged if r.get("judge_model")), "")
    summary = {
        "judge_prompt_version": PROMPT_VERSION,
        "judge_model": model,
        "dataset_size": len(items),
        "judged": len(judged),
        "errors": len(records) - len(judged),
        "llm_hits": hits,
        "llm_hit3": round(hits / len(items), 4),
        "defect_counts": defects,
        "deterministic_hits": official.get("hits"),
        "deterministic_hit3": official.get("hit3"),
        "agreement_with_deterministic": agree,
        "agreement_rate": round(agree / len(judged), 4) if judged else 0.0,
        "tokens": {"prompt": tokens_p, "completion": tokens_c,
                   "total": tokens_p + tokens_c},
        "wall_seconds": round(wall, 2),
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "note": ("LLM 裁判仅作语义审计，不替代确定性 doc 级 Hit@3 主指标；"
                 "回答为离线确定性摘录，不额外调用生成模型。"),
    }
    OUT.write_text(json.dumps({"summary": summary, "records": records},
                              ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
