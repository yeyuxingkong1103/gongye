"""工单03-2 任务4：知识图谱增强检索（五元组推理 + 关系路径 + 来源可追溯）。

优先复用 wo03-1 产物 wo03-1/data/artifacts/wo03-1_entities.json（163 实体/161 关系，REAL_KB）；
若产物缺失，自动从 50 案例库 Markdown 现场构造五元组（降级路径，status=kb_rebuild）。
本机 Neo4j 未启动，图谱查询用内存图实现，关系/证据均保留，状态如实标注。
"""
from __future__ import annotations

import json
import re
import sys
from functools import lru_cache
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from common.config import KB

DELIVERY = Path(__file__).resolve().parents[2]
WO31_ENTITIES = DELIVERY / "wo03-1" / "data" / "artifacts" / "wo03-1_entities.json"
CASE_MD = KB / "故障库" / "50个故障案例库.md"

_REL = [("设备", "HAS_FAULT", "故障"),
        ("故障", "CAUSED_BY", "根因"),
        ("根因", "FIXED_BY", "措施"),
        ("措施", "USES_SPARE", "备件")]


@lru_cache(maxsize=8192)
def _tokens(s: str) -> list[str]:
    toks = re.findall(r"[a-zA-Z0-9]+|[\u4e00-\u9fff]", s.lower())
    try:
        import jieba
        toks += [w for w in jieba.lcut(s) if len(w) >= 2]
    except Exception:  # noqa: BLE001
        pass
    return toks


def _norm(s: str) -> str:
    return "".join(ch for ch in s if ch.isalnum() or "\u4e00" <= ch <= "\u9fff").lower()


def _first_sentence(text: str, limit: int = 90) -> str:
    s = re.split(r"[。；;]", text.strip())[0].strip()
    return s[:limit] or text.strip()[:limit]


class GraphEngine:
    """内存五元组图：设备-故障-根因-措施-备件，带来源与 data_status。"""

    def __init__(self):
        self.cases: list[dict] = []
        self.status = "uninitialized"
        self.source = ""
        self.stats: dict = {}
        self._load()

    def _load(self) -> None:
        if WO31_ENTITIES.exists():
            data = json.loads(WO31_ENTITIES.read_text(encoding="utf-8"))
            for c in data.get("cases", []):
                self.cases.append(self._case_from_wo31(c))
            self.status = "wo03-1_artifact"
            self.source = str(WO31_ENTITIES.relative_to(DELIVERY))
            self.stats = {"nodes": data.get("stats", {}).get("entity_total", 0),
                          "cases": len(self.cases), "data_status": data.get("data_status", "REAL_KB")}
        elif CASE_MD.exists():
            text = CASE_MD.read_text(encoding="utf-8")
            parts = re.split(r"(?m)^###\s*案例\s*(\d+)[｜|]\s*(.+?)\s*$", text)
            for i in range(1, len(parts), 3):
                no, fault, body = parts[i], parts[i + 1], parts[i + 2]
                five = {}
                for key, label in (("现象", "现象"), ("排查步骤", "排查步骤"),
                                   ("根本原因", "根本原因"), ("处理方案", "处理方案"),
                                   ("预防措施", "预防措施")):
                    m = re.search(rf"\*\*{label}\*\*[:：]\s*(.+?)(?=\n|$)", body)
                    five[key] = m.group(1).strip() if m else ""
                self.cases.append({
                    "case_no": no, "device": self._device_from_fault(fault), "fault": fault.strip(),
                    "cause": _first_sentence(five.get("根本原因", "")),
                    "fix": _first_sentence(five.get("处理方案", "")),
                    "spare": "见备件安全库存表",
                    "source": f"故障库/50个故障案例库.md#案例 {no}",
                    "data_status": "REAL_KB", "five_sections": five,
                })
            self.status = "kb_rebuild"
            self.source = str(CASE_MD.relative_to(KB))
            self.stats = {"cases": len(self.cases), "data_status": "REAL_KB",
                          "note": "wo03-1产物缺失，现场从案例库重建五元组"}
        else:
            self.status = "unavailable"
            self.source = ""
            self.stats = {"cases": 0, "data_status": "UNKNOWN"}

    @staticmethod
    def _device_from_fault(fault: str) -> str:
        for dev in ("电机", "PLC", "伺服", "传感器", "通讯", "交换机", "变频器", "断路器"):
            if dev in fault:
                return dev
        return "电气设备"

    @staticmethod
    def _case_from_wo31(c: dict) -> dict:
        five = c.get("metadata", {}).get("five_sections", {})
        spares = [e["value"] for e in c.get("entities", []) if e.get("type") in ("备件", "元器件")][:2]
        return {
            "case_no": c.get("case_no", ""), "device": c.get("device", ""), "fault": c.get("fault", ""),
            "cause": _first_sentence(five.get("根本原因", "")),
            "fix": _first_sentence(five.get("处理方案", "")),
            "spare": "、".join(spares) if spares else "见备件安全库存表",
            "source": c.get("source", "故障库/50个故障案例库.md"),
            "data_status": c.get("entities", [{}])[0].get("data_status", "REAL_KB"),
            "five_sections": five,
        }

    def _score(self, query: str, case: dict) -> float:
        qt = set(_tokens(query))
        hay = _norm(case["fault"] + " " + case["device"] + " " +
                    " ".join(case["five_sections"].values()))
        if not qt:
            return 0.0
        matched = [t for t in qt if len(t) >= 2 and _norm(t) in hay]
        base = len(matched) / max(1, len(qt))
        # 故障名与设备名权重更高
        focus = _norm(case["fault"] + case["device"])
        bonus = 0.35 * sum(1 for t in matched if _norm(t) in focus)
        # 案例编号直连
        m = re.search(r"案例\s*0*(\d+)", query)
        if m and m.group(1) == str(int(case["case_no"])):
            bonus += 0.8
        return round(base + bonus, 4)

    def query(self, query: str, top_k: int = 3) -> dict:
        """查询标准化 Query 关联的五元组路径，返回关系路径与原始证据。"""
        if self.status == "unavailable":
            return {"status": "fallback", "reason": "wo03-1产物与案例库均不可用",
                    "matches": [], "source": "", "data_status": "UNKNOWN"}
        scored = sorted(((self._score(query, c), c) for c in self.cases),
                        key=lambda x: -x[0])
        matches = []
        for score, c in scored:
            if score <= 0:
                continue
            nodes = {"设备": c["device"], "故障": c["fault"], "根因": c["cause"],
                     "措施": c["fix"], "备件": c["spare"]}
            path = [{"src": nodes[a], "rel": rel, "dst": nodes[b]} for a, rel, b in _REL]
            matches.append({
                "case_no": c["case_no"], "score": round(score, 4),
                "five_tuple": nodes, "path": path,
                "source": c["source"], "data_status": c["data_status"],
                "evidence": {k: v[:180] for k, v in c["five_sections"].items() if v},
            })
            if len(matches) >= top_k:
                break
        codes = re.findall(r"\b(?:ERR\d{2,3}|KM\d|QF\d|BF红灯)\b", query, re.IGNORECASE)
        note = ("母胎短码为MOCK扩展，教学库无原文，不声称来自教学知识库" if codes else "")
        return {
            "status": "ok" if matches else "no_match", "source": self.source,
            "source_type": "KNOWLEDGE", "stats": self.stats, "graph_status": self.status,
            "query_codes": codes, "matches": matches, "data_status": "MOCK" if codes else "REAL_KB",
            "note": note,
        }

    def chunk_boost(self, query: str, chunks: list, weight: float = 0.35,
                    matches: list[dict] | None = None) -> dict[str, float]:
        """图谱匹配到的案例对应 chunk 提权，用于融合进最终 Top3。"""
        g = self.query(query, top_k=5) if matches is None else {"matches": matches}
        boost: dict[str, float] = {}
        for m in g["matches"]:
            no = f"案例 {int(m['case_no']):02d}"
            fault = _norm(m["five_tuple"]["故障"])
            for c in chunks:
                text = _norm(c.section + " " + c.text[:300])
                if _norm(no) in text or (fault and fault in text):
                    boost[c.chunk_id] = boost.get(c.chunk_id, 0.0) + weight * m["score"]
        return boost


_ENGINE: GraphEngine | None = None


def get_engine() -> GraphEngine:
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = GraphEngine()
    return _ENGINE
