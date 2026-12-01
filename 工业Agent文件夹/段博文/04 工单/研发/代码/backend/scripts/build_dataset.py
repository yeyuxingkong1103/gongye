# -*- coding: utf-8 -*-
"""
工单04 数据集扩展脚本。

作用：在 03-3 交付的工业知识图谱离线镜像与 Scada-LTS 测点快照基础上，
      补充西南基地设备、短代码 ERR02 / KM1 / QF2 与备件映射，
      使本工单的多基地部署、多端交付与诊断评测具备可复现的数据基础。
运行：python scripts/build_dataset.py
"""
import json
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data"
GRAPH = DATA / "graph" / "industrial_graph.json"
SCADA = DATA / "scada" / "points.json"

BASE_BY_SITE = {
    "East_China": "华东基地",
    "South_China": "华南基地",
    "Southwest_China": "西南基地",
}


def patch_graph() -> None:
    """补充设备与短代码，并统一标注所属基地。"""
    graph = json.loads(GRAPH.read_text(encoding="utf-8"))
    for dev in graph["devices"]:
        dev["base"] = BASE_BY_SITE.get(dev["site"], "华东基地")

    graph["devices"].extend([
        {
            "device_id": "XN-MET-M-001", "device_name": "西南冶金产线1#主电机",
            "site": "Southwest_China", "site_name": "西南基地·冶金一厂", "base": "西南基地",
            "equipment_type": "三相异步电机", "component_id": "C-MOT-XN",
            "component": "轧机主传动电机", "model": "YE3-315M-4 132kW B3",
            "points": ["XN_MOTOR_TEMP", "XN_MOTOR_CURRENT"],
            "fault_codes": ["ERR02", "E-OL"],
        },
        {
            "device_id": "XN-MET-P-001", "device_name": "西南冶金产线PLC柜",
            "site": "Southwest_China", "site_name": "西南基地·冶金一厂", "base": "西南基地",
            "equipment_type": "PLC 控制柜", "component_id": "C-PLC-XN",
            "component": "轧机主控 PLC", "model": "Siemens S7-1500 CPU1511-1PN",
            "points": ["XN_PLC_CAB_TEMP", "XN_PLC_COMM"],
            "fault_codes": ["KM1", "QF2"],
        },
    ])

    extra = {
        "ERR02": {
            "name": "变频器输出缺相", "aliases": ["02", "报02", "缺相", "输出缺相"],
            "component": "主起升变频器", "severity": "P1",
            "causes": [
                {"candidate": "主回路熔断器或接触器一相开路", "status": "待检测确认",
                 "verification": "测三相进线电压与接触器触点，检查熔芯是否半熔",
                 "keywords": ["熔芯", "接触器", "缺相", "进线"], "case_refs": ["案例 02", "案例 23"],
                 "evidence": ["接触器一相触点烧蚀会造成输出缺相、电机嗡嗡响"]},
                {"candidate": "电机接线盒端子松动或电缆断芯", "status": "待检测确认",
                 "verification": "停电验电后测电机三相直流电阻与电缆通断",
                 "keywords": ["接线盒", "端子", "电缆", "断芯"], "case_refs": ["案例 02", "案例 13"],
                 "evidence": ["拖链段电缆疲劳断芯是缺相常见根因"]},
            ],
        },
        "KM1": {
            "name": "主接触器故障", "aliases": ["km1", "主接触器", "接触器不吸", "接触器烧蚀"],
            "component": "主回路接触器", "severity": "P1",
            "causes": [
                {"candidate": "接触器线圈或控制回路失电", "status": "待检测确认",
                 "verification": "测量线圈电压与控制回路熔丝，检查急停与互锁触点",
                 "keywords": ["线圈", "控制回路", "互锁", "急停"], "case_refs": ["案例 02", "案例 12"],
                 "evidence": ["控制回路断点会导致接触器完全不吸合"]},
                {"candidate": "主触点烧蚀、弹簧压力不足", "status": "待检测确认",
                 "verification": "停电后目视触点烧蚀并测量接触电阻，必要时更换同型号接触器",
                 "keywords": ["触点", "烧蚀", "弹簧", "接触电阻"], "case_refs": ["案例 02", "案例 09"],
                 "evidence": ["静触点烧蚀氧化会造成接触电阻过大近乎断路"]},
            ],
        },
        "QF2": {
            "name": "主回路断路器跳闸", "aliases": ["qf2", "空开跳", "断路器跳闸", "合闸即跳"],
            "component": "主回路断路器", "severity": "P1",
            "causes": [
                {"candidate": "回路短路或对地绝缘损坏", "status": "待检测确认",
                 "verification": "停电验电放电后摇测绝缘、检查接线盒受潮与电缆破损",
                 "keywords": ["短路", "绝缘", "受潮", "电缆"], "case_refs": ["案例 01", "案例 06"],
                 "evidence": ["接线盒进水受潮会造成相间短路并合闸即跳"]},
                {"candidate": "断路器整定值与电机额定电流不匹配", "status": "待现场核验",
                 "verification": "核对铭牌额定电流与断路器整定值，检查是否误整定",
                 "keywords": ["整定值", "额定电流", "误整定"], "case_refs": ["案例 01"],
                 "evidence": ["整定值偏小会在启动冲击电流下误跳"]},
            ],
        },
    }
    graph["fault_codes"].update(extra)
    graph["spare_catalog"].update({
        "ERR02": [{"part_no": "SP-FUSE-RT16", "name": "熔断器+熔芯 RT16-32A", "quantity": 3},
                  {"part_no": "SP-CONT-LC1D18", "name": "交流接触器 LC1D18M7", "quantity": 1}],
        "KM1": [{"part_no": "SP-CONT-LC1D18", "name": "交流接触器 LC1D18M7", "quantity": 1}],
        "QF2": [{"part_no": "SP-MCCB-NSX100", "name": "塑壳断路器 NSX100F TMD100 3P3D", "quantity": 1}],
    })
    GRAPH.write_text(json.dumps(graph, ensure_ascii=False, indent=2), encoding="utf-8")
    print("graph devices:", len(graph["devices"]), "codes:", len(graph["fault_codes"]))


def patch_scada() -> None:
    """补充西南基地测点快照，并统一 data_status=MOCK 标注。"""
    scada = json.loads(SCADA.read_text(encoding="utf-8"))
    scada["devices"]["XN-MET-M-001"] = {
        "points": [
            {"xid": "XN_MOTOR_TEMP", "name": "1#主电机驱动端轴承温度", "value": 86.0, "unit": "℃",
             "quality": "GOOD", "timestamp": "2026-11-27T15:42:00+08:00",
             "warning_threshold": 80.0, "trip_threshold": 95.0},
            {"xid": "XN_MOTOR_CURRENT", "name": "1#主电机 A 相电流", "value": 0.6, "unit": "A",
             "quality": "GOOD", "timestamp": "2026-11-27T15:42:00+08:00",
             "warning_threshold": 230.0, "trip_threshold": 260.0},
        ],
        "alarms": [
            {"alarm_id": "ALM-20261127-XN01", "code": "ERR02", "message": "主电机输出缺相，B/C 相电流异常",
             "level": "CRITICAL", "active": True, "timestamp": "2026-11-27T15:41:30+08:00"}
        ],
    }
    scada["devices"]["XN-MET-P-001"] = {
        "points": [
            {"xid": "XN_PLC_CAB_TEMP", "name": "PLC 柜内温度", "value": 43.5, "unit": "℃",
             "quality": "GOOD", "timestamp": "2026-11-27T15:42:00+08:00",
             "warning_threshold": 40.0, "trip_threshold": 55.0},
            {"xid": "XN_PLC_COMM", "name": "PLC 通讯状态（1=正常）", "value": 0.0, "unit": "",
             "quality": "GOOD", "timestamp": "2026-11-27T15:42:00+08:00",
             "warning_threshold": None, "trip_threshold": None},
        ],
        "alarms": [],
    }
    scada["meta"]["note"] += " 西南基地测点为工单04扩展的教学模拟数据，同样标记 MOCK。"
    SCADA.write_text(json.dumps(scada, ensure_ascii=False, indent=2), encoding="utf-8")
    print("scada devices:", len(scada["devices"]))


if __name__ == "__main__":
    patch_graph()
    patch_scada()
