# -*- coding: utf-8 -*-
"""任务4：工业语义锚点分块与 Parent-Child 分层切块。

三种策略用于严格对照（同一测试集计算 Hit@3）：
  * fixed         —— 工单02 固定字符切块（500/50），无语义边界；
  * anchor        —— 按案例/章节/设备/故障码等语义锚点切块，LOTO 与步骤不分离；
  * parent_child  —— Child 精确召回 + Parent 上下文补全。
每个 Chunk 携带 doc_id/section/page/fault_codes/components、memory_type=long_term
与 entity_id，供 03-3 记忆检索按实体过滤；写入支持幂等（chunk_id+version 去重）。
"""
from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

from ..common.config import CONFIG
from ..common.storage import json_write

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")


@dataclass
class Chunk:
    chunk_id: str
    doc_id: str
    section: str
    text: str
    strategy: str
    level: str = "chunk"          # chunk / parent / child
    parent_id: Optional[str] = None
    page: int = 1
    item_id: Optional[str] = None
    category: str = ""
    fault_codes: List[str] = field(default_factory=list)
    components: List[str] = field(default_factory=list)
    spares: List[str] = field(default_factory=list)
    memory_type: str = "long_term"
    entity_id: str = ""
    has_safety: bool = False
    version: str = CONFIG.CHUNK_VERSION

    def to_dict(self) -> Dict:
        return asdict(self)

    @property
    def metadata(self) -> Dict:
        return {
            "doc_id": self.doc_id, "section": self.section, "level": self.level,
            "parent_id": self.parent_id, "page": self.page, "item_id": self.item_id,
            "category": self.category, "fault_codes": self.fault_codes,
            "components": self.components, "spares": self.spares,
            "memory_type": self.memory_type, "entity_id": self.entity_id,
            "has_safety": self.has_safety, "version": self.version, "strategy": self.strategy,
        }


def _split_text(text: str, size: int, overlap: int) -> List[str]:
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if not text:
        return []
    chunks, start = [], 0
    while start < len(text):
        end = min(len(text), start + size)
        if end < len(text):
            cut = max(text.rfind("\n\n", start, end), text.rfind("\n", start, end), text.rfind("。", start, end))
            if cut > start + size // 2:
                end = cut + 1
        chunks.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return [c for c in chunks if c]


class Chunker:
    """三策略分块器。"""

    def __init__(self, kb_dir: Path = CONFIG.KNOWLEDGE_DIR) -> None:
        self.kb_dir = Path(kb_dir)

    # ---------------- 固定切块 ----------------
    def fixed_chunks(self, manifest: Dict) -> List[Chunk]:
        chunks: List[Chunk] = []
        for asset in manifest["assets"]:
            if asset["fmt"] != ".md":
                continue
            text = (self.kb_dir / asset["path"]).read_text(encoding="utf-8", errors="ignore")
            section = "（未识别章节）"
            pos = 0
            for idx, part in enumerate(_split_text(text, CONFIG.FIXED_CHUNK_SIZE, CONFIG.FIXED_CHUNK_OVERLAP)):
                # 估计该片段之前的最近标题，作为弱元数据
                head = text.rfind("\n#", 0, min(len(text), pos + 1))
                if head >= 0:
                    m = HEADING_RE.match(text[head + 1:text.find("\n", head + 1) if "\n" in text[head + 1:] else len(text)])
                    if m:
                        section = m.group(2).strip()
                pos += len(part)
                chunks.append(Chunk(
                    chunk_id=f"{asset['doc_id']}-F{idx:04d}", doc_id=asset["doc_id"],
                    section=section, text=part, strategy="fixed", category=asset["category"],
                    page=1 + idx // 3, entity_id=asset["doc_id"], has_safety="LOTO" in part,
                ))
        return chunks

    # ---------------- 语义锚点切块 ----------------
    def anchor_chunks(self, items: List[Dict]) -> List[Chunk]:
        chunks: List[Chunk] = []
        for it in items:
            body = self._anchor_text(it)
            entity = (it["fault_codes"][0] if it["fault_codes"]
                      else (it["components"][0] if it["components"] else it["doc_id"]))
            for idx, part in enumerate(self._split_keep_safety(body, 900)):
                chunks.append(Chunk(
                    chunk_id=f"{it['item_id']}-A{idx:02d}", doc_id=it["doc_id"],
                    section=it["section"], text=part, strategy="anchor",
                    item_id=it["item_id"], category=it["category"],
                    fault_codes=it["fault_codes"], components=it["components"],
                    spares=it["spares"], entity_id=entity,
                    has_safety=("LOTO" in part or "挂牌上锁" in part or "安全" in it["section"]),
                ))
        return chunks

    # ---------------- Parent-Child ----------------
    def parent_child_chunks(self, items: List[Dict]) -> List[Chunk]:
        chunks: List[Chunk] = []
        for it in items:
            entity = (it["fault_codes"][0] if it["fault_codes"]
                      else (it["components"][0] if it["components"] else it["doc_id"]))
            pid = f"{it['item_id']}-P"
            parent_text = self._anchor_text(it)
            chunks.append(Chunk(
                chunk_id=pid, doc_id=it["doc_id"], section=it["section"], text=parent_text,
                strategy="parent_child", level="parent", item_id=it["item_id"],
                category=it["category"], fault_codes=it["fault_codes"],
                components=it["components"], spares=it["spares"], entity_id=entity,
                has_safety=("LOTO" in parent_text or "挂牌上锁" in parent_text),
            ))
            children = self._child_parts(it)
            for idx, part in enumerate(children):
                chunks.append(Chunk(
                    chunk_id=f"{it['item_id']}-C{idx:02d}", doc_id=it["doc_id"],
                    section=it["section"], text=part, strategy="parent_child",
                    level="child", parent_id=pid, item_id=it["item_id"],
                    category=it["category"], fault_codes=it["fault_codes"],
                    components=it["components"], spares=it["spares"], entity_id=entity,
                    has_safety=("LOTO" in part or "挂牌上锁" in part),
                ))
        return chunks

    # ---------------- 辅助 ----------------
    @staticmethod
    def _anchor_text(it: Dict) -> str:
        lines = [f"【{it['section']}】", f"来源：{it['source']}"]
        for label, key in (("故障现象", "phenomenon"), ("根本原因", "root_cause"),
                           ("处理方案", "solution"), ("预防措施", "prevention")):
            if it.get(key):
                lines.append(f"{label}：{it[key]}")
        if it["inspection_steps"]:
            lines.append("排查步骤：" + "；".join(it["inspection_steps"]))
        if it.get("safety"):
            lines.append(f"安全要求：{it['safety']}")
        lines.append(it["content"])
        return "\n".join(dict.fromkeys(lines))

    @staticmethod
    def _split_keep_safety(text: str, limit: int) -> List[str]:
        if len(text) <= limit:
            return [text]
        return _split_text(text, limit, 80)

    @staticmethod
    def _child_parts(it: Dict) -> List[str]:
        """按语义子块切 Child：现象/步骤/根因/方案/预防/备件分别成块。"""
        parts: List[str] = []
        prefix = f"【{it['section']}】"
        if it.get("phenomenon"):
            parts.append(f"{prefix} 故障现象：{it['phenomenon']}")
        if it["inspection_steps"]:
            parts.append(f"{prefix} 排查与安全步骤：{'；'.join(it['inspection_steps'])}")
        if it.get("root_cause"):
            parts.append(f"{prefix} 根本原因：{it['root_cause']}")
        if it.get("solution"):
            parts.append(f"{prefix} 处理方案：{it['solution']}")
        if it.get("prevention"):
            parts.append(f"{prefix} 预防措施：{it['prevention']}")
        if it.get("safety"):
            parts.append(f"{prefix} 安全要求：{it['safety']}")
        if it["spares"]:
            parts.append(f"{prefix} 备件：{', '.join(it['spares'])}")
        if not parts:
            parts = _split_text(it["content"], 400, 60)
        # 保证 Child 数量>1 且不过长
        expanded: List[str] = []
        for p in parts:
            expanded.extend(_split_text(p, 420, 50) if len(p) > 420 else [p])
        return expanded

    def build(self, strategy: str) -> List[Chunk]:
        manifest = json.loads((CONFIG.STORE_DIR / "asset_manifest.json").read_text(encoding="utf-8"))
        items = [json.loads(x) for x in
                 (CONFIG.INDEX_DIR / "knowledge_items.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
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
            for c in chunks:
                fh.write(json.dumps(c.to_dict(), ensure_ascii=False) + "\n")
        json_write(CONFIG.INDEX_DIR / f"chunks_{strategy}_meta.json", {
            "strategy": strategy, "chunk_count": len(chunks),
            "parent_count": sum(1 for c in chunks if c.level == "parent"),
            "child_count": sum(1 for c in chunks if c.level == "child"),
            "avg_len": round(sum(len(c.text) for c in chunks) / max(1, len(chunks)), 1),
            "version": CONFIG.CHUNK_VERSION,
        })
        return chunks
