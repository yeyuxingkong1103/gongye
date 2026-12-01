"""工单04 任务4：多端应用功能覆盖校验。

职责：静态校验多端 HTML 原型是否覆盖工单04任务4的全部 14 项要求，
      并核验三端截图是否生成；输出功能覆盖矩阵与结论。
说明：原型为本地可交互 HTML（非真实商店上线包），结果标注本地交付。
"""
import json
from pathlib import Path
from typing import Dict, List

from wo4_config import Wo4Config


class TerminalVerifier:
    """多端应用验收器：功能点逐项映射 + 截图存在性核验。"""

    FEATURES = [
        ("PC端完整诊断与工单管理", ["PC端", "诊断结果", "工单状态追踪"]),
        ("PAD端车间检修适配", ["PAD端", "botnav", "pad .side"]),
        ("手机端快速提报", ["手机端", "phone .grid", "快速故障提报"]),
        ("语音输入故障描述", ["语音输入", "voice()"]),
        ("拍照上传现场照片", ["拍照上传", "photo()"]),
        ("二维码/设备编号识别", ["二维码识别", "qr()"]),
        ("维修工单查看与状态追踪", ["timeline", "WO-20261127-001"]),
        ("备件查询", ["备件查询", "QF2-63A"]),
        ("维修步骤与安全警告", ["维修步骤", "LOTO", "禁止合闸"]),
        ("维修结果回填", ["维修结果回填", "feedback()"]),
        ("专家远程审核", ["专家远程审核", "approve()"]),
        ("设备/基地/人员权限隔离", ["角色", "role('专家')", "华东基地"]),
        ("弱网交互优化", ["弱网模式", "toggleNet()"]),
        ("离线缓存与数据恢复", ["离线缓存", "本地工单缓存"]),
    ]

    def __init__(self) -> None:
        """加载多端 HTML 文本。"""
        self.html = (Wo4Config.HTML / "wo4-multiterminal.html").read_text(
            encoding="utf-8")

    def verify(self) -> Dict:
        """逐项核验功能覆盖并统计通过率。"""
        checks: List[Dict] = []
        for name, keywords in self.FEATURES:
            hit = [k for k in keywords if k in self.html]
            checks.append({"feature": name, "pass": len(hit) == len(keywords),
                           "evidence": ",".join(hit)})
        shots = ["28-工单04-PC端诊断.png", "29-工单04-PAD端巡检.png",
                 "30-工单04-手机端提报.png"]
        shot_status = [{"file": s,
                        "exists": (Wo4Config.SHOTS / s).exists()} for s in shots]
        result = {"checks": checks,
                  "passed": sum(1 for c in checks if c["pass"]),
                  "total": len(checks),
                  "screenshots": shot_status,
                  "screenshot_count": sum(1 for s in shot_status if s["exists"]),
                  "delivery_note": "本地可交互 HTML 三端原型；真实应用商店上线需在客户环境打包",
                  "proxy": "LOCAL_INTERACTIVE_HTML_PROXY_FOR_PC_PAD_MOBILE_APPS"}
        Wo4Config.TERMINAL.write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        return result


if __name__ == "__main__":
    """脚本入口：执行多端功能校验。"""
    r = TerminalVerifier().verify()
    print("WO4-TASK4 TERMINAL", r["passed"], "/", r["total"],
          "screenshots:", r["screenshot_count"])
