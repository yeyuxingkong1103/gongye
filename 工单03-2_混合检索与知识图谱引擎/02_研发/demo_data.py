#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
=============================================================================
模块用途：工单03-2 演示知识库数据层。
提供故障案例 Chunk、故障码/元器件字典、Neo4j 风格三元组（教学替身）。
作者：工业设备故障智能诊断与工单管理Agent 项目组
日期：2026-11-27
重要声明：本模块是【教学演示数据】，不伪装真实 LLM / 向量数据库 / Neo4j。
真实环境请用 03-1 产出的 chunks_sample.json 与生产向量库替换本层。
=============================================================================
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Chunk:
    """知识块：向量检索与 BM25 检索的最小单位。"""
    chunk_id: str
    title: str
    content: str
    doc: str
    section: str
    category: str = "电气故障"
    fault_codes: list[str] = field(default_factory=list)
    components: list[str] = field(default_factory=list)
    spares: list[str] = field(default_factory=list)

    def searchable_text(self) -> str:
        """拼接标题、正文、代码、元器件、备件，作为检索输入文本。"""
        parts = [self.title, self.content, self.doc, self.section,
                 " ".join(self.fault_codes), " ".join(self.components),
                 " ".join(self.spares)]
        return " ".join(parts)


def _c(cid: str, title: str, content: str, doc: str, section: str,
       **kw: Any) -> Chunk:
    """Chunk 构造语法糖，减少样板代码。"""
    return Chunk(chunk_id=cid, title=title, content=content,
                 doc=doc, section=section, **kw)


class KnowledgeBase:
    """演示知识库：集中管理 Chunk 与 Neo4j 三元组，供各检索模块共享。"""

    def __init__(self) -> None:
        self.chunks: list[Chunk] = self._build_chunks()
        self.triples: list[tuple[str, str, str]] = self._build_triples()
        self._by_id = {c.chunk_id: c for c in self.chunks}

    # ------------------------------------------------------------------
    def get_chunk(self, chunk_id: str) -> Chunk | None:
        """按 chunk_id 精确取回知识块。"""
        return self._by_id.get(chunk_id)

    # ------------------------------------------------------------------
    @staticmethod
    def _build_chunks() -> list[Chunk]:
        """构造 32 条工业故障/安全知识块（教学演示数据）。"""
        faq = "故障库/50个故障案例库.md"
        safe = "安全规程/电气安全红线十条.md"
        parts = "备件库/备件库存表.md"
        return [
            _c("C-ERR04", "汇川变频器ERR04过流故障处理",
               "主起升汇川HD1000变频器跳红灯报ERR04，多为IGBT模块过流或电机堵转；"
               "先断电验电，检查电机电缆绝缘与霍尔传感器，必要时更换IGBT模块。",
               faq, "案例-ERR04", category="变频器故障",
               fault_codes=["ERR04"], components=["IGBT模块", "霍尔传感器"],
               spares=["HD1000-IGBT", "HALL-50A"]),
            _c("C-ERR02", "汇川变频器ERR02过压故障处理",
               "变频器报ERR02为直流母线过压，常见于减速过快或制动电阻开路；"
               "检查制动电阻阻值与接线，延长减速时间。",
               faq, "案例-ERR02", category="变频器故障",
               fault_codes=["ERR02"], components=["制动电阻"],
               spares=["BR-100R"]),
            _c("C-ERR01", "变频器ERR01加速过流",
               "加速过程中过流，检查加速时间设置与电机堵转、电缆短路。",
               faq, "案例-ERR01", fault_codes=["ERR01"],
               components=["IGBT模块"], spares=["HD1000-IGBT"]),
            _c("C-ERR05", "变频器ERR05减速过流",
               "减速过流多因制动电阻容量不足或制动管损坏。",
               faq, "案例-ERR05", fault_codes=["ERR05"],
               components=["制动电阻"], spares=["BR-100R"]),
            _c("C-ERR07", "变频器ERR07电机过热",
               "电机热保护动作，检查负载、散热与热继电器整定值。",
               faq, "案例-ERR07", fault_codes=["ERR07"],
               components=["热继电器"], spares=["JR36-20"]),
            _c("C-ERR09", "变频器ERR09散热器过热",
               "散热器温度过高，检查冷却风扇与风道积尘。",
               faq, "案例-ERR09", fault_codes=["ERR09"],
               components=["冷却风扇"], spares=["FAN-12038"]),
            _c("C-ERR12", "变频器ERR12输入缺相",
               "输入侧缺相，检查三相电源与断路器QF2进线。",
               faq, "案例-ERR12", fault_codes=["ERR12"],
               components=["QF2"], spares=["QF2-3P"]),
            _c("C-ERR13", "变频器ERR13输出缺相",
               "输出侧缺相，检查电机电缆与接触器KM1主触头。",
               faq, "案例-ERR13", fault_codes=["ERR13"],
               components=["KM1"], spares=["KM1-AC220"]),
            _c("C-KM1", "交流接触器KM1主触头烧蚀/线圈异常",
               "接触器打火吸不上，主触头烧蚀氧化或线圈电压不足；"
               "更换KM1接触器并紧固接线端子。",
               faq, "案例-KM1", fault_codes=["KM1"],
               components=["KM1", "交流接触器"], spares=["KM1-AC220"]),
            _c("C-KM2", "接触器KM2线圈烧毁",
               "线圈烧毁导致接触器不吸合，测量线圈电阻后更换。",
               faq, "案例-KM2", fault_codes=["KM2"],
               components=["KM2"], spares=["KM2-AC220"]),
            _c("C-QF2", "断路器QF2跳闸",
               "QF2跳闸因短路或过载，先排除故障再复位，禁止强行合闸。",
               faq, "案例-QF2", fault_codes=["QF2"],
               components=["QF2"], spares=["QF2-3P"]),
            _c("C-BF", "PROFINET现场总线BF红灯通信中断",
               "PLC从站红灯闪烁掉线报BF，检查网线、站地址与GWSD文件；"
               "从站掉线后主站会报BF红灯。",
               faq, "案例-BF", fault_codes=["BF"],
               components=["PROFINET", "PLC"], spares=["PN-CABLE"]),
            _c("C-QUEXIANG", "三相异步电动机缺相运行",
               "电机哼哼不转且发烫为缺相运行，检查接触器一相触头与热继电器；"
               "立即停机防止绕组烧毁。",
               faq, "案例-缺相", fault_codes=["ERR13"],
               components=["热继电器", "KM1"], spares=["JR36-20"]),
            _c("C-DIANLIU", "三相电流不平衡",
               "电源电压不平衡叠加端子松动发热氧化，紧固端子并测量三相电压。",
               faq, "案例-三相不平衡", components=["端子排"], spares=[]),
            _c("C-BEARING", "电机轴承温度过高",
               "补脂过量超过轴承腔2/3叠加联轴器不对中，重新校正并适量补脂。",
               faq, "案例-轴承过热", components=["轴承", "联轴器"],
               spares=["6205-2RS"]),
            _c("C-VIB", "电机振动超标",
               "地脚螺栓松动叠加轴承磨损，引起1倍频与轴承特征频率振动。",
               faq, "案例-振动", components=["地脚螺栓", "轴承"],
               spares=["6205-2RS"]),
            _c("C-TRIP", "电机启动即跳闸",
               "接线盒密封失效进水受潮导致绕组相间短路，测量绝缘后烘干或换电机。",
               faq, "案例-跳闸", components=["接线盒"], spares=["MOTOR-4KW"]),
            _c("C-LOTO", "电气维修停电挂牌上锁LOTO规程",
               "检修前必须停电、验电、放电、挂牌上锁，确认无压后方可作业。",
               safe, "红线-01", category="安全规程", spares=[]),
            _c("C-SAFE2", "带电作业禁令与验电顺序",
               "严禁带电检修；验电须使用合格验电器，先低压后高压。",
               safe, "红线-02", category="安全规程", spares=[]),
            _c("C-SAFE3", "IGBT模块更换安全要求",
               "更换IGBT模块需断电放电，等待母线电压降至安全值。",
               safe, "红线-03", category="安全规程",
               components=["IGBT模块"], spares=["HD1000-IGBT"]),
            _c("C-IGBT", "IGBT模块更换作业指导",
               "IGBT模块拆装注意静电防护，涂抹导热硅脂并均匀紧固。",
               "作业指导/变频器检修.md", "IGBT更换",
               components=["IGBT模块"], spares=["HD1000-IGBT"]),
            _c("C-HALL", "霍尔传感器更换与标定",
               "霍尔传感器安装气隙需符合规格，更换后做零点标定。",
               "作业指导/变频器检修.md", "HALL更换",
               components=["霍尔传感器"], spares=["HALL-50A"]),
            _c("C-BRAKE", "制动电阻选型与检查",
               "制动电阻阻值与功率需匹配变频器容量，测量开路电压。",
               "作业指导/变频器检修.md", "制动电阻",
               components=["制动电阻"], spares=["BR-100R"]),
            _c("C-RELAY", "热继电器整定方法",
               "热继电器整定电流按电机额定电流的1.05~1.2倍设置。",
               "作业指导/电机检修.md", "热继整定",
               components=["热继电器"], spares=["JR36-20"]),
            _c("C-PN", "PROFINET从站诊断步骤",
               "检查网线水晶头、站地址拨码与设备名称，重新下载组态。",
               "作业指导/网络诊断.md", "PN诊断",
               components=["PROFINET"], spares=["PN-CABLE"]),
            _c("C-SPARE", "常用备件库存表",
               "HD1000-IGBT、HALL-50A、BR-100R、KM1-AC220、QF2-3P、JR36-20常备。",
               parts, "库存总表", category="备件", spares=[
                   "HD1000-IGBT", "HALL-50A", "BR-100R", "KM1-AC220",
                   "QF2-3P", "JR36-20"]),
            _c("C-ERR-GEN", "变频器跳红灯通用排查",
               "变频器跳红灯先读故障代码，再对照故障代码表定位模块。",
               faq, "通用排查", fault_codes=["ERR04", "ERR02", "ERR09"]),
            _c("C-HDMI", "HDMI接口无输出",
               "HDMI接口无输出检查显示器输入源与线缆，属非故障类咨询。",
               faq, "案例-HDMI", category="其他"),
            _c("C-CABLE", "电机电缆绝缘测试",
               "用兆欧表测相间与对地绝缘，低于0.5MΩ需更换电缆。",
               "作业指导/电机检修.md", "绝缘测试",
               components=["电机电缆"], spares=["CABLE-4X4"]),
            _c("C-FAN", "冷却风扇更换作业指导",
               "风扇叶片变形或轴承异响时更换，注意风道方向。",
               "作业指导/变频器检修.md", "风扇更换",
               components=["冷却风扇"], spares=["FAN-12038"]),
            _c("C-PLC", "PLC从站掉线 Causes",
               "PLC从站掉线检查供电、终端电阻与总线长度。",
               "作业指导/网络诊断.md", "PLC掉线",
               components=["PLC"], spares=[]),
            _c("C-EARTH", "接地与屏蔽检查",
               "变频器接地电阻应小于4Ω，信号线屏蔽层单端接地。",
               safe, "红线-04", category="安全规程", spares=[]),
        ]

    # ------------------------------------------------------------------
    @staticmethod
    def _build_triples() -> list[tuple[str, str, str]]:
        """构造 Neo4j 风格三元组（头实体, 关系, 尾实体）。"""
        return [
            ("ERR04", "属于故障码", "汇川HD1000变频器"),
            ("ERR04", "根因", "IGBT模块过流"),
            ("ERR04", "根因", "电机堵转"),
            ("IGBT模块过流", "维修措施", "检查更换IGBT模块"),
            ("检查更换IGBT模块", "需要备件", "HD1000-IGBT"),
            ("检查更换IGBT模块", "需要备件", "HALL-50A"),
            ("汇川HD1000变频器", "安全制度", "LOTO停电挂牌上锁"),
            ("ERR02", "根因", "直流母线过压"),
            ("直流母线过压", "维修措施", "检查制动电阻"),
            ("检查制动电阻", "需要备件", "BR-100R"),
            ("KM1", "根因", "主触头烧蚀"),
            ("主触头烧蚀", "维修措施", "更换KM1接触器"),
            ("更换KM1接触器", "需要备件", "KM1-AC220"),
            ("BF", "根因", "PROFINET从站掉线"),
            ("PROFINET从站掉线", "维修措施", "检查网线站地址"),
            ("缺相", "根因", "接触器一相触点烧蚀"),
            ("接触器一相触点烧蚀", "维修措施", "更换热继电器整定"),
            ("更换热继电器整定", "需要备件", "JR36-20"),
            ("QF2", "根因", "过载短路"),
            ("过载短路", "维修措施", "排除故障后复位QF2"),
            ("排除故障后复位QF2", "需要备件", "QF2-3P"),
        ]
