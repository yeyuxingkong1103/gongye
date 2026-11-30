"""工单01 —— 车间工业黑话 → 规范术语映射。

把一线维修电工的口语（「汇川变频器跳红灯报04」「接触器打火吸不上」）
标准化为规范术语，同时保留原始故障代码/元器件编码不被改写。
"""

from __future__ import annotations

import re
from typing import Dict, List

CODE_PATTERN = re.compile(r"[A-Z]{2,}[-A-Z0-9]*\d*[A-Z0-9]*")

# 黑话 -> (规范术语, 关联代码/元器件)
JARGON_DICT: Dict[str, Dict[str, str]] = {
    "跳红灯报04": {"term": "变频器加速运行过电流故障", "code": "ERR04"},
    "报04": {"term": "变频器加速运行过电流故障", "code": "ERR04"},
    "报02": {"term": "变频器欠压故障", "code": "ERR02"},
    "报05": {"term": "变频器运行过电流故障", "code": "ERR05"},
    "接触器打火吸不上": {"term": "交流接触器主触头烧蚀/线圈欠压", "code": "KM1"},
    "电机哼哼不转": {"term": "三相异步电动机缺相运行", "code": "缺相断相"},
    "电机发烫": {"term": "电机过热/过载", "code": "热继电器"},
    "plc从站红灯闪烁掉线": {"term": "PROFINET现场总线通信中断", "code": "BF"},
    "bf红灯": {"term": "PROFINET总线故障", "code": "BF"},
    "打火": {"term": "触点烧蚀起弧", "code": "KM/断路器"},
    "嗡嗡响": {"term": "缺相或机械卡涩运行", "code": "缺相"},
}


class JargonMapper:
    """黑话识别与 Query 智能改写。"""

    def __init__(self, mapping: Dict[str, Dict[str, str]] | None = None) -> None:
        self.mapping = mapping or JARGON_DICT

    @staticmethod
    def extract_codes(query: str) -> List[str]:
        """抽取工业代码/元器件编号（去重保持首次出现顺序）。"""
        seen, codes = set(), []
        for code in CODE_PATTERN.findall(query):
            if code not in seen:
                seen.add(code)
                codes.append(code)
        return codes

    def normalize(self, query: str) -> dict:
        """改写查询：替换黑话为规范术语，保留原始代码。

        返回 {standardized, matched_jargon, codes}。
        """
        text = query
        matched = []
        lower = query.lower()
        for jargon, info in self.mapping.items():
            if jargon in lower:
                text = re.sub(re.escape(jargon), info["term"], text, flags=re.I)
                matched.append({"jargon": jargon, "term": info["term"], "code": info["code"]})
        codes = self.extract_codes(query)
        # 若命中的代码未在原文抽出（如"报04"），补上规范代码
        for m in matched:
            if m["code"] and m["code"] not in codes:
                codes.append(m["code"])
        # 关键：改写可能吞掉原文中的代码（如"BF红灯"被替换），此处补回，保证代码不丢失
        for code in self.extract_codes(query):
            if code not in text:
                text = f"{text} {code}"
        return {"standardized": text, "matched_jargon": matched, "codes": codes}

    def ensure_code_preserved(self, original: str, normalized: str) -> bool:
        """校验原始代码在改写后仍存在（词条双向校验）。"""
        return all(code in normalized for code in self.extract_codes(original))


if __name__ == "__main__":
    m = JargonMapper()
    q = "汇川变频器跳红灯报04，接触器打火吸不上怎么处理？"
    print(m.normalize(q))
    print("代码保留:", m.ensure_code_preserved(q, m.normalize(q)["standardized"]))
