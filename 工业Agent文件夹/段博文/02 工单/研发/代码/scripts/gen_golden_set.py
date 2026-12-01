# -*- coding: utf-8 -*-
"""
黄金测试集生成脚本（基于真实知识库，100% 可溯源）
================================================
样本构成严格按工单02 要求：
    A 类 40%：精确短码 / 元器件提问（ERR04、KM1、QF2、BF 红灯、型号编码）
    B 类 30%：多表多参数联合核验（周点检表阈值、备件型号与安全库存）
    C 类 30%：高危停机与应急场景（全厂失电、电机烧毁、电气火灾、红线条款）

设计原则：
    1. 每条样本的 expected_doc / expected_section 均来自知识库真实标题，绝不编造；
    2. 题干是"车间口吻"，不是把标题复制一遍，避免测试集与知识库同义反复；
    3. 输出 .jsonl，每行一个 JSON，字段遵循工单给定 Schema。

用法：python scripts/gen_golden_set.py
"""
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from src.mvp_rag.config import SETTINGS  # noqa: E402
from golden_seed import A_CASES, C_SPEC, SPARE_BY_CASE  # noqa: E402

KB = SETTINGS.kb_dir


class KbParser:
    """从知识库原文解析案例、表格行，确保黄金标准与原文一致。"""

    def __init__(self):
        self.case_text = (KB / "故障库" / "50个故障案例库.md").read_text(encoding="utf-8")
        self.cases = self._parse_cases()

    def _parse_cases(self) -> dict:
        """解析出 {案例号: {"title":..., "body":..., "phenomenon":...}}。"""
        cases = {}
        pattern = re.compile(r"^### 案例 (\d{2})｜(.+)$", re.M)
        matches = list(pattern.finditer(self.case_text))
        for i, m in enumerate(matches):
            no = int(m.group(1))
            end = matches[i + 1].start() if i + 1 < len(matches) else len(self.case_text)
            body = self.case_text[m.end():end]
            phen = re.search(r"\*\*现象\*\*：(.+)", body)
            cases[no] = {"title": m.group(2).strip(), "body": body,
                         "phenomenon": phen.group(1).strip() if phen else ""}
        return cases

    @staticmethod
    def table_rows(path: Path, keyword: str = "") -> list:
        """抽取 Markdown 表格的数据行（跳过表头与分隔行）。"""
        rows = []
        for line in path.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if not (s.startswith("|") and s.endswith("|")):
                continue
            cells = [c.strip() for c in s.strip("|").split("|")]
            if len(cells) < 3 or set("".join(cells)) <= set("-: "):
                continue
            if cells[0] in ("序号", "点检项目", "设备编号", "备件名称", "日期", "项目号"):
                continue
            if keyword and keyword not in s:
                continue
            rows.append(cells)
        return rows


def _key_entities(text: str, limit: int = 6) -> list:
    """从文本中抽取型号/代码类实体（字母数字组合、代码、单位数值）。"""
    cands = re.findall(r"[A-Z]{2,}[0-9\-A-Z]*|\d+(?:\.\d+)?(?:MΩ|℃|mm/s|V|A|Hz|kW|min|h)", text)
    seen, out = set(), []
    for c in cands:
        if c not in seen and len(c) >= 2:
            seen.add(c)
            out.append(c)
    return out[:limit]


def build_a(parser: KbParser) -> list:
    """A 类 40 条：精确短码 / 元器件提问。"""
    items = []
    for idx, (no, query, hard, code) in enumerate(A_CASES):
        case = parser.cases.get(no)
        if not case:
            continue
        items.append({
            "test_id": "GOLDEN-A%03d" % (idx + 1),
            "category": "精确短码/元器件提问",
            "query": query,
            "query_metadata": {
                "device_type": _device_type(case["title"]),
                "fault_code": code,
                "component_id": code or "N/A",
                "difficulty": "hard" if hard else "normal",
            },
            "ground_truth": {
                "expected_doc": "故障库/50个故障案例库.md",
                "expected_section": "案例 %02d｜%s" % (no, case["title"]),
                "section_keywords": ["案例 %02d" % no, case["title"][:6]],
                "key_entities": _key_entities(case["body"]),
                "required_safety_step": "涉及停电检修时必须执行 LOTO：停电→验电→放电→挂接地线→挂牌上锁",
                "expected_spare_part_no": SPARE_BY_CASE.get(no),
            },
        })
    return items


def _device_type(title: str) -> str:
    """按标题猜设备类型，仅用于元数据统计。"""
    for key in ("电机", "PLC", "伺服", "通讯", "变频", "编码器", "开关", "变压器"):
        if key in title:
            return key
    return "通用电气"


def _anchor(text: str, n: int = 4) -> str:
    """取名称的关键片段作为章节锚点：去格式符、去前导序号，再截取前 n 字。"""
    t = re.sub(r"[*`\s]", "", text)
    t = re.sub(r"^[0-9①-⑩一二三四五六七八九十.、\-—]+", "", t)
    return t[:n] if len(t) >= n else t


def _clean(text: str, n: int = 14) -> str:
    """清洗表格单元格文字（去加粗符与首尾空白），用于展示与关键词。"""
    return re.sub(r"[*`]", "", text).strip()[:n]


def build_b(parser: KbParser) -> list:
    """B 类 30 条：多表多参数联合核验（周点检 12 + 日点检 4 + 备件 8 + 保养 6）。"""
    weekly = parser.table_rows(KB / "点检标准" / "周点检表.md")
    daily = parser.table_rows(KB / "点检标准" / "日点检表.md")
    spares = parser.table_rows(KB / "备件管理" / "备件安全库存表.md")
    maint = parser.table_rows(KB / "保养计划" / "年度保养计划.md")
    items = []

    def add(query, doc, section, keywords, entities, safety, component):
        items.append({
            "test_id": "GOLDEN-B%03d" % (len(items) + 1),
            "category": "多表多参数联合核验",
            "query": query,
            "query_metadata": {"device_type": "通用电气/备件", "fault_code": "",
                               "component_id": component[:16]},
            "ground_truth": {
                "expected_doc": doc,
                "expected_section": section,
                "section_keywords": keywords,
                "key_entities": entities,
                "required_safety_step": safety,
                "expected_spare_part_no": None,
            },
        })

    # 1) 周点检 12 项阈值
    for cells in weekly[:12]:
        if len(cells) < 4:
            continue
        item, std = _clean(cells[1], 20), _clean(cells[3], 40)
        add("按周点检表，%s的合格标准是多少？超了怎么办？" % item,
            "点检标准/周点检表.md", "周点检项目（12 项）",
            [_anchor(item), item, "周点检项目"],
            _key_entities(std, 4), "停电类点检必须先停电验电挂牌上锁", item)

    # 2) 日点检 4 项
    for cells in daily[:24]:
        if len(items) >= 16:
            break
        if len(cells) < 4 or len(cells[0]) > 4:
            continue
        item = _clean(cells[1], 18)
        add("日点检里%s这一项怎么判合格？标准值多少？" % item,
            "点检标准/日点检表.md", "日点检表",
            [_anchor(item), item, "日点检"],
            _key_entities(" ".join(cells), 4), "涉及带电部位检查必须停电验电挂牌", item)

    # 3) 备件 8 项：库存 + 安全线 + 型号
    for cells in spares[:8]:
        if len(cells) < 7:
            continue
        name, model, stock, safety_line = _clean(cells[1], 18), _clean(cells[2], 24), cells[5], cells[6]
        add("%s现在库存够不够？安全库存线是多少？型号是什么？" % name,
            "备件管理/备件安全库存表.md", "一、备件安全库存总表（27 项）",
            [_anchor(name), name, "安全库存"],
            [model[:12], stock, safety_line], "", name)

    # 4) 保养计划 6 项：周期与工时
    for cells in maint:
        if len(items) >= 30:
            break
        if len(cells) < 5:
            continue
        item = _clean(cells[1], 20)
        add("年度保养计划里%s的周期和工时是怎么定的？" % item,
            "保养计划/年度保养计划.md", "四、预防性更换周期表",
            [_anchor(item), item, "周期"],
            _key_entities(" ".join(cells), 4), "保养作业须办票并执行停送电安全措施", item)

    return items[:30]


def build_c() -> list:
    """C 类 30 条：高危停机与应急场景（显式指定目标文档与锚点，避免映射错误）。"""
    items = []
    for i, (query, doc, section, anchor, safety) in enumerate(C_SPEC):
        items.append({
            "test_id": "GOLDEN-C%03d" % (i + 1),
            "category": "高危停机及应急场景",
            "query": query,
            "query_metadata": {"device_type": "高危场景", "fault_code": "", "component_id": section[:12]},
            "ground_truth": {
                "expected_doc": doc,
                "expected_section": section,
                "section_keywords": [anchor],
                "key_entities": [anchor],
                "required_safety_step": safety,
                "expected_spare_part_no": None,
            },
        })
    return items


def main():
    parser = KbParser()
    a, b, c = build_a(parser), build_b(parser), build_c()
    records = a + b + c
    # 重新编号，保证 test_id 唯一且连续
    for i, r in enumerate(records, start=1):
        r["test_id"] = "GOLDEN-%03d" % i
    out = SETTINGS.golden_path
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        for r in records:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print("[OK] 黄金测试集已生成：%s" % out)
    print("     A 类(短码/元器件)=%d  B 类(多表核验)=%d  C 类(高危应急)=%d  合计=%d"
          % (len(a), len(b), len(c), len(records)))


if __name__ == "__main__":
    main()
