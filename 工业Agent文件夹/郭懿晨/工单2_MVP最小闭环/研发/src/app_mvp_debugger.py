"""工单02 —— MVP 白盒调试工作台（Streamlit）。

左右分栏 1:1：
- 左侧【技师问答终端】：输入框 + 5 个预设 Badcase 按钮 + 回复 + 耗时/Token；
- 右侧【RAG 白盒透视窗】：Top-3 Chunk 卡片（来源/相似度/字符长度/内容）
  + 一键标记 Badcase（写入 badcases_pool.jsonl）。

运行：streamlit run app_mvp_debugger.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SRC = Path(__file__).resolve().parent
for p in (ROOT, SRC):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from badcase_pool import BadcasePool, DEFECT_TYPES   # noqa: E402
from mvp_pipeline import MvpRagPipeline               # noqa: E402

PRESET_BADCASES = [
    "主起升汇川变频器报 ERR04 怎么修？",
    "按周点检表要求，1号变频器的直流母线电压正常值是多少？接触器触头磨损限度是多少？",
    "主起升电机过热报警停机，怎么办？",
    "PLC 从站红灯闪烁掉线报 BF 红灯怎么处理？",
    "汇川变频器上电报 ERR04，主触点没吸合怎么搞？",
]

DEFECT_LABELS = {
    "CODE_DRIFT": "🚩标记为：故障码语义漂移",
    "CHUNK_BROKEN": "🚩标记为：表格/安全框被切碎",
    "NO_ACTION": "🚩标记为：缺乏动态动作",
}


class StreamlitDebugger:
    """把 MVP 流水线封装为可交互的白盒调试界面。"""

    def __init__(self) -> None:
        import streamlit as st  # 延迟导入，避免无 streamlit 环境（如单测）报错
        self.st = st
        self.pipeline = MvpRagPipeline()
        self.pool = BadcasePool()
        if "index_ready" not in st.session_state:
            with st.spinner("正在构建知识库索引（固定切块 + 稠密向量）..."):
                self.pipeline.build_index()
            st.session_state["index_ready"] = True

    def _left_panel(self, st) -> str:
        """左侧技师问答终端，返回本次要查询的问题。"""
        st.subheader("🧑‍🔧 技师问答终端")
        query = st.text_input("请输入故障描述或选择下方典型 Badcase：", key="query_input")
        st.caption("快速复现 - 预设工业代码 Badcase：")
        cols = st.columns(2)
        for i, preset in enumerate(PRESET_BADCASES):
            if cols[i % 2].button(preset, key=f"preset_{i}", use_container_width=True):
                query = preset
                st.session_state["last_query"] = preset
        # 若点击了预设，优先用 session_state 中记录的问题
        if st.session_state.get("last_query") and not query:
            query = st.session_state["last_query"]
        return query

    def _render_answer(self, st, result) -> None:
        """渲染模型回复与运行指标。"""
        st.markdown("**模型回复：**")
        st.write(result.answer)
        c1, c2, c3 = st.columns(3)
        c1.metric("运行耗时", f"{result.latency_ms:.0f} ms")
        c2.metric("Prompt Token", result.prompt_tokens)
        c3.metric("Completion Token", result.completion_tokens)

    def _render_chunks(self, st, result) -> None:
        """右侧白盒透视窗：Chunk 卡片 + 标记按钮。"""
        st.subheader("🔍 RAG 白盒排雷透视窗（Top-3）")
        for i, card in enumerate(result.chunks):
            with st.container(border=True):
                st.markdown(f"**#{i + 1} 📄 {card.source} · {card.section}**")
                m1, m2 = st.columns(2)
                m1.metric("余弦相似度", f"{card.score:.4f}")
                m2.metric("字符长度", card.char_len)
                st.code(card.content)
                # 三选一标记按钮
                btns = st.columns(3)
                for j, defect in enumerate(DEFECT_TYPES):
                    if btns[j].button(DEFECT_LABELS[defect], key=f"mark_{i}_{j}"):
                        self.pool.append(
                            query=result.query,
                            chunks=[c.to_dict() for c in result.chunks],
                            answer=result.answer,
                            defect_type=defect,
                            note=f"标记于第{i + 1}张卡片",
                        )
                        st.success(f"已写入 badcases_pool.jsonl（{defect}）")

    def render(self) -> None:
        """主渲染入口。"""
        st = self.st
        st.set_page_config(page_title="工业故障诊断 MVP 白盒调试台", layout="wide")
        st.title("🏭 工业设备故障诊断 · RAG MVP 白盒调试工作台")
        st.caption("工单02 通用 RAG 基线：固定切块 + 纯向量检索（保留缺陷供工单03对照）")

        left, right = st.columns([1, 1])
        with left:
            query = self._left_panel(st)
            if st.button("🔎 开始检索并回答", type="primary") and query:
                with st.spinner("检索+生成中..."):
                    result = self.pipeline.answer(query)
                st.session_state["last_result"] = result
            result = st.session_state.get("last_result")
            if result:
                self._render_answer(st, result)
        with right:
            result = st.session_state.get("last_result")
            if result:
                self._render_chunks(st, result)
            else:
                st.info("在左侧输入问题后，这里会展示召回 Chunk 的白盒视图。")
            st.divider()
            st.caption(f"已标记 Badcase：{self.pool.stats()}")


if __name__ == "__main__":
    StreamlitDebugger().render()
