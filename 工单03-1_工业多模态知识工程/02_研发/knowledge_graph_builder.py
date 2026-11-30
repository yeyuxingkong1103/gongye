#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：任务5——工业故障知识图谱抽取与构建。
职责：核心五元组[设备,部件,故障表象/故障码,故障根因,更换备件]抽取、Neo4j MERGE Cypher生成、
      来源证据保留、去重与关系校验(禁止凭空实体)、Cypher查询案例。
数据来源声明：实体来自抽取结果的MOCK样本；缺失实体一律拒绝入图并记警告。
作者：工单03-1项目组
日期：2026-11-27
"""
from __future__ import annotations

import json
from dataclasses import dataclass, asdict
from typing import Any

UNKNOWN = "UNKNOWN"


@dataclass
class Quintuple:
    """故障知识五元组 + 来源证据。"""
    device: str
    component: str
    symptom_code: str
    root_cause: str
    spare_part: str
    evidence: dict[str, Any]


class KnowledgeGraphBuilder:
    """图谱构建器：抽取五元组→去重校验→生成MERGE Cypher→查询案例。"""

    def __init__(self) -> None:
        self.seen: set[tuple[str, ...]] = set()
        self.warnings: list[str] = []
        self.relations: list[dict[str, str]] = []

    @staticmethod
    def _escape(value: str) -> str:
        """Cypher字符串转义，防止注入与语法错误。"""
        return value.replace("\\", "\\\\").replace("'", "\\'").replace("\n", " ")

    def extract_quintuple(self, record: dict[str, Any]) -> Quintuple | None:
        """从14字段抽取记录构造五元组；缺失关键实体返回None。

        :param record: KnowledgeExtractor 输出的14字段记录
        :return: Quintuple 或 None(缺实体不入图)
        """
        values = [record.get(k, UNKNOWN) for k in
                  ("device_id", "component_id", "fault_code", "root_cause", "spare_part_no")]
        if any(v in (None, "", UNKNOWN) for v in values):
            self.warnings.append(f"跳过五元组：实体缺失 {values}")
            return None
        return Quintuple(
            device=str(values[0]), component=str(values[1]),
            symptom_code=str(values[2]), root_cause=str(values[3]),
            spare_part=str(values[4]),
            evidence={
                "source_document": record.get("source_document", UNKNOWN),
                "source_section": record.get("source_section", UNKNOWN),
                "source_page": record.get("source_page", UNKNOWN),
                "fault_symptom": record.get("fault_symptom", UNKNOWN),
            },
        )

    def dedup_and_validate(self, items: list[Quintuple]) -> list[Quintuple]:
        """去重与关系校验：相同五元组只保留一次，空实体不通过。"""
        valid: list[Quintuple] = []
        for item in items:
            key = (item.device, item.component, item.symptom_code,
                   item.root_cause, item.spare_part)
            if key in self.seen:
                self.warnings.append(f"重复五元组已去重：{key}")
                continue
            self.seen.add(key)
            valid.append(item)
            # 关系清单：设备-部件-故障码-根因-备件 四类边
            self.relations.extend([
                {"from": item.device, "to": item.component, "type": "HAS_COMPONENT"},
                {"from": item.component, "to": item.symptom_code, "type": "EXHIBITS"},
                {"from": item.symptom_code, "to": item.root_cause, "type": "CAUSED_BY"},
                {"from": item.root_cause, "to": item.spare_part, "type": "REPLACED_BY"},
            ])
        return valid

    def build_cypher(self, items: list[Quintuple]) -> str:
        """生成Neo4j MERGE Cypher：幂等写入并为实体/关系保留来源证据。

        MERGE 而非 CREATE：重复执行不会产生重复节点，满足工程化幂等要求。
        """
        lines: list[str] = ["// 工单03-1 故障知识图谱导入脚本（MOCK数据，来源可追溯）"]
        for item in items:
            d, c, f = (self._escape(v) for v in (item.device, item.component, item.symptom_code))
            r, s = self._escape(item.root_cause), self._escape(item.spare_part)
            src = self._escape(str(item.evidence.get("source_document", UNKNOWN)))
            lines.extend([
                f"MERGE (d:Device {{name:'{d}'}}) SET d.source='{src}';",
                f"MERGE (c:Component {{name:'{c}'}}) SET c.source='{src}';",
                "MERGE (d)-[:HAS_COMPONENT]->(c);",
                f"MERGE (f:Fault {{code:'{f}'}}) "
                f"SET f.symptom='{self._escape(str(item.evidence.get('fault_symptom', UNKNOWN)))}', "
                f"f.source='{src}';",
                "MERGE (c)-[:EXHIBITS]->(f);",
                f"MERGE (r:RootCause {{name:'{r}'}}) SET r.source='{src}';",
                "MERGE (f)-[:CAUSED_BY]->(r);",
                f"MERGE (s:SparePart {{code:'{s}'}}) SET s.source='{src}';",
                "MERGE (r)-[:REPLACED_BY]->(s);",
                "",
            ])
        return "\n".join(lines)

    @staticmethod
    def query_examples() -> list[dict[str, str]]:
        """Cypher查询案例，用于验证图谱可用性。"""
        return [
            {"name": "按故障码查完整链路",
             "cypher": "MATCH (d:Device)-[:HAS_COMPONENT]->(c:Component)-[:EXHIBITS]->"
                       "(f:Fault {code:'ERR04'})-[:CAUSED_BY]->(r:RootCause)-[:REPLACED_BY]->"
                       "(s:SparePart) RETURN d.name,c.name,f.code,r.name,s.code;"},
            {"name": "查某设备所有故障",
             "cypher": "MATCH (d:Device {name:'DEV-ERR04-01'})-[:HAS_COMPONENT]->"
                       "(c:Component)-[:EXHIBITS]->(f:Fault) RETURN c.name,f.code,f.symptom;"},
            {"name": "按备件反查适用故障",
             "cypher": "MATCH (s:SparePart {code:'SP-INV-IGBT-03'})<-[:REPLACED_BY]-"
                       "(r:RootCause)<-[:CAUSED_BY]-(f:Fault) RETURN r.name,f.code;"},
        ]

    def run(self, records: list[dict[str, Any]]) -> dict[str, Any]:
        """端到端：抽取→校验→Cypher→查询案例。"""
        raw = [q for r in records if (q := self.extract_quintuple(r))]
        valid = self.dedup_and_validate(raw)
        return {"quintuples": valid, "cypher": self.build_cypher(valid),
                "queries": self.query_examples(), "warnings": self.warnings,
                "relations": self.relations}


if __name__ == "__main__":
    record = {
        "device_id": "DEV-ERR04-01", "component_id": "U1", "fault_code": "ERR04",
        "root_cause": "IGBT模块击穿", "spare_part_no": "SP-INV-IGBT-03",
        "fault_symptom": "过流报警", "source_document": "50个故障案例库.md",
        "source_section": "案例4", "source_page": 18,
    }
    builder = KnowledgeGraphBuilder()
    out = builder.run([record, record])
    print(json.dumps({"五元组数": len(out["quintuples"]), "关系数": len(out["relations"]),
                      "警告": out["warnings"], "Cypher前3行": out["cypher"].splitlines()[:3],
                      "查询案例数": len(out["queries"])}, ensure_ascii=False, indent=2))
