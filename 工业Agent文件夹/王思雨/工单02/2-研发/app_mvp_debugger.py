"""工单02 MVP 白盒调试工作台（Streamlit）。

左右分栏（1:1）：
  左【技师问答终端】：故障描述输入 + 5 个工业代码典型 Badcase 预设按钮 + 模型回复 + 耗时/Token
  右【RAG 白盒排雷透视窗】：Top-3 召回 Chunk 卡片（源文档/相似度/字符长度/切片内容）
                              + 一键标记 Badcase（语义漂移/表格切碎/缺乏动态动作）→ 追加写 badcases_pool.jsonl

MVP 范围红线（工单02）：仅纯向量检索基线（dense-only Top-3，固定分块）+ 简单 Prompt，
不启用黑话增强/混合检索/知识图谱/结构化诊断 Agent——用于量化通用 RAG 在工业场景的三大缺陷。

运行：
  set PYTHONPATH=src
  streamlit run apps/app_mvp_debugger.py --server.port 8501
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import streamlit as st

_SRC = str(Path(__file__).resolve().parents[1] / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from industrial_diag.config import settings  # noqa: E402
from industrial_diag.llm.client import ChatMessage, get_llm  # noqa: E402
from industrial_diag.retrieval.hybrid import HybridRetriever  # noqa: E402

st.set_page_config(page_title="工业故障诊断 MVP 白盒调试台", layout="wide")
st.title("工业设备故障诊断 · MVP 白盒调试工作台（工单02 基线）")
st.caption("纯向量检索基线（dense-only Top-3 / 固定分块）· 用于暴露通用 RAG 工业场景三大缺陷")

# 5 个工业代码典型 Badcase 预设（任何⼈点击都能重现同类缺陷）
PRESETS = [
    ("① ERR04 语义漂移", "主起升汇川变频器报 ERR04 怎么修？需带什么备件？"),
    ("② 表格切碎-母线电压", "按周点检表，1 号变频器的直流母线电压正常值是多少？"),
    ("③ 表格切碎-触头磨损", "接触器触头磨损限度是多少？用什么工具测？"),
    ("④ 缺乏动态动作", "主起升电机过热报警停机，怎么办？"),
    ("⑤ 黑话短码", "汇川变频器跳红灯报 04，设备启动不了，帮我查一下怎么处理？"),
]

BADCASE_POOL = Path(settings.kb_dir) / settings.monitoring.get("badcase_pool", "badcases_pool.jsonl")
BADCASE_TYPES = ["故障码语义漂移 (CODE_DRIFT)", "表格/安全框被切碎 (CHUNK_BROKEN)", "缺乏动态动作 (NO_ACTION)"]


@st.cache_resource(show_spinner=False)
def get_retriever():
    return HybridRetriever("baseline")  # 工单02：纯向量基线


def render_evidence_card(e, idx):
    score = e.get("score")
    score_str = f"{score:.4f}" if isinstance(score, (int, float)) else str(score)
    text = e.get("text") or ""
    with st.container(border=True):
        c1, c2, c3 = st.columns([3, 1, 1])
        c1.markdown(f"**Chunk {idx + 1}** · `{e.get('source_file')}`")
        c2.markdown(f"相似度 `{score_str}`")
        c3.markdown(f"字符长度 `{len(text)}`")
        st.markdown(f"> 章节：{e.get('section') or '(无)'}")
        if e.get("fault_codes"):
            st.markdown(f"> 故障码标签：{', '.join(e.get('fault_codes', []))}")
        st.text(text[:500] + ("…" if len(text) > 500 else ""))


def append_badcase(query, evidence, answer, defect):
    BADCASE_POOL.parent.mkdir(parents=True, exist_ok=True)
    rec = {
        "query": query,
        "defect_type": defect,
        "model_reply": answer,
        "retrieved_top3": [
            {"source_file": e.get("source_file"), "section": e.get("section"),
             "score": e.get("score"), "text": (e.get("text") or "")[:300]}
            for e in evidence[:3]
        ],
        "marked_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source": "mvp_debugger",
    }
    with open(BADCASE_POOL, "a", encoding="utf-8") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")


def mvp_answer(query, evidence):
    """工单02 简单 Prompt：背景 + 问题 → 排查建议（无安全红线拦截）。"""
    context = "\n\n".join((e.get("text") or "") for e in evidence[:3])
    llm = get_llm()
    msgs = [
        ChatMessage("system", "你是一名电气设备维修助手。请参考以下背景知识回答用户的问题。"),
        ChatMessage("user", f"背景知识：{context}\n\n用户问题：{query}\n请给出清晰的排查与维修步骤："),
    ]
    try:
        return llm.complete(msgs)
    except Exception as ex:  # noqa: BLE001
        return f"[生成失败] {ex}"


# ============ 左栏：技师问答终端 ============
left, right = st.columns(2)
with left:
    st.subheader("技师问答终端")
    st.markdown("**预设 Badcase（点击重现）**")
    preset_cols = st.columns(len(PRESETS))
    chosen = None
    for i, (label, q) in enumerate(PRESETS):
        if preset_cols[i].button(label, key=f"preset_{i}", use_container_width=True):
            chosen = q
    query = st.text_area("故障描述 / 故障码提问", value=chosen or "", height=90,
                         placeholder="例如：主起升汇川变频器报 ERR04 怎么修？")
    run = st.button("运行检索与生成", type="primary", use_container_width=True)

with right:
    st.subheader("RAG 白盒排雷透视窗")
    st.caption("实时展示稠密检索召回的 Top-3 Chunks")

if run and query.strip():
    t0 = time.perf_counter()
    res = get_retriever().retrieve_sync(query, top_k=3)
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
    evidence = res.evidence or []
    answer = mvp_answer(query, evidence)
    tokens = res.estimated_tokens

    with left:
        st.markdown("#### 模型回复")
        st.write(answer)
        m1, m2, m3 = st.columns(3)
        m1.metric("耗时", f"{elapsed_ms} ms")
        m2.metric("Token 消耗", tokens)
        m3.metric("召回块数", len(evidence))
        if res.cache_hit:
            st.info("命中语义缓存")

    with right:
        for i, e in enumerate(evidence[:3]):
            render_evidence_card(e, i)
        st.markdown("---")
        st.markdown("**一键标记 Badcase（追加写 badcases_pool.jsonl）**")
        bcols = st.columns(len(BADCASE_TYPES))
        for j, bt in enumerate(BADCASE_TYPES):
            if bcols[j].button(bt, key=f"bc_{j}", use_container_width=True):
                append_badcase(query, evidence, answer, bt)
                st.success(f"已标记：{bt}（共 {sum(1 for _ in open(BADCASE_POOL, encoding='utf-8'))} 条）")
elif run:
    st.warning("请输入故障描述")

# 底部：badcase 池统计
st.markdown("---")
if BADCASE_POOL.exists():
    n = sum(1 for _ in open(BADCASE_POOL, encoding="utf-8"))
    st.caption(f"badcases_pool.jsonl 已累积 {n} 条（工单02 要求 ≥20 条）")
