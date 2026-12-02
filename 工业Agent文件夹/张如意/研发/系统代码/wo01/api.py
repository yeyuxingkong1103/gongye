"""工单01 API：产业认知与架构规格查询。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi import APIRouter
from src.analysis import build_all

META = {
    "id": "wo01",
    "track": "cognition",
    "title": "工单01 · 产业认知与架构规格书",
    "work_order": "工单01：【产业认知型工单】母胎产品解构、数据盘点与架构规格书制定.pdf",
    "opening": "母胎产品解构、17份数据资产盘点、SCADA/ERP/EAM接口契约、业务泳道图与Agent架构图",
    "samples": [
        {"q": "盘点知识库有多少文档和故障案例？", "expect": "17份业务MD、50案例、8大目录"},
        {"q": "四大核心业务模块是什么？", "expect": "知识库底座→混合检索图谱→诊断Agent→工单飞轮"},
        {"q": "ERR04在真实教学知识库里存在吗？", "expect": "不存在，属母胎MOCK扩展设定"},
    ],
    "acceptance": [
        {"item": "数据资产盘点覆盖8大目录17+文档", "method": "GET /api/wo01/inventory"},
        {"item": "角色痛点表4类角色", "method": "GET /api/wo01/analysis"},
        {"item": "SCADA/ERP/EAM接口契约", "method": "GET /api/wo01/interfaces"},
        {"item": "Mermaid业务泳道图+架构图", "method": "GET /api/wo01/diagrams"},
    ],
}

router = APIRouter(prefix="/api/wo01", tags=["wo01"])
_CACHE: dict = {}


def _data() -> dict:
    if not _CACHE:
        _CACHE.update(build_all())
    return _CACHE


@router.get("/inventory")
def inventory():
    return _data()["asset_inventory"]


@router.get("/cases")
def cases():
    return _data()["fault_case_stats"]


@router.get("/roi")
def roi():
    return _data()["roi_baseline"]


@router.get("/interfaces")
def interfaces():
    return _data()["interfaces"]


@router.get("/diagrams")
def diagrams():
    return _data()["diagrams"]


@router.get("/analysis")
def analysis():
    return _data()


def chat_turn(query: str, session_id: str = "default") -> dict:
    d = _data()
    q = query.strip()
    if "多少" in q and ("文档" in q or "盘点" in q or "资产" in q):
        inv = d["asset_inventory"]
        answer = (f"真实教学知识库覆盖 {inv['total_categories']} 大业务目录、{inv['total_docs']} 份业务 Markdown；"
                  f"故障案例库含 {d['fault_case_stats']['total_cases']} 个案例（电机/PLC/伺服/通讯/传感器各10）。")
    elif "模块" in q and ("核心" in q or "四" in q):
        answer = ("四大核心模块端到端闭环：①工业级多模态知识库底座；②高精准混合检索与知识图谱增强引擎；"
                  "③结构化故障诊断Agent；④工单智能生成、派工与数据飞轮闭环。")
    elif "ERR" in q.upper() or "存在" in q:
        present = d["fault_case_stats"]["err_codes_present"]
        answer = ("诚实结论：真实教学知识库中 ERR04/ERR02/ERR05/KM1/QF2/IGBT/汇川 出现次数均为 0，"
                  f"实测={present}。工单设定的『案例14 起升变频器ERR04』属母胎产品设定（MOCK扩展案例），"
                  "教学库案例14实为『PLC掉电后数据丢失』，不得混为一谈。")
    elif "接口" in q or "SCADA" in q.upper() or "ERP" in q.upper():
        answer = ("SCADA：GET /api/point_value/getValue/{xid} 取测点+质量位，GET /api/events/search 取活跃告警；"
                  "ERP：入参 part_no+site_id，返回库存/安全线/跨仓；EAM：POST /api/eam/v1/workorder/"
                  "create_and_dispatch，承接6大要素JSON。本机无Java未真部署，契约已定义并标MOCK。")
    else:
        answer = ("我是工单01产业认知助手，可回答：数据资产盘点、四大核心模块、6大ROI指标、"
                  "SCADA/ERP/EAM接口契约、黑话映射、LOTO安全红线、母胎与教学数据口径差异。")
    return {"answer": answer, "trace": {"module": "wo01", "source": d["fault_case_stats"]["data_status"]},
            "data": {"inventory_total": d["asset_inventory"]["total_docs"],
                     "cases": d["fault_case_stats"]["total_cases"]}}
