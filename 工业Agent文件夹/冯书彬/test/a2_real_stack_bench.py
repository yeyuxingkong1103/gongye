"""工单04 任务1（A2）：真实推理栈重测。

职责：对真实 OpenAI 兼容端点（vLLM / Ollama）发流式请求，实测首 Token 时延、
      解码速度与显存峰值；用与工单04 完全相同的 5 条 prompt / 12 输出 token /
      9 个关键串做保真核验；并与既有代理基线逐项对照。
诚实声明：本脚本只记录实测值。端点不通或请求失败时字段置 null 并记错误原文，
          绝不填充估算值、绝不用代理睡眠时间冒充 GPU 时延。
用法：
    python test/a2_real_stack_bench.py --base-url http://127.0.0.1:11434/v1 \
        --model qwen2.5:3b --engine ollama --repeats 3
"""
import json
import statistics
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Dict, List, Optional

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "coding"))
from wo4_config import Wo4Config  # noqa: E402


class GpuSampler:
    """后台线程周期采样 nvidia-smi 显存，返回单次请求期间的峰值。"""

    def __init__(self, interval_s: float = 0.15) -> None:
        """记录采样间隔；interval_s 越小越贴近峰值，但开销更高。"""
        self.interval_s = interval_s
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.samples: List[int] = []

    @staticmethod
    def _read_used_mib() -> Optional[int]:
        """读取当前显存占用（MiB）；nvidia-smi 不可用时返回 None。"""
        try:
            out = subprocess.run(
                ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=5, check=True)
            return int(out.stdout.strip().splitlines()[0].strip())
        except Exception:
            return None

    def _loop(self) -> None:
        """采样循环：直到 stop() 被调用。"""
        while not self._stop.is_set():
            v = self._read_used_mib()
            if v is not None:
                self.samples.append(v)
            time.sleep(self.interval_s)

    def start(self) -> None:
        """启动采样线程。"""
        self.samples = []
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def stop(self) -> Dict:
        """停止采样并返回峰值/基线样本，供对照组减基线使用。"""
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)
        if not self.samples:
            return {"peak_used_mib": None, "baseline_used_mib": None, "samples": 0}
        return {"peak_used_mib": max(self.samples),
                "baseline_used_mib": min(self.samples),
                "samples": len(self.samples)}


class StreamClient:
    """OpenAI 兼容流式客户端：以 SSE 分块计算 TTFT 与解码速度。"""

    def __init__(self, base_url: str, model: str, api_key: str = "",
                 timeout_s: int = 300) -> None:
        """base_url 需含 /v1；api_key 留空时按本地部署惯例用占位符。"""
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key or "EMPTY"
        self.timeout_s = timeout_s

    def list_models(self) -> Dict:
        """探测 /v1/models，确认端点真实在线并返回模型清单。"""
        req = urllib.request.Request(self.base_url + "/models",
                                     headers={"Authorization": "Bearer " + self.api_key})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                body = json.loads(r.read().decode("utf-8"))
            return {"ok": True, "http": r.status,
                    "models": [m.get("id") for m in body.get("data", [])]}
        except urllib.error.HTTPError as e:
            return {"ok": False, "http": e.code,
                    "error": e.read().decode("utf-8", "ignore")[:300]}
        except Exception as e:  # 网络/协议异常如实返回
            return {"ok": False, "http": None, "error": repr(e)[:300]}

    def complete_stream(self, prompt: str, max_tokens: int) -> Dict:
        """发一条流式请求，返回 TTFT/总耗时/输出 token 数/文本与错误原文。"""
        payload = {"model": self.model,
                   "messages": [{"role": "user", "content": prompt}],
                   "max_tokens": max_tokens, "temperature": 0, "stream": True,
                   "stream_options": {"include_usage": True}}
        req = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Authorization": "Bearer " + self.api_key,
                     "Content-Type": "application/json"})
        t0 = time.perf_counter()
        ttft_ms = None
        chunks = 0
        text_parts: List[str] = []
        usage_tokens = None
        finish_reason = None
        try:
            with urllib.request.urlopen(req, timeout=self.timeout_s) as r:
                for raw in r:
                    line = raw.decode("utf-8", "ignore").strip()
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data in ("", "[DONE]"):
                        continue
                    try:
                        obj = json.loads(data)
                    except json.JSONDecodeError:
                        continue
                    usage = obj.get("usage") or {}
                    if usage.get("completion_tokens"):
                        usage_tokens = int(usage["completion_tokens"])
                    for ch in obj.get("choices", []):
                        if ch.get("finish_reason"):
                            finish_reason = ch["finish_reason"]
                        piece = (ch.get("delta") or {}).get("content") or ""
                        if piece:
                            if ttft_ms is None:
                                ttft_ms = round((time.perf_counter() - t0) * 1000, 1)
                            chunks += 1
                            text_parts.append(piece)
            total_ms = round((time.perf_counter() - t0) * 1000, 1)
        except urllib.error.HTTPError as e:
            return {"ok": False, "http": e.code,
                    "error": e.read().decode("utf-8", "ignore")[:400]}
        except Exception as e:
            return {"ok": False, "http": None, "error": repr(e)[:400]}
        out_tokens = usage_tokens or chunks
        decode_ms = (total_ms - ttft_ms) if ttft_ms is not None else None
        tps = round((out_tokens - 1) / (decode_ms / 1000), 2) if decode_ms and decode_ms > 0 \
            and out_tokens > 1 else None
        return {"ok": True, "ttft_ms": ttft_ms, "total_ms": total_ms,
                "out_tokens": out_tokens, "tokens_per_s": tps,
                "finish_reason": finish_reason,
                "text": "".join(text_parts)}


class RealStackBench:
    """真实栈基准：同一测试集多次测量取中位数，并与代理基线对照。"""

    def __init__(self, base_url: str, model: str, engine: str,
                 repeats: int = 3, out_tokens: int = 12) -> None:
        """engine 为引擎标签（vllm / ollama），仅用于结果标注，不影响测量。"""
        self.client = StreamClient(base_url, model)
        self.gpu = GpuSampler()
        self.base_url = base_url
        self.model = model
        self.engine = engine
        self.repeats = repeats
        self.out_tokens = out_tokens

    @staticmethod
    def proxy_baseline() -> Dict:
        """读取工单04 既有代理基线（不做任何改写），供对照。"""
        path = Wo4Config.MODEL_BENCH
        if not path.exists():
            return {}
        data = json.loads(path.read_text(encoding="utf-8"))
        base = {}
        for key in ("quant_center", "quant_edge14", "quant_edge7"):
            rows = data.get(key, {}).get("rows", [])
            fp16 = next((r for r in rows if r.get("quantization") == "FP16"), None)
            if fp16:
                base[key] = {"proxy_tokens_per_s": fp16.get("tokens_per_s"),
                             "proxy_first_token_ms": fp16.get("first_token_ms"),
                             "proxy_wall_clock_ms": fp16.get("wall_clock_ms_measured"),
                             "proxy": data.get(key, {}).get("proxy")}
        return base

    def _one(self, prompt: str) -> Dict:
        """单次测量：请求期间同步采样显存，结束后汇总。"""
        self.gpu.start()
        res = self.client.complete_stream(prompt, self.out_tokens)
        vram = self.gpu.stop()
        res.update(vram)
        res["prompt"] = prompt
        expected = [t for t in Wo4Config.CRITICAL_TOKENS if t in prompt]
        res["critical_expected"] = expected
        res["critical_kept"] = [t for t in expected if t in res.get("text", "")]
        return res

    def run(self) -> Dict:
        """执行全部 prompt × repeats，输出逐条与汇总结果。"""
        probe = self.client.list_models()
        rows: List[Dict] = []
        if probe.get("ok"):
            for prompt in Wo4Config.BENCH_PROMPTS:
                for _ in range(self.repeats):
                    rows.append(self._one(prompt))
        ok_rows = [r for r in rows if r.get("ok")]
        ttfts = [r["ttft_ms"] for r in ok_rows if r.get("ttft_ms") is not None]
        tpss = [r["tokens_per_s"] for r in ok_rows if r.get("tokens_per_s")]
        peaks = [r["peak_used_mib"] for r in ok_rows if r.get("peak_used_mib")]
        kept = sum(len(r["critical_kept"]) for r in ok_rows)
        expect = sum(len(r["critical_expected"]) for r in ok_rows)
        summary = {
            "engine": self.engine, "base_url": self.base_url, "model": self.model,
            "repeats": self.repeats, "out_tokens": self.out_tokens,
            "endpoint_ok": probe.get("ok", False),
            "endpoint_models": probe.get("models", []),
            "endpoint_error": probe.get("error"),
            "requests_ok": len(ok_rows), "requests_total": len(rows),
            "ttft_ms_p50": round(statistics.median(ttfts), 1) if ttfts else None,
            "ttft_ms_min": min(ttfts) if ttfts else None,
            "tokens_per_s_p50": round(statistics.median(tpss), 2) if tpss else None,
            "vram_peak_mib": max(peaks) if peaks else None,
            "vram_baseline_mib": min((r.get("baseline_used_mib") or 0) for r in ok_rows) or None,
            "critical_tokens_kept": f"{kept}/{expect}" if expect else None,
            "truncated_requests": sum(1 for r in ok_rows
                                      if r.get("finish_reason") == "length"),
        }
        return {"summary": summary, "rows": rows,
                "proxy_baseline": self.proxy_baseline(),
                "honesty": {
                    "measured": "TTFT / tokens_per_s / VRAM 均为真实端点实测",
                    "not_measured": "并发吞吐、72B/14B 大模型性能未覆盖（本机 8GB 显存）",
                    "proxy_baseline": "来自 test/data/wo4_model_bench.json，原样引用未改写",
                }}


class Cli:
    """命令行入口：解析参数、执行、落盘 JSON。"""

    @staticmethod
    def main(argv: List[str]) -> int:
        """支持的参数见文件头用法；输出写入 test/data/a2_real_stack_<engine>.json。"""
        opts = {"--base-url": "http://127.0.0.1:11434/v1",
                "--model": "qwen2.5:3b", "--engine": "ollama", "--repeats": "3",
                "--max-tokens": "12"}
        i = 1
        while i < len(argv):
            if argv[i] in opts and i + 1 < len(argv):
                opts[argv[i]] = argv[i + 1]
                i += 2
            else:
                i += 1
        bench = RealStackBench(opts["--base-url"], opts["--model"],
                               opts["--engine"], int(opts["--repeats"]),
                               int(opts["--max-tokens"]))
        result = bench.run()
        out = Wo4Config.DATA / f"a2_real_stack_{opts['--engine']}.json"
        out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        s = result["summary"]
        print(f"ENGINE={s['engine']} MODEL={s['model']} OK={s['requests_ok']}/{s['requests_total']}")
        print(f"TTFT_P50={s['ttft_ms_p50']}ms TOKENS/S_P50={s['tokens_per_s_p50']}"
              f" VRAM_PEAK={s['vram_peak_mib']}MiB FIDELITY={s['critical_tokens_kept']}")
        print(f"OUT={out}")
        return 0 if s["requests_ok"] else 1


if __name__ == "__main__":
    sys.exit(Cli.main(sys.argv))
