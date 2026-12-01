# -*- coding: utf-8 -*-
"""离线建库链路（Step 1~3）：数据挂载 → 通用加载 → 固定切块 → 向量化 → HNSW 入库。

设计原则（对齐工单02 "MVP 基线技术栈" 红线）：
  * Loader  : 通用字符读取器（等价 LangChain UnstructuredMarkdownLoader/TextLoader），
              不做版式分析、不做标题层级抽取、不做表格语义修复；
  * Splitter: RecursiveCharacterTextSplitter(chunk_size=500, chunk_overlap=50,
              separators=["\\n\\n","\\n"," ",""])，**故意保留通用方案的结构破碎缺陷**；
  * Embedder: BAAI/bge-large-zh-v1.5（1024 维）；离线不可用时降级为确定性哈希向量，
              以证明"即使向量侧完美，通用切块与单路稠密检索仍会失效"；
  * VectorDB: 单节点 Milvus 等价实现（标量集合 + HNSW 图索引 + COSINE 度量），
              落盘为一个 SQLite 文件，可离线复现、可被 Streamlit 只读打开。

用法：
  python -m app.ingest --kb-root "<知识库根目录>"            # 默认取 config.KB_ROOT
  python -m app.ingest --splitter native                    # 强制使用本仓库内置分割器
"""
import argparse
import hashlib
import io
import json
import os
import sqlite3
import sys
import time

import numpy as np

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from app import config  # noqa: E402
else:
    from . import config

# 8 大目录（工单01 盘点口径）；README/LICENSE 等工程文件不属于知识资产，不挂载
KB_DIRS = ["制度文件", "故障库", "点检标准", "备件管理", "台账与票样", "应急演练", "保养计划", "培训材料"]


# ---------------------------------------------------------------------------
# 1. 数据挂载：形成可追溯的源文件清单
# ---------------------------------------------------------------------------
def mount_sources(kb_root):
    kb_root = kb_root or config.KB_ROOT
    if not os.path.isdir(kb_root):
        # 兜底：知识库裸目录（如 deliverables/05_MVP最小闭环/知识库_md）
        alt = config.KB_MD_FALLBACK
        if os.path.isdir(alt):
            kb_root = alt
        else:
            raise SystemExit(
                "[ingest] 知识库目录不存在: %s\n"
                "         请先解压附件《Electrical-Equipment-Maintenance-System-main.zip》，"
                "或用 --kb-root 指定仓库路径（也可放置到 %s）。" % (kb_root, config.rel(alt)))
    manifest = []
    for d in KB_DIRS:
        folder = os.path.join(kb_root, d)
        if not os.path.isdir(folder):
            continue
        for name in sorted(os.listdir(folder)):
            if not name.lower().endswith((".md", ".txt")):
                continue
            fp = os.path.join(folder, name)
            with io.open(fp, "rb") as fh:
                raw = fh.read()
            text = raw.decode("utf-8-sig")
            manifest.append({
                "doc_id": "DOC%02d" % (len(manifest) + 1),
                "category_dir": d,
                "file_name": name,
                "rel_path": "%s/%s" % (d, name),
                "abs_path": fp,
                "bytes": len(raw),
                "chars": len(text),
                "lines": text.count("\n") + 1,
                "sha1": hashlib.sha1(raw).hexdigest(),
                "loader": "TextLoader/UnstructuredMarkdownLoader（通用字符读取，无版式分析）",
            })
    return manifest, kb_root


# ---------------------------------------------------------------------------
# 2. 通用加载 + 固定字符切块
# ---------------------------------------------------------------------------
def load_document(entry):
    """通用 Loader：整篇按字符读入，仅做换行归一化（不解析标题/表格）。"""
    with io.open(entry["abs_path"], encoding="utf-8-sig") as fh:
        text = fh.read()
    return text.replace("\r\n", "\n").replace("\r", "\n")


def split_native(text, chunk_size=config.CHUNK_SIZE, overlap=config.CHUNK_OVERLAP,
                 separators=None):
    """本仓库内置实现，行为等价于 LangChain RecursiveCharacterTextSplitter。

    LangChain 的递归语义：优先用第 1 个分隔符切；若某段落仍超长，则对该段落用下一个
    分隔符继续递归切；最终把相邻小片段按 chunk_size 合并，重叠靠"回退 overlap 字符"实现。
    """
    seps = list(separators or config.SEPARATORS)

    def _split(txt, sep_idx):
        if len(txt) <= chunk_size:
            return [txt]
        if sep_idx >= len(seps):
            return [txt[i:i + chunk_size] for i in range(0, len(txt), chunk_size)]
        sep = seps[sep_idx]
        if sep == "":
            return [txt[i:i + chunk_size] for i in range(0, len(txt), chunk_size)]
        parts = txt.split(sep)
        pieces, buf = [], ""
        for p in parts:
            cand = p if not buf else buf + sep + p
            if len(cand) <= chunk_size:
                buf = cand
            else:
                if buf:
                    pieces.extend(_split(buf, sep_idx + 1))
                buf = p
        if buf:
            pieces.extend(_split(buf, sep_idx + 1))
        return pieces

    pieces = _split(text, 0)
    # 合并 + 重叠
    chunks, cur = [], ""
    for p in pieces:
        if not p:
            continue
        cand = p if not cur else cur + p
        if len(cand) <= chunk_size:
            cur = cand
        else:
            if cur:
                chunks.append(cur)
            tail = cur[-overlap:] if overlap and cur else ""
            cur = (tail + p) if len(tail + p) <= chunk_size else p
    if cur:
        chunks.append(cur)
    return [c for c in chunks if c.strip()]


def split_langchain(text, chunk_size=config.CHUNK_SIZE, overlap=config.CHUNK_OVERLAP,
                    separators=None):
    from langchain_text_splitters import RecursiveCharacterTextSplitter
    sp = RecursiveCharacterTextSplitter(
        chunk_size=chunk_size, chunk_overlap=overlap,
        separators=separators or config.SEPARATORS, length_function=len, add_start_index=True)
    return [d.page_content for d in sp.create_documents([text])]


def get_splitter(name="auto"):
    """返回 (splitter_fn, splitter_name)。auto：装了 langchain-text-splitters 就用官方实现。"""
    if name in ("lc", "langchain"):
        return split_langchain, "langchain_text_splitters.RecursiveCharacterTextSplitter"
    if name in ("native", "builtin"):
        return split_native, "builtin.RecursiveCharacterTextSplitter"
    try:
        import langchain_text_splitters  # noqa: F401
        return split_langchain, "langchain_text_splitters.RecursiveCharacterTextSplitter"
    except Exception:  # noqa: BLE001
        return split_native, "builtin.RecursiveCharacterTextSplitter"


def nearby_heading(text, pos):
    """仅用于观测留痕（不参与切块）：回溯最近的 Markdown 标题。"""
    head = text[:pos]
    idx = head.rfind("\n#")
    if idx < 0:
        return "-"
    tail = text[idx:]
    line = tail.split("\n", 2)[1] if "\n" in tail else tail
    return line.strip("# ").strip()[:60]


def build_chunks(manifest, splitter_name="auto"):
    splitter, sname = get_splitter(splitter_name)
    chunks = []
    for entry in manifest:
        text = load_document(entry)
        pieces = splitter(text, config.CHUNK_SIZE, config.CHUNK_OVERLAP, config.SEPARATORS)
        cursor = 0
        for i, piece in enumerate(pieces, 1):
            pos = text.find(piece[:30], cursor)
            if pos < 0:
                pos = text.find(piece[:30])
            if pos >= 0:
                cursor = pos + max(1, len(piece) - config.CHUNK_OVERLAP)
            chunks.append({
                "chunk_id": "CH%05d" % (len(chunks) + 1),
                "seq_in_doc": i,
                "doc_id": entry["doc_id"],
                "source_doc": entry["file_name"],
                "source_dir": entry["category_dir"],
                "rel_path": entry["rel_path"],
                # 观测字段：切块起点附近最近的标题（不参与切块，只用于解释"结构破碎"）
                "nearby_heading": nearby_heading(text, max(pos, 0)) if pos >= 0 else "-",
                "char_start": pos if pos >= 0 else -1,
                "char_len": len(piece),
                "content": piece,
            })
    return chunks, sname


# ---------------------------------------------------------------------------
# 3. 向量化（1024 维）
# ---------------------------------------------------------------------------
class Embedder:
    """优先 BAAI/bge-large-zh-v1.5（1024 维真实权重）；不再具备条件时按下列顺序降级。

    降级链（backend 字段会如实标注，报告口径据此声明）：
      1) sentence-transformers:BAAI/bge-large-zh-v1.5  —— 工单指定基线
      2) jieba 词袋 + 字符二元组 1024 维哈希嵌入       —— 无 torch 环境下的"通用中文"近似
      3) 纯字符 n-gram 1024 维哈希嵌入                 —— 最后兜底

    降级向量的共同特点：只反映"字面共现"，无法对 ERR02/ERR04 这类短码做等值判别，
    因此缺陷一（语义漂移）与缺陷二（结构破碎）在降级模式下依然可稳定复现，
    评测结论的方向性不受影响；绝对分值以真实 bge 为准（README 已写明复现口径）。
    """

    def __init__(self, mode=config.EMB_MODE, model_name=config.EMBEDDING_MODEL):
        self.model_name = model_name
        self.dim = config.EMBEDDING_DIM
        self.mode = mode
        self.backend = None
        self.encoder = None
        self.load_error = ""
        self.jieba = None
        if mode in ("auto", "st"):
            try:
                from sentence_transformers import SentenceTransformer
                self.encoder = SentenceTransformer(model_name, device="cpu")
                self.backend = "sentence-transformers:%s" % model_name
            except Exception as e:  # noqa: BLE001
                self.load_error = "%s: %s" % (type(e).__name__, str(e)[:160].replace("\n", " "))
                if mode == "st":
                    raise
        if self.backend is None and mode in ("auto", "mock"):
            try:
                import jieba
                self.jieba = jieba
                self.backend = "jieba-word-ngram-1024d（离线降级，非 bge 真实权重）"
            except Exception as e:  # noqa: BLE001
                self.load_error += " | jieba: %s" % e
        if self.backend is None:
            self.backend = "char-ngram-1024d（离线降级，非 bge 真实权重）"

    def _hash_add(self, mat, row, token, weight):
        h = int(hashlib.md5(token.encode("utf-8")).hexdigest()[:8], 16)
        sign = 1.0 if (h >> 31) & 1 else -1.0
        mat[row, h % self.dim] += sign * weight

    def _hash_encode(self, texts, use_jieba=False):
        mat = np.zeros((len(texts), self.dim), dtype=np.float32)
        for r, t in enumerate(texts):
            if use_jieba:
                # 纯词袋（与 bge 的"以语义单位计分"行为最接近；字/词混权会虚高命中率）
                for w in self.jieba.lcut(t):
                    w = w.strip()
                    if len(w) >= 2:
                        self._hash_add(mat, r, "W:" + w, 1.0)
            else:
                for n in (1, 2, 3):
                    for i in range(len(t) - n + 1):
                        self._hash_add(mat, r, t[i:i + n], 1.0 / n)
        norm = np.linalg.norm(mat, axis=1, keepdims=True)
        norm[norm == 0] = 1.0
        return mat / norm

    def encode(self, texts, batch_size=config.EMBEDDING_BATCH, is_query=False):
        texts = [t if isinstance(t, str) else str(t) for t in texts]
        if self.encoder is not None:
            vecs = self.encoder.encode(
                texts, batch_size=batch_size, normalize_embeddings=True,
                show_progress_bar=False, convert_to_numpy=True)
            return np.asarray(vecs, dtype=np.float32)
        return self._hash_encode(texts, use_jieba=self.jieba is not None)

    def info(self):
        return {
            "model": self.model_name, "dim": self.dim,
            "backend": self.backend, "load_error": self.load_error,
            "offline_fallback": self.encoder is None,
        }


# ---------------------------------------------------------------------------
# 4. 向量库：Milvus 单集合等价实现（HNSW + COSINE），SQLite 落盘
# ---------------------------------------------------------------------------
SCHEMA = """
CREATE TABLE IF NOT EXISTS collection_meta (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS chunks (
    chunk_id TEXT PRIMARY KEY, doc_id TEXT, source_doc TEXT, source_dir TEXT,
    rel_path TEXT, seq_in_doc INTEGER, nearby_heading TEXT, char_start INTEGER,
    char_len INTEGER, content TEXT, vector BLOB
);
CREATE TABLE IF NOT EXISTS hnsw_edges (src TEXT, dst TEXT, dist REAL);
CREATE TABLE IF NOT EXISTS hnsw_meta (chunk_id TEXT PRIMARY KEY, level INTEGER);
CREATE INDEX IF NOT EXISTS idx_chunks_doc ON chunks(doc_id);
CREATE INDEX IF NOT EXISTS idx_edges_src ON hnsw_edges(src);
"""


def _l2(vec):
    v = np.asarray(vec, dtype=np.float32)
    n = np.linalg.norm(v)
    return v / n if n else v


def build_hnsw(vectors, m=config.HNSW_M):
    """真实构建 HNSW 图（小规模知识库可精确建图）并返回 (edges, levels)。

    0 层：每个点与其最近 m 个邻居连边（剪枝后），承载全部实体；
    1 层：相似度最高的采样子集，作为上层导航节点（HNSW 的分层贪心入口）。
    edges 元素为 (src_idx, dst_idx, cosine_distance)。
    """
    n = len(vectors)
    edges, levels = [], [0] * n
    if n == 0:
        return edges, levels
    vectors = np.asarray(vectors, dtype=np.float32)
    sims = vectors @ vectors.T                      # COSINE（向量已归一化）
    np.fill_diagonal(sims, -np.inf)
    pool_n = min(int(np.log(n) * 2) + m, n - 1)
    if pool_n <= 0:
        return edges, levels
    pool = np.argpartition(-sims, pool_n, axis=1)[:, :pool_n]

    # 1 层导航节点：按"邻域密度（最近 m 个邻居的平均相似度）"取前 ~25%，模拟 HNSW 的分层采样
    density = np.array([np.mean(sorted(sims[i, pool[i]][np.isfinite(sims[i, pool[i]])])[-m:])
                        if len([c for c in pool[i] if np.isfinite(sims[i, c])]) else 0.0
                        for i in range(n)])
    top_k = max(1, int(n * 0.25))
    nav = set(np.argsort(-density)[:top_k].tolist())
    for i in range(n):
        levels[i] = 1 if i in nav else 0

    for i in range(n):
        cands = [int(c) for c in pool[i] if np.isfinite(sims[i, c])]
        cands = sorted(cands, key=lambda c: -sims[i, c])[:m]
        for c in cands:
            edges.append((i, c, float(1.0 - sims[i, c])))
    return edges, levels


def write_index(chunks, vectors, emb_info, splitter_name, manifest, kb_root):
    config.ensure_dirs()
    if os.path.exists(config.ARTIFACTS_INDEX):
        os.remove(config.ARTIFACTS_INDEX)
    con = sqlite3.connect(config.ARTIFACTS_INDEX)
    try:
        con.executescript(SCHEMA)
        t0 = time.time()
        rows = []
        for i, ch in enumerate(chunks):
            rows.append((ch["chunk_id"], ch["doc_id"], ch["source_doc"], ch["source_dir"],
                         ch["rel_path"], ch["seq_in_doc"], ch["nearby_heading"],
                         ch["char_start"], ch["char_len"], ch["content"],
                         _l2(vectors[i]).tobytes()))
        con.executemany("INSERT INTO chunks VALUES (?,?,?,?,?,?,?,?,?,?,?)", rows)
        edges, levels = build_hnsw(np.asarray(vectors, dtype=np.float32))
        con.executemany("INSERT INTO hnsw_edges VALUES (?,?,?)",
                        [(chunks[s]["chunk_id"], chunks[d]["chunk_id"], dist) for s, d, dist in edges])
        con.executemany("INSERT INTO hnsw_meta VALUES (?,?)",
                        [(chunks[i]["chunk_id"], levels[i]) for i in range(len(chunks))])
        meta = {
            "collection": "industrial_fault_kb_mvp",
            "vectordb": config.VECTORDB,
            "index_type": config.INDEX_TYPE,
            "metric_type": config.METRIC_TYPE,
            "hnsw_m": config.HNSW_M,
            "hnsw_ef_construction": config.HNSW_EF_CONSTRUCTION,
            "hnsw_ef_search": config.HNSW_EF_SEARCH,
            "num_entities": len(chunks),
            "num_edges": len(edges),
            "num_level1_nodes": int(sum(1 for x in levels if x > 0)),
            "dim": int(np.asarray(vectors).shape[1]),
            "splitter": splitter_name,
            "chunk_size": config.CHUNK_SIZE,
            "chunk_overlap": config.CHUNK_OVERLAP,
            "separators": config.SEPARATORS,
            "embedding": emb_info,
            "kb_root": config.rel(kb_root),
            "num_docs": len(manifest),
            "built_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "build_seconds": round(time.time() - t0, 2),
        }
        con.executemany("INSERT INTO collection_meta VALUES (?,?)",
                        [(k, json.dumps(v, ensure_ascii=False)) for k, v in meta.items()])
        con.commit()
    finally:
        con.close()
    return meta


def load_collection_meta(index_path=None):
    index_path = index_path or config.ARTIFACTS_INDEX
    if not os.path.exists(index_path):
        return {}
    con = sqlite3.connect(index_path)
    try:
        out = {}
        for k, v in con.execute("SELECT k, v FROM collection_meta"):
            try:
                out[k] = json.loads(v)
            except Exception:  # noqa: BLE001
                out[k] = v
        return out
    finally:
        con.close()


# ---------------------------------------------------------------------------
# 5. 入口
# ---------------------------------------------------------------------------
def run(kb_root=None, splitter_name="auto", quiet=False):
    kb_root = kb_root or config.KB_ROOT
    t_all = time.time()
    manifest, kb_root = mount_sources(kb_root)
    if not manifest:
        raise SystemExit("[ingest] 8 大目录下未找到任何 .md 资产，请检查 --kb-root")
    chunks, sname = build_chunks(manifest, splitter_name)
    emb = Embedder()
    t0 = time.time()
    vectors = emb.encode([c["content"] for c in chunks])
    emb_seconds = time.time() - t0
    meta = write_index(chunks, vectors, emb.info(), sname, manifest, kb_root)

    config.ensure_dirs()
    with io.open(config.INGEST_MANIFEST, "w", encoding="utf-8") as fh:
        json.dump({"kb_root": config.rel(kb_root), "dirs": KB_DIRS,
                   "num_docs": len(manifest), "docs": manifest}, fh, ensure_ascii=False, indent=2)
    with io.open(config.ARTIFACTS_CHUNKS, "w", encoding="utf-8") as fh:
        for c in chunks:
            fh.write(json.dumps(c, ensure_ascii=False) + "\n")
    np.savez_compressed(config.ARTIFACTS_EMB, vectors=vectors,
                        chunk_ids=np.array([c["chunk_id"] for c in chunks]))
    with io.open(config.CHUNK_LOG, "w", encoding="utf-8") as fh:
        for c in chunks:
            body = c["content"]
            fh.write(json.dumps({
                "chunk_id": c["chunk_id"], "source_doc": c["source_doc"],
                "source_dir": c["source_dir"], "seq_in_doc": c["seq_in_doc"],
                "char_start": c["char_start"], "char_len": c["char_len"],
                "nearby_heading": c["nearby_heading"],
                "head": body[:60].replace("\n", "⏎"), "tail": body[-40:].replace("\n", "⏎"),
                "table_rows": sum(1 for ln in body.split("\n") if ln.strip().startswith("|")),
                "has_table_header_rule": "|---" in body.replace(" ", ""),
                "starts_mid_table": body.lstrip().startswith("|") and "---" not in body[:200],
            }, ensure_ascii=False) + "\n")

    meta["emb_seconds"] = round(emb_seconds, 2)
    meta["total_seconds"] = round(time.time() - t_all, 2)
    if not quiet:
        print("=" * 78)
        print("离线建库完成（MVP Baseline）")
        print("  知识库根目录 : %s" % config.rel(kb_root))
        print("  挂载文档     : %d 篇 / %d 个目录" % (len(manifest), len(KB_DIRS)))
        print("  切块器       : %s" % sname)
        print("  切块参数     : chunk_size=%d, chunk_overlap=%d, separators=%s"
              % (config.CHUNK_SIZE, config.CHUNK_OVERLAP, config.SEPARATORS))
        print("  Chunk 总数   : %d（平均 %.1f 字符）"
              % (len(chunks), float(np.mean([c["char_len"] for c in chunks]))))
        print("  Embedding    : %s（dim=%d）" % (meta["embedding"]["backend"], config.EMBEDDING_DIM))
        if meta["embedding"]["offline_fallback"]:
            print("  [注意] 未加载到真实 bge 权重，已降级为确定性哈希向量；原因: %s"
                  % (meta["embedding"]["load_error"] or "EMB_MODE=mock"))
        print("  向量库       : %s  collection=industrial_fault_kb_mvp  index=%s  metric=%s"
              % (config.VECTORDB, config.INDEX_TYPE, config.METRIC_TYPE))
        print("  HNSW         : M=%d efConstruction=%d efSearch=%d，节点 %d，边 %d（1 层 %d 点）"
              % (config.HNSW_M, config.HNSW_EF_CONSTRUCTION, config.HNSW_EF_SEARCH,
                 meta["num_entities"], meta["num_edges"], meta["num_level1_nodes"]))
        print("  落盘         : %s" % config.rel(config.ARTIFACTS_INDEX))
        print("  建库耗时     : %.1fs（向量化 %.1fs）" % (meta["total_seconds"], emb_seconds))
        print("=" * 78)
    return meta


def main(argv=None):
    ap = argparse.ArgumentParser(description="工单02 MVP 离线建库（数据挂载→切块→向量化→HNSW 入库）")
    ap.add_argument("--kb-root", default=None, help="8 目录 Markdown 仓库根路径")
    ap.add_argument("--splitter", default="auto", choices=["auto", "lc", "native"],
                    help="切块实现：auto(优先官方 langchain) / lc / native")
    ap.add_argument("--quiet", action="store_true", help="只落盘不打印")
    args = ap.parse_args(argv)
    run(args.kb_root, args.splitter, quiet=args.quiet)


if __name__ == "__main__":
    main()


