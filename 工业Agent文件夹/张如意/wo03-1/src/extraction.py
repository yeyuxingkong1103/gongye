"""工单03-1 任务3：工业知识抽取与元数据标准化。

确定性算法（regex + 来自真实备件表的词表），不依赖 LLM 联网；
低置信度 < CONFIDENCE_THRESHOLD(0.75) 标 needs_review=true 进入人工队列。
所有 value 均为案例库原文片段，不凭空造实体。
"""
from __future__ import annotations

import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from common.config import CONFIDENCE_THRESHOLD, KB, MOCK, REAL_KB

from paths import ARTIFACTS

CASE_FILE = "故障库/50个故障案例库.md"
SPARE_FILE = "备件管理/备件安全库存表.md"
CASE_HEAD = re.compile(r"^###\s*案例\s*(\d+)[｜|]\s*(.+?)\s*$", re.M)
FIELD = re.compile(r"^-\s*\*\*(现象|排查步骤|根本原因|处理方案|预防措施)\*\*：(.+?)\s*$", re.M)
CATEGORY = re.compile(
    r"^#\s*第[一二三四五]类[：:]\s*(.+?)（案例\s*(\d+)\s*[—–\-~至]+\s*(\d+)）", re.M
)

CODE_PATTERNS = [
    ("故障码", re.compile(r"\b(?:SF/ERR|ERR\d{2})\b")),
    ("报警代码", re.compile(r"\b(?:F\d{5}|A\.\d{3}|OC|OV|UV|OL)\b")),
    ("通讯协议/组件", re.compile(r"\b(?:PROFIBUS|PROFINET|Modbus\s*RTU|RS485|ET200|OB86|GSDML)\b", re.I)),
    ("PLC型号/组件", re.compile(r"\b(?:S7-300|S7-1200|CPU1214C)\b")),
    ("传感器型号", re.compile(r"\b(?:PT100|Pt100)\b")),
    ("母胎短码(MOCK)", re.compile(r"\b(?:ERR04|KM1|QF2|IGBT|汇川)\b")),
]

# 元器件词表：全部来自案例库/备件表原文出现的具体词汇
COMPONENT_TERMS = [
    "接触器", "断路器", "熔断器", "熔芯", "继电器", "编码器", "接近开关", "光电开关",
    "压力变送器", "温度传感器", "温度开关", "安全光幕", "限位开关", "液位开关",
    "称重传感器", "低压回路", "抱闸整流器", "制动电阻", "再生电阻", "交换机",
    "中继器", "开关电源", "柜顶风扇", "滤波器", "电抗器", "海绵",
    "电缆", "端子", "开关", "模块", "电源", "传感器", "轴承", "风扇",
]
GENERIC_TERMS = {"电缆", "端子", "开关", "模块", "电源", "传感器", "风扇"}


def _device_from_title(title: str) -> str:
    for kw in ("电机", "PLC", "伺服", "通讯", "传感器"):
        if kw.lower() in title.lower():
            return kw
    return title.replace("故障", "").strip()


def parse_cases() -> list[dict]:
    """按五段式解析 50 个案例；设备类型来自真实分类标题。"""
    text = (KB / CASE_FILE).read_text(encoding="utf-8")
    ranges = [(int(m.group(2)), int(m.group(3)), _device_from_title(m.group(1)))
              for m in CATEGORY.finditer(text)]
    heads = list(CASE_HEAD.finditer(text))
    out = []
    for i, m in enumerate(heads):
        no, title = m.group(1), m.group(2).strip()
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        body = text[m.end():end]
        fields = {fm.group(1): fm.group(2).strip() for fm in FIELD.finditer(body)}
        device = next((d for lo, hi, d in ranges if lo <= int(no) <= hi), "未知")
        out.append({
            "case_no": no,
            "title": title,
            "device": device,
            "fields": fields,
            "source": f"{CASE_FILE}#案例 {no}",
        })
    return out


def spare_parts() -> list[dict]:
    """解析备件安全库存表 27 项（序号/名称/型号/品牌均来自原文）。"""
    text = (KB / SPARE_FILE).read_text(encoding="utf-8")
    out = []
    for line in text.splitlines():
        m = re.match(r"^\|\s*(\d+)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|\s*([^|]+?)\s*\|", line)
        if m and 1 <= int(m.group(1)) <= 27:
            out.append({"no": int(m.group(1)), "name": m.group(2).strip(),
                        "model": m.group(3).strip(), "brand": m.group(4).strip()})
    return out


def _entity(etype: str, value: str, conf: float, evidence: str, is_mock: bool = False) -> dict:
    return {
        "type": etype,
        "value": value,
        "confidence": round(conf, 2),
        "needs_review": bool(is_mock or conf < CONFIDENCE_THRESHOLD),
        "data_status": MOCK if is_mock else REAL_KB,
        "evidence": evidence,
    }


def extract_entities() -> dict:
    """抽取实体与元数据，生成 needs_review 人工复核队列。"""
    cases = parse_cases()
    spares = spare_parts()
    out_cases = []
    queue = []
    by_type: dict[str, int] = {}

    for c in cases:
        full = "\n".join(c["fields"].values())
        entities = []

        def add(e: dict):
            entities.append(e)
            by_type[e["type"]] = by_type.get(e["type"], 0) + 1
            if e["needs_review"]:
                reason = "母胎短码(MOCK，教学库计数为0)" if e["data_status"] == MOCK else \
                         f"低置信度 {e['confidence']} < {CONFIDENCE_THRESHOLD}"
                queue.append({
                    "case_no": c["case_no"], "type": e["type"], "value": e["value"],
                    "confidence": e["confidence"], "reason": reason,
                    "evidence": e["evidence"], "review_decision": "PENDING_HUMAN_REVIEW",
                })

        add(_entity("设备", c["device"], 0.98, c["source"]))
        add(_entity("故障", c["title"], 0.96, c["source"]))
        for etype, pat in CODE_PATTERNS:
            for m in pat.finditer(full):
                is_mock = "MOCK" in etype
                add(_entity(etype if not is_mock else "母胎短码", m.group(0),
                            0.30 if is_mock else 0.88, c["source"], is_mock))
        for term in COMPONENT_TERMS:
            if term in full:
                add(_entity("元器件", term, 0.70 if term in GENERIC_TERMS else 0.82, c["source"]))
        for sp in spares:
            if sp["model"] and sp["model"] in full:
                add(_entity("备件", sp["model"], 0.86, f"{SPARE_FILE}#序号{sp['no']}"))
            elif len(sp["name"]) >= 3 and sp["name"] in full:
                add(_entity("备件", sp["name"], 0.70, f"{SPARE_FILE}#序号{sp['no']}"))

        out_cases.append({
            "case_no": c["case_no"],
            "device": c["device"],
            "fault": c["title"],
            "source": c["source"],
            "metadata": {"five_sections": c["fields"], "field_count": len(c["fields"])},
            "entities": entities,
            "needs_review": any(e["needs_review"] for e in entities),
        })

    result = {
        "source": CASE_FILE,
        "spare_source": SPARE_FILE,
        "extraction_method": "deterministic regex + vocabulary from spare table (no LLM, no network)",
        "data_status": REAL_KB,
        "confidence_threshold": CONFIDENCE_THRESHOLD,
        "stats": {
            "cases": len(out_cases),
            "spare_items": len(spares),
            "entity_total": sum(len(c["entities"]) for c in out_cases),
            "by_type": dict(sorted(by_type.items())),
            "needs_review_count": len(queue),
        },
        "cases": out_cases,
        "review_queue": queue,
        "honesty_note": ("ERR04/KM1/QF2/IGBT/汇川 在教学库计数均为0，母胎设定标 MOCK；"
                         "needs_review 队列给出待人工复核结论 PENDING_HUMAN_REVIEW，不伪造专家签字。"),
    }
    (ARTIFACTS / "wo03-1_entities.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return result


if __name__ == "__main__":
    r = extract_entities()
    print(r["stats"])
