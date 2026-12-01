"""故障诊断服务：黑话归一 → 案例匹配 → SCADA 校验 → 安全守卫 → 6 要素组装 → ERP 核件 → EAM 派工。

对应 PRD 第三节 LangGraph 节点：normalize / retrieve / graph_reason / scada_verify /
safety_guard / compose / dispatch，每步写入 trace 便于白盒复算。
"""
from __future__ import annotations

import re
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import requests

from scada_connector.client import ScadaClient, ScadaError
from scada_connector.config import (
    CODE_ROOT,
    DiagnosisWeights,
    EamConfig,
    ErpConfig,
    ScadaConfig,
    Thresholds,
)

from .pipeline import DiagnosisPipelineMixin
from .safety_guard import SafetyGuard

# 设计资料目录（只读引用，不修改）
DESIGN_DIR = Path(__file__).resolve().parents[3] / "设计"
DICT_PATH = DESIGN_DIR / "工业黑话与规范术语映射词典V1.0.json"

# 置信度公式中"SCADA 不可用"时的上限，强制转人工
DEGRADED_CAP = 0.74

# LOTO 首条模板：五要素 + 量化判据一次性给全
LOTO_ACTION = (
    "【强制高压 LOTO】断开上一级电源刀闸完成停电（断电）→ 验电确认无压 → 挂接地线（接地）"
    "→ 母线电容放电 ≥15 分钟，实测残压 <36V 方可开柜 → 挂牌上锁并专人监护"
)

# 三个内置场景：案例锚点、SCADA 判据、维修步骤、备件与工时
SCENARIOS: List[Dict[str, Any]] = [
    {
        "id": "ERR04",
        "keywords": ["04", "过流", "跳红灯", "igbt", "过热", "过电流"],
        "fault_type": "主起升变频器过流故障",
        "fault_code": "ERR04",
        "root_cause": "逆变侧 IGBT 模块过热击穿或输出电缆对地绝缘破损",
        "case_source": "50个故障案例库.md",
        "case_section": "案例 21｜伺服使能即报过流",
        "match_rate": 0.94,
        "graph_score": 1.0,
        "scada_rule": {"xid": "DP_INVERTER_01_TEMP", "support_if": "gt", "value": 85},
        "steps": [
            LOTO_ACTION,
            "用 500V 兆欧表测输出电缆 U/V/W 相间及对地绝缘，应 ≥5MΩ",
            "红外测温检查 IGBT 散热器与风扇运转，确认同回路三相温差 ≤15K",
            "更换 IGBT 模块并复核驱动板门极电阻（18~22Ω）与吸收电容",
        ],
        "spares": [("SP-INV-IGBT-03", 1), ("SP-INV-FUSE-01", 2)],
        "hours": 2.5,
        "urgency": "P1",
        "skill": "高压电工持证",
    },
    {
        "id": "ERR02",
        "keywords": ["02", "欠压", "母线电压低", "undervoltage"],
        "fault_type": "变频器直流母线欠压保护",
        "fault_code": "ERR02",
        "root_cause": "进线电源瞬时跌落或母线电容容量衰减导致直流母线欠压",
        "case_source": "50个故障案例库.md",
        "case_section": "案例 23｜伺服报欠压",
        "match_rate": 0.88,
        "graph_score": 1.0,
        # 期望欠压（<480V），实测落在 480~620V 正常区间即判"冲突"
        "scada_rule": {"xid": "DP_INVERTER_01_DC_VOLT", "support_if": "in_range", "value": [480, 620]},
        "steps": [
            LOTO_ACTION,
            "测量进线三相电压与相序，记录 24h 电压跌落事件，确认是否存在瞬时失压",
            "断电后测量母线电容容量与均压电阻，容量衰减 >20% 判定失效",
            "复核变频器欠压保护阈值与减速时间参数，避免再生能量不足误报",
        ],
        "spares": [],
        "hours": 1.5,
        "urgency": "P2",
        "skill": "高压电工持证",
    },
    {
        "id": "KM1",
        "keywords": ["km1", "接触器", "打火", "吸不上", "触头", "线圈", "缺相"],
        "fault_type": "交流接触器主触头烧蚀/线圈欠压",
        "fault_code": "KM1",
        "root_cause": "主触头烧蚀导致接触电阻增大，电机缺相运行引发绕组温升",
        "case_source": "50个故障案例库.md",
        "case_section": "案例 02｜电机缺相运行",
        "match_rate": 0.93,
        "graph_score": 0.5,
        "scada_rule": {"xid": "DP_MOTOR_01_TEMP", "support_if": "gt", "value": 115},
        "steps": [
            LOTO_ACTION,
            "拆开接触器灭弧罩检查主触头烧蚀情况，触头磨损超 1/3 必须更换",
            "测量线圈电压（AC220V±10%）与辅助触点通断，排查控制回路虚接",
            "更换同型号接触器与热继电器，紧固主回路端子至规定力矩",
            "送电后空载试运行，测量三相电流不平衡度 ≤10%",
        ],
        "spares": [("SP-CON-LC1D18", 1), ("SP-THR-LRD16", 1)],
        "hours": 2.0,
        "urgency": "P1",
        "skill": "低压电工持证",
    },
]


class FaultDiagnosisService(DiagnosisPipelineMixin):
    """诊断编排器：一次 diagnose 调用完成从提问到派工的全链路。"""

    def __init__(
        self,
        scada: Optional[ScadaClient] = None,
        erp_url: str = ErpConfig.BASE_URL,
        eam_url: str = EamConfig.BASE_URL,
        guard: Optional[SafetyGuard] = None,
        weights: Optional[DiagnosisWeights] = None,
    ) -> None:
        self.scada = scada or ScadaClient()
        self.erp_url = erp_url.rstrip("/")
        self.eam_url = eam_url.rstrip("/")
        self.guard = guard or SafetyGuard()
        self.weights = weights or DiagnosisWeights()
        self._dict_entries = self._load_dictionary()

    # ------------------------------------------------------------------ 工具
    @staticmethod
    def _load_dictionary() -> List[Dict[str, Any]]:
        """加载 56 组黑话词典；文件缺失时降级为空表（不阻断诊断）。"""
        import json

        try:
            raw = json.loads(DICT_PATH.read_text(encoding="utf-8"))
            return raw.get("entries", [])
        except OSError:
            return []

    def _erp_get(self, path: str, params: Dict[str, Any]) -> Dict[str, Any]:
        """调用 ERP 接口，失败抛 requests 异常由上层降级。"""
        resp = requests.get(f"{self.erp_url}{path}", params=params, timeout=ErpConfig.TIMEOUT)
        resp.raise_for_status()
        return resp.json()

    # -------------------------------------------------------------- normalize
    def normalize(self, query: str) -> Dict[str, Any]:
        """黑话归一 + 故障码抽取（不改写用户原话，只产出结构化标签）。"""
        text = query.lower()
        hits = [e for e in self._dict_entries if e["slang"].lower() in text]
        # ① 直接正则抽取（ERR04 / KM1 / QF2 / BF）
        codes = set(re.findall(r"ERR\d{2}|KM\d{1,2}|QF\d{1,2}|BF", query.upper()))
        # ② 词典命中后从 code_or_component 补抽（覆盖"报04""报02"这类口语写法）
        for h in hits:
            codes.update(re.findall(r"ERR\d{2}|KM\d{1,2}|QF\d{1,2}|BF", h["code_or_component"].upper()))
        terms = [e["standard_term"] for e in hits]
        # 词典未命中时用原文关键词兜底，标记 unmatched 方便复盘
        return {
            "terms": terms,
            "codes": sorted(codes),
            "slang_hits": [{"id": h["id"], "slang": h["slang"], "standard_term": h["standard_term"],
                            "case_ref": h["case_ref"]} for h in hits],
            "unmatched": not hits and not codes,
        }

    # ---------------------------------------------------------------- 案例选择
    def select_case(self, query: str, normalized: Dict[str, Any]) -> Dict[str, Any]:
        """按故障码优先、关键词次之匹配内置案例（模拟混合检索 + 图谱锚定）。"""
        text = (query + " " + " ".join(normalized["terms"])).lower()
        for code in normalized["codes"]:
            for s in SCENARIOS:
                if s["fault_code"] == code:
                    return s
        best, best_score = SCENARIOS[0], -1
        for s in SCENARIOS:
            score = sum(1 for kw in s["keywords"] if kw in text)
            if score > best_score:
                best, best_score = s, score
        return best

    # ------------------------------------------------------------ SCADA 校验
    def verify_scada(self, scenario: Dict[str, Any]) -> Tuple[float, Dict[str, Any], bool]:
        """取实测值并判定支持/冲突/无数据，返回 (v_scada, 证据, 是否降级)。"""
        rule = scenario["scada_rule"]
        try:
            res = self.scada.get_latest_values(Thresholds.core_xids())
            measured = {v["xid"]: v for v in res["values"]}
        except ScadaError as exc:
            # 接口不可用：v_scada 记 0.5，并触发置信度上限 0.74 的人工分流
            return 0.5, {"degraded": True, "reason": str(exc)}, True

        point = measured.get(rule["xid"], {})
        value = float(point.get("value", 0))
        if rule["support_if"] == "gt":
            supported = value > rule["value"]
        else:  # in_range：落在正常区间即与"欠压"根因冲突
            low, high = rule["value"]
            supported = not (low <= value <= high)
        meta = Thresholds.get(rule["xid"])
        evidence = {
            "source": "Scada-LTS",
            "metric": rule["xid"],
            "value": f"{value}{meta['unit']}（正常范围 {meta['normal_range'][0]}~{meta['normal_range'][1]}{meta['unit']}）",
            "support": supported,
            "comparison": rule["support_if"],
        }
        # 支持 = 1；冲突 = 0（文本像但现场不符，压置信度）
        return (1.0 if supported else 0.0), evidence, False

    # ------------------------------------------------------------- 安全与装配
    def check_steps(self, steps: List[str]) -> Tuple[bool, List[str]]:
        """把动作文本列表包装成步骤对象后交安全守卫校验（供外部与单测复用）。"""
        wrapped = [
            {
                "step_order": idx + 1,
                "is_safety_warning": idx == 0,
                "warning_source": "电气安全红线十条.md 第3条" if idx == 0 else "",
                "action": text,
            }
            for idx, text in enumerate(steps)
        ]
        return self.guard.validate(wrapped)

    def _build_steps(self, scenario: Dict[str, Any]) -> List[Dict[str, Any]]:
        """把场景动作文本组装为标准步骤对象，首条固定为 LOTO 安全警告。"""
        steps = []
        for idx, text in enumerate(scenario["steps"], start=1):
            steps.append(
                {
                    "step_order": idx,
                    "is_safety_warning": idx == 1,
                    "warning_source": "电气安全红线十条.md 第3条" if idx == 1 else "",
                    "action": text,
                }
            )
        return steps

    def check_spares(self, scenario: Dict[str, Any], site_id: str) -> Dict[str, Any]:
        """ERP 核备件：返回预占明细、缺件标记与调拨草稿。"""
        items, shortage, draft = [], False, None
        for part_no, qty in scenario["spares"]:
            stock = self._erp_get("/api/erp/v1/spare/stock", {"part_no": part_no, "site_id": site_id})
            local = stock["local_stock"]
            status = "INSTOCK" if local >= qty else "TRANSFER"
            if stock["is_shortage"] or status != "INSTOCK":
                shortage = True
            items.append(
                {
                    "part_no": part_no,
                    "part_name": stock["name"],
                    "quantity": qty,
                    "bin_location": stock["bin_location"],
                    "stock_status": status,
                    "local_stock": local,
                    "safety_stock": stock["safety_stock"],
                    "is_shortage": stock["is_shortage"],
                }
            )
            # 缺件：从跨仓中挑库存最充足的一仓生成调拨草稿
            if shortage and draft is None and stock.get("cross_warehouse"):
                source = max(stock["cross_warehouse"], key=lambda w: w["stock"])
                resp = requests.post(
                    f"{self.erp_url}/api/erp/v1/spare/transfer_draft",
                    json={"part_no": part_no, "from_site": source["site"], "to_site": site_id, "quantity": qty},
                    timeout=ErpConfig.TIMEOUT,
                )
                resp.raise_for_status()
                draft = resp.json()
        return {"spares": items, "shortage": shortage, "draft": draft}

    def dispatch(self, workorder: Dict[str, Any]) -> Dict[str, Any]:
        """调用 EAM 建单派工；接口异常时返回本地草稿并标记失败。"""
        try:
            resp = requests.post(
                f"{self.eam_url}/api/eam/v1/workorder/create_and_dispatch",
                json={"workorder": workorder, "operator": "diagnosis-agent"},
                timeout=EamConfig.TIMEOUT,
            )
        except requests.RequestException as exc:
            return {"ok": False, "error": str(exc), "status": "EAM_UNAVAILABLE"}
        if resp.status_code >= 400:
            return {"ok": False, "error": resp.text, "status": "REJECTED"}
        return {"ok": True, **resp.json()}
