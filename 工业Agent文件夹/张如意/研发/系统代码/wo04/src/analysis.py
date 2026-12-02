"""工单04 汇总：选型矩阵 / Docker / 网络 / 多端 / 压测 / CI-CD 六个端点的数据源。"""
from __future__ import annotations

import json
from pathlib import Path

from . import cicd, docker_config, loadtest, model_matrix, network

ROOT = Path(__file__).resolve().parents[1]
ARTIFACTS = ROOT / "data" / "artifacts"
WEB_FILE = ROOT / "web" / "index.html"

_CACHE: dict = {}


def multiterminal() -> dict:
    """多端前端交付说明；前端本体在 wo04/web/index.html（独立静态文件）。"""
    return {
        "file": str(WEB_FILE),
        "exists": WEB_FILE.exists(),
        "single_file": True,
        "responsive_breakpoints": [
            {"device": "PC", "min_width_px": 1024, "layout": "多列网格"},
            {"device": "PAD", "width_px": "768~1023", "layout": "双列网格"},
            {"device": "手机", "max_width_px": 767, "layout": "单列 + 底部导航"},
        ],
        "features": [
            "故障提报（语音/拍照按钮占位，二维码/设备编号输入）",
            "工单追踪（待派工/处理中/待审核/已完成）",
            "备件查询（库存/安全线/采购周期，标注 MOCK 数据）",
            "安全警告（LOTO 五步，维修步骤首步强制）",
            "专家审核入口（低置信度 <0.75 转人工）",
            "权限隔离提示（按 site_id/device_scope/角色）",
            "弱网离线缓存（localStorage：工单草稿、备件快照、提报队列）",
        ],
        "platform_refs": ["GET /api/health", "GET /api/meta"],
        "data_status": "功能为前端静态实现；语音/拍照为按钮占位，未接设备真实能力；本地无生产环境未实测",
        "measurement_status": "未实测（无生产环境与多端商店账号）",
    }


def build_all() -> dict:
    if _CACHE:
        return _CACHE
    payload = {
        "module": "wo04",
        "model_selection": model_matrix.build_all(),
        "docker": docker_config.build_all(),
        "network": network.build_all(),
        "multiterminal": multiterminal(),
        "loadtest": loadtest.build_all(),
        "cicd": cicd.build_all(),
        "red_lines": [
            "数据不出内网：生产数据/测点/知识库不得发往外部模型 API",
            "未经授权不得调用外部 API、不得派工、不得扣库存",
            "Docker daemon 未启动、72B/vLLM 无 GPU 条件、量化未实测，均须诚实标注",
            "性能数字来自本地实测模拟或明确标设计值/未实测",
        ],
    }
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    (ARTIFACTS / "wo04_analysis.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    _CACHE.update(payload)
    return payload
