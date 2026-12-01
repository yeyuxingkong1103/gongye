# -*- coding: utf-8 -*-
"""向量数据库落地：把 bge-large 生成的 225 条向量写入 Milvus（本地 Lite 模式）。

用途：证明"数据真实存入向量数据库"——不是 numpy 裸文件。
本地用 Milvus Lite（pymilvus 内置，uri=本地 .db 文件，零 Docker）；
生产切到 Milvus Server 只需把 uri 换成 http://host:19530。

产物：研发/data/milvus_evidence.json（落库条数、检索验证、模型口径）
"""
import json
import os
import sys
import time
import tempfile

# faiss 索引写盘对中文路径敏感，且本机存在两份 OpenMP 运行库冲突 → 提前处置
os.environ["KMP_DUPLICATE_LIB_OK"] = "TRUE"

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mvp_config import INDEX_DIR, PROJECT_ROOT, TOP_K
from pymilvus import MilvusClient

# DB 落在纯 ASCII 临时路径，避免 faiss HNSW 索引在中文路径下写失败
DB_PATH = os.path.join(tempfile.gettempdir(), "industrial_agent_milvus.db")
COLLECTION = "fault_chunks"
EVIDENCE = os.path.join(PROJECT_ROOT, "测试", "milvus_evidence.json")
MODEL = "BAAI/bge-large-zh-v1.5"


def build():
    """从 numpy 索引 + chunks.jsonl 灌入 Milvus 集合（幂等：先删后建）。"""
    import numpy as np
    vecs = np.load(os.path.join(INDEX_DIR, "vectors.npy"))
    chunks = [json.loads(l) for l in
              open(os.path.join(INDEX_DIR, "chunks.jsonl"), encoding="utf-8")]
    assert len(vecs) == len(chunks), "向量与切块数量不一致"

    client = MilvusClient(uri=DB_PATH)
    if client.has_collection(COLLECTION):
        client.drop_collection(COLLECTION)
    client.create_collection(
        collection_name=COLLECTION,
        dimension=vecs.shape[1],          # 1024 维，与 bge-large 一致
        metric_type="COSINE",             # 余弦相似度，与 MVP 基线同口径
        auto_id=False,                    # 用 chunk_id 作主键，便于溯源
        id_type="string",
        max_length=64)

    rows = [{"id": str(c["chunk_id"]),
             "vector": vecs[i].tolist(),
             "doc": c["doc"],
             "offset": str(c["offset"]),
             "chars": str(c["chars"]),
             "text": c["text"][:3000]} for i, c in enumerate(chunks)]
    client.insert(collection_name=COLLECTION, data=rows)
    client.flush(COLLECTION)
    stat = client.get_collection_stats(COLLECTION)
    return client, stat["row_count"], len(rows)


def verify(client, query_vec, top_k=TOP_K):
    """用真实 query 向量做 Milvus 检索，返回 Top-K。"""
    res = client.search(collection_name=COLLECTION,
                        data=[query_vec.tolist()],
                        limit=top_k,
                        output_fields=["doc", "offset", "text"],
                        search_params={"metric_type": "COSINE"})
    return [{"id": str(h["id"]), "score": round(float(h["distance"]), 4),
             "doc": h["entity"]["doc"],
             "text": h["entity"]["text"][:80]} for h in res[0]]


def main():
    t0 = time.time()
    client, row_count, n = build()
    # 用一个真实 query 生成向量 → Milvus 检索验证
    from sentence_transformers import SentenceTransformer
    import numpy as np
    emb = SentenceTransformer(MODEL)
    qv = emb.encode(["汇川变频器跳红灯报04，设备启动不了，怎么排查？"])[0]
    qv = qv / max(np.linalg.norm(qv), 1e-12)
    hits = verify(client, qv)
    # 把落库产物复制回项目 data 目录作为交付证据（DB 本体可在任意 Milvus 实例打开）
    import shutil
    deliver_db = os.path.join(PROJECT_ROOT, "研发", "data", "mvp_milvus.db")
    try:
        # Milvus Lite 的 .db 是目录结构，必须先关连接再整目录复制
        client.close()
        if os.path.exists(deliver_db):
            shutil.rmtree(deliver_db)
        shutil.copytree(DB_PATH, deliver_db)
    except Exception as _e:
        print("[warn] DB 复制失败:", _e)

    report = {
        "db": "Milvus Lite (pymilvus local .db)",
        "db_path": DB_PATH,
        "deliver_db_path": deliver_db,
        "collection": COLLECTION,
        "metric": "COSINE",
        "model": MODEL,
        "dim": 1024,
        "row_count": row_count,
        "expected": n,
        "insert_ok": row_count == n,
        "query": "汇川变频器跳红灯报04，设备启动不了，怎么排查？",
        "top_k_hits": hits,
        "elapsed_s": round(time.time() - t0, 2),
    }
    with open(EVIDENCE, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(json.dumps({"insert_ok": report["insert_ok"], "row_count": row_count,
                      "top1": hits[0]["doc"] if hits else None,
                      "top1_score": hits[0]["score"] if hits else None,
                      "elapsed_s": report["elapsed_s"]}, ensure_ascii=False, indent=1))
    print("证据 →", EVIDENCE)


if __name__ == "__main__":
    main()
