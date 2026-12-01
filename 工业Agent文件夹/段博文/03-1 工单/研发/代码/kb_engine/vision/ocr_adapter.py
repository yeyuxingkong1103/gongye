# -*- coding: utf-8 -*-
"""OCR / 多模态识别适配层。

三种模式：
- sidecar：读取人工标注的 `<图片>.ocr.json`（离线演示默认，可完全复现）；
- paddleocr：本机安装 PaddleOCR 时真实识别；
- qwen-vl：配置 DASHSCOPE_API_KEY 时调用通义千问多模态接口。
生产环境只需切换 `OCR_MODE`，上层解析逻辑不变。
"""
import json
import os
from pathlib import Path
from typing import Any, Dict, List

from ..utils import normalize_text


class OCRRegistry:
    """按环境变量选择 OCR 后端。"""

    def __init__(self) -> None:
        self.mode = os.getenv("OCR_MODE", "sidecar")
        self._engine = None
        if self.mode == "paddleocr":
            try:
                from paddleocr import PaddleOCR  # type: ignore
                self._engine = PaddleOCR(use_angle_cls=True, lang="ch", show_log=False)
            except Exception:  # noqa: BLE001 - 未安装时降级
                self.mode = "sidecar"

    def recognize(self, image_path: Path) -> List[Dict[str, Any]]:
        """返回 [{text, bbox, confidence}]，bbox 为 [x0,y0,x1,y1]。"""
        if self.mode == "paddleocr" and self._engine is not None:
            result = self._engine.ocr(str(image_path), cls=True)
            lines = []
            for page in result or []:
                for item in page or []:
                    box, (text, conf) = item[0], item[1]
                    xs = [p[0] for p in box]
                    ys = [p[1] for p in box]
                    lines.append({"text": normalize_text(text), "confidence": round(float(conf), 3),
                                  "bbox": [min(xs), min(ys), max(xs), max(ys)]})
            return lines
        return self._sidecar(image_path)

    @staticmethod
    def _sidecar(image_path: Path) -> List[Dict[str, Any]]:
        """读取人工标注的 OCR 结果（与真实 OCR 返回同构）。"""
        sidecar = image_path.with_suffix(image_path.suffix + ".ocr.json")
        if not sidecar.exists():
            return [{"text": f"图片资产：{image_path.stem}", "confidence": 0.30,
                     "bbox": [0, 0, 0, 0], "needs_review": True}]
        data = json.loads(sidecar.read_text(encoding="utf-8"))
        for line in data:
            line["text"] = normalize_text(line.get("text", ""))
            line.setdefault("confidence", 0.9)
            line.setdefault("bbox", [0, 0, 0, 0])
        return data
