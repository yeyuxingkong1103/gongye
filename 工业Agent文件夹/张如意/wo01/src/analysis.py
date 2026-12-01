"""工单01：母胎产品解构、数据盘点与架构规格 —— 结构化产物生成器。
所有统计来自附件真实数据，母胎设定（ERR04/12000份/3.2万台）显式标 MOCK。"""
from __future__ import annotations
import hashlib
import json
import re
from pathlib import Path

from common.config import KB, ARTIFACTS, MOCK, REAL_KB
from common.retrieval import load_docs


def asset_inventory() -> dict:
    """8 大目录 17+ 份文档盘点：文件名/格式/大小/分类/来源哈希。"""
    docs = load_docs()
    cats: dict[str, list[dict]] = {}
    for d in docs:
        p = KB / d["doc"]
        cat = d["doc"].split("/")[0]
        cats.setdefault(cat, []).append({
            "name": Path(d["doc"]).name, "format": p.suffix.lower().lstrip("."),
            "size_bytes": p.stat().st_size,
            "sha256_12": hashlib.sha256(p.read_bytes()).hexdigest()[:12],
            "source": d["doc"], "data_status": REAL_KB,
        })
    return {
        "total_docs": len(docs),
        "total_categories": len(cats),
        "categories": {k: {"count": len(v), "files": v} for k, v in sorted(cats.items())},
        "note": "统计覆盖 data/knowledge 下 8 大业务目录 17 份业务 MD；README/resume/tools 不计入。",
    }


def fault_case_stats() -> dict:
    """故障案例库 50 例解析：分类、五段式字段覆盖。"""
    t = (KB / "故障库/50个故障案例库.md").read_text(encoding="utf-8")
    cases = re.findall(r"^#+\s*案例\s*(\d+)[:：｜]?\s*(.*)$", t, re.M)
    seg = {k: t.count(k) for k in ["现象", "排查步骤", "根本原因", "处理方案", "预防措施"]}
    return {"total_cases": len(cases),
            "groups": {"电机": cases[0:10], "PLC": cases[10:20], "伺服": cases[20:30],
                       "通讯": cases[30:40], "传感器": cases[40:50]},
            "five_section_counts": seg,
            "err_codes_present": {c: t.count(c) for c in
                                  ["ERR04", "ERR02", "ERR05", "KM1", "QF2", "IGBT", "汇川"]},
            "data_status": REAL_KB,
            "honesty_note": "教学知识库无 ERR04/汇川/IGBT 等母胎代码；母胎案例14为教学外的扩展设定，"
                            "不得声称来源于此文件。"}


def roi_baseline() -> dict:
    """6 大 ROI 指标：母胎目标为设定值(MOCK)，教学基线来自真实数据规模。"""
    inv = asset_inventory()
    return {
        "metrics": [
            {"name": "平均故障诊断时长", "baseline": "人工15~30分钟(母胎设定)", "target": "≤3分钟", "status": MOCK},
            {"name": "Top-3检索准确率", "baseline": "78.0%±2.0%(工单02实测)", "target": "≥91.7%(工单03-2)", "status": "MEASURED"},
            {"name": "单次停机成本", "baseline": "15000~30000元/小时(母胎设定)", "target": "下降30%", "status": MOCK},
            {"name": "一线自助解决率", "baseline": "母胎未给", "target": "≥60%", "status": MOCK},
            {"name": "备件一次到位率", "baseline": "27项备件台账(真实)", "target": "≥85%", "status": "PARTIAL"},
            {"name": "知识沉淀回流率", "baseline": "0(当前无回流)", "target": "≥70%审核通过工单回流", "status": MOCK},
        ],
        "data_scale": {"teaching_docs": inv["total_docs"],
                       "teaching_cases": 50,
                       "mother_corpus": "约12000份(母胎设定，非教学数据)",
                       "mother_devices": "约3.2万台(母胎设定)",
                       "mother_techs": "约1400人(母胎设定)"},
    }


def role_pain_points() -> list[dict]:
    return [
        {"role": "一线维修技师", "pain": "故障码/黑话记不全，翻手册慢；带电误操作风险高",
         "need": "短码精确检索 + 强制LOTO步骤 + 拍照/语音提报", "kpi": "诊断时长、一次修好率"},
        {"role": "设备主管", "pain": "派工靠经验，备件库存不透明，跨仓调拨滞后",
         "need": "技能资质匹配派工 + ERP库存联动 + 状态追踪", "kpi": "MTTR、备件到位率"},
        {"role": "电气专家", "pain": "被重复电话咨询打断，经验难沉淀",
         "need": "低置信度才转人工 + 审核回填 + 知识飞轮", "kpi": "审核工单数、案例沉淀数"},
        {"role": "运维管理员", "pain": "系统上线后质量无监控，出错难定位",
         "need": "全链路Trace + Badcase治理 + 质量门禁", "kpi": "安全拦截率、P95时延"},
    ]


def interfaces() -> dict:
    return {
        "SCADA": {
            "auth": "HTTP Basic / Session Cookie，POST /api/login（本机因无Java未实测，标MOCK）",
            "endpoints": [
                {"method": "GET", "path": "/api/point_value/getValue/{xid}",
                 "fields": ["value", "timestamp", "quality"], "use": "过欠压交叉校验→置信度拉升"},
                {"method": "GET", "path": "/api/events/search?acknowledged=false&alarmLevel={level}",
                 "fields": ["code", "desc", "alarmLevel"], "use": "活跃告警→黑话转写+图谱锚定"},
            ], "status": "MOCK(契约定义，未真实部署)",
        },
        "ERP": {
            "in": ["part_no", "site_id"],
            "out": ["local_stock", "safety_stock", "is_shortage", "bin_location", "cross_warehouse"],
            "redline": "local_stock<=0 且 is_shortage=true → 工单标记备件缺失预警 + 生成跨仓调拨草稿",
            "status": "MOCK",
        },
        "EAM": {
            "endpoint": "POST /api/eam/v1/workorder/create_and_dispatch",
            "six_elements": ["fault_classification", "confidence_score", "evidence_sources",
                             "repair_steps_with_safety", "required_spares", "estimated_hours_and_level"],
            "route_rule": "confidence<0.75 转人工专家审核；>=0.75 自动派工",
            "status": "MOCK",
        },
    }


def blackhole_dict() -> list[dict]:
    return [
        {"slang": "汇川变频器跳红灯报04", "term": "变频器加速运行过电流故障", "code": "ERR04/IGBT"},
        {"slang": "接触器打火吸不上", "term": "交流接触器主触头烧蚀/线圈欠压", "code": "KM1/辅助触点"},
        {"slang": "电机哼哼不转且发烫", "term": "三相异步电动机缺相运行", "code": "缺相/热继电器"},
        {"slang": "PLC从站红灯闪烁掉线", "term": "PROFINET现场总线通信中断", "code": "BF红灯/屏蔽层接触"},
    ]


def mermaid_diagrams() -> dict:
    return {
        "business_swimlane": """```mermaid
flowchart LR
  subgraph 技师
    A[故障提报<br/>文字/语音/拍照] --> B[黑话转写]
  end
  subgraph Agent
    B --> C[增强RAG检索]
    C --> D[SCADA实时校验]
    D --> E[多源证据融合]
    E --> F{置信度≥0.75?}
    F -- 否 --> G[人工专家审核]
    F -- 是 --> H[LOTO安全校验]
    H --> I[结构化诊断JSON]
  end
  subgraph 业务系统
    I --> J[ERP备件核验]
    J --> K[EAM智能派工]
    K --> L[技师完工回填]
    L --> M[专家复核]
    M --> N[脱敏沉淀知识库]
    N -.数据飞轮.-> C
  end
```""",
        "agent_arch": """```mermaid
flowchart TB
  IN[多模态输入层<br/>文本/语音/图像] --> SL[黑话转写层]
  SL --> KB[解析与混合检索层<br/>锚点分块+向量+BM25+图谱]
  KB --> TL[工具调用层<br/>Scada-LTS / ERP / EAM]
  TL --> RS[推理与安全层<br/>LangGraph+置信度+LOTO校验]
  RS --> OUT[结构化JSON工单+数据飞轮]
```""",
    }


def build_all() -> dict:
    result = {
        "work_order": "工单01：产业认知型",
        "asset_inventory": asset_inventory(),
        "fault_case_stats": fault_case_stats(),
        "roi_baseline": roi_baseline(),
        "role_pain_points": role_pain_points(),
        "interfaces": interfaces(),
        "blackhole_dict": blackhole_dict(),
        "diagrams": mermaid_diagrams(),
    }
    p = ARTIFACTS / "wo01_analysis.json"
    p.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


if __name__ == "__main__":
    r = build_all()
    print("文档", r["asset_inventory"]["total_docs"], "案例", r["fault_case_stats"]["total_cases"])
