# -*- coding: utf-8 -*-
from src.bench_quant import run as bench_run
from src.loadtest import run as load_run
from scripts.healthcheck import CHECKS


def test_quant_order():
    rows = bench_run()["profiles"]
    assert rows[0]["throughput_tps"] < rows[-1]["throughput_tps"]
    assert rows[-1]["gpu_mem_gb"] < rows[0]["gpu_mem_gb"]


def test_loadtest_p95():
    r = load_run(20)
    assert r["p95_s"] < 3.0
    assert r["error_rate"] <= 1.0
