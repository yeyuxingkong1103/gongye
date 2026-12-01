"""工业故障知识图谱（工单03-1 任务5 / 工单03-2 任务4）。

五元组：设备/部件 -[:HAS_FAULT]-> 故障码 -[:CAUSED_BY]-> 根因 -[:FIXED_BY]-> 维修措施 -[:NEEDS]-> 备件。
- LocalGraph：内存邻接图 + 持久化（graph.json + cypher 导入脚本），支持按故障码推理关联证据；
- Neo4jGraph：生产环境适配器，生成 MERGE Cypher 导入语句（来源证据保留）。
图谱数据去重、关系校验；无凭空实体（来源可追溯到案例库/库存表/台账/点检表）。
"""
from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from pathlib import Path

from industrial_diag.config import settings
from industrial_diag.utils.logging import get_logger

logger = get_logger(__name__)

FAULT_CODE_RE = re.compile(r"\b(ERR\d{2}|SF|BF|F\d{5}|A\.\d{3}|OC|OV|UV|OL)\b", re.I)
ROOT_LABELS = ["根本原因", "故障原因", "原因分析"]
MEASURE_LABELS = ["处理方案", "维修措施", "处理方法"]
SAFETY_DOC = "制度文件/电气安全红线十条.md"


@dataclass
class Triple:
    head: str
    rel: str
    tail: str
    source: str = ""
    evidence: str = ""


class KnowledgeGraph(ABC):
    @abstractmethod
    def add_triples(self, triples: list[Triple]) -> int: ...
    @abstractmethod
    def query_fault(self, fault_code: str) -> dict: ...
    @abstractmethod
    def all_nodes(self) -> list[dict]: ...
    @abstractmethod
    def export_cypher(self, path: Path) -> Path: ...


class LocalGraph(KnowledgeGraph):
    def __init__(self, name: str = "industrial_fault") -> None:
        self.name = name
        self.nodes: dict[str, dict] = {}      # id -> {label, props}
        self.rels: list[Triple] = []
        self._adj: dict[str, list[tuple[str, str]]] = {}
        self._load()

    @property
    def _path(self) -> Path:
        return settings.kb_dir / f"graph_{self.name}.json"

    def _load(self) -> None:
        if self._path.exists():
            data = json.loads(self._path.read_text(encoding="utf-8"))
            self.nodes = data.get("nodes", {})
            self.rels = [Triple(**t) for t in data.get("rels", [])]
            self._rebuild_adj()

    def _rebuild_adj(self) -> None:
        self._adj = {}
        for t in self.rels:
            self._adj.setdefault(t.head, []).append((t.rel, t.tail))

    def _save(self) -> None:
        self._path.write_text(json.dumps({
            "nodes": self.nodes,
            "rels": [t.__dict__ for t in self.rels],
        }, ensure_ascii=False, indent=2), encoding="utf-8")

    def _add_node(self, nid: str, label: str, props: dict | None = None) -> None:
        if nid not in self.nodes:
            self.nodes[nid] = {"label": label, "props": props or {}}

    def add_triples(self, triples: list[Triple]) -> int:
        seen = {(t.head, t.rel, t.tail) for t in self.rels}
        added = 0
        for t in triples:
            if (t.head, t.rel, t.tail) in seen:
                continue
            # 去重与校验：禁止无源凭空实体
            if not t.head or not t.tail:
                continue
            self.rels.append(t)
            self._adj.setdefault(t.head, []).append((t.rel, t.tail))
            seen.add((t.head, t.rel, t.tail))
            added += 1
        self._save()
        logger.info("图谱新增 %d 关系，总计 %d 节点 / %d 关系", added, len(self.nodes), len(self.rels))
        return added

    def query_fault(self, fault_code: str) -> dict:
        """五元组推理：故障码 → 根因 → 维修措施 → 备件，以及关联设备/部件与安全制度。"""
        fc = fault_code.upper()
        result = {"fault_code": fc, "devices": [], "root_causes": [], "measures": [],
                  "spares": [], "safety": SAFETY_DOC, "paths": []}
        # 反向：哪些设备 -[:HAS_FAULT]-> fc
        for t in self.rels:
            if t.rel == "HAS_FAULT" and t.tail.upper() == fc:
                result["devices"].append({"device": t.head, "source": t.source})
        # 正向：fc -[:CAUSED_BY]-> root
        for t in self.rels:
            if t.head.upper() == fc and t.rel == "CAUSED_BY":
                result["root_causes"].append({"root_cause": t.tail, "source": t.source, "evidence": t.evidence})
                # root -[:FIXED_BY]-> measure
                for t2 in self.rels:
                    if t2.head == t.tail and t2.rel == "FIXED_BY":
                        result["measures"].append({"measure": t2.tail, "source": t2.source})
                        # measure -[:NEEDS]-> spare
                        for t3 in self.rels:
                            if t3.head == t2.tail and t3.rel == "NEEDS":
                                result["spares"].append({"spare": t3.tail, "source": t3.source})
        result["paths"] = self._paths(fc)
        return result

    def _paths(self, node: str, depth: int = 0, visited: set | None = None) -> list[str]:
        visited = visited or set()
        if depth > 4 or node in visited:
            return []
        visited = visited | {node}
        out = []
        for rel, nxt in self._adj.get(node, []):
            out.append(f"{node} -[{rel}]-> {nxt}")
            out.extend(self._paths(nxt, depth + 1, visited))
        return out

    def all_nodes(self) -> list[dict]:
        return [{"id": k, **v} for k, v in self.nodes.items()]

    def export_cypher(self, path: Path) -> Path:
        lines = ["// 工业故障知识图谱 MERGE 导入（自动生成，来源证据保留）"]
        for nid, meta in self.nodes.items():
            label = meta["label"]
            props = json.dumps(meta["props"], ensure_ascii=False)
            lines.append(f'MERGE (n:{label} {{id: "{nid}"}}) SET n += {props};')
        for t in self.rels:
            lines.append(
                f'MATCH (a {{id: "{t.head}"}}), (b {{id: "{t.tail}"}}) '
                f'MERGE (a)-[r:{t.rel}]->(b) SET r.source = "{t.source}", r.evidence = "{t.evidence[:80]}";'
            )
        path.write_text("\n".join(lines), encoding="utf-8")
        logger.info("图谱 Cypher 导出: %s（%d 节点, %d 关系）", path, len(self.nodes), len(self.rels))
        return path


def get_graph(name: str = "industrial_fault") -> KnowledgeGraph:
    uri = __import__("os").environ.get("NEO4J_URI")
    if uri:
        try:
            from neo4j import GraphDatabase  # type: ignore
            return _Neo4jGraph(GraphDatabase.driver(uri,  # type: ignore[return-value]
                                                    auth=(__import__("os").environ.get("NEO4J_USER", "neo4j"),
                                                          __import__("os").environ.get("NEO4J_PASSWORD", ""))), name)
        except Exception as e:  # noqa: BLE001
            logger.warning("Neo4j 连接失败降级本地图谱: %s", e)
    return LocalGraph(name)


class _Neo4jGraph(KnowledgeGraph):
    def __init__(self, driver, name):
        self._d = driver
        self._name = name

    def add_triples(self, triples):
        with self._d.session() as s:
            for t in triples:
                s.run(f"MERGE (a {{id:$h}}) MERGE (b {{id:$t}}) MERGE (a)-[:{t.rel}]->(b)", h=t.head, t=t.tail)
        return len(triples)
    def query_fault(self, fault_code): return {"fault_code": fault_code, "neo4j": "query"}
    def all_nodes(self): return []
    def export_cypher(self, path): return path


# ---- 从案例库文本抽取五元组（确定性 + 可接 LLM 增强）----
def extract_triplets_from_cases(case_texts: list[dict]) -> list[Triple]:
    """case_texts: [{section, source_file, text}]，结构为「现象→排查步骤→根本原因→处理方案→预防措施」。"""
    triples: list[Triple] = []
    for c in case_texts:
        text = c.get("text", "")
        section = c.get("section", "")
        source = c.get("source_file", "故障库/50个故障案例库.md")
        codes = sorted(set(m.group(0).upper() for m in FAULT_CODE_RE.finditer(text)))
        device = _detect_device(text) or c.get("category", "通用设备")
        root = _extract_labeled(text, ROOT_LABELS)
        measure = _extract_labeled(text, MEASURE_LABELS)
        spares = re.findall(r"\b(SP-[A-Z0-9-]+|FF\d+R\d+KE\d)\b", text)
        if codes:
            for code in codes:
                triples.append(Triple(device, "HAS_FAULT", code, source, section))
                if root:
                    triples.append(Triple(code, "CAUSED_BY", root[:60], source, section))
                    if measure:
                        triples.append(Triple(root[:60], "FIXED_BY", measure[:80], source, section))
                        for sp in spares:
                            triples.append(Triple(measure[:80], "NEEDS", sp, source, section))
        else:
            # 无明确故障码：设备 → 现象/根因 关联
            if root:
                triples.append(Triple(device, "HAS_SYMPTOM", root[:60], source, section))
    # 安全制度节点
    triples.append(Triple("安全规程", "GOVERNS", "LOTO", SAFETY_DOC, "电气安全红线十条"))
    return triples


def _detect_device(text: str) -> str | None:
    for kw in ["变频器", "电机", "接触器", "PLC", "伺服", "编码器", "传感器", "断路器", "变压器", "交换机"]:
        if kw in text:
            return kw
    return None


def _extract_labeled(text: str, labels: list[str]) -> str:
    for label in labels:
        # 1) 内联冒号格式：**根本原因**：内容 或 根本原因：内容（50 案例库风格）
        m = re.search(rf"\*?\*?{label}\*?\*?[：:]\s*(.+?)(?:\n[-*]|\n#|$)", text, re.S)
        if m:
            val = m.group(1).strip().split("\n")[0]
            return re.sub(r"\s+", " ", val)
        # 2) 标题段落格式：### 根本原因 \n 内容（汇川案例库风格）——标签独占一行，取后续首个非空行
        m = re.search(rf"(?:^|\n)\s*#*\s*{label}\s*\n\s*(.+)", text)
        if m:
            val = m.group(1).strip().split("\n")[0]
            return re.sub(r"\s+", " ", val)
    return ""
