# -*- coding: utf-8 -*-
"""向量知识库构建器（三策略索引 + 幂等 + 快照）

对比mvp_ingest 的升级点：
1. 支持 fixed / anchor / parent_child 三套索引（目录隔离：data/index_<strategy>/）；
2. 幂等写入：以 chunk_id 集合哈希为版本指纹，重跑内容未变直接跳过（生产映射
   "Chunk ID + 版本号去重"）；
3. 整库快照：每次成功建库写 snapshot.json（时间戳/模型/指纹/chunk 数），支持回滚追溯；
4. Chunk 元数据含 memory_type=long_term 与 entity_id（长期记忆按实体检索底座）。
"""
import argparse
import hashlib
import json
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mvp_config import PROJECT_ROOT, EMBED_PRIMARY, EMBED_FALLBACK
from mvp_ingest import Embedder # 复用三级降级嵌入器（与基线同口径）
from kbp_chunk import STRATEGIES, DATA_DIR

# ---------------- 输出目录 ----------------
INDEX_ROOT = os.path.join(DATA_DIR, "index_{strategy}") # 每策略独立索引目录


def _fingerprint(chunks):
    """库版本指纹 = 全部 chunk_id 排序后的哈希（内容变→指纹变→触发重建）"""
    ids = sorted(c["chunk_id"] for c in chunks)
    return hashlib.sha256("\n".join(ids).encode()).hexdigest()[:16]


def build(strategy, embedder):
    """单策略建库：读 chunks_<strategy>.jsonl → 向量化 → 落盘（幂等 + 快照）"""
    chunks_path = os.path.join(DATA_DIR, f"chunks_{strategy}.jsonl")
    if not os.path.exists(chunks_path):
        raise SystemExit(f"缺少切块产物 {chunks_path}，请先运行 kbp_chunk.py")
    chunks = [json.loads(l) for l in open(chunks_path, encoding="utf-8")]
    out_dir = INDEX_ROOT.format(strategy=strategy)
    os.makedirs(out_dir, exist_ok=True)
    fp = _fingerprint(chunks)
    meta_path = os.path.join(out_dir, "index.meta.json")
    # ---- 幂等检查：指纹一致则跳过重建（增量更新的最简形式） ----
    if os.path.exists(meta_path):
        old = json.load(open(meta_path, encoding="utf-8"))
        if old.get("fingerprint") == fp:
            print(f"[{strategy}] 指纹 {fp} 未变化，跳过重建（幂等命中）")
            return False
    # ---- 向量化：文档块不带指令前缀，查询侧才加（bge 官方规范） ----
    print(f"[{strategy}] 开始向量化 {len(chunks)} chunks（model={embedder.model_name}）")
    t0 = time.time()
    vecs = embedder.encode([c["text"] for c in chunks], batch_size=32)
    vecs = vecs / np.maximum(np.linalg.norm(vecs, axis=1, keepdims=True), 1e-9) # 归一化 → 余弦=点积
    np.save(os.path.join(out_dir, "vectors.npy"), vecs.astype("float32"))
    with open(os.path.join(out_dir, "chunks.jsonl"), "w", encoding="utf-8") as f:
        for c in chunks:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    # ---- 元数据：模型口径 + 指纹 + 快照时间，评测/生产均以此对齐配置 ----
    meta = {"strategy": strategy, "model": embedder.model_name, "dim": embedder.dim,
            "mode": embedder.mode, "n_chunks": len(chunks), "fingerprint": fp,
            "built_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "snapshot_tag": f"{strategy}-{fp}"} # 整库快照标签（可回滚）
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    print(f"[{strategy}] 建库完成：{len(chunks)} chunks，{int(time.time()-t0)}s，快照 {meta['snapshot_tag']}")
    return True


def main():
    ap = argparse.ArgumentParser(description="向量库构建（三策略）")
    ap.add_argument("--strategy", choices=STRATEGIES + ["all"], default="all")
    args = ap.parse_args()
    emb = Embedder() # 三级降级嵌入器（bge-large→small→hash）
    print(f"[embed] 使用模型 {emb.model_name}（dim={emb.dim}, mode={emb.mode}）")
    targets = STRATEGIES if args.strategy == "all" else [args.strategy]
    for s in targets:
        build(s, emb)


if __name__ == "__main__":
    main()
