"""MVP 白盒调试工作台（Streamlit）。

职责：左右 1:1 分栏——左侧技师问答终端，右侧 RAG 白盒排雷透视窗；
      预设 5 个工业代码 Badcase 按钮，支持一键标记并写入 badcases_pool.jsonl。
运行：streamlit run coding/app_mvp_debugger.py
环境：本机 Streamlit 1.66.1 已实测可运行（/_stcore/health 返回 ok、首页 HTTP 200）；
      界面截图由 Edge 无头浏览器真实采集，非早期的静态 HTML 镜像。
"""
import json
from pathlib import Path

from mvp_config import MvpConfig
from mvp_ingest import MvpIngestor
from mvp_pipeline import MvpPipeline
from mvp_vectordb import MemoryVectorDB

BADCASE_PRESETS = ["ERR04", "ERR02", "KM1", "QF2", "BF红灯"]
DEFECT_LABELS = ["故障码语义漂移", "表格/安全框被切碎", "缺乏动态动作"]


class DebuggerApp:
    """白盒调试台业务逻辑封装（与 UI 渲染解耦，便于无 UI 环境复用）。"""

    def __init__(self) -> None:
        """启动时构建一次向量索引（17 份文档固定切块）。"""
        self.db = MemoryVectorDB()
        MvpIngestor().build_index(self.db)
        self.pipeline = MvpPipeline(self.db)

    def run_query(self, query: str) -> dict:
        """执行一次问答。

        参数：query —— 技师输入的故障描述或工业短代码。
        返回：含 answer / retrieved / observability 的可观测结果字典。
        """
        return self.pipeline.answer(query)

    def mark_badcase(self, result: dict, defect: str) -> Path:
        """把 Query、召回 Chunks、回复与缺陷类型追加写入 jsonl。

        参数：result —— run_query 的返回值；defect —— 现场排雷标记。
        返回：被写入的 badcases_pool.jsonl 路径。
        """
        record = {
            "query": result["query"],
            "retrieved": result["retrieved"],
            "generated_answer": result["answer"],
            "defect_label": defect,
            "observability": result["observability"],
        }
        path = MvpConfig.BADCASE_POOL
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
        return path


class StreamlitUI:
    """Streamlit 页面渲染封装：持有业务实例，避免散落的自由函数入口。"""

    def __init__(self, app: DebuggerApp) -> None:
        """参数：app —— 已完成索引构建的 DebuggerApp 实例。"""
        self.app = app
        self.st = None

    def _render_left(self, st) -> None:
        """渲染左侧『技师问答终端』并处理诊断提交。"""
        st.subheader("技师问答终端（面向『用』）")
        query = st.text_input("故障描述 / 短代码", "电机轴承温度过高怎么办？")
        preset = st.radio("预设 5 个工业代码 Badcase", BADCASE_PRESETS)
        if st.button("一键复现 Badcase"):
            query = preset
        if st.button("提交诊断"):
            result = self.app.run_query(query)
            st.write(result["answer"])
            st.caption(f"运行耗时 {result['observability']['latency_ms']} ms ｜ "
                       f"Token {result['observability']['token_in']}/"
                       f"{result['observability']['token_out']}")
            st.session_state["result"] = result

    def _render_right(self, st) -> None:
        """渲染右侧『RAG 白盒排雷透视窗』并支持 Badcase 留痕。"""
        st.subheader("RAG 白盒排雷透视窗（面向『看』）")
        result = st.session_state.get("result")
        if not result:
            return
        for i, chunk in enumerate(result["retrieved"], 1):
            with st.expander(f"Top-{i} {chunk['source_doc']} "
                             f"sim={chunk['similarity']}"):
                st.write(chunk["text"])
                st.caption(f"字符长度 {chunk['char_len']} ｜ 来源 {chunk['section']}")
        label = st.radio("现场排雷标记", DEFECT_LABELS)
        if st.button("🚩 标记为 Badcase 并留痕"):
            path = self.app.mark_badcase(result, label)
            st.success(f"已追加写入 {path}")

    def run(self) -> None:
        """页面入口：延迟导入 streamlit，设置布局并渲染左右分栏。"""
        import streamlit as st
        self.st = st
        st.set_page_config(page_title="MVP 白盒调试工作台", layout="wide")
        st.title("MVP 白盒调试工作台 · 通用 RAG 最小闭环")
        left, right = st.columns([1, 1])
        with left:
            self._render_left(st)
        with right:
            self._render_right(st)


if __name__ == "__main__":
    StreamlitUI(DebuggerApp()).run()
