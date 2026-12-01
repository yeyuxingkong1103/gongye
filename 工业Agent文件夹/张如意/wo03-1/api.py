"""工单03-1 API：工业多模态知识工程与产业知识资产构建。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))          # delivery 根（common）
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))         # wo03-1/src

from fastapi import APIRouter
from common.trace import Tracer
from pipeline import build_all

META = {
    "id": "wo03-1",
    "track": "intelligence",
    "title": "工单03-1 · 工业多模态知识工程与产业知识资产构建",
    "work_order": "工单03-1：工业多模态知识工程与产业知识资产构建.pdf",
    "opening": "真实教学库17份文档盘点、固定/锚点/Parent-Child三方Hit@3对比、实体抽取与needs_review队列、五元组Neo4j Cypher图谱",
    "samples": [
        {"q": "知识库盘点了多少份文档、多少类？", "expect": "8大目录17份业务MD，带来源哈希"},
        {"q": "三种切块的Hit@3分别是多少？", "expect": "固定/锚点/Parent-Child实测对比表"},
        {"q": "图谱有多少实体和关系？", "expect": "五元组设备-故障-根因-措施-备件，全部来自案例原文"},
    ],
    "acceptance": [
        {"item": "资产盘点覆盖8大目录17份文档且可溯源", "method": "GET /api/wo03-1/inventory"},
        {"item": "三方案Hit@3对比可复现", "method": "GET /api/wo03-1/compare"},
        {"item": "实体抽取与needs_review队列非空", "method": "GET /api/wo03-1/analysis"},
        {"item": "五元组图谱Cypher无凭空实体", "method": "GET /api/wo03-1/graph"},
    ],
}

router = APIRouter(prefix="/api/wo03-1", tags=["wo03-1"])
_CACHE: dict = {}


def _data() -> dict:
    if not _CACHE:
        _CACHE.update(build_all())
    return _CACHE


@router.get("/inventory")
def inventory():
    d = _data()["asset_inventory"]
    return {k: d[k] for k in ("total_docs", "total_categories", "categories",
                              "format_scan", "ledger_written", "storage_mapping", "data_status")}


@router.get("/chunks")
def chunks():
    d = _data()["chunk_compare"]
    return {"strategies": d["strategies"], "loto_integrity": d["loto_integrity"],
            "hit_definition": d["hit_definition"], "embedding_note": d["embedding_note"]}


@router.get("/compare")
def compare():
    d = _data()["chunk_compare"]
    return {k: d[k] for k in ("dataset_size", "question_source", "hit_definition",
                              "retrieval", "embedding_note", "compare_table",
                              "loto_integrity", "elapsed_seconds", "data_status")}


@router.get("/graph")
def graph():
    g = _data()["graph"]
    from paths import ARTIFACTS
    cypher = (ARTIFACTS / "wo03-1_graph.cypher").read_text(encoding="utf-8")
    return {**g, "cypher_preview": cypher.splitlines()[:14]}


@router.get("/analysis")
def analysis():
    d = _data()
    return {
        "inventory_total": d["asset_inventory"]["total_docs"],
        "compare_table": d["chunk_compare"]["compare_table"],
        "entity_stats": d["entities"]["stats"],
        "graph": d["graph"],
        "degradation": d["degradation"],
    }


def chat_turn(query: str, session_id: str = "default") -> dict:
    """本地事实问答：统计类问题不调用 LLM，避免联网抖动。"""
    tr = Tracer()
    d = _data()
    q = query.strip()
    with tr.span("route"):
        if any(k in q for k in ("多少", "盘点", "资产", "文档")) and not any(
            k in q.lower() for k in ("hit@3", "切块", "分块", "对比", "锚点",
                                     "图谱", "关系", "loto", "安全框", "实体", "复核")
        ):
            inv = d["asset_inventory"]
            answer = (f"真实教学知识库覆盖 {inv['total_categories']} 大业务目录、"
                      f"{inv['total_docs']} 份业务 Markdown；SQLite 资产台账写入 "
                      f"{inv['ledger_written']} 行，全部带 sha256_12 来源哈希，可反查源文件。")
            data = {"total_docs": inv["total_docs"], "categories": inv["total_categories"]}
        elif any(k in q.lower() for k in ("hit@3", "切块", "分块", "对比", "锚点")):
            table = d["chunk_compare"]["compare_table"]
            answer = ("同一组 50 条真实案例问题的 Hit@3："
                      + "；".join(f"{r['strategy']} {r['hit3']} ({r['hits']}/{d['chunk_compare']['dataset_size']})"
                                 for r in table)
                      + "。hash 向量为降级实现，检索三策略同参数。")
            data = {"compare_table": table}
        elif any(k in q for k in ("图谱", "关系", "Cypher", "五元组", "实体数")):
            g = d["graph"]
            answer = (f"五元组图谱（设备-故障-根因-措施-备件）去重后 "
                      f"{g['nodes']} 个实体节点、{g['edges']} 条关系；"
                      f"标签分布 {g['by_label']}，关系分布 {g['by_relation']}。"
                      "全部来自案例库原文，Neo4j 未连接，仅生成 MERGE Cypher。")
            data = {"nodes": g["nodes"], "edges": g["edges"]}
        elif any(k in q.upper() for k in ("LOTO", "安全框", "红线")):
            loto = d["chunk_compare"]["loto_integrity"]
            answer = (f"LOTO 五步『{loto['loto_sequence']}』在 anchor_chunks 后"
                      f"{'完整保留' if loto['intact'] else '被切开'}（第3条表格行整行不拆）；"
                      f"anchor {loto['anchor_chunks']} 块 / fixed {loto['fixed_chunks']} 块。")
            data = {"loto_integrity": loto}
        elif any(k in q for k in ("实体", "抽取", "needs_review", "复核")):
            s = d["entities"]["stats"]
            answer = (f"从 50 个案例抽取 {s['entity_total']} 个实体，"
                      f"needs_review 队列 {s['needs_review_count']} 条"
                      "（低置信度<0.75，结论=PENDING_HUMAN_REVIEW，未伪造专家签字）。")
            data = {"stats": s}
        else:
            answer = ("我是工单03-1知识工程助手，可回答：资产盘点、三种切块Hit@3对比、"
                      "LOTO完整性、实体抽取与needs_review、五元组知识图谱与降级清单。")
            data = {"degradation": d["degradation"]}
    return {
        "answer": answer,
        "trace": tr.result(module="wo03-1", session_id=session_id,
                           source="local_fact", data_status="REAL_KB"),
        "data": data,
    }
