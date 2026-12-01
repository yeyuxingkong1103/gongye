"""P0 专项评测公共组件：JSON 读写、中文 bigram 相似度、指标聚合。

被 p0_slang_eval.py / p0_graph_query_eval.py 复用，避免重复代码、控制单文件行数。
口径：全部为确定性本地代理（*_PROXY），无真实 LLM / Neo4j / 向量库。
"""
from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "test" / "data"


class JsonIO:
    """JSON / JSONL 读写封装，统一 UTF-8 与缩进，保证结果可复核。"""

    @staticmethod
    def load(path: Path):
        """读取 JSON 文件，返回 Python 对象；文件不存在时抛出异常。"""
        return json.loads(path.read_text(encoding="utf-8"))

    @staticmethod
    def load_jsonl(path: Path) -> list:
        """逐行读取 JSONL，跳过空行，返回字典列表。"""
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()
                if line.strip()]

    @staticmethod
    def dump(path: Path, obj) -> Path:
        """把对象写入 JSON（缩进 2、不转义中文），返回输出路径。"""
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
        return path


class TextSimilarity:
    """中文字符 bigram Jaccard 相似度；确定性、零依赖，用于黑话模糊匹配。"""

    @staticmethod
    def bigrams(text: str) -> set:
        """把文本切成相邻二字集合；单字文本返回 {该字}。"""
        s = text.strip()
        return {s[i:i + 2] for i in range(len(s) - 1)} if len(s) > 1 else ({s} if s else set())

    @classmethod
    def jaccard(cls, a: str, b: str) -> float:
        """计算两段文本的 bigram Jaccard 相似度，范围 [0,1]。"""
        x, y = cls.bigrams(a), cls.bigrams(b)
        return len(x & y) / len(x | y) if x | y else 0.0

    @classmethod
    def best_match(cls, query: str, candidates: list) -> tuple:
        """在候选文本列表中找最相似者。

        参数 query: 待匹配文本；candidates: 候选字符串列表。
        返回: (最佳下标, 最高分)；候选为空时返回 (-1, 0.0)。
        """
        best_i, best_s = -1, 0.0
        for i, c in enumerate(candidates):
            s = cls.jaccard(query, c)
            if s > best_s:
                best_i, best_s = i, s
        return best_i, best_s


class Metrics:
    """准确率聚合：总体 + 按指定字段分组，输出可复核的计数与比例。"""

    @staticmethod
    def summarize(records: list, group_key: str = "group") -> dict:
        """统计逐条记录的正确率，并按 group_key 分组。

        参数 records: 含 correct(bool) 字段的字典列表；group_key: 分组字段名。
        返回: 含 overall / total / correct / accuracy / by_group 的字典。
        """
        total = len(records)
        correct = sum(1 for r in records if r["correct"])
        groups = defaultdict(lambda: [0, 0])
        for r in records:
            g = r.get(group_key, "ALL")
            groups[g][0] += 1
            groups[g][1] += 1 if r["correct"] else 0
        by_group = {g: {"total": v[0], "correct": v[1],
                        "accuracy": round(v[1] / v[0], 4) if v[0] else 0.0}
                    for g, v in sorted(groups.items())}
        return {"total": total, "correct": correct,
                "accuracy": round(correct / total, 4) if total else 0.0,
                "by_group": by_group}
