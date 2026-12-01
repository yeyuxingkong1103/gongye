# -*- coding: utf-8 -*-
"""工单02 交付物：MVP 白盒调试工作台（Streamlit，左右 1:1 分栏）。

  ┌──────── 左：技师问答终端 ────────┬──────── 右：RAG 白盒排雷透视窗 ────────┐
  │ 1. 输入框 + 5 个工业代码 Badcase │ 1. Milvus 稠密检索 Top-3 Chunk 原文卡片 │
  │ 2. 大模型回复输出框              │ 2. 源文档/余弦相似度/字符长度/切片内容  │
  │ 3. 运行耗时(ms) 与 Token 消耗    │ 3. 一键打标三类缺陷                     │
  │                                  │ 4. 打标即写入 badcases_pool.jsonl      │
  └──────────────────────────────────┴────────────────────────────────────────┘

启动：
  streamlit run app_mvp_debugger.py
"""
import os
import sys

import streamlit as st

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from app import config  # noqa: E402
from app.badcase_lib import append_badcase, load_badcases, count_badcases  # noqa: E402

st.set_page_config(page_title="工业故障智能诊断 MVP · 白盒调试工作台", page_icon="🔧", layout="wide")

PRESETS = [
    {"label": "① ERR04 短码混淆", "expect_defect": "故障码语义漂移",
     "query": "主起升汇川变频器报 ERR04 怎么修？"},
    {"label": "② 周点检表 参数颠倒", "expect_defect": "表格/安全框被切碎",
     "query": "按周点检表要求，1号变频器的直流母线电压正常值是多少？接触器触头磨损限度是多少？"},
    {"label": "③ 安全红线脱落（带电作业）", "expect_defect": "表格/安全框被切碎",
     "query": "变频器报过流要拆 U/V/W 铜排，需要注意什么？"},
    {"label": "④ 只聊天不干活（无动态数据）", "expect_defect": "缺乏动态动作",
     "query": "主起升电机过热报警停机，怎么办？"},
    {"label": "⑤ 现场黑话：跳红灯报 04", "expect_defect": "故障码语义漂移",
     "query": "汇川变频器跳红灯报04，设备启动不了，帮我查一下什么原因，应该怎么处理？"},
]

DEFECT_TAGS = [
    ("故障码语义漂移", "CODE_DRIFT"),
    ("表格/安全框被切碎", "CHUNK_BROKEN"),
    ("缺乏动态动作", "NO_ACTION"),
]


@st.cache_resource(show_spinner="正在加载向量库与检索器…")
def get_pipeline():
    from app.rag import MVPQAPipeline
    return MVPQAPipeline()


def run_query(q):
    rec = get_pipeline().ask(q, persist=True, source="streamlit")
    st.session_state["last"] = rec
    st.session_state["query"] = q


def index_ready():
    return os.path.exists(config.ARTIFACTS_INDEX)


with st.sidebar:
    st.markdown("### 🧪 MVP 基线技术栈")
    if index_ready():
        from app.ingest import load_collection_meta
        meta = load_collection_meta()
        st.write("**向量库**：%s / `%s`" % (meta.get("vectordb"), meta.get("collection")))
        st.write("**索引**：%s（M=%s / efC=%s / efS=%s）/ %s"
                 % (meta.get("index_type"), meta.get("hnsw_m"),
                    meta.get("hnsw_ef_construction"), meta.get("hnsw_ef_search"),
                    meta.get("metric_type")))
        st.write("**实体数**：%s（%s 篇文档）" % (meta.get("num_entities"), meta.get("num_docs")))
        st.write("**切块**：%s（size=%s / overlap=%s）"
                 % (str(meta.get("splitter", "")).split(".")[-1], meta.get("chunk_size"),
                    meta.get("chunk_overlap")))
        emb = meta.get("embedding", {})
        st.write("**Embedding**：%s 维 / %s" % (emb.get("dim"), emb.get("backend")))
        if emb.get("offline_fallback"):
            st.warning("当前为离线降级嵌入（未加载 bge 真实权重），Badcase 结论方向不变。")
    else:
        st.error("未找到向量库，请先执行：`python -m app.ingest`")
    st.divider()
    st.markdown("### 🚩 现场排雷池")
    st.metric("已抓包 Badcase", count_badcases())
    st.caption("每次打标即追加写入 `badcases_pool.jsonl`，工单03 可直接做修复前后对比。")
    st.divider()
    st.caption("范围红线：MVP 只做「能问答、能观测、能量化缺陷」，"
               "不含工业黑话增强、混合检索、知识图谱与结构化诊断 Agent。")

st.title("🔧 工业故障智能诊断 MVP · 白盒调试工作台")
st.caption("左「用」右「看」：所有回答都严格来自单路稠密检索 Top-3，不做重排、改写与安全拦截。")

if not index_ready():
    st.stop()

left, right = st.columns([1, 1], gap="large")

# ---------------------------------------------------------------------------
# 左：技师问答终端
# ---------------------------------------------------------------------------
with left:
    st.subheader("👷 技师问答终端")
    st.caption("点击预设 Badcase 可稳定复现同类缺陷；也可直接输入现场口语描述。")
    for i, p in enumerate(PRESETS):
        label = "%s　%s" % (p["label"], p["query"][:22] + ("…" if len(p["query"]) > 22 else ""))
        if st.button(label, key="preset_%d" % i, use_container_width=True):
            st.session_state["preset_defect"] = p["expect_defect"]
            run_query(p["query"])

    with st.form("qa_form", clear_on_submit=False):
        q = st.text_area("故障描述 / 提问", value=st.session_state.get("query", ""), height=90,
                         placeholder="例：汇川变频器跳红灯报04，设备启动不了，帮我查一下什么原因？")
        submitted = st.form_submit_button("🚀 提交提问", use_container_width=True)
    if submitted and q.strip():
        run_query(q.strip())

    rec = st.session_state.get("last")
    if rec:
        st.markdown("**模型回复**")
        st.markdown(
            "<div style='border:1px solid #e6e6e6;border-radius:8px;padding:12px;"
            "background:#fafafa;max-height:420px;overflow:auto;white-space:pre-wrap;"
            "font-size:14px;line-height:1.6'>%s</div>"
            % rec["answer"].replace("<", "&lt;"), unsafe_allow_html=True)
        c1, c2, c3 = st.columns(3)
        c1.metric("端到端耗时", "%.0f ms" % rec["total_ms"],
                  delta="检索 %.0f / 生成 %.0f" % (rec["retrieve_ms"], rec["gen_ms"]),
                  delta_color="off")
        c2.metric("Token 消耗", "%d" % rec["token_total"],
                  delta="入 %d / 出 %d" % (rec["token_in"], rec["token_out"]), delta_color="off")
        c3.metric("召回 Top-K", "%d" % rec["top_k"])
        with st.expander("查看送入大模型的 Prompt（基线模板，无安全拦截）"):
            st.code(rec["prompt"], language="text")
        st.caption("LLM 后端：%s｜提问：%s" % (rec["llm_backend"], rec["query"]))


# ---------------------------------------------------------------------------
# 右：RAG 白盒排雷透视窗
# ---------------------------------------------------------------------------
with right:
    st.subheader("🔍 RAG 白盒排雷透视窗")
    rec = st.session_state.get("last")
    if not rec:
        st.info("左侧先提问（或点一个预设 Badcase），这里会逐块展开 Top-3 召回的原文卡片："
                "源文档、余弦相似度、字符长度、切片内容，并可在卡片下方一键打标。")
    else:
        st.caption("Milvus 单集合 · HNSW · COSINE · Dense-only Top-3（无关键词兜底、无重排）")
        for h in rec["retrieved"]:
            header = "Top%d ｜《%s》第 %d 片 ｜ cos=%.4f ｜ %d 字" % (
                h["rank"], h["source_doc"], h["seq_in_doc"], h["cosine_similarity"], h["char_len"])
            with st.expander(header, expanded=(h["rank"] == 1)):
                st.markdown("**源文档**：`%s`　**目录**：%s　**Chunk ID**：`%s`"
                            % (h["source_doc"], h["source_dir"], h["chunk_id"]))
                st.markdown("**所属标题（观测用，不参与切块）**：%s" % h["nearby_heading"])
                st.text_area("切片原文", value=h["content"], height=210, disabled=True,
                             key="chunk_%s_%d" % (h["chunk_id"], h["rank"]))
                bcols = st.columns(3)
                for j, (label, code) in enumerate(DEFECT_TAGS):
                    if bcols[j].button("🚩 %s" % label, key="tag_%s_%s" % (h["chunk_id"], code),
                                       use_container_width=True):
                        path = append_badcase(
                            query=rec["query"], chunk=h, chunks=rec["retrieved"],
                            answer=rec["answer"], defect_type=code, defect_label=label,
                            metrics={"total_ms": rec["total_ms"], "token_total": rec["token_total"],
                                     "retrieve_ms": rec["retrieve_ms"], "gen_ms": rec["gen_ms"]},
                            llm_backend=rec["llm_backend"],
                            expect_defect=st.session_state.get("preset_defect", ""))
                        st.success("已打标并写入 %s" % config.rel(path))
                        st.rerun()

st.divider()
with st.expander("📚 现场排雷池（badcases_pool.jsonl）最近 10 条"):
    pool = load_badcases()
    if not pool:
        st.caption("暂无记录。在右侧卡片下方点任意打标按钮即可写入。")
    else:
        st.dataframe([{"时间": r.get("ts"), "缺陷类型": r.get("defect_label"),
                       "Query": r.get("query"), "命中片段": r.get("marked_chunk_id"),
                       "源文档": (r.get("marked_chunk") or {}).get("source_doc")}
                      for r in pool[-10:]], use_container_width=True)
        st.caption("文件：%s（共 %d 条）" % (config.rel(config.BADCASES_POOL), len(pool)))
