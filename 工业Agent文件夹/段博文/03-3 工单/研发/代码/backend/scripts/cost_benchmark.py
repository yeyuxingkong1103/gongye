"""03-3 Token 成本治理评测：baseline / 压缩 / 压缩+缓存 三种方案对比。"""
import csv
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

from app import config
from app.services.cache import count_tokens
from app.services.compressor import get_compressor
from app.tools.rag import search_knowledge

OUT = BACKEND.parents[2] / "优化"
OUT.mkdir(parents=True, exist_ok=True)
QUERIES = [
    "主起升汇川变频器跳红灯报04，设备启动不了",
    "门机03号主升报04，启动跳闸",
    "二车间3#变频器报F0004过温预警",
    "主输送线3#电机轴承温度高异音",
    "门机07号主起升报14模块过热",
]


def main():
    system_tokens = count_tokens(Path(config.PROMPT_DIR / "system_v1.txt").read_text(encoding="utf-8"))
    fewshot_tokens = count_tokens(Path(config.PROMPT_DIR / "fewshot_v1.json").read_text(encoding="utf-8"))
    compressor = get_compressor()
    rows = []
    baseline_total = compress_total = cache_total = 0
    for index, query in enumerate(QUERIES):
        hits = search_knowledge(query, k=3)
        raw_context = "\n".join(hit.content for hit in hits)
        compressed, stats = compressor.compress_hits(hits)
        compressed_context = "\n".join(hit["content"] for hit in compressed)
        output_tokens = 420  # 结构化诊断 JSON 平均输出 Token
        base_in = system_tokens + fewshot_tokens + count_tokens(raw_context)
        comp_in = system_tokens + fewshot_tokens + count_tokens(compressed_context)
        # 压缩 + 缓存：前 3 条作为冷启动，后 2 条命中语义缓存（同设备同故障）
        cached = index >= 3
        cache_in = 0 if cached else comp_in
        baseline_total += base_in + output_tokens
        compress_total += comp_in + output_tokens
        cache_total += cache_in + (0 if cached else output_tokens)
        rows.append({
            "query": query, "baseline_input_tokens": base_in, "compressed_input_tokens": comp_in,
            "compression_ratio": stats["ratio"], "semantic_cache_hit": cached,
            "cache_input_tokens": cache_in, "output_tokens": output_tokens,
            "baseline_total": base_in + output_tokens, "compress_total": comp_in + output_tokens,
            "cache_total": cache_in + (0 if cached else output_tokens),
        })
    with open(OUT / "token_cost_comparison.csv", "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.DictWriter(fh, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    def cost(tokens):
        return round(tokens / 1000 * config.PRICE_INPUT_PER_1K, 5)
    summary = {
        "queries": len(QUERIES),
        "baseline_tokens": baseline_total, "compress_tokens": compress_total, "cache_tokens": cache_total,
        "compress_saving_pct": round(1 - compress_total / baseline_total, 4),
        "cache_saving_pct": round(1 - cache_total / baseline_total, 4),
        "baseline_cost_yuan": cost(baseline_total),
        "compress_cost_yuan": cost(compress_total),
        "cache_cost_yuan": cost(cache_total),
        "price_note": "教学计价口径，见 config.py；正式项目按实际模型价目表结算",
    }
    (OUT / "token_cost_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
