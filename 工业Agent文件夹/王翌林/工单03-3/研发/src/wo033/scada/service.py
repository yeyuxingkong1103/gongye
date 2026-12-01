# -*- coding: utf-8 -*-
"""SCADA 数据服务：并发查询、Quality Flag、阈值交叉校验、映射 Agent State。"""
from __future__ import annotations

import asyncio
from typing import Dict, List, Optional

from ..common.config import CONFIG, load_agent_config, load_yaml
from ..common.utils import now_iso
from .client import ScadaClient

# 只有已接入测点的设备才适用 SCADA；其他设备明确返回 NOT_APPLICABLE
INSTRUMENTED_DEVICES = {"EQ-PORT-CRANE-03"}


class ScadaService:
    """SCADA 数据服务：并发查询、Quality Flag、阈值交叉校验、映射 Agent State；集中维护该职责的数据与行为。"""
    def __init__(self, mode: str = "auto", scenario: str = "err04_overheat",
                 timeout_s: Optional[float] = None, retries: Optional[int] = None,
                 persist_logs: bool = True) -> None:
        self.agent_cfg = load_agent_config("single")
        scada_cfg = self.agent_cfg.get("scada", {})
        self.points_cfg: List[Dict] = scada_cfg.get("points", [])
        self.concurrency = int(scada_cfg.get("concurrency", 8))
        self.client = ScadaClient(mode=mode, scenario=scenario, timeout_s=timeout_s,
                                  retries=retries, persist_logs=persist_logs)
        self.scenario = scenario

    async def fetch_for_device(self, device_id: str, scenario: Optional[str] = None) -> Dict:
        if scenario and scenario != self.scenario:
            self.client = ScadaClient(mode=self.client.mode, scenario=scenario,
                                      timeout_s=self.client.timeout_s,
                                      retries=self.client.retries,
                                      persist_logs=self.client.persist_logs)
            self.scenario = scenario
        if device_id not in INSTRUMENTED_DEVICES:
            return {
                "applicable": False, "device_id": device_id, "points": [], "alarms": [],
                "data_status": "NOT_APPLICABLE", "degraded": False,
                "note": "该设备未接入 SCADA 测点；置信度按知识+图谱证据评估，不臆造现场数据",
                "collected_at": now_iso(),
            }
        xids = [p["xid"] for p in self.points_cfg]
        points_task = self.client.query_points(xids, concurrency=self.concurrency)
        alarms_task = self.client.query_active_alarms()
        points_res, alarms_res = await asyncio.gather(points_task, alarms_task)
        points = [self._map_point(row, cfg) for row, cfg in
                  zip(points_res["points"], self.points_cfg)]
        statuses = {p["data_status"] for p in points}
        data_status = ("MOCK" if "MOCK" in statuses else
                       "HISTORICAL" if "HISTORICAL" in statuses else
                       "UNAVAILABLE" if "UNAVAILABLE" in statuses and not statuses - {"UNAVAILABLE"}
                       else "REAL")
        alarms = (alarms_res.get("raw") or {}).get("data", []) or []
        cross = self.cross_check(points, alarms)
        return {
            "applicable": True, "device_id": device_id, "points": points, "alarms": alarms,
            "data_status": data_status, "degraded": bool(points_res["degraded"]),
            "quality_summary": self._quality_summary(points),
            "cross_check": cross, "timing": {"wall_ms": points_res["wall_ms"],
                                             "concurrency": points_res["concurrency"],
                                             "avg_point_ms": points_res["call"]["avg_point_ms"],
                                             "attempts": points_res["call"]["attempts"]},
            "raw_samples": [row["raw"] for row in points_res["points"][:2]],
            "scada_mode": points_res["mode"], "collected_at": now_iso(),
            "note": ("SCADA 为 MOCK 教学数据，已在证据与输出中标记 data_status=MOCK"
                     if data_status == "MOCK" else ""),
        }

    @staticmethod
    def _map_point(row: Dict, cfg: Dict) -> Dict:
        raw = row.get("raw") or {}
        value = raw.get("value")
        quality = str(raw.get("quality", "UNKNOWN")).upper()
        ts = raw.get("timestamp")
        age_s = None
        if isinstance(ts, (int, float)):
            import time
            age_s = round(max(0.0, time.time() - ts / 1000), 2)
        status = "UNKNOWN"
        if isinstance(value, (int, float)):
            if cfg.get("threshold_max") is not None and value > cfg["threshold_max"]:
                status = "HIGH"
            elif cfg.get("threshold_min") is not None and value < cfg["threshold_min"]:
                status = "LOW"
            else:
                status = "OK"
        return {
            "xid": cfg["xid"], "name": cfg.get("name", cfg["xid"]), "value": value,
            "unit": raw.get("unit", cfg.get("unit", "")), "quality": quality,
            "timestamp": ts, "age_s": age_s, "data_status": raw.get("dataStatus", "UNAVAILABLE"),
            "threshold": {"min": cfg.get("threshold_min"), "max": cfg.get("threshold_max")},
            "status": status, "attempts": row.get("attempts"),
            "elapsed_ms": row.get("elapsed_ms"), "degraded": row.get("degraded"),
            "errors": row.get("errors", []),
        }

    @staticmethod
    def _quality_summary(points: List[Dict]) -> Dict:
        return {
            "total": len(points),
            "good": sum(1 for p in points if p["quality"] == "GOOD"),
            "bad": sum(1 for p in points if p["quality"] in {"BAD", "UNCERTAIN"}),
            "stale": sum(1 for p in points if p["quality"] == "STALE"),
            "unavailable": sum(1 for p in points if p["value"] is None),
            "fallback": sum(1 for p in points if p.get("degraded")),
        }

    @staticmethod
    def cross_check(points: List[Dict], alarms: List[Dict]) -> Dict:
        violations, checks = [], []
        currents = [p["value"] for p in points if p["xid"].endswith("_CURRENT")
                    and isinstance(p["value"], (int, float))]
        if len(currents) == 3:
            avg = sum(currents) / 3
            imbalance = round((max(currents) - min(currents)) / avg * 100, 2) if avg else 0
            passed = imbalance <= 10
            checks.append({"check": "三相电流不平衡度", "value": imbalance, "unit": "%",
                           "limit": "≤10%", "passed": passed})
            if not passed:
                violations.append(f"三相电流不平衡度 {imbalance}% 超过 10%")
        for point in points:
            if point["status"] in {"HIGH", "LOW"}:
                limit = point["threshold"]
                violations.append(
                    f"{point['name']}({point['xid']})={point['value']}{point['unit']} "
                    f"超出阈值[{limit.get('min')}, {limit.get('max')}]")
                checks.append({"check": point["name"], "value": point["value"],
                               "unit": point["unit"], "limit": point["threshold"], "passed": False})
            elif point["status"] == "OK":
                checks.append({"check": point["name"], "value": point["value"],
                               "unit": point["unit"], "limit": point["threshold"], "passed": True})
        alarm_codes = [str(a.get("code", "")).upper() for a in alarms]
        if alarms:
            checks.append({"check": "活跃告警", "value": alarm_codes, "passed": True})
        else:
            checks.append({"check": "活跃告警", "value": [], "passed": True,
                           "note": "无活跃告警"})
        bad_quality = [p["xid"] for p in points if p["quality"] not in {"GOOD"}]
        return {"violations": violations, "checks": checks,
                "consistency": "CONFLICT" if violations else "CONSISTENT",
                "bad_quality_points": bad_quality,
                "alarm_codes": alarm_codes}
