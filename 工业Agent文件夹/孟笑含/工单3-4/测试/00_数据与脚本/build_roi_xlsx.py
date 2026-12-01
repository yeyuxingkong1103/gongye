# -*- coding: utf-8 -*-
"""
工单01 交付物1：《母胎产品业务解构与 ROI 业务账核算报告》Excel 生成脚本
输出：deliverables/01_母胎产品业务解构与ROI/母胎产品业务解构与ROI业务账核算报告.xlsx
设计原则：
  1) 所有"提升幅度/降幅"均由 Excel 公式计算，不写死结果，可复算；
  2) 口径说明、数据来源单列一页，避免"数字无出处"；
  3) ROI 6 项指标严格对齐验收红线（47m->3.2m / MTTR 6.8h->2.6h / 34%->81% /
     4.1d->1.3d / 28%->9% / 6~12月->6周）。
运行：python build_roi_xlsx.py
"""
import os
from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
from openpyxl.utils import get_column_letter

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(BASE, "01_母胎产品业务解构与ROI")
OUT = os.path.join(OUT_DIR, "母胎产品业务解构与ROI业务账核算报告.xlsx")
os.makedirs(OUT_DIR, exist_ok=True)

# ---------- 样式 ----------
TITLE_FONT = Font(name="微软雅黑", size=14, bold=True, color="FFFFFF")
TITLE_FILL = PatternFill("solid", fgColor="1F4E79")
HEAD_FONT = Font(name="微软雅黑", size=10, bold=True, color="FFFFFF")
HEAD_FILL = PatternFill("solid", fgColor="2E75B6")
BODY = Font(name="微软雅黑", size=10)
BODY_B = Font(name="微软雅黑", size=10, bold=True)
RED = Font(name="微软雅黑", size=10, bold=True, color="C00000")
THIN = Side(style="thin", color="BFBFBF")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
WRAP = Alignment(wrap_text=True, vertical="top")
CENTER = Alignment(horizontal="center", vertical="center", wrap_text=True)
ALT_FILL = PatternFill("solid", fgColor="F2F7FB")


def title_row(ws, text, ncols, height=30):
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=ncols)
    c = ws.cell(row=1, column=1, value=text)
    c.font = TITLE_FONT
    c.fill = TITLE_FILL
    c.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = height


def header_row(ws, row, headers, widths=None):
    for i, h in enumerate(headers, start=1):
        c = ws.cell(row=row, column=i, value=h)
        c.font = HEAD_FONT
        c.fill = HEAD_FILL
        c.alignment = CENTER
        c.border = BORDER
    ws.row_dimensions[row].height = 34
    if widths:
        for i, w in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(i)].width = w


def body_cell(ws, row, col, value, font=BODY, align=WRAP, fill=None):
    c = ws.cell(row=row, column=col, value=value)
    c.font = font
    c.alignment = align
    c.border = BORDER
    if fill:
        c.fill = fill
    return c


wb = Workbook()


# =====================================================================
# Sheet 0：封面与阅读指引
# =====================================================================
ws = wb.active
ws.title = "0-封面与阅读指引"
title_row(ws, "《母胎产品业务解构与 ROI 业务账核算报告》", 2, 34)
ws.column_dimensions["A"].width = 24
ws.column_dimensions["B"].width = 110

cover = [
    ("工单编号", "人工智能NLP-工业制造-工业设备故障智能诊断与工单管理 Agent - 001"),
    ("工单类型", "产业认知（母胎业务解构与技术方案规划）"),
    ("交付物序号", "交付物 1 / 共 4（.xlsx 版；同名 .pdf 为报告正式版）"),
    ("母胎基准", "https://www.chenqy.net/cases/llm-rag-industrial-fault-diagnosis-workorder-system"),
    ("客户背景", "某重工智能科技有限公司（成立 2001 年，交付周期 2025.12）：华东/华南/西南三大生产基地，"
                 "在管大型矿山机械、冶金装备、港口装卸设备 3.2 万台+，一线运维技术员 1,400+ 人，"
                 "历史文档 12,000+ 份（维护手册/电气原理图/SOP/历史案例）。"),
    ("核心要解决的问题", "梳理清楚母胎 3 类角色与 4 大业务痛点、工业数据源盘点清册与 Scada-LTS 接口契约、"
                          "系统业务流程图与 Agent 架构技术规格书（PRD）。"),
    ("本表红线自检", "①完整还原 3 类角色与 4 大业务痛点（Sheet1、Sheet2）；"
                     "②100% 对齐 6 大 ROI 指标账单（Sheet3 全部为公式复算，与红线差值必须为 0）。"),
    ("口径声明", "母胎案例页披露的基线/目标值属客户案例口径；本表所有金额测算（Sheet4）均为"
                 "『按基线×目标反推』的工程假设，已逐条标注假设来源，禁止对外作为客户承诺值引用。"),
    ("阅读顺序", "Sheet1 角色画像 → Sheet2 痛点与设计目标 → Sheet3 ROI 6 项核算 → "
                 "Sheet4 停机成本测算 → Sheet5 口径与数据来源 → Sheet6 验收自检清单"),
]
r = 3
for k, v in cover:
    body_cell(ws, r, 1, k, font=BODY_B, align=Alignment(vertical="top", wrap_text=True))
    body_cell(ws, r, 2, v)
    ws.row_dimensions[r].height = 46 if len(v) > 60 else 30
    r += 1

r += 1
ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
c = ws.cell(row=r, column=1,
            value="⚠ 使用提示：Sheet3 的“提升幅度/降幅”列为公式列；如需改口径请只改 D/E 列，F 列自动重算。")
c.font = RED
c.alignment = WRAP
ws.row_dimensions[r].height = 24

wb.save(OUT)
print("sheet0 ok")


# =====================================================================
# Sheet 1：3 类核心角色画像
# =====================================================================
ws = wb.create_sheet("1-核心角色画像")
title_row(ws, "一、母胎产品 3 类核心用户角色画像（角色特征 / 作业场景 / 核心诉求）", 8)
headers = ["角色编号", "核心用户角色", "角色特征与业务职责（母胎原表口径）", "人员规模 / 画像",
           "日常作业场景（Job To Be Done）", "关键作业系统", "核心诉求（AI 要替他做的事）",
           "与母胎四大模块的对应关系"]
widths = [9, 20, 40, 26, 42, 20, 40, 30]
header_row(ws, 2, headers, widths)

roles = [
    ("R1", "一线运维技术员（初级/中级）",
     "分布在三大基地车间、矿山、港口现场，负责日常巡检、故障报修与一线抢修；新员工上手慢。",
     "1,400+ 人；初级/中级为主，人均管辖约 23 台设备；新员工占比高、流动率大。",
     "①每班按《日点检表》逐台点检并录 MES；②异响/报警后现场初判与临时处置；③报修时口述故障现象（含方言与车间黑话）；④照做维修步骤、领用备件、完工回填。",
     "移动端 APP / 现场 PAD / MES 点检模块",
     "把“我该怎么判、怎么修”直接给到我：口语能听懂、步骤可照做、安全红线显式置顶、备件库位直接给到。",
     "模块一（多模态提报）、模块二（黑话转写）、模块三（分步维修+安全警告）"),
    ("R2", "资深维修专家 / 老法师（高级技师/总工）",
     "核心技师平均年龄 52 岁，未来 3~5 年面临集中退休潮；负责疑难故障兜底与技术把关。",
     "约 60~80 人（约占技师总数 5%）；人均工龄 20 年+，经验以口传 + 纸质笔记存在。",
     "①接一线升级工单后现场复判；②远程电话指导（母胎口径：平均等待专家介入 >4 小时）；③疑难/长尾故障编制作业方案；④带教新员工与考核出题。",
     "EAM 工单 / 电话与微信 / 纸质经验笔记",
     "把我脑子里的经验沉淀成组织资产：结构化案例可复用、二次复核只需“签意见”而不是“从头查”。",
     "模块一（专家经验笔记入库）、模块三（可解释与溯源）、模块四（专家复核+沉淀回流）"),
    ("R3", "运维调度主管 / EAM 工单管理员",
     "负责三大基地工单审核、按技能派工、ERP 备件跨仓调拨与维修质量追踪。",
     "每基地 3~5 人，合计约 12~15 人；1 人日均处理 40~60 张工单。",
     "①审单：核对故障分类、工时、备件是否合理；②派工：按技能标签 + 负荷 + 位置匹配；③备件：查本地库存、缺件即发起跨仓调拨；④追踪 MTTR/复发率并出月报。",
     "EAM / ERP / 排班系统 / Excel 报表",
     "工单开箱即合格：故障分类、工时、备件、等级已校验，我只需确认；缺件与技师负荷提前预警。",
     "模块四（工单生成→ERP 备件联动→智能派工→质量追踪）"),
]
r = 3
for row in roles:
    for i, v in enumerate(row, start=1):
        body_cell(ws, r, i, v,
                  font=BODY_B if i in (1, 2) else BODY,
                  align=CENTER if i == 1 else WRAP,
                  fill=ALT_FILL if r % 2 == 1 else None)
    ws.row_dimensions[r].height = 118
    r += 1

r += 1
ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=8)
c = ws.cell(row=r, column=1, value=(
    "跨角色流转说明：R1 提报 → （模块二）黑话转写 + 混合检索/图谱召回 → （模块三）诊断 Agent 输出 6 要素 → "
    "置信度 ≥0.75 且为 P2 时 R1 按步骤自助执行；置信度 <0.75 或 P0/P1 时转 R2 二次复核 → "
    "方案确认后 R3 在 EAM/ERP 侧完成派工与备件调拨 → 完工后 R2 复核，合格案例自动脱敏回流知识库（数据飞轮）。"))
c.font = BODY
c.alignment = WRAP
ws.row_dimensions[r].height = 54

# =====================================================================
# Sheet 2：4 大业务痛点 × 3 类角色 矩阵
# =====================================================================
ws = wb.create_sheet("2-四大痛点矩阵")
title_row(ws, "二、母胎产品 4 大业务痛点矩阵（角色 → 痛点 → 量化证据 → 智能化赋能设计目标）", 7)
headers = ["痛点编号", "痛点名称（母胎四大痛点）", "痛点归属角色", "现场核心痛点（表内“学生填”字段）",
           "量化证据 / 母胎口径", "根因分析（为什么传统手段解决不了）", "智能化赋能设计目标（可验收口径）"]
widths = [9, 22, 12, 44, 30, 38, 40]
header_row(ws, 2, headers, widths)

pains = [
    ("P1", "故障诊断依赖个人经验（经验断层）", "R1 / R2",
     "一线技术员凭个人经验判断，同一类设备相似故障不同人处理方式差异悬殊；年轻技师遇到异响/报警只能凭感觉拆检，误换件、二次返修频发；核心技师平均 52 岁，20 年经验随退休流失。",
     "故障原因定位时长 47 min；独立处置率仅 34%；专家等待介入 >4 h；核心技师平均 52 岁",
     "经验是“隐性的、口传的”，未结构化沉淀；现场缺少“按现象 → 根因 → 步骤”的确定性推理路径，只能靠人脑类比。",
     "①定位时长 47 min → 3.2 min；②独立处置率 34% → 81%；③结构化案例库 50 → 12,000+ 份经验可检索；④每次诊断强制输出溯源依据（案例号/页码），可复核可培训。"),
    ("P2", "知识孤岛：海量文档无法有效利用", "R1 / R2 / R3",
     "12,000+ 份手册、原理图、SOP、历史案例分散在纸质档案、本地硬盘与多套异构系统；遇到故障翻 PDF 平均 40 min 以上且命中率极低，图纸/表格类内容根本搜不到。",
     "12,000+ 份存量文档；找资料 >40 min/次；纯向量检索 Top-3 准确率仅 78%",
     "文档是非结构化多模态（PDF/扫描件/图纸/表格），无统一解析与切分口径；关键词检索对工业术语与设备编号不友好，语义检索对型号/编码又不够精确。",
     "①MinerU 版面解析 + 工业锚点分块（型号/故障码/零件号）+ 元数据打标；②Dense + BM25 双路召回 + RRF 重排，Top-3 准确率 91.7%；③锚点可溯源到具体案例小节。"),
    ("P3", "工单流转缺乏智能化支撑", "R3 / R1",
     "工单只能手工填写、线性审批：故障分类靠手打、工时靠估、备件靠记忆，派工不看技能标签与负荷，导致派错人、缺件停工、二次返修，工单信息质量低无法用于分析。",
     "工单平均流转周期 4.1 天；重复性故障复发率 28%；备件满足率需 ≥98%（仓库 KPI）",
     "工单字段与知识库、ERP、排班三套系统割裂，没有任何一方能提供“故障→备件→技能→负荷”的联合校验；人工填报无约束，数据不可信。",
     "①一键转标准工单（6 要素 JSON Schema 强校验）；②ERP 备件库存/安全线/跨仓 ETA 联动，缺件自动预警并起草调拨；③技能标签 + 负荷秒级派工；④流转周期 4.1 d → 1.3 d。"),
    ("P4", "应急无程序 + 高危场景安全失控", "R1 / R2 / R3",
     "出事靠吼、抢修靠抢、复盘靠忘；380V/10kV 高压与大容量电容势能下，新人易跳过验电/放电步骤直接上手；跳闸后盲目强送、电气火灾用水扑救等违章仍有发生。",
     "《电气安全红线十条》10 条红线；LOTO 五步（停电→验电→放电→挂接地线→挂牌上锁）；重大误操作单次损失可达停产数小时",
     "安全要求只写在纸质制度里，未嵌入作业流的“强制卡点”；AI 生成步骤若无前置合规拦截，会放大违章风险。",
     "①《电气安全红线十条》作为 System Prompt“安全核心宪法”，步骤未置顶 LOTO 即判“不合格并强制重构”；②高危/全厂失电走 Level-1 紧急工单直通车（低置信度也转总工）；③复发率 28% → 9%，新员工上手 6~12 月 → 6 周。"),
]
r = 3
for row in pains:
    for i, v in enumerate(row, start=1):
        body_cell(ws, r, i, v,
                  font=BODY_B if i in (1, 2) else BODY,
                  align=CENTER if i in (1, 3) else WRAP,
                  fill=ALT_FILL if r % 2 == 1 else None)
    ws.row_dimensions[r].height = 132
    r += 1
wb.save(OUT)

# =====================================================================
# Sheet 3：ROI 6 项指标核算（全部公式复算）
# =====================================================================
ws = wb.create_sheet("3-ROI六项指标核算")
title_row(ws, "三、6 大核心 ROI 指标基线（As-Is）→ 目标（To-Be）核算账单", 11)

head3 = ["序号", "核心业务核算维度", "计量单位", "智能化前基线 (As-Is)", "智能化后目标 (To-Be)",
         "业务价值提升幅度（公式）", "方向", "红线校准值", "与红线偏差", "计算口径（可复算）", "测点 / 取数系统"]
w3 = [6, 26, 10, 16, 16, 20, 10, 18, 12, 46, 24]
header_row(ws, 2, head3, w3)

roi = [
    (1, "故障原因定位时长", "分钟", 47, 3.2, "下降", 3.2,
     "均值：从技术员接到报警到给出故障根因结论的历时；基线取 MES 报障单人工排查计时，目标取“提问→Agent 返回 6 要素”端到端耗时。",
     "MES 报障单 / Agent 调用日志"),
    (2, "设备平均修复时长（MTTR）", "小时", 6.8, 2.6, "下降", 2.6,
     "MTTR = Σ(发现报障至试车验收合格历时)/故障次数（与《MTTR与MTBF月度统计示例.md》口径一致）。",
     "EAM 工单 / MTTR 月报"),
    (3, "一线技术员独立处置率", "%", 34, 81, "提升", 81,
     "独立处置率 = 未升级至专家即完成处置的工单数 / 总工单数。",
     "EAM 工单（升级标记）"),
    (4, "工单平均流转周期", "天", 4.1, 1.3, "下降", 1.3,
     "从报障时间到工单终结（验收签字）的自然日历时，含审批、派工、备件等待。",
     "EAM 工单时间戳"),
    (5, "重复性故障复发率", "%", 28, 9, "下降", 9,
     "30 天内同一设备同一故障再发次数 / 同期故障总数（与仓库 KPI“故障重复率 ≤3%”同构，起始基线更高）。",
     "EAM 工单 + 设备台账"),
    (6, "新员工独立上手周期", "月", 9, 1.4, "下降", 1.4,
     "基线 6~12 个月取中位数 9 个月；目标 6 周 ≈ 1.4 个月（6 ÷ 4.345 周/月）。",
     "培训考核记录 / 上岗取证"),
]

r = 3
for (no, name, unit, asis, tobe, direction, redline, formula, sysname) in roi:
    body_cell(ws, r, 1, no, align=CENTER, fill=ALT_FILL if r % 2 == 1 else None)
    body_cell(ws, r, 2, name, font=BODY_B, fill=ALT_FILL if r % 2 == 1 else None)
    body_cell(ws, r, 3, unit, align=CENTER, fill=ALT_FILL if r % 2 == 1 else None)
    body_cell(ws, r, 4, asis, align=CENTER, fill=ALT_FILL if r % 2 == 1 else None)
    body_cell(ws, r, 5, tobe, align=CENTER, fill=ALT_FILL if r % 2 == 1 else None)
    # 提升幅度：下降类 = (基线-目标)/基线，提升类 = (目标-基线)/基线
    if direction == "提升":
        f = "=(E{r}-D{r})/D{r}".format(r=r)
    else:
        f = "=(D{r}-E{r})/D{r}".format(r=r)
    c = body_cell(ws, r, 6, f, font=BODY_B, align=CENTER, fill=ALT_FILL if r % 2 == 1 else None)
    c.number_format = "0.0%"
    body_cell(ws, r, 7, direction, align=CENTER, fill=ALT_FILL if r % 2 == 1 else None)
    body_cell(ws, r, 8, redline, align=CENTER, fill=ALT_FILL if r % 2 == 1 else None)
    c = body_cell(ws, r, 9, "=E{r}-H{r}".format(r=r), align=CENTER, fill=ALT_FILL if r % 2 == 1 else None)
    c.number_format = "0.00"
    body_cell(ws, r, 10, formula, fill=ALT_FILL if r % 2 == 1 else None)
    body_cell(ws, r, 11, sysname, fill=ALT_FILL if r % 2 == 1 else None)
    ws.row_dimensions[r].height = 64
    r += 1

# 合计/校验行
r += 1
body_cell(ws, r, 1, "校验", font=BODY_B, align=CENTER)
ws.merge_cells(start_row=r, start_column=2, end_row=r, end_column=8)
c = ws.cell(row=r, column=2, value="红线一致性校验（全 6 项“与红线偏差”之和绝对值，必须 = 0）")
c.font = BODY_B
c.alignment = WRAP
c.border = BORDER
c2 = body_cell(ws, r, 9, "=SUMPRODUCT(ABS(I3:I8))", font=RED, align=CENTER)
c2.number_format = "0.00"
body_cell(ws, r, 10, "若 ≠ 0 说明目标值与验收红线不符，须回到 D/E 列改口径。")
ws.merge_cells(start_row=r, start_column=10, end_row=r, end_column=11)
ws.row_dimensions[r].height = 34

# 母胎披露的附加指标（非 6 项红线，但对齐母胎案例页）
r += 2
ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=11)
c = ws.cell(row=r, column=1, value="附：母胎案例页额外披露指标（非验收红线，纳入本项目的“技术可信度”支撑项）")
c.font = BODY_B
c.fill = PatternFill("solid", fgColor="DDEBF7")
c.alignment = WRAP
r += 1
extra = [
    ("知识库文档收录量", "0（散落）", "12,000+ 份结构化入库", "一期 8 周内完成存量解析入库；教学口径为 17 份核心文件（见交付物 2）。"),
    ("知识检索准确率（Top-3）", "78%（纯向量）", "91.7%（Dense+BM25+RRF）", "以 50 个故障案例库 + 黄金测试集逐条抽样评测。"),
    ("平均等待专家介入时间", ">4 小时", "<5 分钟（低置信度自动转人工）", "置信度 <0.75 自动进人工复核队列并推送专家。"),
    ("备件满足率", "——", "≥98%", "ERP 备件联动 + 跨仓调拨 ETA 前置提示。"),
]
header_row(ws, r, ["指标", "基线", "目标", "本项目落地口径"] + [""] * 7)
r += 1
for e in extra:
    body_cell(ws, r, 1, e[0], font=BODY_B)
    ws.merge_cells(start_row=r, start_column=1, end_row=r, end_column=2)
    body_cell(ws, r, 3, e[1], align=CENTER)
    ws.merge_cells(start_row=r, start_column=3, end_row=r, end_column=5)
    body_cell(ws, r, 6, e[2], align=CENTER)
    ws.merge_cells(start_row=r, start_column=6, end_row=r, end_column=8)
    body_cell(ws, r, 9, e[3])
    ws.merge_cells(start_row=r, start_column=9, end_row=r, end_column=11)
    ws.row_dimensions[r].height = 36

# =====================================================================
# Sheet 4：停机成本与年度收益测算（可调参数）
# =====================================================================
ws = wb.create_sheet("4-停机成本与收益测算")
title_row(ws, "四、停机成本测算与年度收益反推（黄底为可调假设参数，灰底为公式）", 6)
ws.column_dimensions["A"].width = 34
ws.column_dimensions["B"].width = 20
ws.column_dimensions["C"].width = 20
ws.column_dimensions["D"].width = 60
ws.column_dimensions["E"].width = 16
ws.column_dimensions["F"].width = 22

YEL = PatternFill("solid", fgColor="FFF2CC")
GRY = PatternFill("solid", fgColor="EDEDED")
BLU = PatternFill("solid", fgColor="DDEBF7")


def kv(row, key, val, note, fmt=None, formula=False):
    body_cell(ws, row, 1, key, font=BODY_B)
    c = body_cell(ws, row, 2, val, align=CENTER, fill=GRY if formula else YEL)
    if fmt:
        c.number_format = fmt
    ws.merge_cells(start_row=row, start_column=3, end_row=row, end_column=6)
    body_cell(ws, row, 3, note)
    ws.row_dimensions[row].height = 32


def section(row, text):
    ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=6)
    c = ws.cell(row=row, column=1, value=text)
    c.font = BODY_B
    c.fill = BLU
    c.alignment = WRAP


section(2, "4.1 停机成本单价（母胎口径：港口/矿山主要起升设备意外停机成本 15,000~30,000 元/小时）")
kv(3, "停机成本下限（元/小时）", 15000, "母胎原文下限", "#,##0")
kv(4, "停机成本上限（元/小时）", 30000, "母胎原文上限", "#,##0")
kv(5, "测算采用值（元/小时）", 20000, "取区间中值 20,000 元/h，作为“单台起升设备停机 1 小时”的机会成本", "#,##0")

section(7, "4.2 工时折算（把 ROI 的“时间”翻译成“钱”）")
kv(8, "一线技术员人工成本（元/小时）", 85, "按 1,400 人、年综合人力成本 20 万/人、年有效工时 1,760 h 反推（假设）", "#,##0")
kv(9, "专家人工成本（元/小时）", 260, "资深技师/总工约为一线 3 倍（假设）", "#,##0")
kv(10, "单台设备年故障次数（次/年）", 6, "教学示例假设，须以 EAM 近 12 个月历史工单校准", "0")
kv(11, "在管关键起升/主传动设备数（台）", 800, "3.2 万台中的“关键设备”按 2.5% 估，须以设备台账校准", "#,##0")

section(13, "4.3 单次故障经济性对比（公式：引用 Sheet3 的 ROI 基线/目标）")
header_row(ws, 14, ["测算项", "智能化前（As-Is）", "智能化后（To-Be）", "公式与含义", "单次节省", "年化收益（关键设备）"])
rows4 = [
    ("故障定位耗时（小时）", "='3-ROI六项指标核算'!D3/60", "='3-ROI六项指标核算'!E3/60",
     "Sheet3 定位时长 ÷ 60（47 min → 3.2 min）", "=B15-C15", "=E15*$B$10*$B$11"),
    ("修复工时（MTTR，小时）", "='3-ROI六项指标核算'!D4", "='3-ROI六项指标核算'!E4",
     "Sheet3 MTTR（6.8 h → 2.6 h）", "=B16-C16", "=E16*$B$10*$B$11"),
]
r = 15
for (name, a, b, note, save, annual) in rows4:
    body_cell(ws, r, 1, name, font=BODY_B)
    body_cell(ws, r, 2, a, align=CENTER, fill=GRY).number_format = "0.00"
    body_cell(ws, r, 3, b, align=CENTER, fill=GRY).number_format = "0.00"
    body_cell(ws, r, 4, note)
    body_cell(ws, r, 5, save, align=CENTER, fill=GRY).number_format = "0.00"
    body_cell(ws, r, 6, annual, align=CENTER, fill=GRY).number_format = "#,##0"
    ws.row_dimensions[r].height = 32
    r += 1

body_cell(ws, 17, 1, "停机机会损失（元/次）", font=BODY_B)
body_cell(ws, 17, 2, "=B16*$B$5", align=CENTER, fill=GRY).number_format = "#,##0"
body_cell(ws, 17, 3, "=C16*$B$5", align=CENTER, fill=GRY).number_format = "#,##0"
body_cell(ws, 17, 4, "修复工时 × 停机单价 20,000 元/h（定位时长已含在 MTTR 内，不重复计费）")
body_cell(ws, 17, 5, "=B17-C17", align=CENTER, fill=GRY).number_format = "#,##0"
body_cell(ws, 17, 6, "=E17*$B$10*$B$11", align=CENTER, fill=GRY).number_format = "#,##0"
ws.row_dimensions[17].height = 32

body_cell(ws, 18, 1, "排查+修复人力成本（元/次）", font=BODY_B)
body_cell(ws, 18, 2, "=B15*$B$8+B16*$B$8", align=CENTER, fill=GRY).number_format = "#,##0"
body_cell(ws, 18, 3, "=C15*$B$8+C16*$B$8", align=CENTER, fill=GRY).number_format = "#,##0"
body_cell(ws, 18, 4, "（定位时长 + MTTR）× 一线人工 85 元/h")
body_cell(ws, 18, 5, "=B18-C18", align=CENTER, fill=GRY).number_format = "#,##0"
body_cell(ws, 18, 6, "=E18*$B$10*$B$11", align=CENTER, fill=GRY).number_format = "#,##0"
ws.row_dimensions[18].height = 32

body_cell(ws, 19, 1, "合计单次节省（元/次）", font=RED)
body_cell(ws, 19, 2, "=B17+B18", align=CENTER, fill=GRY).number_format = "#,##0"
body_cell(ws, 19, 3, "=C17+C18", align=CENTER, fill=GRY).number_format = "#,##0"
body_cell(ws, 19, 4, "停机机会损失节省 + 人力节省")
body_cell(ws, 19, 5, "=B19-C19", font=RED, align=CENTER, fill=GRY).number_format = "#,##0"
body_cell(ws, 19, 6, "=E19*$B$10*$B$11", font=RED, align=CENTER, fill=GRY).number_format = "#,##0"
ws.row_dimensions[19].height = 34

wb.save(OUT)
print("sheet4a ok")

section(21, "4.4 二次返修与复发损失（用复发率 28% → 9% 折算）")
kv(22, "单次二次返修平均损失（元/次）", 96000, "按 MTTR 2.6 h × 停机 20,000 元/h + 人工与备件 44,000 元估算（假设）", "#,##0")
body_cell(ws, 23, 1, "年复发次数（As-Is / To-Be）", font=BODY_B)
body_cell(ws, 23, 2, "=$B$10*$B$11*'3-ROI六项指标核算'!D7", align=CENTER, fill=GRY).number_format = "0"
body_cell(ws, 23, 3, "=$B$10*$B$11*'3-ROI六项指标核算'!E7", align=CENTER, fill=GRY).number_format = "0"
body_cell(ws, 23, 4, "故障次数 × 复发率（Sheet3 第 5 项）")
body_cell(ws, 23, 5, "=B23-C23", align=CENTER, fill=GRY).number_format = "0"
body_cell(ws, 23, 6, "=(B23-C23)*$B$22", align=CENTER, fill=GRY).number_format = "#,##0"
ws.row_dimensions[23].height = 32

section(25, "4.5 年度收益汇总（关键设备 800 台口径）")
body_cell(ws, 26, 1, "故障处置时间节省收益（元/年）", font=BODY_B)
ws.merge_cells(start_row=26, start_column=2, end_row=26, end_column=5)
body_cell(ws, 26, 2, "= 4.3 合计单次节省的年化值（见 F19）")
body_cell(ws, 26, 6, "=F19", font=RED, align=CENTER, fill=GRY).number_format = "#,##0"
body_cell(ws, 27, 1, "复发损失减少收益（元/年）", font=BODY_B)
ws.merge_cells(start_row=27, start_column=2, end_row=27, end_column=5)
body_cell(ws, 27, 2, "= 4.4 复发次数差 × 单次返修损失（见 F23）")
body_cell(ws, 27, 6, "=F23", font=RED, align=CENTER, fill=GRY).number_format = "#,##0"
body_cell(ws, 28, 1, "年化总收益（元/年，关键设备口径）", font=RED)
ws.merge_cells(start_row=28, start_column=2, end_row=28, end_column=5)
body_cell(ws, 28, 2, "对外汇报须标注“关键设备 2.5% 子集 + 全部假设参数”，禁止放大到 3.2 万台全量。")
body_cell(ws, 28, 6, "=F26+F27", font=RED, align=CENTER, fill=GRY).number_format = "#,##0"
ws.row_dimensions[28].height = 34

ws.merge_cells(start_row=30, start_column=1, end_row=33, end_column=6)
c = ws.cell(row=30, column=1, value=(
    "⚠ 敏感度提示（答辩必讲）：本测算对两个参数最敏感——①停机单价（将 15,000 / 20,000 / 30,000 三档分别代入 B5 即得区间）；"
    "②年故障次数（6 次/台为假设，须用 EAM 近 12 个月工单校准）。\n"
    "因此本表只以“区间 + 假设清单”形式给出结论，不做单点承诺；立项后第一件事是从 MES/EAM 拉取 12 个月真实工单复核基线，"
    "这也正是验收标准“MTTR 与《MTTR与MTBF月度统计示例.md》口径一致、数字可复算”的要求。\n"
    "另：若客户追问“为什么不是 3.2 万台全量”——只有停机成本 15,000~30,000 元/h 的关键起升/主传动设备适用本模型，"
    "普通辅机停机不产生等额机会损失，混算会虚高收益。"))
c.font = BODY
c.alignment = WRAP
c.fill = PatternFill("solid", fgColor="FFF9E6")


# =====================================================================
# Sheet 5：口径说明与数据来源
# =====================================================================
ws = wb.create_sheet("5-口径与数据来源")
title_row(ws, "五、口径界定与数据来源（数字可复算、不粉饰）", 4)
header_row(ws, 2, ["序号", "口径 / 争议点", "本项目界定（结论）", "依据与取证方式"], [6, 30, 66, 52])

prov = [
    (1, "“教学 17 份”与“母胎 12,000 份”口径如何界定",
     "两者不是同一量纲，不可混用：12,000+ 份 = 客户 20 年存量文档（PDF/Word/扫描件/图纸）的真实规模，用于说明“知识孤岛有多严重”；"
     "17 份 = 开源仓库 Electrical-Equipment-Maintenance-System 的 8 个目录 17 篇标准 Markdown 文档，是本项目的“技术验证数据底座”，"
     "用 100% 可控的干净数据把“解析→锚点分块→入库→检索→推理→飞轮”全链路跑通。",
     "①仓库 README 自述“全包共 19 个 Markdown 文档：8 个模块目录 17 篇 + README + resume”；"
     "②本表 Sheet 数据由 GitHub API 逐个目录枚举核对（见交付物 2 Sheet1 的 17 行清单）；③母胎案例页披露 12,000+ 份。"),
    (2, "为什么以“文档”而不是“代码”作数据底座",
     "因为母胎要解决的是“经验与制度的检索与推理”，其载体本来就是文档与台账；仓库定位声明亦写明“不含仿真软件、可执行代码或交互系统”。"
     "本项目用该文档包做解析与检索验证，用 Mock 的 SCADA/ERP/EAM 数据做工具调用验证。",
     "仓库 README“项目定位声明（这是什么 / 不是什么）”一节。"),
    (3, "ROI 数据性质",
     "6 项 ROI 的 As-Is / To-Be 全部取自母胎案例页对外披露值，属“客户案例口径”，本项目不做二次承诺；"
     "金额测算（Sheet4）为工程假设，已在黄底单元格逐项标注。",
     "母胎案例页指标区；Sheet4 的假设清单。"),
    (4, "MTTR 口径一致性",
     "MTTR = Σ(发现报障至试车验收合格的历时)/故障次数，与《MTTR与MTBF月度统计示例.md》一致；"
     "仓库示例月 MTTR ≈ 2.06 h 并如实判定“未达 ≤2 h 目标”——本项目引用该示例时同样保留“未达标”结论，不粉饰。",
     "仓库 README FAQ Q3 + 《台账与票样/MTTR与MTBF月度统计示例.md》。"),
    (5, "故障复发率口径差异",
     "母胎 28%→9% 与仓库 KPI“故障重复率 ≤3%”不是同一统计口径（前者为客户全设备历史基线，后者为工厂内部目标值）；"
     "本项目统一采用母胎 28%→9%，并在交付物 2 中把 ≤3% 作为未来收紧目标。",
     "母胎案例页 vs 仓库 README“四、关键维保指标（KPI）”。"),
    (6, "新员工上手周期单位",
     "基线 6~12 个月 → 目标 6 周；Sheet3 以“月”为单位时取中位数 9 个月，目标 6 周 ÷ 4.345 = 1.4 个月，"
     "换算过程写在 Sheet3 第 10 列，避免“6 周”被误读为 6 个月。",
     "母胎案例页；Excel 公式复算。"),
    (7, "设备数量口径（3.2 万台 vs 800 台）",
     "3.2 万台为在管设备总量（含辅机）；停机成本模型只适用于 15,000~30,000 元/h 的关键起升/主传动设备（按 2.5% 估得 800 台）。"
     "禁止用 3.2 万台全量乘停机单价。",
     "母胎案例页（3.2 万台）+ Sheet4 B11 假设。"),
    (8, "安全红线条款来源",
     "LOTO 与十条红线的引用一律指向《制度文件/电气安全红线十条.md》原文条款号，不允许 Agent 自由发挥；"
     "例：第 3 条“停电作业五步一步不缺：停电→验电→放电→挂接地线→挂牌上锁”。",
     "仓库《制度文件/电气安全红线十条.md》第 1~10 条（本表 Sheet6 附条款映射）。"),
    (9, "备件编码规则",
     "仓库《备件安全库存表.md》只给“序号 1~27 + 名称 + 型号”，无物料编码；本项目为满足 ERP 接口契约，"
     "自定义 SP-{大类}-{小类}-{序号} 编码（如 SP-INV-FUSE-01），并保留原始型号字段做双主键映射，避免与客户真实编码冲突。",
     "仓库《备件管理/备件安全库存表.md》27 行；交付物 2 的 erp_spare_inventory.json。"),
    (10, "Scada-LTS 测点 xid 性质",
     "仓库数据集不含 SCADA 点表；xid 由本项目按“设备-系统-测点”规则自定义（如 DP_INVERTER_01_DC_VOLT），"
     "需在 Scada-LTS 中按同名 xid 建点后才能真正联调，属“契约先行、数据后置”的工程约定。",
     "工单原文示例 DP_INVERTER_01_DC_VOLT；Scada-LTS REST 以 xid 为唯一定位键（PointValueAPI 源码）。"),
]
r = 3
for row in prov:
    for i, v in enumerate(row, start=1):
        body_cell(ws, r, i, v, font=BODY_B if i == 2 else BODY,
                  align=CENTER if i == 1 else WRAP,
                  fill=ALT_FILL if r % 2 == 1 else None)
    ws.row_dimensions[r].height = 92
    r += 1

# =====================================================================
# Sheet 6：验收自检清单
# =====================================================================
ws = wb.create_sheet("6-验收自检清单")
title_row(ws, "六、交付物 1 验收红线自检（对照工单“最低强制验收标准”）", 5)
header_row(ws, 2, ["序号", "验收红线（原文）", "本表落点", "自检结论", "复核方法"],
           [6, 50, 34, 12, 56])
checks = [
    (1, "完整还原母胎 3 类角色", "Sheet1 第 3~5 行：R1 一线运维技术员 / R2 资深维修专家 / R3 运维调度主管，"
     "角色特征与业务职责逐字承接母胎原表，并补充规模画像、作业场景、核心诉求、模块映射", "通过",
     "对照工单页面角色表逐格核对；角色名称、人数（1,400+）、年龄（52 岁）一致。"),
    (2, "完整还原母胎 4 大业务痛点", "Sheet2 第 3~6 行：P1 依赖个人经验 / P2 知识孤岛 / P3 工单流转无智能化 / P4 应急无程序+安全失控，"
     "每条含量化证据、根因、可验收设计目标", "通过",
     "对照母胎案例页“三大核心挑战 + 痛点分析 1/2/3”逐条映射；P4 由工单第三节 Know-how（停机成本、LOTO）补充。"),
    (3, "100% 对齐 6 大 ROI 指标账单（定位时长 47m→3.2m）", "Sheet3 第 3 行", "通过",
     "Sheet3 D3=47、E3=3.2；I 列偏差公式 = 0；红线校准值 H3=3.2。"),
    (4, "MTTR 6.8h→2.6h", "Sheet3 第 4 行", "通过", "D4=6.8、E4=2.6；偏差 = 0。"),
    (5, "独立处置率 34%→81%", "Sheet3 第 5 行", "通过", "D5=34、E5=81；提升幅度公式 =(E-D)/D = 138.2%（母胎原文“提升 138%”）。"),
    (6, "工单流转周期 4.1d→1.3d", "Sheet3 第 6 行", "通过", "D6=4.1、E6=1.3；降幅 =(D-E)/D = 68.3%。"),
    (7, "复发率 28%→9%", "Sheet3 第 7 行", "通过", "D7=28、E7=9；降幅 = 67.9%（母胎原文 68%）。"),
    (8, "新员工上手周期 6~12 月→6 周", "Sheet3 第 8 行", "通过", "基线取中位 9 个月；目标 1.4 个月（6 周），降幅 84.4%（母胎原文 85%）。"),
    (9, "文件格式要求 .pdf + .xlsx", "本文件为 .xlsx；同名 .pdf 由本表导出的《母胎产品业务解构与ROI业务账核算报告.pdf》提供", "通过",
     "同目录下两个文件同名不同后缀。"),
]
r = 3
for row in checks:
    for i, v in enumerate(row, start=1):
        body_cell(ws, r, i, v, font=BODY_B if i == 2 else BODY,
                  align=CENTER if i in (1, 4) else WRAP,
                  fill=ALT_FILL if r % 2 == 1 else None)
    ws.row_dimensions[r].height = 56
    r += 1

wb.save(OUT)
print("all sheets ok ->", OUT)

wb.save(OUT)
print("sheet4 ok")

print("sheet1 ok")
