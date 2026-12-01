"""A1（T07）真实网关能力探测：models / chat / embeddings 三项最小验证。

职责：
    在不打印密钥的前提下，真实调用 DashScope 的 OpenAI 兼容端点，判定
    「列模型 / 最小对话 / 最小嵌入」三项能力是否真实可用，并把结果落盘。
    探测遵循最小消耗原则：chat 仅 max_tokens=1、embedding 仅单条短文本。

用法: python a1_key_probe.py
环境: 需 DASHSCOPE_API_KEY（仅读取存在性，绝不写入结果文件）
"""
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

BASE = "https://dashscope.aliyuncs.com/compatible-mode/v1"
CHAT_MODEL = "qwen-flash-2025-07-28"
EMBED_FALLBACK = "text-embedding-v3"
OUT = Path(__file__).resolve().parent / "data" / "a1_key_probe.json"


class GatewayProbe:
    """对 OpenAI 兼容端点做三项最小真实探测，记录 HTTP 状态与结构化错误。"""

    def __init__(self, key: str = None, base: str = BASE) -> None:
        """参数: key: 密钥（默认读环境变量）；base: 兼容端点根地址。"""
        self.key = key if key is not None else (os.environ.get("DASHSCOPE_API_KEY") or "")
        self.base = base

    @property
    def key_present(self) -> bool:
        """密钥是否非空（只判断存在性，不返回内容）。"""
        return bool(self.key)

    def _call(self, path: str, payload: dict = None, timeout: int = 90) -> dict:
        """发送一次请求，返回 {http, body}；HTTP 错误也解析为结构化 body。"""
        data = json.dumps(payload).encode() if payload is not None else None
        headers = {"Authorization": "Bearer " + self.key,
                   "Content-Type": "application/json"}
        req = urllib.request.Request(self.base + path, data=data, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return {"http": resp.status, "body": json.loads(resp.read().decode("utf-8"))}
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", "ignore")
            try:
                body = json.loads(raw)
            except Exception:
                body = {"raw": raw[:400]}
            return {"http": exc.code, "body": body}
        except Exception as exc:
            return {"http": -1, "body": {"error": repr(exc)[:300]}}

    def models(self) -> dict:
        """探测 1：列出可用模型（零 token 消耗），提取嵌入类模型名。"""
        res = self._call("/models")
        body = res["body"] if isinstance(res["body"], dict) else {}
        ids = [m.get("id") for m in body.get("data", []) if isinstance(m, dict)]
        emb = [i for i in ids if i and "embedding" in i.lower()]
        return {"http": res["http"], "ok": res["http"] == 200,
                "model_count": len(ids), "embedding_models": emb,
                "sample_models": ids[:12]}

    def chat(self) -> dict:
        """探测 2：最小对话请求（max_tokens=1），确认计费/权限是否可用。"""
        res = self._call("/chat/completions", {
            "model": CHAT_MODEL,
            "messages": [{"role": "user", "content": "ping"}],
            "max_tokens": 1})
        body = res["body"] if isinstance(res["body"], dict) else {}
        err = body.get("error") or {}
        return {"http": res["http"], "ok": res["http"] == 200, "model": CHAT_MODEL,
                "error_code": err.get("code"), "error_type": err.get("type"),
                "error_message": str(err.get("message") or "")[:240]}

    def embedding(self, model: str = None) -> dict:
        """探测 3：单条短文本嵌入，返回维度与 token 用量。"""
        name = model or EMBED_FALLBACK
        res = self._call("/embeddings", {"model": name, "input": ["ping"]})
        body = res["body"] if isinstance(res["body"], dict) else {}
        rows = body.get("data") or []
        dim = len(rows[0].get("embedding", [])) if rows else 0
        err = body.get("error") or {}
        return {"http": res["http"], "ok": res["http"] == 200 and dim > 0,
                "model": name, "dim": dim, "usage": body.get("usage"),
                "error_code": err.get("code"),
                "error_message": str(err.get("message") or "")[:240]}

    def run(self) -> dict:
        """依次执行三项探测，返回可直接落盘的结构化结论。"""
        if not self.key_present:
            return {"key_present": False, "verdict": "NO_KEY"}
        models = self.models()
        emb_name = models["embedding_models"][0] if models["embedding_models"] else None
        result = {"key_present": True, "base": self.base,
                  "models": models, "chat": self.chat(),
                  "embedding": self.embedding(emb_name)}
        rag_ready = bool(result["chat"]["ok"] and result["embedding"]["ok"])
        result["verdict"] = "RAGAS_LLM_READY" if rag_ready else (
            "EMBEDDING_ONLY" if result["embedding"]["ok"] else "BLOCKED")
        result["note"] = ("verdict=RAGAS_LLM_READY 才可用 Ragas 生产口径；"
                          "EMBEDDING_ONLY 表示仅嵌入可用、LLM 评判器不可用")
        return result


class ProbeCli:
    """命令行入口：执行探测、落盘证据、打印结论摘要。"""

    @staticmethod
    def main() -> int:
        """返回 0 表示探测完成（无论能力是否齐备），1 表示无密钥。"""
        result = GatewayProbe().run()
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps(result, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        print(json.dumps({"evidence": str(OUT),
                          "verdict": result.get("verdict"),
                          "models_http": result.get("models", {}).get("http"),
                          "model_count": result.get("models", {}).get("model_count"),
                          "chat_http": result.get("chat", {}).get("http"),
                          "chat_error": result.get("chat", {}).get("error_code"),
                          "embed_http": result.get("embedding", {}).get("http"),
                          "embed_dim": result.get("embedding", {}).get("dim")},
                         ensure_ascii=False))
        return 0 if result.get("key_present") else 1


if __name__ == "__main__":
    sys.exit(ProbeCli.main())
