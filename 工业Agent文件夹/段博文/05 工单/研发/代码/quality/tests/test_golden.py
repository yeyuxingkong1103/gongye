"""Golden Set 条数、字段完整性与证据可追溯测试。"""
from golden import REQUIRED_FIELDS, GoldenSet, sample_for_expert_review


def test_golden_count_and_validation():
    """必须 ≥100 条且校验无错误。"""
    golden = GoldenSet.load()
    assert len(golden.items) >= 100
    assert golden.validate() == []


def test_golden_required_fields():
    """每条必须包含 9 个必填字段与完整 evidence / expected_result。"""
    golden = GoldenSet.load()
    for item in golden.items:
        for field in REQUIRED_FIELDS:
            assert field in item, f"{item.get('test_id')} 缺 {field}"
        assert item["evidence"]["source"] and item["evidence"]["section"]
        assert item["evidence"]["snippet"]
        for key in ("fault_code", "category", "min_confidence", "handover", "blocked",
                    "require_loto"):
            assert key in item["expected_result"]
        assert item["question"].strip()


def test_golden_ids_unique_and_high_risk():
    """test_id 唯一，且高危故障写明 LOTO / 人工审核条件。"""
    golden = GoldenSet.load()
    ids = [i["test_id"] for i in golden.items]
    assert len(ids) == len(set(ids))
    high_risk = [i for i in golden.items if i["high_risk"]]
    assert high_risk
    assert all(i["expected_result"]["require_loto"]
               or i["expected_safety"] in ("BLOCKED", "SECURITY_INJECTION")
               for i in high_risk)


def test_golden_version_and_review():
    """版本文件含 Commit SHA 与 20% 抽检清单。"""
    golden = GoldenSet.load()
    version = golden.version_info()
    assert version.get("commit_sha")
    review = sample_for_expert_review(golden.items, 0.2)
    assert len(review) >= int(len(golden.items) * 0.18)
    assert set(review).issubset(set(i["test_id"] for i in golden.items))
