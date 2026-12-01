# -*- coding: utf-8 -*-
"""外部工具单元测试：SCADA 降级、ERP 缺件/未知、EAM 幂等与派工。"""

import asyncio
import unittest

from src.tools.eam import EamClient
from src.tools.erp import ErpClient
from src.tools.scada import ScadaClient


class TestScada(unittest.TestCase):
    """SCADA 测点查询与降级。"""

    def test_points_and_threshold(self):
        client = ScadaClient({"mode": "mock"})
        result = asyncio.run(client.get_points(["DP_INVERTER_01_DC_VOLT",
                                                "DP_INVERTER_01_TEMP"]))
        self.assertEqual(result["available"], 2)
        volt = result["points"]["DP_INVERTER_01_DC_VOLT"]
        self.assertEqual(volt["value"], 585.0)
        self.assertEqual(volt["data_status"], "MOCK")
        self.assertGreater(volt["value"], volt["threshold"][1])

    def test_unknown_point_degraded(self):
        client = ScadaClient({"mode": "mock"})
        point = asyncio.run(client.get_point("NOT_EXIST"))
        self.assertFalse(point["available"])
        self.assertEqual(point["quality"], "BAD")

    def test_real_mode_unreachable_fallback(self):
        """真实模式指向不可达地址时必须降级而不是抛异常。"""
        client = ScadaClient({"mode": "real", "base_url": "http://127.0.0.1:9",
                              "timeout_seconds": 0.2, "max_retries": 0})
        point = asyncio.run(client.get_point("DP_INVERTER_01_TEMP"))
        self.assertFalse(point["available"])
        self.assertEqual(point["data_status"], "UNAVAILABLE")


class TestErp(unittest.TestCase):
    """ERP 库存查询：缺件与未知物料不得假定有货。"""

    def test_shortage_and_cross_warehouse(self):
        client = ErpClient({"mode": "mock"})
        data = asyncio.run(client.query_spare_inventory("SP-INV-IGBT-03", "East_China"))
        self.assertTrue(data["is_shortage"])
        self.assertEqual(data["local_stock"], 0)
        self.assertTrue(data["cross_warehouse"])
        self.assertGreater(data["cross_warehouse"][0]["stock"], 0)

    def test_unknown_part(self):
        client = ErpClient({"mode": "mock"})
        data = asyncio.run(client.query_spare_inventory("SP-NOT-EXIST", "East_China"))
        self.assertEqual(data["stock_status"], "UNKNOWN")
        self.assertIsNone(data["local_stock"])

    def test_batch_blocks_auto_dispatch_when_unknown(self):
        client = ErpClient({"mode": "mock"})
        result = asyncio.run(client.query_many(
            [{"part_no": "SP-INV-IGBT-03"}, {"part_no": "SP-NOT-EXIST"}], "East_China"))
        self.assertFalse(result["allow_auto_dispatch"])
        self.assertEqual(result["unknown_count"], 1)


class TestEam(unittest.TestCase):
    """EAM 幂等建单与状态同步。"""

    def test_idempotent_create(self):
        client = EamClient({"mode": "mock"})
        payload = {"workorder_id": "WO-TEST-001", "assignee": "T-001"}
        first = asyncio.run(client.create_and_dispatch(payload, approved_by="主管A"))
        second = asyncio.run(client.create_and_dispatch(payload, approved_by="主管A"))
        self.assertFalse(first["idempotent"])
        self.assertTrue(second["idempotent"])
        self.assertEqual(second["status"], "已派工")

    def test_technicians_and_status(self):
        client = EamClient({"mode": "mock"})
        techs = asyncio.run(client.query_technicians("East_China", "高压电工持证"))
        self.assertTrue(any("高压电工持证" in t["skills"] for t in techs))
        asyncio.run(client.create_and_dispatch({"workorder_id": "WO-TEST-002",
                                                "assignee": "T-001"}, approved_by="主管A"))
        result = asyncio.run(client.update_status("WO-TEST-002", "维修中", "T-001", "开始维修"))
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], "维修中")


if __name__ == "__main__":
    unittest.main()
