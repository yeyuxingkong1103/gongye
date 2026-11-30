# -*- coding: utf-8 -*-
"""MVP 问答服务（生成与溯源）

用方案指定的"简单 Prompt"（无安全红线拦截，故意保留缺陷三的复现点）拼接
Top-3 背景与用户问题，调用 OpenAI 兼容接口生成；未配置 LLM 时走抽取式兜底
（拼接召回原文），保证链路离线可跑通。统计耗时与 Token 消耗（白盒观测口径）。
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import requests
from mvp_config import PROMPT_TEMPLATE, LLM_BASE_URL, LLM_API_KEY, LLM_MODEL
from mvp_retriever import load_retriever_cached


def _extract_answer(query, hits):
    """无 LLM 时的抽取式兜底：按相似度顺序拼接召回原文片段（可溯源）"""
    lines = ["【离线兜底模式：未配置生成模型，以下为召回原文】"]
    for i, h in enumerate(hits, 1):
        # 每条附来源，保证"能溯源"这一验收点
        lines.append(f"({i}) 来源 {h['doc']}#chunk{h['chunk_id']} 相似度{h['score']:.3f}：")
        lines.append(h["text"].strip()[:300])
    return "\n".join(lines)


def ask(query):
    """端到端问答：检索 Top-3 → 拼 Prompt → 生成；返回统一结果字典（白盒观测）"""
    rt = load_retriever_cached()
    hits, ret_ms = rt.search(query) # 单路稠密检索
    context = "\n\n".join(f"[片段{i}] {h['text']}" for i, h in enumerate(hits, 1))
    prompt = PROMPT_TEMPLATE.format(context=context, query=query)
    prompt_tokens = len(prompt) // 2 # 中文粗略 Token 估算（~2 字/token）

    t0 = time.time()
    answer, gen_tokens, llm_mode = None, 0, "extractive"
    if LLM_BASE_URL: # 已配置 OpenAI 兼容服务才走真生成
        try:
            r = requests.post(
                f"{LLM_BASE_URL.rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {LLM_API_KEY}"},
                json={"model": LLM_MODEL,
                      "messages": [{"role": "user", "content": prompt}],
                      "temperature": 0.1, "max_tokens": 800},
                timeout=30)
            if r.status_code == 200:
                body = r.json()
                answer = body["choices"][0]["message"]["content"]
                usage = body.get("usage", {}) # 有 usage 时用真实 Token 数
                gen_tokens = usage.get("completion_tokens", len(answer) // 2)
                prompt_tokens = usage.get("prompt_tokens", prompt_tokens)
                llm_mode = LLM_MODEL
        except Exception as e: # LLM 失败降级为抽取式，链路不断
            answer = None
            print(f"[qa] LLM 调用失败，降级抽取式: {e}")
    if answer is None:
        answer = _extract_answer(query, hits)
        gen_tokens = len(answer) // 2
    gen_ms = int((time.time() - t0) * 1000)

    return {"query": query, "answer": answer, "chunks": hits,
            "retrieval_ms": ret_ms, "generation_ms": gen_ms,
            "total_ms": ret_ms + gen_ms,
            "prompt_tokens": prompt_tokens, "output_tokens": gen_tokens,
            "llm_mode": llm_mode}


if __name__ == "__main__":
    # 冒烟自测：业务测试场景原话
    res = ask("汇川变频器跳红灯报04，设备启动不了，帮我查一下什么原因，应该怎么处理？")
    print(f"耗时: {res['total_ms']}ms tokens: {res['prompt_tokens']}+{res['output_tokens']} mode={res['llm_mode']}")
    print("\nTop-3 召回:")
    for h in res["chunks"]:
        print(f" {h['score']:.4f} {h['doc']}#{h['offset']}")
    print("\n回答:\n", res["answer"][:500])
