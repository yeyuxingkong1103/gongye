# -*- coding: utf-8 -*-
"""SCADA 实时数据工具（Scada-LTS 客户端，带完整异常治理链）

异常治理链（工单硬性要求）：超时 5s → 有限重试 ≤2（指数退避）→ 降级 Fallback。
降级两级：① Scada-LTS 服务不可达 → 使用带 MOCK 标记的模拟测点（绝不伪装成真实采集）；
          ② 即使 MOCK 也标注 data_status="MOCK"，诊断端据此降低证据等级。
异步封装：多测点 asyncio.gather 并发查询，记录并发度与耗时。
生产部署：Docker Compose 中 scada-lts 服务 + 环境变量 SCADA_BASE_URL 注入地址。
"""
import asyncio
import json
import os
import time

import aiohttp # fastapi 已依赖 httpx/aiohttp 任一；此处用 aiohttp 做异步 HTTP

SCADA_BASE_URL = os.environ.get("SCADA_BASE_URL", "") # 如 http://scada-lts:8080/ScadaLTS
SCADA_USER = os.environ.get("SCADA_USER", "admin")
SCADA_PASS = os.environ.get("SCADA_PASS", "admin")
TIMEOUT_S = 5.0 # 单次请求超时（工单指定 5s）
MAX_RETRY = 2 # 有限重试（工单指定 ≤2）
CALL_LOG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "scada_calls.jsonl")

# 重点监控参数表（工单指定六项）→ Scada-LTS 测点 XID 映射；MOCK 值仅链路演示用
POINTS = {
    "DP_MOTOR_CURR_U": {"name": "A相电流", "unit": "A", "mock": 42.5, "limit": 55},
    "DP_MOTOR_CURR_V": {"name": "B相电流", "unit": "A", "mock": 41.8, "limit": 55},
    "DP_MOTOR_CURR_W": {"name": "C相电流", "unit": "A", "mock": 18.2, "limit": 55}, # 故障注入：C相偏低
    "DP_DC_BUS_VOLT": {"name": "直流母线电压", "unit": "V", "mock": 540, "limit": 620},
    "DP_INV_FREQ": {"name": "变频器输出频率", "unit": "Hz", "mock": 0, "limit": 50},
    "DP_IGBT_TEMP": {"name": "IGBT散热温度", "unit": "℃", "mock": 88, "limit": 75}, # 故障注入：超限
    "DP_MOTOR_TEMP": {"name": "电机运行温度", "unit": "℃", "mock": 71, "limit": 80},
    "DP_ALARM_CODE": {"name": "设备报警代码", "unit": "-", "mock": "ERR04", "limit": None},
}

_AUTH = {"cookie": None, "ts": 0}


async def _login(session):
    """Scada-LTS /api/login 认证：拿 Session Cookie 并缓存（凭证生命周期管理）"""
    if _AUTH["cookie"] and time.time() - _AUTH["ts"] < 1800: # Cookie 30 分钟内复用
        return _AUTH["cookie"]
    async with session.post(f"{SCADA_BASE_URL}/api/login",
                            json={"username": SCADA_USER, "password": SCADA_PASS}) as r:
        if r.status == 200:
            _AUTH["cookie"] = r.cookies
            _AUTH["ts"] = time.time()
            return _AUTH["cookie"]
    return None


async def _fetch_point(session, xid):
    """单测点读取：GET /rest/v1/point_value/{xid}（带超时+重试；真实/模拟分流）"""
    if not SCADA_BASE_URL: # 未配置真实环境 → 直接走 MOCK 降级
        return _mock_point(xid, reason="SCADA_BASE_URL 未配置（模拟数据，非现场采集）")
    cookie = await _login(session)
    last_err = None
    for attempt in range(1, MAX_RETRY + 1): # 有限重试 ≤2
        try:
            async with session.get(f"{SCADA_BASE_URL}/rest/v1/point_value/{xid}",
                                   timeout=aiohttp.ClientTimeout(total=TIMEOUT_S),
                                   cookies=cookie) as r:
                if r.status != 200:
                    last_err = f"HTTP {r.status}"
                else:
                    data = await r.json(content_type=None)
                    return {"xid": xid, **POINTS[xid], "value": data.get("value"),
                            "ts": data.get("ts", int(time.time() * 1000)),
                            "quality": "GOOD", "data_status": "REAL"} # 真实数据明确标记
        except Exception as e: # 超时/网络错误 → 指数退避后重试
            last_err = f"{type(e).__name__}: {e}"
            await asyncio.sleep(0.5 * 2 ** (attempt - 1))
    return _mock_point(xid, reason=f"真实接口不可用({last_err}) → Fallback") # 降级


def _mock_point(xid, reason):
    """MOCK 测点：值来自 POINTS.mock，data_status=MOCK——一票否决项 3 的合规实现"""
    p = POINTS[xid]
    return {"xid": xid, "name": p["name"], "unit": p["unit"], "value": p["mock"],
            "limit": p["limit"], "ts": int(time.time() * 1000), "quality": "SIMULATED",
            "data_status": "MOCK", "fallback_reason": reason}


async def query_points(xids=None):
    """多测点并发查询入口（Agent 工具）：返回 {points, elapsed_ms, data_status_summary}"""
    xids = xids or list(POINTS)
    t0 = time.time()
    async with aiohttp.ClientSession() as session:
        results = await asyncio.gather(*[_fetch_point(session, x) for x in xids])
    elapsed = int((time.time() - t0) * 1000)
    statuses = {r["data_status"] for r in results}
    # 调用日志留痕（谁/何时/查了什么/返回状态）——供 Trace 与审计
    os.makedirs(os.path.dirname(CALL_LOG), exist_ok=True)
    with open(CALL_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps({"time": time.strftime("%H:%M:%S"), "xids": xids,
                            "status": sorted(statuses), "ms": elapsed}, ensure_ascii=False) + "\n")
    return {"points": results, "elapsed_ms": elapsed,
            "data_status": "REAL" if statuses == {"REAL"} else "MOCK",
            "summary": f"{len(results)} 测点 / {sorted(statuses)} / {elapsed}ms"}


async def query_alarms():
    """活跃告警查询（Agent 工具）：真实环境走 /rest/v1/alarms；降级返回 MOCK 告警"""
    if not SCADA_BASE_URL:
        return {"alarms": [{"xid": "DP_ALARM_CODE", "code": "ERR04", "level": "HIGH",
                            "text": "主起升变频器 ERR04 过流报警", "data_status": "MOCK"}],
                "data_status": "MOCK"}
    async with aiohttp.ClientSession() as session:
        cookie = await _login(session)
        try:
            async with session.get(f"{SCADA_BASE_URL}/rest/v1/alarms/active",
                                   timeout=aiohttp.ClientTimeout(total=TIMEOUT_S),
                                   cookies=cookie) as r:
                return {"alarms": await r.json(content_type=None), "data_status": "REAL"}
        except Exception:
            return {"alarms": [], "data_status": "MOCK", "note": "接口不可用降级"}


def check_thresholds(points):
    """阈值交叉校验：现场值 vs 知识库阈值 → 超限清单（证据融合的一致性输入）"""
    breaches = []
    for p in points:
        if p.get("limit") is not None and isinstance(p.get("value"), (int, float)):
            if p["value"] > p["limit"]:
                breaches.append({"xid": p["xid"], "name": p["name"],
                                 "value": p["value"], "limit": p["limit"],
                                 "unit": p["unit"], "breach_pct": round((p["value"] - p["limit"]) / p["limit"] * 100, 1)})
    return breaches


if __name__ == "__main__":
    out = asyncio.run(query_points())
    print(out["summary"])
    for p in out["points"][:4]:
        print(f" {p['xid']} {p['name']}={p['value']}{p['unit']} [{p['data_status']}]")
    print("超限:", check_thresholds(out["points"]))
