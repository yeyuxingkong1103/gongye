# -*- coding: utf-8 -*-
"""任务4：三策略切块 —— 固定 / 工业语义锚点 / Parent-Child。

对照设计（同一测试集计算 Hit@3）
--------------------------------
* fixed        : 工单02 基线，500 字符 + 50 重叠，无语义边界，表格与安全框会被截断；
* anchor       : 按案例/章节/设备/故障码等语义锚点切块，五段式信息保持完整，
                 LOTO 安全要求与排查步骤强制同块；
* parent_child : Parent 保留完整案例供上下文补全，Child 按现象/排查与安全/根因/
                 处理/预防/备件细切用于精确召回。

每个 Chunk 带唯一 ID、来源文档/章节/页码/设备/故障码/元器件/备件元数据，
并包含 ``memory_type=long_term`` 与 ``entity_id``，供 03-3 记忆检索按实体过滤。
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from ..common.config import CONFIG
from ..common.utils import json_write, read_jsonl

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")


@dataclass
class Chunk:
    """一个可检索切块。"""

    chunk_id: str
    doc_id: str
    source: str
    section: str
    text: str
    strategy: str
    page: int = 1
    level: str = "chunk"
    parent_id: Optional[str] = None
    item_id: Optional[str] = None
    category: str = ""
    device_type: Optional[str] = None
    fault_codes: List[str] = field(default_factory=list)
    components: List[str] = field(default_factory=list)
    spare_part_no: Optional[str] = None
    has_safety: bool = False
    memory_type: str = "long_term"
    entity_id: str = ""
    version: str = CONFIG.CHUNK_VERSION

    def to_dict(self) -> Dict:
        return asdict(self)


def split_text(text: str, size: int, overlap: int) -> List[str]:
    """递归字符切块（段落 → 行 → 句号），用于固定基线与超长切片。"""
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not text:
        return []
    chunks, start = [], 0
    while start < len(text):
        end = min(len(text), start + size)
        if end < len(text):
            cut = max(text.rfind("\n\n", start, end), text.rfind("\n", start, end),
                      text.rfind("。", start, end))
            if cut > start + size // 2:
                end = cut + 1
        chunks.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return [c for c in chunks if c]


class Chunker:
    """三策略切块器。"""

    def __init__(self, kb_dir: Path = CONFIG.KNOWLEDGE_DIR) -> None:
        self.kb_dir = Path(kb_dir)

    # ---------------- 固定基线 ----------------
    def fixed_chunks(self, manifest: Dict) -> List[Chunk]:
        chunks: List[Chunk] = []
        for asset in manifest["assets"]:
            if asset["fmt"] != ".md" or asset["parse_status"] == "UNSUPPORTED":
                continue
            text = (self.kb_dir / asset["path"]).read_text(encoding="utf-8", errors="ignore")
            section = "（未识别章节）"
            for idx, part in enumerate(split_text(text, CONFIG.FIXED_CHUNK_SIZE,
                                                  CONFIG.FIXED_CHUNK_OVERLAP)):
                match = HEADING_RE.search(part)
                if match:
                    section = match.group(2).strip()
                chunks.append(Chunk(
                    chunk_id=f"{asset['doc_id']}-F{idx:04d}", doc_id=asset["doc_id"],
                    source=asset["path"], section=section, text=part, strategy="fixed",
                    page=1 + idx // 3, category=asset["category"],
                    entity_id=asset["doc_id"], has_safety=("LOTO" in part or "挂牌上锁" in part),
                ))
        return chunks

    # ---------------- 语义锚点 ----------------
    def anchor_chunks(self, items: List[Dict]) -> List[Chunk]:
        chunks: List[Chunk] = []
        for item in items:
            body = self._anchor_text(item)
            entity = self._entity(item)
            for idx, part in enumerate(split_text(body, CONFIG.ANCHOR_CHUNK_SIZE, 80)):
                chunks.append(self._make_chunk(item, part, "anchor", f"{item['item_id']}-A{idx:02d}",
                                               entity=entity))
        return chunks

    # ---------------- Parent-Child ----------------
    def parent_child_chunks(self, items: List[Dict]) -> List[Chunk]:
        chunks: List[Chunk] = []
        for item in items:
            parent_id = f"{item['item_id']}-P"
            parent_text = self._anchor_text(item)
            parent = self._make_chunk(item, parent_text, "parent_child", parent_id,
                                      entity=self._entity(item))
            parent.level = "parent"
            chunks.append(parent)
            for idx, part in enumerate(self._child_parts(item)):
                child = self._make_chunk(item, part, "parent_child",
                                         f"{item['item_id']}-C{idx:02d}", entity=self._entity(item))
                child.level = "child"
                child.parent_id = parent_id
                chunks.append(child)
        return chunks

    # ---------------- 辅助 ----------------
    @staticmethod
    def _entity(item: Dict) -> str:
        return item.get("fault_code") or item.get("component_id") or item.get("doc_id", "")

    @staticmethod
    def _make_chunk(item: Dict, text: str, strategy: str, chunk_id: str, entity: str) -> Chunk:
        return Chunk(
            chunk_id=chunk_id, doc_id=item["doc_id"], source=item.get("source_document", ""),
            section=item.get("source_section", ""), text=text, strategy=strategy,
            page=int(item.get("source_page") or 1), item_id=item.get("item_id"),
            category=item.get("category", ""), device_type=item.get("device_type"),
            fault_codes=[item["fault_code"]] if item.get("fault_code") else [],
            components=[item["component_name"]] if item.get("component_name") else [],
            spare_part_no=item.get("spare_part_no"),
            has_safety=bool(item.get("safety_requirement")),
            memory_type="long_term", entity_id=entity,
        )

    @staticmethod
    def _anchor_text(item: Dict) -> str:
        lines = [f"【{item.get('source_section') or item['title']}】",
                 f"来源：{item.get('source_document')} 第{item.get('source_page') or 1}页"]
        if item.get("fault_code"):
            lines.append(f"故障码：{item['fault_code']}")
        if item.get("device_type"):
            lines.append(f"设备类型：{item['device_type']}")
        if item.get("component_name"):
            lines.append(f"部件：{item['component_name']}")
        if item.get("fault_symptom"):
            lines.append(f"故障现象：{item['fault_symptom']}")
        steps = "；".join(item.get("inspection_steps") or [])
        safety = item.get("safety_requirement") or ""
        if steps or safety:
            # 关键：排查步骤与 LOTO 安全要求写在同一个自然段，切块时不可分离
            lines.append(f"排查步骤与安全要求：{steps}。{safety}")
        if item.get("root_cause"):
            lines.append(f"根本原因：{item['root_cause']}")
        if item.get("repair_action"):
            lines.append(f"处理方案：{item['repair_action']}")
        if item.get("prevention"):
            lines.append(f"预防措施：{item['prevention']}")
        if item.get("spare_part_nos"):
            lines.append(f"备件：{'、'.join(item['spare_part_nos'])}")
        if item.get("doc_type") == "reference":
            lines.append(item.get("content", ""))
        return "\n\n".join([line for line in lines if line.strip()])

    @staticmethod
    def _child_parts(item: Dict) -> List[str]:
        """按语义子块切 Child；安全要求与排查步骤合并，不单独成块。

        Child 前缀携带案例标题/故障码/设备/部件等判别信息，避免短切片丢失上下文，
        同时不复制 Parent 全文。
        """
        meta = [f"【{item.get('source_section') or item['title']}】"]
        if item.get("fault_code"):
            meta.append(f"故障码 {item['fault_code']}")
        if item.get("device_type"):
            meta.append(f"设备 {item['device_type']}")
        if item.get("component_name"):
            meta.append(f"部件 {item['component_name']}")
        prefix = "｜".join(meta) + "｜"
        parts: List[str] = []
        if item.get("fault_symptom"):
            parts.append(f"{prefix} 故障现象：{item['fault_symptom']}")
        steps = "；".join(item.get("inspection_steps") or [])
        safety = item.get("safety_requirement") or ""
        if steps or safety:
            parts.append(f"{prefix} 排查与安全步骤：{steps}。{safety}")
        if item.get("root_cause"):
            parts.append(f"{prefix} 根本原因：{item['root_cause']}")
        if item.get("repair_action"):
            parts.append(f"{prefix} 处理方案：{item['repair_action']}")
        if item.get("prevention"):
            parts.append(f"{prefix} 预防措施：{item['prevention']}")
        if item.get("spare_part_nos"):
            parts.append(f"{prefix} 备件：{'、'.join(item['spare_part_nos'])}")
        if not parts:
            parts = split_text(item.get("content", ""), CONFIG.CHILD_CHUNK_SIZE, 40)
        expanded: List[str] = []
        for part in parts:
            expanded.extend(split_text(part, CONFIG.CHILD_CHUNK_SIZE, 40) if len(part) > CONFIG.CHILD_CHUNK_SIZE else [part])
        return expanded

    # ---------------- 构建 ----------------
    def build(self, strategy: str) -> List[Chunk]:
        manifest = json.loads((CONFIG.STORE_DIR / "asset_manifest.json").read_text(encoding="utf-8"))
        items = read_jsonl(CONFIG.INDEX_DIR / "knowledge_items.jsonl")
        if strategy == "fixed":
            chunks = self.fixed_chunks(manifest)
        elif strategy == "anchor":
            chunks = self.anchor_chunks(items)
        elif strategy == "parent_child":
            chunks = self.parent_child_chunks(items)
        else:
            raise ValueError(f"未知切块策略 {strategy}")
        out = CONFIG.INDEX_DIR / f"chunks_{strategy}.jsonl"
        with out.open("w", encoding="utf-8") as fh:
            for chunk in chunks:
                fh.write(json.dumps(chunk.to_dict(), ensure_ascii=False) + "\n")
        meta = {
            "strategy": strategy, "chunk_count": len(chunks),
            "parent_count": sum(1 for c in chunks if c.level == "parent"),
            "child_count": sum(1 for c in chunks if c.level == "child"),
            "avg_len": round(sum(len(c.text) for c in chunks) / max(1, len(chunks)), 1),
            "safety_chunks": sum(1 for c in chunks if c.has_safety),
            "version": CONFIG.CHUNK_VERSION,
        }
        json_write(CONFIG.INDEX_DIR / f"chunks_{strategy}_meta.json", meta)
        return chunks
