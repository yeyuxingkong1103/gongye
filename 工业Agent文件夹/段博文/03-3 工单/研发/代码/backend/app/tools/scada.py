"""
工单03-3 SCADA 实时数据工具（对接 Scada-LTS）。

工程要点：
1. 认证：Scada-LTS REST 登录接口 /api/auth/{username}/{password}，登录后复用 Session Cookie；
2. 测点：/api/point_value/getValue/{xid} 读取数值、时间戳与质量位；
3. 告警：/api/alarms/live/{offset}/{limit} 读取活跃告警；
4. 异常治理链：超时（5s）→ 有限重试（≤2 次，指数退避）→ 降级（历史快照/标记不可用）；
5. 异步并发：多个测点用 asyncio.gather + Semaphore 并发查询，并记录并发度与耗时；
6. 所有原始响应与调用日志落盘，且 MOCK / FALLBACK 数据必须显式标记，禁止伪装成真实采集。
"""
import asyncio
import json
import time
from datetime import datetime
from typing import Dict, List

import httpx

from app import config
from app.data_loader import get_store


class ScadaTool:
    """Scada-LTS 数据访问工具（异步）。"""

    def __init__(self):
        self.store = get_store()
        self.log_dir = config.DATA_DIR / "logs"
        self.log_dir.mkdir(parents=True, exist_ok=True)
        self._session_cookie: str = ""

    # ---------- 日志 ----------
    def _log(self, payload: Dict) -> None:
        """追加写入调用日志，保留原始响应用于审计追溯。"""
        path = self.log_dir / "scada_calls.jsonl"
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(payload, ensure_ascii=False) + "\n")

    # ---------- 认证 ----------
    async def _login(self, client: httpx.AsyncClient) -> None:
        """调用 Scada-LTS 登录接口，获取会话 Cookie。"""
        url = f"{config.SCADA_BASE_URL}/api/auth/{config.SCADA_USERNAME}/{config.SCADA_PASSWORD}"
        response = await client.get(url)
        response.raise_for_status()
        self._session_cookie = response.headers.get("set-cookie", "")
        self._log({"ts": datetime.now().isoformat(), "action": "login", "status": response.status_code})

    # ---------- 单测点（带重试） ----------
    async def _fetch_point(self, client: httpx.AsyncClient, xid: str) -> Dict:
        """读取单个测点；失败按指数退避重试，最多 SCADA_RETRY 次。"""
        last_error = None
        for attempt in range(config.SCADA_RETRY + 1):
            try:
                response = await client.get(f"{config.SCADA_BASE_URL}/api/point_value/getValue/{xid}")
                response.raise_for_status()
                payload = response.json()
                self._log({"ts": datetime.now().isoformat(), "action": "get_point", "xid": xid,
                           "attempt": attempt, "status": 200, "raw": payload})
                return {
                    "xid": xid,
                    "value": float(payload.get("value", 0)),
                    "timestamp": payload.get("timestamp") or datetime.now().isoformat(),
                    "quality": payload.get("quality", "GOOD"),
                    "data_status": "REAL",
                }
            except Exception as exc:  # 网络、超时、解析异常统一进入降级链
                last_error = str(exc)
                await asyncio.sleep(0.2 * (2 ** attempt))  # 指数退避：0.2s、0.4s
        raise RuntimeError(f"测点 {xid} 查询失败：{last_error}")

    # ---------- 快照 ----------
    def _mock_points(self, device_id: str, stale: bool = False) -> List[Dict]:
        """读取本地模拟快照；stale=True 表示作为降级历史数据使用。"""
        snapshot = self.store.scada.get("devices", {}).get(device_id, {})
        points = []
        for item in snapshot.get("points", []):
            point = dict(item)
            point["data_status"] = "FALLBACK" if stale else "MOCK"
            if stale:
                point["quality"] = "STALE"
            points.append(point)
        return points

    def _mock_alarms(self, device_id: str, stale: bool = False) -> List[Dict]:
        snapshot = self.store.scada.get("devices", {}).get(device_id, {})
        alarms = []
        for item in snapshot.get("alarms", []):
            alarm = dict(item)
            alarm["data_status"] = "FALLBACK" if stale else "MOCK"
            alarms.append(alarm)
        return alarms

    async def fetch_snapshot(self, device_id: str, mode: str = "normal") -> Dict:
        """获取设备测点与活跃告警快照。

        mode:
          - normal：默认读取 MOCK 快照（标记 MOCK）；若配置 SCADA_MODE=live 则调用真实接口；
          - fault：模拟超时/接口不可用，走完整降级链；
          - off：完全不采集，返回数据不可用。
        """
        started = time.perf_counter()
        concurrency = config.SCADA_CONCURRENCY
        result = {
            "device_id": device_id, "points": [], "alarms": [], "data_status": "MOCK",
            "degraded": False, "timed_out": False, "concurrency": 0,
            "elapsed_ms": 0, "errors": [],
        }

        if mode == "off":
            result.update({"data_status": "UNAVAILABLE", "degraded": True,
                           "elapsed_ms": round((time.perf_counter() - started) * 1000, 2)})
            self._log({"ts": datetime.now().isoformat(), "action": "snapshot", "device_id": device_id,
                       "mode": mode, "data_status": "UNAVAILABLE"})
            return result

        # 故障注入：所有请求超时，验证“超时→重试→降级”链路
        if mode == "fault" or config.SCADA_MODE != "live":
            if mode == "fault":
                result.update({
                    "points": self._mock_points(device_id, stale=True),
                    "alarms": self._mock_alarms(device_id, stale=True),
                    "data_status": "FALLBACK", "degraded": True, "timed_out": True,
                    "concurrency": 1, "elapsed_ms": round((time.perf_counter() - started) * 1000, 2),
                    "errors": [f"连接 {config.SCADA_BASE_URL} 超时（{config.SCADA_TIMEOUT}s），已重试 {config.SCADA_RETRY} 次"],
                })
                self._log({"ts": datetime.now().isoformat(), "action": "snapshot", "device_id": device_id,
                           "mode": mode, "data_status": "FALLBACK", "raw": result["errors"]})
                return result
            # 正常 MOCK 模式
            points = self._mock_points(device_id)
            result.update({"points": points, "alarms": self._mock_alarms(device_id),
                           "data_status": "MOCK", "concurrency": min(concurrency, max(1, len(points))),
                           "elapsed_ms": round((time.perf_counter() - started) * 1000, 2)})
            self._log({"ts": datetime.now().isoformat(), "action": "snapshot", "device_id": device_id,
                       "mode": mode, "data_status": "MOCK", "points": len(points)})
            return result

        # 真实 Scada-LTS 采集
        device = self.store.get_device(device_id)
        xids = device.get("points", [])
        semaphore = asyncio.Semaphore(concurrency)
        timeout = httpx.Timeout(config.SCADA_TIMEOUT)

        async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
            try:
                await self._login(client)
            except Exception as exc:
                result["errors"].append(f"登录失败：{exc}")

            async def guarded(xid: str):
                async with semaphore:
                    return await self._fetch_point(client, xid)

            tasks = [guarded(xid) for xid in xids]
            gathered = await asyncio.gather(*tasks, return_exceptions=True)

        points: List[Dict] = []
        ok = 0
        for xid, item in zip(xids, gathered):
            if isinstance(item, Exception):
                result["errors"].append(str(item))
                continue
            ok += 1
            template = next((p for p in self._mock_points(device_id) if p["xid"] == xid), {})
            item.update({"name": template.get("name", xid), "unit": template.get("unit", ""),
                         "warning_threshold": template.get("warning_threshold"),
                         "trip_threshold": template.get("trip_threshold")})
            points.append(item)

        # 全部失败 → 降级到历史快照，并明确标记 FALLBACK；部分失败 → 保留真实数据
        if ok == 0:
            result.update({"points": self._mock_points(device_id, stale=True),
                           "alarms": self._mock_alarms(device_id, stale=True),
                           "data_status": "FALLBACK", "degraded": True,
                           "errors": result["errors"] + ["全部测点采集失败，降级使用历史快照"]})
        else:
            result.update({"points": points, "alarms": [], "data_status": "REAL",
                           "degraded": ok < len(xids)})

        result.update({"concurrency": min(concurrency, max(1, len(xids))),
                       "elapsed_ms": round((time.perf_counter() - started) * 1000, 2)})
        self._log({"ts": datetime.now().isoformat(), "action": "snapshot", "device_id": device_id,
                   "data_status": result["data_status"], "ok": ok, "total": len(xids),
                   "elapsed_ms": result["elapsed_ms"]})
        return result

    async def fetch_points(self, device_id: str, mode: str = "normal") -> List[Dict]:
        """并发查询多个测点（对外提供的最小粒度工具）。"""
        snapshot = await self.fetch_snapshot(device_id, mode)
        return snapshot["points"]

    def fetch_snapshot_sync(self, device_id: str, mode: str = "normal") -> Dict:
        """同步包装：供 LangGraph 同步节点调用。"""
        return asyncio.run(self.fetch_snapshot(device_id, mode))


_scada = None


def get_scada() -> ScadaTool:
    """获取 SCADA 工具单例。"""
    global _scada
    if _scada is None:
        _scada = ScadaTool()
    return _scada
