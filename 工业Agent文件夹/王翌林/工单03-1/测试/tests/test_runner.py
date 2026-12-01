# -*- coding: utf-8 -*-
"""任务1：超时 / 重试 / 指数退避 / 异常落盘测试。"""
from __future__ import annotations

import time

from wo031.common.config import CONFIG
from wo031.common.storage import SqlLedger
from wo031.common.utils import read_jsonl
from wo031.ingest.runner import AsyncParseRunner, ParseTask


class SlowFailingParser:
    """模拟始终超时的解析器，用于验证异常治理而非静默跳过。"""

    def parse(self, *args, **kwargs):
        time.sleep(0.3)
        raise TimeoutError("模拟解析超时")

    def save(self, result):
        raise AssertionError("不应走到保存步骤")


def test_timeout_retry_and_error_record(tmp_path, monkeypatch):
    monkeypatch.setattr(CONFIG, "STORE_DIR", tmp_path)
    runner = AsyncParseRunner(
        parser=SlowFailingParser(),
        ledger=SqlLedger(sqlite_path=tmp_path / "ledger.db"),
        concurrency=2, timeout_s=0.05, retries=1, backoff_s=0.01, mineru_rtt_s=0,
    )
    task = ParseTask(doc_id="DOC-TIMEOUT", path="故障库/不存在.md", category="故障库", fmt=".md")
    result = runner.run_concurrent([task])
    assert result["failed"] == 1
    row = result["files"][0]
    assert row["retries"] == 1
    errors = read_jsonl(tmp_path / "parse_errors.jsonl")
    assert errors and errors[0]["error_type"] == "TIMEOUT"
    assert errors[0]["retries"] == 1
    assert errors[0]["doc_id"] == "DOC-TIMEOUT"


def test_retry_count_is_limited(tmp_path):
    calls = {"n": 0}

    class CountingParser:
        def parse(self, *args, **kwargs):
            calls["n"] += 1
            raise RuntimeError("boom")

    runner = AsyncParseRunner(parser=CountingParser(), ledger=SqlLedger(sqlite_path=tmp_path / "l.db"),
                              concurrency=1, timeout_s=5, retries=2, backoff_s=0, mineru_rtt_s=0)
    task = ParseTask(doc_id="DOC-X", path="x.md", category="故障库", fmt=".md")
    runner.run_concurrent([task])
    assert calls["n"] == 3  # 1 次初始 + 2 次重试，符合“最多 3 次（含首次）”口径
