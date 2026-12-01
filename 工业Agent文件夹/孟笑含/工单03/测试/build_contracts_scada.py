# -*- coding: utf-8 -*-
"""生成交付物2 的 JSON 契约（第 1 部分）：Scada-LTS 接口 Schema + 点表 Mock。"""
import io
import json
import os

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(BASE, "02_数据源盘点与接口契约", "contracts")
os.makedirs(OUT, exist_ok=True)


def dump(name, obj):
    with io.open(os.path.join(OUT, name), "w", encoding="utf-8") as fh:
        json.dump(obj, fh, ensure_ascii=False, indent=2)
    print("written", name)


scada_point_value = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "title": "Scada-LTS 实时测点快照 GET /api/point_value/getValue/{xid}",
    "description": (
        "契约依据：Scada-LTS PointValueAPI.java 的 @RequestMapping('/api/point_value/getValue/{xid}')，"
        "原始返回为 {value, time, type} 结构。xid 为 Scada-LTS 数据点的全局唯一标识（非数据库主键）。"
        "认证：先 POST /api/login 建立 JSESSIONID 会话，后续请求携带 Cookie。"
    ),
    "type": "object",
    "required": ["xid", "value", "unit", "timestamp", "quality", "threshold", "verdict"],
    "properties": {
        "xid": {"type": "string", "maxLength": 50,
                "description": "测点 xid，命名规则 <系统>_<设备>_<测点>，全大写，≤50 字符"},
        "point_name": {"type": "string", "description": "中文点表名"},
        "raw": {"type": "object", "description": "Scada-LTS 原始返回（网关透传）",
                "properties": {"value": {}, "time": {"type": "integer", "description": "毫秒时间戳"},
                               "type": {"type": "string",
                                        "enum": ["Numeric", "Binary", "Multistate", "Alphanumeric"]}}},
        "value": {"type": ["number", "boolean", "string"]},
        "unit": {"type": "string", "examples": ["A", "V", "Hz", "℃"]},
        "timestamp": {"type": "string", "format": "date-time"},
        "quality": {"type": "string", "enum": ["GOOD", "BAD", "UNCERTAIN", "NOT_CONNECTED"],
                    "description": "质量位：BAD 时 Agent 必须降置信度并提示人工核实"},
        "threshold": {
            "type": "object",
            "required": ["normal_min", "normal_max", "alarm_min", "alarm_max", "source"],
            "properties": {
                "normal_min": {"type": "number"}, "normal_max": {"type": "number"},
                "alarm_min": {"type": "number"}, "alarm_max": {"type": "number"},
                "source": {"type": "string",
                           "description": "阈值依据文件与小节，如 点检标准/日点检表.md#一、配电柜 第1项"},
            },
        },
        "verdict": {"type": "string", "enum": ["NORMAL", "WARNING", "ALARM"]},
        "confidence_boost": {"type": "number", "minimum": 0, "maximum": 0.3,
                             "description": "交叉校验通过时的置信度增量（母胎口径：超阈值可将置信度拉升至 0.90+）"},
    },
}

scada_point_value_example = {
    "xid": "DP_INVERTER_01_DC_VOLT",
    "point_name": "1# 主起升变频器直流母线电压",
    "raw": {"value": 651.2, "time": 1764201600000, "type": "Numeric"},
    "value": 651.2,
    "unit": "V",
    "timestamp": "2026-11-27T09:20:00+08:00",
    "quality": "GOOD",
    "threshold": {"normal_min": 513.0, "normal_max": 620.0, "alarm_min": 480.0, "alarm_max": 640.0,
                  "source": "点检标准/日点检表.md#一、配电柜 第1项（母线额定 540V，正常 ±10%，报警 ±15%）"},
    "verdict": "ALARM",
    "confidence_boost": 0.12,
    "agent_logic": "知识库初判“过欠压/母线过压 OU”时，Agent 调本接口；若 verdict=ALARM 且 quality=GOOD，confidence += 0.12 并写入 evidence_sources",
}

dump("scada_point_value.schema.json", scada_point_value)
dump("scada_point_value.example.json", scada_point_value_example)


scada_events = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "title": "Scada-LTS 活跃告警检索（工单约定 GET /api/events/search?acknowledged=false&alarmLevel={level}）",
    "description": (
        "契约差异说明（须在 PRD 显式写明）：Scada-LTS 实际提供 /api/events/list/{type}.json、"
        "/api/events/search 及 /api/alarms/list/ALARM_LEVEL_{level}.json 等分组接口；"
        "工单要求的 acknowledged / alarmLevel 查询签名由网关适配层（Adapter）统一暴露，"
        "联调时须用真实返回体校准字段名，禁止在 Agent 侧直接硬编码前端接口字段。"
    ),
    "type": "object",
    "required": ["request", "total", "events"],
    "properties": {
        "request": {"type": "object", "properties": {
            "acknowledged": {"type": "boolean"},
            "alarmLevel": {"type": "string", "enum": ["CRITICAL", "MAJOR", "MINOR", "WARNING", "INFO"]},
            "xid": {"type": "string", "description": "可选：限定设备/测点"},
        }},
        "total": {"type": "integer"},
        "events": {"type": "array", "items": {
            "type": "object",
            "required": ["eventId", "xid", "alarmLevel", "message", "activeTime", "acknowledged"],
            "properties": {
                "eventId": {"type": "integer"},
                "xid": {"type": "string"},
                "alarmLevel": {"type": "string"},
                "message": {"type": "string", "description": "硬编码事件文本，如 ERR04: Hardware Overcurrent"},
                "fault_code": {"type": "string", "description": "由正则从 message 提取，如 ERR04"},
                "activeTime": {"type": "string", "format": "date-time"},
                "acknowledged": {"type": "boolean"},
                "jargon_rewrite": {"type": "string", "description": "命中黑话词典后的规范术语（模块二输出）"},
                "graph_anchor": {"type": "string", "description": "知识图谱锚定到的案例/部件节点"},
            },
        }},
    },
}

scada_events_example = {
    "request": {"acknowledged": False, "alarmLevel": "CRITICAL", "xid": "DP_INVERTER_01_TEMP"},
    "total": 2,
    "events": [
        {"eventId": 88213, "xid": "DP_INVERTER_01_TEMP", "alarmLevel": "CRITICAL",
         "message": "ERR04: Hardware Overcurrent", "fault_code": "ERR04",
         "activeTime": "2026-11-27T09:19:42+08:00", "acknowledged": False,
         "jargon_rewrite": "变频器加速运行过电流故障",
         "graph_anchor": "50个故障案例库.md#案例14 → IGBT 模块 FF450R12KE4"},
        {"eventId": 88214, "xid": "DP_MOTOR_01_UNBALANCE", "alarmLevel": "CRITICAL",
         "message": "ALM: 3-phase current unbalance > 10%", "fault_code": "UNBALANCE-10",
         "activeTime": "2026-11-27T09:19:45+08:00", "acknowledged": False,
         "jargon_rewrite": "三相异步电动机缺相运行",
         "graph_anchor": "50个故障案例库.md#案例02 → KM1 主触头"},
    ],
    "agent_logic": "取到活跃告警码后自动执行：①黑话转写 ②图谱快速锚定 ③把 alarmLevel=CRITICAL 作为 P0/P1 等级判定的强证据",
}

dump("scada_events_search.schema.json", scada_events)
dump("scada_events_search.example.json", scada_events_example)

# ---------------- SCADA 点表 Mock ----------------
POINTS = [
    ("DP_MOTOR_01_IA", "1# 主起升电机 A 相电流", "A", 0, 180, 0, 200, 0, 250,
     "点检标准/日点检表.md#二、电机 第1项"),
    ("DP_MOTOR_01_IB", "1# 主起升电机 B 相电流", "A", 0, 180, 0, 200, 0, 250,
     "点检标准/日点检表.md#二、电机 第1项"),
    ("DP_MOTOR_01_IC", "1# 主起升电机 C 相电流", "A", 0, 180, 0, 200, 0, 250,
     "点检标准/日点检表.md#二、电机 第1项"),
    ("DP_MOTOR_01_UNBALANCE", "三相电流不平衡度", "%", 0, 10, 10, 15, 15, 100,
     "点检标准/日点检表.md#二、电机 第1项（≤10%）"),
    ("DP_INVERTER_01_DC_VOLT", "1# 主起升变频器直流母线电压", "V", 513, 620, 480, 640, 0, 800,
     "点检标准/日点检表.md#一、配电柜 第1项"),
    ("DP_INVERTER_01_FREQ", "1# 主起升变频器输出频率", "Hz", 0, 50, 50, 55, 0, 60,
     "点检标准/日点检表.md#四、伺服驱动器 第2项"),
    ("DP_INVERTER_01_TEMP", "1# 主起升变频器 IGBT 散热温度", "℃", 0, 65, 65, 85, 85, 120,
     "点检标准/日点检表.md#四、伺服驱动器 第3项"),
    ("DP_PLC_01_SF", "PLC CPU SF 故障位", "-", 0, 0, 0, 0, 1, 1,
     "点检标准/日点检表.md#三、PLC 第1项（SF/ERR/BF 熄灭）"),
    ("DP_PLC_01_BATV", "PLC 后备电池电压", "V", 3.0, 3.3, 2.9, 3.0, 0, 2.9,
     "点检标准/周点检表.md 第8项（≥3.0V）"),
    ("DP_CABINET_01_TEMP", "1# 配电柜柜内温度", "℃", 0, 40, 40, 45, 45, 70,
     "点检标准/日点检表.md#一、配电柜 第3项（≤40℃）"),
]
mock_points = {
    "_comment": "Scada-LTS 点表 Mock：需在 Scada-LTS 后台按同名 xid 建点（Data Point，xid 全局唯一）；阈值来源见 threshold_source",
    "gateway": {"base_url": "http://localhost:8080/Scada-LTS", "auth": "session-cookie",
                "login": "POST /api/login"},
    "points": [
        {"xid": x, "name": n, "unit": u, "normal": [a, b], "warning": [c, d],
         "alarm": [e, f], "threshold_source": s}
        for (x, n, u, a, b, c, d, e, f, s) in POINTS
    ],
}
dump("scada_points_mock.json", mock_points)
