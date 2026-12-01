# -*- coding: utf-8 -*-
"""MVP 白盒调试工作台（Streamlit）。

左栏【技师问答终端】：输入故障描述/短码，输出回答、耗时、Token。
右栏【RAG 白盒排雷透视窗】：Top-3 召回片段卡片 + 一键 Badcase 打标。

启动：streamlit run app_mvp_debugger.py
"""
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from mvp_rag.badcase import BadcaseLogger, DEFECT_TYPES  # noqa: E402
from mvp_rag.config import Config  # noqa: E402
from mvp_rag.pipeline import RAGPipeline  # noqa: E402

PRESETS = [
    ("ERR04", "主起升汇川变频器跳红灯报 ERR04，设备启动不了，怎么修？"),
    ("ERR02", "变频器报 ERR02 欠压，进线都正常，到底查哪里？"),
    ("KM1", "KM1 主接触器不吸合，线圈有电但主触点没动作，怎么办？"),
    ("QF2", "QF2 断路器合不上闸，一合就跳，怎么排查？"),
    ("BF红灯", "PLC 的 BF 红灯亮了，通讯是不是断了？"),
]


@st.cache_resource(show_spinner="正在加载向量索引与嵌入模型……")
def load_pipeline() -> RAGPipeline:
    return RAGPipeline.load_default()


def _set_preset(text: str) -> None:
    st.session_state["query_text"] = text
    st.session_state["auto_run"] = True


def _mark(chunks, answer, query, defect) -> None:
    ok = BadcaseLogger().append(query=query, chunks=chunks, answer=answer, defect_type=defect, source="manual")
    st.session_state["mark_msg"] = "已追加写入 badcases_pool.jsonl" if ok else "该缺陷已标记过，自动去重"


def main() -> None:
    st.set_page_config(page_title="工业故障诊断 MVP 白盒工作台", layout="wide", page_icon="🔧")
    st.title("🔧 工业故障诊断 MVP · 通用 RAG 白盒调试工作台")
    st.caption("工单02 · 最小运行闭环｜纯向量检索 Top-3｜可复现 · 可留痕")

    try:
        pipeline = load_pipeline()
    except Exception as exc:
        st.error(f"索引未就绪：{exc}\n\n请先运行：python 研发/src/tools/build_index.py")
        st.stop()

    with st.sidebar:
        st.subheader("索引与模型")
        st.write(f"向量库：Qdrant（HNSW/Cosine）")
        st.write(f"切片数：{pipeline.store.count()}")
        st.write(f"嵌入模型：{Config.EMBED_MODEL}")
        st.write(f"检索深度：Top-{pipeline.top_k}")
        st.write(f"生成后端：{pipeline.generator.name}")
        st.divider()
        st.write("Badcase 池：")
        pool = BadcaseLogger().load_all()
        st.write(f"已记录 {len(pool)} 条")
        if st.button("清空 Badcase 池", type="secondary"):
            BadcaseLogger().clear()
            st.success("已清空")

    left, right = st.columns(2)

    # ---------------- 左栏：技师问答终端 ----------------
    with left:
        st.subheader("技师问答终端")
        st.text_area(
            "故障描述 / 短码",
            key="query_text",
            height=90,
            placeholder="例如：电机轴承温度过高怎么办？",
        )
        st.caption("预设 Badcase 按钮（一键复现同类缺陷）")
        cols = st.columns(len(PRESETS))
        for col, (label, text) in zip(cols, PRESETS):
            col.button(label, on_click=_set_preset, args=(text,), use_container_width=True)

        clicked = st.button("开始诊断", type="primary", use_container_width=True)
        auto = st.session_state.pop("auto_run", False)
        query = st.session_state.get("query_text", "").strip()

        if (clicked or auto) and query:
            with st.spinner("检索与生成中……"):
                st.session_state["result"] = pipeline.query(query)
        elif clicked and not query:
            st.warning("请输入故障描述或点击预设按钮")

        msg = st.session_state.pop("mark_msg", None)
        if msg:
            st.success(msg)

        result = st.session_state.get("result")
        if result:
            st.markdown("#### 大模型回复")
            st.write(result.answer)
            c1, c2, c3 = st.columns(3)
            c1.metric("端到端耗时", f"{result.latency_ms:.0f} ms")
            c2.metric("Token 输入", result.tokens_in)
            c3.metric("Token 输出", result.tokens_out)
            st.caption(
                f"分阶段耗时：向量化 {result.embed_ms:.0f}ms · 检索 {result.search_ms:.0f}ms · "
                f"生成 {result.generate_ms:.0f}ms · 后端 {result.backend}"
            )

    # ---------------- 右栏：白盒排雷透视窗 ----------------
    with right:
        st.subheader("RAG 白盒排雷透视窗")
        result = st.session_state.get("result")
        if not result:
            st.info("在左侧发起一次提问后，这里将展示 Top-3 召回片段、相似度与打标按钮。")
            return
        for idx, hit in enumerate(result.hits, 1):
            with st.container(border=True):
                st.markdown(f"**#{idx} {hit.doc_id}**  ·  {hit.section or '（无标题）'}")
                a, b, c = st.columns(3)
                a.metric("相似度", f"{hit.score:.3f}")
                b.metric("字符长度", hit.length)
                c.metric("切片", hit.chunk_id.split("#")[-1])
                with st.expander("查看切片原文", expanded=(idx == 1)):
                    st.text(hit.text)
                st.caption("一键标记 Badcase（自动写入 badcases_pool.jsonl）")
                mcols = st.columns(3)
                for mcol, (dtype, dname) in zip(mcols, DEFECT_TYPES.items()):
                    mcol.button(
                        f"🚩{dname}",
                        key=f"mark_{idx}_{dtype}",
                        on_click=_mark,
                        args=([h.to_dict() for h in result.hits], result.answer, result.query, dtype),
                        use_container_width=True,
                    )


if __name__ == "__main__":
    main()
