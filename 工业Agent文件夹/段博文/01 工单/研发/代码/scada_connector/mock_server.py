"""Scada-LTS 契约等价仿真服务（FastAPI）。

逆向 `PointValueAPI.java` / `EventsAPI.java` 的字段与状态码后实现，用于本地联调与取证：
- 认证：POST /api/login 返回 userId 并下发 JSESSIONID Cookie；GET /api/logout 销毁会话；
- 点值：单个 getValue、批量 getLatestValues（字段与 DataPointValueToJSON 对齐并补 quality）；
- 告警：search / ack / datapoint 三类检索与确认；
- 首页：中文仪表盘，展示核心测点实时值，供截图取证。

启动：python -m scada_connector.mock_server
"""
from __future__ import annotations

import math
import time
import uuid
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

from .config import ScadaConfig, Thresholds

app = FastAPI(title="Scada-LTS 兼容服务", version="1.0.0")

# 会话表：token -> 最近访问时间（秒），用于模拟 30 分钟空闲过期
_SESSIONS: Dict[str, float] = {}
# 告警事件表：进程内可变，ack 后状态持久到进程结束
_EVENTS: List[Dict[str, Any]] = []
_START_TS = int(time.time() * 1000)


def _now_ms() -> int:
    """当前毫秒时间戳（与 Scada-LTS 的 ts 字段口径一致）。"""
    return int(time.time() * 1000)


def _init_events() -> None:
    """内置告警事件：覆盖 ERR04 过流、ERR02 欠压等典型场景。"""
    if _EVENTS:
        return
    seed = [
        (8801, 1, "ERR04: Hardware Overcurrent", "DP_INVERTER_01_IA", "1# 主起升变频器 U 相输出电流"),
        (8802, 2, "ERR02: DC Undervoltage", "DP_INVERTER_01_DC_VOLT", "1# 主起升变频器直流母线电压"),
        (8803, 2, "KM1: Contactor Coil Undervoltage", "DP_MOTOR_01_TEMP", "1# 主起升电机绕组温度"),
        (8804, 3, "TEMP: IGBT Heatsink Overtemperature", "DP_INVERTER_01_TEMP", "1# 主起升变频器 IGBT 散热器温度"),
    ]
    for idx, (eid, level, msg, xid, dp_name) in enumerate(seed):
        _EVENTS.append(
            {
                "id": eid,
                "eventType": "ALARM",
                "alarmLevel": level,
                "message": msg,
                "activeTime": _START_TS + idx * 1000,
                "acknowledged": False,
                "status": "ACTIVE",
                "dataPointXid": xid,
                "dataPointName": dp_name,
            }
        )


def _require_session(request: Request) -> str:
    """校验 JSESSIONID 会话，失效抛 401（与原生 Common.getUser 判空一致）。"""
    token = request.cookies.get("JSESSIONID")
    if not token or token not in _SESSIONS:
        raise HTTPException(status_code=401, detail="Unauthorized")
    # 每次成功访问刷新空闲计时
    _SESSIONS[token] = time.time()
    return token


def _build_value(cfg: Dict[str, Any], ts: Optional[int] = None) -> Dict[str, Any]:
    """按基础值叠加正弦扰动，生成一条点值（质量位固定 GOOD）。"""
    t = time.time()
    # 每个测点用 id 做相位偏移，保证曲线互不同步
    wave = math.sin(t / 9.0 + cfg["id"]) * cfg["ripple"]
    value = round(cfg["base_value"] + wave, cfg["decimals"])
    ts = ts or _now_ms()
    return {
        "id": cfg["id"],
        "xid": cfg["xid"],
        "name": cfg["name"],
        "value": str(value),
        "ts": ts,
        "type": cfg.get("type", "NumericValue"),
        "formattedValue": f"{value} {cfg['unit']}",
        "chartColour": cfg.get("chart_colour", "#1F6FEB"),
        "enabled": True,
        "quality": cfg.get("quality", "GOOD"),
        "unit": cfg["unit"],
        "normal_range": cfg["normal_range"],
        "alarm_threshold": cfg["alarm_threshold"],
    }


class LoginBody(BaseModel):
    """登录请求体：与 Scada-LTS /api/login 契约一致。"""

    username: str
    password: str


@app.post("/api/login")
def login(body: LoginBody, response: Response) -> Dict[str, Any]:
    """账号 admin/admin 登录，下发 JSESSIONID 并返回 userId。"""
    if body.username != ScadaConfig.USERNAME or body.password != ScadaConfig.PASSWORD:
        raise HTTPException(status_code=401, detail="Invalid username or password")
    token = uuid.uuid4().hex
    _SESSIONS[token] = time.time()
    # httponly 防止前端脚本读取，samesite=lax 兼顾安全与刷新
    response.set_cookie("JSESSIONID", token, httponly=True, samesite="lax")
    return {"userId": 1, "username": body.username, "permissions": ["ROLE_ADMIN"]}


@app.get("/api/logout")
def logout(request: Request) -> Dict[str, str]:
    """销毁服务端会话。"""
    token = request.cookies.get("JSESSIONID")
    if token:
        _SESSIONS.pop(token, None)
    return {"result": "logged out"}


@app.get("/api/point_value/getValue/{xid}")
def get_value(xid: str, request: Request) -> Dict[str, Any]:
    """单点最新值：未登录 401，xid 不存在 404。"""
    _require_session(request)
    cfg = Thresholds.load().get(xid)
    if cfg is None:
        raise HTTPException(status_code=404, detail="Data point not found")
    return _build_value(cfg)


@app.get("/api/point_value/getLatestValues")
def get_latest_values(request: Request, xids: str = "") -> Dict[str, Any]:
    """批量最新值：xids 逗号分隔，一次返回多条，降低串行 RTT。"""
    _require_session(request)
    wanted = [x.strip() for x in xids.split(",") if x.strip()]
    if not wanted:
        wanted = Thresholds.all_xids()
    table = Thresholds.load()
    values = [_build_value(table[x]) for x in wanted if x in table]
    return {"values": values, "count": len(values), "ts": _now_ms()}


class EventSearchBody(BaseModel):
    """告警检索请求体：与 JsonEventSearch 字段对齐。"""

    alarmLevel: Optional[int] = None
    status: Optional[str] = None
    keywords: Optional[str] = None
    limit: int = 20
    offset: int = 0
    startDate: Optional[str] = None
    endDate: Optional[str] = None


@app.post("/api/events/search")
def search_events(body: EventSearchBody, request: Request) -> Dict[str, Any]:
    """活跃告警检索：按等级/状态/关键词过滤后分页。"""
    _require_session(request)
    _init_events()
    items = _EVENTS
    if body.alarmLevel is not None:
        items = [e for e in items if e["alarmLevel"] == body.alarmLevel]
    if body.status:
        items = [e for e in items if e["status"].upper() == body.status.upper()]
    if body.keywords:
        kw = body.keywords.lower()
        items = [e for e in items if kw in e["message"].lower()]
    total = len(items)
    page = items[body.offset : body.offset + max(body.limit, 0)]
    return {"total": total, "items": page, "limit": body.limit, "offset": body.offset}


@app.post("/api/events/ack/{event_id}")
def ack_event(event_id: int, request: Request) -> Dict[str, Any]:
    """告警确认：置 acknowledged=true，供 Agent 标记已处置。"""
    _require_session(request)
    _init_events()
    for event in _EVENTS:
        if event["id"] == event_id:
            event["acknowledged"] = True
            return {"id": event_id, "acknowledged": True}
    raise HTTPException(status_code=404, detail="Event not found")


# 原生 Scada-LTS 使用 PUT /api/events/ack/{id}，此处同时兼容，避免客户端移植成本


@app.put("/api/events/ack/{event_id}")
def ack_event_put(event_id: int, request: Request) -> Dict[str, Any]:
    """兼容原生 PUT 语义的告警确认。"""
    return ack_event(event_id, request)


@app.get("/api/events/datapoint/{dp_id}")
def events_by_datapoint(dp_id: int, request: Request) -> List[Dict[str, Any]]:
    """按数据点数值 id 查事件：先由点表换算出 xid，再过滤告警。"""
    _require_session(request)
    _init_events()
    xid = next((c["xid"] for c in Thresholds.load().values() if c["id"] == dp_id), None)
    if xid is None:
        raise HTTPException(status_code=404, detail="Data point not found")
    return [e for e in _EVENTS if e["dataPointXid"] == xid]


@app.get("/api/dashboard/values")
def dashboard_values() -> Dict[str, Any]:
    """仪表盘专用只读快照（不要求登录，仅用于浏览器轮询渲染）。"""
    table = Thresholds.load()
    return {"values": [_build_value(cfg) for cfg in table.values()], "ts": _now_ms()}


def _render_rows() -> str:
    """服务端渲染首屏表格行，避免首屏空白。"""
    table = Thresholds.load()
    rows = []
    for cfg in table.values():
        v = _build_value(cfg)
        val = float(v["value"])
        over = (cfg["alarm_high"] is not None and val > cfg["alarm_high"]) or (
            cfg["alarm_low"] is not None and val < cfg["alarm_low"]
        )
        status = "越限" if over else "正常"
        tone = "alarm" if over else "ok"
        rows.append(
            "<tr><td class='xid'>%s</td><td>%s</td><td class='num %s'>%s</td><td>%s</td>"
            "<td>%s</td><td class='%s'>%s</td><td>%s</td></tr>"
            % (
                cfg["xid"], cfg["name"], tone, v["value"], cfg["unit"],
                v["quality"], tone, status, time.strftime("%Y-%m-%d %H:%M:%S"),
            )
        )
    return "\n".join(rows)


DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8">
<title>Scada-LTS 兼容服务 · 点值与告警</title>
<style>
 body{margin:0;background:#0f1620;color:#e6edf3;font-family:"Microsoft YaHei",Arial,sans-serif}
 header{padding:18px 28px;background:#16202c;border-bottom:2px solid #1f6feb}
 h1{margin:0;font-size:20px} .sub{color:#8b98a5;font-size:12px;margin-top:6px}
 main{padding:20px 28px}
 table{border-collapse:collapse;width:100%;font-size:13px;background:#131c27}
 th{background:#1b2735;color:#9fb3c8;text-align:left;padding:10px}
 td{padding:9px 10px;border-top:1px solid #22303f}
 .xid{font-family:Consolas,monospace;color:#7fb3ff}
 .num{font-weight:bold;font-size:14px}
 .ok{color:#3fb950} .alarm{color:#f85149}
 footer{padding:10px 28px;color:#6b7a8c;font-size:12px}
</style></head>
<body><header><h1>Scada-LTS 兼容服务 · 点值与告警</h1>
<div class="sub">契约等价仿真 · 8 个核心测点（三相电流计 1 点）· 页面每 3 秒自动刷新 · JSESSIONID 会话鉴权</div></header>
<main><table><thead><tr><th>XID</th><th>测点名称</th><th>数值</th><th>单位</th>
<th>质量位</th><th>状态</th><th>最后更新时间</th></tr></thead>
<tbody id="rows">__ROWS__</tbody></table></main>
<footer>数据源：scada_connector.datapoints.json ｜ 服务端口 18080 ｜ 采集周期 3s</footer>
<script>
// 每 3 秒轮询批量接口，局部刷新表格行
async function tick(){
  const r = await fetch('/api/dashboard/values');
  const data = await r.json();
  const tbody = document.getElementById('rows');
  tbody.innerHTML = data.values.map(v => {
    const val = parseFloat(v.value);
    const range = v.normal_range;
    // 超出正常范围即视为越限（与点表 normal_min/normal_max 口径一致）
    const bad = val > range[1] || val < range[0];
    const ts = new Date(v.ts).toLocaleString('zh-CN');
    return '<tr><td class="xid">'+v.xid+'</td><td>'+v.name+'</td>'+
      '<td class="num '+(bad?'alarm':'ok')+'">'+v.value+'</td><td>'+v.unit+'</td>'+
      '<td>'+v.quality+'</td><td class="'+(bad?'alarm':'ok')+'">'+(bad?'越限':'正常')+'</td>'+
      '<td>'+ts+'</td></tr>';
  }).join('');
}
setInterval(tick, 3000);
</script></body></html>"""


@app.get("/", response_class=HTMLResponse)
def dashboard() -> str:
    """首页仪表盘：展示 8 个核心测点实时值与质量位。"""
    return DASHBOARD_HTML.replace("__ROWS__", _render_rows())


@app.get("/health")
def health() -> JSONResponse:
    """健康检查：验收脚本与部署探活用。"""
    return JSONResponse({"status": "UP", "service": "scada", "sessions": len(_SESSIONS)})


if __name__ == "__main__":
    import uvicorn

    # 单进程运行即可满足仿真负载，关闭 reload 便于日志采集
    uvicorn.run(app, host=ScadaConfig.HOST, port=ScadaConfig.PORT, log_level="info")
