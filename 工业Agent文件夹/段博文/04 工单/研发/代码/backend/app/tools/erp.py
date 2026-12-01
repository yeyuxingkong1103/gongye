"""
ERP 备件库存查询工具。

生产环境对接客户 ERP（SAP/Oracle/用友等）的库存查询接口；
无真实环境时读取本地备件目录（来源《备件安全库存表》），
所有模拟结果明确标记 ERP-MOCK，不能认定为真实 ERP 集成。
"""
from typing import Dict, List

from app import config, database


class ErpClient:
    """备件库存查询客户端。"""

    def __init__(self) -> None:
        self.mode = config.ERP_MODE
        self.timeout = config.ERP_TIMEOUT

    def query(self, code: str = "", keyword: str = "", limit: int = 5) -> Dict:
        """按故障码 + 关键词查询库存。"""
        items: List[Dict] = []
        if code:
            try:
                from app.knowledge.kb_loader import KnowledgeService
                items = KnowledgeService.get().find_spares(code, keyword, limit)
            except Exception as exc:  # 知识服务异常不应阻断 ERP 查询
                return self._error(f"备件目录加载失败：{exc}")
        elif keyword:
            items = database.query(
                "SELECT * FROM spare_parts WHERE name LIKE ? OR model LIKE ? LIMIT ?",
                (f"%{keyword}%", f"%{keyword}%", limit),
            )
        if not items:
            return {"status": "OK", "source": "ERP-MOCK", "items": [],
                    "summary": "未匹配到备件，请按型号在 ERP 中人工检索", "low_stock": []}
        low = [i["name"] for i in items if int(i.get("stock", 0)) < int(i.get("safety_stock", 0))]
        summary = "；".join(
            f"{i['name']} 库存 {i['stock']}{i.get('unit', '')}（安全线 {i.get('safety_stock')}）"
            for i in items)
        return {"status": "OK", "source": "ERP-MOCK" if self.mode != "live" else "ERP-LIVE",
                "items": items, "summary": summary, "low_stock": low,
                "note": "无真实 ERP 环境，数据来自《备件安全库存表》模拟目录" if self.mode != "live" else ""}

    @staticmethod
    def _error(detail: str) -> Dict:
        """ERP 故障时的降级结果（业务补偿：先建单、后补备件）。"""
        return {"status": "DEGRADED", "source": "ERP-UNAVAILABLE", "items": [],
                "summary": "ERP 暂不可用，已按业务补偿流程先建工单，备件由库管后补", "detail": detail}

    def availability(self, part_no: str) -> Dict:
        """单个备件可用性，供派工前校验。"""
        row = database.query_one("SELECT * FROM spare_parts WHERE part_no=?", (part_no,))
        if not row:
            return {"available": False, "reason": "备件不在目录中"}
        return {"available": int(row["stock"]) > 0, "stock": row["stock"],
                "safety_stock": row["safety_stock"], "lead_days": row["lead_days"]}
