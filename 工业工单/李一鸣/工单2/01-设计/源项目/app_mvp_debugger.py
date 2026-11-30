"""Optional Streamlit MVP white-box debugger. Run with streamlit run app_mvp_debugger.py."""

import asyncio

import streamlit as st

from app import core

st.set_page_config(page_title="工业RAG MVP白盒", layout="wide")
st.title("工业RAG MVP白盒调试工作台")
st.warning("本地词项代理演示。未连接BGE、向量数据库或生成模型；不能作为工单02的BGE实测基线。")
left, right = st.columns([1, 1])
with left:
    st.subheader("技师问答终端")
    presets = [
        "汇川变频器ERR04怎么处理？",
        "KM1吸不上怎么办？",
        "PLC从站BF红灯闪烁掉线",
        "电机轴承温度高",
        "全厂失电后能否直接合闸？",
    ]
    for value in presets:
        if st.button(value):
            st.session_state.query = value
    query = st.text_area("故障描述", key="query")
    if st.button("运行Dense-only基线"):
        st.session_state.result = asyncio.run(core.search(query, "baseline", False))
        st.session_state.answer = "未接入生成模型。请核对右侧召回证据，无法据此生成确定性维修结论。"
    if "result" in st.session_state:
        st.write(st.session_state.answer)
        st.metric("耗时(ms)", st.session_state.result["elapsed_ms"])
        st.metric("本地Token估算", st.session_state.result["token_estimate"])
with right:
    st.subheader("RAG白盒排雷透视窗")
    result = st.session_state.get("result", {})
    for item in result.get("results", []):
        chunk = item["chunk"]
        with st.expander(chunk["section"], expanded=True):
            st.caption(chunk["source"])
            st.write(
                {
                    "cosine_proxy": item["dense_score"],
                    "char_length": chunk["char_length"],
                    "chunk_id": chunk["chunk_id"],
                }
            )
            st.text(chunk["text"])
    for label, category in [
        ("故障码语义漂移", "CODE_DRIFT"),
        ("表格/安全框被切碎", "CHUNK_BROKEN"),
        ("缺乏动态动作", "NO_ACTION"),
    ]:
        if st.button("标记：" + label):
            core.record_badcase(
                {
                    "query": query,
                    "category": category,
                    "severity": "P2",
                    "retrieved_chunks": result.get("results", []),
                    "answer": st.session_state.get("answer"),
                }
            )
            st.success("已写入badcases_pool.jsonl")
