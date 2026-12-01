# -*- coding: utf-8 -*-
"""
工业知识抽取与元数据标准化（对应工单 03-1 任务 3、5）
------------------------------------------------------
从故障案例、点检标准、备件清单、安全制度中抽取结构化知识：
- FaultCaseExtractor   : 50 个故障案例的"现象→排查→根因→处理→预防"五段式抽取
- SpareCatalogExtractor: 27 项备件安全库存及物料编码标准化
- SafetyRuleExtractor  : 《电气安全红线十条》规则库
- InspectionExtractor  : 日/周点检标准阈值（用于 SCADA 参数交叉校验）
- TripleExtractor      : 故障知识五元组（设备-故障码-根因-措施-备件-制度）

清洗遵循"不编造"原则：缺失字段填 null 并标记 needs_review=true，进入人工复核队列。
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from typing import Any, Dict, Iterable, List, Optional, Tuple

from app.core.config import get_settings
from app.knowledge.parser import COMPONENT_PATTERN, ParsedSection

FAULT_CODE = re.compile(r"\b(ERR\d{2}|BF|SF/ERR)\b")
SAFETY_WORDS = ("LOTO", "停电", "验电", "放电", "接地", "挂牌", "上锁", "高压")
DEVICE_WORDS = ("变频器", "伺服", "PLC", "电机", "接触器", "断路器", "编码器", "传感器",
                "交换机", "变压器", "门机", "热继电器", "熔断器")


def _hash(text: str, n: int = 10) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:n].upper()


@dataclass
class CleaningRecord:
    """清洗前后对照记录（P1-10 要求）。"""

    field: str
    before: Any
    after: Any
    rule: str
    changed: bool


class TextCleaner:
    """Pandas 替代版清洗器：空值、异常字符、重复行处理，并留痕。"""

    def __init__(self) -> None:
        self.records: List[CleaningRecord] = []

    def clean_text(self, field: str, value: Optional[str]) -> Optional[str]:
        before = value
        if value is None:
            self.records.append(CleaningRecord(field, None, None, "缺失置空", False))
            return None
        text = value.replace("\u3000", " ").replace("\xa0", " ")
        text = re.sub(r"[ \t]+", " ", text).strip()
        text = re.sub(r"\n{3,}", "\n\n", text)
        text = re.sub(r"[\u200b-\u200f\ufeff]", "", text)
        self.records.append(CleaningRecord(field, before, text, "空白/控制字符归一化",
                                           before != text))
        return text or None

    def clean_list(self, field: str, values: Iterable[str]) -> List[str]:
        seen, result = set(), []
        for value in values:
            cleaned = self.clean_text(field, value)
            if cleaned and cleaned not in seen:
                seen.add(cleaned)
                result.append(cleaned)
        return result

    def summary(self) -> Dict[str, Any]:
        return {
            "total_records": len(self.records),
            "changed_records": sum(1 for r in self.records if r.changed),
            "rules": sorted({r.rule for r in self.records}),
            "samples": [r.__dict__ for r in self.records[:5]],
        }


class FaultCaseExtractor:
    """抽取《50个故障案例库.md》中的五段式故障知识。"""

    FIELD_PATTERNS = {
        "phenomenon": r"\*\*现象\*\*[：:]\s*(.+?)(?=\n-\s*\*\*|\n---|\Z)",
        "troubleshooting": r"\*\*排查步骤\*\*[：:]\s*(.+?)(?=\n-\s*\*\*|\n---|\Z)",
        "root_cause": r"\*\*根本原因\*\*[：:]\s*(.+?)(?=\n-\s*\*\*|\n---|\Z)",
        "solution": r"\*\*处理方案\*\*[：:]\s*(.+?)(?=\n-\s*\*\*|\n---|\Z)",
        "prevention": r"\*\*预防措施\*\*[：:]\s*(.+?)(?=\n-\s*\*\*|\n---|\Z)",
    }

    def __init__(self) -> None:
        self.cleaner = TextCleaner()

    def extract(self, docs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        cases: List[Dict[str, Any]] = []
        for doc in docs:
            if "故障案例库" not in doc["file_name"] and "补充案例" not in doc["file_name"]:
                continue
            for section in doc["sections"]:
                heading = section["heading"]
                match = re.search(r"案例\s*(\d{1,2})", heading)
                if not match:
                    continue
                case_no = int(match.group(1))
                fields = {}
                for key, pattern in self.FIELD_PATTERNS.items():
                    found = re.search(pattern, section["content"], re.S)
                    fields[key] = self.cleaner.clean_text(f"{heading}.{key}",
                                                          found.group(1) if found else None)
                codes = sorted(set(FAULT_CODE.findall(section["content"])))
                codes += sorted(set(re.findall(r"\b(KM\d+|QF\d+|FR\d+|BF)\b", section["content"])))
                devices = [d for d in DEVICE_WORDS if d in section["content"]]
                components = sorted(set(COMPONENT_PATTERN.findall(section["content"])))
                safety_hits = [w for w in SAFETY_WORDS if w in section["content"]]
                case = {
                    "case_id": f"CASE-{case_no:02d}",
                    "case_no": case_no,
                    "title": heading.split("｜")[-1].strip() if "｜" in heading else heading,
                    "category": doc["category"],
                    "source_doc": doc["file_name"],
                    "source_section": heading,
                    "source_path": doc["source_path"],
                    "phenomenon": fields["phenomenon"],
                    "troubleshooting": fields["troubleshooting"],
                    "root_cause": fields["root_cause"],
                    "solution": fields["solution"],
                    "prevention": fields["prevention"],
                    "fault_codes": fields and codes,
                    "devices": devices,
                    "components": components,
                    "has_safety": bool(safety_hits),
                    "needs_review": any(v is None for v in fields.values()),
                    "confidence": round(
                        0.95 - 0.08 * sum(1 for v in fields.values() if v is None), 2),
                }
                cases.append(case)
        return cases


class SpareCatalogExtractor:
    """抽取备件安全库存表，并建立"物料编码 ↔ 型号"映射。"""

    # 物料编码规则：SP-<类别缩写>-<型号清洗值>，与工单 01 的 ERP 契约保持同构
    CATEGORY_ABBR = {
        "断路器": "MCB", "接触器": "CONT", "热继电器": "THR", "变频器": "VFD",
        "伺服驱动器": "SRV", "伺服电机": "SRVM", "PLC": "PLC", "开关电源": "PSU",
        "继电器": "RLY", "接近开关": "SEN", "光电开关": "SEN", "编码器": "ENC",
        "压力变送器": "PT", "温度传感器": "PT100", "光幕": "LIGHT", "轴承": "BRG",
        "电机": "MTR", "风扇": "FAN", "熔断器": "FUSE", "总线接头": "COMM",
        "交换机": "SW", "电缆": "CABLE", "锂电池": "BAT",
    }

    def extract(self, docs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        for doc in docs:
            if "备件安全库存表" not in doc["file_name"]:
                continue
            for section in doc["sections"]:
                for table in section.get("tables", []):
                    header = table["header"]
                    if not header or "备件名称" not in "".join(header):
                        continue
                    for row in table["rows"]:
                        item = self._row_to_item(header, row, doc, section["heading"])
                        if item:
                            items.append(item)
        return items

    def _row_to_item(self, header: List[str], row: List[str], doc: Dict[str, Any],
                     section_heading: str = "") -> Optional[Dict[str, Any]]:
        if len(row) < 8 or not row[0].isdigit():
            return None
        data = dict(zip(header, row))
        name = data.get("备件名称", "").strip()
        model = data.get("型号规格", "").strip()
        abbr = next((v for k, v in self.CATEGORY_ABBR.items() if k in name), "GEN")
        model_key = re.sub(r"[^A-Za-z0-9]", "", model)[:16].upper() or _hash(name, 6)
        part_no = f"SP-{abbr}-{model_key}"
        return {
            "part_no": part_no,
            "name": name,
            "model": model,
            "brand": data.get("品牌"),
            "unit": data.get("单位"),
            "stock": int(data.get("当前库存", 0) or 0),
            "safety_stock": int(data.get("安全库存线", 0) or 0),
            "lead_time_days": int(data.get("采购周期(天)", 0) or 0),
            "abc_class": data.get("ABC"),
            "source_doc": doc["file_name"],
            "source_section": section_heading,
            "source_path": doc["source_path"],
            "needs_review": False,
            "data_status": "KNOWLEDGE",
        }


class SafetyRuleExtractor:
    """抽取《电气安全红线十条》为可执行规则库。"""

    LOTO_RULES = {"3", "4", "5", "6"}

    def extract(self, docs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        rules: List[Dict[str, Any]] = []
        for doc in docs:
            if "电气安全红线十条" not in doc["file_name"]:
                continue
            for section in doc["sections"]:
                for table in section.get("tables", []):
                    for row in table["rows"]:
                        if len(row) < 3 or not row[0].strip().isdigit():
                            continue
                        rule_no = row[0].strip()
                        rules.append({
                            "rule_id": f"SAFE-{int(rule_no):02d}",
                            "rule_no": int(rule_no),
                            "text": row[1].strip(),
                            "basis": row[2].strip(),
                            "is_loto": rule_no in self.LOTO_RULES,
                            "keywords": [k for k in ("停电", "验电", "放电", "接地", "挂牌", "上锁",
                                                     "作业票", "强送", "灭火", "高处")
                                         if k in row[1]],
                            "source_doc": doc["file_name"],
                            "source_section": section["heading"],
                            "mandatory": True,
                        })
        return rules


class InspectionExtractor:
    """抽取周点检表 12 项标准值，形成 SCADA 交叉校验阈值。"""

    # 文档阈值 -> 系统可执行阈值（单位、方向、限值），避免模型自行编造
    THRESHOLD_RULES = {
        "接地电阻": {"metric": "ground_resistance", "max": 4.0, "unit": "Ω"},
        "绝缘电阻": {"metric": "insulation_resistance", "min": 0.5, "unit": "MΩ"},
        "箱体温度": {"metric": "cabinet_temp", "max": 45.0, "unit": "℃"},
        "红外测温": {"metric": "terminal_temp", "max": 70.0, "unit": "℃"},
        "UPS": {"metric": "ups_load", "max": 70.0, "unit": "%"},
    }

    def extract(self, docs: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        items: List[Dict[str, Any]] = []
        for doc in docs:
            if "周点检表" not in doc["file_name"] and "日点检表" not in doc["file_name"]:
                continue
            for section in doc["sections"]:
                for table in section.get("tables", []):
                    header = "".join(table["header"])
                    if "点检项目" not in header:
                        continue
                    for row in table["rows"]:
                        if len(row) < 5 or not row[0].strip().isdigit():
                            continue
                        item_name = re.sub(r"\*", "", row[1]).strip()
                        standard = row[3].strip()
                        threshold = None
                        for key, rule in self.THRESHOLD_RULES.items():
                            if key in item_name:
                                threshold = {**rule, "source_text": standard}
                                break
                        items.append({
                            "inspection_id": f"CHK-{int(row[0]):02d}",
                            "item": item_name,
                            "method": row[2].strip(),
                            "standard": standard,
                            "threshold": threshold,
                            "source_doc": doc["file_name"],
                            "source_section": section["heading"],
                            "needs_review": threshold is None,
                        })
        return items


class TripleExtractor:
    """故障知识五元组抽取：设备/部件 -> 故障码 -> 根因 -> 措施 -> 备件/安全制度。"""

    def __init__(self, spare_catalog: Optional[List[Dict[str, Any]]] = None) -> None:
        self.spare_catalog = spare_catalog or []

    def extract(self, cases: List[Dict[str, Any]],
                safety_rules: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        triples: List[Dict[str, Any]] = []
        for case in cases:
            device = self._device_of(case)
            code = case["fault_codes"][0] if case["fault_codes"] else f"CASE-{case['case_no']:02d}"
            triple = {
                "device": device,
                "fault_code": code,
                "fault_name": case["title"],
                "root_cause": case["root_cause"] or "待人工复核确认",
                "measure": case["solution"] or "待人工复核确认",
                "spare": self._match_spare(case),
                "safety_rule": self._match_safety(case, safety_rules),
                "source_doc": case["source_doc"],
                "source_section": case["source_section"],
                "case_id": case["case_id"],
                "confidence": case.get("confidence", 0.8),
                "needs_review": case.get("needs_review", False),
            }
            triples.append(triple)
        return triples

    @staticmethod
    def _device_of(case: Dict[str, Any]) -> str:
        return case["devices"][0] if case["devices"] else "电气设备"

    def _find_spare(self, keywords: List[str]) -> Optional[Dict[str, Any]]:
        for part in self.spare_catalog:
            haystack = f"{part['name']}{part['model']}"
            if any(k and k in haystack for k in keywords):
                return part
        return None

    def _match_spare(self, case: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        """依据处理方案中的元器件/备件关键词匹配库存表物料。"""
        text = f"{case['root_cause'] or ''}{case['solution'] or ''}"
        keyword_sets = [
            (["IGBT"], ["IGBT"]),
            (["接触器"], ["交流接触器", "LC1D18"]),
            (["熔断"], ["熔断器"]),
            (["编码器"], ["编码器"]),
            (["PLC", "CPU"], ["PLC CPU", "CPU1214C"]),
            (["伺服"], ["伺服"]),
            (["轴承"], ["轴承"]),
            (["开关电源", "24V"], ["开关电源"]),
            (["接近开关"], ["接近开关"]),
            (["光电"], ["光电开关"]),
            (["风扇"], ["风扇"]),
            (["断路器"], ["断路器"]),
            (["热继电器"], ["热继电器"]),
        ]
        for triggers, names in keyword_sets:
            if any(t in text for t in triggers):
                found = self._find_spare(names)
                if found:
                    return found
        # IGBT 模块不在原库存表内：补充为 MOCK 物料，明确标注数据性质，供演示 ERP 联动
        if "IGBT" in text:
            return {
                "part_no": "SP-INV-IGBT-03", "name": "IGBT模块 FF450R12KE4",
                "model": "FF450R12KE4", "stock": 0, "safety_stock": 2,
                "source_doc": "补充案例-主起升变频器ERR04.md", "source_section": "案例 51",
                "data_status": "MOCK", "needs_review": True,
            }
        return None

    @staticmethod
    def _match_safety(case: Dict[str, Any], rules: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if not case.get("has_safety"):
            return None
        for rule in rules:
            if rule["is_loto"]:
                return rule
        return rules[0] if rules else None

    @staticmethod
    def to_cypher(triples: List[Dict[str, Any]]) -> str:
        """生成 Neo4j MERGE 语句，保留来源证据，可直接导入。"""
        lines = ["// 工业故障知识图谱五元组导入（自动生成）", "CREATE CONSTRAINT IF NOT EXISTS "
                 "FOR (d:Device) REQUIRE d.name IS UNIQUE;"]
        for t in triples:
            dev = t["device"].replace('"', "")
            code = t["fault_code"].replace('"', "")
            lines.append(
                f'MERGE (d:Device {{name:"{dev}"}}) '
                f'MERGE (f:FaultCode {{code:"{code}", name:"{t["fault_name"]}"}}) '
                f'MERGE (d)-[:HAS_FAULT]->(f) '
                f'MERGE (r:RootCause {{name:"{t["root_cause"][:80]}"}}) '
                f'MERGE (f)-[:CAUSED_BY {{source:"{t["source_doc"]}#{t["source_section"]}"}}]->(r) '
                f'MERGE (m:Measure {{name:"{t["measure"][:80]}"}}) '
                f'MERGE (r)-[:SOLVED_BY]->(m) '
                f'SET f.source_doc="{t["source_doc"]}", f.source_section="{t["source_section"]}", '
                f'f.confidence={t["confidence"]};'
            )
            if t.get("spare"):
                part = t["spare"]
                lines.append(
                    f'MERGE (p:Spare {{part_no:"{part["part_no"]}", name:"{part["name"]}"}}) '
                    f'MERGE (m)-[:REQUIRES]->(p);'
                )
            if t.get("safety_rule"):
                rule = t["safety_rule"]
                lines.append(
                    f'MERGE (s:SafetyRule {{rule_id:"{rule["rule_id"]}"}}) '
                    f'MERGE (f)-[:GOVERNED_BY]->(s);'
                )
        return "\n".join(lines)


class KnowledgeExtractor:
    """知识抽取总入口：输出案例、备件、安全规则、点检阈值、五元组与清洗对照。"""

    def __init__(self) -> None:
        self.case_extractor = FaultCaseExtractor()
        self.spare_extractor = SpareCatalogExtractor()
        self.safety_extractor = SafetyRuleExtractor()
        self.inspection_extractor = InspectionExtractor()

    @staticmethod
    def _completeness(case: Dict[str, Any]) -> int:
        """按五段式字段与代码/故障现象完整度打分，用于同号案例择优。"""
        score = sum(1 for k in ("phenomenon", "troubleshooting", "root_cause", "solution", "prevention")
                    if case.get(k))
        score += 2 if case.get("fault_codes") else 0
        score += 1 if case.get("has_safety") else 0
        return score

    def run(self, docs: List[Dict[str, Any]]) -> Dict[str, Any]:
        raw_cases = self.case_extractor.extract(docs)
        # 去重：同一案例号可能在目录索引/分类标题中重复出现，保留字段最完整的一条
        best: Dict[int, Dict[str, Any]] = {}
        for case in raw_cases:
            key = case["case_no"]
            current = best.get(key)
            if current is None or self._completeness(case) > self._completeness(current):
                best[key] = case
        cases = [best[k] for k in sorted(best)]
        spares = self.spare_extractor.extract(docs)
        safety = self.safety_extractor.extract(docs)
        inspections = self.inspection_extractor.extract(docs)
        triples = TripleExtractor(spares).extract(cases, safety)
        # 低置信度字段进入人工复核队列（Human-in-the-loop 前置）
        review_queue = []
        for case in cases:
            if case["needs_review"]:
                review_queue.append({"type": "fault_case", "id": case["case_id"],
                                     "reason": "五段式字段缺失", "payload": case["title"]})
        for item in inspections:
            if item["needs_review"]:
                review_queue.append({"type": "inspection", "id": item["inspection_id"],
                                     "reason": "阈值需人工确认", "payload": item["item"]})
        return {
            "cases": cases, "spares": spares, "safety_rules": safety,
            "inspections": inspections, "triples": triples,
            "cypher": TripleExtractor.to_cypher(triples),
            "review_queue": review_queue,
            "cleaning": self.case_extractor.cleaner.summary(),
            "stats": {
                "case_count": len(cases), "spare_count": len(spares),
                "safety_rule_count": len(safety), "inspection_count": len(inspections),
                "triple_count": len(triples), "needs_review": len(review_queue),
            },
        }
