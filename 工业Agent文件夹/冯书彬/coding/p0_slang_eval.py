"""P0 专项评测一：工业黑话 → 规范术语 / 故障码 / 案例号 映射准确率。

对应工单03-0 指标表「黑话映射 ≥95%」缺独立专项评测（核查报告 C5）。
口径：确定性 bigram-Jaccard 词法代理（BIGRAM_JACCARD_LEXICAL_PROXY_NO_LLM），
      无真实 LLM / 向量库；含 exact 原句与 variant 口语扰动两组，避免自证式满分。
"""
from __future__ import annotations

import sys

from p0_eval_common import DATA, ROOT, JsonIO, Metrics, TextSimilarity

DICT = ROOT / "design" / "工业黑话与规范术语映射词典.json"
OUT = DATA / "p0_slang_eval_result.json"


class SlangDataset:
    """评测集：词典 40 条原句 + 40 条确定性口语扰动变体，共 80 条。"""

    # 扰动用的口语填充词与近义替换表（固定、可复现，不随机）。
    FILLERS = ("的", "了", "这", "有点")
    REPLACE = {"报": "显示", "响": "叫", "跳": "断", "烫": "热", "糊": "焦",
               "抖": "晃", "老": "总", "不": "没", "吸": "合"}

    @classmethod
    def entries(cls) -> list:
        """读取术语词典 entries（40 组映射）。"""
        return JsonIO.load(DICT)["entries"]

    @classmethod
    def variant(cls, slang: str, i: int) -> str:
        """按序号生成一条确定性口语扰动：插入/删除/近义替换其一。

        参数 slang: 原黑话；i: 条目序号（决定扰动类型）。
        返回: 与原文不同的变体字符串。
        """
        mid = len(slang) // 2
        if i % 3 == 0:
            out = slang[:mid] + cls.FILLERS[i % len(cls.FILLERS)] + slang[mid:]
        elif i % 3 == 1:
            out = slang[:mid] + slang[mid + 1:]
        else:
            out = next((slang.replace(k, v, 1) for k, v in cls.REPLACE.items()
                        if k in slang), None) or (slang + "了")
        return out if out != slang else slang + "了"

    @classmethod
    def rows(cls) -> list:
        """构造全部样本；golden 为词典中的三个结构化字段。

        返回: 含 id/group/query/golden 的样本字典列表。
        """
        entries, rows = cls.entries(), []
        for i, e in enumerate(entries, 1):
            golden = {k: e[k] for k in ("standard_term", "fault_code", "case_id")}
            rows.append({"id": f"SL-E{i:03d}", "group": "exact",
                         "query": e["slang"], "golden": golden})
            rows.append({"id": f"SL-V{i:03d}", "group": "variant",
                         "query": cls.variant(e["slang"], i), "golden": golden})
        return rows


class SlangNormalizer:
    """黑话改写代理：用 bigram Jaccard 在词典 slang 中做模糊匹配。"""

    THRESHOLD = 0.30  # 预设固定阈值，非事后调参；低于此值判为 UNKNOWN 不强行映射

    def __init__(self, entries: list, similarity: TextSimilarity = None) -> None:
        """参数 entries: 词典条目；similarity: 可注入的相似度计算器。"""
        self.entries = entries
        self.slangs = [e["slang"] for e in entries]
        self.sim = similarity or TextSimilarity()

    def normalize(self, query: str) -> tuple:
        """把车间黑话映射为结构化诊断要素。

        参数 query: 用户原始表述。
        返回: (映射结果字典或 None, 最高相似度)；低于阈值返回 (None, score)。
        """
        idx, score = self.sim.best_match(query, self.slangs)
        if idx < 0 or score < self.THRESHOLD:
            return None, round(score, 4)
        e = self.entries[idx]
        return ({"standard_term": e["standard_term"], "fault_code": e["fault_code"],
                 "case_id": e["case_id"], "matched_slang": e["slang"]}, round(score, 4))


class SlangEvaluator:
    """执行 80 条评测，输出三字段联合准确率与仅术语准确率。"""

    KEYS = ("standard_term", "fault_code", "case_id")

    def __init__(self, dataset: SlangDataset = None, normalizer: SlangNormalizer = None,
                 metrics: Metrics = None) -> None:
        """依赖注入各组件，默认使用内置实现。"""
        self.dataset = dataset or SlangDataset()
        self.normalizer = normalizer or SlangNormalizer(self.dataset.entries())
        self.metrics = metrics or Metrics()

    def run(self) -> dict:
        """执行评测并落盘 JSON。

        返回: 含 schema/metrics/records/limitations 的汇总字典。
        """
        records = []
        for r in self.dataset.rows():
            pred, score = self.normalizer.normalize(r["query"])
            all_ok = pred is not None and all(pred[k] == r["golden"][k] for k in self.KEYS)
            term_ok = pred is not None and pred["standard_term"] == r["golden"]["standard_term"]
            records.append({"id": r["id"], "group": r["group"], "query": r["query"],
                            "golden": r["golden"], "predicted": pred, "score": score,
                            "correct": all_ok, "term_only_correct": term_ok})
        main = self.metrics.summarize(records)
        term = self.metrics.summarize([{**r, "correct": r["term_only_correct"]} for r in records])
        unknown = sum(1 for r in records if r["predicted"] is None)
        report = {
            "schema": "p0.slang_mapping_eval/v1",
            "engine": "BIGRAM_JACCARD_LEXICAL_PROXY_NO_LLM",
            "source": "design/工业黑话与规范术语映射词典.json（40 组）",
            "threshold": self.normalizer.THRESHOLD,
            "dataset": {"exact": 40, "variant": 40, "total": len(records)},
            "metrics": {"mapping_accuracy": main["accuracy"],
                        "term_only_accuracy": term["accuracy"],
                        "unknown_count": unknown,
                        "unknown_rate": round(unknown / len(records), 4),
                        "by_group": main["by_group"]},
            "records": records,
            "limitations": [
                "无真实 LLM / 向量库；匹配为字符 bigram 词法代理",
                "exact 组与词典同源，准确率主要反映链路连通性，不代表泛化能力",
                "variant 组为确定性规则扰动，用于检验口语差异下的鲁棒性",
                "工单03-0「诊断准确率≥90%」未由本评测覆盖（需真实 LLM 生成结论），列为 P1",
            ],
        }
        JsonIO.dump(OUT, report)
        return report


class SlangCli:
    """CLI 入口：执行评测并打印关键指标。"""

    @staticmethod
    def main() -> int:
        """运行黑话映射评测；成功返回 0。"""
        r = SlangEvaluator().run()
        m = r["metrics"]
        print(f"黑话映射评测 {r['dataset']['total']} 条 "
              f"(exact {r['dataset']['exact']} / variant {r['dataset']['variant']})")
        print(f"三字段联合准确率 = {m['mapping_accuracy']} | 仅术语 = {m['term_only_accuracy']} "
              f"| UNKNOWN = {m['unknown_count']}")
        for g, v in m["by_group"].items():
            print(f"  {g:8s} {v['correct']}/{v['total']} = {v['accuracy']}")
        print(f"-> {OUT}")
        return 0


if __name__ == "__main__":
    sys.exit(SlangCli.main())
