# -*- coding: utf-8 -*-
"""工业增强 RAG 统一检索 API（FastAPI，兼容问答前端）

接口：
  GET /health —— 健康检查（模型/索引/配置版本）
  POST /api/retrieve —— 统一检索（改写+双路+RRF+精排+图谱+溯源）
  POST /api/qa —— 问答（检索证据 → LLM 生成，未配 LLM 走抽取式兜底）
启动：C:/Users/92842/anaconda3/python.exe -m uvicorn rgr_service:app --port 8123
（生产对应 Docker Compose 里的 retrieval 服务；本机验收用空闲端口 8123）
"""
import os
import sys
import time

import uvicorn
from fastapi import FastAPI
from pydantic import BaseModel, Field

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mvp_config import LLM_BASE_URL, LLM_MODEL, LLM_API_KEY, TOP_K
from rgr_hybrid import retrieve, RETRIEVAL_CONFIG_VERSION, load_index
from rgr_query_rewriter import filter_injection

app = FastAPI(title="Industrial Hybrid Retrieval API", version=RETRIEVAL_CONFIG_VERSION)


class RetrieveReq(BaseModel):
    """检索请求体：query 必填；top_k/graph 开关可调（评测对照用）"""
    query: str = Field(min_length=2, max_length=512)
    top_k: int = TOP_K
    use_graph: bool = True
    use_cache: bool = True


class QAReq(RetrieveReq):
    """问答请求体：在检索基础上追加生成步骤"""
    with_answer: bool = True


@app.get("/health")
def health():
    """健康探针：索引就绪 + 模型口径 + 配置版本（Docker 健康检查对接此接口）"""
    try:
        idx = load_index()
        return {"status": "ok", "chunks": idx["meta"]["n_chunks"], "model": idx["meta"]["model"],
                "config_version": RETRIEVAL_CONFIG_VERSION, "llm_configured": bool(LLM_BASE_URL)}
    except Exception as e: # 索引缺失/损坏 → 明确报错而非 500 堆栈
        return {"status": "degraded", "error": str(e)[:120]}


@app.post("/api/retrieve")
async def api_retrieve(req: RetrieveReq):
    """统一检索 API：返回 Top-K 证据（含来源/得分/图谱路径/耗时/缓存状态）"""
    _cleaned, injected = filter_injection(req.query) # 入口安全过滤（双层防护之一）
    out = await retrieve(req.query, top_k=req.top_k,
                         use_graph=req.use_graph, use_cache=req.use_cache)
    meta = dict(out["meta"])
    meta["injection_stripped"] = injected or meta.get("injection_stripped", [])
    return {"code": 0, "data": {"results": out["results"], "graph": out["graph"], "meta": meta}}


def _llm_answer(query, contexts):
    """LLM 生成（OpenAI 兼容）；服务未配置时走抽取式兜底——保证链路离线可用"""
    if not LLM_BASE_URL:
        best = contexts[0]["text"] if contexts else "知识库中未找到相关证据。"
        return f"【离线抽取模式】依据知识库证据：{best[:300]}"
    import json as _j
    import urllib.request
    ctx = "\n---\n".join(f"[{c['doc']}|{c['section']}] {c['text'][:400]}" for c in contexts)
    prompt = (f"你是工业电气维修助理。仅依据以下证据回答，并标注引用来源。证据：\n{ctx}\n\n问题：{query}")
    body = _j.dumps({"model": LLM_MODEL, "temperature": 0.2,
                     "messages": [{"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request(LLM_BASE_URL.rstrip("/") + "/chat/completions", data=body,
                                 headers={"Content-Type": "application/json",
                                          "Authorization": f"Bearer {LLM_API_KEY}"})
    try:
        with urllib.request.urlopen(req, timeout=15) as r: # 15s 超时 → 兜底抽取
            return _j.loads(r.read())["choices"][0]["message"]["content"].strip()
    except Exception as e:
        return f"[LLM降级] {type(e).__name__}；抽取式答案：{contexts[0]['text'][:300] if contexts else '无证据'}"


@app.post("/api/qa")
async def api_qa(req: QAReq):
    """问答 API：兼容前端（请求/响应字段是 mvp_qa 的超集，向后兼容）"""
    out = await retrieve(req.query, top_k=req.top_k,
                         use_graph=req.use_graph, use_cache=req.use_cache)
    answer = ""
    if req.with_answer:
        answer = _llm_answer(out["meta"]["query_norm"], out["results"])
    return {"code": 0, "data": {"answer": answer, "results": out["results"],
                                "graph": out["graph"], "meta": out["meta"]}}


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8123) # 本机固定空闲端口（避开 8000 占用）
