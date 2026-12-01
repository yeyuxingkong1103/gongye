"""A1（T07）Ragas 生产口径评测器：真实调用，指标失败如实记 nan，绝不填默认值。

职责：
    1) 复用既有检索管线（RagEvaluator）生成真实的 retrieved_contexts 与模板回答；
    2) 用 Ragas AnswerRelevancy（ResponseRelevancy）计算真实生产口径分数；
    3) LLM / 嵌入全部经环境变量配置，账户恢复后可一键重跑，无需改代码。

用法:
    python a1_ragas_eval.py --limit 1     # 冒烟（本轮执行）
    python a1_ragas_eval.py               # 全量 100 条（需 LLM 真实可用）
环境变量:
    DASHSCOPE_API_KEY（必需）、A1_BASE_URL、A1_LLM_MODEL、A1_EMBED_MODEL
输出:
    test/data/a1_ragas_eval.json
"""
import argparse
import json
import os
import sys
import warnings
from pathlib import Path

warnings.filterwarnings("ignore")

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "coding"))

from ragas import EvaluationDataset, SingleTurnSample, evaluate  # noqa: E402
from ragas.embeddings import LangchainEmbeddingsWrapper  # noqa: E402
from ragas.llms import LangchainLLMWrapper  # noqa: E402
from ragas.metrics import ResponseRelevancy  # noqa: E402
from langchain_openai import ChatOpenAI, OpenAIEmbeddings  # noqa: E402

from wo5_config import Wo5Config  # noqa: E402
from wo5_eval_rag import RagEvaluator  # noqa: E402

OUT = HERE / "data" / "a1_ragas_eval.json"
PROXY_FILE = HERE / "data" / "wo5_rag_eval.json"


class RagasConfig:
    """评测配置：端点与模型名可被环境变量覆盖，便于切换到其他兼容服务。"""

    def __init__(self) -> None:
        """从环境变量读取配置（默认 DashScope 兼容端点）。"""
        self.base_url = os.environ.get(
            "A1_BASE_URL", "https://dashscope.aliyuncs.com/compatible-mode/v1")
        self.api_key = os.environ.get("DASHSCOPE_API_KEY", "")
        self.llm_model = os.environ.get("A1_LLM_MODEL", "qwen-flash-2025-07-28")
        self.embed_model = os.environ.get(
            "A1_EMBED_MODEL", "qwen3.7-text-embedding-flash")

    @property
    def key_present(self) -> bool:
        """密钥是否非空（不返回内容）。"""
        return bool(self.api_key)

    def summary(self) -> dict:
        """可安全落盘的配置摘要（不含密钥）。"""
        return {"base_url": self.base_url, "llm_model": self.llm_model,
                "embed_model": self.embed_model, "key_present": self.key_present}

    def wrappers(self):
        """构造 Ragas 需要的 LLM 与 embeddings 包装器。"""
        llm = LangchainLLMWrapper(ChatOpenAI(
            model=self.llm_model, base_url=self.base_url,
            api_key=self.api_key, max_tokens=256, timeout=120))
        emb = LangchainEmbeddingsWrapper(OpenAIEmbeddings(
            model=self.embed_model, base_url=self.base_url,
            api_key=self.api_key, check_embedding_ctx_length=False))
        return llm, emb


class SampleBuilder:
    """用既有检索管线构造 Ragas 样本：上下文与回答均为管线真实产物。"""

    def __init__(self) -> None:
        """加载 Golden Test Set v2 并初始化检索评测器。"""
        self.evaluator = RagEvaluator()
        rows = [json.loads(x) for x in
                Wo5Config.DATASET_V2.read_text(encoding="utf-8").splitlines()
                if x.strip()]
        self.rag_rows = [r for r in rows if r.get("source") == "WO2_BASELINE"]

    def build(self, limit: int = None) -> list:
        """按 limit 构造 SingleTurnSample 列表（None 表示全量）。"""
        rows = self.rag_rows[:limit] if limit else self.rag_rows
        samples = []
        for row in rows:
            rec = self.evaluator.eval_sample(row)
            contexts = [self.evaluator.chunk_by_id[cid]["text"]
                        for cid in rec["retrieved"]
                        if cid in self.evaluator.chunk_by_id]
            samples.append(SingleTurnSample(
                user_input=row["question"], response=rec["answer"],
                retrieved_contexts=contexts or [""]))
        return samples


class RagasRunner:
    """执行 Ragas 评测并给出可判断的 verdict，绝不伪造分数。"""

    @staticmethod
    def _classify(text: str) -> str:
        """把真实异常归因为可判断的 verdict。"""
        low = text.lower()
        if "arrearage" in low or "overdue-payment" in low or "400" in low:
            return "LLM_UNAVAILABLE"
        if "embedding" in low:
            return "EMBED_UNAVAILABLE"
        return "OTHER_ERROR"

    @staticmethod
    def _proxy_reference() -> float:
        """读取现有代理口径基线，作为对照（不作为达标依据）。"""
        try:
            data = json.loads(PROXY_FILE.read_text(encoding="utf-8"))
            return data["overall"]["answer_relevance"]
        except Exception:
            return None

    def run(self, limit: int = None) -> dict:
        """执行评测；任何失败路径都返回带 error 的结论，不写假分数。"""
        cfg = RagasConfig()
        result = {"schema": "a1.ragas_eval/v1", "config": cfg.summary(),
                  "limit": limit, "target": Wo5Config.RAG_TARGETS["answer_relevance"],
                  "proxy_reference": self._proxy_reference(),
                  "proxy_note": "proxy_reference 为确定性代理口径，仅作对照，非达标依据"}
        if not cfg.key_present:
            result["verdict"] = "NO_KEY"
            return result
        try:
            llm, emb = cfg.wrappers()
        except Exception as exc:
            result.update(verdict="WRAPPER_FAILED", error=repr(exc)[:400])
            return result
        try:
            samples = SampleBuilder().build(limit)
            result["samples"] = len(samples)
        except Exception as exc:
            result.update(verdict="SAMPLE_BUILD_FAILED", error=repr(exc)[:400])
            return result
        try:
            res = evaluate(EvaluationDataset(samples=samples),
                           metrics=[ResponseRelevancy()], llm=llm,
                           embeddings=emb, raise_exceptions=True)
            frame = res.to_pandas()
            values = [float(v) for v in frame["answer_relevancy"].tolist()]
            valid = [v for v in values if v == v]  # 过滤 nan
            result["scores"] = values
            result["answer_relevance"] = (round(sum(valid) / len(valid), 4)
                                          if valid else None)
            if result["answer_relevance"] is None:
                result["verdict"] = "ALL_NAN"
            else:
                ok = result["answer_relevance"] >= result["target"]
                result["verdict"] = "TARGET_MET" if ok else "BELOW_TARGET"
            result["gap"] = (round(result["target"] - result["answer_relevance"], 4)
                             if result["answer_relevance"] is not None else None)
        except Exception as exc:
            text = repr(exc)
            result.update(verdict=self._classify(text), error=text[:600])
        return result


class Cli:
    """命令行入口：解析参数、执行评测、落盘并打印摘要。"""

    @staticmethod
    def main(argv: list) -> int:
        """参数: argv: [脚本, --limit N?]。返回 0=已出数达标，2=未达标，3=未出数。"""
        parser = argparse.ArgumentParser()
        parser.add_argument("--limit", type=int, default=None)
        args = parser.parse_args(argv[1:])
        result = RagasRunner().run(args.limit)
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        print(json.dumps({"evidence": str(OUT), "verdict": result.get("verdict"),
                          "answer_relevance": result.get("answer_relevance"),
                          "target": result.get("target"),
                          "proxy_reference": result.get("proxy_reference"),
                          "error": (result.get("error") or "")[:160]},
                         ensure_ascii=False))
        return {"TARGET_MET": 0, "BELOW_TARGET": 2}.get(result.get("verdict"), 3)


if __name__ == "__main__":
    sys.exit(Cli.main(sys.argv))
