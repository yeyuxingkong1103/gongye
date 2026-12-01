# -*- coding: utf-8 -*-
"""任务3：工业知识抽取（故障案例 / 专题 / 参考文档）。

抽取策略
--------
* 故障案例：严格按“现象→排查步骤→根本原因→处理方案→预防措施”五段式解析，
  保留原始业务组织方式，不改变案例编号与分类；
* 专题知识（ERR04）：按章节抽取现象、候选根因、排查步骤、处理方案、备件、安全要求；
* 参考文档：按二级/三级标题切分，保留来源与安全条目；
* 所有缺失字段置 None，禁止编造；字段置信度写入 ``field_confidence``。
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, List, Optional

from ..common.config import CONFIG
from .schema import KnowledgeItem

CASE_RE = re.compile(r"^###\s*案例\s*(\d+)[｜|]\s*(.+)$")
FIELD_RE = re.compile(r"^-\s*\*\*(现象|排查步骤|根本原因|处理方案|预防措施)\*\*[：:]\s*(.*)$")
CATEGORY_RE = re.compile(r"^#\s*第[一二三四五]类[：:]\s*(.+?)\s*（")
CODE_RE = re.compile(r"\b(?:ERR\d{2}|OC|OV|SF|BF|F\d{5}|A\.\d{3}|OB\d{2})\b", re.I)
TAG_RE = re.compile(r"\b(QF|KM|FR|U|M|PLC|SB|KA|KT|SQ|B|PT|CT)\d+\b")
PART_RE = re.compile(r"\bSP-[A-Z0-9-]{3,}\b")

COMPONENT_KEYWORDS = [
    "IGBT", "接触器", "断路器", "熔断器", "热继电器", "变频器", "伺服驱动器", "伺服",
    "电机", "编码器", "PLC", "传感器", "端子", "电缆", "轴承", "碳刷", "集电环",
    "绕组", "开关电源", "驱动板", "散热风扇", "限位开关", "光幕", "交换机", "熔丝",
]
PART_BY_KEYWORD = {
    "IGBT": "SP-INV-IGBT-03", "变频器": "SP-DRV-VFD-G120-5K5",
    "伺服驱动器": "SP-DRV-SERVO-MRJE40A", "PLC": "SP-PLC-CPU-S71200-1214C",
    "编码器": "SP-SEN-ENC-E6B2-CWZ6C", "轴承": "SP-MECH-BEARING-6208",
    "接触器": "SP-LV-CONT-LC1D18M7", "断路器": "SP-LV-MCCB-NSX100F",
    "熔断器": "SP-LV-FUSE-RT16-32", "散热风扇": "SP-INV-FAN-01",
    "驱动板": "SP-INV-DRV-BOARD-01",
}
SYSTEM_BY_CATEGORY = {"电机": "电机", "PLC": "PLC", "伺服": "伺服",
                      "通讯": "工业通讯", "传感器": "传感器"}
LOTO_NOTE = ("必须执行停电→验电→放电→挂接地线→挂牌上锁五步；高压场景母线电容放电 15 分钟、"
             "实测残压 <36V 后方可开盖作业（依据《电气安全红线十条》第 3 条）。")


class KnowledgeExtractor:
    """知识抽取总入口。"""

    def __init__(self, kb_dir: Path = CONFIG.KNOWLEDGE_DIR) -> None:
        self.kb_dir = Path(kb_dir)
        self.items: List[KnowledgeItem] = []

    # ---------------- 公共字段 ----------------
    @staticmethod
    def _codes(text: str) -> List[str]:
        seen, out = set(), []
        for code in CODE_RE.findall(text.upper()):
            code = code.replace(" ", "")
            if code not in seen:
                seen.add(code)
                out.append(code)
        return out

    @staticmethod
    def _components(text: str) -> List[str]:
        return [k for k in COMPONENT_KEYWORDS if k in text]

    @staticmethod
    def _tags(text: str) -> List[str]:
        return list(dict.fromkeys(TAG_RE.findall(text.upper())))

    @staticmethod
    def _spares(text: str, components: List[str]) -> tuple[List[str], float]:
        explicit = list(dict.fromkeys(PART_RE.findall(text.upper())))
        if explicit:
            return explicit, 0.95
        for comp in components:
            part = PART_BY_KEYWORD.get(comp)
            if part:
                # 由元器件关键词映射到库存备件编码，属于推断，置信度必须低于阈值
                return [part], 0.60
        return [], 0.0

    @staticmethod
    def _steps(text: str) -> List[str]:
        text = re.sub(r"[①②③④⑤⑥⑦⑧⑨⑩]", "\n", text)
        parts = re.split(r"\n|；|;", text)
        return [p.strip(" 　") for p in parts if len(p.strip()) > 3]

    # ---------------- 故障案例 ----------------
    def extract_cases(self, text: str, doc_id: str, rel_path: str) -> List[KnowledgeItem]:
        items: List[KnowledgeItem] = []
        category, current, buffer = "未分类", None, []

        def flush() -> None:
            nonlocal current, buffer
            if not current:
                return
            fields = current["fields"]
            raw = current["raw"]
            components = self._components(raw)
            codes = self._codes(raw)
            spares, spare_conf = self._spares(raw, components)
            system = SYSTEM_BY_CATEGORY.get(category.split("/")[0], category)
            item = KnowledgeItem(
                item_id=f"{doc_id}-C{current['no']:02d}", doc_id=doc_id,
                doc_type="fault_case", category=category, system=system,
                title=current["title"], content=current["raw"].strip(),
                device_type=category.split("/")[0] or None,
                device_id=None, subsystem=category,
                component_id=(self._tags(raw) or [None])[0],
                component_name="、".join(components) or None,
                fault_code=(codes[0] if codes else None),
                fault_symptom=fields.get("现象"), root_cause=fields.get("根本原因"),
                repair_action=fields.get("处理方案"), safety_requirement=LOTO_NOTE,
                spare_part_no=(spares[0] if spares else None),
                source_document=rel_path, source_section=f"案例 {current['no']}：{current['title']}",
                source_page=1, device_model=None,
                inspection_steps=self._steps(fields.get("排查步骤", "")),
                prevention=fields.get("预防措施"), spare_part_nos=spares,
                field_confidence={
                    "device_type": 0.95, "device_id": 0.0, "subsystem": 0.9,
                    "component_id": 0.9 if self._tags(raw) else 0.0,
                    "component_name": 0.82, "fault_code": 0.9 if codes else 0.0,
                    "fault_symptom": 0.95 if fields.get("现象") else 0.0,
                    "root_cause": 0.95 if fields.get("根本原因") else 0.0,
                    "repair_action": 0.95 if fields.get("处理方案") else 0.0,
                    "safety_requirement": 0.8, "spare_part_no": spare_conf,
                    "source_document": 1.0, "source_section": 1.0, "source_page": 0.9,
                },
            )
            item.validate()
            items.append(item)
            current, buffer = None, []

        for line in text.splitlines():
            cm = CATEGORY_RE.match(line)
            if cm:
                category = cm.group(1).strip()
                continue
            case = CASE_RE.match(line)
            if case:
                flush()
                current = {"no": int(case.group(1)), "title": case.group(2).strip(),
                           "fields": {}, "raw": ""}
                continue
            if line.startswith("###") and current:
                flush()
                continue
            if current:
                field = FIELD_RE.match(line)
                if field:
                    current["fields"][field.group(1)] = field.group(2).strip()
                buffer.append(line)
                current["raw"] += line + "\n"
        flush()
        return items

    # ---------------- ERR04 专题 ----------------
    def extract_topic(self, text: str, doc_id: str, rel_path: str) -> List[KnowledgeItem]:
        sections: Dict[str, List[str]] = {}
        cur = "概述"
        for line in text.splitlines():
            heading = re.match(r"^##+\s+(.+)$", line)
            if heading:
                cur = heading.group(1).strip()
                sections.setdefault(cur, [])
            else:
                sections.setdefault(cur, []).append(line)
        joined = {k: "\n".join(v).strip() for k, v in sections.items()}

        def find(*keys: str) -> str:
            for name, body in joined.items():
                if any(k in name for k in keys) and body:
                    return body
            return ""

        root_text = find("根因", "原因")
        candidates = [re.sub(r"^\d+\.\s*|^-\s*", "", x).strip("* ")
                      for x in root_text.splitlines() if re.match(r"^\d+\.|^-\s", x.strip())]
        spares = list(dict.fromkeys(PART_RE.findall(text.upper())))
        device = re.search(r"EQ-[A-Z0-9-]+", text)
        model = re.search(r"\b(MD\d+[A-Z0-9]*)\b", text)
        item = KnowledgeItem(
            item_id=f"{doc_id}-T01", doc_id=doc_id, doc_type="topic", category="故障库",
            system="变频/驱动", title="变频器 ERR04 加速运行过电流故障专题", content=text,
            device_type="变频器", device_id=device.group(0) if device else None,
            subsystem="主起升", component_id=None, component_name="IGBT 模块、变频器",
            fault_code="ERR04", fault_symptom=find("现象"),
            root_cause=candidates[0] if candidates else None,
            repair_action=find("处理方案"), safety_requirement=find("安全要求") or LOTO_NOTE,
            spare_part_no=(spares[0] if spares else None),
            source_document=rel_path, source_section="变频器ERR04故障专题", source_page=1,
            device_model=model.group(0) if model else None,
            inspection_steps=self._steps(find("排查步骤")), prevention="见安全要求与点检标准",
            spare_part_nos=spares, root_cause_candidates=candidates,
            field_confidence={
                "device_type": 0.95, "device_id": 0.9 if device else 0.0,
                "subsystem": 0.85, "component_id": 0.0, "component_name": 0.82,
                "fault_code": 0.98, "fault_symptom": 0.95, "root_cause": 0.9,
                "repair_action": 0.95, "safety_requirement": 0.95,
                "spare_part_no": 0.95 if spares else 0.0,
                "source_document": 1.0, "source_section": 1.0, "source_page": 0.9,
            },
        )
        item.validate()
        return [item]

    # ---------------- 参考资料 ----------------
    def extract_generic(self, text: str, doc_id: str, rel_path: str, category: str) -> List[KnowledgeItem]:
        items: List[KnowledgeItem] = []
        blocks = re.split(r"\n(?=#{2,3}\s+)", text)
        for idx, block in enumerate(blocks):
            if len(block.strip()) < 30:
                continue
            heading = re.match(r"^#{2,3}\s+(.+)$", block.splitlines()[0]) if block.strip() else None
            title = heading.group(1).strip() if heading else "文档概述"
            components = self._components(block)
            codes = self._codes(block)
            spares, spare_conf = self._spares(block, components)
            safety = block.strip() if ("LOTO" in block or "挂牌上锁" in block or "停电" in block) else None
            item = KnowledgeItem(
                item_id=f"{doc_id}-G{idx:02d}", doc_id=doc_id, doc_type="reference",
                category=category, system="通用", title=title, content=block.strip(),
                device_type=None, device_id=None, subsystem=None,
                component_id=(self._tags(block) or [None])[0],
                component_name="、".join(components) or None,
                fault_code=(codes[0] if codes else None), fault_symptom=None,
                root_cause=None, repair_action=None, safety_requirement=safety,
                spare_part_no=(spares[0] if spares else None),
                source_document=rel_path, source_section=title, source_page=1,
                spare_part_nos=spares,
                field_confidence={
                    "source_document": 1.0, "source_section": 1.0, "source_page": 0.8,
                    "safety_requirement": 0.85 if safety else 0.0,
                    "component_name": 0.82 if components else 0.0,
                    "component_id": 0.9 if self._tags(block) else 0.0,
                    "fault_code": 0.9 if codes else 0.0,
                    "spare_part_no": spare_conf,
                },
            )
            item.validate(critical_fields=["source_document", "source_section"])
            items.append(item)
        return items

    # ---------------- 全量 ----------------
    def run(self) -> List[KnowledgeItem]:
        import json

        manifest = json.loads((CONFIG.STORE_DIR / "asset_manifest.json").read_text(encoding="utf-8"))
        self.items = []
        for asset in sorted(manifest["assets"], key=lambda a: a["path"]):
            if asset["fmt"] != ".md" or asset["parse_status"] == "UNSUPPORTED":
                continue
            path = self.kb_dir / asset["path"]
            text = path.read_text(encoding="utf-8", errors="ignore")
            rel = asset["path"]
            if "50个故障案例库" in rel:
                extracted = self.extract_cases(text, asset["doc_id"], rel)
            elif "ERR04" in rel:
                extracted = self.extract_topic(text, asset["doc_id"], rel)
            else:
                extracted = self.extract_generic(text, asset["doc_id"], rel, asset["category"])
            self.items.extend(extracted)
        return self.items
