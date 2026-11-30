#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：工单01 工业黑话 ↔ 规范术语 ↔ 故障代码/元器件 映射词典 V1.0。
基于《50个故障案例库.md》与一线报修习惯构建（工单原文第 10 页要求 ≥30 组）。

作者：工业设备故障智能诊断与工单管理Agent 项目组（教学演示）
日期：2026-11-27
数据来源：前 4 组来自工单原文示例；其余为教学演示映射（依据电气工程常识构造），
         案例编号与代码取值须由现场《50个故障案例库.md》校准，禁止当作真实台账。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class SlangEntry:
    """一组黑话映射记录。

    Attributes:
        slang: 车间口语/黑话。
        standard: 规范电气工程术语。
        code: 关联故障代码或元器件代号（UNKNOWN 表示待现场确认）。
        component: 关联部件/测点。
        source: 来源标记（工单原文示例 / 教学演示映射，待现场校准）。
    """

    slang: str
    standard: str
    code: str
    component: str
    source: str = "教学演示映射，待现场校准"


class SlangDictionary:
    """黑话映射词典 V1.0（≥30 组）。

    职责：
    1. 内置 35 组映射（含工单原文给出的 4 组原文示例）；
    2. 支持口语→术语精确/模糊查找、按故障代码反查、JSON 导出；
    3. 对所有非原文条目显式标注"待现场校准"。
    """

    def __init__(self) -> None:
        """构造 35 组映射条目。"""
        self.entries: list[SlangEntry] = []
        # —— 工单原文第 10 页给出的 4 组标准示例 ——
        self._add("接变频器跳红灯报04", "变频器加速运行过电流故障", "ERR04", "IGBT 模块", "工单原文示例")
        self._add("接触器打火吸不上", "交流接触器主触头烧蚀/线圈欠压", "KM1", "辅助触点", "工单原文示例")
        self._add("电机嗡嗡不转自发烫", "三相异步电动机缺相运行", "缺相断相", "热继电器", "工单原文示例")
        self._add("PLC从站灯闪掉线", "PROFINET 现场总线通信中断", "BF红灯", "屏蔽层接触", "工单原文示例")
        # —— 教学演示映射（待现场校准）——
        self._add("母线电压掉到600", "直流母线欠压", "DP_INVERTER_01_DC_VOLT", "变频器直流母线")
        self._add("合闸就跳闸", "断路器过载/短路保护动作", "QF2", "塑壳断路器")
        self._add("开关啪一声冒烟", "断路器灭弧室烧损", "QF2", "灭弧栅")
        self._add("热继电器跳了", "电动机过载保护动作", "FR1", "热继电器")
        self._add("保险丝熔断", "熔断器熔体熔断", "SP-INV-FUSE-01", "快速熔断器")
        self._add("电机轴承咯噔响", "滚动轴承磨损/保持架损坏", "UNKNOWN", "电机轴承 6205")
        self._add("变频器报过热", "IGBT 模块散热不良/冷却风扇故障", "ERR09（UNKNOWN，待现场确认）", "温度传感器")
        self._add("编码器丢脉冲", "增量编码器信号丢失/屏蔽接地不良", "ENC1", "编码器")
        self._add("伺服飞车", "速度环反馈极性错误/参数漂移", "UNKNOWN", "伺服驱动器")
        self._add("液压站压力上不去", "液压泵内泄/溢流阀卡滞", "UNKNOWN", "溢流阀")
        self._add("油缸爬行", "液压缸低速爬行/空气混入", "UNKNOWN", "液压缸")
        self._add("电磁阀嗒嗒响不动作", "电磁阀线圈欠压/阀芯卡滞", "YV1", "电磁阀")
        self._add("限位开关不到位", "行程开关滚轮磨损/安装偏移", "SQ1", "限位开关")
        self._add("接地保护跳闸", "漏电保护器动作/绝缘下降", "RCD", "漏电断路器")
        self._add("绝缘摇不上去", "电缆对地绝缘电阻低于 5MΩ", "UNKNOWN", "摇表测量")
        self._add("控制电源没电", "24V 直流控制电源故障", "PS1", "开关电源")
        self._add("放炮一声", "电容器击穿爆裂/短路", "UNKNOWN", "补偿电容")
        self._add("电容鼓包", "电解电容失效", "UNKNOWN", "滤波电容")
        self._add("铜排发黑打火", "母排连接处接触不良过热", "UNKNOWN", "母排")
        self._add("端子烧糊了", "接线端子松动过热", "UNKNOWN", "端子排")
        self._add("PLC心跳灯停了", "PLC CPU 故障/看门狗超时", "UNKNOWN", "CPU 模块")
        self._add("通讯丢包", "现场总线干扰/终端电阻缺失", "BF红灯", "PROFINET 总线")
        self._add("触摸屏死机", "HMI 运行内存溢出/程序异常", "UNKNOWN", "HMI 触摸屏")
        self._add("起重机溜钩", "制动器制动力矩不足", "UNKNOWN", "起升制动器")
        self._add("钢丝绳跳槽", "滑轮绳槽磨损/排绳不齐", "UNKNOWN", "钢丝绳")
        self._add("风机嗡嗡风量小", "风机叶轮积尘/轴承损坏", "UNKNOWN", "冷却风机")
        self._add("油温高得吓人", "润滑系统冷却失效", "UNKNOWN", "温度传感器")
        self._add("全厂黑了", "全厂失电（Level-1 紧急）", "LEVEL1", "主进线断路器")
        self._add("软启动爬坡失败", "软启动器斜坡启动超时", "UNKNOWN", "软启动器")
        self._add("相序反了", "电源相序错误/电机反转", "UNKNOWN", "相序继电器")
        self._add("仪表跳数", "传感器信号干扰/接地不良", "UNKNOWN", "仪表采集回路")

    def _add(self, slang: str, standard: str, code: str, component: str,
             source: str = "教学演示映射，待现场校准") -> None:
        """内部构造条目（私有方法，避免外部绕过来源标注）。"""
        self.entries.append(SlangEntry(slang, standard, code, component, source))

    def lookup(self, slang: str) -> SlangEntry | None:
        """按黑话精确查找映射；未命中返回 None（不编造结果）。"""
        for entry in self.entries:
            if entry.slang == slang:
                return entry
        return None

    def search(self, keyword: str) -> list[SlangEntry]:
        """按关键词在黑话/术语/代码中做包含匹配（大小写不敏感）。"""
        kw = keyword.lower()
        return [e for e in self.entries
                if kw in e.slang.lower() or kw in e.standard.lower() or kw in e.code.lower()]

    def by_code(self, code: str) -> list[SlangEntry]:
        """按关联代码/元器件反查全部黑话（如 ERR04）。"""
        return [e for e in self.entries if e.code.lower() == code.lower()]

    def count(self) -> int:
        """返回词典条目总数（应 ≥30）。"""
        return len(self.entries)

    def export_json(self) -> list[dict[str, str]]:
        """导出 JSON 可序列化结构，用于《工业黑话与规范术语映射词典 V1.0》。"""
        return [e.__dict__.copy() for e in self.entries]


def _demo() -> None:
    """命令行演示：打印词典规模与 ERR04 反查结果。"""
    d = SlangDictionary()
    print(f"工单01 · 黑话映射词典 V1.0 共 {d.count()} 组（要求 ≥30）")
    print("-" * 76)
    for e in d.by_code("ERR04"):
        print(f"{e.slang} → {e.standard} → {e.code} / {e.component} [{e.source}]")
    print("-" * 76)
    hit = d.lookup("接触器打火吸不上")
    print("精确命中：", hit.standard if hit else "UNKNOWN（未收录，禁止编造）")


if __name__ == "__main__":
    _demo()
