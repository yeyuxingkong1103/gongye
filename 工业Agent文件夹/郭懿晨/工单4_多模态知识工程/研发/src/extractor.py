"""工单4（03-1）—— 工业知识抽取与元数据标准化。

用 Pandas + 正则清洗空值/异常字符/重复行并保留清洗前后对照；抽取统一
知识字段（故障码/元器件/维修步骤/安全规范/备件编码）；置信度低于阈值
的字段标记 needs_review=true 进入人工复核队列。
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Dict, List

import pandas as pd

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from farmind.loader import CaseParser           # noqa: E402
from farmind.models import FaultCase            # noqa: E402
from farmind.storage import DocumentStore       # noqa: E402

CODE_PATTERN = re.compile(r"[A-Z]{2,}[-A-Z0-9]*\d*[A-Z0-9]*")
ABNORMAL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")  # 控制字符

STANDARD_FIELDS = ["case_id", "device_type", "fault_code", "component_id", "phenomenon",
                   "steps", "root_cause", "solution", "prevention", "spare_part",
                   "safety_required", "source", "confidence", "needs_review"]


@dataclass
class ExtractionResult:
    """单案例抽取结果。"""
    case_id: str
    device_type: str
    fault_code: str
    component_id: str
    phenomenon: str
    steps: List[str]
    root_cause: str
    solution: str
    prevention: str
    spare_part: str
    safety_required: bool
    source: str
    confidence: float
    needs_review: bool

    def to_dict(self) -> dict:
        return asdict(self)


class KnowledgeExtractor:
    """故障案例 → 标准化知识字段。"""

    def __init__(self, review_threshold: float = 0.6) -> None:
        self.review_threshold = review_threshold
        self.clean_stats: Dict = {}

    @staticmethod
    def _component_from_codes(codes: List[str]) -> str:
        """优先取元器件类编号（KM/QF/FR），否则取首个代码。"""
        for prefix in ("KM", "QF", "FR"):
            for c in codes:
                if c.startswith(prefix):
                    return c
        return codes[0] if codes else ""

    def extract_case(self, case: FaultCase) -> ExtractionResult:
        """抽取单案例并计算置信度/复核标记。"""
        all_text = " ".join([case.title, case.phenomenon, case.root_cause,
                             case.solution, " ".join(case.steps)])
        codes = CODE_PATTERN.findall(all_text)
        fault_code = case.fault_code or (codes[0] if codes else "")
        component = self._component_from_codes(codes)
        # 置信度：五个核心字段的完整度加权
        present = [bool(case.phenomenon), bool(case.steps), bool(case.root_cause),
                   bool(case.solution), bool(fault_code)]
        confidence = round(sum(present) / len(present), 2)
        needs_review = confidence < self.review_threshold or not case.root_cause
        return ExtractionResult(
            case_id=case.case_id, device_type=case.category, fault_code=fault_code,
            component_id=component, phenomenon=case.phenomenon, steps=case.steps,
            root_cause=case.root_cause or "待确认", solution=case.solution,
            prevention=case.prevention, spare_part=case.spare_part or "",
            safety_required=case.safety_required, source=case.source,
            confidence=confidence, needs_review=needs_review,
        )

    def extract_all(self, cases: List[FaultCase] | None = None) -> List[ExtractionResult]:
        """抽取全部案例并做 Pandas 清洗去重。"""
        cases = cases if cases is not None else CaseParser().parse_case_library()
        raw = [self.extract_case(c).to_dict() for c in cases]
        before = len(raw)

        df = pd.DataFrame(raw)
        # 清洗：去除控制字符、去空白、按 case_id 去重、空值标注
        for col in ("phenomenon", "root_cause", "solution", "prevention"):
            if col in df.columns:
                df[col] = df[col].astype(str).str.replace(ABNORMAL, "", regex=True).str.strip()
        df = df.drop_duplicates(subset=["case_id"], keep="first")
        df = df.fillna(value={"fault_code": "", "spare_part": ""})
        after = len(df)
        self.clean_stats = {"before": before, "after": after, "dropped": before - after}
        return [ExtractionResult(**row) for row in df.to_dict("records")]

    def write_to_mongo(self, results: List[ExtractionResult]) -> int:
        """写入 DocumentStore，按设备型号/故障码/元器件建索引。"""
        store = DocumentStore("knowledge")
        for r in results:
            store.insert(r.to_dict())
        store.ensure_index("fault_code")
        store.ensure_index("component_id")
        store.ensure_index("device_type")
        store.flush()
        return len(store.all())

    def review_queue(self, results: List[ExtractionResult]) -> List[dict]:
        """低置信度复核队列。"""
        return [r.to_dict() for r in results if r.needs_review]


if __name__ == "__main__":
    ex = KnowledgeExtractor()
    results = ex.extract_all()
    print("清洗统计:", ex.clean_stats)
    print("抽取条数:", len(results), "复核队列:", len(ex.review_queue(results)))
    print("示例:", results[0].to_dict())
