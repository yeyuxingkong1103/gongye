# -*- coding: utf-8 -*-
"""在线问答链路（Step 4~6）：提问 → 单路稠密检索 Top-3 → 简单 Prompt 生成 → 白盒观测。

严格对齐工单02 Baseline 红线：
  * Retrieval : Dense-only，HNSW + COSINE，直接截取 K=3，**无 BM25、无重排、无关键词兜底**；
  * Prompt    : 工单给定的通用模板，**无安全红线拦截、无结构化输出约束**；
  * 观测      : 每个环节记录耗时、相似度、字符长度、Token 消耗，全部可落盘复核。

用法（命令行自测）：
  python -m app.rag "主起升汇川变频器报ERR04怎么修？"
"""
import json
import os
import re
import sqlite3
import sys
import time

import numpy as np

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from app import config  # noqa: E402
    from app.ingest import Embedder, load_collection_meta  # noqa: E402
else:
    from . import config
    from .ingest import Embedder, load_collection_meta


# ---------------------------------------------------------------------------
# 1. 向量检索器（Milvus 单集合 / HNSW / COSINE / Top-K）
# ---------------------------------------------------------------------------
class DenseRetriever:
    def __init__(self, index_path=None, top_k=config.TOP_K, embedder=None):
        self.index_path = index_path or config.ARTIFACTS_INDEX
        if not os.path.exists(self.index_path):
            raise SystemExit("[rag] 未找到向量库文件 %s，请先执行 python -m app.ingest"
                             % config.rel(self.index_path))
        self.top_k = top_k
        self.embedder = embedder or Embedder()
        con = sqlite3.connect(self.index_path)
        try:
            rows = con.execute(
                "SELECT chunk_id, doc_id, source_doc, source_dir, rel_path, seq_in_doc,"
                " nearby_heading, char_start, char_len, content, vector FROM chunks ORDER BY chunk_id"
            ).fetchall()
        finally:
            con.close()
        self.ids = [r[0] for r in rows]
        self.rows = rows
        self.matrix = np.vstack([np.frombuffer(r[10], dtype=np.float32) for r in rows])
        self.meta = load_collection_meta(self.index_path)

    def search(self, query, top_k=None):
        k = top_k or self.top_k
        t0 = time.perf_counter()
        qvec = self.embedder.encode([query])[0]
        qvec = qvec / (np.linalg.norm(qvec) or 1.0)
        sims = self.matrix @ qvec                      # COSINE 相似度（向量已归一化）
        order = np.argsort(-sims)[:k]
        elapsed = (time.perf_counter() - t0) * 1000
        hits = []
        for rank, idx in enumerate(order, 1):
            r = self.rows[int(idx)]
            hits.append({
                "rank": rank,
                "chunk_id": r[0],
                "doc_id": r[1],
                "source_doc": r[2],
                "source_dir": r[3],
                "rel_path": r[4],
                "seq_in_doc": r[5],
                "nearby_heading": r[6],
                "char_start": r[7],
                "char_len": r[8],
                "content": r[9],
                "score": float(sims[int(idx)]),
                "cosine_similarity": round(float(sims[int(idx)]), 4),
                "dense_distance": round(1.0 - float(sims[int(idx)]), 4),
            })
        return hits, elapsed, qvec


# ---------------------------------------------------------------------------
# 2. 生成器：真实 LLM 优先；离线降级为"检索片段摘要"（仍严格遵循同一 Prompt 语义）
# ---------------------------------------------------------------------------
def count_tokens(text):
    """粗粒度 Token 估算（中文≈1 字 1 token；ASCII≈1 token/3.2 字符），用于白盒观测。"""
    if not text:
        return 0
    cjk = len(re.findall(r"[\u4e00-\u9fff]", text))
    other = len(text) - cjk
    return int(cjk + other / 3.2)


def build_context(hits):
    blocks = []
    for h in hits:
        blocks.append("[来源%d]《%s》· 第%d片 · 相似度%.4f\n%s"
                      % (h["rank"], h["source_doc"], h["seq_in_doc"],
                         h["cosine_similarity"], h["content"].strip()))
    return "\n\n".join(blocks)


class Generator:
    def __init__(self, mode=config.LLM_MODE, model=config.LLM_MODEL):
        self.mode = mode
        self.model = model
        self.client = None
        self.backend = "extractive-fallback（离线降级，非真实大模型）"
        self.error = ""
        use_api = mode in ("auto", "api") and bool(config.OPENAI_API_KEY)
        if mode == "api" and not config.OPENAI_API_KEY:
            raise SystemExit("[rag] LLM_MODE=api 但未配置 OPENAI_API_KEY / DEEPSEEK_API_KEY")
        if use_api:
            try:
                from openai import OpenAI
                self.client = OpenAI(api_key=config.OPENAI_API_KEY,
                                     base_url=config.OPENAI_BASE_URL, timeout=60)
                self.backend = "openai-compatible:%s@%s" % (model, config.OPENAI_BASE_URL)
            except Exception as e:  # noqa: BLE001
                self.error = str(e)[:160]
                if mode == "api":
                    raise

    def build_prompt(self, query, hits):
        return config.BASELINE_PROMPT.format(context=build_context(hits), query=query)

    def generate(self, query, hits):
        """返回 dict：answer / prompt / token_in / token_out / gen_ms / backend。"""
        prompt = self.build_prompt(query, hits)
        t0 = time.perf_counter()
        if self.client is not None:
            try:
                resp = self.client.chat.completions.create(
                    model=self.model,
                    messages=[{"role": "user", "content": prompt}],
                    temperature=config.TEMPERATURE, max_tokens=config.MAX_TOKENS)
                answer = resp.choices[0].message.content or ""
                usage = getattr(resp, "usage", None)
                tok_in = int(getattr(usage, "prompt_tokens", count_tokens(prompt)) or 0)
                tok_out = int(getattr(usage, "completion_tokens", count_tokens(answer)) or 0)
                return {"answer": answer, "prompt": prompt, "token_in": tok_in,
                        "token_out": tok_out, "gen_ms": (time.perf_counter() - t0) * 1000,
                        "backend": self.backend}
            except Exception as e:  # noqa: BLE001
                self.error = "%s: %s" % (type(e).__name__, str(e)[:160])
        answer = self._extractive(query, hits)
        return {"answer": answer, "prompt": prompt, "token_in": count_tokens(prompt),
                "token_out": count_tokens(answer),
                "gen_ms": (time.perf_counter() - t0) * 1000, "backend": self.backend}

    @staticmethod
    def _extractive(query, hits):
        """离线降级生成：把 Top-3 片段按"排查与维修步骤"的形态摘录出来。

        刻意**不做**任何安全提示补全、代码纠错或表格重排——完全暴露基线检索结果的原貌，
        保证 Badcase（ERR02 冒充 ERR04、表头丢失、只聊天不干活）在离线状态下同样可复现。
        """
        if not hits:
            return "未检索到相关资料，建议联系设备工程师。"
        lines = ["根据背景知识，建议按以下步骤排查与处理："]
        for h in hits:
            snippet = re.sub(r"\n{2,}", "\n", h["content"]).strip()[:420]
            lines.append("\n【参考 %d】《%s》（相似度 %.3f）\n%s"
                         % (h["rank"], h["source_doc"], h["cosine_similarity"], snippet))
        lines.append("\n（白盒说明：本回答由向量检索 Top-3 片段直接拼装，"
                     "未做工业黑话改写、未做安全红线校验、未对接 SCADA/EAM 动态数据。）")
        return "\n".join(lines)


# ---------------------------------------------------------------------------
# 3. 端到端问答（供 Streamlit 与评测脚本复用）
# ---------------------------------------------------------------------------
class MVPQAPipeline:
    def __init__(self, retriever=None, generator=None):
        self.retriever = retriever or DenseRetriever()
        self.generator = generator or Generator()

    def ask(self, query, persist=True, source="cli"):
        t0 = time.perf_counter()
        hits, retrieve_ms, qvec = self.retriever.search(query)
        gen = self.generator.generate(query, hits)
        total_ms = (time.perf_counter() - t0) * 1000
        record = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "source": source,
            "query": query,
            "query_chars": len(query),
            "top_k": len(hits),
            "retrieve_ms": round(retrieve_ms, 2),
            "gen_ms": round(gen["gen_ms"], 2),
            "total_ms": round(total_ms, 2),
            "token_in": gen["token_in"],
            "token_out": gen["token_out"],
            "token_total": gen["token_in"] + gen["token_out"],
            "llm_backend": gen["backend"],
            "retrieved": [{k: h[k] for k in ("rank", "chunk_id", "source_doc", "source_dir",
                                             "seq_in_doc", "nearby_heading", "char_len",
                                             "cosine_similarity", "content")} for h in hits],
            "prompt": gen["prompt"],
            "answer": gen["answer"],
        }
        if persist:
            config.append_jsonl(config.RETRIEVAL_LOG, record)
        return record


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    query = " ".join(argv) if argv else \
        "汇川变频器跳红灯报04，设备启动不了，帮我查一下什么原因，应该怎么处理？"
    pipe = MVPQAPipeline()
    rec = pipe.ask(query)
    print("Q: %s\n" % rec["query"])
    print("检索耗时 %.1fms / 生成耗时 %.1fms / 总耗时 %.1fms / Token %d"
          % (rec["retrieve_ms"], rec["gen_ms"], rec["total_ms"], rec["token_total"]))
    print("-" * 78)
    for h in rec["retrieved"]:
        print("[Top%d] cos=%.4f len=%d 《%s》第%d片  %s"
              % (h["rank"], h["cosine_similarity"], h["char_len"], h["source_doc"],
                 h["seq_in_doc"], h["nearby_heading"]))
    print("-" * 78)
    print(rec["answer"])
    print("-" * 78)
    print("LLM: %s" % rec["llm_backend"])


if __name__ == "__main__":
    main()
