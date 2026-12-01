"""03-3 单元测试：NLU、检索、图谱、诊断全链路、记忆、JSON Schema。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.graph.builder import run_diagnosis
from app.models import DiagnosisOutput
from app.nlu import get_nlu
from app.services.memory import get_memory
from app.tools.kg import get_kg
from app.tools.rag import search_knowledge


def test_black_slang_and_entities():
    nlu = get_nlu()
    parsed = nlu.parse("门机03号主起升跳红灯报04，启动不了")
    assert parsed["device_id"] == "EQ-PORT-CRANE-03"
    assert parsed["fault_code"] == "ERR04"
    assert parsed["intent"] == "diagnosis"
    assert "设备无法启动" in parsed["normalized_query"]


def test_fault_code_by_device_type():
    nlu = get_nlu()
    assert nlu.parse("二车间3#驱动变频器报F0001过流")["fault_code"] == "F0001"
    assert nlu.parse("门机07号变频器报14")["fault_code"] == "ERR14"


def test_hybrid_retrieval_hits_relevant_section():
    hits = search_knowledge("IGBT 模块过流 故障码 ERR04", k=3, fault_name="加速运行过电流")
    assert hits
    assert any("过流" in hit.content or "ERR04" in hit.content for hit in hits)
    assert all(0 <= hit.score <= 1 for hit in hits)


def test_kg_relations_and_causes():
    result = get_kg().query("EQ-PORT-CRANE-03", "ERR04")
    assert result.fault_name == "加速运行过电流"
    assert len(result.candidate_causes) >= 3
    assert any("IGBT" in cause["candidate"] for cause in result.candidate_causes)


def test_diagnosis_schema_and_safety_first_step():
    result = run_diagnosis("主起升汇川变频器跳红灯报04，设备启动不了")
    diagnosis = result["state"]["diagnosis"]
    parsed = DiagnosisOutput.model_validate(diagnosis)
    assert parsed.confidence_score > 0.75
    assert parsed.repair_steps_with_safety[0].is_safety_warning
    assert "停电" in parsed.repair_steps_with_safety[0].action
    assert parsed.required_spares


def test_low_confidence_requires_review():
    result = run_diagnosis("主起升变频器跳红灯04，SCADA看不到数据，能直接判断是IGBT坏了吗",
                           scada_mode="off")
    diagnosis = result["state"]["diagnosis"]
    assert diagnosis["confidence_score"] < 0.75
    assert diagnosis["review"]["status"] in ("PENDING_EXPERT", "APPROVED")
    assert diagnosis["data_authenticity"]["scada"] == "UNAVAILABLE"


def test_memory_write_and_search():
    memory = get_memory()
    memory.long.write("EQ-PORT-CRANE-03", "FAULT_CASE", "门机03号 ERR04 IGBT 温度过高案例",
                      source="unit-test", verified=True)
    hits = memory.long.search("EQ-PORT-CRANE-03", "ERR04 IGBT 温度", top_k=3)
    assert hits and hits[0]["source_type"] == "MEMORY"


def test_chitchat_branch():
    result = run_diagnosis("你好，今天天气不错")
    assert result["state"]["status"] == "NEED_MORE_INFO"
