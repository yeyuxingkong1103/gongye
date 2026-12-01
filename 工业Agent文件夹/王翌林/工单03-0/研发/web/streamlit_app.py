# -*- coding: utf-8 -*-
"""工单03-0 验收演示台：诊断 / 证据链 / 工单 / 追溯 / 工具与指标。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "研发" / "src"))

from indus_agent.common.config import CONFIG  # noqa: E402
from indus_agent.context import get_context  # noqa: E402

st.set_page_config(page_title="工业故障诊断与工单管理 Agent", layout="wide")
st.title("工业设备故障智能诊断与工单管理 Agent")
st.caption("工单03-0 · 多模态知识工程 + 混合检索 + 图谱 + SCADA + ERP/EAM 闭环")


@st.cache_resource(show_spinner="加载检索器 / 图谱 / 诊断引擎…")
def ctx():
    return get_context()


C = ctx()

with st.sidebar:
    st.header("输入")
    query = st.text_area("技师描述", value="主起升汇川变频器跳红灯报04，设备启动不了，帮我分析原因，需要换什么备件，并安排维修人员。", height=120)
    session = st.text_input("会话 ID（用于中断恢复）", value="UI-DEMO-001")
    role = st.selectbox("角色", ["technician", "supervisor", "expert", "admin"])
    mode = st.radio("运行模式", ["仅诊断", "端到端闭环"])
    run = st.button("开始", type="primary", use_container_width=True)

if run:
    with st.spinner("运行中…"):
        if mode == "仅诊断":
            import asyncio
            state = asyncio.run(C.engine.diagnose_async(query, session, role))
            st.session_state["result"] = state
            st.session_state["e2e"] = None
        else:
            import asyncio
            st.session_state["e2e"] = asyncio.run(C.flow.run(query, session, role))
            st.session_state["result"] = None

e2e = st.session_state.get("e2e")
state = st.session_state.get("result")
payload = e2e["diagnosis"] if e2e else (state["result"] if state else None)

if payload:
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("故障码", payload["fault_classification"]["fault_code"] or "—")
    c2.metric("置信度", f"{payload['confidence_score']:.2f}")
    c3.metric("证据条数", len(payload["evidence_sources"]))
    c4.metric("数据状态", payload["data_status"])
    if payload["confidence_score"] < CONFIG.CONFIDENCE_THRESHOLD:
        st.warning("置信度低于 0.75：已强制转人工审核，不进入自动派工。")
    if payload["data_status"] == "MOCK":
        st.info("SCADA / ERP 为 Mock 数据，已在证据中逐条标记 data_status=MOCK。")

    tabs = st.tabs(["六要素 JSON", "证据链", "维修步骤与安全", "工单与派工", "追溯", "工具与指标"])
    with tabs[0]:
        st.json(payload)
    with tabs[1]:
        st.dataframe(payload["evidence_sources"], use_container_width=True)
        if e2e:
            st.subheader("知识图谱关系路径")
            st.json(C.graph.fault_facts(payload["fault_classification"]["fault_code"]))
    with tabs[2]:
        st.dataframe(payload["repair_steps_with_safety"], use_container_width=True)
        st.success("首步 LOTO：" + ("通过" if payload["repair_steps_with_safety"][0]["is_safety_warning"] else "未通过"))
        if payload.get("safety_check"):
            st.json(payload["safety_check"])
    with tabs[3]:
        if e2e:
            st.subheader("EAM 工单")
            st.json(e2e["workorder"])
            st.subheader("ERP 备件与调拨草稿")
            st.json(e2e["erp"])
            st.subheader("派工推荐")
            st.json(e2e["dispatch"])
        else:
            st.info("请切换到“端到端闭环”模式运行。")
    with tabs[4]:
        if e2e and e2e.get("workorder", {}).get("workorder_id"):
            wid = e2e["workorder"]["workorder_id"]
            st.json(C.flow.wo.trace(wid))
            st.subheader("Agent 交接")
            st.dataframe(e2e["handoffs"], use_container_width=True)
            st.subheader("知识飞轮")
            st.json(e2e.get("flywheel"))
        else:
            st.info("端到端运行后可查看。")
    with tabs[5]:
        st.subheader("MCP 工具清单")
        st.dataframe(C.flow.router.list_tools(), use_container_width=True)
        st.subheader("工具选择准确率（硬编码 vs MCP）")
        st.json(C.flow.router.tool_selection_eval())
        path = CONFIG.ACCEPTANCE_RESULT
        if path.exists():
            st.subheader("验收指标")
            st.dataframe(json.loads(path.read_text(encoding="utf-8"))["metrics"], use_container_width=True)
else:
    st.info("在左侧输入故障描述并点击“开始”。")
