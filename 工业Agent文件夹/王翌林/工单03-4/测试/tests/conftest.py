# -*- coding: utf-8 -*-
"""pytest 公共夹具：隔离存储的 Runtime、诊断样本、标准角色。"""
from __future__ import annotations

import copy

import pytest

from wo034.common.config import CONFIG
from wo034.common.utils import json_read
from wo034.orchestrator.closed_loop import ClosedLoop
from wo034.orchestrator.runtime import Runtime


@pytest.fixture()
def runtime(tmp_path) -> Runtime:
    return Runtime(base_dir=tmp_path)


@pytest.fixture()
def supervisor(runtime):
    return runtime.actors()["supervisor"]


@pytest.fixture()
def technician(runtime):
    return runtime.actors()["technician"]


@pytest.fixture()
def expert(runtime):
    return runtime.actors()["expert"]


@pytest.fixture()
def diagnosis_g120() -> dict:
    return copy.deepcopy(json_read(CONFIG.CONFIG_DIR / "mock" / "diagnosis_g120.json"))


@pytest.fixture()
def diagnosis_shortage() -> dict:
    return copy.deepcopy(json_read(CONFIG.DIAGNOSIS_SAMPLE))


@pytest.fixture()
def loop(runtime) -> ClosedLoop:
    return ClosedLoop(runtime)
