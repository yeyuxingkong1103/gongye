# -*- coding: utf-8 -*-
"""工单一交付程序：盘点与规格核验命令行入口。"""
import argparse, json, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from src.asset_inventory import build_inventory
from src.contracts import validate_batch, sample_points
from src.roi import three_scenarios


def main():
    ap = argparse.ArgumentParser(description="IFD-Agent 工单一：资产盘点与契约校验")
    ap.add_argument("--kb", default=str(ROOT / "data" / "knowledge_base"))
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    inv = build_inventory(Path(a.kb))
    res = {"summary": inv["summary"], "docs": inv["docs"]["doc_count"],
           "cases": inv["docs"]["case_count"], "contract": validate_batch(sample_points()),
           "roi": three_scenarios()}
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"资产 {inv['summary']['assets']} 台/套，文档 {inv['docs']['doc_count']} 份，"
              f"案例 {inv['docs']['case_count']} 个，契约完整率 {res['contract']['integrity']}%，"
              f"保守年化收益 {res['roi']['conservative']['total']} 万元")


if __name__ == "__main__":
    main()
