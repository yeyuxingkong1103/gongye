"""监控服务：从真实请求日志与业务表做 SQL 聚合，区分「实时」与「历史基线」。"""
import json


class MonitorService:
    """看板数据源。

    实时部分全部来自 request_logs / traces / workorders / badcases 表的当前内容，
    用户每提交一次诊断数字就会变化；历史基线来自工单05 的代理评测结果文件，
    只作对照展示并显式标注 PROXY / NON_LIVE，避免与实时数据混淆。
    """

    def __init__(self, db, config):
        """初始化。

        参数:
            db: Database 实例。
            config: AppConfig 实例（读取 seed.json 路径与引擎标识）。
        """
        self.db = db
        self.config = config

    def summary(self):
        """返回看板聚合结果 dict。"""
        logs = self.db.query("SELECT * FROM request_logs ORDER BY id DESC")
        total = len(logs)
        success = sum(1 for r in logs if 200 <= (r["http_status"] or 500) < 400)
        avg_latency = round(sum(r["latency_ms"] or 0 for r in logs) / total, 2) if total else 0.0
        alerts = [r for r in logs if r["alert"]]
        top_codes = self.db.query(
            "SELECT fault_code, COUNT(*) AS n FROM traces "
            "WHERE fault_code IS NOT NULL AND fault_code<>'' "
            "GROUP BY fault_code ORDER BY n DESC LIMIT 5")
        status_rows = self.db.query(
            "SELECT status, COUNT(*) AS n FROM workorders GROUP BY status")
        return {
            "live": {
                "requests": total,
                "success_rate": round(success / total, 4) if total else 0.0,
                "avg_latency_ms": avg_latency,
                "alerts": len(alerts),
                "alert_types": sorted({a["alert"] for a in alerts}),
                "recent": logs[:8],
                "top_fault_codes": top_codes,
                "workorder_by_status": status_rows,
            },
            "counts": {
                "knowledge": self.db.count("knowledge"),
                "questions": self.db.count("questions"),
                "badcases": self.db.count("badcases"),
                "traces": self.db.count("traces"),
                "spans": self.db.count("trace_spans"),
                "workorders": self.db.count("workorders"),
            },
            "baseline": self._baseline(),
            "engine": self.config.engine,
        }

    def _baseline(self):
        """读取 seed.json 中工单05 历史代理基线；缺失时返回明确标注的空值。"""
        if not self.config.seed_path.exists():
            return {"available": False, "note": "种子数据缺失，历史基线不可用"}
        try:
            with self.config.seed_path.open("r", encoding="utf-8") as fh:
                seed = json.load(fh)
        except (OSError, ValueError):
            return {"available": False, "note": "种子数据解析失败"}
        base = seed.get("baseline", {})
        return {
            "available": bool(base),
            "source": "test/data/wo5_rag_eval.json + wo5_agent_eval.json（工单05 代理评测）",
            "flag": "HISTORICAL_PROXY_BASELINE_NON_LIVE",
            "note": "历史代理评测值，非本应用实时数据",
            "metrics": base,
        }
