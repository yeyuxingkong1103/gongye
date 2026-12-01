# -*- coding: utf-8 -*-
"""工业维护文档解析器（工单 03-1 任务 1）。

职责：
1. 盘点知识库目录（8 大业务分类），生成资产台账；
2. 把 Markdown 解析为**结构化块**，显式保留标题、表格、图片、章节与页码；
3. 抽取工业元数据（故障码 / 元器件编号 / 设备 / 备件编码）；
4. 异步并发解析，带超时、指数退避重试与 parse_errors.jsonl 异常治理；
5. 记录总耗时、单文件耗时，并输出相对串行方案的加速比。

说明：PDF/CAD 的真实解析在部署环境由 MinerU + Qwen-VL 完成（见 deploy/docker-compose），
本模块对 Markdown 采用等价的结构化解析，接口保持 ``parse_asset`` 不变，便于替换。
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from src.core.models import Block, DocAsset
from src.core.storage import SQLiteStore


# 工业实体正则：故障码、元器件编号、备件编码、设备关键词
FAULT_CODE_RE = re.compile(r"\b(ERR\d{2,3}|E\d{3}|F\d{3})\b")
COMPONENT_RE = re.compile(r"\b(QF\d+|KM\d+|FR\d+|FU\d+|U\d+|V\d+|W\d+|PLC\d*|KA\d+)\b")
SPARE_RE = re.compile(r"\b(SP-[A-Z0-9]+(?:-[A-Z0-9]+)*)\b")
DEVICE_KEYWORDS = ["变频器", "三相异步电机", "电机", "PLC", "伺服", "编码器", "接触器", "断路器", "传感器"]


@dataclass
class ParseResult:
    """单个文档的解析结果。"""

    asset: DocAsset
    blocks: List[Block]
    elapsed_ms: float
    success: bool
    error: Optional[str] = None
    retries: int = 0


class IndustrialDocParser:
    """面向工业维护文档的结构化解析器（面向对象封装，按功能拆分方法）。"""

    def __init__(self, knowledge_dir: str | Path, asset_store: SQLiteStore,
                 log_dir: str | Path, max_concurrency: int = 8,
                 timeout_seconds: int = 120, max_retries: int = 3,
                 commit_sha: str = "local-snapshot") -> None:
        self.knowledge_dir = Path(knowledge_dir)
        self.asset_store = asset_store
        self.log_dir = Path(log_dir)
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self.max_concurrency = max_concurrency
        self.timeout_seconds = timeout_seconds
        self.max_retries = max_retries
        self.commit_sha = commit_sha
        self.error_file = self.log_dir / "parse_errors.jsonl"

    # ------------------------------------------------------------------
    # 资产盘点
    # ------------------------------------------------------------------
    def scan(self) -> List[DocAsset]:
        """扫描知识库，统计文件数量/格式/大小/分类，并计算来源哈希。"""
        assets: List[DocAsset] = []
        counter = 1
        for path in sorted(self.knowledge_dir.rglob("*")):
            if not path.is_file() or path.name.startswith("."):
                continue
            raw = path.read_bytes()
            rel = path.relative_to(self.knowledge_dir)
            assets.append(DocAsset(
                asset_id=f"AST-{counter:04d}",
                file_name=path.name,
                rel_path=str(rel).replace("\\", "/"),
                category=rel.parts[0] if len(rel.parts) > 1 else "根目录",
                file_type=path.suffix.lower().lstrip("."),
                size_bytes=len(raw),
                sha256=hashlib.sha256(raw).hexdigest(),
                commit_sha=self.commit_sha,
                page_count=1,
                parse_status="pending",
                parser="IndustrialDocParser-v1",
                created_at=datetime.now().isoformat(timespec="seconds"),
            ))
            counter += 1
        return assets

    # ------------------------------------------------------------------
    # 结构化解析
    # ------------------------------------------------------------------
    def parse_markdown(self, text: str, asset: DocAsset) -> List[Block]:
        """把 Markdown 拆成结构化块：标题 / 段落 / 表格 / 图片 / 代码。

        关键点：表格按行聚合为**单个块**，避免固定切块把表头与数据切散。
        """
        blocks: List[Block] = []
        lines = text.splitlines()
        section = ""
        level = 0
        order = 0
        i = 0
        while i < len(lines):
            line = lines[i]
            stripped = line.strip()
            # 1) 标题
            heading = re.match(r"^(#{1,6})\s+(.*)$", stripped)
            if heading:
                level = len(heading.group(1))
                section = heading.group(2).strip()
                blocks.append(Block(
                    block_id=f"{asset.asset_id}-B{order:04d}", doc_id=asset.asset_id,
                    block_type="heading", text=section, section=section,
                    level=level, page=1, order=order,
                ))
                order += 1
                i += 1
                continue
            # 2) 表格（连续以 | 开头的行视为一张表）
            if stripped.startswith("|"):
                table_lines = []
                while i < len(lines) and lines[i].strip().startswith("|"):
                    table_lines.append(lines[i].strip())
                    i += 1
                table_text = "\n".join(table_lines)
                blocks.append(Block(
                    block_id=f"{asset.asset_id}-B{order:04d}", doc_id=asset.asset_id,
                    block_type="table", text=table_text, section=section,
                    page=1, order=order,
                    meta={"rows": len(table_lines), "is_cross_page": len(table_lines) > 30},
                ))
                order += 1
                continue
            # 3) 图片
            image = re.match(r"!\[(.*?)\]\((.*?)\)", stripped)
            if image:
                blocks.append(Block(
                    block_id=f"{asset.asset_id}-B{order:04d}", doc_id=asset.asset_id,
                    block_type="image", text=image.group(1) or "image", section=section,
                    page=1, order=order, meta={"src": image.group(2)},
                ))
                order += 1
                i += 1
                continue
            # 4) 普通段落（合并连续非空行，保持一句/一步为最小单元）
            if stripped and not stripped.startswith(">"):
                para = [stripped]
                i += 1
                while i < len(lines) and lines[i].strip() and not lines[i].strip().startswith(("|", "#")):
                    if re.match(r"^(#{1,6})\s", lines[i].strip()):
                        break
                    para.append(lines[i].strip())
                    i += 1
                text_block = "\n".join(para)
                blocks.append(Block(
                    block_id=f"{asset.asset_id}-B{order:04d}", doc_id=asset.asset_id,
                    block_type="paragraph", text=text_block, section=section,
                    page=1, order=order,
                    meta=self.extract_metadata(text_block),
                ))
                order += 1
                continue
            i += 1
        return blocks

    def extract_metadata(self, text: str) -> Dict[str, Any]:
        """抽取工业元数据；缺失字段返回 None（禁止编造）。"""
        fault_codes = sorted(set(FAULT_CODE_RE.findall(text)))
        components = sorted(set(COMPONENT_RE.findall(text)))
        spares = sorted(set(SPARE_RE.findall(text)))
        devices = [d for d in DEVICE_KEYWORDS if d in text]
        return {
            "fault_code": fault_codes[0] if fault_codes else None,
            "fault_codes": fault_codes,
            "component_id": components[0] if components else None,
            "components": components,
            "part_no": spares[0] if spares else None,
            "part_nos": spares,
            "device": devices[0] if devices else None,
            "is_synthetic": "教学合成" in text or "合成样例" in text,
        }

    # ------------------------------------------------------------------
    # 异步执行 + 异常治理
    # ------------------------------------------------------------------
    def _parse_one(self, asset: DocAsset) -> Tuple[DocAsset, List[Block]]:
        """同步解析单个文件（在线程池中执行）。"""
        path = self.knowledge_dir / asset.rel_path
        text = path.read_text(encoding="utf-8", errors="ignore")
        blocks = self.parse_markdown(text, asset)
        asset.page_count = max(1, sum(1 for b in blocks if b.block_type == "heading") // 8 + 1)
        asset.parse_status = "success"
        return asset, blocks

    async def _parse_with_guard(self, asset: DocAsset, semaphore: asyncio.Semaphore) -> ParseResult:
        """带并发度、超时与重试的解析协程。"""
        retries = 0
        async with semaphore:
            for attempt in range(self.max_retries + 1):
                start = time.perf_counter()
                try:
                    loop = asyncio.get_running_loop()
                    asset, blocks = await asyncio.wait_for(
                        loop.run_in_executor(None, self._parse_one, asset),
                        timeout=self.timeout_seconds,
                    )
                    elapsed = (time.perf_counter() - start) * 1000
                    return ParseResult(asset, blocks, round(elapsed, 2), True, retries=retries)
                except Exception as exc:                       # noqa: BLE001
                    retries = attempt + 1
                    if attempt < self.max_retries:
                        await asyncio.sleep(min(2 ** attempt, 8))   # 指数退避
                        continue
                    elapsed = (time.perf_counter() - start) * 1000
                    self._log_error(asset, exc, retries)
                    asset.parse_status = "failed"
                    return ParseResult(asset, [], round(elapsed, 2), False,
                                       error=f"{type(exc).__name__}: {exc}", retries=retries)
        return ParseResult(asset, [], 0.0, False, error="concurrency-error")

    def _log_error(self, asset: DocAsset, exc: Exception, retries: int) -> None:
        """异常写入 parse_errors.jsonl，禁止静默跳过。"""
        row = {
            "file": asset.file_name,
            "rel_path": asset.rel_path,
            "error_type": type(exc).__name__,
            "error": str(exc),
            "retries": retries,
            "time": datetime.now().isoformat(timespec="seconds"),
        }
        with self.error_file.open("a", encoding="utf-8") as fp:
            fp.write(json.dumps(row, ensure_ascii=False) + "\n")

    async def parse_all_async(self, assets: List[DocAsset]) -> Dict[str, Any]:
        """并发解析全部资产，返回统计信息与解析结果。"""
        semaphore = asyncio.Semaphore(self.max_concurrency)
        t0 = time.perf_counter()
        results = await asyncio.gather(*(self._parse_with_guard(a, semaphore) for a in assets))
        total_ms = (time.perf_counter() - t0) * 1000
        serial_ms = sum(r.elapsed_ms for r in results)
        for r in results:
            self.asset_store.upsert_asset(r.asset.to_dict())
        return {
            "assets": [r.asset for r in results],
            "blocks": {r.asset.asset_id: r.blocks for r in results},
            "stats": {
                "files": len(results),
                "success": sum(1 for r in results if r.success),
                "failed": sum(1 for r in results if not r.success),
                "concurrency": self.max_concurrency,
                "total_ms": round(total_ms, 2),
                "serial_ms": round(serial_ms, 2),
                "speedup": round(serial_ms / total_ms, 2) if total_ms else 0.0,
                "avg_file_ms": round(serial_ms / max(1, len(results)), 2),
            },
        }

    def parse_all(self, assets: List[DocAsset] | None = None) -> Dict[str, Any]:
        """同步入口：内部运行事件循环。"""
        assets = assets or self.scan()
        return asyncio.run(self.parse_all_async(assets))
