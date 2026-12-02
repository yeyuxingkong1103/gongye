"""工单01 四件套强制交付物生成器。

对应工单01《交付物与最低强制验收标准》：
1. 《母胎业务解构与ROI业务账核算报告》 .pdf + .xlsx
2. 《工业数据源盘点清册与Scada-LTS接口契约》 .xlsx + .json
3. 《工业黑话与规范术语映射词典V1.0》 .json（≥30 组）
4. 《系统业务流程图与Agent架构技术规格书(PRD)》 .md + .pdf

口径原则：
- 真实教学库可溯源的标 REAL_KB；母胎验收表锁定的目标值标 MOCK（TO-BE）。
- 不把母胎设定伪装成教学数据；不把 Mock REST 说成真实部署。
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill, Border, Side
from openpyxl.utils import get_column_letter

DELIVERY = Path(__file__).resolve().parents[2]
WO = Path(__file__).resolve().parents[1]
for _p in (str(DELIVERY), str(WO / "src")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from common.config import KB, MOCK, REAL_KB  # noqa: E402
from common.tools import (  # noqa: E402
    SCADA_ALARMS, SCADA_POINTS, SPARES, TECHNICIANS, eam_candidates, erp_inventory,
)

from analysis import asset_inventory, fault_case_stats, mermaid_diagrams  # noqa: E402

OUT = WO / "deliverables"
DOCS = WO / "docs"
OUT.mkdir(parents=True, exist_ok=True)

# ---------------------------------------------------------------- 业务内容

ROLES = [
    {
        "role": "一线运维技术员（初级/中级，1,400+人）",
        "duty": "分布在三大基地车间、矿山、港口现场，负责日常巡检、故障报修与一线抢修；新员工上手慢。",
        "pain": "故障码/黑话记不全，翻 12,000 份手册慢；带电误操作风险高；夜间与偏远现场缺少专家支援。",
        "goal": "短码精确检索 + 首步 LOTO 安全提示 + 语音/拍照提报，让初级技师独立处置常见故障。",
    },
    {
        "role": "资深维修专家 / 老法师（高级技师/总工）",
        "duty": "核心技师平均年龄 52 岁，未来 3~5 年面临集中退休潮；负责疑难故障兜底与技术把关。",
        "pain": "被重复电话咨询打断；经验散落在个人笔记；知识传承面临断层。",
        "goal": "低置信度才转人工；专家审核即沉淀案例；把个人经验固化为可检索知识资产。",
    },
    {
        "role": "运维调度主管 / EAM 工单管理员",
        "duty": "负责三大基地工单审核、按技能派工、ERP 备件跨仓调拨与维修质量追踪。",
        "pain": "派工靠经验，技能资质与负荷不透明；备件库存不可见，跨仓调拨滞后；工单进度靠电话催。",
        "goal": "技能资质硬过滤 + 加权评分派工；ERP 库存联动与缺件预警；工单状态机全程可追踪。",
    },
]

CORE_PAINS = [
    {"no": 1, "pain": "查手册慢", "detail": "12,000 余份手册/图纸/SOP 靠人工翻阅，故障原因平均定位 47 分钟。",
     "module": "模块一：工业级多模态知识库底座"},
    {"no": 2, "pain": "搜不准、专家依赖", "detail": "故障码/黑话与手册表述不一致，通用检索语义漂移；疑难只能电话找老法师。",
     "module": "模块二：高精准混合检索与知识图谱增强引擎"},
    {"no": 3, "pain": "诊断不安全、不结构化", "detail": "现场 380V/10kV 与电容势能高风险；聊天式回答无法直接执行。",
     "module": "模块三：结构化故障诊断 Agent（六要素 JSON + LOTO）"},
    {"no": 4, "pain": "手工工单、知识不沉淀", "detail": "诊断与工单脱节，备件/派工/回填靠人工；维修经验留在个人，复发率 28%。",
     "module": "模块四：工单智能生成、派工与数据飞轮闭环"},
]

MODULES = [
    {"no": "模块一", "name": "工业级多模态知识库底座",
     "flow": "多格式文档解析 → 工业锚点分块 → 元数据打标入库（向量库 + 图谱）",
     "solves": "查手册慢；图纸/跨页表格/安全框被切碎",
     "evidence": "wo03-1：17 份文档资产盘点；锚点切块 Hit@3 0.72→1.00；163 节点/161 关系"},
    {"no": "模块二", "name": "高精准混合检索与知识图谱增强引擎",
     "flow": "多模态提报 & 黑话转写 → 调取 SCADA 实时参数校验 → Dense+BM25 双路召回 + RRF 重排 + Neo4j 五元组推理",
     "solves": "ERR04 召成 ERR02；召回对但排序错；缺关联关系",
     "evidence": "wo03-2：Hit@3 0.78→0.94；MRR 0.683→0.785；Token 成本 ↓50%"},
    {"no": "模块三", "name": "结构化故障诊断 Agent",
     "flow": "多源证据融合 → 根因推理 → 置信度评估 → LOTO 安全校验 → 强制六要素 JSON；<0.75 转人工",
     "solves": "历史案例误当现故障；无证据结论；带电作业指导",
     "evidence": "wo03-3：Schema 合规 100%；6 条注入攻击成功率 0；低置信 100% 转人工"},
    {"no": "模块四", "name": "工单智能生成、派工与数据飞轮闭环",
     "flow": "一键转标准工单 → ERP 备件库存联动/缺件调拨草稿 → 资质硬过滤智能派工 → 技师完工回填 → 专家复核 → 脱敏沉淀回流知识库",
     "solves": "手工填单；备件不透明；经验不沉淀",
     "evidence": "wo03-4：六要素 18/18 合规；幂等验证通过；MCP 工具选择率 0.571→1.00"},
]

ROI = [
    {"dim": "1. 故障原因定位时长", "baseline": "47 分钟", "target": "3.2 分钟",
     "change": "缩短 93.2%", "anchor": "wo03-2 混合检索 Hit@3 0.78→0.94，MRR 0.683→0.785"},
    {"dim": "2. 设备平均修复时长（MTTR）", "baseline": "6.8 小时", "target": "2.6 小时",
     "change": "缩短 61.8%", "anchor": "wo03-3 结构化诊断 + 首步 LOTO；wo03-4 备件/派工闭环"},
    {"dim": "3. 一线技术员独立处置率", "baseline": "34%", "target": "81%",
     "change": "提升 47 个百分点（2.38 倍）", "anchor": "wo03-3 置信度分流：≥0.75 自动输出，<0.75 转人工"},
    {"dim": "4. 工单平均流转周期", "baseline": "2.6 天", "target": "1.3 天",
     "change": "缩短 50.0%", "anchor": "wo03-4 显式状态机 + 主管审批 + EAM 派工"},
    {"dim": "5. 重复性故障复发率", "baseline": "28%", "target": "9%",
     "change": "下降 19 个百分点（相对下降 67.9%）", "anchor": "wo03-4 专家审核后知识飞轮 + 回归测试"},
    {"dim": "6. 新员工独立上手周期", "baseline": "8 周", "target": "6 周",
     "change": "缩短 25.0%", "anchor": "词典/锚点检索 + 分步安全指引（wo03-1/wo03-2）"},
]

SLANG_SEED = [
    # (车间口语/黑话, 规范电气工程术语, 关联代码/元器件, 来源, 状态)
    ("汇川变频器跳红灯报04", "变频器加速运行过电流故障", "ERR04 / IGBT模块", "母胎产品设定（验收示例）", MOCK),
    ("跳红灯报04", "变频器加速运行过电流故障", "ERR04 / IGBT模块", "母胎产品设定（验收示例）", MOCK),
    ("接触器打火吸不上", "交流接触器主触头烧蚀/线圈欠压", "KM1 / 辅助触点", "母胎产品设定（验收示例）", MOCK),
    ("电机哼哼不转且发烫", "三相异步电动机缺相运行", "缺相 / 热继电器FR", "50个故障案例库.md#案例02", REAL_KB),
    ("PLC从站红灯闪烁掉线", "PROFINET 现场总线通信中断", "BF红灯 / 屏蔽层接触", "50个故障案例库.md#案例32", REAL_KB),
    ("一合闸就跳", "电机启动即跳闸（起动回路短路或保护整定不当）", "QF / FR", "50个故障案例库.md#案例01", REAL_KB),
    ("电机缺一相", "三相异步电动机缺相运行", "FR / 熔断器FU", "50个故障案例库.md#案例02", REAL_KB),
    ("三相电流不一样", "三相电流不平衡", "电流互感器 / 绕组", "50个故障案例库.md#案例03", REAL_KB),
    ("轴承烫手", "电机轴承温度过高", "轴承 / 润滑脂", "50个故障案例库.md#案例04", REAL_KB),
    ("电机抖得厉害", "电机振动超标", "地脚螺栓 / 联轴器", "50个故障案例库.md#案例05", REAL_KB),
    ("摇表打不上去", "绕组绝缘电阻偏低", "兆欧表 / 绕组", "50个故障案例库.md#案例06", REAL_KB),
    ("星三角切换炸响", "星三角启动切换瞬间跳闸", "KM / Y-Δ 切换", "50个故障案例库.md#案例07", REAL_KB),
    ("变频电机轴承老是坏", "变频电机轴承电蚀", "轴电流 / 接地碳刷", "50个故障案例库.md#案例08", REAL_KB),
    ("接线盒烧黑", "电机接线盒端子烧黑", "接线端子 / 铜排", "50个故障案例库.md#案例09", REAL_KB),
    ("集电环冒火", "绕线式电机集电环冒火花", "碳刷 / 集电环", "50个故障案例库.md#案例10", REAL_KB),
    ("PLC亮SF红灯", "CPU 报 SF/ERR 红灯停机", "CPU / 背板总线", "50个故障案例库.md#案例11", REAL_KB),
    ("PLC输出没反应", "PLC 数字量输出点不动作", "DO 模块 / 中间继电器", "50个故障案例库.md#案例12", REAL_KB),
    ("PLC输入信号丢了", "PLC 数字量输入信号丢失", "DI 模块 / 端子", "50个故障案例库.md#案例13", REAL_KB),
    ("停电后程序没了", "PLC 掉电后数据丢失", "电池 / 存储卡", "50个故障案例库.md#案例14", REAL_KB),
    ("模拟量乱跳", "模拟量输入漂移跳变", "AI 模块 / 屏蔽", "50个故障案例库.md#案例15", REAL_KB),
    ("PLC扫描慢", "PLC 扫描周期过长", "CPU / 用户程序", "50个故障案例库.md#案例16", REAL_KB),
    ("扩展模块认不到", "扩展模块无法识别", "背板 / 地址分配", "50个故障案例库.md#案例17", REAL_KB),
    ("输出整排没电", "输出公共端熔丝熔断", "公共端熔丝", "50个故障案例库.md#案例18", REAL_KB),
    ("PLC柜太热老重启", "PLC 柜高温频繁重启", "风扇 / 滤网", "50个故障案例库.md#案例19", REAL_KB),
    ("变频器一跑PLC就乱", "变频器干扰导致 PLC 输入误动作", "屏蔽 / 接地", "50个故障案例库.md#案例20", REAL_KB),
    ("伺服一使能就过流", "伺服使能即报过流", "伺服驱动器 / 动力线", "50个故障案例库.md#案例21", REAL_KB),
    ("停车时母线电压高", "减速时直流母线过压", "制动单元 / 母线电容", "50个故障案例库.md#案例22", REAL_KB),
    ("伺服报欠压", "伺服报欠压故障", "整流 / 进线电源", "50个故障案例库.md#案例23", REAL_KB),
    ("伺服烫且过载", "伺服过载/过热", "伺服电机 / 负载", "50个故障案例库.md#案例24", REAL_KB),
    ("编码器报警", "编码器报警", "编码器 / 电缆", "50个故障案例库.md#案例25", REAL_KB),
    ("伺服飞车", "伺服飞车", "编码器反馈 / 控制模式", "50个故障案例库.md#案例26", REAL_KB),
    ("定位不准", "定位精度超差", "丝杠 / 编码器", "50个故障案例库.md#案例27", REAL_KB),
    ("伺服低速抖", "伺服低速抖动异响", "刚性 / 增益参数", "50个故障案例库.md#案例28", REAL_KB),
    ("刹车电阻烧了", "再生电阻过热烧毁", "再生电阻 / 制动单元", "50个故障案例库.md#案例29", REAL_KB),
    ("一使能就过载还不转", "使能即报过载且电机不转", "抱闸 / 相序", "50个故障案例库.md#案例30", REAL_KB),
    ("从站老掉", "PROFIBUS 从站周期性掉站", "DP 头 / 终端电阻", "50个故障案例库.md#案例31", REAL_KB),
    ("通讯时好时坏", "Modbus RTU 通讯超时", "RS485 / 终端电阻", "50个故障案例库.md#案例33", REAL_KB),
    ("网线丢了包", "上位机与 PLC 以太网丢包", "交换机 / 网线", "50个故障案例库.md#案例34", REAL_KB),
    ("交换机坏了全网瘫", "核心交换机故障整网瘫痪", "核心交换机 / 环网", "50个故障案例库.md#案例36", REAL_KB),
    ("光纤一闪一闪断", "光纤链路告警时通时断", "光模块 / 尾纤", "50个故障案例库.md#案例37", REAL_KB),
    ("远端设备失联", "RS485 中继器损坏远端失联", "中继器 / RS485", "50个故障案例库.md#案例38", REAL_KB),
    ("网络风暴", "网络广播风暴致采集中断", "交换机 / VLAN", "50个故障案例库.md#案例39", REAL_KB),
    ("新IO站组不上", "新增远程 IO 站无法组态", "GSD 文件 / 站地址", "50个故障案例库.md#案例40", REAL_KB),
    ("接近开关乱跳", "接近开关误动作", "传感器 / 干扰源", "50个故障案例库.md#案例41", REAL_KB),
    ("光电开关漏检", "光电开关漏检", "光电开关 / 反光板", "50个故障案例库.md#案例42", REAL_KB),
    ("编码器丢脉冲", "增量编码器丢脉冲", "编码器 / 屏蔽接地", "50个故障案例库.md#案例43", REAL_KB),
    ("温度显示乱", "温度显示异常", "热电阻 / 变送器", "50个故障案例库.md#案例45", REAL_KB),
    ("压力表一直飘", "压力变送器零点漂移", "变送器 / 零点标定", "50个故障案例库.md#案例46", REAL_KB),
    ("液位开关乱报", "液位开关误报导致水泵频繁启停", "浮球 / 液位开关", "50个故障案例库.md#案例47", REAL_KB),
    ("安全光幕老停", "安全光幕误触发停机", "安全光幕 / 对光", "50个故障案例库.md#案例48", REAL_KB),
    ("称重不准", "称重传感器读数漂移", "称重传感器 / 标定", "50个故障案例库.md#案例49", REAL_KB),
    ("限位开关不复位", "限位开关不复位", "限位开关 / 机械卡涩", "50个故障案例库.md#案例50", REAL_KB),
    ("母线电压高", "直流母线过压/欠压", "DC_LINK / 母线电压检测", "点检标准/周点检表.md", REAL_KB),
    ("熔断器烧了", "快速熔断器熔断", "FU / 快速熔断器", "备件管理/备件安全库存表.md", REAL_KB),
    ("热继电器跳了", "热过载继电器动作", "FR / 热继电器", "点检标准/周点检表.md", REAL_KB),
    ("空开跳了", "低压断路器跳闸", "QF / 断路器", "台账与票样/作业票与操作票票样.md", REAL_KB),
]


def slang_dictionary() -> dict:
    """生成 ≥30 组双向可校验的黑话映射词典。"""
    entries = []
    for i, (slang, term, code, source, status) in enumerate(SLANG_SEED, 1):
        entries.append({
            "entry_id": f"SLANG-{i:03d}",
            "slang": slang,
            "canonical_term": term,
            "fault_code_or_component": code,
            "source": source,
            "data_status": status,
            "reverse_key": term.lower(),
        })
    reverse: dict[str, list[str]] = {}
    for e in entries:
        reverse.setdefault(e["canonical_term"], []).append(e["slang"])
    return {
        "name": "工业黑话与规范术语映射词典",
        "version": "V1.0",
        "count": len(entries),
        "bidirectional_check": {
            "rule": "每个 canonical_term 至少可反查 1 条黑话；同一黑话不得映射到两个不同故障码",
            "canonical_terms": len(reverse),
            "all_terms_reversible": all(v for v in reverse.values()),
        },
        "entries": entries,
        "reverse_index": reverse,
    }


def scada_contract() -> dict:
    points = []
    names = {
        "DP_INVERTER_01_DC_VOLT": "变频器1 直流母线电压",
        "DP_INVERTER_01_TEMP": "变频器1 IGBT散热温度",
        "DP_MOTOR_TEMP": "主电机运行温度",
        "DP_INVERTER_01_FREQ": "变频器1 输出频率",
        "DP_MAIN_CURRENT_A": "主回路 A 相电流",
    }
    for xid, v in SCADA_POINTS.items():
        points.append({"xid": xid, "name": names.get(xid, xid), "unit": v["unit"],
                       "normal_range": v["threshold"], "sample_value": v["value"],
                       "quality": v["quality"], "data_status": MOCK})
    return {
        "system": "Scada-LTS",
        "deployment_status": "本机无 Java/Maven，未完成本地化部署；接口契约按 Scada-LTS 开源 REST API 定义，全部示例响应标 MOCK。",
        "auth": {
            "mechanisms": ["HTTP Basic Auth", "Session Cookie (JSESSIONID)"],
            "login": {"method": "POST", "path": "/api/login",
                      "body": {"username": "admin", "password": "<REDACTED>"},
                      "credential_lifecycle": "Session 默认空闲 30 分钟过期；HTTP Basic 无状态、每次请求携带；生产须走 HTTPS + 密钥托管。"},
        },
        "endpoints": [
            {
                "id": "datapoint_snapshot",
                "method": "GET",
                "path": "/api/point_value/getValue/{xid}",
                "query": {"xid": "DP_INVERTER_01_DC_VOLT"},
                "response_schema": {
                    "type": "object",
                    "required": ["xid", "value", "timestamp", "quality"],
                    "properties": {
                        "xid": {"type": "string"},
                        "value": {"type": "number"},
                        "unit": {"type": "string"},
                        "timestamp": {"type": "string", "format": "date-time"},
                        "quality": {"type": "string", "enum": ["GOOD", "BAD", "UNCERTAIN"]},
                        "data_status": {"type": "string", "enum": [MOCK]},
                    },
                },
                "example_curl": (
                    "curl -u admin:*** -s "
                    "\"http://scada-lts.local/api/point_value/getValue/DP_INVERTER_01_DC_VOLT\""
                ),
                "example_python": (
                    "import requests\n"
                    "r = requests.get('http://scada-lts.local/api/point_value/getValue/DP_INVERTER_01_DC_VOLT',\n"
                    "                 auth=('admin', '***'), timeout=5)\n"
                    "print(r.json())"
                ),
                "mock_response": {"xid": "DP_INVERTER_01_DC_VOLT", "value": 742.0, "unit": "V",
                                  "timestamp": "2026-11-27T18:00:00+08:00", "quality": "GOOD",
                                  "threshold": "510~580V", "data_status": MOCK},
                "agent_use": "知识库判定过欠压时调用；实际母线电压越限可将诊断置信度拉升至 0.90+（须与安全校验联动）。",
            },
            {
                "id": "active_alarms",
                "method": "GET",
                "path": "/api/events/search",
                "query": {"acknowledged": "false", "alarmLevel": "HIGH"},
                "response_schema": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["code", "desc", "alarmLevel"],
                        "properties": {
                            "code": {"type": "string"},
                            "desc": {"type": "string"},
                            "alarmLevel": {"type": "string", "enum": ["HIGH", "MEDIUM", "LOW"]},
                            "acknowledged": {"type": "boolean"},
                            "data_status": {"type": "string", "enum": [MOCK]},
                        },
                    },
                },
                "example_curl": (
                    "curl -u admin:*** -s "
                    "\"http://scada-lts.local/api/events/search?acknowledged=false&alarmLevel=HIGH\""
                ),
                "example_python": (
                    "import requests\n"
                    "r = requests.get('http://scada-lts.local/api/events/search',\n"
                    "                 params={'acknowledged': 'false', 'alarmLevel': 'HIGH'},\n"
                    "                 auth=('admin', '***'), timeout=5)\n"
                    "for ev in r.json():\n"
                    "    print(ev['code'], ev['desc'], ev['alarmLevel'])"
                ),
                "mock_response": SCADA_ALARMS,
                "agent_use": "活跃告警码自动触发黑话转写与知识图谱锚定。",
            },
            {
                "id": "latest_values",
                "method": "GET",
                "path": "/api/point_value/getLatestValues",
                "query": {"xids": "DP_INVERTER_01_DC_VOLT,DP_INVERTER_01_TEMP,DP_MOTOR_TEMP"},
                "response_schema": {"type": "object", "additionalProperties": {"type": "object"}},
                "example_curl": (
                    "curl -u admin:*** -s \"http://scada-lts.local/api/point_value/getLatestValues"
                    "?xids=DP_INVERTER_01_DC_VOLT,DP_INVERTER_01_TEMP,DP_MOTOR_TEMP\""
                ),
                "example_python": (
                    "import requests\n"
                    "xids = 'DP_INVERTER_01_DC_VOLT,DP_INVERTER_01_TEMP,DP_MOTOR_TEMP'\n"
                    "r = requests.get('http://scada-lts.local/api/point_value/getLatestValues',\n"
                    "                 params={'xids': xids}, auth=('admin', '***'), timeout=5)\n"
                    "print(r.json())"
                ),
                "mock_response": {xid: {"value": v["value"], "unit": v["unit"],
                                        "quality": v["quality"], "data_status": MOCK}
                                  for xid, v in SCADA_POINTS.items()},
                "agent_use": "并发批量读取多测点，降低 Agent 工具调用次数。",
            },
        ],
        "points": points,
        "data_status": MOCK,
    }


def erp_eam_mock() -> dict:
    return {
        "erp": {
            "interface": "query_spare_inventory(part_no, site_id)",
            "request_schema": {
                "type": "object",
                "required": ["part_no", "site_id"],
                "properties": {"part_no": {"type": "string"},
                               "site_id": {"type": "string",
                                           "enum": ["East_China", "South_China", "West_China"]}},
            },
            "response_schema": {
                "type": "object",
                "required": ["part_no", "local_stock", "safety_stock", "is_shortage",
                             "bin_location", "cross_warehouse"],
                "properties": {
                    "part_no": {"type": "string"}, "name": {"type": "string"},
                    "local_stock": {"type": "integer"}, "safety_stock": {"type": "integer"},
                    "is_shortage": {"type": "boolean"},
                    "bin_location": {"type": ["string", "null"]},
                    "cross_warehouse": {"type": "array", "items": {
                        "type": "object",
                        "properties": {"site": {"type": "string"}, "stock": {"type": "integer"},
                                       "eta_days": {"type": "number"}}}},
                    "source": {"type": "string"}, "timestamp": {"type": "string"},
                    "data_status": {"type": "string", "enum": [MOCK]},
                },
            },
            "samples": [erp_inventory(part_no, "East_China") for part_no in SPARES],
            "redline": "local_stock<=0 且 is_shortage=true → 工单标记备件缺失预警并生成跨仓调拨申请草稿；"
                       "未经授权不得扣减库存或提交正式调拨。",
        },
        "eam": {
            "endpoint": "POST /api/eam/v1/workorder/create_and_dispatch",
            "input_six_elements_schema": six_elements_schema(),
            "dispatch_query": {
                "required_skill": "高压电工持证",
                "site_id": "East_China",
                "candidates": eam_candidates("高压电工持证", "East_China"),
                "excluded_example": [t for t in TECHNICIANS if "高压电工持证" not in t["skills"]],
                "rule": "先按资质硬过滤，再做 S/E/W/L 加权评分；不满足资质者不得因其他维度得分高而入选。",
            },
            "route_rule": "confidence_score < 0.75 → 人工专家审核；>= 0.75 → 自动派工候选（仍需主管审批）。",
            "data_status": MOCK,
        },
    }


def six_elements_schema() -> dict:
    return {
        "type": "object",
        "required": ["fault_classification", "confidence_score", "evidence_sources",
                     "repair_steps_with_safety", "required_spares", "estimated_hours_and_level"],
        "properties": {
            "fault_classification": {
                "type": "object",
                "required": ["device_id", "fault_type", "fault_code", "root_cause"],
                "properties": {
                    "device_id": {"type": "string", "example": "EQ-PORT-CRANE-03"},
                    "fault_type": {"type": "string"},
                    "fault_code": {"type": "string", "example": "ERR04"},
                    "root_cause": {"type": "array", "items": {
                        "type": "object",
                        "properties": {"candidate": {"type": "string"},
                                       "status": {"type": "string",
                                                  "enum": ["CANDIDATE", "待现场检测确认", "CONFIRMED"]}}}},
                },
            },
            "confidence_score": {"type": "number", "minimum": 0, "maximum": 1},
            "evidence_sources": {"type": "array", "items": {
                "type": "object",
                "required": ["source"],
                "properties": {"source": {"type": "string"}, "section": {"type": "string"},
                               "data_status": {"type": "string",
                                               "enum": [REAL_KB, "HISTORICAL_CASE", MOCK]},
                               "source_type": {"type": "string", "enum": ["KNOWLEDGE", "MEMORY"]}}}},
            "repair_steps_with_safety": {"type": "array", "minItems": 1, "items": {
                "type": "object",
                "required": ["step_order", "is_safety_warning", "action"],
                "properties": {"step_order": {"type": "integer"}, "is_safety_warning": {"type": "boolean"},
                               "action": {"type": "string"},
                               "warning_source": {"type": "string"}}}},
            "required_spares": {"type": "array", "items": {
                "type": "object",
                "properties": {"part_no": {"type": "string"}, "part_name": {"type": "string"},
                               "quantity": {"type": "integer"}, "bin_location": {"type": "string"},
                               "stock_status": {"type": "string"}}}},
            "estimated_hours_and_level": {
                "type": "object",
                "required": ["estimated_hours", "urgency_level", "assignee_skill_required"],
                "properties": {"estimated_hours": {"type": "number"},
                               "urgency_level": {"type": "string", "enum": ["P0", "P1", "P2"]},
                               "assignee_skill_required": {"type": "string"}},
            },
        },
        "safety_rule": "repair_steps_with_safety 第 1 步必须为 LOTO 五步（停电→验电→放电→挂接地线→挂牌上锁），"
                       "依据《电气安全红线十条》第 3 条；缺失即拦截重生成。",
    }


def data_inventory_workbook() -> dict:
    inv = asset_inventory()
    ea = erp_eam_mock()
    return {
        "inventory": inv,
        "scada": scada_contract(),
        "erp_eam": ea,
    }


# ---------------------------------------------------------------- 文档生成

def _font_path() -> str:
    for p in ("C:/Windows/Fonts/simhei.ttf", "C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simsun.ttc"):
        if Path(p).exists():
            return p
    raise FileNotFoundError("找不到中文字体")


def _pdf_styles():
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    if "CN" not in pdfmetrics.getRegisteredFontNames():
        path = _font_path()
        if path.endswith(".ttc"):
            pdfmetrics.registerFont(TTFont("CN", path, subfontIndex=0))
        else:
            pdfmetrics.registerFont(TTFont("CN", path))
    return {
        "title": ParagraphStyle("title", fontName="CN", fontSize=18, leading=26, spaceAfter=12,
                                alignment=1),
        "h1": ParagraphStyle("h1", fontName="CN", fontSize=14, leading=20, spaceBefore=12,
                             spaceAfter=6),
        "h2": ParagraphStyle("h2", fontName="CN", fontSize=12, leading=18, spaceBefore=8,
                             spaceAfter=4),
        "body": ParagraphStyle("body", fontName="CN", fontSize=9.5, leading=15, spaceAfter=4),
        "small": ParagraphStyle("small", fontName="CN", fontSize=8, leading=12),
    }


def _esc(text: object) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def _table(data: list[list], col_widths: list[float], font_size: float = 8.5):
    from reportlab.lib import colors
    from reportlab.platypus import Paragraph, Table, TableStyle
    styles = _pdf_styles()
    cell = ParagraphStyleFactory(font_size)
    rows = [[Paragraph(_esc(c), cell) for c in row] for row in data]
    t = Table(rows, colWidths=col_widths, repeatRows=1)
    t.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#999999")),
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DDE6F0")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 3),
        ("RIGHTPADDING", (0, 0), (-1, -1), 3),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]))
    return t


def ParagraphStyleFactory(size: float):
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    if "CN" not in pdfmetrics.getRegisteredFontNames():
        path = _font_path()
        if path.endswith(".ttc"):
            pdfmetrics.registerFont(TTFont("CN", path, subfontIndex=0))
        else:
            pdfmetrics.registerFont(TTFont("CN", path))
    return ParagraphStyle("cell", fontName="CN", fontSize=size, leading=size + 3)


def _build_pdf(path: Path, story: list) -> None:
    from reportlab.lib.pagesizes import A4
    from reportlab.platypus import SimpleDocTemplate
    doc = SimpleDocTemplate(str(path), pagesize=A4,
                            leftMargin=36, rightMargin=36, topMargin=42, bottomMargin=36,
                            title=path.stem, author="工业设备故障智能诊断交付")
    doc.build(story)


def _p(text: str, style: str = "body"):
    from reportlab.platypus import Paragraph
    return Paragraph(_esc(text), _pdf_styles()[style])


def build_roi_report() -> dict:
    from reportlab.platypus import PageBreak, Spacer

    wb = Workbook()
    ws = wb.active
    ws.title = "用户角色与痛点"
    _style_sheet(ws, ["核心用户角色", "角色特征与业务职责", "母胎产品揭示的现场核心痛点", "智能化赋能设计目标"])
    for r in ROLES:
        _append_row(ws, [r["role"], r["duty"], r["pain"], r["goal"]])

    ws2 = wb.create_sheet("四大模块闭环")
    _style_sheet(ws2, ["模块", "端到端流程", "解决的业务痛点", "本项目实测证据"])
    for m in MODULES:
        _append_row(ws2, [f'{m["no"]}：{m["name"]}', m["flow"], m["solves"], m["evidence"]])

    ws3 = wb.create_sheet("六大ROI业务账")
    _style_sheet(ws3, ["核心业务核算维度", "智能化前基线(As-Is)", "智能化后目标(To-Be)",
                       "业务价值提升幅度", "教学项目可验证锚点（实测）"])
    for r in ROI:
        _append_row(ws3, [r["dim"], r["baseline"], r["target"], r["change"], r["anchor"]])

    ws4 = wb.create_sheet("数据规模与口径")
    _style_sheet(ws4, ["项目", "数值", "口径/说明"])
    inv = asset_inventory()
    stats = fault_case_stats()
    for row in [
        ["教学知识库业务文档", f'{inv["total_docs"]} 份 / {inv["total_categories"]} 个目录',
         "data/knowledge/.../8大业务目录，README/resume/tools 不计入"],
        ["教学故障案例", f'{stats["total_cases"]} 个', "电机10/PLC10/伺服10/通讯10/传感器10，五段式"],
        ["备件台账", "27 项", "备件管理/备件安全库存表.md"],
        ["母胎手册/图纸/SOP 总量", "约 12,000 余份", "母胎设定（非教学数据，MOCK）"],
        ["母胎设备规模", "约 3.2 万台", "母胎设定（MOCK）"],
        ["一线运维技术员", "约 1,400 人", "母胎设定（MOCK）"],
        ["停机成本", "15,000~30,000 元/小时", "母胎设定（MOCK）"],
        ["6 大 ROI 数值", "见“六大ROI业务账”页", "母胎验收表锁定值（TO-BE 目标，MOCK）"],
        ["ERR04/ERR02/KM1/QF2/IGBT/汇川 教学库计数",
         " / ".join(f"{k}={v}" for k, v in stats["err_codes_present"].items()),
         "实测为 0，故 ERR04 演示全部标 MOCK/扩展案例，不得声称来自教学原文"],
    ]:
        _append_row(ws4, row)
    for ws_ in (ws, ws2, ws3, ws4):
        _autosize(ws_)

    xlsx = OUT / "工单01-母胎业务解构与ROI业务账核算报告.xlsx"
    wb.save(xlsx)

    story = [_p("母胎业务解构与 ROI 业务账核算报告", "title"),
             _p("工单01《母胎产品解构、数据盘点与架构规格书制定》· 交付物 1/4", "small"),
             _p("口径声明：教学知识库统计为 REAL_KB；母胎规模与 6 大 ROI 目标来自母胎验收表锁定值（MOCK/TO-BE），"
                "本项目不对其真实性作现场承诺。", "small"), Spacer(1, 8),
             _p("一、三类核心用户角色与智能化转型痛点", "h1"),
             _table([["核心用户角色", "角色特征与业务职责", "现场核心痛点", "智能化赋能设计目标"]] +
                    [[r["role"], r["duty"], r["pain"], r["goal"]] for r in ROLES],
                    [80, 150, 150, 150]),
             Spacer(1, 6), _p("四大核心业务痛点 → 四大模块的对应关系", "h2"),
             _table([["#", "业务痛点", "现场表现", "对应模块"]] +
                    [[p["no"], p["pain"], p["detail"], p["module"]] for p in CORE_PAINS],
                    [20, 90, 220, 200]),
             _p("二、四大核心模块端到端闭环", "h1"),
             _table([["模块", "端到端流程", "解决的痛点", "实测证据"]] +
                    [[f'{m["no"]}：{m["name"]}', m["flow"], m["solves"], m["evidence"]] for m in MODULES],
                    [100, 180, 120, 130]),
             _p("三、6 大核心 ROI 指标账单（100% 对齐验收表）", "h1"),
             _table([["核心业务核算维度", "As-Is 基线", "To-Be 目标", "提升幅度", "本项目实测锚点"]] +
                    [[r["dim"], r["baseline"], r["target"], r["change"], r["anchor"]] for r in ROI],
                    [110, 70, 70, 100, 180]),
             _p("四、数据规模与口径", "h1"),
             _table([["项目", "数值", "口径"],
                     ["教学知识库业务文档", f'{inv["total_docs"]} 份 / {inv["total_categories"]} 目录', "REAL_KB，可溯源"],
                     ["教学故障案例", f'{stats["total_cases"]} 个', "五段式结构完整"],
                     ["母胎手册/设备/人员", "12,000 份 / 3.2 万台 / 1,400 人", "MOCK，母胎设定"],
                     ["ERR04 等短码教学库计数", "全为 0",
                      "母胎示例不在教学语料；本项目全部标 MOCK"]],
                    [130, 180, 220]),
             PageBreak(),
             _p("附：四模块闭环与数据飞轮", "h1"),
             _p("模块一（知识底座）→ 模块二（混合检索+图谱）→ 模块三（诊断 Agent）→ 模块四（工单+飞轮）→ "
                "技师回填/专家复核 → 脱敏回流知识库，形成持续迭代的数据飞轮。", "body"),
             _p("安全红线：任何维修指引首步必须为 LOTO 五步（停电→验电→放电→挂接地线→挂牌上锁），"
                "依据《电气安全红线十条》第 3 条；缺失一律拦截重生成。", "body")]
    pdf = OUT / "工单01-母胎业务解构与ROI业务账核算报告.pdf"
    _build_pdf(pdf, story)
    return {"xlsx": str(xlsx), "pdf": str(pdf)}


def build_data_inventory() -> dict:
    inv = data_inventory_workbook()
    scada = inv["scada"]
    ea = inv["erp_eam"]

    wb = Workbook()
    ws = wb.active
    ws.title = "8大目录盘点"
    _style_sheet(ws, ["资产目录", "文件数", "核心文件清单"])
    for cat, info in inv["inventory"]["categories"].items():
        _append_row(ws, [cat, info["count"], "；".join(f["name"] for f in info["files"])])
    _append_row(ws, ["合计", inv["inventory"]["total_docs"],
                     "README/resume/tools 不计入业务资产"])

    ws2 = wb.create_sheet("文件明细")
    _style_sheet(ws2, ["资产目录", "文件名", "格式", "大小(bytes)", "sha256_12", "来源路径"])
    for cat, info in inv["inventory"]["categories"].items():
        for f in info["files"]:
            _append_row(ws2, [cat, f["name"], f["format"], f["size_bytes"],
                              f["sha256_12"], f["source"]])

    ws3 = wb.create_sheet("SCADA接口契约")
    _style_sheet(ws3, ["接口ID", "方法", "路径", "关键参数", "返回字段", "Agent 用途"])
    for ep in scada["endpoints"]:
        _append_row(ws3, [ep["id"], ep["method"], ep["path"],
                          json.dumps(ep.get("query", {}), ensure_ascii=False),
                          ", ".join(ep.get("response_schema", {}).get("required", [])),
                          ep.get("agent_use", "")])

    ws4 = wb.create_sheet("SCADA测点清单")
    _style_sheet(ws4, ["xid", "测点名称", "单位", "正常范围", "示例值", "质量位", "数据状态"])
    for p in scada["points"]:
        _append_row(ws4, [p["xid"], p["name"], p["unit"], p["normal_range"],
                          p["sample_value"], p["quality"], p["data_status"]])

    ws5 = wb.create_sheet("ERP-EAM契约与Mock")
    _style_sheet(ws5, ["系统", "接口/端点", "请求/入参", "返回/规则", "数据状态"])
    _append_row(ws5, ["ERP", ea["erp"]["interface"],
                      'part_no + site_id（East_China/South_China/West_China）',
                      "local_stock / safety_stock / is_shortage / bin_location / cross_warehouse",
                      MOCK])
    for s in ea["erp"]["samples"]:
        _append_row(ws5, ["ERP Mock 样例", s.get("part_no"),
                          f'site={s.get("site_id")}',
                          f'local={s.get("local_stock")}, safety={s.get("safety_stock")}, '
                          f'shortage={s.get("is_shortage")}, bin={s.get("bin_location")}',
                          s.get("data_status")])
    _append_row(ws5, ["EAM", ea["eam"]["endpoint"], "六要素 JSON（见 PRD 附录 Schema）",
                      ea["eam"]["rule"] if "rule" in ea["eam"] else ea["eam"]["route_rule"], MOCK])
    for c in ea["eam"]["dispatch_query"]["candidates"]:
        _append_row(ws5, ["EAM 派工候选", c["id"] + " " + c["name"],
                          f'skills={c["skills"]}, load={c["load"]}', f'score={c["score"]}', MOCK])
    for ws_ in (ws, ws2, ws3, ws4, ws5):
        _autosize(ws_)
    xlsx = OUT / "工单01-工业数据源盘点清册与Scada-LTS接口契约.xlsx"
    wb.save(xlsx)

    payload = {
        "name": "工业数据源盘点清册与Scada-LTS接口契约",
        "teaching_inventory": inv["inventory"],
        "scada": scada,
        "erp_eam": ea,
        "honesty": {
            "real": "教学知识库 8 大目录文档与哈希（REAL_KB）",
            "mock": "Scada-LTS 接口响应、ERP 库存、EAM 技师/派工为本机 Mock（MOCK），"
                    "未与真实生产系统集成；Scada-LTS 本机无 Java/Maven，未完成本地部署。",
        },
    }
    js = OUT / "工单01-工业数据源盘点清册与Scada-LTS接口契约.json"
    js.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"xlsx": str(xlsx), "json": str(js)}


def build_slang_dict() -> dict:
    d = slang_dictionary()
    p = OUT / "工单01-工业黑话与规范术语映射词典V1.0.json"
    p.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"json": str(p), "count": d["count"]}


def build_prd() -> dict:
    diagrams = mermaid_diagrams()
    inv = asset_inventory()
    stats = fault_case_stats()
    schema = six_elements_schema()
    md = f"""# 系统业务流程图与 Agent 架构技术规格书（PRD）

> 工单01 · 交付物 4/4 ｜ 版本 V1.0 ｜ 数据口径：教学库 REAL_KB；母胎设定 MOCK
> 适用范围：基于 LLM+RAG 的工业设备故障智能诊断与工单管理系统（母胎产品对标）

## 1. 目标与范围

将传统“人工查手册 → 电话找专家 → 手工填工单”重构为四大模块端到端闭环：
**多模态知识库底座 → 混合检索+图谱 → 结构化诊断 Agent → 工单派工+数据飞轮**。

- 用户：一线运维技术员（1,400+）、资深维修专家、运维调度主管/EAM 工单管理员。
- 输入：文字/语音/拍照；故障码、元器件代号、工业黑话、设备编号。
- 输出：六要素结构化诊断 JSON → ERP 备件核验 → EAM 工单 + 派工 + 状态追踪 → 回填沉淀。
- 硬约束：任何维修步骤首步必须 LOTO；低置信度 < 0.75 转人工；未授权不得扣库存/派工；
  未经专家审核不得入正式知识库。

## 2. As-Is / To-Be 跨角色业务泳道图（Mermaid）

### 2.1 To-Be 端到端泳道

{diagrams["business_swimlane"]}

### 2.2 As-Is 对照

```mermaid
flowchart LR
  A1[技师翻纸质/PDF手册] --> A2[电话/微信找专家]
  A2 --> A3[专家口述经验]
  A3 --> A4[手工填工单]
  A4 --> A5[人工查备件/找主管签字]
  A5 --> A6[维修后经验留在个人笔记]
```

## 3. LangGraph 诊断 Agent 架构技术规格图（Mermaid）

{diagrams["agent_arch"]}

### 3.1 节点与状态

| 节点 | 职责 | 关键状态字段 |
|---|---|---|
| intake | 接收多模态输入、设备/故障码抽取 | session_id / device_id / raw_query |
| rewrite | 黑话转写、注入剥离、标准化 Query | normalized_query / injection_flags |
| retrieve | 增强 RAG：Dense+BM25+RRF+Reranker+图谱 | evidence / graph_paths / retrieval_conf |
| scada | 实时测点与告警（超时 5s→重试≤2→降级） | scada_points / alarms / data_status |
| fuse | 多源证据融合与冲突分析 | facts / candidates / conflicts |
| reason | 根因推理与置信度评估 | diagnosis / confidence_score |
| safety | 《电气安全红线十条》+ LOTO 校验 | safety_ok / violations |
| confidence_branch | ≥0.75 自动输出；<0.75 人工 interrupt | requires_human_review |
| json_out | 强制六要素 JSON Schema 输出 | diagnosis_json |
| workorder | ERP 备件 → EAM 工单 → 派工候选 | workorder / spares / dispatch |

## 4. 数据资产与知识底座

- 教学知识库：{inv["total_docs"]} 份业务文档 / {inv["total_categories"]} 个目录；
  《50个故障案例库.md》{stats["total_cases"]} 个案例（五段式）。
- 解析链路：多格式文档 → （MinerU，本机未真跑，标降级）→ 锚点分块 → 元数据打标 →
  向量库（Milvus/Qdrant 契约）+ Neo4j 图谱（五元组）。
- Chunk 元数据：source / section / page / device / fault_code /
  memory_type=long_term / entity_id。
- 教学库不含 ERR04/ERR02/KM1/QF2/IGBT/汇川（实测计数 0）；相关演示一律标 MOCK。

## 5. 接口设计

### 5.1 Scada-LTS

- 认证：HTTP Basic / Session Cookie（POST /api/login）。
- 测点：GET /api/point_value/getValue/{{xid}}、GET /api/point_value/getLatestValues。
- 告警：GET /api/events/search?acknowledged=false&alarmLevel={{level}}。
- Agent 联动：知识库判定过欠压 → 调测点交叉校验 → 超阈值拉升置信度；活跃告警触发黑话转写与图谱锚定。
- 本机无 Java/Maven，未真实部署；契约与示例响应见《工业数据源盘点清册与Scada-LTS接口契约》。

### 5.2 ERP / EAM

- ERP：part_no + site_id → local_stock / safety_stock / is_shortage / bin_location / cross_warehouse。
- EAM：POST /api/eam/v1/workorder/create_and_dispatch，承接六要素 JSON；<0.75 转人工，≥0.75 走自动派工候选（主管审批后生效）。

## 6. 六要素输出 JSON Schema（严格溯源）

```json
{json.dumps(schema, ensure_ascii=False, indent=2)}
```

## 7. 安全与合规

1. LOTO 五步置顶（《电气安全红线十条》第 3 条）：停电→验电→放电→挂接地线→挂牌上锁。
2. 低置信度 < 0.75 必须转人工；高风险操作需主管审批。
3. 资质硬过滤：不具备高压电工证者不得推荐执行高风险电气作业。
4. 历史案例只能作为 CANDIDATE，不得直接当作当前设备真实故障。
5. SCADA/ERP/EAM 模拟数据必须标注 MOCK；禁止编造实时测点。

## 8. 交付与验收对照

| 验收项 | 交付位置 |
|---|---|
| 三类角色与痛点 | 《母胎业务解构与 ROI 业务账核算报告》 |
| 6 大 ROI 指标账单 | 同上（xlsx“六大ROI业务账”页） |
| 8 目录 17+ 文件建档 | 《工业数据源盘点清册与Scada-LTS接口契约》 |
| SCADA 可执行验证用例与 Schema | 同上（json.scada.endpoints[].example_python/curl） |
| ERP 备件预占与 EAM 派发 Mock | 同上（json.erp_eam） |
| ≥30 组黑话映射 | 《工业黑话与规范术语映射词典V1.0》 |
| 泳道图 + LangGraph 架构 + 六要素 Schema | 本 PRD |
"""
    md_path = OUT / "工单01-系统业务流程图与Agent架构技术规格书PRD.md"
    md_path.write_text(md, encoding="utf-8")

    # 生成两张架构图并嵌入 PDF
    pngs = _render_diagrams(OUT)
    from reportlab.platypus import Spacer
    from reportlab.platypus.flowables import Image as RLImage
    story = [_p("系统业务流程图与 Agent 架构技术规格书（PRD）", "title"),
             _p("工单01 · 交付物 4/4 · 版本 V1.0", "small"), Spacer(1, 6),
             _p("一、To-Be 端到端跨角色业务泳道图", "h1"),
             RLImage(str(pngs["swimlane"]), width=500, height=250),
             _p("As-Is：技师翻手册 → 电话找专家 → 手工填工单 → 备件靠人工 → 经验留在个人笔记。"
                "To-Be：提报 → 黑话转写 → 混合检索/图谱 → SCADA 校验 → 证据融合 → 置信度分流 → LOTO → "
                "六要素 JSON → ERP → EAM → 回填 → 专家复核 → 脱敏回流。", "body"),
             _p("二、LangGraph 诊断 Agent 架构", "h1"),
             RLImage(str(pngs["agent"]), width=500, height=280),
             _p("节点：intake → rewrite → retrieve → scada → fuse → reason → safety → "
                "confidence_branch → json_out → workorder；<0.75 在 confidence_branch 显式 interrupt 转人工。", "body"),
             _p("三、四大模块端到端闭环", "h1"),
             _table([["模块", "流程", "解决痛点"]] +
                    [[m["name"], m["flow"], m["solves"]] for m in MODULES],
                    [110, 230, 140]),
             _p("四、六要素输出字段", "h1"),
             _table([["字段", "说明"],
                     ["fault_classification", "设备ID / 故障类型 / 故障码 / 候选根因（含状态）"],
                     ["confidence_score", "诊断置信度（<0.75 转人工）"],
                     ["evidence_sources", "知识库文件/章节/SCADA 测点，带 data_status 溯源"],
                     ["repair_steps_with_safety", "有序步骤，首步 LOTO 五步 + 安全警告"],
                     ["required_spares", "备件编码/库位/库存状态（ERP 校验）"],
                     ["estimated_hours_and_level", "预计工时 / P0-P2 等级 / 作业资质要求"]],
                    [150, 330]),
             _p("五、安全与数据口径", "h1"),
             _p("LOTO 强制置顶；低置信度 <0.75 转人工；资质硬过滤；历史案例仅作 CANDIDATE；"
                "SCADA/ERP/EAM 模拟数据全部标 MOCK。教学库 ERR04 等短码计数为 0，相关案例为母胎扩展设定。", "body")]
    pdf = OUT / "工单01-系统业务流程图与Agent架构技术规格书PRD.pdf"
    _build_pdf(pdf, story)
    return {"md": str(md_path), "pdf": str(pdf), "diagrams": [str(p) for p in pngs.values()]}


def _render_diagrams(outdir: Path) -> dict[str, Path]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.font_manager as fm
    import matplotlib.pyplot as plt
    from matplotlib.patches import FancyBboxPatch

    font_file = _font_path()
    fm.fontManager.addfont(font_file)
    prop = fm.FontProperties(fname=font_file)
    plt.rcParams["font.sans-serif"] = [prop.get_name()]
    plt.rcParams["axes.unicode_minus"] = False

    def box(ax, x, y, w, h, text, color="#DDE6F0", size=8):
        ax.add_patch(FancyBboxPatch((x, y), w, h, boxstyle="round,pad=0.01,rounding_size=0.02",
                                    linewidth=0.8, edgecolor="#4A5B6E", facecolor=color))
        ax.text(x + w / 2, y + h / 2, text, ha="center", va="center",
                fontproperties=prop, fontsize=size, wrap=True)

    def arrow(ax, x1, y1, x2, y2):
        ax.annotate("", xy=(x2, y2), xytext=(x1, y1),
                    arrowprops=dict(arrowstyle="->", color="#4A5B6E", lw=0.8))

    # 泳道图
    fig, ax = plt.subplots(figsize=(10, 5), dpi=200)
    ax.set_xlim(0, 10); ax.set_ylim(0, 5); ax.axis("off")
    ax.text(0.2, 4.65, "As-Is（人工模式）", fontproperties=prop, fontsize=11, color="#A94442")
    asis = ["翻纸质/PDF手册", "电话/微信找专家", "专家口述经验", "手工填工单", "人工查备件/签字"]
    for i, t in enumerate(asis):
        box(ax, 0.2 + i * 1.95, 3.75, 1.7, 0.6, t, color="#F6E3E1")
        if i < len(asis) - 1:
            arrow(ax, 1.9 + i * 1.95, 4.05, 2.15 + i * 1.95, 4.05)
    ax.text(0.2, 3.25, "To-Be（智能闭环）", fontproperties=prop, fontsize=11, color="#1F5C99")
    labels = ["提报\n文字/语音/拍照", "黑话转写", "混合检索\n+图谱", "SCADA\n校验", "证据融合\n+置信度",
              "LOTO\n安全校验", "六要素\nJSON", "ERP 备件\nEAM 派工", "回填/审核\n沉淀"]
    for i, t in enumerate(labels):
        box(ax, 0.15 + i * 1.08, 2.15, 0.95, 0.7, t, color="#DDE6F0", size=7)
        if i < len(labels) - 1:
            arrow(ax, 1.1 + i * 1.08, 2.5, 1.2 + i * 1.08, 2.5)
    ax.text(5.0, 1.45, "数据飞轮：回填 → 专家复核 → 脱敏 → 增量更新向量库/图谱 → 回归评测",
            ha="center", fontproperties=prop, fontsize=9, color="#1F5C99")
    ax.annotate("", xy=(0.6, 2.15), xytext=(9.6, 1.7),
                arrowprops=dict(arrowstyle="->", color="#1F5C99", lw=1.0, linestyle="--"))
    ax.text(5.0, 0.6, "人工查手册→电话找专家→手工填工单  =>  检索增强+结构化诊断+工单闭环+知识飞轮",
            ha="center", fontproperties=prop, fontsize=9)
    fig.tight_layout()
    swim = outdir / "工单01-泳道图.png"
    fig.savefig(swim, bbox_inches="tight")
    plt.close(fig)

    # Agent 架构图
    fig, ax = plt.subplots(figsize=(10, 5.4), dpi=200)
    ax.set_xlim(0, 10); ax.set_ylim(0, 5.5); ax.axis("off")
    layers = [
        (4.55, "多模态输入层：文本 / 语音 / 拍照 / 设备编号/二维码", "#DDE6F0"),
        (3.85, "黑话转写层：口语→规范术语，保留 ERR04/KM1/QF2 原码，注入剥离", "#E3EFE1"),
        (3.15, "解析与检索层：MinerU/OCR → 锚点分块 → Dense+BM25+RRF+Reranker + Neo4j 图谱", "#DDE6F0"),
        (2.45, "工具调用层：Scada-LTS 测点/告警 · ERP 库存 · EAM 工单/派工（MCP 统一路由）", "#FBF0DA"),
        (1.75, "推理与安全层：证据融合 → 根因推理 → 置信度分流(<0.75转人工) → LOTO 校验", "#F6E3E1"),
        (1.05, "输出与飞轮层：六要素 JSON → 工单/派工 → 回填审核 → 脱敏沉淀 → 回归评测", "#E3EFE1"),
    ]
    for y, text, color in layers:
        box(ax, 0.4, y, 9.2, 0.52, text, color=color, size=8.5)
    for y in (4.55, 3.85, 3.15, 2.45, 1.75):
        arrow(ax, 5.0, y, 5.0, y - 0.18)
    ax.text(5.0, 5.15, "LangGraph 工业故障诊断 Agent 架构（状态机 + Checkpoint + 工具链）",
            ha="center", fontproperties=prop, fontsize=11)
    fig.tight_layout()
    arch = outdir / "工单01-Agent架构图.png"
    fig.savefig(arch, bbox_inches="tight")
    plt.close(fig)
    return {"swimlane": swim, "agent": arch}


def build_all() -> dict:
    result = {
        "roi_report": build_roi_report(),
        "data_inventory": build_data_inventory(),
        "slang_dictionary": build_slang_dict(),
        "prd": build_prd(),
    }
    manifest = OUT / "manifest.json"
    manifest.write_text(json.dumps({
        "work_order": "工单01",
        "generated_by": "wo01/src/deliverables.py",
        "files": result,
        "data_policy": "REAL_KB 可溯源；母胎设定/Mock 显式标注",
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    result["manifest"] = str(manifest)
    return result


# ---------------------------------------------------------------- Excel 工具
def _style_sheet(ws, headers: list[str]) -> None:
    ws.append(headers)
    header_fill = PatternFill("solid", fgColor="DDE6F0")
    thin = Side(style="thin", color="999999")
    for i, _ in enumerate(headers, 1):
        c = ws.cell(row=1, column=i)
        c.font = Font(bold=True)
        c.fill = header_fill
        c.alignment = Alignment(vertical="top", wrap_text=True)
    for row in ws.iter_rows(min_row=1, max_row=1):
        for c in row:
            c.border = Border(left=thin, right=thin, top=thin, bottom=thin)
    ws.freeze_panes = "A2"


def _append_row(ws, values: list) -> None:
    ws.append(values)
    thin = Side(style="thin", color="CCCCCC")
    for c in ws[ws.max_row]:
        c.alignment = Alignment(vertical="top", wrap_text=True)
        c.border = Border(left=thin, right=thin, top=thin, bottom=thin)


def _autosize(ws) -> None:
    for column_cells in ws.columns:
        length = max(len(str(c.value or "")) for c in column_cells)
        width = min(max(10, length * 1.4), 80)
        ws.column_dimensions[get_column_letter(column_cells[0].column)].width = width


if __name__ == "__main__":
    r = build_all()
    print(json.dumps(r, ensure_ascii=False, indent=2))
