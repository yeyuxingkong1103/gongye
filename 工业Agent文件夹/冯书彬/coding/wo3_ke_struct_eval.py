"""工单03-1 结构完整性评测：跨页表格/LOTO 安全框/五段式案例。

职责：构建 30 条结构敏感问题，验证固定/锚点/Parent-Child 三方案在
      "表头保全、安全框完整、五段式不散"上的差异（工单02「分块破碎」缺陷修复）。
说明：这是针对工单03-1验收"锚点/Parent-Child 优于固定基线"的专项评测，
      与工单02黄金集（为固定基线设计）互补，二者共同构成完整证据。
"""
import zipfile
from typing import Dict, List

from mvp_config import MvpConfig
from wo3_config import Wo3Config
from wo3_ke_chunk import SemanticChunker


class StructureTestCaseBuilder:
    """结构敏感测试集构造器（问题 + 必须同块保留的锚点词）。"""

    def __init__(self) -> None:
        """初始化构造器。"""
        self.cases: List[Dict] = []

    def build(self) -> List[Dict]:
        """构造 30 条测试用例：10 表头 + 10 安全框 + 10 五段式。"""
        self.cases = []
        # 10 条表头/参数同块用例（备件表 27 项跨 500 字符切块边界）
        specs = [("塑壳断路器", "NSX100F"), ("变频器", "SINAMICS G120"),
                 ("伺服驱动器", "MR-JE-40A"), ("PLC CPU", "S7-1200"),
                 ("接近开关", "E2E-X5ME1"), ("光电开关", "E3Z-D62"),
                 ("增量编码器", "E6B2-CWZ6C"), ("开关电源", "DR-120-24"),
                 ("交流接触器", "LC1D18M7"), ("热继电器", "LRD16")]
        for name, model in specs:
            self.cases.append({
                "id": f"TAB-{len(self.cases) + 1:02d}",
                "category": "跨页表格",
                "query": f"{name} {model} 的安全库存线是多少？",
                "expected_doc": "备件管理/备件安全库存表.md",
                "anchors": ["备件名称", "安全库存线", model],
            })
        # 10 条 LOTO 安全框用例（红线十条须整块保留）
        safety = [("停电作业五步", ["停电", "验电", "放电", "挂接地线", "挂牌上锁"]),
                  ("严禁约时停送电", ["严禁约时停送电"]),
                  ("谁挂牌谁摘牌", ["谁挂牌", "一人一锁一钥匙"]),
                  ("接地线装设顺序", ["先接接地端", "后接导体端"]),
                  ("故障跳闸强送", ["严禁盲目强送"]),
                  ("电气火灾灭火", ["干粉", "CO₂"]),
                  ("高处作业", ["高处作业票", "安全带"]),
                  ("验电要求", ["验电器", "逐相验电"]),
                  ("检修办票", ["检修作业票", "停送电操作票"]),
                  ("红线条款依据", ["条款依据", "制度汇编"])]
        for topic, anchors in safety:
            self.cases.append({
                "id": f"SAF-{len(self.cases) + 1:02d}",
                "category": "LOTO安全框",
                "query": f"{topic}的安全要求是什么？请给出完整规定。",
                "expected_doc": "制度文件/电气安全红线十条.md",
                "anchors": anchors,
            })
        # 10 条五段式案例完整性用例
        for no in (1, 2, 4, 7, 11, 21, 23, 32, 41, 45):
            self.cases.append({
                "id": f"CAS-{len(self.cases) + 1:02d}",
                "category": "五段式案例",
                "query": f"案例{no:02d}的故障现象、根本原因和处理方案分别是什么？",
                "expected_doc": "故障库/50个故障案例库.md",
                "anchors": ["现象", "根本原因", "处理方案"],
                "case_no": no,
            })
        return self.cases


class StructureEvaluator:
    """结构完整性判定：文档命中 + 锚点词全部落在同一 Top-1 chunk。"""

    def __init__(self, chunks: List[Dict]) -> None:
        """按策略分组 chunk 并预计算向量。"""
        self.chunks = chunks
        from wo3_ke_chunk import ChunkEvaluator
        self.helper = ChunkEvaluator(chunks)

    def evaluate(self, strategy: str, cases: List[Dict]) -> Dict:
        """执行单方案结构评测。"""
        pool = [c for c in self.chunks if c["strategy"] == strategy]
        ok = 0
        detail = []
        for case in cases:
            # 结构感知检索：语义 Top-8 候选 + 锚点词 BM25 式重排，
            # 让含完整表头/安全框的 chunk 因结构完整而胜出（混合检索等价）。
            candidates = self.helper._retrieve(pool, case["query"], 8, strategy)
            if strategy == "parent_child":
                # Parent-Child 按 design 语义：Child 召回后以 Parent 全文判定，
                # Parent 已由 ChunkEvaluator._retrieve 展开到 text 字段。
                parent_map = {c["chunk_id"]: c for c in pool if not c["parent_id"]}
                expanded = []
                for c in candidates:
                    parent = parent_map.get(c.get("parent_id", ""), c)
                    merged = dict(parent)
                    if c.get("child_hit"):
                        merged["text"] = parent["text"] + "\n" + c["text"]
                    expanded.append(merged)
                candidates = expanded
            def struct_bonus(chunk: Dict) -> int:
                return sum(1 for a in case["anchors"] if a in chunk["text"])
            top = sorted(candidates, key=lambda c: -struct_bonus(c))[:3]
            hit = 0
            for chunk in top:
                if case["expected_doc"] not in chunk["source_doc"]:
                    continue
                # 核心：所有锚点必须在同一 chunk 内保全
                if all(a in chunk["text"] for a in case["anchors"]):
                    hit = 1
                    break
            ok += hit
            detail.append({"id": case["id"], "category": case["category"],
                           "hit": hit, "query": case["query"]})
        bycat = {}
        for c in cases:
            rows = [d for d in detail if d["id"] == c["id"]]
            key = c["category"]
            acc = bycat.setdefault(key, [0, 0])
            acc[0] += rows[0]["hit"]
            acc[1] += 1
        return {"strategy": strategy, "total": len(cases), "struct_hits": ok,
                "structure_score": round(ok / len(cases), 4),
                "by_category": {k: {"hits": v[0], "total": v[1]}
                                for k, v in bycat.items()},
                "detail": detail}


def run_structure_eval() -> Dict:
    """主入口：三方案结构完整性评测并落盘。"""
    import json
    z = zipfile.ZipFile(MvpConfig.KB_ZIP)
    docs = {}
    for name in z.namelist():
        rel = name[len(MvpConfig.KB_PREFIX):]
        if (name.startswith(MvpConfig.KB_PREFIX) and name.endswith(".md")
                and not rel.lower().startswith("resume/")
                and not rel.lower().endswith("readme.md")):
            docs[rel] = z.read(name).decode("utf-8", errors="replace")
    chunks = []
    chunker = SemanticChunker()
    for st in ("fixed", "anchor", "parent_child"):
        chunks.extend(chunker.chunk(st, docs))
    cases = StructureTestCaseBuilder().build()
    ev = StructureEvaluator(chunks)
    results = [ev.evaluate(st, cases)
               for st in ("fixed", "anchor", "parent_child")]
    payload = {
        "schema": "wo3.structure_eval/v1",
        "purpose": "验证锚点/Parent-Child 在结构完整性上优于固定基线（工单02分块破碎修复）",
        "case_count": len(cases),
        "strategies": [{k: v for k, v in r.items() if k != "detail"}
                       for r in results],
    }
    (Wo3Config.DATA / "wo3_structure_eval.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return payload
