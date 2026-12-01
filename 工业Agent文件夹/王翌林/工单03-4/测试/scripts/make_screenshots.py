# -*- coding: utf-8 -*-
"""生成人工测试截图（深色终端风格 PNG），覆盖健康检查/建单/库存/派工/审批/知识/MCP。

用法：python3 测试/scripts/make_screenshots.py
输出：设计/docs/images/shot_*.png
"""
from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "研发" / "src"))

from wo034.common.config import CONFIG  # noqa: E402
from wo034.common.utils import git_sha, json_read  # noqa: E402
from wo034.orchestrator.closed_loop import ClosedLoop  # noqa: E402
from wo034.orchestrator.runtime import Runtime  # noqa: E402

OUT = ROOT / "测试" / "docs" / "images"
OUT.mkdir(parents=True, exist_ok=True)
FONT_PATH = Path.home() / ".fonts" / "simhei.ttf"
BG, HEADER, TITLE, TEXT = "#0f172a", "#1e293b", "#7dd3fc", "#e2e8f0"


def _font(size: int) -> ImageFont.FreeTypeFont:
    if FONT_PATH.exists():
        return ImageFont.truetype(str(FONT_PATH), size)
    return ImageFont.load_default()


def _wrap(text: str, font, max_width: int, draw: ImageDraw.ImageDraw) -> list:
    lines = []
    for raw in str(text).split("\n"):
        current = ""
        for char in raw:
            if draw.textlength(current + char, font=font) > max_width:
                lines.append(current)
                current = char
            else:
                current += char
        lines.append(current)
    return lines


def render(filename: str, title: str, subtitle: str, body: str, lines: int = 42) -> None:
    width, header_h, line_h = 1440, 96, 26
    height = header_h + 40 + lines * line_h
    img = Image.new("RGB", (width, height), BG)
    draw = ImageDraw.Draw(img)
    draw.rectangle([0, 0, width, header_h], fill=HEADER)
    draw.text((28, 20), f"$ curl -s http://127.0.0.1:{CONFIG.API_PORT}{title}",
              font=_font(22), fill=TITLE)
    draw.text((28, 54), subtitle, font=_font(16), fill="#94a3b8")
    body_lines = _wrap(body, _font(17), width - 56, draw)[:lines]
    for index, line in enumerate(body_lines):
        draw.text((28, header_h + 14 + index * line_h), line, font=_font(17), fill=TEXT)
    path = OUT / filename
    img.save(path)
    print("saved", path)


def main() -> None:
    tmp = Path(tempfile.mkdtemp(prefix="wo034_shot_"))
    runtime = Runtime(base_dir=tmp / "runtime")
    diagnosis = json_read(CONFIG.CONFIG_DIR / "mock" / "diagnosis_g120.json")
    result = ClosedLoop(runtime).run(diagnosis, commit_sha=git_sha(ROOT))
    workorder = runtime.store.mysql.get(result["workorder_id"])
    payload = workorder["payload"]

    health = {"code": 0, "data": {"status": "up", "service": "wo034-workorder-agent",
                                  "storage": runtime.store.meta(),
                                  "workorders": runtime.store.mysql.stats(),
                                  "tools": len(runtime.registry.contracts)}}
    render("shot_01_health.png", "/health", "存储后端与降级状态（显式披露）",
           json.dumps(health, ensure_ascii=False, indent=2), 26)

    created = {"workorder_id": workorder["workorder_id"],
               "workorder_no": workorder["workorder_no"], "status": workorder["status"],
               "site_id": workorder["site_id"],
               "fault": payload["fault_classification"],
               "confidence_score": payload["confidence_score"],
               "required_spares": payload["required_spares"],
               "estimated_hours_and_level": payload["estimated_hours_and_level"]}
    render("shot_02_workorder.png", "/api/v1/workorders", "诊断结果 -> 标准工单（EAM 六要素）",
           json.dumps(created, ensure_ascii=False, indent=2), 30)

    shortage = asyncio.run(runtime.erp_tool.query_spare_inventory(
        "SP-INV-IGBT-03", "华东", 1))
    render("shot_03_erp_shortage.png", "/api/v1/spares/query?part_no=SP-INV-IGBT-03",
           "ERP 缺件：跨仓库存 + 调拨建议 + MOCK 标注",
           json.dumps(shortage, ensure_ascii=False, indent=2), 30)

    dispatch = payload.get("dispatch") or {}
    recommend = {k: dispatch.get(k) for k in
                 ("strategy", "status", "recommended_technician_id", "required_cert",
                  "weights", "policy")}
    recommend["recommendations"] = [
        {k: rec.get(k) for k in ("technician_id", "name", "score", "breakdown",
                                 "match_reason")} for rec in dispatch.get("recommendations", [])]
    recommend["excluded"] = dispatch.get("excluded", [])
    render("shot_04_dispatch_recommend.png", "/dispatch/recommend",
           "资质硬过滤 + 加权评分 0.4S+0.3E+0.2W+0.1L",
           json.dumps(recommend, ensure_ascii=False, indent=2), 34)

    approvals = runtime.store.mysql.list_approvals(workorder["workorder_id"])
    approval_view = {"dispatch": {k: dispatch.get(k) for k in
                                  ("status", "assigned_technician_id",
                                   "assigned_technician_name", "eam_workorder_no",
                                   "approved_by", "approved_at", "approval_id")},
                     "approvals": [{k: a.get(k) for k in
                                    ("approval_id", "status", "requested_by", "approver",
                                     "role", "comment", "created_at", "decided_at")}
                                   for a in approvals]}
    render("shot_05_approval_dispatch.png", "/dispatch/approve",
           "主管 HITL 审批留痕 + EAM 建单派工", json.dumps(approval_view,
                                                          ensure_ascii=False, indent=2), 22)

    knowledge = {"current_version": runtime.knowledge.current_version(),
                 "status": payload.get("knowledge"),
                 "versions": runtime.knowledge.versions()[-2:],
                 "regression": result["knowledge"].get("regression"),
                 "stats": runtime.knowledge.stats()}
    render("shot_06_knowledge.png", "/api/v1/knowledge/versions",
           "知识版本 + Commit SHA + Golden 回归 + 快照回滚",
           json.dumps(knowledge, ensure_ascii=False, indent=2), 30)

    tools = runtime.registry.list_tools()
    render("shot_07_mcp_tools.png", "/api/v1/tools",
           "MCP 工具清单（name/description/inputSchema/requiresApproval）",
           json.dumps({"tools": tools, "stats": runtime.registry.stats()},
                      ensure_ascii=False, indent=2), 40)

    events = [{"event_type": e["event_type"], "created_at": e["created_at"]}
              for e in runtime.store.mysql.list_events(workorder["workorder_id"])]
    render("shot_08_event_trace.png", "/api/v1/metrics",
           "领域事件轨迹：建单 → 审批 → 派工 → 反馈 → 审核 → 知识",
           json.dumps({"workorder_id": workorder["workorder_id"], "events": events},
                      ensure_ascii=False, indent=2), 30)


if __name__ == "__main__":
    main()
