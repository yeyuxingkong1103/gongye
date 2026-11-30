#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
模块用途：工单01 真实运行截图渲染器（PIL）。
捕获 02_研发 模块的真实控制台输出、unittest 结果与 benchmark 测量数据，
渲染为深色终端风格 PNG 截图（≥5 张，教学验收证据）。

作者：工业设备故障智能诊断与工单管理Agent 项目组（教学演示）
日期：2026-11-27
"""
from __future__ import annotations

import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent.parent  # 项目根目录
HERE = Path(__file__).resolve().parent                # 03_测试
DEV = HERE.parent / "02_研发"                          # 02_研发


class ScreenshotRenderer:
    """终端风格截图渲染器。

    职责：真实运行指定脚本/测试 → 捕获输出 → PIL 渲染为 PNG。
    所有内容来自真实执行结果，不手工编造控制台文本。
    """

    def __init__(self, out_dir: Path) -> None:
        """初始化输出目录。

        Args:
            out_dir: 截图输出目录（03_测试/截图）。
        """
        self.out_dir = out_dir
        self.out_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _font(size: int) -> ImageFont.FreeTypeFont:
        """加载中文字体（微软雅黑 → 黑体 → 默认）。"""
        for path in ("C:/Windows/Fonts/msyh.ttc", "C:/Windows/Fonts/simhei.ttf"):
            if Path(path).exists():
                return ImageFont.truetype(path, size)
        return ImageFont.load_default()

    @staticmethod
    def _run(script: Path, args: list[str] | None = None, cwd: Path | None = None) -> str:
        """真实运行 Python 脚本并合并 stdout/stderr。

        Args:
            script: 脚本路径。
            args: 附加命令行参数。
            cwd: 工作目录。
        Returns:
            捕获到的完整输出文本。
        """
        cmd = [sys.executable, str(script)] + (args or [])
        proc = subprocess.run(cmd, cwd=str(cwd or script.parent), capture_output=True, text=True, encoding="utf-8", errors="replace")
        return (proc.stdout + proc.stderr).rstrip()

    def capture(self, title: str, text: str, filename: str, accent: tuple[int, int, int] = (46, 125, 235)) -> Path:
        """把文本渲染为终端风格 PNG。

        Args:
            title: 截图标题。
            text: 真实运行输出。
            filename: 输出文件名。
            accent: 标题栏强调色。
        Returns:
            生成的 PNG 路径。
        """
        font = self._font(17)
        probe = ImageDraw.Draw(Image.new("RGB", (10, 10)))
        width = 1240
        pad = 26
        line_h = 25
        lines: list[str] = []
        for raw in text.splitlines():
            cur = ""
            for ch in raw:
                if probe.textbbox((0, 0), cur + ch, font=font)[2] > width - 2 * pad:
                    lines.append(cur)
                    cur = ch
                else:
                    cur += ch
            lines.append(cur)
        height = 96 + len(lines) * line_h + 24
        img = Image.new("RGB", (width, height), (24, 30, 42))
        draw = ImageDraw.Draw(img)
        draw.rectangle((0, 0, width, 62), fill=(18, 24, 36))
        draw.rectangle((0, 0, 10, 62), fill=accent)
        draw.text((pad, 18), title, font=self._font(24), fill=(238, 244, 252))
        # 终端窗口三个圆点装饰
        for i, color in enumerate([(232, 92, 88), (235, 185, 70), (86, 190, 110)]):
            draw.ellipse((width - 76 + i * 22, 26, width - 64 + i * 22, 38), fill=color)
        y = 84
        for line in lines:
            draw.text((pad, y), line, font=font, fill=(200, 222, 246))
            y += line_h
        path = self.out_dir / filename
        img.save(path, optimize=True)
        return path

    def run_all(self) -> list[Path]:
        """生成 7 张真实截图并打印路径。"""
        outputs: list[Path] = []
        outputs.append(self.capture("01 · ROI 账表（真实运行输出）",
                                    self._run(DEV / "roi_calculator.py"), "01_roi_dashboard.png", (46, 175, 120)))
        outputs.append(self.capture("02 · 8 大目录 17 份资产盘点（真实运行输出）",
                                    self._run(DEV / "data_inventory.py"), "02_data_inventory.png", (0, 176, 180)))
        slang_out = self._run(DEV / "slang_dictionary.py")
        # 追加词典前 8 组（真实导出数据）
        sys.path.insert(0, str(DEV))
        from slang_dictionary import SlangDictionary  # 局部导入：确保上方已真实运行
        sample = "\n".join(f"{e.slang} → {e.standard} → {e.code} / {e.component}"
                           for e in SlangDictionary().entries[:8])
        outputs.append(self.capture("03 · 黑话映射词典 V1.0（真实运行输出）",
                                    slang_out + "\n\n--- 词典前 8 组 ---\n" + sample,
                                    "03_slang_dictionary.png", (155, 103, 230)))
        outputs.append(self.capture("04 · 接口契约清单（真实运行输出）",
                                    self._run(DEV / "contract_generator.py"), "04_interface_contracts.png", (46, 125, 235)))
        from contract_generator import ContractGenerator
        gen = ContractGenerator()
        redlines = "\n".join([
            "[ERP 缺件红线] " + str(gen.evaluate_erp_stock({"part_no": "SP-INV-FUSE-01", "local_stock": 0, "is_shortage": True})),
            "[EAM 无LOTO]   " + str(gen.validate_eam_payload({
                "fault_classification": {}, "confidence_score": 0.92, "evidence_sources": [],
                "required_spares": [], "estimated_hours_and_level": {},
                "repair_steps_with_safety": [{"is_safety_warning": False, "action": "直接带电检查"}]})),
            "[EAM 含LOTO]   " + str(gen.validate_eam_payload({
                "fault_classification": {}, "confidence_score": 0.92, "evidence_sources": [],
                "required_spares": [], "estimated_hours_and_level": {},
                "repair_steps_with_safety": [{"is_safety_warning": True, "action": "LOTO：断电挂牌验电放电接地"}]})),
            "[置信度路由]   0.62→" + gen.build_confidence_route(0.62) + " | 0.92→" + gen.build_confidence_route(0.92),
        ])
        outputs.append(self.capture("05 · 红线判定（真实运行结果）", redlines,
                                    "05_redline_checks.png", (214, 48, 49)))
        unit_out = self._run(HERE / "test_gongdan01.py", args=["-v"], cwd=ROOT)
        outputs.append(self.capture("06 · unittest 18 用例（真实运行结果）", unit_out,
                                    "06_unittest_results.png", (46, 175, 120)))
        bench_out = self._run(HERE / "benchmark.py")
        outputs.append(self.capture("07 · 性能基准实测数据（2000次迭代）", bench_out,
                                    "07_performance.png", (230, 130, 40)))
        for path in outputs:
            print("生成截图:", path)
        return outputs


if __name__ == "__main__":
    ScreenshotRenderer(HERE / "截图").run_all()
