# -*- coding: utf-8 -*-
"""
MVP 白盒调试工作台（Streamlit）
==============================
工单02 要求的三块能力：
    1. 极简对话：1:1 复刻"设备诊断问答窗"，保留 Token 消耗与耗时；
    2. 白盒视图：右侧展示 Top-3 召回片段，标注相似度、字符数、来源，可展开全文；
    3. 现场排雷标记：人工打标 CODE_DRIFT / CHUNK_BROKEN / DATA_SILO，一键追加 badcases_pool.jsonl。

启动：
    streamlit run app_mvp_debugger.py --server.port 18501
"""
import json
import sys
from datetime import datetime
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

from src.mvp_rag.config import SETTINGS      # noqa: E402
from src.mvp_rag.pipeline import MvpPipeline  # noqa: E402

DEFECT_LABELS = {
    "CODE_DRIFT": "🚩 故障码语义漂移",
    "CHUNK_BROKEN": "🚩 表格/安全框被切碎",
    "DATA_SILO": "🚩 缺乏动态动作",
}


@st.cache_resource(show_spinner="正在构建向量索引…")
def get_pipeline() -> MvpPipeline:
    """全进程只建一次索引，避免每次交互重复向量化。"""
    pl = MvpPipeline()
    pl.build_index()
    return pl


def init_state():
    """初始化会话状态：对话列表、最近一次结果、已打标计数。"""
    st.session_state.setdefault("messages", [])
    st.session_state.setdefault("last", None)
    st.session_state.setdefault("marked", 0)


def render_metrics(result):
    """顶部指标条：耗时、Token、生成模式。"""
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("端到端耗时", "%.0f ms" % result.latency_ms)
    c2.metric("Prompt Token", result.prompt_tokens)
    c3.metric("回答 Token", result.completion_tokens)
    c4.metric("生成模式", "API" if result.mode == "api" else "离线模板")


def render_chunks(result):
    """右侧白盒视图：Top-3 召回片段卡片。"""
    st.markdown("#### 白盒检索视图 · Top-3")
    for rank, hit in enumerate(result.hits, start=1):
        with st.container(border=True):
            head = "**#%d ｜ 相似度 %.3f ｜ %d 字**" % (rank, hit.score, hit.chunk.char_len)
            st.markdown(head)
            st.caption("来源：%s ｜ 片段序号：%d ｜ 起始偏移：%d"
                       % (hit.chunk.source, hit.chunk.chunk_index, hit.chunk.start))
            preview = hit.chunk.text[:120].replace("\n", " ")
            st.text(preview + ("…" if hit.chunk.char_len > 120 else ""))
            with st.expander("展开完整片段（%d 字）" % hit.chunk.char_len):
                st.code(hit.chunk.text, language="markdown")


def render_mark_buttons(result):
    """现场排雷：人工打标三个缺陷类型，落盘到 badcases_pool.jsonl。"""
    st.markdown("#### 现场排雷打标")
    cols = st.columns(3)
    for col, (key, label) in zip(cols, DEFECT_LABELS.items()):
        if col.button(label, key="mark_%s" % key, use_container_width=True):
            pl = get_pipeline()
            pl.append_badcase(result, defect_type=key, note="人工打标")
            st.session_state["marked"] += 1
            st.toast("已追加到 badcases_pool.jsonl：%s" % key, icon="✅")
    st.caption("已打标：%d 条 ｜ 缺陷池文件：data/badcases_pool.jsonl" % st.session_state["marked"])

    export = {
        "query": result.query,
        "answer": result.answer,
        "retrieved_chunks": [h.to_dict() for h in result.hits],
        "exported_at": datetime.now().isoformat(timespec="seconds"),
    }
    st.download_button("下载本次高亮留痕（JSON）", data=json.dumps(export, ensure_ascii=False, indent=2),
                       file_name="highlight_%s.json" % datetime.now().strftime("%H%M%S"),
                       mime="application/json", use_container_width=True)


def ask(question: str):
    """执行一次问答，并把结果放进会话状态。"""
    if not question.strip():
        return
    pl = get_pipeline()
    with st.spinner("诊断中…"):
        result = pl.query(question.strip())
    st.session_state["messages"].append(("user", question.strip()))
    st.session_state["messages"].append(("bot", result.answer))
    st.session_state["last"] = result


def main():
    st.set_page_config(page_title="工业故障诊断 MVP 白盒调试台", page_icon="🔧", layout="wide")
    init_state()

    st.title("工业设备故障诊断 · MVP 白盒调试台")
    st.caption("基线链路：固定 500/50 切块 → 1024 维向量 → HNSW 余弦 → Top-3 → 简单 Prompt 生成"
               "（无混合检索 / 无图谱 / 无安全拦截，用于暴露缺陷）")

    left, right = st.columns([1, 1], gap="large")

    with left:
        st.markdown("#### 现场提问")
        st.write("先用下方 5 个预置 Badcase 复现问题，再自由提问：")
        # 5 个预置 Badcase 按钮（两行排列）
        for row in (SETTINGS.preset_badcases[:3], SETTINGS.preset_badcases[3:]):
            cols = st.columns(len(row))
            for col, (tag, text) in zip(cols, row):
                if col.button(tag, key="preset_%s" % tag, use_container_width=True):
                    ask(text)
                    st.rerun()

        with st.form("ask_form", clear_on_submit=True):
            q = st.text_input("输入问题", placeholder="例如：主起升变频器报 ERR04 怎么修？")
            if st.form_submit_button("发送", use_container_width=True):
                ask(q)
                st.rerun()

        if st.session_state["last"]:
            render_metrics(st.session_state["last"])
            st.markdown("#### 回答")
            st.markdown(st.session_state["last"].answer)
        else:
            st.info("尚未提问。点击上方预置按钮即可复现基线缺陷。")

        with st.expander("对话历史（%d 轮）" % (len(st.session_state["messages"]) // 2)):
            for role, text in st.session_state["messages"]:
                st.markdown("**%s**：%s" % ("🧑‍🔧 技师" if role == "user" else "🤖 Agent", text))

    with right:
        if st.session_state["last"]:
            render_chunks(st.session_state["last"])
            st.divider()
            render_mark_buttons(st.session_state["last"])
        else:
            st.markdown("#### 白盒检索视图 · Top-3")
            st.caption("提问后在此展示召回片段的相似度、字符数与来源，用于判断缺陷类型。")
            st.markdown("- **CODE_DRIFT**：提问 ERR04，召回 ERR02 的案例\n"
                        "- **CHUNK_BROKEN**：召回正确文档，但表格/安全框被切成两半\n"
                        "- **DATA_SILO**：答得像科普，没有动态数据、也没有可执行动作")

    # 页脚：版本与配置
    st.divider()
    stats = get_pipeline().stats()
    st.caption("索引：%s 个切片 / %d 份文档 ｜ 嵌入：%s ｜ 切块：%d/%d ｜ Top-K：%d ｜ 维度：%d"
               % (stats["index"].get("chunks", 0), stats["assets"].get("files", 0),
                  stats["embedder"], stats["chunk_size"], stats["chunk_overlap"],
                  stats["top_k"], stats["dim"]))


if __name__ == "__main__":
    main()
