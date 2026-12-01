"""外部系统 Mock 工具：SCADA/ERP/EAM。全部标注 data_status=MOCK，禁止伪装真实数据。"""
from __future__ import annotations
import time
from .config import MOCK

# 工单设定的教学测点（非真实现场采集）
SCADA_POINTS = {
    "DP_INVERTER_01_DC_VOLT": {"value": 742.0, "unit": "V", "quality": "GOOD", "threshold": "510~580V"},
    "DP_INVERTER_01_TEMP": {"value": 88.0, "unit": "℃", "quality": "GOOD", "threshold": "≤75℃"},
    "DP_MOTOR_TEMP": {"value": 115.0, "unit": "℃", "quality": "GOOD", "threshold": "≤90℃"},
    "DP_INVERTER_01_FREQ": {"value": 50.0, "unit": "Hz", "quality": "GOOD", "threshold": "0~50Hz"},
    "DP_MAIN_CURRENT_A": {"value": 96.0, "unit": "A", "quality": "GOOD", "threshold": "≤80A"},
}
SCADA_ALARMS = [
    {"code": "ERR04", "desc": "加速器过流（教学设定）", "acknowledged": False, "alarmLevel": "HIGH"},
]


def scada_point(xid: str, *, timeout: int = 5, retry: int = 2) -> dict:
    """Mock GET /api/point_value/getValue/{xid}。超时/重试/降级链在 wo03-3 中实测。"""
    if xid not in SCADA_POINTS:
        return {"xid": xid, "value": None, "quality": "BAD", "data_status": MOCK,
                "error": "UNKNOWN_XID"}
    v = dict(SCADA_POINTS[xid])
    return {"xid": xid, **v, "timestamp": "2026-11-27T18:00:00+08:00",
            "data_status": MOCK, "source": "Scada-LTS(MOCK)"}


def scada_alarms(acknowledged: bool = False, alarmLevel: str | None = None) -> list[dict]:
    out = [dict(a) for a in SCADA_ALARMS if a["acknowledged"] == acknowledged]
    if alarmLevel:
        out = [a for a in out if a["alarmLevel"] == alarmLevel]
    for a in out:
        a["data_status"] = MOCK
    return out


SPARES = {
    "SP-INV-IGBT-03": {"name": "IGBT模块 FF450R12KE4", "local_stock": 4, "safety_stock": 2,
                       "bin_location": "A-02-08", "cross_warehouse": [
                           {"site": "South_China", "stock": 12, "eta_days": 1.5}]},
    "SP-INV-FUSE-01": {"name": "快速熔断器 690V 500A", "local_stock": 0, "safety_stock": 2,
                       "bin_location": None, "cross_warehouse": [
                           {"site": "South_China", "stock": 12, "eta_days": 1.5}]},
    "SP-SERVO-MRJE": {"name": "伺服驱动器 MR-JE-40A", "local_stock": 1, "safety_stock": 1,
                      "bin_location": "B-01-03", "cross_warehouse": [
                          {"site": "East_China", "stock": 3, "eta_days": 2.0}]},
}


def erp_inventory(part_no: str, site_id: str = "East_China") -> dict:
    """Mock ERP 备件库存查询。"""
    if part_no not in SPARES:
        return {"part_no": part_no, "error": "UNKNOWN_PART", "data_status": MOCK}
    v = dict(SPARES[part_no])
    v.update(part_no=part_no, site_id=site_id,
             is_shortage=v["local_stock"] <= 0 or v["local_stock"] < v["safety_stock"],
             data_status=MOCK, source="ERP(MOCK)", timestamp="2026-11-27T18:00:00+08:00")
    return v


TECHNICIANS = [
    {"id": "T-001", "name": "张师傅", "skills": ["高压电工持证", "变频器维修"], "load": 2, "site": "East_China", "exp": 8},
    {"id": "T-002", "name": "李工", "skills": ["低压电工", "PLC维修"], "load": 1, "site": "East_China", "exp": 5},
    {"id": "T-003", "name": "王工", "skills": ["高压电工持证", "伺服维修"], "load": 4, "site": "South_China", "exp": 6},
]


def eam_candidates(required_skill: str, site_id: str) -> list[dict]:
    """Mock EAM 技师查询：先资质硬过滤，再加权评分 S/E/W/L。"""
    out = []
    for t in TECHNICIANS:
        if t["site"] != site_id or required_skill not in t["skills"]:
            continue
        S, E = 1.0, min(1.0, t["exp"] / 10)
        W = 1.0 - min(1.0, t["load"] / 5)
        L = 1.0
        out.append({**t, "score": round(0.4 * S + 0.25 * E + 0.2 * W + 0.15 * L, 3),
                    "data_status": MOCK})
    return sorted(out, key=lambda x: -x["score"])
