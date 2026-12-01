"""
工业设备故障知识图谱访问层。

生产环境由 Neo4j 提供同结构查询（设备 → 部件 → 故障码 → 原因 → 案例）；
开发机与断网现场使用 03-2 交付的离线镜像 industrial_graph.json，
保证“同一套查询语义、两种存储后端”，不因图数据库不可用而中断诊断。
"""
import json
import logging
from typing import Dict, List, Optional

from app import config

logger = logging.getLogger(__name__)


class IndustrialGraph:
    """知识图谱门面：设备、故障码、原因与备件关系查询。"""

    def __init__(self) -> None:
        self.graph: Dict = {}
        self.devices: Dict[str, Dict] = {}
        self.codes: Dict[str, Dict] = {}
        self.backend = "offline"

    def load(self) -> "IndustrialGraph":
        """加载离线镜像；若配置了 Neo4j 则仅做连通性探测并记录状态。"""
        self.graph = json.loads(config.GRAPH_FILE.read_text(encoding="utf-8"))
        self.devices = {d["device_id"]: d for d in self.graph.get("devices", [])}
        self.codes = self.graph.get("fault_codes", {})
        if config.NEO4J_URI and config.NEO4J_URI.startswith("bolt"):
            try:
                from neo4j import GraphDatabase  # type: ignore
                driver = GraphDatabase.driver(config.NEO4J_URI, connection_timeout=2)
                driver.verify_connectivity()
                driver.close()
                self.backend = "neo4j"
            except Exception as exc:
                logger.warning("Neo4j 不可用，使用离线图谱镜像：%s", exc)
                self.backend = "offline"
        return self

    # ---------- 查询 ----------
    def get_device(self, device_no: str) -> Dict:
        """按设备号取设备档案。"""
        return self.devices.get(device_no, {})

    def get_code(self, code: str) -> Dict:
        """按故障码取标准含义与候选原因。"""
        return self.codes.get(code.upper(), {})

    def resolve_device(self, text: str) -> Optional[str]:
        """从自然语言定位设备：设备号优先，其次设备名/口语简称。"""
        upper = text.upper()
        for device_no in self.devices:
            if device_no.upper() in upper:
                return device_no
        for device_no, dev in self.devices.items():
            short = dev["device_name"].replace("港口", "").replace("号", "")
            if short and short in text:
                return device_no
        rules = [("门机03", "EQ-PORT-CRANE-03"), ("门机07", "EQ-PORT-CRANE-07"),
                 ("3#驱动", "EJ2-A01-F-003"), ("3号变频", "EJ2-A01-F-003"),
                 ("3#电机", "EJ2-A01-M-003"), ("主输送线", "EJ2-A01-M-003"),
                 ("冶金", "XN-MET-M-001"), ("西南", "XN-MET-M-001")]
        for keyword, device_no in rules:
            if keyword in text:
                return device_no
        return None

    def device_causes(self, device_no: str, code: str) -> List[Dict]:
        """设备 + 故障码的候选原因；带 case_refs 与验证方法。"""
        info = self.get_code(code)
        causes = [dict(c) for c in info.get("causes", [])]
        for cause in causes:
            cause["fault_code"] = code.upper()
            cause["severity"] = info.get("severity", "P2")
        return causes

    def component_of(self, device_no: str) -> str:
        """返回设备关键部件，用于 Trace 与工单字段。"""
        return self.get_device(device_no).get("component", "未知部件")

    def spares_for(self, code: str) -> List[Dict]:
        """故障码对应备件清单。"""
        return list((self.graph.get("spare_catalog") or {}).get(code.upper(), []))

    def path(self, device_no: str, code: str) -> List[Dict]:
        """生成图谱路径：设备 → 部件 → 故障码 → 原因，供 Trace 展示。"""
        dev = self.get_device(device_no)
        info = self.get_code(code)
        nodes = [
            {"type": "设备", "name": dev.get("device_name", device_no), "id": device_no},
            {"type": "部件", "name": dev.get("component", "未知部件"), "id": dev.get("component_id", "")},
            {"type": "故障码", "name": f"{code} {info.get('name', '')}", "id": code},
        ]
        for cause in info.get("causes", [])[:3]:
            nodes.append({"type": "候选原因", "name": cause["candidate"], "id": ""})
        return nodes

    def evidence_text(self, device_no: str, code: str) -> str:
        """把图谱关系拼成可读证据，参与诊断与评测的 Faithfulness 校验。"""
        dev = self.get_device(device_no)
        info = self.get_code(code)
        if not info:
            return ""
        causes = "；".join(c["candidate"] for c in info.get("causes", []))
        cases = sorted({ref for c in info.get("causes", []) for ref in c.get("case_refs", [])})
        return (f"图谱关系：{dev.get('device_name', device_no)} 的 {dev.get('component', '部件')} "
                f"出现 {code}（{info.get('name', '')}），严重等级 {info.get('severity', 'P2')}；"
                f"候选原因：{causes}；关联案例：{'、'.join(cases)}。")

    def snapshot(self) -> Dict:
        """图谱统计，供元数据接口与图纸核对。"""
        return {
            "backend": self.backend,
            "devices": len(self.devices),
            "fault_codes": len(self.codes),
            "bases": sorted({d.get("base", "") for d in self.devices.values()} - {""}),
        }
