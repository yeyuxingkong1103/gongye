"""工单02 · MVP 白盒调试工作台（Streamlit）。

启动：
    streamlit run app_mvp_debugger.py --server.port 8501

布局：左右 1:1
- 左【技师问答终端】：输入故障描述 / 5 个工业代码 Badcase 预设按钮 / 模型回复 / 耗时与 Token
- 右【RAG 白盒排雷透视窗】：Top-3 Chunk 卡片（来源、余弦相似度、字符长度、原文）
  + 一键标记三类缺陷，自动追加写入 data/artifacts/badcases_pool.jsonl
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "wo02" / "src"))

from mvp_rag import MVPRAG, PRESET_BADCASES  # noqa: E402
from mvp_rag.pipeline import mark_badcase  # noqa: E402

DEFECTS = [
    ("🚩 标记为：故障码语义漂移", "CODE_DRIFT"),
    ("🚩 标记为：表格/安全框被切碎", "CHUNK_BROKEN"),
    ("🚩 标记为：缺乏动态动作", "NO_ACTION"),
]


OFFICIAL_MODEL = Path("D:/zg6/bge-large-zh-v1.5/pytorch_model.bin")
USE_OFFICIAL = os.environ.get("WO02_OFFICIAL", "1") == "1" and OFFICIAL_MODEL.exists()


@st.cache_resource(show_spinner="正在装载正式栈：bge-large-zh-v1.5 + Milvus Lite(HNSW)…")
def get_rag():
    """优先正式栈（bge-large + Milvus）；模型缺失时回退 hash/内存快速版。"""
    if USE_OFFICIAL:
        from mvp_rag.official import OfficialRAG
        return OfficialRAG()
    return MVPRAG()


def run_query(q: str, use_llm: bool) -> None:
    rag = get_rag()
    with st.spinner("检索与生成中…"):
        st.session_state.result = rag.answer(q, use_llm=use_llm)
    st.session_state.query = q


def main() -> None:
    st.set_page_config(page_title="工业故障诊断 MVP 白盒调试台", page_icon="🛠️",
                       layout="wide")
    st.title("工业故障诊断 MVP · 白盒调试工作台")
    rag = get_rag()
    info = rag.stats()
    vd = info.get("vector_db", {})
    st.caption(
        f"基线策略：固定切块 {info['chunk_size']}/{info['overlap']} · Dense-only Top-{info['top_k']} · "
        f"chunks={info['chunks']} · docs={info['docs']} · backend={info['backend']}"
    )
    if vd:
        st.caption(
            f"向量库：{vd.get('backend')} · 索引 {vd.get('index_type')} / {vd.get('metric_type')} · "
            f"模型 {Path(str(vd.get('embedding_model', ''))).name} · dim={vd.get('dim')} · "
            f"chunks={vd.get('chunks')} · db={vd.get('db_path')}"
        )
    st.warning("口径提示：工单02 基线只做 Dense-only Top-3，不引入黑话增强/混合检索/图谱/安全拦截；"
               "正式栈为 bge-large-zh-v1.5 + Milvus Lite(HNSW)；所有 ERR04 等母胎短码为 MOCK 扩展，"
               "教学知识库无对应原文。", icon="⚠️")

    left, right = st.columns(2, gap="large")

    with left:
        st.subheader("① 技师问答终端")
        st.text_area("故障描述 / 提问", key="query_input", height=90,
                     placeholder="例如：主起升汇川变频器跳红灯报04，设备启动不了，帮我查一下原因")
        c1, c2 = st.columns([1, 1])
        use_llm = c1.toggle("调用真实 DeepSeek（需环境变量）",
                            value=bool(os.environ.get("DEEPSEEK_API_KEY")),
                            help="默认离线确定性回答，避免演示依赖网络；开启后是真调用并计 Token。")
        if c2.button("🔍 开始诊断", type="primary", use_container_width=True):
            q = st.session_state.query_input.strip()
            if q:
                run_query(q, use_llm)
            else:
                st.error("请先输入问题")

        st.markdown("**预设 5 个工业代码 Badcase（可复现）**")
        cols = st.columns(1)
        for i, p in enumerate(PRESET_BADCASES):
            if cols[0].button(f"{i + 1}. {p['q'][:34]}…", key=f"preset_{i}",
                              use_container_width=True,
                              help=f"预期缺陷：{p['defect']} — {p['why']}"):
                run_query(p["q"], use_llm)

        result = st.session_state.get("result")
        if result:
            st.markdown("### 模型回复")
            st.markdown(result["answer"])
            m1, m2, m3 = st.columns(3)
            m1.metric("端到端耗时", f"{result['latency_ms']:.0f} ms")
            u = result["usage"]
            m2.metric("Token 消耗", f"{u.get('prompt_tokens', 0)} + {u.get('completion_tokens', 0)}")
            m3.metric("LLM", "真调用" if result["llm_used"] else "离线降级")
            st.caption(f"检索耗时 {result['retrieve_latency_ms']} ms · backend={result['backend']['last_backend']}")
        else:
            st.info("左侧输入问题或点击任一预设 Badcase，右侧会同步显示 Top-3 召回透视。")

    with right:
        st.subheader("② RAG 白盒排雷透视窗（Top-3 Chunks）")
        result = st.session_state.get("result")
        if not result:
            st.info("等待提问后展示：来源文档 · 余弦相似度 · 字符长度 · 切片原文 · 一键打标。")
        else:
            for i, c in enumerate(result["top3"], 1):
                with st.container(border=True):
                    head = st.columns([3, 1, 1])
                    head[0].markdown(f"**#{i} `{c['source']}`**")
                    head[1].metric("Cosine", f"{c['score']:.3f}")
                    head[2].metric("字符", c["chars"])
                    st.code(c["text"][:700] + ("…" if len(c["text"]) > 700 else ""),
                            language="markdown")
                    b1, b2, b3 = st.columns(3)
                    for col, (label, dtype) in zip((b1, b2, b3), DEFECTS):
                        if col.button(label, key=f"mark_{i}_{dtype}", use_container_width=True):
                            p = mark_badcase({
                                "query": result["query"],
                                "retrieved_chunks": result["top3"],
                                "model_answer": result["answer"],
                                "defect_type": dtype,
                                "chunk_id": c["chunk_id"],
                                "usage": result["usage"],
                                "latency_ms": result["latency_ms"],
                            })
                            st.success(f"已写入 {p.name}（{dtype}）")

    st.divider()
    st.caption("指标口径：Hit@3 = Top-3 是否命中标准答案所在文档（docs 级 Recall@3）；"
               "严格内容级另见 data/artifacts/wo02_eval_mvp.json。场景与短码为 MOCK 扩展。")


if __name__ == "__main__":
    main()
