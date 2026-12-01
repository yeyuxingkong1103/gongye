"""MVP RAG 最小闭环实现（可被 Streamlit 控制台与批量评测脚本复用）。

技术栈严格按工单02基线：
- 加载：通用 Markdown 文本读取（无语义版面分析）
- 切块：RecursiveCharacterTextSplitter 等价实现 chunk_size=500 / overlap=50
- 向量：BAAI/bge-large-zh-v1.5（1024 维）契约；本机无模型时降级为 hash 并在 backend 标注
- 索引：单节点向量库契约（本机为内存 HNSW 近似扫描），余弦相似度
- 检索：Dense-only Top-3
- 生成：简单 Prompt（无安全拦截，故意保留缺陷供排查）
"""
from __future__ import annotations

import re
import sys
import time
from dataclasses import asdict
from pathlib import Path

_DELIVERY = Path(__file__).resolve().parents[3]
if str(_DELIVERY) not in sys.path:
    sys.path.insert(0, str(_DELIVERY))

from common.config import ARTIFACTS  # noqa: E402
from common.embed import backend_info  # noqa: E402
from common.retrieval import Chunk, cosine, fixed_chunks, hash_embed, load_docs  # noqa: E402

# 5 个可复现的工业代码 Badcase（任何人点击都能重现同类缺陷）
PRESET_BADCASES = [
    {"q": "主起升汇川变频器跳红灯报04怎么修？", "defect": "CODE_DRIFT",
     "why": "ERR04 与 ERR02 字符距离近，纯向量易混淆"},
    {"q": "按周点检表，1号变频器直流母线电压正常值是多少？接触器触头磨损限度是多少？",
     "defect": "CHUNK_BROKEN", "why": "固定 500 字切块把表格拦腰截断，丢失表头"},
    {"q": "主起升电机过热报警停机，怎么办？", "defect": "NO_ACTION",
     "why": "只输出散文化建议，无 SCADA 实测与结构化动作"},
    {"q": "PLC从站BF红灯闪烁掉线怎么处理？", "defect": "CODE_DRIFT",
     "why": "BF/ERR 等短码语义漂移"},
    {"q": "全厂失电后恢复送电顺序是什么？", "defect": "CHUNK_BROKEN",
     "why": "LOTO/送电安全步骤被切块拆散，安全提示脱落"},
]

_SIMPLE_PROMPT = """你是一名电气设备维修助手。请参考以下背景知识回答用户的问题。
背景知识：{context}
用户问题：{query}
请给出清晰的排查与维修步骤："""


def _tokens(text: str) -> int:
    """近似 Token：中文 1 字≈1 token，英文/数字按 4 字符≈1 token。仅供成本对比。"""
    cn = len(re.findall(r"[一-鿿]", text))
    other = len(re.findall(r"[A-Za-z0-9]+", text))
    return cn + other


class MVPRAG:
    """最小 RAG 系统：一次装载，多次问答。"""

    def __init__(self, size: int = 500, overlap: int = 50, top_k: int = 3):
        self.size, self.overlap, self.top_k = size, overlap, top_k
        self.chunks: list[Chunk] = []
        self.vectors: list[list[float]] = []
        self._load()

    def _load(self) -> None:
        for d in load_docs():
            self.chunks.extend(fixed_chunks(d["text"], d["doc"], self.size, self.overlap))
        self.vectors = [hash_embed(c.text) for c in self.chunks]

    @property
    def backend(self) -> dict:
        return backend_info()

    def retrieve(self, query: str, k: int | None = None) -> list[dict]:
        k = k or self.top_k
        qv = hash_embed(query)
        t0 = time.perf_counter()
        scored = [(c, cosine(qv, v)) for c, v in zip(self.chunks, self.vectors)]
        top = sorted(scored, key=lambda x: -x[1])[:k]
        elapsed = (time.perf_counter() - t0) * 1000
        return [{
            "chunk_id": c.chunk_id, "source": c.doc, "section": c.section,
            "chars": c.chars, "score": round(s, 6),
            "text": c.text, "strategy": c.meta.get("strategy", "fixed"),
            "retrieve_ms": round(elapsed, 3),
            "embedding_tokens": _tokens(query),
        } for c, s in top]

    def answer(self, query: str, *, use_llm: bool = True) -> dict:
        t0 = time.perf_counter()
        top = self.retrieve(query)
        context = "\n\n".join(c["text"] for c in top)
        prompt = _SIMPLE_PROMPT.format(context=context, query=query)
        usage: dict = {"prompt_tokens": _tokens(prompt), "completion_tokens": 0}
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
        except Exception as exc:  # noqa: BLE001 - 离线降级必须显式标注
            # MVP 故意不做安全拦截：此处也不加 LOTO 兜底，保留缺陷供 03 修复
            answer = (
                "[离线降级：LLM 不可用，以下为召回摘录，未经过安全校验]\n"
                f"{top[0]['text'][:260] if top else '无召回内容'}\n\n"
                "（资料来源：" + "；".join(f"{c['source']}" for c in top) + "）"
            )
            usage["fallback_reason"] = str(exc)[:120]
        elapsed = (time.perf_counter() - t0) * 1000
        usage["completion_tokens"] = usage.get("completion_tokens") or _tokens(answer)
        return {
            "query": query, "answer": answer,
            "top3": top,
            "latency_ms": round(elapsed, 2),
            "retrieve_latency_ms": top[0]["retrieve_ms"] if top else 0,
            "usage": usage,
            "llm_used": llm_used,
            "backend": self.backend,
            "data_status": "REAL_KB / MOCK(母胎短码) 混合，见各块来源",
        }

    def stats(self) -> dict:
        return {"chunks": len(self.chunks), "docs": len({c.doc for c in self.chunks}),
                "chunk_size": self.size, "overlap": self.overlap,
                "top_k": self.top_k, "backend": self.backend}


def mark_badcase(record: dict) -> Path:
    """白盒工作台一键打标：追加写入 badcases_pool.jsonl。"""
    import json
    p = ARTIFACTS / "badcases_pool.jsonl"
    rec = {**record, "marked_at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00")}
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return p
