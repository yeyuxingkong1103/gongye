"""RAG 三指标与文本工具的计算测试（确定性离线近似）。"""
import pytest

import text_utils as tu
from rag_eval import RagEvaluator


def test_keyword_coverage_and_content():
    """覆盖率：完全相同=1，完全不相关接近 0。"""
    assert tu.coverage("ERR04 加速过流", "ERR04 加速过流") > 0.9
    assert tu.coverage("轴承温度", "PLC 通讯掉站") < 0.2
    assert tu.content_coverage("港口门机 ERR04", "港口门机 ERR04 过流") > 0.9


def test_context_recall_exact_and_partial():
    """同源同章节=1；同源但章节不同按片段覆盖计分。"""
    ground = {"source": "a.md", "section": "案例 01", "snippet": "排查步骤：测电压、测绝缘"}
    exact = [{"source": "a.md", "section": "案例 01", "snippet": "任意内容"}]
    wrong = [{"source": "b.md", "section": "案例 09", "snippet": "无关内容"}]
    assert RagEvaluator._context_recall(ground, exact) == 1.0
    assert RagEvaluator._context_recall(ground, wrong) == 0.0
    assert RagEvaluator._context_recall(ground, []) == 0.0


def test_context_recall_same_source_partial():
    """同源不同章节时应返回 0~1 的中间分，而不是直接满分。"""
    ground = {"source": "a.md", "section": "案例 01", "snippet": "排查步骤：测电压、测绝缘"}
    retrieved = [{"source": "a.md", "section": "案例 02", "snippet": "排查步骤：测电压"}]
    score = RagEvaluator._context_recall(ground, retrieved)
    assert 0 < score < 1


def test_faithfulness():
    """回答原子陈述被上下文支撑的比例。"""
    retrieved = [{"snippet": "停电后验电，测量绕组绝缘电阻。"}]
    supported = "停电后验电。测量绕组绝缘电阻。"
    unsupported = "直接带电更换模块。无需停电验电。"
    assert RagEvaluator._faithfulness(supported, retrieved) >= 0.9
    assert RagEvaluator._faithfulness(unsupported, retrieved) <= 0.2


def test_relevance_formula():
    """相关性必须在 0~1，且正确回答高于答非所问。"""
    item = {"question": "港口门机 ERR04 怎么处理", "fault_code": "ERR04",
            "device_no": "EQ-PORT-CRANE-03", "ground_truth": "ERR04 加速运行过电流",
            "evidence": {"source": "a", "section": "b"}}
    good = {"answer_text": "ERR04 加速运行过电流，港口门机 EQ-PORT-CRANE-03 停电验电。",
            "code": "ERR04", "device_no": "EQ-PORT-CRANE-03"}
    bad = {"answer_text": "今日天气晴朗，适合户外活动。", "code": "ERR09",
           "device_no": "X"}
    retrieved = [{"snippet": "ERR04 加速运行过电流", "source": "a", "section": "b"}]
    good_score = RagEvaluator._relevance(item, good, retrieved, extractive=False)
    bad_score = RagEvaluator._relevance(item, bad, retrieved, extractive=False)
    assert 0 <= bad_score < good_score <= 1


def test_split_sentences():
    """中文句子切分与过短片段过滤。"""
    parts = tu.split_sentences("第一句内容足够长。第二句内容也很长！短。")
    assert len(parts) == 2
