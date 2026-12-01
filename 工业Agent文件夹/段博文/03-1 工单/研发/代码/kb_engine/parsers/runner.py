# -*- coding: utf-8 -*-
"""异步并发解析执行器：超时、重试、指数退避、错误落盘与耗时统计。"""
import asyncio
import shutil
import time
from pathlib import Path
from typing import Dict, List, Tuple

from .. import config
from ..models import AssetRecord
from ..utils import append_jsonl, now_ms
from .factory import ParserFactory


class ParseRunner:
    """批量解析调度器。

    - 异步并发：asyncio.Semaphore 控制并发度；
    - 超时：单文件 `PARSE_TIMEOUT` 秒，超时取消任务；
    - 重试：最多 `PARSE_RETRY` 次，指数退避；
    - 失败：写 `parse_errors.jsonl`（含文件名、错误类型、重试次数、时间），不静默跳过。
    """

    def __init__(self, source_dir: Path = config.SOURCE_DIR) -> None:
        self.source_dir = Path(source_dir)
        self.factory = ParserFactory()
        self.errors_path = config.QUALITY_DIR / "parse_errors.jsonl"
        self.records: List[Dict] = []

    async def _parse_one(self, asset: AssetRecord) -> Tuple[AssetRecord, object]:
        """解析单个文件，内部完成重试与超时控制。"""
        path = self.source_dir / asset.rel_path
        parser = self.factory.get(path)
        asset.parser = parser.name
        start = time.perf_counter()
        last_error = None
        for attempt in range(config.PARSE_RETRY + 1):
            try:
                doc = await asyncio.wait_for(
                    asyncio.to_thread(parser.parse, path, asset),
                    timeout=config.PARSE_TIMEOUT,
                )
                asset.status = "parsed"
                asset.elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
                self._record(asset, attempt)
                return asset, doc
            except asyncio.TimeoutError:
                last_error = "TimeoutError"
            except Exception as exc:  # noqa: BLE001 - 解析异常需要统一记录
                last_error = type(exc).__name__
            if attempt < config.PARSE_RETRY:
                await asyncio.sleep(config.RETRY_BACKOFF * (2 ** attempt))
        asset.status = "failed"
        asset.error_type = last_error or "UnknownError"
        asset.elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        append_jsonl(self.errors_path, {
            "asset_id": asset.asset_id, "file_name": asset.file_name,
            "rel_path": asset.rel_path, "error_type": asset.error_type,
            "retries": config.PARSE_RETRY, "time_ms": now_ms(),
        })
        self._record(asset, config.PARSE_RETRY)
        return asset, None

    def _record(self, asset: AssetRecord, attempt: int) -> None:
        """记录单文件耗时与重试次数，供加速比统计。"""
        self.records.append({"asset_id": asset.asset_id, "rel_path": asset.rel_path,
                             "ext": asset.file_ext, "elapsed_ms": asset.elapsed_ms,
                             "attempt": attempt, "status": asset.status})

    async def run(self, assets: List[AssetRecord], concurrency: int = config.PARSE_CONCURRENCY
                  ) -> Tuple[List[AssetRecord], List, float]:
        """并发解析全部资产，返回（资产, 文档, 总耗时秒）。"""
        if self.errors_path.exists():
            self.errors_path.unlink()               # 每次全量运行重置错误日志
        self.records.clear()
        sem = asyncio.Semaphore(concurrency)

        async def guarded(asset: AssetRecord):
            async with sem:
                return await self._parse_one(asset)

        start = time.perf_counter()
        results = await asyncio.gather(*(guarded(a) for a in assets))
        total = time.perf_counter() - start
        parsed_assets = [a for a, _ in results]
        docs = [d for _, d in results if d is not None]
        return parsed_assets, docs, round(total, 3)

    def run_serial(self, assets: List[AssetRecord]) -> Tuple[List[AssetRecord], List, float]:
        """串行解析（对照组），用于计算异步并发加速比。"""
        start = time.perf_counter()
        parsed, docs = [], []
        self.records.clear()
        for asset in assets:
            path = self.source_dir / asset.rel_path
            parser = self.factory.get(path)
            asset.parser = parser.name
            t0 = time.perf_counter()
            try:
                doc = parser.parse(path, asset)
                asset.status = "parsed"
                docs.append(doc)
            except Exception as exc:  # noqa: BLE001
                asset.status = "failed"
                asset.error_type = type(exc).__name__
            asset.elapsed_ms = round((time.perf_counter() - t0) * 1000, 2)
            self._record(asset, 0)
            parsed.append(asset)
        return parsed, docs, round(time.perf_counter() - start, 3)

    def timing_report(self, total_sec: float) -> Dict:
        """输出单文件耗时明细与统计。"""
        ok = [r for r in self.records if r["status"] == "parsed"]
        slowest = sorted(ok, key=lambda r: r["elapsed_ms"], reverse=True)[:5]
        return {
            "file_count": len(self.records),
            "parsed_count": len(ok),
            "failed_count": len(self.records) - len(ok),
            "total_sec": total_sec,
            "avg_ms": round(sum(r["elapsed_ms"] for r in ok) / max(len(ok), 1), 2),
            "slowest": slowest,
            "files": self.records,
        }

    def copy_error_log(self, target_dir: Path) -> None:
        """把错误日志复制到交付目录。"""
        if self.errors_path.exists():
            target_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(self.errors_path, target_dir / "parse_errors.jsonl")

    def benchmark(self, assets: List[AssetRecord], rounds: int = 3, concurrency: int = 4) -> Dict:
        """串行 vs 并发基准：多轮取中位数，避免单次系统抖动影响结论。"""
        serial_times, parallel_times = [], []
        for _ in range(rounds):
            _, _, serial_sec = self.run_serial(assets)
            _, _, parallel_sec = asyncio.run(self.run(assets, concurrency))
            serial_times.append(serial_sec)
            parallel_times.append(parallel_sec)
        serial_times.sort()
        parallel_times.sort()
        mid = rounds // 2
        serial_med, parallel_med = serial_times[mid], parallel_times[mid]
        return {
            "rounds": rounds, "concurrency": concurrency,
            "serial_sec": round(serial_med, 3), "parallel_sec": round(parallel_med, 3),
            "speedup": round(serial_med / max(parallel_med, 0.001), 2),
            "serial_samples": [round(t, 3) for t in serial_times],
            "parallel_samples": [round(t, 3) for t in parallel_times],
        }
