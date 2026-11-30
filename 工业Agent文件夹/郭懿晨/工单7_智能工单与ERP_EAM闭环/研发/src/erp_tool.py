"""工单7（03-4）—— ERP 备件库存查询与跨仓调拨工具。

按备件编码 + 基地查询本地库存/安全库存/库位/跨仓库存；本地缺件生成
调拨草稿；ERP 异常时返回「库存未知」并阻断自动派工（绝不假定库存充足）。
支持 async/await 并发查询多个备件。
"""

from __future__ import annotations

import asyncio
import re
import sys
import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from farmind.config import get_settings   # noqa: E402

SITES = ["East_China", "South_China", "Southwest"]


@dataclass
class ERPResult:
    """ERP 库存查询结果（含数据状态）。"""
    part_no: str
    name: str = ""
    local_stock: Optional[int] = None
    safety_stock: Optional[int] = None
    is_shortage: Optional[bool] = None
    bin_location: Optional[str] = None
    cross_warehouse: List[dict] = field(default_factory=list)
    stock_data_status: str = "MOCK"
    timestamp: str = field(default_factory=lambda: time.strftime("%Y-%m-%dT%H:%M:%S"))

    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def unknown(cls, part_no: str) -> "ERPResult":
        """ERP 不可用/未知：阻断自动派工。"""
        return cls(part_no=part_no, stock_data_status="UNKNOWN", local_stock=None)


class ERPClient:
    """ERP 客户端（含 Mock 备件库）。"""

    def __init__(self, fail_mode: bool = False) -> None:
        self.fail_mode = fail_mode
        self.timeout_s = 3.0
        self.max_retry = 2
        self.db = self._load_parts()

    def _load_parts(self) -> Dict[str, dict]:
        """从《备件安全库存表》加载备件，并补充 IGBT 教学备件。"""
        db: Dict[str, dict] = {}
        path = get_settings().kb_dir / "备件管理" / "备件安全库存表.md"
        if path.exists():
            for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
                line = line.strip()
                if not (line.startswith("|") and line.endswith("|")) or "---" in line:
                    continue
                cells = [c.strip() for c in line.strip("|").split("|")]
                if len(cells) >= 7 and cells[0].isdigit():
                    part_no = re.split(r"[（(]", cells[2])[0].strip()
                    db[part_no] = {"name": cells[1], "stock": int(cells[5]) or 0,
                                   "safety": int(cells[6]) or 0, "bin": None,
                                   "cross": []}
        # 补充 ERR04 备件
        db["SP-INV-IGBT-03"] = {"name": "IGBT模块 FF450R12KE4", "stock": 0, "safety": 2,
                                "bin": None, "cross": [{"site": "South_China", "stock": 12, "eta_days": 1.5}]}
        db["SP-INV-FUSE-01"] = {"name": "快速熔断器 690V 500A", "stock": 4, "safety": 2,
                                "bin": "A-04-12", "cross": []}
        return db

    def _query_sync(self, part_no: str, site_id: str) -> ERPResult:
        """同步查询（模拟 HTTP）。"""
        if self.fail_mode:
            raise TimeoutError("ERP 服务不可用")
        if part_no not in self.db:
            return ERPResult.unknown(part_no)
        item = self.db[part_no]
        # 华东为本地主仓；其它基地按跨仓处理
        local = item["stock"] if site_id == "East_China" else 0
        cross = item["cross"] if site_id == "East_China" else [
            {"site": "East_China", "stock": item["stock"], "eta_days": 1.0}]
        return ERPResult(
            part_no=part_no, name=item["name"], local_stock=local,
            safety_stock=item["safety"], is_shortage=local <= 0,
            bin_location=item["bin"] if local > 0 else None,
            cross_warehouse=cross, stock_data_status="MOCK",
        )

    async def query(self, part_no: str, site_id: str = "East_China") -> ERPResult:
        """异步查询：超时/重试/降级为「库存未知」。"""
        loop = asyncio.get_running_loop()
        for attempt in range(self.max_retry + 1):
            try:
                return await asyncio.wait_for(
                    loop.run_in_executor(None, self._query_sync, part_no, site_id),
                    timeout=self.timeout_s)
            except Exception:  # noqa: BLE001
                await asyncio.sleep(0.01 * (2 ** attempt))
        return ERPResult.unknown(part_no)

    async def query_many(self, part_nos: List[str], site_id: str = "East_China") -> List[ERPResult]:
        """并发查询多个备件。"""
        return list(await asyncio.gather(*(self.query(p, site_id) for p in part_nos)))

    @staticmethod
    def transfer_draft(results: List[ERPResult]) -> List[dict]:
        """本地缺件时生成跨仓调拨申请草稿（不自动提交）。"""
        drafts = []
        for r in results:
            if r.is_shortage and r.cross_warehouse:
                best = max(r.cross_warehouse, key=lambda x: x["stock"])
                drafts.append({"part_no": r.part_no, "from_site": best["site"],
                               "to_site": "East_China", "qty": 1,
                               "eta_days": best["eta_days"], "status": "DRAFT",
                               "requires_approval": True})
        return drafts


if __name__ == "__main__":
    async def _demo():
        c = ERPClient()
        rs = await c.query_many(["SP-INV-IGBT-03", "LC1D18M7"], "East_China")
        for r in rs:
            print(r.to_dict())
        print("调拨草稿:", ERPClient.transfer_draft(rs))
        print("异常降级:", (await ERPClient(fail_mode=True).query("SP-INV-IGBT-03")).to_dict())
    asyncio.run(_demo())
