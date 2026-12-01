"""工单03-4 任务2/3/5：ERP备件查询、跨仓调拨、EAM派工与状态流转。

职责：异步并发查询本地/安全库存/跨仓/ETA，异常时 Fallback「库存未知」
      并阻断自动派工（不假定库存充足）；智能派工先做资质硬过滤再按
      Score=0.35S+0.25E+0.20W+0.20L 评分；写操作须主管审批（幂等）。
说明：ERP/EAM 全部为 MOCK 数据代理；知识飞轮实现快照→增量→回归→回滚。
"""
import asyncio
import copy
import json
import time
from typing import Dict, List

from wo3_config import Wo3Config
from wo3_wo_schema import WorkOrderStore


class MockERPClient:
    """ERP 备件库存查询（MOCK，含异常 Fallback 链）。"""

    INVENTORY = {
        ("SP-INV-IGBT-03", "East_China"): {"stock": 0, "safety": 2, "bin": None},
        ("SP-INV-IGBT-03", "South_China"): {"stock": 12, "safety": 2, "bin": "B-03"},
        ("SP-INV-IGBT-03", "West_China"): {"stock": 4, "safety": 2, "bin": "A-11"},
    }

    def __init__(self, fail: bool = False) -> None:
        """初始化 ERP 客户端（fail=True 演示异常阻断）。"""
        self.fail = fail
        self.call_log: List[Dict] = []

    async def query_one(self, part_no: str, site: str) -> Dict:
        """单基地库存查询（timeout→retry→fallback）。"""
        for attempt in range(1, Wo3Config.RERANK_MAX_RETRY + 1):
            try:
                await asyncio.sleep(0.01)
                if self.fail:
                    raise TimeoutError("ERP timeout")
                data = self.INVENTORY.get(
                    (part_no, site), {"stock": 0, "safety": 0, "bin": None})
                result = {"part_no": part_no, "site": site, **data,
                          "stock_data_status": "MOCK",
                          "source": "MOCK_ERP", "ts": int(time.time())}
                self.call_log.append({"api": "ERP.queryInventory", **result})
                return result
            except TimeoutError:
                if attempt == Wo3Config.RERANK_MAX_RETRY:
                    fb = {"part_no": part_no, "site": site,
                          "stock": None, "safety": None, "bin": None,
                          "stock_data_status": "UNKNOWN",
                          "fallback": "ERP_TIMEOUT_FALLBACK"}
                    self.call_log.append({"api": "ERP.queryInventory", **fb})
                    return fb
                await asyncio.sleep(0.01 * (2 ** attempt))

    async def query_all(self, part_no: str, sites: List[str]) -> List[Dict]:
        """并发查询多基地库存。"""
        return await asyncio.gather(
            *(self.query_one(part_no, s) for s in sites))


class SpareAgent:
    """备件 Agent：缺件预警 + 跨仓调拨草稿 + ERP异常阻断。"""

    def __init__(self, erp: MockERPClient) -> None:
        """初始化备件 Agent。"""
        self.erp = erp

    def check_and_transfer(self, part_no: str, local_site: str,
                           sites: List[str]) -> Dict:
        """库存检查 → 缺件预警 → 调拨草稿（不执行正式调拨）。"""
        rows = asyncio.run(self.erp.query_all(part_no, sites))
        local = next((r for r in rows if r["site"] == local_site), rows[0])
        status = local["stock_data_status"]
        if status == "UNKNOWN":
            return {"block_dispatch": True, "reason": "ERP_STOCK_UNKNOWN",
                    "rows": rows, "transfer_draft": None}
        shortage = (local["stock"] is not None and local["stock"] <= 0)
        draft = None
        if shortage:
            alternatives = [r for r in rows
                            if r["site"] != local_site
                            and (r["stock"] or 0) > 0]
            draft = {"from": alternatives[0]["site"] if alternatives else None,
                     "to": local_site, "part_no": part_no,
                     "quantity": local.get("safety", 1),
                     "eta_days": 1.5 if alternatives else None,
                     "status": "DRAFT", "requires_approval": True}
        return {"block_dispatch": False, "is_shortage": shortage,
                "rows": rows, "transfer_draft": draft}


class Technician:
    """维修人员资质与负荷模型。"""

    def __init__(self, name: str, skill: float, exp: float,
                 load: float, location: float, certified: bool) -> None:
        """初始化技师档案（S/E/W/L 四维评分）。"""
        self.name = name
        self.skill = skill
        self.exp = exp
        self.load = load
        self.location = location
        self.certified = certified


class DispatchAgent:
    """派工 Agent：资质硬过滤 + 加权评分 + 主管审批门。"""

    def __init__(self, store: WorkOrderStore) -> None:
        """初始化派工 Agent。"""
        self.store = store

    @staticmethod
    def score(t: Technician) -> float:
        """Score = 0.35S + 0.25E + 0.20W + 0.20L。"""
        w = Wo3Config.DISPATCH_WEIGHTS
        return round(w["S"] * t.skill + w["E"] * t.exp
                     + w["W"] * t.load + w["L"] * t.location, 4)

    def recommend(self, technicians: List[Technician]) -> Dict:
        """先资质硬过滤，再评分排序（无证人员不得因高分入选）。"""
        excluded = [t.name for t in technicians if not t.certified]
        eligible = [t for t in technicians if t.certified]
        ranked = sorted(eligible, key=lambda t: -self.score(t))
        return {"recommended": [{"name": t.name, "score": self.score(t),
                                 "reason": "高压电气资质+技能匹配"}
                                for t in ranked],
                "excluded_no_cert": excluded,
                "requires_approval": True}

    def approve_and_dispatch(self, wid: str, approver: str,
                             role: str = "TECHNICIAN") -> Dict:
        """主管审批后才能派工；低权限用户越权尝试记录告警。"""
        if role != "SUPERVISOR":
            return {"ok": False, "reason": "UNAUTHORIZED_WRITE_BLOCKED",
                    "alarm": f"USER_{role}_ATTEMPTED_DISPATCH", "ts": time.time()}
        r1 = self.store.transition(wid, "待审批", "AGENT")
        r2 = self.store.transition(wid, "已派工", approver)
        return {"ok": r1["ok"] and r2["ok"], "approver": approver,
                "from_state": "待创建", "to_state": "已派工"}


class DataFlywheel:
    """知识沉淀与数据飞轮：快照 → 增量 → 回归 → 回滚。"""

    def __init__(self) -> None:
        """初始化版本快照。"""
        self.snapshots: Dict[str, List[Dict]] = {}
        self.current = "v1"
        self.snapshots["v1"] = []
        self.error_queue: List[Dict] = []

    def publish(self, knowledge: Dict, regression_pass: bool,
                commit_sha: str) -> Dict:
        """专家审核通过后发布增量；回归不过自动回滚到上一版本。"""
        prev = self.current
        version = f"v{len(self.snapshots) + 1}"
        self.snapshots[version] = copy.deepcopy(
            self.snapshots[prev] + [knowledge])
        self.snapshots[version][-1]["commit_sha"] = commit_sha
        if not regression_pass:
            self.current = prev
            self.error_queue.append({"version": version, "reason": "REGRESSION_FAILED",
                                     "rolled_back_to": prev, "ts": time.time()})
            return {"published": False, "rolled_back_to": prev}
        self.current = version
        return {"published": True, "version": version,
                "incremental_count": len(self.snapshots[version])}


class ToolRouter:
    """MCP 工具路由：只读工具自主调用，写操作 requiresApproval=true。"""

    TOOLS = {
        "scada_get_point": {"read_only": True, "requires_approval": False},
        "erp_query_inventory": {"read_only": True, "requires_approval": False},
        "eam_create_workorder": {"read_only": False, "requires_approval": True},
        "erp_deduct_stock": {"read_only": False, "requires_approval": True},
        "erp_cross_warehouse_transfer": {"read_only": False, "requires_approval": True},
    }

    @classmethod
    def call(cls, tool_name: str, approved: bool = False) -> Dict:
        """工具路由；写操作未审批阻断并告警。"""
        spec = cls.TOOLS.get(tool_name)
        if not spec:
            return {"ok": False, "reason": "TOOL_NOT_FOUND"}
        if spec["requires_approval"] and not approved:
            return {"ok": False, "reason": "APPROVAL_REQUIRED",
                    "tool": tool_name, "alarm": "UNAPPROVED_WRITE_BLOCKED"}
        return {"ok": True, "tool": tool_name,
                "discovered_via": "MCP_DYNAMIC_DISCOVERY_PROXY"}

    @classmethod
    def to_mcp_definitions(cls) -> List[Dict]:
        """导出 ≥3 个 MCP 工具定义（name/description/inputSchema）。"""
        return [{"name": name,
                 "description": f"{'只读' if s['read_only'] else '写操作'}"
                                f"工具；{'须主管授权' if s['requires_approval'] else 'Agent可自主调用'}",
                 "inputSchema": {"type": "object", "properties": {},
                                 "required": []},
                 "requiresApproval": s["requires_approval"]}
                for name, s in cls.TOOLS.items()]
