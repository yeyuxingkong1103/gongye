# -*- coding: utf-8 -*-
"""任务1：黑话识别、实体抽取与 Query 标准化。"""
from __future__ import annotations

from wo032.rewrite.normalizer import IndustrialNormalizer


def test_err04_not_overridden_by_err02():
    normalizer = IndustrialNormalizer()
    result = normalizer.normalize("主起升汇川变频器跳红灯报04，设备启动不了，怎么处理？")
    codes = result["entities"]["fault_codes"]
    assert "ERR04" in codes
    assert "ERR02" not in codes
    assert any(c["resolved"] == "ERR04" for c in result["candidates"])


def test_slang_mapping_applied():
    normalizer = IndustrialNormalizer()
    result = normalizer.normalize("电机嗡嗡响还发烫")
    assert "缺相" in result["normalized_query"] or "异响" in result["normalized_query"]
    assert "过热" in result["normalized_query"]
    assert set(result["slang_used"]) >= {"嗡嗡响", "发烫"}


def test_component_and_model_extraction():
    normalizer = IndustrialNormalizer()
    entities = normalizer.extract_entities("KM1 吸合后 QF2 跳闸，HD1000 变频器报 ERR04")
    assert "KM1" in entities["components"]
    assert "QF2" in entities["components"]
    assert "HD1000" in entities["device_models"]
    assert "ERR04" in entities["fault_codes"]


def test_bidirectional_dictionary_check():
    normalizer = IndustrialNormalizer()
    report = normalizer.verify_bidirectional()
    assert report["passed"] is True
    assert report["entries"] >= 40


def test_original_codes_preserved():
    normalizer = IndustrialNormalizer()
    result = normalizer.normalize("报 A.410 是什么故障")
    assert "A.410" in result["normalized_query"]
    assert "A.410" in result["entities"]["fault_codes"]
