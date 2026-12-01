# -*- coding: utf-8 -*-
"""生成交付物2 的 JSON 契约（第 3 部分）：EAM 工单 6 要素 Schema + 示例工单。"""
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


workorder_schema = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "title": "EAM 智能工单创建与派工 POST /api/eam/v1/workorder/create_and_dispatch",
    "description": "母胎强制 6 大要素输入规范；字段命名与工单原文 JSON Schema 一致，仅补充校验约束。",
    "type": "object",
    "additionalProperties": False,
    "required": ["fault_classification", "confidence_score", "evidence_sources",
                 "repair_steps_with_safety", "required_spares", "estimated_hours_and_level"],
    "properties": {
        "fault_classification": {
            "type": "object",
            "required": ["device_id", "fault_type", "fault_code", "root_cause"],
            "properties": {
                "device_id": {"type": "string", "pattern": "^EQ-[A-Z]+-[A-Z]+-\\d{2}$",
                              "examples": ["EQ-PORT-CRANE-03"]},
                "fault_type": {"type": "string", "description": "故障所属系统及定位判断"},
                "fault_code": {"type": "string", "description": "报警码/故障码；无码时填 NONE"},
                "root_cause": {"type": "string", "maxLength": 300},
            },
        },
        "confidence_score": {
            "type": "number", "minimum": 0, "maximum": 1,
            "description": "诊断置信度。<0.75 触发人工专家审核流；>=0.75 走自动派工流",
        },
        "evidence_sources": {
            "type": "array", "minItems": 1,
            "description": "严格溯源：知识库文件必须给 source+section（精确到案例号/页码）；"
                           "Scada-LTS 实测点给 source+metric+value",
            "items": {
                "type": "object",
                "required": ["source"],
                "anyOf": [{"required": ["section"]}, {"required": ["metric"]}],
                "properties": {
                    "source": {"type": "string", "examples": ["50个故障案例库.md", "Scada-LTS"]},
                    "section": {"type": "string", "examples": ["案例 14", "第 12 页"]},
                    "match_rate": {"type": "number", "minimum": 0, "maximum": 1},
                    "metric": {"type": "string", "description": "Scada 测点 xid/校验指标"},
                    "value": {"type": "string", "description": "实测值（含单位）"},
                },
            },
        },
        "repair_steps_with_safety": {
            "type": "array", "minItems": 2,
            "description": "有序排故指导；第 1 步必须为 is_safety_warning=true 的 LOTO 红线（强制校验）",
            "items": {
                "type": "object",
                "required": ["step_order", "is_safety_warning", "action"],
                "properties": {
                    "step_order": {"type": "integer", "minimum": 1},
                    "is_safety_warning": {"type": "boolean"},
                    "warning_source": {"type": "string",
                                       "description": "安全警告必须引用《电气安全红线十条.md》第 N 条"},
                    "action": {"type": "string"},
                    "expected_result": {"type": "string", "description": "本步完成判据（可观测）"},
                    "est_minutes": {"type": "integer"},
                },
            },
        },
        "required_spares": {
            "type": "array",
            "items": {
                "type": "object",
                "required": ["part_no", "part_name", "quantity", "stock_status"],
                "properties": {
                    "part_no": {"type": "string", "pattern": "^SP-[A-Z]+-[A-Z]+-\\d{2}$"},
                    "part_name": {"type": "string"},
                    "quantity": {"type": "integer", "minimum": 1},
                    "bin_location": {"type": "string"},
                    "stock_status": {"type": "string",
                                     "enum": ["INSTOCK", "SHORTAGE", "TRANSFER", "PURCHASE"]},
                    "transfer_eta_days": {"type": "number"},
                },
            },
        },
        "estimated_hours_and_level": {
            "type": "object",
            "required": ["estimated_hours", "urgency_level", "assignee_skill_required"],
            "properties": {
                "estimated_hours": {"type": "number", "minimum": 0.25, "maximum": 24},
                "urgency_level": {"type": "string", "enum": ["P0", "P1", "P2"]},
                "assignee_skill_required": {"type": "string", "examples": ["高压电工持证"]},
            },
        },
    },
    "x-routing-rules": {
        "confidence<0.75": "转人工专家审核（human_review 节点），不得自动派工",
        "confidence>=0.75": "自动派工（auto_dispatch 节点）",
        "fault_code in LEVEL1_SET": "低置信度也走紧急工单直通车（转总工），如全厂失电",
        "loto_missing": "repair_steps_with_safety[0].is_safety_warning != true → 判定不合格并强制重构",
        "spare_shortage": "任一 required_spares.stock_status=SHORTAGE → 标记“备件缺失预警”并起草跨仓调拨申请",
    },
}


example = {
    "fault_classification": {
        "device_id": "EQ-PORT-CRANE-03",
        "fault_type": "主起升变频器过流故障",
        "fault_code": "ERR04",
        "root_cause": "逆变侧 IGBT 模块过热击穿或输出电缆对地绝缘破损",
    },
    "confidence_score": 0.92,
    "evidence_sources": [
        {"source": "50个故障案例库.md", "section": "案例 14", "match_rate": 0.94},
        {"source": "Scada-LTS", "metric": "DP_INVERTER_01_TEMP", "value": "88°C (超标)"},
    ],
    "repair_steps_with_safety": [
        {"step_order": 1, "is_safety_warning": True, "warning_source": "电气安全红线十条.md 第3条",
         "action": "【强制高压 LOTO】切断进线电源刀闸，悬挂'有人工作，严禁合闸'牌，验电并挂接地线。"
                   "等待电容放电 15 分钟（母线电压 < 36V 方可触碰）",
         "expected_result": "验电无压、接地线已装设、挂牌上锁完成", "est_minutes": 20},
        {"step_order": 2, "is_safety_warning": False,
         "action": "使用摇表测量电机电缆相间及对地绝缘阻值是否低于 5MΩ",
         "expected_result": "绝缘 ≥ 5MΩ", "est_minutes": 15},
    ],
    "required_spares": [
        {"part_no": "SP-DRV-VFD-05", "part_name": "变频器 SINAMICS G120 PM240-2 5.5kW",
         "quantity": 1, "bin_location": "A-06-05", "stock_status": "INSTOCK"},
    ],
    "estimated_hours_and_level": {
        "estimated_hours": 2.5, "urgency_level": "P1", "assignee_skill_required": "高压电工持证",
    },
}

dispatch_schema = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "title": "EAM 技师匹配与负荷查询（支撑秒级自动派工）",
    "description": ("母胎要求：EAM 须提供技师技能标签、当前工单负荷度查询接口。"
                    "契约：GET /api/eam/v1/technician/match?site_id=&skill=&device_id= → 返回候选技师与负荷"),
    "type": "object",
    "required": ["site_id", "candidates"],
    "properties": {
        "site_id": {"type": "string", "enum": ["East_China", "South_China", "Southwest"]},
        "candidates": {"type": "array", "items": {
            "type": "object",
            "required": ["tech_id", "name", "skills", "on_shift", "open_workorders", "capacity"],
            "properties": {
                "tech_id": {"type": "string", "examples": ["T-EC-0142"]},
                "name": {"type": "string"},
                "skills": {"type": "array", "items": {"type": "string"}},
                "on_shift": {"type": "boolean"},
                "open_workorders": {"type": "integer", "description": "排班中未完工工单数（负荷度）"},
                "capacity": {"type": "integer", "description": "同时在手工单上限"},
                "distance_km": {"type": "number"},
                "score": {"type": "number",
                          "description": "综合派工评分 = 技能匹配*0.5 + 负荷余量*0.3 + 距离*0.2"},
            },
        }},
    },
}

dispatch_mock = {
    "site_id": "East_China",
    "request": {"skill": "高压电工持证", "device_id": "EQ-PORT-CRANE-03"},
    "candidates": [
        {"tech_id": "T-EC-0142", "name": "王工", "skills": ["高压电工持证", "变频器调试", "PLC"],
         "on_shift": True, "open_workorders": 1, "capacity": 4, "distance_km": 0.3, "score": 0.94},
        {"tech_id": "T-EC-0087", "name": "李工", "skills": ["高压电工持证", "电机检修"],
         "on_shift": True, "open_workorders": 3, "capacity": 4, "distance_km": 1.2, "score": 0.71},
        {"tech_id": "T-EC-0203", "name": "赵工", "skills": ["低压电工", "传感器"],
         "on_shift": True, "open_workorders": 0, "capacity": 4, "distance_km": 0.5, "score": 0.42},
    ],
    "routing": {"selected": "T-EC-0142",
                "reason": "唯一满足“高压电工持证+变频器调试”且负荷余量>=2 的技师"},
}

dump("eam_workorder.example.json", example)
dump("eam_technician_dispatch.schema.json", dispatch_schema)
dump("eam_technician_dispatch.json", dispatch_mock)

dump("eam_schema_6elements.json", workorder_schema)
