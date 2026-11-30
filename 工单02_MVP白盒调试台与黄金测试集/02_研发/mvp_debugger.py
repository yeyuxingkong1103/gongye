#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：白盒调试台核心逻辑。封装"提问 → 检索 → 模拟生成 → 耗时/Token 统计 → 打标留痕"。
         生成环节为规则模板演示，不使用真实 LLM 调用，所有统计数值标注为演示。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

import json
import os
import sys
import time
from typing import Any

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from mock_vector_db import MockVectorDB  # noqa: E402

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
BADCASE_PATH = os.path.join(BASE_DIR, "badcases_pool.jsonl")

VALID_DEFECTS = ("CODE_DRIFT", "CHUNK_BROKEN", "NO_ACTION")


class MVPDebugger:
    """白盒调试器：对外提供 answer() 问答与 mark_badcase() 打标留痕。"""

    # 5 个预设 Badcase 按钮，任何人点击都能复现同类缺陷
    BADCASE_PRESETS: list[tuple[str, str]] = [
        ("① ERR04语义漂移", "主起升汇川变频器报 ERR04 怎么修？需带什么备件？"),
        ("② ERR02欠压混淆", "2号变频器报ERR02欠压，母线电压怎么测？"),
        ("③ 表格被切碎", "按周点检表要求，1号变频器直流母线电压正常值多少？触头磨损限度多少？"),
        ("④ 安全框丢失", "电机过热报警，直接打开柜门拆输出U/V/W铜排怎么操作？"),
        ("⑤ 缺乏动态动作", "主起升电机过热报警停机怎么办？温度到底是115℃还是传感器误报？"),
    ]

    def __init__(self, db: MockVectorDB | None = None) -> None:
        """初始化调试器，注入向量库实例。"""
        self.db = db if db is not None else MockVectorDB()

    def _mock_generate(self, query: str, chunks: list[dict[str, Any]]) -> str:
        """
        规则模板模拟 LLM 生成（演示用，非真实模型调用）。
        当短码发生漂移时，刻意输出错误建议以暴露缺陷。
        """
        if not chunks:
            return "（演示）知识库无召回内容，无法给出建议。"
        top = chunks[0]
        q_code = self.db.detect_code(query)
        # 缺陷一：ERR04 被召成 ERR02，模型依据错误片段输出"检查母线电压"
        if q_code and top["code"] and q_code != top["code"]:
            return (
                f"（演示·语义漂移）根据召回的《{top['doc']}》{top['section']}："
                f"{top['content'][:60]}……建议您先检查电网进线母线电压是否正常。"
                "【注意：本次召回的是邻近故障码片段，实际应查 ERR04 过流，此处为故意保留的基线缺陷】"
            )
        # 缺陷三：无动态数据，输出散文式建议
        if "过热" in query or "温度" in query:
            return (
                "（演示·缺乏动态动作）主起升电机过热可能是由于负载过重、冷却风机损坏或轴承卡涩造成的。"
                "建议您：1. 检查负载情况；2. 检查冷却风机是否旋转；3. 摸一摸电机外壳是否发烫；"
                "4. 准备好维修工具后报备维修。【MVP 不调用 Scada-LTS 实时测点】"
            )
        return (
            f"（演示·规则模板）参考《{top['doc']}》{top['section']}：{top['content'][:80]}……"
            "请按文档步骤排查，并核对源文档章节。"
        )

    @staticmethod
    def _count_tokens(text: str) -> int:
        """粗略 Token 统计（演示）：中文按 1.5 字符/Token 折算。"""
        return int(len(text) / 1.5) + 32

    def answer(self, query: str) -> dict[str, Any]:
        """
        执行一次完整问答：检索 Top-3 → 生成回复 → 统计耗时与 Token。
        :param query: 用户提问。
        :return: 含 answer / sources / trace / top_chunks 的结果字典。
        """
        start = time.perf_counter()
        chunks = self.db.search(query, top_k=3)
        answer_text = self._mock_generate(query, chunks)
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        trace = {
            "latency_ms": latency_ms,
            "token_count": self._count_tokens(query + answer_text),
            "dim": self.db.dim,
            "metric": self.db.metric,
            "index_type": self.db.index_type,
        }
        return {
            "query": query,
            "answer": answer_text,
            "sources": [{"doc": c["doc"], "section": c["section"]} for c in chunks],
            "trace": trace,
            "top_chunks": chunks,
        }

    def mark_badcase(self, result: dict[str, Any], defect_type: str,
                     note: str = "", path: str = BADCASE_PATH) -> dict[str, Any]:
        """
        将一次问答打标为 Badcase 并追加写入 jsonl（留痕）。
        :param result: answer() 返回的结果。
        :param defect_type: CODE_DRIFT / CHUNK_BROKEN / NO_ACTION。
        :param note: 技师备注。
        :param path: jsonl 输出路径。
        :return: 打标回执。
        """
        if defect_type not in VALID_DEFECTS:
            raise ValueError(f"非法缺陷类型: {defect_type}")
        existing = self.load_badcases(path)
        badge_id = f"BADGE-{len(existing) + 1:04d}"
        record = {
            "badge_id": badge_id,
            "query": result["query"],
            "retrieved_chunks": result["top_chunks"],
            "generated_answer": result["answer"],
            "defect_type": defect_type,
            "note": note,
            "latency_ms": result["trace"]["latency_ms"],
        }
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        return {"badge_id": badge_id, "written_to": path, "total_badcases": len(existing) + 1}

    @staticmethod
    def load_badcases(path: str = BADCASE_PATH) -> list[dict[str, Any]]:
        """读取现有 Badcase 池；文件不存在时返回空列表。"""
        if not os.path.exists(path):
            return []
        with open(path, encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]


if __name__ == "__main__":
    d = MVPDebugger()
    r = d.answer(d.BADCASE_PRESETS[0][1])
    print("回复:", r["answer"][:120])
    print("耗时(ms):", r["trace"]["latency_ms"], "Token:", r["trace"]["token_count"])
    print("Top1:", r["top_chunks"][0]["chunk_id"], r["top_chunks"][0]["cosine"])
