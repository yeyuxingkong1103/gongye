# -*- coding: utf-8 -*-
"""工单一运行脚本：资产盘点 + 文档盘点 + 契约校验 + ROI。"""
import json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))
from src.asset_inventory import build_inventory
from src.contracts import validate_batch, sample_points, CONTRACTS
from src.roi import three_scenarios
from src.industry_glossary import stats as gloss_stats
from src.architecture_spec import capacity_plan


def main():
    out = ROOT / "output"
    out.mkdir(exist_ok=True)
    inv = build_inventory(ROOT / "data" / "knowledge_base")
    (out / "inventory.json").write_text(json.dumps(inv, ensure_ascii=False, indent=2), encoding="utf-8")
    contract = validate_batch(sample_points())
    contract["contracts"] = {k: {kk: vv for kk, vv in v.items() if kk != "fields"} for k, v in CONTRACTS.items()}
    (out / "contract_validation.json").write_text(json.dumps(contract, ensure_ascii=False, indent=2), encoding="utf-8")
    roi = three_scenarios()
    (out / "roi.json").write_text(json.dumps(roi, ensure_ascii=False, indent=2), encoding="utf-8")
    plan = capacity_plan()
    (out / "capacity.json").write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    print("assets", inv["summary"]["assets"], "docs", inv["docs"]["doc_count"],
          "integrity", contract["integrity"], "ROI(保守)", roi["conservative"]["total"],
          "词表", gloss_stats()["terms"])


if __name__ == "__main__":
    main()
