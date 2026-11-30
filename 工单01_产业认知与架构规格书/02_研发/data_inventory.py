#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：工单01 静态知识资产盘点工具。
对 lian-automation/Electrical-Equipment-Maintenance-System 仓库的
8 大目录 17+ 份核心文档建模，并输出每份文档的"工程探查与处理要求"
（向量库 / 图谱 / Agent / 接口 Mock 四类下游）。

作者：工业设备故障智能诊断与工单管理Agent 项目组（教学演示）
日期：2026-11-27
数据来源：工单原文第 5–7 页仓库目录树与探查要求表。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class Asset:
    """单份资产文档的记录。

    Attributes:
        directory: 所属目录（8 大目录之一）。
        filename: 文件名（与仓库一致）。
        data_feature: 文件格式与数据特征。
        role: 对应母胎产品功能角色。
        requirements: 工程探查与处理要求列表（向量库/图谱/Agent）。
    """

    directory: str
    filename: str
    data_feature: str
    role: str
    requirements: list[str] = field(default_factory=list)


class DataInventory:
    """8 大目录 17+ 份文档资产盘点器。

    职责：
    1. 内置工单原文要求的资产清单与每类目录的差异化处理要求；
    2. 支持按目录查询、总量统计、下游处理流水线生成；
    3. 显式标注仓库中未列出的文档（UNKNOWN），禁止编造文件。
    """

    def __init__(self) -> None:
        """按工单原文第 5 页目录树构造 17 份核心资产记录。"""
        self.assets: list[Asset] = []

        # ① 制度文件：强规则文本，必须作为 System Prompt 安全锚点
        for name in ["电气安全红线十条.md", "电气设备管理制度汇编.md"]:
            self.add(Asset("制度文件", name, "Markdown 强规则条款，含 LOTO 操作红线",
                           "安全防护置顶注入（模块三安全首置要求）", [
                               "强制规则提取：解析所有'严禁/必须断电'规则",
                               "Prompt 防御锚定：作为 System Prompt 的'安全核心宪法'",
                               "分块策略：按单个'故障案例'颗粒度切分，保留完整排障逻辑链",
                           ]))

        # ② 故障库：RAG 少样本与图谱五元组的核心语料
        self.add(Asset("故障库", "50个故障案例库.md", "结构化/半结构化案例：现象-原因-排障路径-处置措施-更换备件",
                       "RAG 少样本(Few-Shot)与黄金测试集(Golden QA)", [
                           "知识抽取：提取'故障现象-报警代码-根因-处理方案-备件'五元组，导入 Neo4j",
                           "黑话提炼：抽取车间一线口语与规范术语对照",
                           "分块策略：按单个案例颗粒度切分，保留完整排障逻辑链",
                       ]))

        # ③ 点检标准：阈值列是 Scada 实时校验的规则字典
        for name in ["日点检表.md", "周点检表.md"]:
            self.add(Asset("点检标准", name, "矩阵型表格：检查部位/点检项目/标准阈值（温度≤65℃、振动≤2.8mm/s）",
                           "SCADA 阈值比对与早期预警基准", [
                               "Markdown 表格原样入库，严禁被无序切碎",
                               "阈值提取：抽取测点正常/预警/报警数值区间，作为 Agent 调用 Scada-LTS 后的规则校验字典",
                           ]))

        # ④ 备件管理：27 项标准物料清单，作为 Mock ERP 底座
        self.add(Asset("备件管理", "备件安全库存表.md", "表格：物料编码/规格型号/额定安全库存/适用设备系列（27 项）",
                       "ERP 备件预占联动与选型匹配", [
                           "结构化物料对齐：探查并建立备件物料编码↔适用故障代码的映射",
                           "Mock ERP 底座：将该表转为 JSON/SQL 格式，作为调用备件库存接口的本地仿真数据",
                       ]))

        # ⑤ 台账与票样：工单 6 大要素契约与设备拓扑来源
        ledger_files = ["作业票与操作票票样.md", "点检记录台账示例.md", "设备台账示例.md", "MTTR与MTBF月度统计示例.md"]
        for name in ledger_files:
            self.add(Asset("台账与票样", name, "生产票样模板、设备主数据台账、指标统计数据",
                           "工单生成 Schema 定义与 ROI 验证数据", [
                               "标准工单契约对齐：解析法定必填字段，确定工单 JSON 6 大要素边界",
                               "设备拓扑构建：提取基地-产线-设备-部件层级关系，构建知识图谱空间拓扑",
                           ]))

        # ⑥ 应急演练：推演图谱与处置等级判定
        drill_files = ["演练复盘报告样例1-电机烧毁.md", "演练复盘报告样例2-PLC掉站.md",
                       "演练复盘报告样例3-全厂失电桌面推演.md", "电机烧毁应急演练方案.md", "电气设备应急预案.md"]
        for name in drill_files:
            self.add(Asset("应急演练", name, "真实推演长文本，含复杂跨系统故障、多团队协同与复盘要点",
                           "高危长尾故障推理链与降级兜底预案", [
                               "推演图谱构建：提取多设备级联故障的因果关联链",
                               "处置等级判定：全厂失电 = Level-1 紧急，自动触发低置信度/紧急工单转总工",
                           ]))

        # ⑦ 保养计划：工时定额基准
        self.add(Asset("保养计划", "年度保养计划.md", "周期性维保项目、工时定额、所需工具清单",
                       "工时预估与预防性维护联动", [
                           "提取标准工时定额标准，作为诊断 Agent 预测'预计工时'时的基准锚点",
                       ]))

        # ⑧ 培训材料：分步引导可解释性
        self.add(Asset("培训材料", "新员工电气安全培训大纲.md", "基础概念、排放流程指引、仪表使用（万用表/摇表）规范",
                       "初级技术员分步引导 Prompt 增强", [
                           "增强分步维修步骤的'操作可解释性'，确保新员工能看懂分步引导",
                       ]))

    def add(self, asset: Asset) -> None:
        """追加一条资产记录。

        Args:
            asset: Asset 实例。
        Raises:
            ValueError: 文件名为空时拒绝。
        """
        if not asset.filename.strip():
            raise ValueError("文件名不能为空")
        self.assets.append(asset)

    def by_directory(self, directory: str) -> list[Asset]:
        """按目录名筛选资产（精确匹配）。"""
        return [a for a in self.assets if a.directory == directory]

    def directories(self) -> list[str]:
        """返回全部目录名（保持工单原文顺序，去重）。"""
        return list(dict.fromkeys(a.directory for a in self.assets))

    def total_files(self) -> int:
        """返回资产文件总数（应为 17）。"""
        return len(self.assets)

    def total_directories(self) -> int:
        """返回资产目录总数（应为 8）。"""
        return len(self.directories())

    def processing_pipeline(self, directory: str) -> list[str]:
        """汇总某目录全部文档的处理要求（去重后返回）。"""
        reqs: list[str] = []
        for asset in self.by_directory(directory):
            for req in asset.requirements:
                if req not in reqs:
                    reqs.append(req)
        return reqs

    def to_json(self) -> dict[str, Any]:
        """导出盘点结果 JSON（含目录级汇总与 UNKNOWN 声明）。"""
        return {
            "repository": "lian-automation/Electrical-Equipment-Maintenance-System",
            "total_directories": len(self.directories()),
            "total_files": self.total_files(),
            "assets": [a.__dict__ for a in self.assets],
            "unknown_statement": "仓库中未列出的其他文件与实时数据：UNKNOWN（现场探查确认，禁止编造）",
        }


def _demo() -> None:
    """命令行演示：打印 8 大目录盘点摘要。"""
    inv = DataInventory()
    print("工单01 · 静态知识资产盘点（8 大目录）")
    print("-" * 80)
    for directory in inv.directories():
        items = inv.by_directory(directory)
        print(f"{directory:<10} {len(items)} 份：{', '.join(a.filename for a in items)}")
    print("-" * 80)
    print(f"合计：{inv.total_directories()} 个目录 / {inv.total_files()} 份核心文档")


if __name__ == "__main__":
    _demo()
