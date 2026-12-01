"""
工业黑话与短代码归一化。

现场维修人员常说“跳红灯04”“憋死”“带闸”“摇绝缘”，与知识库的标准术语不一致，
会显著拉低向量召回。本模块在检索前把口语映射为标准术语，并识别工业短代码，
使“报04”“缺相”“KM1 不吸”等表达都能命中正确的故障案例。
"""
import re
from dataclasses import dataclass, field
from typing import Dict, List, Tuple


# 现场说法 -> 标准术语（依据 data/kb/工业短代码与现场黑话对照表.md）
SLANG: Dict[str, str] = {
    "跳红灯04": "ERR04 加速运行过电流",
    "红灯04": "ERR04 加速运行过电流",
    "报04": "ERR04 加速运行过电流",
    "报02": "ERR02 变频器输出缺相",
    "缺相": "ERR02 输出缺相 电机嗡嗡响",
    "飞车": "伺服系统失控超速",
    "掉站": "总线从站丢失 通讯中断",
    "掉线": "通讯中断 网络掉线",
    "憋死": "机械堵转 卡阻",
    "卡死": "机械堵转 卡阻",
    "打火": "触点起弧 冒火花",
    "冒火花": "触点起弧 冒火花",
    "摇绝缘": "测量绝缘电阻 兆欧表",
    "摇表": "兆欧表 测量绝缘电阻",
    "盘车": "手动盘车 检查卡阻",
    "带闸": "抱闸未完全打开",
    "热继": "热继电器 过载保护",
    "空开": "小型断路器",
    "母排": "母线排",
    "母联": "母联开关",
    "强送": "未查明故障盲目试送电",
    "两票": "检修作业票 停送电操作票",
    "地脚": "地脚螺栓 振动",
    "齿箱": "减速齿轮箱",
    "光幕": "安全光幕",
    "接近开关": "电感式接近传感器",
    "丢脉冲": "编码器信号丢失",
    "老线": "S7-300 早期产线",
    "二次回路": "控制与保护回路",
    "变频器烫": "变频器过温 IGBT 散热",
    "柜子很烫": "控制柜过温 散热不良",
}

# 短代码别名 -> 标准代码（可由知识图谱动态补充）
CODE_ALIASES: Dict[str, str] = {
    "04": "ERR04", "err04": "ERR04", "报04": "ERR04", "红灯04": "ERR04",
    "02": "ERR02", "err02": "ERR02", "报02": "ERR02",
    "07": "ERR07", "err07": "ERR07", "09": "ERR09", "err09": "ERR09",
    "14": "ERR14", "err14": "ERR14",
    "km1": "KM1", "qf2": "QF2",
    "f0001": "F0001", "f0003": "F0003", "f0004": "F0004",
    "e-ol": "E-OL", "e-brg": "E-BRG",
}

CODE_PATTERN = re.compile(r"(ERR\d{2}|F\d{4}|E-[A-Z]{2,3}|KM\d|QF\d)", re.I)


@dataclass
class NormalizedQuery:
    """归一化结果：保留原文，供审计与评测对比。"""
    raw: str
    normalized: str
    hits: List[Tuple[str, str]] = field(default_factory=list)
    codes: List[str] = field(default_factory=list)


class SlangNormalizer:
    """黑话归一化器：register_from_graph 可把图谱里的 aliases 一并纳入。"""

    def __init__(self) -> None:
        self.slang = dict(SLANG)
        self.aliases = dict(CODE_ALIASES)

    def register_from_graph(self, graph: Dict) -> None:
        """把知识图谱 fault_codes.aliases 注册为短代码别名。"""
        for code, info in (graph.get("fault_codes") or {}).items():
            self.aliases[code.lower()] = code
            for alias in info.get("aliases", []):
                self.aliases[str(alias).lower()] = code

    def normalize(self, text: str) -> NormalizedQuery:
        """执行黑话替换与短代码识别。"""
        normalized = text
        hits: List[Tuple[str, str]] = []
        for slang, standard in sorted(self.slang.items(), key=lambda x: -len(x[0])):
            if slang in normalized and standard not in normalized:
                normalized = normalized.replace(slang, f"{slang}（{standard}）")
                hits.append((slang, standard))
        codes = self.extract_codes(text)
        if codes:
            normalized = normalized + " 相关故障码：" + "、".join(codes)
        return NormalizedQuery(raw=text, normalized=normalized, hits=hits, codes=codes)

    def extract_codes(self, text: str) -> List[str]:
        """识别短代码：优先正则，再匹配“报04”等中文别名。"""
        found = []
        for token in CODE_PATTERN.findall(text.upper()):
            code = self.aliases.get(token.lower(), token.upper())
            if code not in found:
                found.append(code)
        lowered = text.lower()
        for alias, code in self.aliases.items():
            if alias and alias in lowered and code not in found:
                # 纯数字别名要求带“报/码/错”等前缀，避免年份、数量误命中
                if alias.isdigit() and not re.search(rf"[报码错]\s*{alias}\b", lowered):
                    continue
                found.append(code)
        return found

    def expand_terms(self, text: str) -> str:
        """把原文与标准术语拼接，作为检索查询扩展（仅 optimized 档启用）。"""
        normalized = self.normalize(text)
        extras = [std for _, std in normalized.hits]
        extras.extend(normalized.codes)
        return normalized.normalized + (" " + " ".join(extras) if extras else "")
