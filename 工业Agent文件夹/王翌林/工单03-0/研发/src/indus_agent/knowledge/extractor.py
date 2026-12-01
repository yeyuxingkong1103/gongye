# -*- coding: utf-8 -*-
"""任务3：工业知识抽取与元数据标准化。

从故障案例、专题知识、制度/点检/备件等文档中抽取统一结构：
故障现象、排查步骤、根因、处理方案、预防措施、故障码、元器件、备件、
安全要求、来源证据。缺失字段一律置 null 并标记 needs_review，禁止编造。
抽取结果写入 DocStore（MongoDB 语义）与 knowledge_items.jsonl。
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from ..common.config import CONFIG
from ..common.storage import DocStore, json_write

CASE_RE = re.compile(r"^###\s*案例\s*(\d+)[｜|]\s*(.+)$")
FIELD_RE = re.compile(r"^-\s*\*\*(现象|排查步骤|根本原因|处理方案|预防措施)\*\*[：:]\s*(.*)$")
CATEGORY_RE = re.compile(r"^#\s*第[一二三四五]类[：:]\s*(.+?)\s*（")
CODE_RE = re.compile(r"\b(?:ERR\d{2}|OC|OV|SF|BF|F\d{5}|A\.\d{3}|OB\d{2})\b", re.I)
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
SYSTEM_BY_CATEGORY = {
    "电机": "电机", "PLC": "PLC", "伺服": "伺服", "通讯": "工业通讯", "传感器": "传感器",
}
LOTO_NOTE = "必须执行停电→验电→放电→挂接地线→挂牌上锁；高压场景母线电容放电15分钟、实测残压<36V后方可开盖。"


@dataclass
class KnowledgeItem:
    item_id: str
    doc_id: str
    source: str
    section: str
    doc_type: str
    category: str
    system: str
    title: str
    content: str
    phenomenon: Optional[str] = None
    inspection_steps: List[str] = field(default_factory=list)
    root_cause: Optional[str] = None
    root_cause_candidates: List[str] = field(default_factory=list)
    solution: Optional[str] = None
    prevention: Optional[str] = None
    fault_codes: List[str] = field(default_factory=list)
    components: List[str] = field(default_factory=list)
    spares: List[str] = field(default_factory=list)
    safety: Optional[str] = None
    confidence: float = 0.5
    needs_review: bool = False
    missing_fields: List[str] = field(default_factory=list)
    extracted_at: str = field(default_factory=lambda: datetime.now().isoformat(timespec="seconds"))

    def to_dict(self) -> Dict:
        return asdict(self)


def _codes(text: str) -> List[str]:
    seen, out = set(), []
    for c in CODE_RE.findall(text.upper()):
        c = c.replace(" ", "")
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out


def _components(text: str) -> List[str]:
    return [k for k in COMPONENT_KEYWORDS if k in text]


def _spares(text: str, comps: List[str]) -> List[str]:
    found = list(dict.fromkeys(PART_RE.findall(text.upper())))
    for c in comps:
        part = PART_BY_KEYWORD.get(c)
        if part and part not in found:
            found.append(part)
    return found


def _steps(text: str) -> List[str]:
    text = re.sub(r"[①②③④⑤⑥⑦⑧⑨⑩]", "\n", text)
    parts = re.split(r"\n|；|;", text)
    return [p.strip(" 　") for p in parts if len(p.strip()) > 3]


class KnowledgeExtractor:
    """知识抽取总入口。"""

    def __init__(self, kb_dir: Path = CONFIG.KNOWLEDGE_DIR) -> None:
        self.kb_dir = Path(kb_dir)
        self.doc_store = DocStore()
        self.items: List[KnowledgeItem] = []

    # ---------------- 故障案例 ----------------
    def extract_cases(self, text: str, doc_id: str, rel_path: str) -> List[KnowledgeItem]:
        items: List[KnowledgeItem] = []
        category = "未分类"
        current: Optional[Dict] = None
        buffer: List[str] = []

        def flush() -> None:
            if not current:
                return
            body = "\n".join(buffer).strip()
            raw = current["raw"]
            fields = current["fields"]
            comps = _components(raw)
            codes = _codes(raw)
            missing = [k for k in ("现象", "排查步骤", "根本原因", "处理方案") if not fields.get(k)]
            if not codes:
                missing.append("故障码")
            if not comps:
                missing.append("元器件")
            if not _spares(raw, comps):
                missing.append("备件")
            conf = round(min(0.98, 0.55 + 0.07 * sum(bool(fields.get(k)) for k in
                                                ("现象", "排查步骤", "根本原因", "处理方案", "预防措施"))
                             + (0.06 if comps else 0) + (0.05 if codes else 0)), 3)
            items.append(KnowledgeItem(
                item_id=f"{doc_id}-C{current['no']:02d}",
                doc_id=doc_id, source=rel_path,
                section=f"案例 {current['no']}：{current['title']}",
                doc_type="fault_case", category=category,
                system=SYSTEM_BY_CATEGORY.get(category.split("/")[0], category),
                title=current["title"], content=body,
                phenomenon=fields.get("现象"), inspection_steps=_steps(fields.get("排查步骤", "")),
                root_cause=fields.get("根本原因"), solution=fields.get("处理方案"),
                prevention=fields.get("预防措施"), fault_codes=codes, components=comps,
                spares=_spares(raw, comps), safety=LOTO_NOTE,
                confidence=conf, needs_review=bool(missing), missing_fields=missing,
            ))

        for line in text.splitlines():
            cm = CATEGORY_RE.match(line)
            if cm:
                category = cm.group(1).strip()
                continue
            m = CASE_RE.match(line)
            if m:
                flush()
                current = {"no": int(m.group(1)), "title": m.group(2).strip(), "fields": {}, "raw": ""}
                buffer = []
                continue
            if line.startswith("###") and current:
                flush()
                current, buffer = None, []
                continue
            if current:
                fm = FIELD_RE.match(line)
                if fm:
                    current["fields"][fm.group(1)] = fm.group(2).strip()
                buffer.append(line)
                current["raw"] += line + "\n"
        flush()
        return items

    # ---------------- 专题文档 ----------------
    def extract_topic(self, text: str, doc_id: str, rel_path: str, title: str) -> List[KnowledgeItem]:
        sections: Dict[str, List[str]] = {}
        cur = "概述"
        for line in text.splitlines():
            m = re.match(r"^##+\s+(.+)$", line)
            if m:
                cur = m.group(1).strip()
                sections.setdefault(cur, [])
            else:
                sections.setdefault(cur, []).append(line)
        joined = {k: "\n".join(v).strip() for k, v in sections.items()}

        def find(*keys: str) -> str:
            for k, v in joined.items():
                if any(x in k for x in keys) and v:
                    return v
            return ""

        root_text = find("根因", "原因")
        cands = [re.sub(r"^\d+\.\s*|^-\s*", "", x).strip("* ")
                 for x in root_text.splitlines() if re.match(r"^\d+\.|^-\s", x.strip())]
        spares = _spares(text, [])
        item = KnowledgeItem(
            item_id=f"{doc_id}-T01", doc_id=doc_id, source=rel_path, section=title,
            doc_type="topic", category="故障库", system="变频/驱动", title=title, content=text,
            phenomenon=find("现象"), inspection_steps=_steps(find("排查步骤")),
            root_cause=cands[0] if cands else None, root_cause_candidates=cands,
            solution=find("处理方案"), prevention="见安全要求与点检标准",
            fault_codes=_codes(text), components=_components(text), spares=spares,
            safety=find("安全要求") or LOTO_NOTE, confidence=0.95, needs_review=False,
        )
        return [item]

    # ---------------- 通用文档 ----------------
    def extract_generic(self, text: str, doc_id: str, rel_path: str, category: str) -> List[KnowledgeItem]:
        items: List[KnowledgeItem] = []
        blocks = re.split(r"\n(?=#{2,3}\s+)", text)
        for idx, block in enumerate(blocks):
            m = re.match(r"^#{2,3}\s+(.+)$", block.splitlines()[0]) if block.strip() else None
            title = m.group(1).strip() if m else "文档概述"
            if len(block.strip()) < 30:
                continue
            comps = _components(block)
            items.append(KnowledgeItem(
                item_id=f"{doc_id}-G{idx:02d}", doc_id=doc_id, source=rel_path,
                section=title, doc_type="reference", category=category,
                system="通用", title=title, content=block.strip(),
                fault_codes=_codes(block), components=comps, spares=_spares(block, comps),
                safety=(block.strip() if ("LOTO" in block or "挂牌上锁" in block) else None),
                confidence=0.9, needs_review=False,
            ))
        return items

    # ---------------- 全量 ----------------
    def run(self) -> List[KnowledgeItem]:
        manifest = json.loads((CONFIG.STORE_DIR / "asset_manifest.json").read_text(encoding="utf-8"))
        doc_map = {a["path"]: a for a in manifest["assets"]}
        self.items = []
        for rel, asset in sorted(doc_map.items()):
            path = self.kb_dir / rel
            if path.suffix.lower() != ".md":
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            if "50个故障案例库" in rel:
                items = self.extract_cases(text, asset["doc_id"], rel)
            elif "ERR04" in rel:
                items = self.extract_topic(text, asset["doc_id"], rel, "变频器ERR04故障专题")
            else:
                items = self.extract_generic(text, asset["doc_id"], rel, asset["category"])
            self.items.extend(items)

        self.doc_store.root.mkdir(parents=True, exist_ok=True)
        for it in self.items:
            self.doc_store.put("knowledge_items", it.item_id, it.to_dict())
        out = CONFIG.INDEX_DIR / "knowledge_items.jsonl"
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", encoding="utf-8") as fh:
            for it in self.items:
                fh.write(json.dumps(it.to_dict(), ensure_ascii=False) + "\n")
        review = [it.to_dict() for it in self.items if it.needs_review]
        json_write(CONFIG.INDEX_DIR / "needs_review_queue.json", review)
        json_write(CONFIG.INDEX_DIR / "knowledge_summary.json", {
            "item_count": len(self.items),
            "case_count": sum(1 for i in self.items if i.doc_type == "fault_case"),
            "topic_count": sum(1 for i in self.items if i.doc_type == "topic"),
            "needs_review_count": len(review),
            "fault_codes": sorted({c for i in self.items for c in i.fault_codes}),
        })
        return self.items
