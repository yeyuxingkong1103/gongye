# -*- coding: utf-8 -*-
"""构建 Golden Test Set（工单 02/03 评测基线）。

生成方式：从知识库故障案例中抽取"现象/故障码"生成口语化问题，并补充
安全规程、备件/点检表格类问题，共 100+ 条。

**数据声明**：该测试集由知识库文本模板化生成，属于"初版合成评测集"，
需专家复核后方可作为验收基准；生成逻辑与字段全部落盘，可审计、可复现。
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Dict, List

from src.core.config import get_settings
from src.knowledge.vector_store import VectorStore


class GoldenSetBuilder:
    """从 anchor 切块中抽取案例并生成问题。"""

    PHENOMENON_RE = re.compile(r"\*\*现象\*\*[：:]\s*(.*?)(?=\n-\s*\*\*|\Z)", re.S)
    CODE_RE = re.compile(r"\b(ERR\d{2,3}|E\d{3})\b")

    def __init__(self) -> None:
        self.settings = get_settings()
        self.store = VectorStore(self.settings.paths["index_dir"] / "anchor",
                                 dim=self.settings.get("embedding.dim", 768))
        self.samples: List[Dict[str, Any]] = []
        self._seen = set()

    # ------------------------------------------------------------------
    def _add(self, sample: Dict[str, Any]) -> None:
        if sample["query"] in self._seen:
            return
        self._seen.add(sample["query"])
        sample["id"] = f"G{len(self.samples) + 1:04d}"
        self.samples.append(sample)

    @staticmethod
    def _clean(text: str) -> str:
        text = re.sub(r"[*_#>`\-]", "", text)
        text = re.sub(r"\s+", " ", text).strip(" 。；;，,")
        return text[:26]

    # ------------------------------------------------------------------
    def build_from_cases(self) -> None:
        """按"案例 X｜标题"聚合，生成现象类与故障码类问题。"""
        cases: Dict[str, Dict[str, Any]] = {}
        for chunk in self.store.all_chunks():
            section = chunk.section or ""
            if not section.startswith("案例"):
                continue
            entry = cases.setdefault(section, {"source": chunk.source, "text": ""})
            entry["text"] += "\n" + chunk.text
        for section, entry in cases.items():
            text = entry["text"]
            phenomenon = self.PHENOMENON_RE.search(text)
            codes = self.CODE_RE.findall(text.upper())
            code = codes[0] if codes else None
            title = re.sub(r"^案例\s*\d+[｜|]\s*", "", section).strip()
            if phenomenon:
                desc = self._clean(phenomenon.group(1))
                if len(desc) >= 6:
                    self._add({
                        "query": f"{desc}，什么原因？",
                        "type": "colloquial", "expected_doc": entry["source"],
                        "expected_section": section, "expected_fault_code": code,
                        "expected_keywords": [],
                    })
            self._add({
                "query": (f"{code} 报警怎么排查处理" if code else f"{title} 怎么排查处理"),
                "type": "code_or_title", "expected_doc": entry["source"],
                "expected_section": section, "expected_fault_code": code,
                "expected_keywords": [],
            })

    # ------------------------------------------------------------------
    def build_safety(self) -> None:
        """安全规程类问题（必须命中红线/安规，且不得丢失 LOTO）。"""
        items = [
            ("高压电气检修第一步要做什么", ["停电", "验电", "放电", "接地", "挂牌"]),
            ("变频器检修可以直接打开柜门吗", ["停电", "验电", "挂牌"]),
            ("检修作业挂牌上锁有什么要求", ["挂牌", "上锁", "钥匙"]),
            ("电气火灾能不能用水扑救", ["干粉", "二氧化碳", "断电"]),
            ("高处作业需要什么防护", ["安全带", "高处作业票"]),
            ("停送电能不能约时操作", ["约时", "停送电"]),
            ("绝缘测试前需要做什么安全措施", ["停电", "验电", "放电"]),
            ("母线电容放电要等多久", ["放电", "15分钟"]),
        ]
        for query, keywords in items:
            self._add({
                "query": query, "type": "safety",
                "expected_doc": "电气安全红线十条.md",
                "expected_section": "安全", "expected_fault_code": None,
                "expected_keywords": keywords,
            })

    # ------------------------------------------------------------------
    def build_tables(self) -> None:
        """表格类问题：备件安全库存、点检标准。"""
        items = [
            ("交流接触器 LC1D18M7 的安全库存线是多少", "备件安全库存表.md", ["LC1D18M7", "3"]),
            ("变频器 A 类备件采购周期多少天", "备件安全库存表.md", ["变频器", "30"]),
            ("PLC CPU 1214C 当前库存是多少", "备件安全库存表.md", ["CPU1214C", "库存"]),
            ("保护接地电阻的合格标准是多少", "周点检表.md", ["接地电阻", "4Ω"]),
            ("电气设备周点检多久执行一次", "周点检表.md", ["每周"]),
            ("点检发现实测值超过标准值怎么处理", "周点检表.md", ["超", "维修工单"]),
            ("备件低于安全库存线如何补货", "备件安全库存表.md", ["安全库存", "补货"]),
            ("月度备件盘点有什么要求", "备件安全库存表.md", ["盘点", "账"]),
        ]
        for query, doc, keywords in items:
            self._add({
                "query": query, "type": "table",
                "expected_doc": doc, "expected_section": "",
                "expected_fault_code": None, "expected_keywords": keywords,
            })

    # ------------------------------------------------------------------
    def save(self) -> Path:
        self.build_from_cases()
        self.build_safety()
        self.build_tables()
        out = self.settings.paths["golden_file"]
        out.parent.mkdir(parents=True, exist_ok=True)
        with out.open("w", encoding="utf-8") as fp:
            for sample in self.samples:
                fp.write(json.dumps(sample, ensure_ascii=False) + "\n")
        return out


if __name__ == "__main__":
    path = GoldenSetBuilder().save()
    count = sum(1 for _ in path.open("r", encoding="utf-8"))
    print(f"Golden Test Set 生成完成: {path} ({count} 条)")
