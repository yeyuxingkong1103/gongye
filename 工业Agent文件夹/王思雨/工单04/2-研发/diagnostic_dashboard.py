"""工单04 多端交付 · 智能诊断控制台（Streamlit，PC/PAD/手机自适应）。

功能（对应工单04 任务4 多端应用要求）：
  1. 智能诊断  —— 端到端诊断 Agent，6 要素诊断 + LOTO/置信度/专家审核安全门 + 全链路 trace
  2. 工单追踪  —— 工单状态机可视化、专家审核、完工回填 → 知识沉淀（数据飞轮）
  3. 备件查询  —— ERP 库存实时查询
  4. SCADA 取数 —— 实时/历史曲线读数
  5. 链路监控  —— 最近诊断 trace + 慢节点 + 节点延迟分布（工单05）

运行：
  set PYTHONPATH=src
  streamlit run apps/diagnostic_dashboard.py --server.port 8502
"""
from __future__ import annotations

import sys
from pathlib import Path

import pandas as pd
import streamlit as st

_SRC = str(Path(__file__).resolve().parents[1] / "src")
if _SRC not in sys.path:
    sys.path.insert(0, _SRC)

from industrial_diag.agent.graph import run_diagnostic_agent  # noqa: E402
from industrial_diag.agent.tools.erp import query_spare_stock  # noqa: E402
from industrial_diag.agent.tools.scada import fetch_scada  # noqa: E402
from industrial_diag.monitor.trace import get_trace_store  # noqa: E402
from industrial_diag.workorder import service as wo_service  # noqa: E402

st.set_page_config(page_title="工业故障智能诊断控制台", layout="wide")
st.title("工业设备故障智能诊断与工单管理 · 控制台")

SAFE_FLOW = ["created", "dispatched", "accepted", "in_progress", "completed", "verified", "archived"]


def render_safety_gates(sc: dict):
    if not sc:
        return
    cols = st.columns(5)
    items = [
        ("Schema 校验", sc.get("schema_ok")),
        ("LOTO 一票否决", sc.get("loto_ok")),
        ("高风险拦截", not sc.get("high_risk", False)),
        ("置信度门", sc.get("confidence_gate")),
        ("注入防护", not sc.get("injection_blocked")),
    ]
    for c, (label, val) in zip(cols, items, strict=False):
        ok = val is True or (isinstance(val, str) and val == "通过")
        c.metric(label, "✓ 通过" if ok else "✗ 拦截")


def state_color(s: str) -> str:
    return {"created": "⚪", "dispatched": "🔵", "accepted": "🟢", "in_progress": "🟡",
            "completed": "🟠", "verified": "🟣", "archived": "⚫", "rejected": "🔴"}.get(s, "⚪")


tab_diag, tab_wo, tab_spare, tab_scada, tab_mon = st.tabs(
    ["智能诊断", "工单追踪", "备件查询", "SCADA 取数", "链路监控"])

# ============ Tab1: 智能诊断 ============
with tab_diag:
    query = st.text_area("故障描述 / 故障码 / 现场黑话", height=80,
                         placeholder="例：华东基地主起升汇川变频器报ERR04跳闸，启动不了")
    if st.button("开始诊断", type="primary"):
        with st.spinner("Agent 全链路运行中（检索→图谱→SCADA→诊断→工单→派工→记忆沉淀）…"):
            r = run_diagnostic_agent(query)
        st.session_state["diag"] = r

    r = st.session_state.get("diag")
    if r:
        sc = r.get("safety_check") or {}
        top = st.columns(4)
        top[0].metric("置信度", f"{r.get('confidence', 0):.2f}")
        top[1].metric("是否需专家", "是 🔴" if r.get("needs_human") else "否 🟢")
        top[2].metric("Trace 节点", len(r.get("trace", [])))
        top[3].metric("诊断耗时(ms)", round(sum(t.get("latency_ms", 0) for t in r.get("trace", [])), 1))
        render_safety_gates(sc)

        diag = r.get("diagnosis") or {}
        with st.expander("6 要素诊断结论", expanded=True):
            st.markdown(f"**故障现象**：{diag.get('symptom','')}")
            st.markdown(f"**根因分析**：{diag.get('root_cause','')}")
            st.markdown(f"**风险等级**：{diag.get('risk_level','')}")
            st.markdown(f"**处置措施**：\n{chr(10).join('- '+x for x in (diag.get('actions') or []))}")
            st.markdown(f"**LOTO 安全步骤**：\n{chr(10).join('- '+x for x in (diag.get('loto_steps') or []))}")
            sp = diag.get("spare_parts") or []
            st.markdown(f"**建议备件**：{', '.join(sp) if sp else '—'}")

        with st.expander("全链路 Trace（可观测性）"):
            tr = r.get("trace", [])
            df = pd.DataFrame([{"节点": t["node"], "耗时(ms)": round(t.get("latency_ms", 0), 1),
                                "输出摘要": str(t.get("output"))[:80]} for t in tr])
            st.dataframe(df, use_container_width=True, hide_index=True)

        wo = r.get("workorder_draft") or {}
        dispatch = r.get("dispatch_result") or {}
        c1, c2 = st.columns(2)
        with c1:
            st.markdown("#### 生成的工单")
            st.json(wo)
        with c2:
            st.markdown("#### EAM 派工结果")
            st.json(dispatch)

# ============ Tab2: 工单追踪 ============
with tab_wo:
    st.subheader("工单状态机追踪")
    st.markdown("状态流：" + " → ".join(f"{state_color(s)} {s}" for s in SAFE_FLOW))
    wo_id = st.text_input("工单号", value=(r.get("workorder_draft") or {}).get("workorder_id", "") if r else "")
    if st.button("查询工单"):
        wo = wo_service.get(wo_id) if wo_id else None
        if wo:
            st.session_state["wo"] = wo.to_dict()
        else:
            st.error("工单不存在")
    wo_dict = st.session_state.get("wo")
    if wo_dict:
        st.json(wo_dict)
        st.markdown("#### 推进工单状态（含专家审核 / 完工回填）")
        cur = wo_dict.get("status")
        nxt = [s for s in SAFE_FLOW if s != cur]
        to = st.selectbox("目标状态", nxt, index=0)
        by = st.text_input("操作人", "专家张工")
        note = st.text_input("审核 / 回填备注")
        root = st.text_input("实际根因（完工归档触发知识沉淀）")
        meas = st.text_input("实际处置措施（完工归档触发知识沉淀）")
        if st.button("推进状态", type="primary"):
            ok, reason, wo = wo_service.advance_status(wo_id, to, by=by, note=note)
            if ok and wo is not None and to in ("archived", "completed"):
                cid = wo_service.sediment_knowledge(wo, actual_root_cause=root or wo_dict.get("root_cause"),
                                                    actual_measure=meas, outcome="resolved")
                st.success(f"已推进至 {to}，并沉淀知识案例 id={cid}（数据飞轮）")
            elif ok:
                st.success(f"已推进至 {to}：{reason}")
            else:
                st.error(reason)

# ============ Tab3: 备件查询 ============
with tab_spare:
    st.subheader("ERP 备件库存查询")
    part = st.text_input("备件号 / 型号", "FF450R12KE4")
    wh = st.text_input("库区（可选）", "")
    if st.button("查询库存"):
        st.json(query_spare_stock(part, wh or None))

# ============ Tab4: SCADA 取数 ============
with tab_scada:
    st.subheader("SCADA 实时 / 历史读数")
    q = st.text_input("设备 / 故障码", "ERR04 主起升变频器")
    if st.button("取数"):
        st.json(fetch_scada(q))

# ============ Tab5: 链路监控 ============
with tab_mon:
    st.subheader("全链路 Trace 监控（工单05）")
    ts = get_trace_store()
    docs = ts.recent(20)
    if docs:
        df = pd.DataFrame([{
            "session_id": d.get("session_id"),
            "query": (d.get("query") or "")[:30],
            "节点数": len(d.get("trace", [])),
            "置信度": d.get("confidence"),
            "需专家": d.get("needs_human"),
        } for d in docs])
        st.dataframe(df, use_container_width=True, hide_index=True)
        sel = st.selectbox("选择 session 查看慢节点", [d.get("session_id") for d in docs])
        if sel:
            st.json({"slow_nodes": ts.slow_nodes(sel), "node_latency_stats": ts.node_latency_stats(sel)})
    else:
        st.info("暂无 trace 记录，先去「智能诊断」跑一次。")
