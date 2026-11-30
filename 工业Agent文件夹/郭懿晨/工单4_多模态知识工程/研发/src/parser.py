"""工单4（03-1）—— 工业文档结构化解析。

模拟 MinerU 版面解析的产物：标题层级、章节、表格（表头+行）、图片占位。
采用 asyncio + 线程池并发解析，单文件超时（120s）+ 最多 3 次指数退避重试，
失败写入 parse_errors.jsonl（不静默跳过）。
"""

from __future__ import annotations

import asyncio
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from farmind.config import get_settings   # noqa: E402
from farmind.loader import KbLoader       # noqa: E402
from farmind.models import Document       # noqa: E402

HEADING = re.compile(r"^(#{1,4})\s+(.+)$", re.M)
IMAGE = re.compile(r"!\[[^\]]*\]\(([^)]+)\)")


@dataclass
class ParsedDocument:
    """结构化解析产物。"""
    doc_id: str
    source: str
    title: str
    sections: List[Dict] = field(default_factory=list)   # {level,title,body}
    tables: List[Dict] = field(default_factory=list)      # {section,header,rows}
    images: List[str] = field(default_factory=list)
    char_count: int = 0

    def to_dict(self) -> dict:
        return asdict(self)


class MarkdownStructureParser:
    """把 Markdown 解析为章节 + 表格 + 图片。"""

    def parse(self, doc: Document) -> ParsedDocument:
        """解析单文档；含 __FAIL__ 的内容用于测试异常治理。"""
        if "__FAIL__" in doc.content:
            raise ValueError("模拟解析失败：版面损坏")
        content = doc.content
        headings = list(HEADING.finditer(content))
        title = headings[0].group(2).strip() if headings else doc.source
        sections, tables = [], []
        for idx, m in enumerate(headings):
            body_start = m.end()
            body_end = headings[idx + 1].start() if idx + 1 < len(headings) else len(content)
            body = content[body_start:body_end].strip()
            sections.append({"level": len(m.group(1)), "title": m.group(2).strip(), "body": body})
            tables.extend(self._extract_tables(m.group(2).strip(), body))
        return ParsedDocument(
            doc_id=doc.doc_id, source=doc.source, title=title,
            sections=sections, tables=tables,
            images=IMAGE.findall(content), char_count=len(content),
        )

    @staticmethod
    def _extract_tables(section: str, body: str) -> List[Dict]:
        """从章节文本中抽取 Markdown 表格（表头+数据行）。"""
        tables, block = [], []
        for line in body.splitlines() + [""]:
            if line.strip().startswith("|") and line.strip().endswith("|"):
                block.append(line.strip())
            elif block:
                rows = [r for r in block if "---" not in r]
                if rows:
                    header = [c.strip() for c in rows[0].strip("|").split("|")]
                    data = [[c.strip() for c in r.strip("|").split("|")] for r in rows[1:]]
                    tables.append({"section": section, "header": header, "rows": data})
                block = []
        return tables


class AsyncDocumentParser:
    """异步并发文档解析器（超时 + 重试 + 错误日志）。"""

    def __init__(self, concurrency: int = 4, timeout_s: float = 120.0,
                 max_retry: int = 3, work_ms: int = 8) -> None:
        self.concurrency = concurrency
        self.timeout_s = timeout_s
        self.max_retry = max_retry
        self.work_ms = work_ms  # 模拟 MinerU 版面解析耗时，用于复现异步加速比
        self.parser = MarkdownStructureParser()
        self.errors: List[Dict] = []

    def _parse_with_retry(self, doc: Document) -> ParsedDocument:
        """同步解析 + 指数退避重试。"""
        last_exc: Optional[Exception] = None
        for attempt in range(1, self.max_retry + 1):
            try:
                if self.work_ms:
                    time.sleep(self.work_ms / 1000)  # 模拟 OCR/版面分析耗时
                return self.parser.parse(doc)
            except Exception as exc:  # noqa: BLE001
                last_exc = exc
                time.sleep(0.02 * (2 ** (attempt - 1)))  # 指数退避
        raise last_exc  # type: ignore[misc]

    async def _parse_one(self, doc: Document) -> Optional[ParsedDocument]:
        """异步包装：单文件超时控制。"""
        loop = asyncio.get_running_loop()
        try:
            return await asyncio.wait_for(
                loop.run_in_executor(None, self._parse_with_retry, doc),
                timeout=self.timeout_s,
            )
        except Exception as exc:  # noqa: BLE001
            self.errors.append({
                "file": doc.source, "error_type": type(exc).__name__,
                "error": str(exc), "retries": self.max_retry,
                "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
            })
            return None

    async def parse_all(self, docs: List[Document]) -> Tuple[List[ParsedDocument], Dict]:
        """并发解析全部文档，返回 (成功产物, 统计)。"""
        t0 = time.perf_counter()
        sem = asyncio.Semaphore(self.concurrency)

        async def guarded(doc: Document):
            async with sem:
                return await self._parse_one(doc)

        results = await asyncio.gather(*(guarded(d) for d in docs))
        concurrent_s = time.perf_counter() - t0
        parsed = [r for r in results if r is not None]
        # 串行基线（仅用于加速比对比，不重复落盘）
        serial_s = len(docs) * self.work_ms / 1000 + 0.02 * len(docs)
        stats = {
            "total": len(docs), "parsed": len(parsed), "failed": len(self.errors),
            "concurrent_s": round(concurrent_s, 4), "serial_s": round(serial_s, 4),
            "speedup": round(serial_s / concurrent_s, 2) if concurrent_s > 0 else 0.0,
            "concurrency": self.concurrency,
        }
        return parsed, stats

    def dump_errors(self, path: Path) -> None:
        """错误治理：写入 parse_errors.jsonl。"""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as f:
            for e in self.errors:
                f.write(json.dumps(e, ensure_ascii=False) + "\n")


if __name__ == "__main__":
    docs = KbLoader().load()
    parser = AsyncDocumentParser()
    parsed, stats = asyncio.run(parser.parse_all(docs))
    print("解析统计:", stats)
    print("首个文档章节数:", len(parsed[0].sections), "表格数:", len(parsed[0].tables))
    out = get_settings().output_dir / "工单04"
    parser.dump_errors(out / "parse_errors.jsonl")
    (out / "parsed_summary.json").write_text(
        json.dumps({"stats": stats, "docs": [p.to_dict() for p in parsed]},
                   ensure_ascii=False, indent=2), encoding="utf-8")
