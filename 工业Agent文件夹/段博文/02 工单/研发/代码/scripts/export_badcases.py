# -*- coding: utf-8 -*-
"""
Badcase 池导出脚本
==================
从评测原始结果中挑出全部未命中样本（22 条），补齐"查询 / Top-3 片段 / 回答 / 缺陷类型 / 根因"
后写入 data/badcases_pool.jsonl；同时保留工作台人工打标的记录，形成"自动 + 人工"双来源缺陷池。

用法：python scripts/export_badcases.py
"""
import json
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.mvp_rag.config import SETTINGS  # noqa: E402


def main():
    raw_path = SETTINGS.eval_out_dir / "eval_results_raw.json"
    if not raw_path.exists():
        raise SystemExit("请先运行 scripts/eval_mvp_pipeline.py 生成评测结果")

    results = json.loads(raw_path.read_text(encoding="utf-8"))
    fails = [r for r in results if r["hit"] == 0]

    # 保留工作台人工打标记录（若存在），避免被自动导出覆盖
    manual = []
    pool = SETTINGS.badcase_path
    if pool.exists():
        for line in pool.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            rec = json.loads(line)
            if rec.get("source") == "mvp_debugger":
                manual.append(rec)

    # 备份旧池到系统临时目录，避免在交付目录留下重复文件
    if pool.exists():
        shutil.copy(str(pool), str(Path(tempfile.gettempdir()) / "badcases_pool.bak.jsonl"))

    records = []
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for i, r in enumerate(fails, start=1):
        records.append({
            "badcase_id": "BC-%03d" % i,
            "test_id": r["test_id"],
            "category": r["category"],
            "query": r["query"],
            "expected_doc": r["expected_doc"],
            "expected_section": r["expected_section"],
            "retrieved_chunks": [
                {"rank": j + 1, "source": c["source"], "chunk_index": c["chunk_index"],
                 "score": c["score"], "char_len": c["char_len"], "text": c["text"]}
                for j, c in enumerate(r["retrieved_chunks"])
            ],
            "answer": r["answer"],
            "defect_type": r["defect_type"],
            "root_cause": r["reason"],
            "latency_ms": r["latency_ms"],
            "marked_source": "auto_eval",
            "created_at": now,
        })
    for j, rec in enumerate(manual, start=1):
        rec["badcase_id"] = "BC-M%02d" % j
        rec.setdefault("marked_source", "mvp_debugger")
        rec.setdefault("created_at", now)
        records.append(rec)

    # 人工打标去重：同一问题 + 同一缺陷类型只保留最新一条，避免重复点击造成冗余
    seen, deduped = set(), []
    for rec in records:
        key = (rec.get("query"), rec.get("defect_type"))
        if key in seen:
            continue
        seen.add(key)
        deduped.append(rec)
    records = deduped

    with open(pool, "w", encoding="utf-8") as f:
        for rec in records:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    dist = {}
    for rec in records:
        dist[rec.get("defect_type")] = dist.get(rec.get("defect_type"), 0) + 1
    print("[OK] Badcase 池已生成：%s" % pool)
    print("     总计 %d 条（自动 %d + 人工打标 %d）"
          % (len(records), len(fails), sum(1 for r in records if r.get("marked_source") == "mvp_debugger")))
    print("     缺陷分布：%s" % json.dumps(dist, ensure_ascii=False))


if __name__ == "__main__":
    main()
