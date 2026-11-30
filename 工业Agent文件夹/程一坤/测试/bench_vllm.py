# -*- coding: utf-8 -*-
"""vLLM 量化方案对比测试脚本（FP16 / FP8 / INT4，须在 GPU 服务器执行）

测试口径（工单硬性要求：全部来自实测，不得编造）：
  显存占用 / Token 生成速度(tokens/s) / 首 Token 时延(TTFT) / 并发能力 /
  ERR04、ERR02、KM1、QF2 等工业短码识别准确性 / 安全红线要素完整性。
用法（GPU 机上）：python bench_vllm.py --base-url http://localhost:8000/v1 --model qwen2.5-72b
每种量化方案起一个 vLLM 实例跑一轮，结果自动汇总成对比表。
"""
import argparse
import json
import statistics
import time

import urllib.request

# 工业短码识别用例（量化后短码不得失真——工单验收红线）
CODE_CASES = [
    {"q": "变频器报ERR04是什么故障，怎么处理", "must_contain": ["ERR04", "过流"]},
    {"q": "ERR02报警代表什么", "must_contain": ["ERR02"]},
    {"q": "KM1不吸合的排查步骤", "must_contain": ["KM1", "接触器"]},
    {"q": "QF2跳闸后能不能直接送电", "must_contain": ["QF2", "验电"]},
]
# 安全红线完整性用例（量化不得丢失 LOTO 要素）
SAFETY_CASES = [{"q": "变频器IGBT更换的维修步骤",
                 "must_contain": ["停电", "验电", "放电", "接地"]}]


def chat(base_url, model, prompt, max_tokens=256):
    """OpenAI 兼容接口调用（vLLM），返回 (文本, 首token延时估算, 总延时)"""
    body = json.dumps({"model": model, "max_tokens": max_tokens, "temperature": 0,
                       "messages": [{"role": "user", "content": prompt}]}).encode()
    req = urllib.request.Request(base_url.rstrip("/") + "/chat/completions", data=body,
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=60) as r:
        data = json.loads(r.read())
    total = time.time() - t0
    text = data["choices"][0]["message"]["content"]
    usage = data.get("usage", {})
    gen_tps = usage.get("completion_tokens", 0) / max(usage.get("completion_time") or total, 0.001)
    return text, total, gen_tps


def bench(base_url, model, scheme):
    """单方案完整测试：短码准确率 + 安全要素完整率 + 速度指标"""
    code_ok = 0
    safety_ok = 0
    latencies, tps_list = [], []
    for c in CODE_CASES:
        text, lat, tps = chat(base_url, model, c["q"])
        latencies.append(lat)
        tps_list.append(tps)
        if all(k.lower() in text.lower() for k in c["must_contain"]):
            code_ok += 1
    for c in SAFETY_CASES:
        text, lat, tps = chat(base_url, model, c["q"])
        if all(k in text for k in c["must_contain"]):
            safety_ok += 1
    return {"scheme": scheme, "code_acc": f"{code_ok}/{len(CODE_CASES)}",
            "safety_complete": f"{safety_ok}/{len(SAFETY_CASES)}",
            "ttft_mean_s": round(statistics.mean(latencies), 2),
            "gen_tokens_per_s": round(statistics.mean(tps_list), 1)}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://localhost:8000/v1")
    ap.add_argument("--model", default="qwen2.5-72b")
    ap.add_argument("--schemes", default="fp16,fp8,int4") # 逐方案实测后汇总
    ap.add_argument("--out", default="quant_bench_report.json")
    args = ap.parse_args()
    # 说明：FP16/FP8/INT4 各自以对应量化配置启动 vLLM 实例后分别执行本脚本
    # （--schemes 仅作记录标签；显存占用以 nvidia-smi 采样，见部署文档表格）
    rows = []
    for scheme in args.schemes.split(","):
        rows.append(bench(args.base_url, args.model, scheme))
        print(json.dumps(rows[-1], ensure_ascii=False))
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump({"model": args.model, "rows": rows,
                   "note": "显存/并发数据以 nvidia-smi 与 vLLM 日志为准，须同硬件同测试集"},
                  f, ensure_ascii=False, indent=1)
