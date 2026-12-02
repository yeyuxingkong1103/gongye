"""从已归档的 Badcase 报告重建白盒打标池 badcases_pool.jsonl。

用途：工单02 PDF 要求“一键打标并追加写入 badcases_pool.jsonl，不少于 20 条
完整上下文样本”。本脚本把 `data/artifacts/wo02_badcase_report.json` 中的
27 例（自动评测失败 22 + 白盒预设 5）用正式栈重新检索并生成完整上下文：

- query
- retrieved_chunks（Top-3 全文、来源、余弦分数、字符数）
- model_answer（离线确定性回答，不调用 LLM，避免额外 API 成本）
- defect_type（CODE_DRIFT / CHUNK_BROKEN / NO_ACTION）
- usage / latency_ms / marked_at

白盒 UI 的 `mark_badcase()` 仍按点击实时追加；本脚本用于交付归档时一次性
补齐可复现的 20+ 条完整记录。
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

WO = Path(__file__).resolve().parents[1]
DELIVERY = WO.parent
sys.path.insert(0, str(DELIVERY))
sys.path.insert(0, str(WO / "src"))

ART = DELIVERY / "data" / "artifacts"
REPORT = ART / "wo02_badcase_report.json"
POOL = ART / "badcases_pool.jsonl"


def main() -> int:
    if not REPORT.exists():
        raise FileNotFoundError(f"缺少 {REPORT}，请先生成缺陷解剖报告")
    report = json.loads(REPORT.read_text(encoding="utf-8"))
    items = report.get("items", [])
    if len(items) < 20:
        raise RuntimeError(f"归档 Badcase 仅 {len(items)} 例，少于 20 例")

    from mvp_rag.official import OfficialRAG

    rag = OfficialRAG()
    records = []
    for item in items:
        res = rag.answer(item["query"], use_llm=False)
        records.append({
            "badcase_id": item.get("id"),
            "source": item.get("source"),
            "query": item["query"],
            "defect_type": item["defect_type"],
            "retrieved_chunks": res["top3"],
            "model_answer": res["answer"],
            "chunk_id": res["top3"][0]["chunk_id"] if res["top3"] else None,
            "usage": res["usage"],
            "latency_ms": res["latency_ms"],
            "llm_used": res["llm_used"],
            "data_status": item.get("data_status"),
            "marked_at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
            "generated_by": "wo02/src/build_badcase_pool.py（归档 Badcase 重建；离线确定性回答）",
        })
    rag.close()

    POOL.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n",
        encoding="utf-8",
    )
    print(f"已写入 {len(records)} 条 → {POOL}")
    print("缺陷分布:", {k: sum(1 for r in records if r["defect_type"] == k)
                        for k in ("CODE_DRIFT", "CHUNK_BROKEN", "NO_ACTION")})
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
