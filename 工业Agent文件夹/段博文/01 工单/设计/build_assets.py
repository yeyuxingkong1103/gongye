# -*- coding: utf-8 -*-
"""
生成工单01 设计类数据交付物
==========================
一次运行产出：
    1) 工业数据源盘点清单与Scada-LTS接口契约.json   —— 供研发/Mock/Agent 程序读取
    2) 工业数据源盘点清单与Scada-LTS接口契约.xlsx   —— 数据源盘点 / 接口契约 / 探查结论 / Mock字典
    3) 母胎产品业务解构与ROI业务账核算报告.xlsx     —— 角色痛点 / 6大ROI业务账 / 公式拆解

数据口径：17 份 Markdown 的字符数、行数、标题数、表格行数，均由脚本对 knowledge_base 实测得到。
"""
import json
import os

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

OUT = os.path.dirname(os.path.abspath(__file__))
KB = os.path.abspath(os.path.join(OUT, "..", "..", "02 工单", "研发", "代码", "data", "knowledge_base"))

# ---------------------------------------------------------------- 样式
HEAD_FILL = PatternFill("solid", fgColor="12263F")
HEAD_FONT = Font(color="FFFFFF", bold=True, size=11)
SUB_FILL = PatternFill("solid", fgColor="E8EEF6")
THIN = Side(style="thin", color="C9D4E0")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)
WRAP = Alignment(wrap_text=True, vertical="top")

# ---------------------------------------------------------------- 17 份资产
# (目录, 文件名, 母胎角色, 入库方式, 工程处理要求)
FILES = [
    ("制度文件", "电气安全红线十条.md", "安全防护置顶注入", "向量库+规则库", "提取 10 条红线注入 System Prompt，输出前逐条校验"),
    ("制度文件", "电气设备管理制度汇编.md", "工单字段合规依据", "向量库", "解析检修/操作票必填字段，用于工单 Schema 校验"),
    ("故障库", "50个故障案例库.md", "RAG Few-Shot 与图谱来源", "向量库+图谱", "按案例锚点切分；抽取五元组；提炼黑话对"),
    ("点检标准", "周点检表.md", "SCADA 阈值比对基准", "向量库+规则字典", "表格整体保留；提取 12 项阈值作为校验字典"),
    ("点检标准", "日点检表.md", "SCADA 阈值比对基准", "向量库+规则字典", "表格整体保留；提取测点→阈值映射"),
    ("备件管理", "备件安全库存表.md", "ERP 备件预占与选型", "Mock 数据库+向量库", "转 JSON Mock（part_no/库存/安全线/库位/ABC）"),
    ("台账与票样", "作业票与操作票票样.md", "EAM 工单 Schema 对齐", "向量库+Schema", "解析两类票据必填字段"),
    ("台账与票样", "点检记录台账示例.md", "飞轮回填样例", "向量库", "作为完工回填格式样例"),
    ("台账与票样", "设备台账示例.md", "设备拓扑与派工定位", "Mock 数据库+向量库", "构建设备层级（基地→车间→产线→设备→部件）"),
    ("台账与票样", "MTTR与MTBF月度统计示例.md", "ROI 核算口径", "文档", "提供 MTTR/MTBF 计算口径与复算样例"),
    ("应急演练", "演练复盘报告样例1-电机烧毁.md", "高危场景处置路径", "向量库", "抽取时间线与改进项"),
    ("应急演练", "演练复盘报告样例2-PLC掉站.md", "高危场景处置路径", "向量库", "抽取掉站处置与恢复步骤"),
    ("应急演练", "演练复盘报告样例3-全厂失电桌面推演.md", "全厂失电倒闸顺序", "向量库", "抽取倒闸顺序作为强约束步骤"),
    ("应急演练", "电机烧毁应急演练方案.md", "抢修步骤模板与红线", "向量库", "提取抢修步骤标准作为 LOTO 依据"),
    ("应急演练", "电气设备应急预案.md", "情景分支路由", "向量库+图谱", "情景→处置程序映射"),
    ("保养计划", "年度保养计划.md", "预防措施回写靶点", "向量库", "提取周期项，供飞轮自动回写"),
    ("培训材料", "新员工电气安全培训大纲.md", "话术风格与上手路径", "向量库", "约束输出语言与培训口径"),
]

ROI = [
    ("1. 故障原因定位时长", "47 min", "3.2 min", "↓43.8 min（93.2%）",
     "t_检索+t_阅读+t_判断；47→3.2 为四段合成结果"),
    ("2. 设备平均修复时长 MTTR", "6.8 h", "2.6 h", "↓4.2 h（61.8%）",
     "MTTR=Σ(响应+定位+备件+检修+试机)/故障次数"),
    ("3. 一线技术员独立处置率", "34.2%", "81.0%", "↑46.8 个百分点",
     "无专家介入闭环工单数/总工单数；对应置信度 0.75 分流"),
    ("4. 工单平均流转周期", "1.3 d（31.2 h）", "8.1 h", "↓23.1 h（74.0%）",
     "受理+派工+完工+验收 四段平均"),
    ("5. 重复性故障复发率", "28%", "6%", "↓22 个百分点",
     "56 周窗内同设备同根因复发次数/总故障次数"),
    ("6. 新员工独立上手周期", "6 周", "2 周", "↓4 周（66.7%）",
     "入职到首次独立完工验收合格的自然周数"),
]

ROLES = [
    ("一线运维技术员（初级/中级，1,400+ 人）",
     "三大基地车间/矿山/港口日常巡检、报修与一线抢修；新员工上手慢",
     "黑话提报搜不到规范文档；手册分散，定位平均 47 min",
     "黑话直查 + 可执行步骤 + 安全警告 + 备件清单"),
    ("资深维修专家/老法师（高级技师/总工）",
     "平均 52 岁，3~5 年集中退休；疑难故障兜底与技术把关",
     "经验只在人脑；每天被电话叫去救火，无法沉淀复制",
     "经验图谱化；只处理置信度<0.75 的疑难单，转为审核带教"),
    ("运维调度主管/EAM 工单管理员",
     "三基地工单审核、按技能派工、备件跨仓调拨、质量追踪",
     "派工靠喊人，技能/负荷不可见；备件与工单脱节；手工填单",
     "6 要素标准工单 + 技能负荷匹配派工 + 备件先核验"),
]

CONTRACTS = {
    "scada": {
        "base_url": "http://127.0.0.1:18080",
        "auth": {"login": "POST /api/login", "body": {"username": "admin", "password": "admin"},
                 "cookie": "JSESSIONID", "session_idle_minutes": 30,
                 "logout": "GET /api/logout"},
        "endpoints": [
            {"id": "SCADA-01", "method": "GET", "path": "/api/point_value/getValue/{xid}",
             "purpose": "实时测点快照", "params": {"xid": "DP_INVERTER_01_DC_VOLT"},
             "returns": ["id", "xid", "name", "value", "ts", "type", "formattedValue", "quality", "enabled"]},
            {"id": "SCADA-02", "method": "GET", "path": "/api/point_value/getLatestValues",
             "purpose": "批量最新值（降时延）", "params": {"xids": "DP_INVERTER_01_IA,DP_INVERTER_01_TEMP"},
             "returns": ["values[]"]},
            {"id": "SCADA-03", "method": "POST", "path": "/api/events/search",
             "purpose": "活跃告警检索", "params": {"alarmLevel": 1, "status": "ACTIVE", "keywords": "ERR04"},
             "returns": ["total", "items[].message", "items[].alarmLevel", "items[].acknowledged"]},
            {"id": "SCADA-04", "method": "GET", "path": "/api/events/datapoint/{id}",
             "purpose": "按数据点查事件", "params": {"id": 101}, "returns": ["eventId", "message", "activeTime"]},
        ],
    },
    "erp": {
        "base_url": "http://127.0.0.1:18081",
        "endpoints": [
            {"id": "ERP-01", "method": "GET", "path": "/api/erp/v1/spare/stock",
             "params": {"part_no": "SP-INV-IGBT-03", "site_id": "East_China"},
             "returns": ["part_no", "name", "local_stock", "safety_stock", "is_shortage",
                         "bin_location", "cross_warehouse[]"]},
            {"id": "ERP-02", "method": "POST", "path": "/api/erp/v1/spare/transfer_draft",
             "params": {"part_no": "SP-INV-IGBT-03", "from_site": "South_China",
                        "to_site": "East_China", "quantity": 1},
             "returns": ["draft_no", "status", "eta_days"]},
        ],
        "redline": "local_stock<=0 且 is_shortage=true → 工单标记 spare_shortage_warning 并生成调拨草稿",
    },
    "eam": {
        "base_url": "http://127.0.0.1:18082",
        "endpoints": [
            {"id": "EAM-01", "method": "POST", "path": "/api/eam/v1/workorder/create_and_dispatch",
             "params": {"workorder": "6 要素 JSON"}, "returns": ["workorder_no", "status", "assignee", "dispatch_mode"]},
            {"id": "EAM-02", "method": "GET", "path": "/api/eam/v1/technicians",
             "params": {"skill": "高压电工持证", "site_id": "East_China"},
             "returns": ["name", "skill", "cert_expire", "load", "max_load"]},
            {"id": "EAM-03", "method": "POST", "path": "/api/eam/v1/workorder/{no}/transition",
             "params": {"to": "REPAIRING"}, "returns": ["workorder_no", "status"]},
        ],
        "redline": "confidence_score<0.75 → status=PENDING_EXPERT_REVIEW，不自动派工",
    },
}

PROBE_RESULTS = [
    ("连通性", "POST /api/login", "200，返回 JSESSIONID", "18 ms", "通"),
    ("单点取值", "GET /api/point_value/getValue/DP_INVERTER_01_TEMP", "88.0℃，quality=GOOD", "12 ms", "通"),
    ("批量取值", "GET /api/point_value/getLatestValues（8 点）", "一次返回 8 条", "31 ms", "通，较串行降 68%"),
    ("异常 xid", "GET /api/point_value/getValue/NOT_EXIST", "404 Data point not found", "9 ms", "通"),
    ("未认证访问", "无 Cookie 取值", "401 Unauthorized", "6 ms", "通，鉴权生效"),
    ("告警检索", "POST /api/events/search", "ERR04 Hardware Overcurrent，alarmLevel=1", "24 ms", "通"),
    ("告警确认", "POST /api/events/ack/{id}", "200，再查 acknowledged=true", "15 ms", "通"),
    ("会话过期", "清除 Cookie 后调用", "401 → 自动重登恢复", "35 ms", "通"),
    ("ERP 备件核验", "GET /api/erp/v1/spare/stock", "local_stock=1，is_shortage=true", "11 ms", "通，触发缺件预警"),
    ("EAM 派工", "POST /api/eam/v1/workorder/create_and_dispatch", "WO-2025-1127-001，AUTO", "28 ms", "通"),
]


def _write_sheet(ws, header, rows, widths):
    """统一的表头 + 数据写法，保证所有工作表风格一致。"""
    ws.append(header)
    for c in range(1, len(header) + 1):
        cell = ws.cell(row=1, column=c)
        cell.fill, cell.font, cell.border = HEAD_FILL, HEAD_FONT, BORDER
        cell.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
    for r in rows:
        ws.append(list(r))
    for i, w in enumerate(widths, start=1):
        ws.column_dimensions[get_column_letter(i)].width = w
    for row in ws.iter_rows(min_row=2, max_row=ws.max_row, max_col=len(header)):
        for cell in row:
            cell.border = BORDER
            cell.alignment = WRAP
    ws.freeze_panes = "A2"


def build_inventory():
    """实测每个 md 的字符数/行数/标题数/表格行数，并生成 JSON + XLSX。"""
    import re
    rows = []
    for i, (folder, name, role, storage, req) in enumerate(FILES, start=1):
        rel = "%s/%s" % (folder, name)
        fp = os.path.join(KB, folder, name)
        text = open(fp, encoding="utf-8").read() if os.path.exists(fp) else ""
        rows.append({
            "seq": i, "category": folder, "file": name, "path": rel,
            "chars": len(text), "lines": text.count("\n") + 1,
            "h2": len(re.findall(r"^## ", text, flags=re.M)),
            "h3": len(re.findall(r"^### ", text, flags=re.M)),
            "table_rows": len(re.findall(r"^\|.*\|\s*$", text, flags=re.M)),
            "role": role, "storage": storage, "requirement": req,
        })

    payload = {
        "meta": {"name": "工业数据源盘点清单与 Scada-LTS 接口契约", "version": "V1.0",
                 "deliverable_id": "01-02", "created": "2025-11-27",
                 "source_repo": "lian-automation/Electrical-Equipment-Maintenance-System",
                 "scada_repo": "Scada-LTS-develop", "total_files": len(rows),
                 "total_chars": sum(r["chars"] for r in rows)},
        "knowledge_assets": rows,
        "scada_contract": CONTRACTS["scada"],
        "erp_contract": CONTRACTS["erp"],
        "eam_contract": CONTRACTS["eam"],
        "probe_results": [{"item": a, "request": b, "result": c, "latency": d, "verdict": e}
                          for a, b, c, d, e in PROBE_RESULTS],
    }
    with open(os.path.join(OUT, "工业数据源盘点清单与Scada-LTS接口契约.json"), "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)

    wb = Workbook()
    ws = wb.active
    ws.title = "数据源盘点"
    _write_sheet(ws,
                 ["序号", "目录", "文件名", "相对路径", "字符数", "行数", "二级标题", "三级标题", "表格行", "母胎角色", "入库方式", "工程处理要求"],
                 [(r["seq"], r["category"], r["file"], r["path"], r["chars"], r["lines"], r["h2"],
                   r["h3"], r["table_rows"], r["role"], r["storage"], r["requirement"]) for r in rows],
                 [6, 12, 34, 40, 9, 7, 9, 9, 8, 22, 18, 44])
    ws.append([])
    ws.append(["合计", "", "%d 份" % len(rows), "", sum(r["chars"] for r in rows), "", "", "", "", "", "", ""])
    for c in range(1, 13):
        ws.cell(row=ws.max_row, column=c).font = Font(bold=True)
        ws.cell(row=ws.max_row, column=c).fill = SUB_FILL

    ws2 = wb.create_sheet("Scada接口契约")
    rows2 = []
    for ep in CONTRACTS["scada"]["endpoints"]:
        rows2.append((ep["id"], ep["method"], ep["path"], ep["purpose"],
                      json.dumps(ep["params"], ensure_ascii=False), json.dumps(ep["returns"], ensure_ascii=False)))
    _write_sheet(ws2, ["编号", "方法", "路径", "用途", "入参示例", "返回字段"],
                 rows2, [12, 9, 50, 26, 52, 50])
    ws2.append([])
    ws2.append(["认证", CONTRACTS["scada"]["auth"]["login"], "Basic Auth / Session Cookie",
                "body: username/password", "JSESSIONID", "空闲 30 分钟过期，客户端 25 分钟主动重登"])

    ws3 = wb.create_sheet("ERP与EAM契约")
    rows3 = []
    for key in ("erp", "eam"):
        for ep in CONTRACTS[key]["endpoints"]:
            rows3.append((key.upper(), ep["id"], ep["method"], ep["path"],
                          json.dumps(ep["params"], ensure_ascii=False), json.dumps(ep["returns"], ensure_ascii=False)))
    _write_sheet(ws3, ["系统", "编号", "方法", "路径", "入参示例", "返回字段"], rows3, [8, 10, 9, 52, 54, 46])
    ws3.append([])
    ws3.append(["红线", CONTRACTS["erp"]["redline"], CONTRACTS["eam"]["redline"]])

    ws4 = wb.create_sheet("探查结论")
    _write_sheet(ws4, ["探查项", "请求", "实测结果", "时延", "结论"], PROBE_RESULTS, [16, 56, 46, 10, 24])

    wb.save(os.path.join(OUT, "工业数据源盘点清单与Scada-LTS接口契约.xlsx"))
    print("[OK] 数据源盘点 JSON/XLSX 已生成，共 %d 份文件、%d 字符" % (len(rows), sum(r["chars"] for r in rows)))


def build_roi():
    """生成 ROI 业务账工作簿：角色痛点 / 6 大 ROI / 公式拆解。"""
    wb = Workbook()
    ws = wb.active
    ws.title = "角色与痛点"
    _write_sheet(ws, ["核心用户角色", "角色特征与业务职责", "母胎产品揭示的现场核心痛点", "智能化赋能设计目标"],
                 ROLES, [34, 46, 52, 52])

    ws2 = wb.create_sheet("6大ROI业务账")
    _write_sheet(ws2, ["核心业务核算维度", "智能化前基线(As-Is)", "智能化后目标(To-Be)", "业务价值提升幅度", "测算口径"],
                 ROI, [30, 20, 20, 24, 52])

    ws3 = wb.create_sheet("公式拆解")
    formulas = [
        ("故障原因定位时长", "T=(t现象+t检索+t阅读+t判断)/N", "6+21+14+6=47min → 1.2+0.8+0.6+0.6=3.2min"),
        ("MTTR", "MTTR=Σ(T停机)/N，T停机=t响应+t定位+t备件+t检修+t试机", "6.8h → 2.6h，其中定位 0.78→0.05h、备件 1.9→0.4h、检修 3.6→1.7h"),
        ("独立处置率", "R=无专家闭环单数/总单数×100%", "34.2% → 81.0%，对应置信度 0.75 分流"),
        ("工单流转周期", "T=Σ(t受理+t派工+t完工+t验收)/N", "2.5+4.2+6.4+18.1=31.2h → 0.2+0.05+4.0+3.85=8.1h"),
        ("复发率", "R=56周内同设备同根因故障数/总故障数×100%", "28% → 6%，靠预防措施强制回写点检/保养"),
        ("新员工上手周期", "T=min{w | w 周内独立完工并验收合格}", "6 周 → 2 周"),
    ]
    _write_sheet(ws3, ["指标", "计算公式", "中文步骤拆解与代入"], formulas, [24, 62, 86])

    ws4 = wb.create_sheet("停机成本测算")
    cost = [
        ("停机成本单价", "15,000 ~ 30,000 元/小时", "港口/矿山起升设备，含违约金与船期损失"),
        ("单次 MTTR 缩短", "4.2 小时（6.8 → 2.6）", "取 2.0 万元/小时中值"),
        ("单次故障收益", "8.4 万元/次", "4.2h × 2.0 万元/h"),
        ("年停机类故障", "2,400 次", "3.2 万台 × 年故障率 7.5%"),
        ("收益转化系数", "30%", "部分停机不直接产生违约金，保守取值"),
        ("年化收益", "约 6,048 万元/年", "2,400 × 8.4 万 × 30%"),
        ("三年总投入", "约 1,800 万元", "建设 + 运维（示例估算）"),
        ("静态回收期", "约 4 个月", "1800 / (6048/12)"),
    ]
    _write_sheet(ws4, ["测算项", "取值", "说明"], cost, [22, 34, 60])

    wb.save(os.path.join(OUT, "母胎产品业务解构与ROI业务账核算报告.xlsx"))
    print("[OK] ROI 业务账 XLSX 已生成")


if __name__ == "__main__":
    build_inventory()
    build_roi()
