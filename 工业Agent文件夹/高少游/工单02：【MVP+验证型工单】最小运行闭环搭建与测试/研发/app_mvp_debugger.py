# -*- coding: utf-8 -*-
"""Streamlit 白盒调试台：分块原文 / 向量ID / Top3 / Prompt 四视图。
未安装 streamlit 时自动降级为命令行输出，便于离线验收。"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from src.mvp_pipeline import MvpPipeline
from src.prompts import build

PIPE = MvpPipeline(ROOT / "data" / "knowledge_base")


def payload(query):
    recs = PIPE.search(query, 3)
    return {"query": query, "chunks": len(PIPE.chunks),
            "top3": [{"doc": r["meta"]["doc_name"], "chunk_id": r["chunk_id"],
                      "score": round(r["score"], 4), "text": r["text"][:400]} for r in recs],
            "prompt": build(query, recs)}


def main():
    try:
        import streamlit as st
    except Exception:
        print(payload("变频器 ERR04 加速过流怎么排查")["top3"])
        return
    st.set_page_config(page_title="MVP 白盒调试台", layout="wide")
    st.title("IFD-Agent MVP 白盒调试台")
    q = st.text_input("问题", "变频器 ERR04 加速过流怎么排查？")
    if q:
        p = payload(q)
        c1, c2, c3 = st.columns(3)
        c1.metric("知识块", p["chunks"]); c2.metric("Top3", len(p["top3"]))
        c3.metric("Prompt 字数", len(p["prompt"]))
        for r in p["top3"]:
            with st.expander(f"{r['doc']} · {r['chunk_id']} · {r['score']}"):
                st.write(r["text"])
        st.code(p["prompt"])


if __name__ == "__main__":
    main()
