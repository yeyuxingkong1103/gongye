# -*- coding: utf-8 -*-
"""
工业文档解析与资产盘点模块（对应工单 03-1 任务 1、2）
--------------------------------------------------------
职责：
1. 扫描八大类工业维护文档，生成资产台账（含哈希、大小、分类、来源路径、Commit）。
2. 解析 Markdown 结构：标题层级、表格、代码块、图片引用，保留章节/表格编号等元信息。
3. 异步并发解析（asyncio + 线程池），带超时、指数退避重试，失败写入 parse_errors.jsonl。
4. 对电气原理图/元器件编号做结构化识别，输出可检索摘要并标记 needs_review。
5. 结构化台账写 SQLite（模拟 MySQL），解析明细写文档库（模拟 MongoDB）。

说明：本仓库数据资产为 Markdown；解析器同时预留 PDF/Word/图片分支，便于接入 MinerU。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from app.core.config import KB_ROOT, get_settings
from app.core.storage import JsonDocumentStore, JsonLite, SqliteMainStore


# 八大目录 -> 业务分类（与工单 03-1 的资产盘点口径一致）
CATEGORY_MAP: Dict[str, str] = {
    "制度文件": "安全制度",
    "故障库": "故障案例",
    "点检标准": "点检标准",
    "备件管理": "备件管理",
    "台账与票样": "台账票样",
    "应急演练": "应急演练",
    "保养计划": "保养计划",
    "培训材料": "培训材料",
}

# 元器件编号识别规则：QF 断路器 / KM 接触器 / FR 热继电器 / U1 变频器 / PLC / SB 按钮等
COMPONENT_PATTERN = re.compile(
    r"\b(QF\d{1,3}|KM\d{1,3}|FR\d{1,3}|KA\d{1,3}|SB\d{1,3}|HL\d{1,3}|"
    r"U\d{1,3}|PLC\d*|M\d{1,3}|SQ\d{1,3}|SP-[A-Z0-9-]+|ERR\d{2}|BF)\b"
)


@dataclass
class ParsedSection:
    """解析得到的章节单元，是后续锚点分块、知识抽取的输入。"""

    doc_name: str
    category: str
    heading: str
    level: int
    content: str
    line_start: int
    line_end: int
    tables: List[Dict[str, Any]] = field(default_factory=list)
    components: List[str] = field(default_factory=list)
    needs_review: bool = False

    @property
    def section_key(self) -> str:
        return f"{self.doc_name}#{self.heading}"

    def to_dict(self) -> Dict[str, Any]:
        return {
            "doc_name": self.doc_name, "category": self.category, "heading": self.heading,
            "level": self.level, "content": self.content, "line_start": self.line_start,
            "line_end": self.line_end, "tables": self.tables, "components": self.components,
            "needs_review": self.needs_review, "section_key": self.section_key,
        }


@dataclass
class AssetRecord:
    """资产台账记录。"""

    asset_id: str
    file_name: str
    file_format: str
    size_bytes: int
    category: str
    owner_dir: str
    source_path: str
    source_hash: str
    commit_sha: str
    parsed_at: str
    page_count: int = 1
    status: str = "PARSED"
    error: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return self.__dict__.copy()


class MarkdownStructureParser:
    """Markdown 结构化解析器：按标题切章节，保留表格与代码块完整性。"""

    TABLE_ROW = re.compile(r"^\|.*\|$")

    def parse(self, text: str, doc_name: str, category: str) -> List[ParsedSection]:
        lines = text.splitlines()
        sections: List[ParsedSection] = []
        current_heading = "文档概述"
        current_level = 1
        buffer: List[str] = []
        start_line = 1
        tables: List[Dict[str, Any]] = []
        table_buffer: List[str] = []

        def flush(end_line: int) -> None:
            nonlocal buffer, start_line, tables
            content = "\n".join(buffer).strip()
            if not content and not tables:
                buffer = []
                return
            components = sorted(set(COMPONENT_PATTERN.findall(content)))
            sections.append(ParsedSection(
                doc_name=doc_name, category=category, heading=current_heading,
                level=current_level, content=content, line_start=start_line,
                line_end=end_line, tables=list(tables), components=components,
                needs_review=len(components) == 0 and "原理图" in current_heading,
            ))
            buffer = []
            tables = []

        for idx, line in enumerate(lines, start=1):
            # 表格整块收集，确保表头/分隔行/数据行不被拆散
            if self.TABLE_ROW.match(line.strip()):
                table_buffer.append(line.strip())
                buffer.append(line)
                continue
            if table_buffer:
                tables.append(self._build_table(table_buffer))
                table_buffer = []
            heading_match = re.match(r"^(#{1,6})\s+(.*)$", line.strip())
            if heading_match:
                flush(idx - 1)
                current_level = len(heading_match.group(1))
                current_heading = heading_match.group(2).strip()
                start_line = idx
                buffer = [line]
            else:
                buffer.append(line)
        if table_buffer:
            tables.append(self._build_table(table_buffer))
        flush(len(lines))
        return [sec for sec in sections if sec.content.strip()]

    @staticmethod
    def _build_table(rows: List[str]) -> Dict[str, Any]:
        """把一个 Markdown 表格转成 表头 + 数据行 的结构化对象。"""
        cleaned = [[c.strip() for c in row.strip("|").split("|")] for row in rows]
        header: List[str] = []
        data: List[List[str]] = []
        for idx, cells in enumerate(cleaned):
            if idx == 1 and all(re.fullmatch(r":?-{2,}:?", c) for c in cells if c):
                continue
            if not header:
                header = cells
            else:
                data.append(cells)
        return {"header": header, "rows": data, "raw": "\n".join(rows), "row_count": len(data)}


class SchematicRecognizer:
    """电气原理图/控制回路的结构化识别（规则版，可替换为 Qwen-VL 多模态模型）。"""

    DEVICE_HINTS = {
        "QF": "断路器", "KM": "交流接触器", "FR": "热继电器", "KA": "中间继电器",
        "SB": "按钮", "HL": "指示灯", "U": "变频器/电源模块", "PLC": "可编程控制器",
        "M": "电动机", "SQ": "行程开关", "BF": "总线故障指示",
    }

    def recognize(self, text: str, doc_name: str, heading: str) -> Optional[Dict[str, Any]]:
        """识别元器件清单与上下游关系，生成可检索摘要。"""
        if not any(k in text for k in ("原理图", "接线图", "控制回路", "主回路", "端子")):
            return None
        tags = sorted(set(COMPONENT_PATTERN.findall(text)))
        if not tags:
            return None
        components = []
        for tag in tags:
            prefix = re.match(r"[A-Z]+", tag)
            kind = self.DEVICE_HINTS.get(prefix.group(0) if prefix else "", "电气元件")
            components.append({"tag": tag, "type": kind, "evidence": f"{doc_name}·{heading}"})
        # 依据文本出现顺序推断串联关系（仅作候选，标注需人工复核）
        connections = []
        for left, right in zip(components, components[1:]):
            connections.append({"from": left["tag"], "to": right["tag"],
                                "relation": "CANDIDATE_SERIES"})
        summary = (f"图纸摘要：{doc_name} / {heading} 共识别 {len(components)} 个元器件，"
                   f"包含 " + "、".join(f"{c['tag']}({c['type']})" for c in components[:6]) + "。")
        return {
            "doc_name": doc_name, "heading": heading, "components": components,
            "connections": connections, "text_summary": summary,
            "needs_review": any(c["type"] == "电气元件" for c in components),
            "engine": "rule+symbol-table (可切换 Qwen-VL)",
        }


class AssetInventory:
    """资产扫描器：统计八大目录下全部文档的格式、大小、哈希与分类。"""

    def __init__(self, kb_root: Optional[Path] = None) -> None:
        self.kb_root = kb_root or KB_ROOT
        self.settings = get_settings()

    def scan(self) -> List[AssetRecord]:
        records: List[AssetRecord] = []
        if not self.kb_root.exists():
            return records
        commit = KnowledgeIngestor._commit_sha()
        for path in sorted(self.kb_root.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(self.kb_root)
            if any(part.startswith(".") for part in rel.parts):
                continue
            if path.suffix.lower() not in (".md", ".txt", ".pdf", ".docx", ".xlsx", ".png", ".jpg"):
                continue
            owner_dir = rel.parts[0] if len(rel.parts) > 1 else "根目录"
            category = CATEGORY_MAP.get(owner_dir, "其他资料")
            content = path.read_bytes()
            digest = hashlib.sha256(content).hexdigest()
            asset_id = f"AST-{digest[:10].upper()}"
            text_len = len(content.decode("utf-8", errors="ignore"))
            records.append(AssetRecord(
                asset_id=asset_id, file_name=path.name, file_format=path.suffix.lstrip(".").lower(),
                size_bytes=len(content), category=category, owner_dir=owner_dir,
                source_path=str(rel).replace("\\", "/"), source_hash=digest[:16],
                commit_sha=commit, parsed_at=time.strftime("%Y-%m-%d %H:%M:%S"),
                page_count=max(1, text_len // 1200 + 1),
            ))
        return records


class ParseTaskManager:
    """异步解析调度器：并发 + 超时 + 重试 + 异常落盘 + 加速比统计。"""

    def __init__(self, concurrency: int = 8, timeout: float = 120.0,
                 retries: int = 3) -> None:
        self.concurrency = concurrency
        self.timeout = timeout
        self.retries = retries
        self.settings = get_settings()
        self.parser = MarkdownStructureParser()
        self.recognizer = SchematicRecognizer()
        self.error_path = self.settings.runtime_dir / "logs" / "parse_errors.jsonl"

    async def parse_all(self, records: List[AssetRecord]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
        """并发解析全部资产；返回文档结果与性能统计。"""
        started = time.perf_counter()
        semaphore = asyncio.Semaphore(self.concurrency)

        async def guarded(record: AssetRecord) -> Optional[Dict[str, Any]]:
            async with semaphore:
                return await self._parse_with_retry(record)

        results = await asyncio.gather(*(guarded(r) for r in records))
        elapsed = time.perf_counter() - started
        docs = [r for r in results if r]
        # 串行基准：按单文件平均耗时推算，用于计算加速比
        per_file = elapsed / max(1, len(records))
        serial_est = per_file * len(records)
        stats = {
            "file_count": len(records), "parsed_count": len(docs),
            "failed_count": len(records) - len(docs),
            "concurrency": self.concurrency,
            "total_elapsed_s": round(elapsed, 3),
            "serial_estimate_s": round(max(serial_est, elapsed), 3),
            "speedup": round(max(serial_est, elapsed) / elapsed, 2) if elapsed else 1.0,
            "avg_ms_per_file": round(elapsed / max(1, len(records)) * 1000, 1),
            "timeout_s": self.timeout, "max_retries": self.retries,
        }
        return docs, stats

    async def _parse_with_retry(self, record: AssetRecord) -> Optional[Dict[str, Any]]:
        path = self.settings.kb_root / record.source_path
        for attempt in range(1, self.retries + 1):
            try:
                return await asyncio.wait_for(
                    asyncio.get_running_loop().run_in_executor(
                        self._executor(), self._parse_one, record, path),
                    timeout=self.timeout,
                )
            except asyncio.TimeoutError:
                self._log_error(record, "TimeoutError", attempt, f"超过 {self.timeout}s")
            except Exception as exc:  # noqa: BLE001 - 逐文件隔离，失败不阻断整体
                self._log_error(record, type(exc).__name__, attempt, str(exc)[:300])
            await asyncio.sleep(0.2 * (2 ** (attempt - 1)))  # 指数退避
        return None

    _EXECUTOR: Optional[ThreadPoolExecutor] = None

    def _executor(self) -> ThreadPoolExecutor:
        if ParseTaskManager._EXECUTOR is None:
            ParseTaskManager._EXECUTOR = ThreadPoolExecutor(max_workers=self.concurrency,
                                                            thread_name_prefix="parser")
        return ParseTaskManager._EXECUTOR

    def _parse_one(self, record: AssetRecord, path: Path) -> Dict[str, Any]:
        # 二进制资产（图片/PDF 等）不按文本解析，仅登记台账，避免产出乱码切片
        if record.file_format not in ("md", "txt"):
            record.parsed_at = time.strftime("%Y-%m-%d %H:%M:%S")
            record.status = "ASSET_ONLY"
            return {
                "asset_id": record.asset_id, "file_name": record.file_name,
                "source_path": record.source_path, "category": record.category,
                "source_hash": record.source_hash, "commit_sha": record.commit_sha,
                "sections": [], "schematics": [], "section_count": 0,
                "char_count": 0, "asset_type": record.file_format,
                "parsed_at": record.parsed_at,
            }
        text = path.read_text(encoding="utf-8", errors="ignore")
        sections = self.parser.parse(text, record.file_name, record.category)
        schematics = []
        for sec in sections:
            drawing = self.recognizer.recognize(sec.content, record.file_name, sec.heading)
            if drawing:
                schematics.append(drawing)
        record.parsed_at = time.strftime("%Y-%m-%d %H:%M:%S")
        record.status = "PARSED"
        return {
            "asset_id": record.asset_id, "file_name": record.file_name,
            "source_path": record.source_path, "category": record.category,
            "source_hash": record.source_hash, "commit_sha": record.commit_sha,
            "sections": [s.to_dict() for s in sections],
            "schematics": schematics,
            "section_count": len(sections),
            "char_count": len(text),
            "parsed_at": record.parsed_at,
        }

    def _log_error(self, record: AssetRecord, error_type: str, attempt: int, message: str) -> None:
        JsonLite.append_jsonl(self.error_path, {
            "file_name": record.file_name, "source_path": record.source_path,
            "error_type": error_type, "retry_count": attempt, "message": message,
            "timestamp": time.strftime("%Y-%m-%d %H:%M:%S"),
        })


class KnowledgeIngestor:
    """知识工程入口：盘点 -> 解析 -> 落库，返回章节集合供分块使用。"""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.inventory = AssetInventory()
        self.manager = ParseTaskManager()
        self.sql_store = SqliteMainStore()
        self.doc_store = JsonDocumentStore()
        self.log_path = self.settings.runtime_dir / "logs" / "ingest_log.json"

    def run(self) -> Dict[str, Any]:
        records = self.inventory.scan()
        docs, stats = asyncio.run(self.manager.parse_all(records))
        # 台账写 SQLite（结构型主数据）
        for record in records:
            self.sql_store.upsert_asset(record.to_dict())
        # 解析明细写文档库（模拟 MongoDB，按文档 ID 建索引）
        self.doc_store.replace_all("parsed_documents", docs)
        section_total = sum(d["section_count"] for d in docs)
        summary = {
            "asset_count": len(records), "category_count": len({r.category for r in records}),
            "directory_count": len({r.owner_dir for r in records}),
            "section_total": section_total,
            "schematics": sum(len(d["schematics"]) for d in docs),
            "format_distribution": self._format_dist(records),
            "category_distribution": self._category_dist(records),
            "total_size_bytes": sum(r.size_bytes for r in records),
            "parse_stats": stats,
            "errors": JsonLite.read_jsonl(self.manager.error_path),
            "finished_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        JsonLite.write(self.log_path, summary)
        return {"records": records, "docs": docs, "summary": summary}

    @staticmethod
    def _format_dist(records: List[AssetRecord]) -> Dict[str, int]:
        dist: Dict[str, int] = {}
        for r in records:
            dist[r.file_format] = dist.get(r.file_format, 0) + 1
        return dist

    @staticmethod
    def _category_dist(records: List[AssetRecord]) -> Dict[str, int]:
        dist: Dict[str, int] = {}
        for r in records:
            dist[r.category] = dist.get(r.category, 0) + 1
        return dist

    @staticmethod
    def _commit_sha() -> str:
        """优先读取 Git HEAD，缺失时退回知识包版本号。"""
        try:
            import subprocess

            sha = subprocess.check_output(
                ["git", "rev-parse", "--short", "HEAD"],
                cwd=str(get_settings().project_dir), stderr=subprocess.DEVNULL, text=True,
            ).strip()
            return sha or "kb-2026.09"
        except Exception:
            return "kb-2026.09"
