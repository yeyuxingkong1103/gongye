# -*- coding: utf-8 -*-
"""任务2：ERP 备件查询、并发、超时重试、Fallback、缓存与调拨草稿。"""
from __future__ import annotations

import pytest

from wo034.erp.client import ErpClient
from wo034.erp.mock_backend import ErpMockBackend
from wo034.erp.spare_tool import SpareInventoryTool

from helpers import prepare_until_approval


async def test_query_in_stock(runtime):
    result = await runtime.erp_tool.query_spare_inventory(
        "SP-DRV-VFD-G120-5K5", "华东", 1, "WO-DEMO-1")
    assert result["local_stock"] == 1
    assert result["safety_stock"] == 1
    assert result["is_shortage"] is False
    assert result["stock_status"] == "INSTOCK"
    assert result["stock_data_status"] == "MOCK"
    assert result["allow_dispatch"] is True
    assert result["source"] == "ERP-MOCK" and result["timestamp"]
    assert result["contract_version"].startswith("erp-spare-contract")


async def test_query_shortage_with_cross_warehouse(runtime):
    result = await runtime.erp_tool.query_spare_inventory("SP-INV-IGBT-03", "华东", 1)
    assert result["local_stock"] == 0
    assert result["is_shortage"] is True
    assert result["allow_dispatch"] is False
    assert result["stock_status"] == "SHORTAGE"
    assert result["cross_warehouse"]
    assert all(c["site"] != "East_China" for c in result["cross_warehouse"])


async def test_timeout_fallback_unknown_blocks_dispatch(runtime):
    backend = ErpMockBackend(latency_ms=0, error_mode="timeout")
    client = ErpClient(backend=backend, timeout_s=0.05, retries=1)
    result = await client.query_part("SP-INV-IGBT-03", "华东")
    assert result["stock_data_status"] == "UNKNOWN"
    assert result["local_stock"] is None
    assert result["allow_dispatch"] is False
    assert result["errors"]
    stats = client.metrics.snapshot()
    assert stats["fallbacks"] >= 1


async def test_flaky_upstream_recovers_by_retry():
    backend = ErpMockBackend(latency_ms=0, error_mode="flaky", fail_times=1)
    client = ErpClient(backend=backend, timeout_s=1.0, retries=2)
    result = await client.query_part("SP-DRV-VFD-G120-5K5", "华东")
    assert result["stock_data_status"] == "MOCK"
    assert result["local_stock"] == 1
    assert backend.attempts >= 1


async def test_async_concurrency_and_p95(runtime):
    runtime.erp_client.metrics.reset()
    await runtime.erp_tool.query_spare_inventory("SP-DRV-VFD-G120-5K5", "华东")
    stats = runtime.erp_client.metrics.snapshot()
    assert stats["max_concurrency"] == 5
    assert stats["p95_ms"] > 0
    assert stats["calls"] == 1


async def test_cache_hit_and_invalidation(runtime):
    first = await runtime.erp_tool.query_spare_inventory("SP-DRV-VFD-G120-5K5", "华东")
    second = await runtime.erp_tool.query_spare_inventory("SP-DRV-VFD-G120-5K5", "华东")
    assert first.get("cache") != "HIT"
    assert second.get("cache") == "HIT"
    removed = runtime.erp_client.invalidate_cache()
    assert removed >= 1
    third = await runtime.erp_tool.query_spare_inventory("SP-DRV-VFD-G120-5K5", "华东")
    assert third.get("cache") != "HIT"


async def test_missing_part_not_found(runtime):
    result = await runtime.erp_tool.query_spare_inventory("SP-NOT-EXIST-01", "华东")
    assert result["found"] is False
    assert result["is_shortage"] is True
    assert result["allow_dispatch"] is False


def test_transfer_draft_is_only_draft(runtime, supervisor, diagnosis_shortage):
    data = prepare_until_approval(runtime, supervisor, diagnosis_shortage)
    drafts = data["spare"]["transfer_drafts"]
    assert drafts and drafts[0]["status"] == "DRAFT"
    assert drafts[0]["submitted"] is False
    assert drafts[0]["requires_approval"] is True
    assert drafts[0]["from_site"] == "华南"
    assert "未经维修主管审批" in drafts[0]["note"]


def test_transfer_draft_helper_direct():
    tool = SpareInventoryTool(ErpClient(ErpMockBackend(latency_ms=0)))
    draft = tool.create_transfer_draft({
        "part_no": "SP-INV-IGBT-03", "name": "IGBT 模块", "site_name": "华东",
        "requested_quantity": 1,
        "cross_warehouse": [{"site": "South_China", "stock": 12, "eta_days": 1.5}]},
        "WO-1", "S-9001")
    assert draft["draft_id"].startswith("TR-")
    assert draft["to_site"] == "华东"


def test_erp_unknown_blocks_dispatch(runtime, supervisor, diagnosis_g120):
    import asyncio

    from helpers import create_workorder

    wo = create_workorder(runtime, supervisor, diagnosis_g120)["workorder"]
    runtime.erp_backend.error_mode = "down"
    runtime.erp_client.timeout_s = 0.05
    runtime.erp_client.retries = 0
    spare = asyncio.run(runtime.erp_tool.query_for_workorder(wo, supervisor.user_id))
    runtime.workorders.fill_spare_result(wo["workorder_id"], spare["results"],
                                         spare["transfer_drafts"], supervisor)
    recommend = runtime.dispatch.recommend(wo["workorder_id"], supervisor)
    assert recommend["blocked"] is True
    assert any("库存状态未知" in reason for reason in recommend["block_reasons"])
    assert recommend["approval"] is None
