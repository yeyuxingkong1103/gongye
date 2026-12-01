"""
工单03-3 工业知识图谱查询工具。

生产环境通过 Neo4j Bolt 协议执行 Cypher；本文件在离线镜像上实现同等语义查询，
返回“设备 → 部件 → 故障码 → 候选根因”的关系链，便于证据融合节点使用。
"""
from typing import Dict, List

from app.data_loader import get_store
from app.models import GraphRelation, GraphResult


class KnowledgeGraphTool:
    """知识图谱工具：只读查询，不做任何写操作。"""

    def __init__(self):
        self.store = get_store()

    def query(self, device_id: str, fault_code: str) -> GraphResult:
        """按设备与故障码查询图谱关系。"""
        device = self.store.get_device(device_id)
        if not device:
            return GraphResult(device_id=device_id, fault_code=fault_code)

        code_info = self.store.graph.get("fault_codes", {}).get(fault_code, {})
        relations: List[GraphRelation] = []
        relations.append(GraphRelation(head=device["device_name"], relation="包含部件", tail=device["component"]))
        relations.append(GraphRelation(head=device["component"], relation="发生故障", tail=f"{fault_code} {code_info.get('name', '')}".strip()))
        causes = []
        for cause in code_info.get("causes", []):
            relations.append(GraphRelation(head=fault_code, relation="可能根因", tail=cause["candidate"]))
            relations.append(GraphRelation(head=cause["candidate"], relation="验证方式", tail=cause["verification"]))
            causes.append({
                "candidate": cause["candidate"],
                "status": cause.get("status", "待检测确认"),
                "verification": cause.get("verification", ""),
                "keywords": cause.get("keywords", []),
                "case_refs": cause.get("case_refs", []),
                "evidence": cause.get("evidence", []),
            })
        # 关联部件测点，形成“部件-测点”关系，供 SCADA 采集节点使用
        for point in device.get("points", []):
            relations.append(GraphRelation(head=device["component"], relation="监测测点", tail=point))

        return GraphResult(
            device_id=device_id,
            component=device.get("component", ""),
            fault_code=fault_code,
            fault_name=code_info.get("name", ""),
            relations=relations,
            candidate_causes=causes,
        )

    def spare_plan(self, fault_code: str) -> List[Dict]:
        """按故障码返回建议备件（仅建议，库存必须由 03-4 ERP 核验）。"""
        return self.store.graph.get("spare_catalog", {}).get(fault_code, [])

    def severity(self, fault_code: str) -> str:
        """故障等级：P1 紧急 / P2 重要 / P3 一般。"""
        return self.store.graph.get("fault_codes", {}).get(fault_code, {}).get("severity", "P2")

    def fault_name(self, fault_code: str) -> str:
        """故障码标准名称。"""
        return self.store.graph.get("fault_codes", {}).get(fault_code, {}).get("name", "")


_kg = None


def get_kg() -> KnowledgeGraphTool:
    """获取图谱工具单例。"""
    global _kg
    if _kg is None:
        _kg = KnowledgeGraphTool()
    return _kg
