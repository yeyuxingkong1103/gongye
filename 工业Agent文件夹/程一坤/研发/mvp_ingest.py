# -*- coding: utf-8 -*-
"""MVP 离线建库管线（数据挂载→通用加载→固定切块→向量化→入库）

复现业内常见 Baseline 架构，故意保留通用方案的缺陷（不做版面分析与语义感知），
供后续后续优化阶段对照修复。产物落盘到 研发/mvp_index/：
  vectors.npy —— 全部 Chunk 的向量矩阵
  chunks.jsonl —— 每个 Chunk 的元数据（源文档/偏移/字符长度/正文）
  index.meta.json—— 模型口径与维度记录（可追溯）
"""
import json
import os
import re
import sys
import hashlib
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))) # 支持直接运行
from mvp_config import (KB_ROOT, INDEX_DIR, CHUNK_SIZE, CHUNK_OVERLAP,
                        EMBED_PRIMARY, EMBED_FALLBACK, ensure_dirs)


def load_markdown_files(kb_root):
    """步骤1 数据挂载：遍历 8 大目录，收集全部 .md 源文件清单（可追溯）"""
    docs = []
    for root, _dirs, files in os.walk(kb_root):
        for f in sorted(files):
            if f.lower().endswith(".md"):
                path = os.path.join(root, f)
                rel = os.path.relpath(path, kb_root).replace("\\", "/")
                text = open(path, encoding="utf-8").read()
                docs.append({"doc": rel, "text": text, "chars": len(text)})
    # 按"目录/文件"排序，保证建库顺序可复现
    docs.sort(key=lambda d: d["doc"])
    return docs


def fixed_split(text, chunk_size=CHUNK_SIZE, overlap=CHUNK_OVERLAP):
    """步骤2 通用固定切块：RecursiveCharacterTextSplitter 的最小等价实现。

    按 separators 递归切分，块间重叠 overlap 字符；不做任何表格/标题感知——
    这正是要求保留的"缺陷二：表格切碎"复现点。
    """
    seps = ["\n\n", "\n", " ", ""]
    # 递归切分：找到第一个能产生 <=chunk_size 片段的分隔符
    def _split(t, seps):
        if len(t) <= chunk_size:
            return [t]
        sep = seps[0] if seps else ""
        if sep == "":
            # 无分隔符可依：硬切并保留 overlap
            out = []
            step = chunk_size - overlap
            for i in range(0, len(t), step):
                out.append(t[i:i + chunk_size])
                if i + chunk_size >= len(t):
                    break
            return out
        parts = t.split(sep)
        chunks, buf = [], ""
        for p in parts:
            cand = (buf + sep + p) if buf else p
            if len(cand) <= chunk_size:
                buf = cand # 继续攒块
            else:
                if buf:
                    chunks.append(buf) # 攒满先落块
                if len(p) <= chunk_size:
                    # 新块带上上一块尾部 overlap，模拟 overlap 语义
                    buf = chunks[-1][-overlap:] + sep + p if chunks else p
                else:
                    chunks.extend(_split(p, seps[1:])) # 单段超长则降级分隔符
                    buf = ""
        if buf:
            chunks.append(buf)
        return [c for c in chunks if c.strip()]

    return _split(text, seps)


class Embedder:
    """步骤3 向量化：三级降级（bge-large → 缓存 bge-small → n-gram 哈希兜底）"""

    def __init__(self):
        self.model_name, self.dim, self.mode = None, None, None
        self._st_model = None
        self._try_sentence_transformers()

    def _try_sentence_transformers(self):
        """尝试加载 sentence-transformers 模型（首选 1024 维，降级用本机缓存）

        离线优先：默认 HF_HUB_OFFLINE=1 只加载本机缓存，避免现场拉取 1.3GB 大模型；
        需要真·bge-large 时设置环境变量 MVP_ALLOW_DOWNLOAD=1 允许联网下载。
        """
        offline = os.environ.get("MVP_ALLOW_DOWNLOAD", "") != "1"
        if offline:
            os.environ["HF_HUB_OFFLINE"] = "1" # 快速失败，不触发联网下载
        try:
            from sentence_transformers import SentenceTransformer
            for name in (EMBED_PRIMARY, EMBED_FALLBACK):
                try:
                    self._st_model = SentenceTransformer(name) # 本地缓存缺失会触发下载
                    self.model_name, self.dim, self.mode = name, self._st_model.get_sentence_embedding_dimension(), "st"
                    return
                except Exception as e: # 无缓存/无网络 → 试下一个
                    print(f" [embed] {name} 加载失败: {e}")
        except ImportError as e:
            print(f" [embed] sentence-transformers 不可用: {e}")

    def encode(self, texts, batch_size=32):
        """批量向量化：返回 (N, dim) 的 float32 矩阵；兜底走 n-gram 哈希"""
        if self.mode == "st":
            vecs = self._st_model.encode(texts, batch_size=batch_size,
                                         show_progress_bar=False, normalize_embeddings=True)
            return np.asarray(vecs, dtype="float32")
        # ---- 兜底：字符 2-gram 哈希到 512 维，L2 归一化（可复现的离线基线） ----
        self.model_name, self.dim, self.mode = "char-ngram-hash", 512, "hash"
        out = np.zeros((len(texts), self.dim), dtype="float32")
        for i, t in enumerate(texts):
            for j in range(len(t) - 1):
                h = int(hashlib.md5(t[j:j + 2].encode()).hexdigest()[:8], 16) % self.dim
                out[i, h] += 1.0
            n = np.linalg.norm(out[i])
            out[i] /= (n or 1.0)
        return out


def main():
    ensure_dirs()
    print("== MVP 离线建库开始 ==")

    # ---- 步骤1：数据挂载（形成可追溯的源文件清单） ----
    docs = load_markdown_files(KB_ROOT)
    print(f"[1] 挂载 {len(docs)} 份 Markdown，"
          f"共 {sum(d['chars'] for d in docs)} 字符：")
    for d in docs:
        print(f" - {d['doc']} ({d['chars']} chars)")

    # ---- 步骤2：固定切块（chunk_size=500, overlap=50） ----
    chunks = []
    for d in docs:
        pieces = fixed_split(d["text"])
        for k, piece in enumerate(pieces):
            chunks.append({"chunk_id": len(chunks), "doc": d["doc"],
                           "offset": k, "chars": len(piece), "text": piece})
    print(f"[2] 切块完成：{len(chunks)} 个 Chunk（size={CHUNK_SIZE}, overlap={CHUNK_OVERLAP}）")

    # ---- 步骤3：向量化（1024 维目标口径，降级自动记录实际维度） ----
    emb = Embedder()
    print(f"[3] 嵌入模型: {emb.model_name} (dim={emb.dim}, mode={emb.mode})")
    vecs = emb.encode([c["text"] for c in chunks])
    print(f" 向量矩阵: {vecs.shape}")

    # ---- 步骤4：入库落盘（单机 numpy 余弦索引；生产环境为 Milvus HNSW） ----
    np.save(os.path.join(INDEX_DIR, "vectors.npy"), vecs)
    with open(os.path.join(INDEX_DIR, "chunks.jsonl"), "w", encoding="utf-8") as f:
        for c in chunks:
            f.write(json.dumps(c, ensure_ascii=False) + "\n")
    meta = {"model": emb.model_name, "dim": int(emb.dim), "mode": emb.mode,
            "chunk_size": CHUNK_SIZE, "chunk_overlap": CHUNK_OVERLAP,
            "num_chunks": len(chunks), "num_docs": len(docs),
            "top_k": 3, "metric": "cosine", "index_type": "flat_numpy (MVP) / HNSW (生产口径)"}
    with open(os.path.join(INDEX_DIR, "index.meta.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    print(f"[4] 建库完成 → {INDEX_DIR}")
    return meta


if __name__ == "__main__":
    main()
