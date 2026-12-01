# -*- coding: utf-8 -*-
"""生成交付物2 的 JSON 契约（第 2 部分）：ERP 备件库存 + EAM 工单/派工 + Mock 数据。

ERP 物料来源：仓库《备件管理/备件安全库存表.md》27 项（名称/型号/品牌/库存/安全线/采购周期/ABC 为原始值）。
说明：原表无物料编码，本契约按 SP-{大类}-{小类}-{序号} 自定义，并保留型号做双主键映射。
"""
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


# 序号, 备件名称, 型号规格, 品牌, 单位, 当前库存, 安全库存线, 采购周期(天), 供应商, ABC
SPARES = [
    (1, "塑壳断路器", "NSX100F TMD100 3P3D", "施耐德", "台", 2, 1, 14, "施耐德授权分销（蓝格赛）", "B"),
    (2, "小型断路器", "iC65N C16 3P", "施耐德", "个", 10, 4, 7, "蓝格赛/众业达", "C"),
    (3, "交流接触器", "LC1D18M7（AC220V 线圈）", "施耐德", "台", 8, 3, 10, "施耐德授权分销", "B"),
    (4, "热继电器", "LRD16（10~13A）", "施耐德", "个", 6, 2, 10, "施耐德授权分销", "C"),
    (5, "变频器", "SINAMICS G120 PM240-2 5.5kW", "西门子", "台", 1, 1, 30, "西门子授权代理", "A"),
    (6, "伺服驱动器", "MR-JE-40A", "三菱", "台", 1, 1, 45, "三菱授权代理", "A"),
    (7, "伺服电机", "HG-KN43J-S100（含编码器）", "三菱", "台", 1, 1, 45, "三菱授权代理", "A"),
    (8, "PLC CPU", "S7-1200 CPU1214C DC/DC/DC", "西门子", "台", 1, 1, 21, "西门子授权代理", "A"),
    (9, "PLC 扩展模块", "SM1231 AI4x13bit", "西门子", "块", 1, 1, 21, "西门子授权代理", "B"),
    (10, "开关电源", "DR-120-24（24V/5A）", "明纬", "台", 4, 2, 5, "明纬分销商", "B"),
    (11, "中间继电器", "MY2NJ DC24V + PYF08A 底座", "欧姆龙", "套", 10, 4, 7, "欧姆龙代理", "C"),
    (12, "接近开关", "E2E-X5ME1（M18 电感式）", "欧姆龙", "个", 8, 3, 10, "欧姆龙代理", "C"),
    (13, "光电开关", "E3Z-D62（漫反射）", "欧姆龙", "个", 6, 3, 10, "欧姆龙代理", "C"),
    (14, "增量编码器", "E6B2-CWZ6C 1024P/R NPN", "欧姆龙", "个", 2, 1, 21, "欧姆龙代理", "B"),
    (15, "多圈绝对值编码器", "AVM58N 系列（含电池组件）", "倍加福 P+F", "台", 1, 1, 45, "P+F 代理", "A"),
    (16, "压力变送器", "MPM480 0~1.6MPa 4~20mA", "麦克传感", "台", 2, 1, 30, "厂家直购", "B"),
    (17, "PT100 温度传感器", "WZP-230 三线制 M12x1", "国标", "支", 4, 2, 10, "仪表商行", "C"),
    (18, "安全光幕", "GL-06 4 光轴 + 控制器", "基恩士", "套", 1, 1, 30, "基恩士代理", "A"),
    (19, "深沟球轴承", "6208-2Z（132 机座电机）", "SKF", "套", 4, 2, 14, "SKF 授权轴承商", "B"),
    (20, "三相异步电机", "YE3-132M-4 7.5kW B35", "皖南电机", "台", 1, 1, 30, "电机厂直购", "A"),
    (21, "柜顶轴流风扇", "380V Φ120 带滤网整套", "通用", "套", 6, 3, 7, "柜体配套商", "C"),
    (22, "熔断器+熔芯", "RT16-32A 底座 + 32A 熔芯", "国标", "套", 10, 4, 7, "电气商行", "C"),
    (23, "PROFIBUS 总线接头", "6ES7 972-0BB41-0XA0 带编程口", "西门子", "个", 4, 2, 14, "西门子授权代理", "B"),
    (24, "工业交换机", "SCALANCE XB008（8 口）", "西门子", "台", 1, 1, 21, "西门子授权代理", "B"),
    (25, "拖链动力电缆", "4G2.5 PUR 高柔性", "通用", "米", 100, 50, 10, "电缆厂直购", "B"),
    (26, "屏蔽控制电缆", "RVVP 2x0.75", "通用", "米", 200, 100, 7, "电缆厂直购", "C"),
    (27, "CPU 锂电池", "6ES7971-0BA00（S7-300）", "西门子", "只", 3, 1, 14, "西门子授权代理", "C"),
]

# 物料编码规则：SP-{大类}-{小类}-{序号}
CODE_MAP = {
    1: "SP-LV-MCCB-01", 2: "SP-LV-MCB-02", 3: "SP-LV-CONT-03", 4: "SP-LV-THOL-04",
    5: "SP-DRV-VFD-05", 6: "SP-DRV-SRVD-06", 7: "SP-DRV-SRVM-07", 8: "SP-PLC-CPU-08",
    9: "SP-PLC-IO-09", 10: "SP-PWR-PSU-10", 11: "SP-LV-RELAY-11", 12: "SP-SEN-PRX-12",
    13: "SP-SEN-PHOTO-13", 14: "SP-SEN-ENC-14", 15: "SP-SEN-ENC-15", 16: "SP-SEN-PRES-16",
    17: "SP-SEN-TEMP-17", 18: "SP-SAFE-LC-18", 19: "SP-MECH-BRG-19", 20: "SP-MOT-ASM-20",
    21: "SP-CAB-FAN-21", 22: "SP-LV-FUSE-22", 23: "SP-COM-PB-23", 24: "SP-COM-SW-24",
    25: "SP-CAB-CABLE-25", 26: "SP-CAB-CABLE-26", 27: "SP-PLC-BAT-27",
}
# 适用故障场景（对齐 50 个故障案例库的案例号），用于 Agent 选型
FIT_CASES = {
    1: [1, 4], 2: [12, 18], 3: [2, 3, 7], 4: [2, 3, 10], 5: [21, 23, 24], 6: [26, 27],
    7: [26, 27], 8: [11, 14, 40], 9: [15, 45, 46], 10: [12, 13], 11: [12, 13],
    12: [41], 13: [42], 14: [43], 15: [44, 26], 16: [46], 17: [45], 18: [48],
    19: [4, 5, 8], 20: [9, 10, 1], 21: [19], 22: [12, 18], 23: [31, 32, 33, 34],
    24: [37, 38, 39], 25: [25, 43], 26: [43], 27: [14],
}
# 跨仓：不同基地库存（华东 / 华南 / 西南）
CROSS = {
    1: [("South_China", 5, 1.5), ("Southwest", 3, 2.0)],
    3: [("South_China", 12, 1.0), ("Southwest", 6, 2.5)],
    5: [("South_China", 2, 2.0)],
    8: [("Southwest", 2, 2.0)],
    18: [("South_China", 1, 2.0)],
    20: [("Southwest", 2, 1.5)],
    15: [("South_China", 1, 3.0)],
}

items = []
for (no, name, model, brand, unit, stock, safety, lead, supplier, abc) in SPARES:
    items.append({
        "part_no": CODE_MAP[no],
        "seq": no,
        "name": name,
        "model": model,
        "brand": brand,
        "unit": unit,
        "local_stock": stock,
        "safety_stock": safety,
        "is_shortage": stock < safety,
        "bin_location": "A-%02d-%02d" % (no % 10 + 1, no),
        "lead_time_days": lead,
        "supplier": supplier,
        "abc_class": abc,
        "fit_fault_cases": ["50个故障案例库.md#案例%02d" % c for c in FIT_CASES.get(no, [])],
        "cross_warehouse": [{"site": s, "stock": st, "eta_days": eta} for (s, st, eta) in CROSS.get(no, [])],
    })

erp_mock = {
    "_comment": "ERP 备件库存 Mock：对齐《备件管理/备件安全库存表.md》27 项；local_stock/safety_stock/lead_time/abc_class 为原始值，"
                "part_no 与 bin_location 为本项目自定义（原表无编码与库位）",
    "site_id": "East_China",
    "site_alias": "华东基地",
    "updated_at": "2026-11-27T08:00:00+08:00",
    "items": items,
    "shortage_items": [{"part_no": it["part_no"], "name": it["name"],
                        "local_stock": it["local_stock"], "safety_stock": it["safety_stock"]}
                       for it in items if it["is_shortage"]],
}

dump("erp_spare_inventory.json", erp_mock)

# ERP 接口请求/响应 Schema（对齐工单“入参 part_no + site_id / 返回结构契约”）
erp_schema = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "title": "ERP 备件库存与跨仓调拨查询 GET /api/erp/v1/spare/stock",
    "description": "入参：part_no（如 SP-INV-FUSE-01）+ site_id（East_China/South_China/Southwest）；"
                   "红线：local_stock <= 0 且 is_shortage == true → 工单标记预警并生成跨仓调拨草稿",
    "type": "object",
    "required": ["part_no", "name", "local_stock", "safety_stock", "is_shortage", "bin_location", "cross_warehouse"],
    "properties": {
        "part_no": {"type": "string", "pattern": "^SP-[A-Z]+-[A-Z]+-\\d{2}$"},
        "name": {"type": "string"},
        "model": {"type": "string", "description": "原始型号（双主键之一，便于与现场核对）"},
        "site_id": {"type": "string", "enum": ["East_China", "South_China", "Southwest"]},
        "local_stock": {"type": "integer", "minimum": 0, "description": "本地基地可用库存"},
        "safety_stock": {"type": "integer", "minimum": 0, "description": "安全库存下限"},
        "is_shortage": {"type": "boolean", "description": "是否缺件"},
        "bin_location": {"type": "string", "description": "库位"},
        "lead_time_days": {"type": "integer"},
        "cross_warehouse": {
            "type": "array",
            "items": {"type": "object", "required": ["site", "stock", "eta_days"],
                      "properties": {"site": {"type": "string"}, "stock": {"type": "integer"},
                                     "eta_days": {"type": "number"}}},
        },
    },
}

dump("erp_spare_inventory.schema.json", erp_schema)


# ---------------- 工单原文示例场景：SP-INV-FUSE-01 本地库存不足 + 跨仓可调 ----------------
scenario = {
    "_comment": ("复刻工单原文 ERP 返回结构：local_stock=4、safety_stock=2 → 当前不缺件；"
                 "把 local_stock 置 0 即可复现“备件缺失预警 + 跨仓调拨草稿”红线场景。"
                 "编码 SP-INV-FUSE-01 对应本表第 22 项（熔断器+熔芯 RT16-32A），"
                 "型号取工单原文“快速熔断器 690V 500A”口径的升级件，便于与运维现场核对。"),
    "part_no": "SP-INV-FUSE-01",
    "name": "快速熔断器 690V 500A",
    "model": "CR2L-500 690V 500A（对应第 22 项 熔断器+熔芯 的 690V 升级规格）",
    "site_id": "East_China",
    "local_stock": 0,
    "safety_stock": 2,
    "is_shortage": True,
    "bin_location": "A-04-12",
    "cross_warehouse": [
        {"site": "South_China", "stock": 12, "eta_days": 1.5}
    ],
    "decision": {
        "rule": "local_stock <= 0 且 is_shortage == true → 工单 JSON 标记“备件缺失预警”并生成跨仓调拨申请草稿",
        "workorder_flag": "SPARE_SHORTAGE_WARNING",
        "transfer_draft": {
            "draft_id": "TR-DRAFT-20261127-001",
            "part_no": "SP-INV-FUSE-01",
            "from_site": "South_China",
            "to_site": "East_China",
            "qty": 1,
            "eta_days": 1.5,
            "approval": "运维调度主管（R3）在 EAM 中确认后提交 ERP"
        },
        "sla_impact": "若走跨仓 1.5 天，本单等级需由 P2 升为 P1 并同步告知生产计划"
    },
}
dump("erp_spare_shortage_scenario.json", scenario)

