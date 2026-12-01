"""服务配置：端口、账号、会话超时、点表路径与阈值口径。

所有配置集中在此处，客户端、仿真服务、探针与诊断服务共用，避免散落硬编码。
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List


# 代码根目录（研发/代码），用于定位点表与 Mock 数据文件
CODE_ROOT = Path(__file__).resolve().parent.parent
SCADA_DIR = Path(__file__).resolve().parent


class ScadaConfig:
    """Scada-LTS 连接与阈值配置。"""

    # 仿真服务监听地址：仅本机回环，避免暴露到内网
    HOST = "127.0.0.1"
    PORT = int(os.environ.get("SCADA_PORT", "18080"))
    BASE_URL = os.environ.get("SCADA_BASE_URL", f"http://127.0.0.1:{PORT}")

    # 契约固定凭证（Scada-LTS 演示环境默认 admin/admin）
    USERNAME = os.environ.get("SCADA_USER", "admin")
    PASSWORD = os.environ.get("SCADA_PASSWORD", "admin")

    # 请求超时：连接 2s / 读取 5s，避免诊断链路被单点拖死
    CONNECT_TIMEOUT = 2.0
    READ_TIMEOUT = 5.0
    TIMEOUT = (CONNECT_TIMEOUT, READ_TIMEOUT)

    # 服务端空闲会话 30 分钟过期，客户端提前至 25 分钟主动重登
    SESSION_IDLE_SECONDS = 30 * 60
    SESSION_REFRESH_SECONDS = 25 * 60

    # 点表路径与仪表盘刷新周期
    DATAPOINTS_PATH = SCADA_DIR / "datapoints.json"
    DASHBOARD_REFRESH_MS = 3000

    # 告警检索默认分页
    DEFAULT_ALARM_LIMIT = 20


class ErpConfig:
    """ERP 备件服务配置。"""

    HOST = "127.0.0.1"
    PORT = int(os.environ.get("ERP_PORT", "18081"))
    BASE_URL = os.environ.get("ERP_BASE_URL", f"http://127.0.0.1:{PORT}")
    SITE_ID = os.environ.get("ERP_SITE_ID", "East_China")
    TIMEOUT = (2.0, 5.0)
    STOCK_PATH = CODE_ROOT / "erp_eam_mock" / "erp_spare_stock.json"


class EamConfig:
    """EAM 工单服务配置。"""

    HOST = "127.0.0.1"
    PORT = int(os.environ.get("EAM_PORT", "18082"))
    BASE_URL = os.environ.get("EAM_BASE_URL", f"http://127.0.0.1:{PORT}")
    SITE_ID = os.environ.get("EAM_SITE_ID", "East_China")
    TIMEOUT = (2.0, 5.0)
    ROSTER_PATH = CODE_ROOT / "erp_eam_mock" / "technician_roster.json"
    # 置信度红线：低于该值强制转人工，不自动派工
    CONFIDENCE_THRESHOLD = 0.75


class Thresholds:
    """测点阈值缓存：进程内只解析一次点表 JSON，供诊断服务快速比对。"""

    _cache: Dict[str, Dict[str, Any]] = {}

    @classmethod
    def load(cls) -> Dict[str, Dict[str, Any]]:
        """读取点表并转为 {xid: 配置} 字典（带进程内缓存）。"""
        if cls._cache:
            return cls._cache
        raw = json.loads(ScadaConfig.DATAPOINTS_PATH.read_text(encoding="utf-8"))
        cls._cache = {item["xid"]: item for item in raw["datapoints"]}
        return cls._cache

    @classmethod
    def get(cls, xid: str) -> Dict[str, Any]:
        """按 xid 取单个测点阈值配置。"""
        return cls.load()[xid]

    @classmethod
    def core_xids(cls) -> List[str]:
        """取 8 个核心测点 xid（IA 代表三相电流组）。"""
        return [xid for xid, cfg in cls.load().items() if cfg.get("core")]

    @classmethod
    def all_xids(cls) -> List[str]:
        """取全部 xid（含 IB/IC 补充测点）。"""
        return list(cls.load().keys())


@dataclass
class DiagnosisWeights:
    """置信度加权系数：C = 0.45*检索 + 0.25*图谱 + 0.20*SCADA + 0.10*安全。"""

    retrieval: float = 0.45
    graph: float = 0.25
    scada: float = 0.20
    safety: float = 0.10
    threshold: float = EamConfig.CONFIDENCE_THRESHOLD

    def score(self, s_retrieval: float, m_graph: float, v_scada: float, k_safety: float) -> float:
        """按 PRD 公式计算置信度，保留 4 位小数便于审计复算。"""
        total = (
            self.retrieval * s_retrieval
            + self.graph * m_graph
            + self.scada * v_scada
            + self.safety * k_safety
        )
        return round(total, 4)
