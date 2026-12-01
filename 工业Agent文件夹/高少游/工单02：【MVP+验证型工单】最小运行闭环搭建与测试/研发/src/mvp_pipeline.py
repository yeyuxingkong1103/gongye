# -*- coding: utf-8 -*-
"""MVP 检索流水线：固定 500/50 分块 + 字符 n-gram 向量 + Top3。"""
from pathlib import Path
from rag.kb import load_docs
from rag.chunker import fixed_chunks
from rag.retrieval import DenseIndex


class MvpPipeline:
    def __init__(self, kb_dir, size=500, overlap=50):
        self.kb_dir = Path(kb_dir)
        self.docs = load_docs(self.kb_dir)
        self.chunks = []
        for d in self.docs:
            self.chunks += fixed_chunks(d, size=size, overlap=overlap)
        self.index = DenseIndex().fit(self.chunks)

    def search(self, query, k=3):
        return self.index.search(query, k)

    def build_prompt(self, query, recs):
        ctx = "\n\n".join(f"[{i + 1}] 《{r['meta']['doc_name']}》\n{r['text']}" for i, r in enumerate(recs))
        return (f"你是集团电气维保助手，只能依据下列资料回答。资料不足时回答“资料中未找到”，"
                f"并给出建议检索词。\n\n资料：\n{ctx}\n\n问题：{query}\n\n"
                f"要求：1) 先给结论；2) 列出处置步骤；3) 标注来源文档与章节；4) 作业前必须确认停电验电。")

    def answer(self, query, k=3):
        recs = self.search(query, k)
        if not recs:
            return {"answer": "资料中未找到", "sources": []}
        prompt = self.build_prompt(query, recs)
        body = "\n".join(f"{i + 1}. {r['text'][:120]}…" for i, r in enumerate(recs))
        return {"answer": f"依据相关资料：\n{body}", "sources": [
            {"doc": r["meta"]["doc_name"], "chunk_id": r["chunk_id"], "score": round(r["score"], 4)} for r in recs],
            "prompt_chars": len(prompt)}
