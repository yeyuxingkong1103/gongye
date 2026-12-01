"""工单02 正式栈：真语义 Embedding + Milvus Lite(HNSW/COSINE) + 可选真实 LLM。

与 `MVPRAG`（hash/内存快速降级版）区分：
- 模型：优先本机 bge-large-zh-v1.5（1024 维），缺失时回退 bge-m3（1024 维）；
- 向量库：Milvus Lite 持久化（data/vectordb/wo02_milvus.db），HNSW + COSINE；
- 检索：Dense-only Top-3（工单02 基线范围，不引入混合检索/图谱）；
- 生成：可选真实 DeepSeek（环境变量 DEEPSEEK_API_KEY），失败显式降级。
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from pathlib import Path

WO = Path(__file__).resolve().parents[2]
DELIVERY = WO.parent
for _p in (str(DELIVERY), str(WO / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from common.config import ARTIFACTS  # noqa: E402
from common.retrieval import fixed_chunks, load_docs  # noqa: E402
from mvp_rag.vector_store import DB_PATH, META_PATH, MilvusLiteStore  # noqa: E402

MODEL_CANDIDATES = [
    Path(os.environ.get("WO02_BGE_MODEL", "D:/zg6/bge-large-zh-v1.5")),
    Path("D:/zg6/bge-m3"),
]
QUERY_PREFIX = "为这个句子生成表示以用于检索相关文章："
SIMPLE_PROMPT = """你是一名电气设备维修助手。请参考以下背景知识回答用户的问题。
背景知识：{context}
用户问题：{query}
请给出清晰的排查与维修步骤："""


def _pick_model() -> Path:
    env = os.environ.get("WO02_BGE_MODEL")
    if env and Path(env).exists():
        return Path(env)
    for p in MODEL_CANDIDATES:
        weight = p / "pytorch_model.bin"
        safet = p / "model.safetensors"
        if (weight.exists() and weight.stat().st_size > 1000 * 1024 * 1024) or safet.exists():
            return p
    raise FileNotFoundError(
        "未找到完整 bge 权重；请下载 bge-large-zh-v1.5 或提供 bge-m3 路径"
    )


def _tokens(text: str) -> int:
    cn = len(re.findall(r"[一-鿿]", text))
    other = len(re.findall(r"[A-Za-z0-9]+", text))
    return cn + other


class OfficialRAG:
    def __init__(self, model_path: str | Path | None = None, *,
                 rebuild: bool = False, batch_size: int = 32):
        from sentence_transformers import SentenceTransformer
        self.model_path = Path(model_path) if model_path else _pick_model()
        self.model = SentenceTransformer(str(self.model_path), local_files_only=True)
        self.dim = int(self.model.get_sentence_embedding_dimension())
        self.batch_size = batch_size
        self.uses_query_prefix = "bge-large" in self.model_path.name or \
                                 "bge-base" in self.model_path.name or \
                                 "bge-small" in self.model_path.name
        self.chunks = []
        for d in load_docs():
            self.chunks += fixed_chunks(d["text"], d["doc"], 500, 50)
        self.store = MilvusLiteStore(DB_PATH)
        meta = {}
        if META_PATH.exists():
            try:
                meta = json.loads(META_PATH.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                meta = {}
        reusable = (not rebuild and self.store.has_data()
                    and meta.get("chunks") == len(self.chunks)
                    and meta.get("embedding_model") == str(self.model_path)
                    and meta.get("dim") == self.dim)
        if reusable:
            self.meta = meta
            self.reused_index = True
            self.embed_seconds = 0.0
        else:
            t0 = time.perf_counter()
            vectors = self._embed([c.text for c in self.chunks])
            self.embed_seconds = round(time.perf_counter() - t0, 2)
            self.meta = self.store.build(
                self.chunks, vectors,
                embedding_model=str(self.model_path),
                extra_meta={"query_prefix": self.uses_query_prefix,
                            "embed_seconds": self.embed_seconds,
                            "source": "wo02 official MVP stack"},
            )
            self.reused_index = False

    # ---------------------------------------------------------------- embed
    def _embed(self, texts: list[str]) -> list[list[float]]:
        vecs = self.model.encode(texts, batch_size=self.batch_size,
                                 normalize_embeddings=True, show_progress_bar=False)
        return [[float(x) for x in v] for v in vecs]

    def embed_query(self, query: str) -> list[float]:
        q = (QUERY_PREFIX + query) if self.uses_query_prefix else query
        return self._embed([q])[0]

    # ---------------------------------------------------------------- search
    def retrieve(self, query: str, k: int = 3) -> list[dict]:
        t0 = time.perf_counter()
        qv = self.embed_query(query)
        rows = self.store.search(qv, top_k=k)
        ms = round((time.perf_counter() - t0) * 1000, 2)
        for r in rows:
            r["retrieve_ms"] = ms
            r["embedding_tokens"] = _tokens(query)
        return rows

    def answer(self, query: str, *, use_llm: bool = True) -> dict:
        t0 = time.perf_counter()
        top = self.retrieve(query)
        context = "\n\n".join(c["text"] for c in top)
        prompt = SIMPLE_PROMPT.format(context=context, query=query)
        usage = {"prompt_tokens": _tokens(prompt), "completion_tokens": 0}
        llm_used = False
        try:
            if not use_llm:
                raise RuntimeError("use_llm=False")
            from common.llm import chat
            res = chat([{"role": "user", "content": prompt}], max_tokens=512)
            answer = res["content"]
            usage.update(prompt_tokens=res.get("prompt_tokens", usage["prompt_tokens"]),
                         completion_tokens=res.get("completion_tokens", 0))
            llm_used = True
        except Exception as exc:  # noqa: BLE001
            answer = ("[离线降级：LLM 不可用，以下为召回摘录，未经过安全校验]\n"
                      f"{top[0]['text'][:260] if top else '无召回内容'}\n\n"
                      "（资料来源：" + "；".join(c["source"] for c in top) + "）")
            usage["fallback_reason"] = str(exc)[:120]
        elapsed = round((time.perf_counter() - t0) * 1000, 2)
        usage["completion_tokens"] = usage.get("completion_tokens") or _tokens(answer)
        return {
            "query": query, "answer": answer, "top3": top,
            "latency_ms": elapsed,
            "retrieve_latency_ms": top[0]["retrieve_ms"] if top else 0,
            "usage": usage, "llm_used": llm_used,
            "backend": {"last_backend": f"bge:{self.model_path}", "dim": self.dim},
            "vector_db": self.store.stats(),
            "data_status": "REAL_KB / MOCK(母胎短码) 混合，见各块来源",
        }

    def stats(self) -> dict:
        return {"chunks": len(self.chunks), "docs": len({c.doc for c in self.chunks}),
                "chunk_size": 500, "overlap": 50, "top_k": 3,
                "backend": {"last_backend": f"bge:{self.model_path}", "dim": self.dim},
                "vector_db": self.store.stats(),
                "reused_index": self.reused_index,
                "embed_seconds": self.embed_seconds}

    def close(self) -> None:
        self.store.close()


def real_llm_call(query: str = "主起升汇川变频器跳红灯报04，设备启动不了，帮我看看什么原因，应该怎么修？") -> dict:
    """真实 DeepSeek 调用证据：模型、Token、时延、回答摘要（不记录密钥）。"""
    from common.llm import chat
    res = chat([{"role": "user", "content": query}], max_tokens=512)
    out = {
        "query": query,
        "model": res.get("model"),
        "prompt_tokens": res.get("prompt_tokens"),
        "completion_tokens": res.get("completion_tokens"),
        "latency_ms": res.get("latency_ms"),
        "attempts": res.get("attempts"),
        "answer_head": res["content"][:400],
        "verified_at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
        "data_status": "REAL_LLM（DeepSeek Chat；回答内容不作为工单02基线指标）",
    }
    (ARTIFACTS / "wo02_llm_real_call.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


if __name__ == "__main__":
    rag = OfficialRAG()
    print(json.dumps(rag.stats(), ensure_ascii=False, indent=2))
    r = rag.answer("主起升汇川变频器跳红灯报04怎么修？", use_llm=False)
    print(json.dumps({k: r[k] for k in ("latency_ms", "usage")}, ensure_ascii=False))
    print([(c["source"], c["score"]) for c in r["top3"]])
