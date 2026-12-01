# -*- coding: utf-8 -*-
"""任务1：异步并发解析编排（asyncio + 线程池）与异常治理。

工程要求
--------
1. 多文档批量解析控制并发度（默认 4），记录总耗时与单文件耗时；
2. 与串行方案对比，输出加速比；
3. 单文件超时（默认 120s）与失败自动重试（最多 3 次，指数退避）；
4. 重试仍失败写入 ``parse_errors.jsonl``（文件名/错误类型/重试次数/时间），
   严禁静默跳过；
5. 解析结果落 ``data/parsed``、MongoDB 文档库，并回写 MySQL 台账状态。
"""
from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List

from ..common.config import CONFIG
from ..common.document_store import DocStore
from ..common.storage import SqlLedger
from ..common.utils import append_jsonl, now_iso, json_write, read_jsonl

from .parser import DocumentParser


@dataclass
class ParseTask:
    """一个待解析资产。"""

    doc_id: str
    path: str
    category: str
    fmt: str


class AsyncParseRunner:
    """并发解析执行器。"""

    def __init__(
        self,
        parser: DocumentParser | None = None,
        ledger: SqlLedger | None = None,
        doc_store: DocStore | None = None,
        concurrency: int = CONFIG.PARSE_CONCURRENCY,
        timeout_s: float = CONFIG.PARSE_TIMEOUT_S,
        retries: int = CONFIG.PARSE_RETRY,
        backoff_s: float = CONFIG.PARSE_BACKOFF_S,
        mineru_rtt_s: float = CONFIG.MINERU_RTT_S,
    ) -> None:
        self.parser = parser or DocumentParser()
        self.ledger = ledger or SqlLedger()
        self.doc_store = doc_store or DocStore()
        self.concurrency = max(1, concurrency)
        self.timeout_s = timeout_s
        self.retries = max(0, retries)
        self.backoff_s = backoff_s
        self.mineru_rtt_s = mineru_rtt_s
        self.errors: List[Dict] = []

    # ---------------- 单文件 ----------------
    def _parse_once(self, task: ParseTask) -> Dict:
        """一次同步解析：模拟 MinerU 服务往返后执行结构化解析并落库。"""
        start = time.perf_counter()
        if self.mineru_rtt_s:
            time.sleep(self.mineru_rtt_s)  # 离线环境模拟 MinerU 版面解析往返时延
        result = self.parser.parse(CONFIG.KNOWLEDGE_DIR / task.path, task.doc_id, task.path)
        meta_path = self.parser.save(result)
        self.doc_store.put("parsed_docs", task.doc_id, {
            "doc_id": task.doc_id, "path": task.path, "category": task.category,
            "fmt": task.fmt, "page_count": result["page_count"],
            "section_count": len(result["sections"]), "table_count": len(result["tables"]),
            "image_count": len(result["images"]), "parsed_at": now_iso(),
            "artifact": str(meta_path.relative_to(CONFIG.BASE_DIR)),
        })
        return {"doc_id": task.doc_id, "path": task.path,
                "elapsed_ms": round((time.perf_counter() - start) * 1000, 2)}

    def _mark(self, doc_id: str, status: str, note: str = "") -> None:
        self.ledger.execute(
            "UPDATE documents SET parse_status=?, note=? WHERE doc_id=?",
            (status, note, doc_id),
        )

    def _record_error(self, task: ParseTask, error_type: str, retries: int, detail: str) -> None:
        row = {"file": task.path, "doc_id": task.doc_id, "error_type": error_type,
               "retries": retries, "ts": now_iso(), "detail": detail}
        self.errors.append(row)
        append_jsonl(CONFIG.STORE_DIR / "parse_errors.jsonl", [row])
        self._mark(task.doc_id, "FAILED", f"{error_type}: {detail}")

    # ---------------- 串行 ----------------
    def run_serial(self, tasks: List[ParseTask]) -> Dict:
        start = time.perf_counter()
        rows = []
        for task in tasks:
            try:
                rows.append(self._parse_once(task))
                self._mark(task.doc_id, "PARSED")
            except Exception as exc:  # 串行阶段不重试，仅记录
                self._record_error(task, type(exc).__name__, 0, str(exc))
        return {"total_s": round(time.perf_counter() - start, 3), "files": rows}

    # ---------------- 并发 ----------------
    async def _run_task(self, task: ParseTask, semaphore: asyncio.Semaphore) -> Dict:
        async with semaphore:
            attempt = 0
            last_error = ""
            error_type = "UNKNOWN"
            for attempt in range(self.retries + 1):
                try:
                    result = await asyncio.wait_for(
                        asyncio.to_thread(self._parse_once, task), timeout=self.timeout_s,
                    )
                    result["retries"] = attempt
                    self._mark(task.doc_id, "PARSED")
                    return result
                except asyncio.TimeoutError:
                    error_type = "TIMEOUT"
                    last_error = f"TIMEOUT>{self.timeout_s}s"
                except Exception as exc:
                    error_type = type(exc).__name__
                    last_error = f"{type(exc).__name__}: {exc}"
                if attempt < self.retries:
                    await asyncio.sleep(self.backoff_s * (2 ** attempt))  # 指数退避
            self._record_error(task, error_type, attempt, last_error)
            return {"doc_id": task.doc_id, "path": task.path, "status": "FAILED",
                    "retries": attempt, "error": last_error}

    async def _run_all(self, tasks: List[ParseTask]) -> List[Dict]:
        semaphore = asyncio.Semaphore(self.concurrency)
        return await asyncio.gather(*[self._run_task(t, semaphore) for t in tasks])

    def run_concurrent(self, tasks: List[ParseTask]) -> Dict:
        start = time.perf_counter()
        rows = asyncio.run(self._run_all(tasks))
        total = round(time.perf_counter() - start, 3)
        return {"total_s": total, "concurrency": self.concurrency,
                "files": rows, "failed": sum(1 for r in rows if r.get("status") == "FAILED")}

    # ---------------- 对比 ----------------
    def run(self, manifest: Dict) -> Dict:
        tasks = [
            ParseTask(doc_id=a["doc_id"], path=a["path"], category=a["category"], fmt=a["fmt"])
            for a in manifest["assets"]
            if a["fmt"] in CONFIG.SUPPORTED_SUFFIX and a["parse_status"] != "UNSUPPORTED"
        ]
        serial = self.run_serial(tasks)
        concurrent = self.run_concurrent(tasks)
        speedup = round(serial["total_s"] / concurrent["total_s"], 2) if concurrent["total_s"] else 0.0
        per_file = {r["doc_id"]: r.get("elapsed_ms") for r in concurrent["files"]}
        summary = {
            "generated_at": now_iso(),
            "task_count": len(tasks),
            "serial_total_s": serial["total_s"],
            "concurrent_total_s": concurrent["total_s"],
            "speedup": speedup,
            "concurrency": self.concurrency,
            "timeout_s": self.timeout_s,
            "retries": self.retries,
            "mineru_rtt_s": self.mineru_rtt_s,
            "failed": concurrent["failed"],
            "per_file_ms": per_file,
            "errors": self.errors,
            "parse_error_records": len(read_jsonl(CONFIG.STORE_DIR / "parse_errors.jsonl")),
        }
        json_write(CONFIG.STORE_DIR / "parse_perf.json", summary)
        json_write(CONFIG.PARSED_DIR / "parse_log.json", {
            "serial": serial["files"], "concurrent": concurrent["files"],
        })
        return summary
