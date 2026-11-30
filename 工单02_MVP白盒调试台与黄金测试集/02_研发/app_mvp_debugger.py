#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：Streamlit 白盒调试工作台原型 app_mvp_debugger.py。
         左右 1:1 分栏：左【技师问答终端】（输入框 + 5个Badcase按钮 + 回复 + 耗时/Token），
         右【RAG白盒排雷透视窗】（Top-3 Chunk 卡片 + 一键打标写入 badcases_pool.jsonl）。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
运行：streamlit run app_mvp_debugger.py
"""
from __future__ import annotations

import os
import sys
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import streamlit as st  # noqa: E402

from mvp_debugger import BADCASE_PATH, VALID_DEFECTS, MVPDebugger  # noqa: E402

DEFECT_LABELS = {
    "CODE_DRIFT": "故障码语义漂移",
    "CHUNK_BROKEN": "表格/安全框被切碎",
    "NO_ACTION": "缺乏动态动作",
}


class DebuggerApp:
    """Streamlit 页面编排类：负责分栏布局与交互状态管理。"""

    def __init__(self) -> None:
        """初始化调试器与会话状态。"""
        self.debugger = MVPDebugger()
        if "result" not in st.session_state:
            st.session_state.result = None
        if "query" not in st.session_state:
            st.session_state.query = ""

    def render_header(self) -> None:
        """渲染页面标题与指标摘要。"""
        st.set_page_config(page_title="MVP 白盒调试台", layout="wide")
        st.title("工单02 · 工业设备故障诊断 MVP 白盒调试工作台")
        st.caption("纯向量检索基线 | Dense-only Top-3 | 1024维 | HNSW+Cosine | 故意保留通用RAG缺陷")

    def _on_badcase_click(self, query: str) -> None:
        """点击预设 Badcase 按钮：填充提问框。"""
        st.session_state.query = query

    def render_left(self) -> None:
        """渲染左栏【技师问答终端】。"""
        st.subheader("🖥️ 技师问答终端（面向用）")
        st.text_input("输入故障描述或短码：", key="query", placeholder="例：主起升变频器报ERR04怎么修？")
        st.markdown("**预设 Badcase 按钮（点击可复现同类缺陷）**")
        cols = st.columns(2)
        for i, (label, preset_query) in enumerate(self.debugger.BADCASE_PRESETS):
            with cols[i % 2]:
                if st.button(label, use_container_width=True):
                    self._on_badcase_click(preset_query)
        if st.button("▶ 发送提问", type="primary"):
            st.session_state.result = self.debugger.answer(st.session_state.query)
        result: dict[str, Any] | None = st.session_state.result
        if result:
            st.markdown("**模型回复（演示·规则模板，非真实LLM）**")
            st.info(result["answer"])
            trace = result["trace"]
            st.metric("端到端耗时(ms)", trace["latency_ms"])
            st.metric("Token 消耗(演示)", trace["token_count"])
            st.caption(f"溯源文档：{', '.join(s['doc'] for s in result['sources'])}")

    def render_right(self) -> None:
        """渲染右栏【RAG白盒排雷透视窗】。"""
        st.subheader("🔍 RAG 白盒排雷透视窗（面向看）")
        result: dict[str, Any] | None = st.session_state.result
        if not result:
            st.write("发送提问后，这里将展示 Top-3 召回 Chunk 卡片。")
            return
        for chunk in result["top_chunks"]:
            with st.container(border=True):
                st.markdown(
                    f"**Top{chunk['rank']} · {chunk['chunk_id']}** — `{chunk['doc']}`"
                )
                st.caption(f"章节：{chunk['section']}")
                c1, c2, c3 = st.columns(3)
                c1.metric("Cosine 相似度", chunk["cosine"])
                c2.metric("字符长度", chunk["char_len"])
                c3.metric("主导故障码", chunk["code"] or "-")
                st.code(chunk["content"][:300], language="markdown")
                st.markdown("**现场排雷：一键打标**")
                bcols = st.columns(3)
                for j, defect in enumerate(VALID_DEFECTS):
                    with bcols[j]:
                        if st.button(f"🚩 {DEFECT_LABELS[defect]}", key=f"{chunk['chunk_id']}_{defect}"):
                            receipt = self.debugger.mark_badcase(
                                result, defect, note=f"来自Chunk {chunk['chunk_id']} 的人工打标"
                            )
                            st.success(f"已写入 {receipt['written_to']}（累计 {receipt['total_badcases']} 条）")
        st.caption(f"Badcase 池路径：{BADCASE_PATH}")

    def run(self) -> None:
        """启动页面：左右 1:1 分栏。"""
        self.render_header()
        left, right = st.columns([1, 1])
        with left:
            self.render_left()
        with right:
            self.render_right()


if __name__ == "__main__":
    DebuggerApp().run()
