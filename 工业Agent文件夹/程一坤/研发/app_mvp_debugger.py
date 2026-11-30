# -*- coding: utf-8 -*-
"""MVP 白盒调试工作台 app_mvp_debugger.py（Streamlit 原型）

布局左右分栏（1:1）：左侧【技师问答终端】面向"用"，右侧【RAG 白盒排雷透视窗】面向"看"。
可复现：内置 5 个工业代码典型 Badcase 按钮，任何人点击可重现同类缺陷；
可留痕：打标后自动把 Query、召回 Chunks、模型回复、缺陷类型写入 badcases_pool.jsonl，
供后续优化阶段修复前后对比。

运行（项目根目录下）：
  C:/Users/92842/anaconda3/python.exe -m streamlit run 研发/app_mvp_debugger.py
"""
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))) # 引入同目录管线模块
import streamlit as st
from mvp_config import TEST_DIR, DEFECT_TYPES # 全局口径
from mvp_qa import ask # 端到端问答（检索+生成）

st.set_page_config(page_title="MVP 白盒调试工作台", layout="wide")
st.title("🔧 工业故障诊断 MVP · 白盒调试工作台（通用 RAG 基线）")

POOL_PATH = os.path.join(TEST_DIR, "badcases_pool.jsonl")

# ---------------- 预设 5 个工业代码典型 Badcase（可复现验收点） ----------------
PRESET_CASES = {
    "ERR04 短码提问": "主起升汇川变频器报 ERR04 怎么修？需带什么备件？",
    "KM1 元器件代号": "接触器打火吸不上，KM1 是不是坏了？",
    "ERR02 相邻故障码": "汇川变频器上电报 ERR02 欠压，检查进线电压就行吗？",
    "BF 红灯通讯": "PLC 从站 BF 红灯闪烁掉线了什么原因？",
    "母线电压阈值核验": "按点检表要求，变频器直流母线电压正常值是多少？接触器触头磨损限度是多少？",
}

# ---------------- 左右分栏（比例 1:1） ----------------
left, right = st.columns(2, gap="medium")

with left:
    st.subheader("左侧 · 技师问答终端（用）")
    query = st.text_input("输入故障描述 / 工业代码提问：", "汇川变频器跳红灯报04，设备启动不了，帮我查一下原因怎么处理？")

    # 预设 Badcase 按钮：点击即把对应问题填入输入框并立即执行
    st.caption("👇 预设工业代码典型 Badcase（点击即复现同类缺陷）")
    cols = st.columns(5)
    for i, (name, q) in enumerate(PRESET_CASES.items()):
        if cols[i].button(name.split()[0], key=f"btn{i}", help=q):
            query, st.session_state["auto_run"] = q, True

    if st.button("🚀 提问", type="primary") or st.session_state.get("auto_run"):
        st.session_state["auto_run"] = False
        with st.spinner("检索 + 生成中…"):
            res = ask(query) # 端到端调用（含白盒观测数据）
        st.session_state["res"] = res
        st.session_state["answer_shown"] = query

    res = st.session_state.get("res")
    if res:
        st.markdown("### 大模型回复")
        st.write(res["answer"])
        # 运行耗时与 Token 消耗统计（白盒观测口径）
        c1, c2, c3 = st.columns(3)
        c1.metric("端到端耗时", f"{res['total_ms']} ms")
        c2.metric("Token 消耗", f"{res['prompt_tokens']}+{res['output_tokens']}")
        c3.metric("生成模式", res["llm_mode"])
    else:
        st.info("输入问题或点击上方预设 Badcase 按钮开始诊断。")

with right:
    st.subheader("右侧 · RAG 白盒排雷透视窗（看）")
    if res:
        st.caption(f"Milvus/Dense 稠密检索 Top-3（模型 {os.environ.get('MVP_EMBED_NOTE', 'bge')}，余弦相似度）")
        for i, c in enumerate(res["chunks"], 1):
            with st.expander(f"Chunk {i}｜{c['doc']}#chunk{c['chunk_id']}｜相似度 {c['score']:.4f}｜{c['chars']} 字", expanded=True):
                st.markdown(c["text"][:400] + ("…" if len(c["text"]) > 400 else ""))
        # 现场排雷：一键标记缺陷 → 写入 badcases_pool.jsonl（可留痕验收点）
        st.markdown("### 🚩 现场排雷")
        flag_cols = st.columns(3)
        for i, dtype in enumerate(DEFECT_TYPES):
            if flag_cols[i].button(f"标记为：{dtype}", key=f"flag{i}"):
                rec = {
                    "source": "app_mvp_debugger",
                    "query": st.session_state.get("answer_shown", ""),
                    "retrieved": [{"doc": c["doc"], "score": round(c["score"], 4),
                                   "chars": c["chars"], "text": c["text"][:200]}
                                  for c in res["chunks"]],
                    "answer": res["answer"][:500], "llm_mode": res["llm_mode"],
                    "total_ms": res["total_ms"], "defect_type": dtype,
                    "ts": time.strftime("%F %T"),
                }
                with open(POOL_PATH, "a", encoding="utf-8") as f: # 追加写入，保留历史
                    f.write(json.dumps(rec, ensure_ascii=False) + "\n")
                st.success(f"已写入 {POOL_PATH}")
    else:
        st.info("提问后此处展示 Top-3 召回原文卡片（源文档/相似度/字符长度/切片内容）。")

# ---------------- 底部：Badcase 池实时计数 ----------------
if os.path.exists(POOL_PATH):
    n = sum(1 for _ in open(POOL_PATH, encoding="utf-8"))
    st.sidebar.metric("badcases_pool.jsonl 累计留痕", n)
