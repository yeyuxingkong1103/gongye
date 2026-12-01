# -*- coding: utf-8 -*-
"""构建 MVP 向量索引。

流程：加载 8 大目录 Markdown → 固定字符切块(500/50) → bge-large-zh 向量化
(1024 维) → 写入 Qdrant(HNSW/Cosine) → 持久化 vectors.npz + index_meta.json。
"""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "研发" / "src"))

from mvp_rag.chunker import MDChunker  # noqa: E402
from mvp_rag.config import Config  # noqa: E402
from mvp_rag.embedder import build_embedder  # noqa: E402
from mvp_rag.loader import MarkdownLoader  # noqa: E402
from mvp_rag.vector_store import QdrantStore  # noqa: E402


class IndexBuilder:
    """索引构建职责：持有嵌入后端与重建策略，完成文档到向量库的离线流程。"""

    def __init__(self, backend: str, force: bool = False):
        self.backend = backend
        self.force = force

    def build(self) -> dict:
        Config.ensure_dirs()
        if Config.INDEX_NPZ.exists() and not self.force:
            print(f"[skip] 索引已存在：{Config.INDEX_NPZ}（加 --force 重建）")
            return json.loads(Config.INDEX_META.read_text(encoding="utf-8")) if Config.INDEX_META.exists() else {}
    
        t0 = time.perf_counter()
        docs = MarkdownLoader(Config.KB_DIR).load_all()
        chunker = MDChunker()
        chunks = chunker.split_documents(docs)
        print(f"[load] 文档 {len(docs)} 篇，切片 {len(chunks)} 个")
    
        embedder = build_embedder(self.backend)
        t1 = time.perf_counter()
        vectors = embedder.encode([c.text for c in chunks], is_query=False)
        t2 = time.perf_counter()
        print(f"[embed] {len(chunks)} 片 × {Config.EMBED_DIM} 维，耗时 {t2 - t1:.1f}s，后端 {embedder.name}")
    
        store = QdrantStore()
        store.ensure_collection(recreate=True)
        ids = list(range(len(chunks)))
        payloads = [
            {
                "chunk_id": c.chunk_id,
                "doc_id": c.doc_id,
                "section": c.section,
                "text": c.text,
                "start": c.start,
                "length": c.length,
            }
            for c in chunks
        ]
        store.upsert(ids, vectors, payloads)
    
        meta = {
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "embed_backend": embedder.name,
            "embed_model": Config.EMBED_MODEL,
            "embed_dim": Config.EMBED_DIM,
            "chunk_size": Config.CHUNK_SIZE,
            "chunk_overlap": Config.CHUNK_OVERLAP,
            "documents": len(docs),
            "chunks": len(chunks),
            "docs": [d.doc_id for d in docs],
            "build_seconds": round(time.perf_counter() - t0, 2),
        }
        store.save(Config.INDEX_NPZ, Config.INDEX_META, meta)
        print(f"[save] 向量库已持久化：{Config.INDEX_NPZ}（{len(chunks)} 点）")
        print(f"[done] 总耗时 {meta['build_seconds']}s")
        return meta

def main() -> None:
    parser = argparse.ArgumentParser(description="构建 MVP 向量索引")
    parser.add_argument("--backend", default=Config.EMBED_BACKEND, choices=["bge", "hash"])
    parser.add_argument("--force", action="store_true", help="强制重建")
    args = parser.parse_args()
    IndexBuilder(args.backend, force=args.force).build()


if __name__ == "__main__":
    main()
