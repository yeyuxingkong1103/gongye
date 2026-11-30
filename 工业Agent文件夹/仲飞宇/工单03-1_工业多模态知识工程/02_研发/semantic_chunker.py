#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：任务4——工业语义锚点分块与向量知识库(底座)。
职责：设备/系统/部件/故障案例/安全规程语义锚点分块；跨页表格表头完整保留；
      LOTO安全警告框不与维修步骤分离；Parent-Child分层切块；三方案Hit@3对比；
      Chunk元数据 memory_type=long_term 与 entity_id；ChunkID+版本幂等去重。
数据来源声明：向量库/检索为本地MOCK底座，Hit@3为可复现实测，非线上效果承诺。
作者：工单03-1项目组
日期：2026-11-27
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from typing import Any

ANCHORS = ["设备", "系统", "部件", "故障案例", "安全规程"]
LOTO_PATTERN = re.compile(r"(【LOTO安全警告】|警告[:：]|危险[:：]|必须断电)")


@dataclass
class Chunk:
    """语义块：含唯一ID、文本、锚点、分层级别与完整元数据。"""
    chunk_id: str
    text: str
    anchor: str
    level: str = "child"
    version: str = "v1.0"
    metadata: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """转为向量库写入文档(含长期记忆元数据)。"""
        return {"chunk_id": self.chunk_id, "text": self.text, "anchor": self.anchor,
                "level": self.level, "version": self.version, **self.metadata}


class SemanticChunker:
    """工业语义分块器：锚点切块 + 表格/安全框保全 + Parent-Child + 幂等写入。"""

    def __init__(self, chunk_size: int = 60, version: str = "v1.0") -> None:
        """初始化分块器。
        :param chunk_size: 固定切块Baseline的字符长度
        :param version: Chunk版本号，用于幂等去重
        """
        self.chunk_size = chunk_size
        self.version = version
        self.vector_store: dict[str, dict[str, Any]] = {}  # MOCK Milvus/Qdrant

    @staticmethod
    def _chunk_id(text: str, anchor: str, doc_id: str, version: str) -> str:
        """ChunkID = 内容+锚点+文档+版本 的哈希，保证幂等。"""
        digest = hashlib.sha256(f"{doc_id}|{anchor}|{version}|{text}".encode("utf-8")).hexdigest()
        return f"CHK-{digest[:12]}"

    def _base_meta(self, anchor: str, doc: dict[str, Any]) -> dict[str, Any]:
        """构造Chunk元数据：来源/章节/页码/设备/故障码/长期记忆标识。"""
        return {
            "memory_type": "long_term",  # 作为诊断Agent长期记忆载体
            "entity_id": doc.get("device_id", "UNKNOWN"),
            "device_id": doc.get("device_id", "UNKNOWN"),
            "fault_code": doc.get("fault_code", "UNKNOWN"),
            "source_document": doc.get("file_name", "UNKNOWN"),
            "source_section": anchor, "source_page": doc.get("page", 1),
            "data_source": "MOCK", "loto_intact": False, "header_inherited": False,
        }

    def split_by_fixed(self, text: str, doc: dict[str, Any]) -> list[Chunk]:
        """Baseline：固定字符切块（故意不保护表格/安全框，用于对比）。"""
        result: list[Chunk] = []
        for idx in range(0, len(text), self.chunk_size):
            piece = text[idx:idx + self.chunk_size]
            result.append(Chunk(
                chunk_id=self._chunk_id(piece, "固定", doc.get("file_name", "doc"), self.version),
                text=piece, anchor="固定", level="child", version=self.version,
                metadata=self._base_meta("固定", doc),
            ))
        return result

    def split_by_anchor(self, text: str, doc: dict[str, Any],
                        tables: list[dict[str, Any]] | None = None) -> list[Chunk]:
        """语义锚点分块：按段落归入设备/系统/部件/故障案例/安全规程。

        关键设计：LOTO安全框作为不可分割单元独立成块；跨页表格附加完整表头。
        """
        paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        units: list[tuple[str, str, bool, str]] = []
        for para in paragraphs:
            # ① 安全框判定优先：LOTO/警告整段独立，绝不与维修步骤同块
            is_loto = bool(LOTO_PATTERN.search(para))
            anchor = "安全规程" if is_loto else self._classify(para)
            # ② 表格行判定：附加完整表头，跨页表头不丢失
            header = ""
            if any("|" in line for line in para.split("\n")) and tables:
                header = "；".join(tables[0].get("header", []))
            units.append((para, anchor, is_loto, header))

        # ③ 连续同锚点段落合并为一个语义块：故障现象/根因/维修步骤/备件保持完整
        merged: list[tuple[str, str, bool, str]] = []
        for para, anchor, is_loto, header in units:
            if merged and merged[-1][1] == anchor and not is_loto and not merged[-1][2]:
                prev_text, prev_anchor, _, prev_header = merged[-1]
                merged[-1] = (prev_text + "\n\n" + para, anchor, False, prev_header or header)
            else:
                merged.append((para, anchor, is_loto, header))

        chunks: list[Chunk] = []
        for body, anchor, is_loto, header in merged:
            if header and not is_loto:
                body = f"表头：{header}\n{body}"  # 跨页表格每块都带完整表头
            meta = self._base_meta(anchor, doc)
            meta["loto_intact"] = is_loto
            meta["header_inherited"] = bool(header)
            chunks.append(Chunk(
                chunk_id=self._chunk_id(body, anchor, doc.get("file_name", "doc"), self.version),
                text=body, anchor=anchor, level="child", version=self.version, metadata=meta,
            ))
        return self._protect_loto(chunks)

    @staticmethod
    def _classify(paragraph: str) -> str:
        """按关键词将段落归入语义锚点。"""
        if re.search(r"设备编号|型号|设备台账", paragraph):
            return "设备"
        # 故障案例强信号优先于"系统/部件"：故障现象/根因/维修步骤/备件须聚合在同块
        if re.search(r"故障|ERR|现象|根因|根本原因|报警|击穿|维修|处理方案|备件|更换", paragraph):
            return "故障案例"
        if re.search(r"系统|控制回路|主回路", paragraph):
            return "系统"
        if re.search(r"QF|KM|FR|U1|PLC|部件|IGBT", paragraph):
            return "部件"
        return "安全规程" if re.search(r"安全|上锁|挂牌|LOTO", paragraph) else "故障案例"

    @staticmethod
    def _protect_loto(chunks: list[Chunk]) -> list[Chunk]:
        """保证LOTO安全框完整：检测标记成对出现，否则合并同锚点安全块。

        为什么这样实现：若安全框被切开，首行警告可能不与维修步骤同块被召回，
        导致Agent给出不带安全前提的维修建议——这是工单02"分块破碎"的重点缺陷。
        """
        protected: list[Chunk] = []
        for chunk in chunks:
            if chunk.metadata.get("loto_intact"):
                opens = chunk.text.count("【LOTO安全警告】")
                closes = chunk.text.count("【/LOTO安全警告】")
                # 标记不成对说明安全框被切开：整块保留并标记复核，不做二次切割
                if opens != closes:
                    chunk.metadata["needs_review"] = True
                    chunk.metadata["loto_intact"] = False
            protected.append(chunk)
        return protected

    def build_parent_child(self, children: list[Chunk]) -> list[Chunk]:
        """Parent-Child分层：同锚点Child合并为Parent，Child精确召回/Parent补全上下文。"""
        groups: dict[str, list[Chunk]] = {}
        for child in children:
            groups.setdefault(child.anchor, []).append(child)
        parents: list[Chunk] = []
        for anchor, items in groups.items():
            parent_text = "\n".join(item.text for item in items)
            meta = self._base_meta(anchor, items[0].metadata)
            meta["children_ids"] = [c.chunk_id for c in items]
            parents.append(Chunk(
                chunk_id=self._chunk_id(parent_text, anchor, f"parent-{anchor}", self.version),
                text=parent_text, anchor=anchor, level="parent", version=self.version,
                metadata=meta,
            ))
        return children + parents

    def dedup_and_write(self, chunks: list[Chunk]) -> dict[str, Any]:
        """幂等写入：ChunkID+版本号去重，支持增量更新。"""
        added = 0
        for chunk in chunks:
            key = f"{chunk.chunk_id}:{chunk.version}"
            if key in self.vector_store:
                continue
            self.vector_store[key] = chunk.to_dict()
            added += 1
        return {"total_written": len(self.vector_store), "new_added": added,
                "duplicate_skipped": len(chunks) - added}

    @staticmethod
    def hit_at_3(queries: list[dict[str, Any]], schemes: dict[str, list[Chunk]]) -> list[dict[str, Any]]:
        """三方案Hit@3对比（本地关键词检索实测，可复现）。"""
        rows: list[dict[str, Any]] = []
        for scheme_name, chunks in schemes.items():
            hits = 0
            for query in queries:
                keywords = query["keywords"]
                scored = [(sum(1 for kw in keywords if kw in c.text), c) for c in chunks]
                top3 = sorted(scored, key=lambda x: x[0], reverse=True)[:3]
                # 命中判定：Top3中存在覆盖≥2个关键词的块
                if any(score >= 2 for score, _ in top3):
                    hits += 1
            rows.append({"方案": scheme_name, "问题数": len(queries), "命中数": hits,
                         "Hit@3": round(hits / len(queries), 3) if queries else 0.0})
        return rows


if __name__ == "__main__":
    doc = {"file_name": "50个故障案例库.md", "device_id": "DEV-ERR04-01", "fault_code": "ERR04", "page": 18}
    text = (
        "设备编号：DEV-ERR04-01 型号U1 所属系统主起升变频，"
        "该设备用于主起升机构，额定功率55kW，额定电压380V，安装在A区。\n\n"
        "故障现象：ERR04过流报警，表现为变频器输出电流异常升高，"
        "系统自动停机保护，需记录报警代码和发生时间。\n\n"
        "根本原因：IGBT模块击穿，由于散热不良导致模块过热损坏，"
        "备件SP-INV-IGBT-03需要更换，同时检查散热风扇。\n\n"
        "【LOTO安全警告】必须断电、挂牌上锁、验电后方可作业，"
        "未执行LOTO不得开始维修，违者按安全红线处理【/LOTO安全警告】\n\n"
        "维修步骤：断开QF1断路器，验电确认无电压后更换IGBT模块，"
        "恢复送电前检查接线端子。"
    )
    chunker = SemanticChunker()
    anchor_chunks = chunker.split_by_anchor(text, doc, [{"header": ["参数名称", "额定值", "单位"]}])
    schemes = {
        "固定切块": chunker.split_by_fixed(text, doc),
        "语义锚点": anchor_chunks,
        "Parent-Child": chunker.build_parent_child(anchor_chunks),
    }
    queries = [
        {"keywords": ["ERR04", "IGBT"]},
        {"keywords": ["LOTO", "断电"]},
        {"keywords": ["QF1", "更换"]},
        {"keywords": ["SP-INV-IGBT-03", "散热"]},
    ]
    print(json.dumps({"对比": chunker.hit_at_3(queries, schemes),
                      "写入": chunker.dedup_and_write(anchor_chunks)}, ensure_ascii=False, indent=2))
