#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：任务1——工业维护文档智能解析与资产盘点。
职责：8大目录资产盘点、来源哈希与唯一资产ID、MinerU解析(MOCK适配器)、
      异步并发(asyncio+ThreadPoolExecutor)、超时120s+指数退避重试≤3、
      parse_errors.jsonl 异常落盘、MySQL/MongoDB/Redis 分层存储(MOCK适配器)。
数据来源声明：本演示无真实GitHub仓库，文档清单为 MOCK 样本；Commit SHA 为 UNKNOWN。
作者：工单03-1项目组
日期：2026-11-27
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

DATA_SOURCE = "MOCK"            # 无真实仓库，所有样本标注 MOCK，禁止冒充真实数据
COMMIT_SHA = "UNKNOWN"          # 生产环境替换为: git rev-parse HEAD
DEFAULT_TIMEOUT = 120.0         # 单文件解析超时(秒)
DEFAULT_MAX_RETRIES = 3         # 最大重试次数(不含首次)
DEFAULT_BACKOFF = 0.02          # 指数退避基数(秒)，演示用短时间，生产用1s

# 8大业务目录（对应工单"8大目录17+份文档"）
CATEGORIES = [
    "制度与安全规范", "故障案例库", "点检与保养", "台账与作业票",
    "备件与仓储", "应急与演练", "电气图纸", "培训与资料",
]

# 17+份 MOCK 文档：(仓库相对路径, 格式)
MOCK_DOCS: list[tuple[str, str]] = [
    ("01_制度与安全规范/电气安全红线十条.md", "Markdown"),
    ("01_制度与安全规范/高压设备检修作业制度.docx", "Word"),
    ("02_故障案例库/50个故障案例库.md", "Markdown"),
    ("02_故障案例库/汇川变频器ERR04案例.pdf", "PDF"),
    ("03_点检与保养/日点检表.md", "Markdown"),
    ("03_点检与保养/周点检表.xlsx", "Excel"),
    ("03_点检与保养/年度保养计划.xlsx", "Excel"),
    ("04_台账与作业票/设备台账示例.md", "Markdown"),
    ("04_台账与作业票/检修作业票模板.docx", "Word"),
    ("05_备件与仓储/备件安全库存表.md", "Markdown"),
    ("05_备件与仓储/仓储入库记录.xlsx", "Excel"),
    ("06_应急与演练/应急演练方案.docx", "Word"),
    ("06_应急与演练/事故复盘材料.pdf", "PDF"),
    ("07_电气图纸/电气原理图.pdf", "PDF"),
    ("07_电气图纸/控制回路接线图.dwg", "CAD"),
    ("08_培训与资料/维修培训资料.pdf", "PDF"),
    ("08_培训与资料/电机维护手册.pdf", "PDF"),
    ("08_培训与资料/corrupt_broken_file.pdf", "PDF"),  # 故意损坏，验证异常治理
]


@dataclass
class ParseResult:
    """单文档解析结果：元信息 + Markdown/JSON/图片切片 + 耗时。"""
    asset_id: str
    file_name: str
    category: str
    elapsed: float
    markdown: str = ""
    json_data: dict[str, Any] = field(default_factory=dict)
    image_slices: list[str] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)
    error: str = ""


class DocumentParser:
    """工业文档解析器：盘点→异步解析→异常治理→分层存储。

    外部依赖(MySQL/MongoDB/Redis/MinerU)均以 MOCK 适配器实现，
    生产环境只需替换 _mock_parse 与 store 中的写入调用。
    """

    def __init__(self, repo_root: str = "mock_repo", max_workers: int = 4,
                 timeout: float = DEFAULT_TIMEOUT, max_retries: int = DEFAULT_MAX_RETRIES,
                 backoff: float = DEFAULT_BACKOFF, error_log: str = "") -> None:
        """初始化解析器。

        :param repo_root: 仓库根目录(演示用相对路径)
        :param max_workers: 并发度上限
        :param timeout: 单文件超时秒数
        :param max_retries: 失败重试次数上限
        :param backoff: 指数退避基数
        :param error_log: parse_errors.jsonl 输出路径
        """
        self.repo_root = repo_root
        self.max_workers = max_workers
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff = backoff
        self.error_log = error_log or os.path.join(os.path.dirname(__file__), "parse_errors.jsonl")
        self.errors: list[dict[str, Any]] = []
        # 三层存储 MOCK：真实环境分别替换为 pymysql / pymongo / redis-py
        self.mysql_ledger: dict[str, Any] = {}
        self.mongo_products: dict[str, Any] = {}
        self.redis_snapshot: dict[str, Any] = {}

    @staticmethod
    def _sha256(text: str) -> str:
        """计算来源哈希，用于资产ID与溯源。"""
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def inventory(self) -> list[dict[str, Any]]:
        """盘点8大目录文档，生成资产ID/来源哈希/分类/页码等元信息。

        :return: 资产元数据列表
        """
        assets: list[dict[str, Any]] = []
        for rel_path, fmt in MOCK_DOCS:
            # 用相对路径+格式做哈希，保证同一来源得到稳定资产ID
            digest = self._sha256(f"{rel_path}|{fmt}")
            # 目录名带"01_"等编号前缀，归一化后才能归入8大业务目录
            raw_category = rel_path.split("/")[0]
            category = re.sub(r"^\d+_", "", raw_category)
            assets.append({
                "asset_id": f"ASSET-{digest[:12]}",
                "source_hash": digest,
                "file_name": os.path.basename(rel_path),
                "format": fmt,
                "category": category if category in CATEGORIES else "未分类",
                "source_path": f"{self.repo_root}/{rel_path}",
                "commit_sha": COMMIT_SHA,
                "page_count": 12 if fmt in ("PDF", "Word") else 1,
                "size_bytes": 256 * 1024,
                "data_source": DATA_SOURCE,
            })
        return assets

    def _mock_parse(self, doc: dict[str, Any]) -> dict[str, Any]:
        """模拟 MinerU 解析：保留结构/页码/章节/表格编号，不返回纯文本。"""
        # 模拟解析耗时，使异步加速比可被真实测量（而非编造）
        time.sleep(0.03)
        name = doc["file_name"]
        if "corrupt" in name:
            raise ValueError("MinerU 解析失败：文件头损坏(MOCK异常注入)")
        # 结构化产物：Markdown + JSON + 图片切片，均带页码/章节/表号元信息
        md = (f"# {name}\n\n## 章节1 概述\n保留表格与图片结构。\n"
              f"> 元信息: page=1, section=章节1, table=T1\n")
        return {
            "markdown": md,
            "json_data": {
                "asset_id": doc["asset_id"], "source_hash": doc["source_hash"],
                "pages": [{"page": 1, "sections": ["章节1"],
                           "tables": [{"table_no": "T1", "captured": True}]}],
                "data_source": DATA_SOURCE,
            },
            "image_slices": [f"{doc['asset_id']}_p1_img1.png"],
        }

    def parse_one(self, doc: dict[str, Any]) -> ParseResult:
        """带超时与指数退避重试的单文档解析。

        :param doc: inventory() 返回的资产元信息
        :return: ParseResult；连续失败则记录错误并返回 error
        """
        started = time.perf_counter()
        last_error = ""
        for attempt in range(self.max_retries + 1):
            # 单任务独立线程池，future.result(timeout) 实现真正超时检测
            pool = ThreadPoolExecutor(max_workers=1)
            try:
                future = pool.submit(self._mock_parse, doc)
                data = future.result(timeout=self.timeout)
                pool.shutdown(wait=False)
                return ParseResult(
                    asset_id=doc["asset_id"], file_name=doc["file_name"],
                    category=doc["category"], elapsed=time.perf_counter() - started,
                    markdown=data["markdown"], json_data=data["json_data"],
                    image_slices=data["image_slices"], meta=doc,
                )
            except Exception as exc:  # noqa: BLE001 FutureTimeout/解析异常统一兜底，禁止静默跳过
                last_error = f"{type(exc).__name__}: {exc}"
                pool.shutdown(wait=False)
                # 仍可重试：指数退避后再次尝试；不得静默跳过
                if attempt < self.max_retries:
                    time.sleep(self.backoff * (2 ** attempt))
        # 重试耗尽：写入错误清单（文件名/错误类型/重试次数/时间）
        record = {
            "file_name": doc["file_name"], "error_type": "ParseFailure",
            "error_message": last_error, "retries": self.max_retries,
            "timeout_seconds": self.timeout, "timestamp": datetime.now().isoformat(),
            "asset_id": doc["asset_id"], "data_source": DATA_SOURCE,
        }
        self.errors.append(record)
        self._flush_errors()
        return ParseResult(
            asset_id=doc["asset_id"], file_name=doc["file_name"],
            category=doc["category"], elapsed=time.perf_counter() - started,
            meta=doc, error=last_error,
        )

    def _flush_errors(self) -> None:
        """将异常记录以 JSONL 追加落盘，保证失败可追溯。"""
        os.makedirs(os.path.dirname(self.error_log) or ".", exist_ok=True)
        with open(self.error_log, "w", encoding="utf-8") as fh:
            for item in self.errors:
                fh.write(json.dumps(item, ensure_ascii=False) + "\n")

    def store(self, result: ParseResult) -> None:
        """分层存储：MySQL台账 / MongoDB中间产物 / Redis热快照(MOCK)。"""
        if result.error:
            return
        self.mysql_ledger[result.asset_id] = result.meta
        self.mongo_products[result.asset_id] = {
            "json": result.json_data, "images": result.image_slices,
            "markdown": result.markdown,
        }
        self.redis_snapshot[result.asset_id] = {
            "category": result.category, "file_name": result.file_name,
        }

    async def parse_batch(self, docs: list[dict[str, Any]]) -> dict[str, Any]:
        """异步并发解析，并真实测量串行/并发耗时与加速比。

        :param docs: 资产元信息列表
        :return: 含结果、耗时、加速比的统计字典
        """
        loop = asyncio.get_running_loop()
        sem = asyncio.Semaphore(self.max_workers)

        async def one(doc: dict[str, Any]) -> ParseResult:
            async with sem:  # 控制并发度，防止打满CPU/IO
                res = await loop.run_in_executor(None, self.parse_one, doc)
                self.store(res)
                return res

        t0 = time.perf_counter()
        results = await asyncio.gather(*(one(d) for d in docs))
        concurrent_elapsed = time.perf_counter() - t0

        # 串行基准：同样调用真实解析逻辑，耗时为实测值
        error_marker = len(self.errors)  # 串行基准不重复写入错误日志
        t1 = time.perf_counter()
        for d in docs:
            self.parse_one(d)
        serial_elapsed = time.perf_counter() - t1
        self.errors = self.errors[:error_marker]
        self._flush_errors()

        return {
            "results": results,
            "concurrent_elapsed": round(concurrent_elapsed, 4),
            "serial_elapsed": round(serial_elapsed, 4),
            "speedup": round(serial_elapsed / concurrent_elapsed, 2) if concurrent_elapsed else 0.0,
            "success": sum(1 for r in results if not r.error),
            "failed": sum(1 for r in results if r.error),
        }

    def run(self) -> dict[str, Any]:
        """端到端执行入口：盘点→异步解析→分层存储。"""
        return asyncio.run(self.parse_batch(self.inventory()))


if __name__ == "__main__":
    parser = DocumentParser(max_workers=6, timeout=120, max_retries=3)
    summary = parser.run()
    print(json.dumps({
        "data_source": DATA_SOURCE, "documents": len(summary["results"]),
        "success": summary["success"], "failed": summary["failed"],
        "serial_seconds": summary["serial_elapsed"],
        "concurrent_seconds": summary["concurrent_elapsed"],
        "speedup": summary["speedup"],
        "mysql_ledger": len(parser.mysql_ledger),
        "mongo_products": len(parser.mongo_products),
        "redis_snapshot": len(parser.redis_snapshot),
        "error_log": parser.error_log,
    }, ensure_ascii=False, indent=2))
