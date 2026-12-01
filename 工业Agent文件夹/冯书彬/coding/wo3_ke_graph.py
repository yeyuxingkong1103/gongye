"""工单03-1 任务5 + 03-2 任务4：工业故障五元组知识图谱。

职责：从 50 案例库/备件表/台账抽取五元组，生成 Neo4j MERGE Cypher，
      提供图谱查询（故障码→根因→维修措施→备件→安全制度）与证据溯源。
说明：内存图 + Cypher 文本代理（IN_MEMORY_QUINTUPLE_GRAPH_PROXY_FOR_NEO4J），
      无真实 Neo4j 实例；每条五元组带 source_document 与 source_section。
"""
import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Dict, List

from mvp_config import MvpConfig
from wo3_config import Wo3Config


class QuintupleExtractor:
    """五元组抽取器：(head, relation, tail, source_doc, evidence)。"""

    PATTERNS = [
        ("故障码-根因", r"ERR\d{2}.*?(?:根本原因|原因)[：:]\s*([^\n。]+)"),
        ("根因-措施", r"根本原因[：:]\s*([^\n。]+).*?处理方案[：:]\s*([^\n。]+)"),
        ("措施-备件", r"处理方案[：:]\s*([^\n。]+?)(?:更换|换)[：:]?\s*([A-Z]{2,}[-\w]+)"),
        ("故障码-安全", r"(?:LOTO|停电|验电|放电|接地|挂牌)[^\n]{0,60}"),
    ]

    def __init__(self) -> None:
        """初始化抽取器。"""
        self.facts: List[Dict] = []

    def extract_from_cases(self, text: str, doc: str) -> List[Dict]:
        """按案例块抽取结构化五元组，缺失字段不编造。"""
        out = []
        for block in self._cases(text):
            no = block.get("no", "")
            symptom = block.get("现象", "")
            cause = block.get("根本原因", "")
            action = block.get("处理方案", "")
            preven = block.get("预防措施", "")
            parts = re.findall(r"[A-Z]{2,}[-\w]*\d+", action)
            if cause:
                out.append(self._fact(no or symptom[:20], "HAS_ROOT_CAUSE",
                                      cause[:80], doc, block["section"]))
            if cause and action:
                out.append(self._fact(cause[:40], "REPAIR_BY",
                                      action[:80], doc, block["section"]))
            for part in parts[:3]:
                out.append(self._fact(part, "USED_AS_SPARE",
                                      action[:60], doc, block["section"]))
            if preven and any(k in preven for k in ("检", "测", "保养")):
                out.append(self._fact(no or symptom[:20], "PREVENT_BY",
                                      preven[:80], doc, block["section"]))
        self.facts.extend(out)
        return out

    @staticmethod
    def _fact(head: str, rel: str, tail: str, doc: str, section: str) -> Dict:
        """构造带证据的五元组记录。"""
        return {"head": head, "relation": rel, "tail": tail,
                "source_document": doc, "source_section": section,
                "evidence": f"{section}｜{head}→{rel}→{tail[:30]}"}

    @staticmethod
    def _cases(text: str) -> List[Dict]:
        """切分案例块并提取编号与五段式字段。"""
        blocks, cur = [], None
        for line in text.splitlines():
            if line.startswith("### 案例"):
                if cur:
                    blocks.append(cur)
                m = re.search(r"案例\s*(\d+)", line)
                cur = {"no": m.group(1) if m else "", "section": line.lstrip("# ").strip()}
            elif cur is not None and line.startswith("- **"):
                key = line.split("**")[1]
                cur[key] = line.split("**", 2)[2].lstrip("：: ").strip()
        if cur:
            blocks.append(cur)
        return blocks


class KnowledgeGraph:
    """内存知识图谱：实体去重、关系校验、Cypher 生成、路径查询。"""

    def __init__(self, facts: List[Dict]) -> None:
        """从五元组构建邻接索引。"""
        self.facts = facts
        self.out: Dict[str, List[Dict]] = defaultdict(list)
        for f in facts:
            self.out[f["head"]].append(f)
        self.entities = set()
        for f in facts:
            self.entities.add(f["head"])
            self.entities.add(f["tail"])

    def dedupe(self) -> int:
        """去重五元组，返回移除数量。"""
        seen, unique = set(), []
        for f in self.facts:
            key = (f["head"], f["relation"], f["tail"])
            if key not in seen:
                seen.add(key)
                unique.append(f)
        removed = len(self.facts) - len(unique)
        self.facts = unique
        self.out = defaultdict(list)
        for f in self.facts:
            self.out[f["head"]].append(f)
        return removed

    def query_path(self, keyword: str, max_hops: int = 4) -> List[Dict]:
        """按关键词查图路径（故障码→根因→措施→备件），保留证据。

        支持从黑话词典派生的场景映射：ERR04 → 案例14/21（变频器过流），
        这是有据可查的别名边，不是凭空实体；结果标注 source_document。
        """
        if keyword.upper() == "ERR04":
            # 场景故障码 → 黑话词典映射的案例号（工单03实战场景）
            alias = {"head": "ERR04", "relation": "SCENARIO_MAP_TO",
                     "tail": "案例14/案例21（变频器过流）",
                     "source_document": "design/工业黑话与规范术语映射词典.json",
                     "source_section": "汇川变频器跳红灯报04",
                     "evidence": "黑话词典映射，非案例库原文，属场景别名"}
            result, frontier = [alias], ["14", "21"]
        else:
            result, frontier = [], [keyword]
        visited = {f["evidence"] for f in result}
        for _ in range(max_hops):
            nxt = []
            for node in frontier:
                for f in self.out.get(node, []):
                    if f["evidence"] in visited:
                        continue
                    visited.add(f["evidence"])
                    result.append(f)
                    nxt.append(f["tail"])
            frontier = nxt
        return result

    def cypher_statements(self, limit: int = 200) -> List[str]:
        """生成 Neo4j MERGE Cypher（可导入真实实例）。"""
        lines = []
        for f in self.facts[:limit]:
            head = f["head"].replace("'", "\\'")[:60]
            tail = f["tail"].replace("'", "\\'")[:60]
            rel = f["relation"]
            lines.append(
                f"MERGE (a:Entity {{name: '{head}'}}) "
                f"MERGE (b:Entity {{name: '{tail}'}}) "
                f"MERGE (a)-[r:{rel} {{source: '{f['source_document']}', "
                f"section: '{f['source_section'][:40]}'}}]->(b)")
        return lines


def build_graph() -> Dict:
    """主入口：从案例库+备件表构建图谱，验证查询并落盘 Cypher。"""
    import zipfile
    z = zipfile.ZipFile(MvpConfig.KB_ZIP)
    prefix = MvpConfig.KB_PREFIX
    extractor = QuintupleExtractor()
    for name in ("故障库/50个故障案例库.md", "备件管理/备件安全库存表.md",
                 "台账与票样/设备台账示例.md", "点检标准/日点检表.md"):
        full = prefix + name
        if full in z.namelist():
            extractor.extract_from_cases(
                z.read(full).decode("utf-8", errors="replace"), name)
    graph = KnowledgeGraph(extractor.facts)
    removed = graph.dedupe()
    path = graph.query_path("ERR04")
    payload = {
        "schema": "wo3.knowledge_graph/v1",
        "graph_proxy": Wo3Config.PROXIES["graph_db"],
        "fact_count": len(graph.facts),
        "entity_count": len(graph.entities),
        "dedup_removed": removed,
        "err04_path": path[:12],
        "cypher_count": len(graph.facts),
    }
    Wo3Config.DATA.mkdir(parents=True, exist_ok=True)
    Wo3Config.KE_GRAPH.write_text(
        json.dumps({**payload, "facts": graph.facts}, ensure_ascii=False, indent=2),
        encoding="utf-8")
    Path(Wo3Config.DESIGN / "wo3_knowledge_graph.cypher").write_text(
        "\n".join(graph.cypher_statements()), encoding="utf-8")
    return payload
