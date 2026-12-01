# -*- coding: utf-8 -*-
"""电气图纸多模态识别：从矢量 PDF 中提取元器件、位置与连接关系。

为什么用“矢量 PDF”而不是纯图片：
1. 图纸通常由 CAD 导出为矢量 PDF，文字是可提取的，坐标是真实的；
2. 先由 `page.get_text("words")` 拿到带坐标的文字，再用 `get_drawings()` 拿到导线线段；
3. 用“线段端点落在哪个元件框内”判断连接关系，输出可回溯到原图坐标的 JSON。
纯扫描件场景可替换为 PaddleOCR/Qwen-VL，接口保持一致。
"""
import re
from pathlib import Path
from typing import Dict, List, Tuple

import pymupdf

# 元器件编号前缀 → 中文名称（工业电气通用符号）
PREFIX_NAME = {
    "QF": "断路器", "QS": "隔离开关", "KM": "交流接触器", "FR": "热继电器",
    "KA": "中间继电器", "FU": "熔断器", "SB": "按钮", "HL": "指示灯",
    "T": "变压器", "U": "变频器/驱动器", "M": "电动机", "PLC": "可编程控制器",
}
CODE_RE = re.compile(r"^(QF|QS|KM|FR|KA|FU|SB|HL|T|U|M|PLC)\d+$", re.IGNORECASE)


class DrawingParser:
    """单页电气图纸解析器。"""

    def recognize(self, path: Path) -> Dict:
        """解析一张图纸，返回元件、连接、摘要与置信度。"""
        doc = pymupdf.open(str(path))
        page = doc[0]
        words = page.get_text("words")
        rects = self._extract_rects(page)
        components = self._extract_components(words, rects)
        segments = self._extract_segments(page)
        connections = self._build_connections(components, segments)
        title = page.get_text("text").splitlines()[0] if page.get_text("text") else path.stem
        summary = self._make_summary(title, components, connections)
        labeled = sum(1 for c in components if c["name"])
        confidence = round(min(0.98, 0.55 + 0.4 * (labeled / max(len(components), 1))), 3)
        result = {
            "drawing_id": f"DRW-{path.stem}",
            "title": title.strip(),
            "source_file": path.name,
            "page_size": [round(page.rect.width, 1), round(page.rect.height, 1)],
            "components": components,
            "connections": connections,
            "component_count": len(components),
            "connection_count": len(connections),
            "summary": summary,
            "confidence": confidence,
            "needs_review": confidence < 0.8 or len(connections) == 0,
        }
        doc.close()
        return result

    def _extract_components(self, words: List[Tuple], rects: List[List[float]]) -> List[Dict]:
        """识别元件编号，并把符号框内的中文名称合并进来。

        文字坐标只是标签位置，真正用于连线判定的是“包含该标签的最小矩形框”，
        这样线段端点落在符号框边缘时才能正确归属。
        """
        comps = []
        for x0, y0, x1, y1, text, *_ in words:
            token = text.strip()
            if not CODE_RE.match(token):
                continue
            prefix = re.match(r"[A-Za-z]+", token).group(0).upper()
            cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
            box = self._smallest_box(rects, cx, cy) or [x0, y0, x1, y1]
            comps.append({
                "code": token.upper(),
                "type": PREFIX_NAME.get(prefix, "电气元件"),
                "name": "",
                "bbox": [round(v, 1) for v in box],
                "label_bbox": [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)],
                "function": "",
            })
        # 名称与功能：取符号框内除编号外的前两个中文词
        for comp in comps:
            bx0, by0, bx1, by1 = comp["bbox"]
            nearby = []
            for x0, y0, x1, y1, text, *_ in words:
                if text.strip() == comp["code"]:
                    continue
                if bx0 - 4 <= x0 <= bx1 + 4 and by0 - 4 <= y0 <= by1 + 4 and re.search(r"[\u4e00-\u9fa5]", text):
                    nearby.append((y0, text.strip()))
            nearby.sort()
            labels = [t for _, t in nearby[:2]]
            comp["name"] = labels[0] if labels else ""
            comp["function"] = labels[1] if len(labels) > 1 else comp["type"]
        return comps

    @staticmethod
    def _extract_rects(page) -> List[List[float]]:
        """提取图纸中的符号/元件矩形框（过滤掉页边框与装饰线）。"""
        rects = []
        for path in page.get_drawings():
            r = path.get("rect")
            if r is None:
                continue
            if 24 <= r.width <= 220 and 16 <= r.height <= 120:
                rects.append([r.x0, r.y0, r.x1, r.y1])
        return rects

    @staticmethod
    def _smallest_box(rects: List[List[float]], x: float, y: float):
        """返回包含指定点的最小矩形框。"""
        hits = [r for r in rects if r[0] <= x <= r[2] and r[1] <= y <= r[3]]
        if not hits:
            return None
        return min(hits, key=lambda r: (r[2] - r[0]) * (r[3] - r[1]))

    @staticmethod
    def _extract_segments(page) -> List[List[float]]:
        """提取所有直线段（导线），忽略填充框。"""
        segs = []
        for path in page.get_drawings():
            for item in path.get("items", []):
                if item[0] == "l":
                    p1, p2 = item[1], item[2]
                    segs.append([round(p1.x, 1), round(p1.y, 1), round(p2.x, 1), round(p2.y, 1)])
        return segs

    @staticmethod
    def _hit(comp: Dict, point: Tuple[float, float], pad: float = 7.0) -> bool:
        """判断点是否落在元件框（含容差）边缘。"""
        x0, y0, x1, y1 = comp["bbox"]
        return x0 - pad <= point[0] <= x1 + pad and y0 - pad <= point[1] <= y1 + pad

    def _build_connections(self, comps: List[Dict], segs: List[List[float]]) -> List[Dict]:
        """按“线段两端所属元件”生成连接关系，方向按端点先后判定。"""
        edges = {}
        for x0, y0, x1, y1 in segs:
            p1, p2 = (x0, y0), (x1, y1)
            c1 = next((c for c in comps if self._hit(c, p1)), None)
            c2 = next((c for c in comps if self._hit(c, p2)), None)
            if not c1 or not c2 or c1["code"] == c2["code"]:
                continue
            direction = ("→" if abs(x1 - x0) >= abs(y1 - y0) else "↓")
            key = tuple(sorted([c1["code"], c2["code"]])) + (direction,)
            if key in edges:
                continue
            edges[key] = {
                "from": c1["code"], "to": c2["code"], "direction": direction,
                "wire": [round(x0, 1), round(y0, 1), round(x1, 1), round(y1, 1)],
                "relation": "控制/供电回路",
            }
        return list(edges.values())

    @staticmethod
    def _make_summary(title: str, comps: List[Dict], edges: List[Dict]) -> str:
        """生成可检索文字摘要，供向量库与图谱引用。"""
        comp_text = "、".join(f"{c['code']}{('（' + c['name'] + '）') if c['name'] else ''}" for c in comps)
        edge_text = "；".join(f"{e['from']}{e['direction']}{e['to']}" for e in edges[:12])
        return f"{title.strip()}。包含元器件：{comp_text}。连接关系：{edge_text}。"
