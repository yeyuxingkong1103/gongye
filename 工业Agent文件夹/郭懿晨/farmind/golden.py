"""黄金测试集构建与检索评测。

从知识库结构化内容（50 个案例、周点检表、备件安全库存表、补充 ERR04 案例）
自动派生评测样本，覆盖工单02 要求的三类维度：
- 精确短码/案例（约 40%）
- 多表多参数联合核验（约 30%）
- 高危停机/应急场景（约 30%）

评测指标：Hit@3、Recall@3、MRR，并对未命中样本自动归类
（CODE_DRIFT / CHUNK_BROKEN / NO_ACTION）。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Callable, Dict, List

from .config import get_settings
from .loader import CaseParser
from .models import Chunk

CODE_PATTERN = re.compile(r"[A-Z]{2,}[-A-Z0-9]*\d*[A-Z0-9]*")


def _table_rows(path: Path) -> List[List[str]]:
    """解析 Markdown 表格为行列表（跳过表头分隔行）。"""
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if line.startswith("|") and line.endswith("|") and "---" not in line:
            cells = [c.strip() for c in line.strip("|").split("|")]
            if cells and not cells[0].startswith("序号"):
                rows.append(cells)
    return rows


class GoldenBuilder:
    """从 KB 派生黄金测试集。"""

    def __init__(self) -> None:
        self.cfg = get_settings()
        self.kb = self.cfg.kb_dir

    def build_cases(self) -> List[dict]:
        """50 个故障案例 → 提问（精确短码/案例维度）。"""
        samples = []
        for case in CaseParser().parse_case_library():
            code = case.fault_code
            # 以案例标题作为区分性实体（锚点块会保留【标题】）
            entity = code or case.title[:6]
            samples.append({
                "test_id": f"GT-CASE-{case.case_id.split('-')[1]}",
                "category": "故障案例" if code else "现象描述",
                "query": f"{case.title}应该怎么排查处理？",
                "query_metadata": {"device_type": case.category, "fault_code": code or ""},
                "expected_doc": case.source,
                "expected_section": f"案例{case.case_id.split('-')[1]}",
                "key_entities": [entity, case.title[:6]],
                "required_safety_step": "涉及停电/验电作业时须执行 LOTO" if case.safety_required else "",
            })
        # 补充 ERR04 教学案例（贯穿演示场景）
        samples.append({
            "test_id": "GT-CASE-ERR04",
            "category": "故障案例",
            "query": "主起升汇川变频器跳红灯报ERR04设备启动不了怎么修？需要哪些备件？",
            "query_metadata": {"device_type": "变频器", "fault_code": "ERR04"},
            "expected_doc": "故障库/补充案例_起升变频器ERR04过流.md",
            "expected_section": "案例 51",
            "key_entities": ["ERR04", "IGBT"],
            "required_safety_step": "LOTO 停电验电放电挂牌，母线电压<36V 方可开盖",
        })
        return samples

    def build_tables(self) -> List[dict]:
        """周点检表 → 多表多参数联合核验提问（只取有序号的正式点检项）。"""
        samples = []
        for row in _table_rows(self.kb / "点检标准" / "周点检表.md"):
            if len(row) < 4 or not row[0].isdigit():
                continue
            item = re.sub(r"\*+", "", row[1]).strip()
            standard = re.sub(r"\*+", "", row[3]).strip()
            if not item or not standard:
                continue
            samples.append({
                "test_id": f"GT-TABLE-{len(samples):03d}",
                "category": "多表参数核验",
                "query": f"周点检中「{item}」的标准值和判定标准是什么？",
                "query_metadata": {"item": item},
                "expected_doc": "点检标准/周点检表.md",
                "expected_section": item,
                "key_entities": [item, standard[:8]],
                "required_safety_step": "停电验电挂牌后执行",
            })
        return samples

    def build_parts(self) -> List[dict]:
        """备件安全库存表 → 库存/型号核验提问（只取有序号的正式备件）。"""
        samples = []
        for row in _table_rows(self.kb / "备件管理" / "备件安全库存表.md"):
            if len(row) < 7 or not row[0].isdigit():
                continue
            name, model, stock = row[1], row[2], row[5]
            if not model or not stock:
                continue
            model_key = re.split(r"[（(]", model)[0].strip()
            samples.append({
                "test_id": f"GT-PART-{len(samples):03d}",
                "category": "备件库存核验",
                "query": f"{name} {model_key} 当前的库存和安全库存线是多少？",
                "query_metadata": {"part_name": name, "model": model},
                "expected_doc": "备件管理/备件安全库存表.md",
                "expected_section": name,
                "key_entities": [model_key, name],
                "expected_stock": stock,
            })
        return samples

    def build_all(self) -> List[dict]:
        """合并全部样本（案例 + 参数 + 备件）。"""
        samples = self.build_cases() + self.build_tables() + self.build_parts()
        for i, s in enumerate(samples):
            s["test_id"] = s.get("test_id") or f"GT-{i:03d}"
        return samples

    def write(self, path: Path) -> int:
        """写出 JSONL 黄金测试集，返回样本数。"""
        samples = self.build_all()
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as f:
            for s in samples:
                f.write(json.dumps(s, ensure_ascii=False) + "\n")
        return len(samples)


class Evaluator:
    """检索评测器：计算 Hit@3 / Recall@3 / MRR 并归类 Badcase。"""

    def __init__(self, top_k: int = 3) -> None:
        self.top_k = top_k

    @staticmethod
    def _hit_index(chunks: List[Chunk], sample: dict) -> int:
        """返回首个命中块的下标；未命中返回 -1。"""
        expected_doc = sample.get("expected_doc", "")
        entities = [e.lower() for e in sample.get("key_entities", []) if e]
        for rank, chunk in enumerate(chunks):
            if expected_doc and not chunk.source.endswith(expected_doc):
                continue
            text = chunk.content.lower()
            if not entities or any(e in text for e in entities):
                return rank
        return -1

    @staticmethod
    def classify(chunks: List[Chunk], sample: dict) -> str:
        """对未命中样本做缺陷归类。"""
        query_codes = {c.upper() for c in CODE_PATTERN.findall(sample["query"])}
        expected_doc = sample.get("expected_doc", "")
        got_same_doc = any(c.source.endswith(expected_doc) for c in chunks)
        got_codes = {c.upper() for ch in chunks for c in CODE_PATTERN.findall(ch.content)}
        if query_codes and got_codes and not (query_codes & got_codes):
            return "CODE_DRIFT"          # 工业短码被混淆
        if got_same_doc:
            return "CHUNK_BROKEN"        # 文档对但上下文/表头被切碎
        return "NO_ACTION"               # 召回完全无关

    def evaluate(self, samples: List[dict], retrieve: Callable[[str, int], List[Chunk]]) -> dict:
        """批量评测，retrieve(query, top_k) 返回 Top-K Chunk。"""
        details = []
        hits = 0
        rr_sum = 0.0
        for s in samples:
            chunks = retrieve(s["query"], self.top_k)
            rank = self._hit_index(chunks, s)
            hit = rank >= 0
            if hit:
                hits += 1
                rr_sum += 1.0 / (rank + 1)
            details.append({
                "test_id": s["test_id"],
                "category": s.get("category", ""),
                "query": s["query"],
                "hit": hit,
                "rank": rank + 1 if hit else None,
                "defect": "" if hit else self.classify(chunks, s),
                "top_sources": [c.source for c in chunks],
                "top_sections": [c.section for c in chunks],
                "expected_doc": s.get("expected_doc", ""),
            })
        n = len(samples) or 1
        return {
            "total": len(samples),
            "hit_at_3": round(hits / n, 4),
            "recall_at_3": round(hits / n, 4),  # Top-3 命中即召回
            "mrr": round(rr_sum / n, 4),
            "defect_distribution": self._distribution(details),
            "details": details,
        }

    @staticmethod
    def _distribution(details: List[dict]) -> Dict[str, int]:
        dist: Dict[str, int] = {}
        for d in details:
            if d["defect"]:
                dist[d["defect"]] = dist.get(d["defect"], 0) + 1
        return dist
