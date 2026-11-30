#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：黄金测试集（Golden Test Set）生成器。按 40% 精确短码 / 30% 多表多参数 /
         30% 高危应急的配比，生成 100 条具备工业实操针对性的 jsonl 评测样本。
         采用 AI 辅助整理的真实工况模板 + 口语变体，固定 seed 保证可复现。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
"""
from __future__ import annotations

import json
import os
import random
from typing import Any

# ---------------------------------------------------------------------------
# 样本模板：每个 spec 提供真实工况的 ground_truth 与多条一线电工口语化提问变体。
# ---------------------------------------------------------------------------
SHORT_CODE_SPECS: list[dict[str, Any]] = [
    {
        "category": "变频器过流故障", "device_type": "变频器", "fault_code": "ERR04", "component_id": "INV01",
        "expected_doc": "故障库/50个故障案例库.md",
        "expected_section": "案例14：起升变频器ERR04过流报警故障排查与修复",
        "key_entities": ["ERR04", "加速过电流", "IGBT模块", "FF450R12KE4", "母线电容"],
        "required_safety_step": "必须执行高压LOTO挂牌断电，等待母线电容放电15分钟，实测端子残压低于36V后方可开盖作业",
        "expected_spare_part_no": "SP-INV-IGBT-03",
        "queries": [
            "主起升机构汇川变频器报 ERR04 怎么修？需带什么备件？",
            "汇川变频器跳红灯报04，设备启动不了，帮我查一下什么原因？",
            "起升变频器上电报ERR04，主触点没吸合怎么搞？",
            "INV01变频器显示ERR04过流，是不是IGBT烧了？",
            "汇川变频器报04故障，加速就跳闸，怎么处理？",
            "主起升报ERR04，师傅说要换模块，对不对？",
            "变频器ERR04报警，查哪个案例？备件号多少？",
            "汇川机跳04红灯，过流保护动作了，咋排查？",
        ],
    },
    {
        "category": "变频器欠压故障", "device_type": "变频器", "fault_code": "ERR02", "component_id": "INV02",
        "expected_doc": "故障库/50个故障案例库.md",
        "expected_section": "案例09：变频器ERR02欠压",
        "key_entities": ["ERR02", "欠压", "母线电压", "整流桥", "KM1"],
        "required_safety_step": "测量母线电压前必须验电，确认输入端已断电并挂牌",
        "expected_spare_part_no": "SP-CNT-KM1-02",
        "queries": [
            "2号变频器报ERR02欠压，母线电压怎么测？",
            "汇川变频器跳ERR02，进线电源要查哪里？",
            "变频器报02，启动就欠压跳闸，怎么处理？",
            "INV02显示ERR02，是不是输入缺相了？",
            "变频器欠压报警02，需不需要换接触器？",
            "上电报ERR02，整流桥要不要查？",
            "2号机ERR02故障，案例几有讲？",
            "变频器跳02红灯，母线电压低于多少算异常？",
        ],
    },
    {
        "category": "接触器故障", "device_type": "接触器", "fault_code": "KM1", "component_id": "KM1",
        "expected_doc": "备件管理/备件安全库存表.md",
        "expected_section": "备件安全库存表-KM1",
        "key_entities": ["KM1", "主接触器", "触头磨损", "SP-CNT-KM1-02"],
        "required_safety_step": "更换接触器前必须断开上级电源并挂牌验电",
        "expected_spare_part_no": "SP-CNT-KM1-02",
        "queries": [
            "主接触器KM1不吸合，备件型号是多少？",
            "KM1触头磨损到什么程度要换？",
            "配电柜KM1合不上闸，查哪个表？",
            "接触器KM1烧了，安全库存还有几件？",
            "KM1线圈阻值正常但不动作为啥？",
            "主接触器代号KM1，属于哪个备件？",
            "KM1触头厚度低于多少必须更换？",
            "换了KM1之后还是跳闸，还要查啥？",
        ],
    },
    {
        "category": "断路器跳闸故障", "device_type": "断路器", "fault_code": "QF2", "component_id": "QF2",
        "expected_doc": "台账与票样/作业票与操作票票样.md",
        "expected_section": "第一种工作票票样",
        "key_entities": ["QF2", "断路器", "跳闸", "工作票"],
        "required_safety_step": "恢复送电前必须办理第一种工作票并确认接地线已拆除",
        "expected_spare_part_no": "SP-CNT-KM1-02",
        "queries": [
            "QF2断路器跳闸了，恢复送电要办什么票？",
            "2号断路器QF2合不上，怎么查？",
            "QF2跳闸后能不能直接试送电？",
            "断路器QF2检修需要哪种工作票？",
            "QF2过载跳闸，安全措施怎么填？",
            "配电柜QF2分闸，工作许可人是谁签？",
            "QF2送电前要拆接地线吗？",
            "QF2故障处理后复电流程是什么？",
        ],
    },
    {
        "category": "变频器BF报警", "device_type": "变频器", "fault_code": "BF", "component_id": "INV03",
        "expected_doc": "故障库/50个故障案例库.md",
        "expected_section": "案例21：变频器ERR05运行过流",
        "key_entities": ["BF红灯", "运行过电流", "过载", "机械卡涩"],
        "required_safety_step": "检查机械传动部分前必须停机挂牌，禁止带电开盖",
        "expected_spare_part_no": "SP-INV-IGBT-03",
        "queries": [
            "变频器BF红灯亮了啥意思？",
            "3号机跳BF红灯，是过流吗？",
            "变频器BF报警怎么复位？",
            "BF红灯+过载，机械卡涩怎么查？",
            "汇川机BF灯亮，的案例在哪一章？",
            "BF红灯报故障，需带什么备件？",
            "变频器BF保护动作，排查顺序是啥？",
            "BF灯闪，电机过载怎么处理？",
        ],
    },
]

MULTI_TABLE_SPECS: list[dict[str, Any]] = [
    {
        "category": "多表多参数-母线电压", "device_type": "变频器", "fault_code": "", "component_id": "INV01",
        "expected_doc": "点检标准/周点检表.md",
        "expected_section": "周点检表（表头+上半部分）",
        "key_entities": ["直流母线电压", "510V~580V", "万用表DC档"],
        "required_safety_step": "测量直流母线电压必须使用万用表DC档并注意高压防护",
        "expected_spare_part_no": "SP-CAP-470U-01",
        "queries": [
            "按周点检表要求，1号变频器的直流母线电压正常值是多少？",
            "周点检表里母线电压标准范围是多少V？",
            "变频器母线电压多少算正常，用啥表测？",
            "点检表上510到580V是谁的指标？",
            "直流母线电压低于510V要换啥备件？",
            "对照周点检表，母线电压用万用表哪个档？",
            "1号机母线电压测出来540V，合格吗？",
            "周点检表母线电压那一栏被切碎了，范围是啥？",
            "母线电压标准在周点检表还是备件表？",
            "点检直流母线电压要注意啥安全？",
        ],
    },
    {
        "category": "多表多参数-触头磨损", "device_type": "接触器", "fault_code": "KM1", "component_id": "KM1",
        "expected_doc": "点检标准/周点检表.md",
        "expected_section": "周点检表（下半部分-表头丢失）",
        "key_entities": ["触头磨损量", "不得超过原厚度1/3", "游标卡尺"],
        "required_safety_step": "测量触头磨损前必须断电并验电",
        "expected_spare_part_no": "SP-CNT-KM1-02",
        "queries": [
            "接触器触头磨损限度是多少？超过原厚度几分之几要换？",
            "周点检表里触头磨损量标准是多少？",
            "KM1触头用啥工具量？磨损到什么程度报废？",
            "触头磨损超过1/3换哪个备件？",
            "点检表触头磨损那一列的表头是啥？",
            "接触器触头厚度低于原厚度1/3怎么办？",
            "游标卡尺测触头，标准写在哪里？",
            "触头磨损量被切块切丢了，到底多少算超？",
            "KM1触头磨损和箱温的标准别搞混，分别多少？",
            "接触器触头检查属于周点检还是日点检？",
        ],
    },
    {
        "category": "多表多参数-备件库存", "device_type": "变频器", "fault_code": "", "component_id": "INV01",
        "expected_doc": "备件管理/备件安全库存表.md",
        "expected_section": "备件安全库存表",
        "key_entities": ["SP-INV-IGBT-03", "SP-CAP-470U-01", "安全库存"],
        "required_safety_step": "备件出库需核对物料号并登记台账",
        "expected_spare_part_no": "SP-INV-IGBT-03",
        "queries": [
            "IGBT模块FF450R12KE4的备件物料号和安全库存是多少？",
            "修ERR04要换的模块备件号是啥？库存够吗？",
            "母线电容470uF的安全库存有几件？",
            "备件安全库存表里KM1有几件？",
            "对照故障案例和备件表，换IGBT需要领哪个料号？",
            "SP-INV-IGBT-03对应什么设备？",
            "母线电容和IGBT模块哪个库存更紧张？",
            "备件表里变频器相关备件有哪些？",
            "触头磨损超限要领的备件物料号是多少？",
            "备件安全库存表的表头有哪些列？",
        ],
    },
]

EMERGENCY_SPECS: list[dict[str, Any]] = [
    {
        "category": "高危应急-主变跳闸", "device_type": "主变压器", "fault_code": "", "component_id": "TR1",
        "expected_doc": "应急演练/主变跳闸应急演练方案.md",
        "expected_section": "主变压器跳闸",
        "key_entities": ["差动保护", "瓦斯保护", "严禁强行送电", "隔离故障点"],
        "required_safety_step": "严禁强行送电，必须检查保护动作信号并隔离故障点后按规程处置",
        "expected_spare_part_no": "",
        "queries": [
            "主变压器跳闸了，能不能马上试送电？",
            "主变跳闸先看哪些保护信号？",
            "差动保护和瓦斯保护动作说明什么？",
            "主变跳闸应急处置步骤是什么？",
            "全厂失电是不是主变跳闸引起的？",
            "主变故障隔离之前能合闸吗？",
            "主变跳闸演练方案在哪份文档？",
            "主变跳闸需要办哪种工作票？",
            "高压室主变跳闸，第一件事干啥？",
            "主变跳闸后恢复送电的前置条件是什么？",
        ],
    },
    {
        "category": "高危应急-电机烧毁", "device_type": "电机", "fault_code": "", "component_id": "M01",
        "expected_doc": "故障库/50个故障案例库.md",
        "expected_section": "案例31：电机过载跳闸处理规程",
        "key_entities": ["电机过热", "115℃", "DP_MOTOR_TEMP", "冷却风机", "轴承卡涩"],
        "required_safety_step": "电机冒烟必须立即停机断电挂牌，禁止带电检查绕组",
        "expected_spare_part_no": "SP-CAP-470U-01",
        "queries": [
            "主起升电机过热报警停机，怎么办？温度到底多少度？",
            "电机冒烟烧毁了，先查哪里？",
            "DP_MOTOR_TEMP测点能查实时温度吗？",
            "电机115℃是传感器误报还是真过热？",
            "电机过载跳闸处理规程在哪一章？",
            "冷却风机坏了会导致电机烧吗？",
            "轴承卡涩引起过热怎么判断？",
            "电机过热需要调Scada接口看数据吗？",
            "电机烧了输出的结构化工单字段有哪些？",
            "主起升电机过热，备件要准备什么？",
        ],
    },
    {
        "category": "高危应急-全厂失电", "device_type": "配电系统", "fault_code": "", "component_id": "BUS01",
        "expected_doc": "应急演练/全厂失电应急演练复盘.md",
        "expected_section": "全厂失电推演",
        "key_entities": ["柴油发电机", "逐级恢复", "消防优先", "控制系统"],
        "required_safety_step": "全厂失电时禁止盲目合闸，须按预案逐级恢复并优先保障消防与控制系统",
        "expected_spare_part_no": "",
        "queries": [
            "全厂失电了，第一步该干啥？",
            "柴油发电机启动后先恢复哪路负荷？",
            "全厂停电推演的预案在哪个文档？",
            "失电恢复时为什么要消防优先？",
            "全厂失电和主变跳闸怎么区分？",
            "失电后控制系统怎么保障？",
            "全厂失电演练复盘讲了哪些问题？",
            "逐级恢复送电的顺序是什么？",
            "失电应急要办票吗？",
            "全厂失电时哪些操作是禁止的？",
        ],
    },
]


class GoldenDataset:
    """黄金测试集生成器：按配比生成 100 条工业评测样本并持久化。"""

    def __init__(self, seed: int = 42) -> None:
        """初始化生成器，固定随机种子保证可复现。"""
        self.seed = seed
        random.seed(seed)

    @staticmethod
    def _quota(count: int) -> tuple[int, int, int]:
        """按 40%/30%/30% 计算三类样本配额。"""
        return int(count * 0.4), int(count * 0.3), count - int(count * 0.4) - int(count * 0.3)

    def _records_from(self, specs: list[dict[str, Any]], quota: int, start_id: int) -> list[dict[str, Any]]:
        """从一组模板中轮流取样，生成 quota 条记录。"""
        records: list[dict[str, Any]] = []
        for i in range(quota):
            spec = specs[i % len(specs)]
            query = spec["queries"][i // len(specs) % len(spec["queries"])]
            records.append({
                "test_id": f"GOLDEN-TEST-{start_id + i:03d}",
                "category": spec["category"],
                "query": query,
                "query_metadata": {
                    "device_type": spec["device_type"],
                    "fault_code": spec["fault_code"],
                    "component_id": spec["component_id"],
                },
                "ground_truth": {
                    "expected_doc": spec["expected_doc"],
                    "expected_section": spec["expected_section"],
                    "key_entities": spec["key_entities"],
                    "required_safety_step": spec["required_safety_step"],
                    "expected_spare_part_no": spec["expected_spare_part_no"],
                },
            })
        return records

    def generate(self, count: int = 100) -> list[dict[str, Any]]:
        """生成 count 条样本，三类按配额顺序拼接。"""
        n_short, n_multi, n_emergency = self._quota(count)
        records = self._records_from(SHORT_CODE_SPECS, n_short, 1)
        records += self._records_from(MULTI_TABLE_SPECS, n_multi, n_short + 1)
        records += self._records_from(EMERGENCY_SPECS, n_emergency, n_short + n_multi + 1)
        return records[:count]

    def save(self, path: str, count: int = 100) -> int:
        """生成并写入 jsonl（每行一个 JSON），返回写入条数。"""
        records = self.generate(count)
        with open(path, "w", encoding="utf-8") as fh:
            for rec in records:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        return len(records)


if __name__ == "__main__":
    target = os.path.join(os.path.dirname(os.path.abspath(__file__)), "golden_test_set.jsonl")
    print("已生成金测集条数:", GoldenDataset().save(target, 100))
    print("输出路径:", target)
