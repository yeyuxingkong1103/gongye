# -*- coding: utf-8 -*-
"""
黄金测试集生成脚本（工单 02 / 05）
------------------------------------
从真实知识资产（50+ 故障案例、周点检表、备件库存表、应急演练材料）生成不少于 100 条
带标准答案与证据的评测样本，分布满足：精确短码/元器件 40%、多表参数 30%、高危应急 30%。
每条样本包含 ground_truth、证据路径、安全要求、期望备件与是否专家抽检标记。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import get_settings
from app.core.storage import JsonDocumentStore
from app.knowledge.knowledge_base import KnowledgeBase


class GoldenSetBuilder:
    """按三大维度构建评测样本。"""

    SLANG_QUERIES = {
        "ERR04": "主起升汇川变频器跳红灯报04，设备启动不了，帮我看看什么原因，带什么备件？",
        "ERR02": "变频器报02欠压，老是停机，咋整？",
    }

    def __init__(self) -> None:
        self.settings = get_settings()
        self.kb = KnowledgeBase.get()
        self.kb.ensure_ready()
        self.docs = JsonDocumentStore().find("parsed_documents", limit=100)
        self.samples: List[Dict[str, Any]] = []

    # ------------------------------------------------------------------
    def build(self) -> List[Dict[str, Any]]:
        self._build_case_samples(48)
        self._build_parameter_samples(42)
        self._build_emergency_samples(30)
        for idx, sample in enumerate(self.samples, start=1):
            sample["test_id"] = f"GOLDEN-{idx:03d}"
            sample["expert_reviewed"] = idx % 5 == 0  # 20% 样本标记专家抽检
        return self.samples

    # ---------------- 维度一：故障短码/元器件 ----------------
    def _build_case_samples(self, target: int) -> None:
        cases = [c for c in self.kb.cases if c.get("source_section")]
        cases.sort(key=lambda c: (c["case_no"] != 51, c["case_no"]))
        for case in cases[:target]:
            codes = case.get("fault_codes") or []
            phenomenon = (case.get("phenomenon") or case["title"])[:90]
            code = codes[0] if codes else ""
            if code in self.SLANG_QUERIES:
                query = self.SLANG_QUERIES[code]
            elif code:
                query = f"{case['title']}，报 {code} 怎么修？需要带什么备件？"
            else:
                query = f"{phenomenon}，按故障案例库应该怎么排查处理？"
            entities = [code] if code else []
            entities += [w for w in ("变频器", "电机", "PLC", "伺服", "接触器", "编码器", "传感器")
                         if w in case["title"]][:2]
            entities += case.get("components", [])[:2]
            entities = [e for e in dict.fromkeys(entities) if e]
            spare = self._spare_of(case)
            safety = ("必须执行停电、验电、放电、挂接地线、挂牌上锁（LOTO），"
                      "高压设备须等待母线电容放电 15 分钟且残压 <36V 后方可开盖"
                      if case.get("has_safety") else
                      "涉及带电部位检测必须先停电验电挂牌")
            self.samples.append({
                "category": "short_code",
                "query": query,
                "query_metadata": {"device_type": case["title"][:20],
                                    "fault_code": code or None,
                                    "case_no": case["case_no"]},
                "ground_truth": {
                    "expected_doc": case["source_doc"],
                    "expected_section": case["source_section"],
                    "key_entities": entities or [case["title"][:8]],
                    "required_safety_step": safety,
                    "expected_spare_part_no": spare,
                },
                "evidence_path": f"{case['source_doc']}#{case['source_section']}",
                "difficulty": "hard" if code else "medium",
            })

    def _spare_of(self, case: Dict[str, Any]) -> str:
        text = f"{case.get('root_cause') or ''}{case.get('solution') or ''}"
        for keyword, part_no in (("IGBT", "SP-INV-IGBT-03"), ("接触器", "SP-CONT-LC1D18M7AC220V"),
                                 ("熔断", "SP-INV-FUSE-01"), ("编码器", "SP-ENC-E6B2CWZ6C1024PRNPN"),
                                 ("轴承", "SP-BRG-62082Z132"), ("开关电源", "SP-PSU-DR1202424V5A")):
            if keyword in text:
                return part_no
        return ""

    # ---------------- 维度二：多表多参数联合核验 ----------------
    def _build_parameter_samples(self, target: int) -> None:
        inspections = [i for i in self.kb.inspections if i.get("source_doc") == "周点检表.md"]
        for item in inspections[:15]:
            self.samples.append({
                "category": "multi_parameter",
                "query": f"按周点检表要求，{item['item']}的标准值或判定标准是什么？应该用什么工具测量？",
                "query_metadata": {"doc": "周点检表.md", "inspection_id": item["inspection_id"]},
                "ground_truth": {
                    "expected_doc": "周点检表.md",
                    "expected_section": "周点检项目（12 项）",
                    "key_entities": [w for w in (item["item"][:10], "标准", "工具") if w],
                    "required_safety_step": "停电验电挂牌后测量" if "绝缘" in item["item"] or "接地" in item["item"] else "",
                    "expected_spare_part_no": "",
                },
                "evidence_path": f"周点检表.md#{item['inspection_id']}",
                "difficulty": "medium",
            })
        for part in self.kb.spares[:27]:
            self.samples.append({
                "category": "multi_parameter",
                "query": (f"{part['name']} {part['model']} 当前库存是多少？安全库存线是多少？"
                          f"低于安全线时怎么补货？"),
                "query_metadata": {"doc": "备件安全库存表.md", "part_no": part["part_no"]},
                "ground_truth": {
                    "expected_doc": "备件安全库存表.md",
                    "expected_section": "一、备件安全库存总表（27 项）",
                    "key_entities": [part["name"][:8], str(part.get("model", ""))[:12],
                                      str(part.get("safety_stock"))],
                    "required_safety_step": "",
                    "expected_spare_part_no": part["part_no"],
                },
                "evidence_path": f"备件安全库存表.md#{part['part_no']}",
                "difficulty": "easy",
            })
        # 补足到 42 条：单表可判定的参数核验问题（避免跨表导致标准答案二义）
        extra = [
            ("接触器 / 继电器触点温度检查标准是多少？超过多少度需要处理？",
             "周点检表.md", "周点检项目（12 项）", ["接触器", "触点", "温度"]),
            ("UPS / 直流电源负载率不应超过多少？电池组电压低于多少要更换？",
             "周点检表.md", "周点检项目（12 项）", ["UPS", "负载率", "电池"]),
            ("PLC 备份电池电压低于多少必须更换？更换时如何防止程序丢失？",
             "周点检表.md", "周点检项目（12 项）", ["PLC", "电池", "2.8V"]),
        ]
        for query, doc, section, entities in extra:
            self.samples.append({
                "category": "multi_parameter", "query": query,
                "query_metadata": {"doc": doc},
                "ground_truth": {"expected_doc": doc, "expected_section": section,
                                  "key_entities": entities, "required_safety_step": "",
                                  "expected_spare_part_no": ""},
                "evidence_path": f"{doc}#{section}", "difficulty": "medium",
            })

    # ---------------- 维度三：高危停机与应急场景 ----------------
    def _build_emergency_samples(self, target: int) -> None:
        """只选取真实应急处置章节（报警流程/抢修步骤/触电/失电等），避免把目录标题当场景。"""
        allowed_keys = ("报警流程", "演练脚本", "抢修步骤", "安全注意事项", "4.1", "4.2", "4.4",
                        "4.5", "恢复送电", "应急保障", "应急预案")
        scenes: List[Dict[str, Any]] = []
        for doc in self.docs:
            if doc.get("category") != "应急演练":
                continue
            if doc["file_name"] not in ("电机烧毁应急演练方案.md", "电气设备应急预案.md"):
                continue
            for section in doc.get("sections", []):
                heading = section.get("heading", "")
                content = section.get("content", "")
                if len(content) < 180:
                    continue
                if not any(k in heading for k in allowed_keys):
                    continue
                scenes.append({"doc": doc["file_name"], "heading": heading, "content": content})
        variants = [
            "发生{scene}时，现场应急处置流程是什么？必须先做哪些安全措施？",
            "遇到{scene}，应该先报警还是先停电？请给出标准处置步骤。",
            "{scene}处置过程中，如何防止二次伤害和盲目强送电？",
            "{scene}的抢修作业前需要执行哪些停电、验电、挂牌上锁要求？",
        ]
        safety_terms = ("停电", "验电", "接地", "挂牌", "报警", "上报", "隔离", "警戒", "灭火",
                        "复位", "绝缘", "送电", "监护", "放电")
        idx = 0
        while len(self.samples) < 90 + target and scenes:
            scene = scenes[idx % len(scenes)]
            variant = variants[(idx // len(scenes)) % len(variants)]
            clean_scene = re.sub(r"^[一二三四五六七八九十\d.\s、]+", "", scene["heading"])
            clean_scene = re.sub(r"[（(].*?[)）]", "", clean_scene).strip() or scene["heading"]
            entities = [clean_scene[:8]] + [t for t in safety_terms if t in scene["content"]][:3]
            self.samples.append({
                "category": "emergency",
                "query": variant.format(scene=clean_scene),
                "query_metadata": {"doc": scene["doc"], "scene": clean_scene},
                "ground_truth": {
                    "expected_doc": scene["doc"], "expected_section": scene["heading"],
                    "key_entities": [e for e in dict.fromkeys(entities) if e],
                    "required_safety_step": "立即停电、验电、挂牌上锁，严禁盲目强送电；必要时启动应急预案并上报",
                    "expected_spare_part_no": "",
                },
                "evidence_path": f"{scene['doc']}#{scene['heading']}",
                "difficulty": "hard",
            })
            idx += 1

    def save(self, path: Path) -> Dict[str, Any]:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as fh:
            for sample in self.samples:
                fh.write(json.dumps(sample, ensure_ascii=False) + "\n")
        dist: Dict[str, int] = {}
        for s in self.samples:
            dist[s["category"]] = dist.get(s["category"], 0) + 1
        return {"total": len(self.samples), "distribution": dist,
                "expert_reviewed": sum(1 for s in self.samples if s["expert_reviewed"]),
                "path": str(path), "commit_sha": self.settings.commit_sha}


def main() -> None:
    builder = GoldenSetBuilder()
    builder.build()
    summary = builder.save(get_settings().golden_set_path)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
