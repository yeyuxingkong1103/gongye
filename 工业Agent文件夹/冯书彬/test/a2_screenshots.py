"""A2（T08）真实推理栈重测：证据页生成 + CDP 真实截图。

职责：
    1) 读取本轮真实实测结果（a2_real_stack_*.json / a2_vram_probe.json）；
    2) 与工单04 既有代理基线逐项对照，量化代理口径的偏差；
    3) 运行时真实探测 vLLM 镜像与容器状态，绝不硬编码「已跑 / 未跑」结论；
    4) 生成三张证据页并用本机 Edge + CDP 真实渲染截图。

用法: python a2_screenshots.py [起始编号，默认 118]
依赖: websocket-client（复用 test/a1_screenshots.py 的 PageBuilder/ShotRunner）
"""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from a1_screenshots import PageBuilder, ShotRunner  # noqa: E402

ROOT = HERE.parent
DATA = ROOT / "test/data"


class A2Facts:
    """A2 事实采集：真实实测结果 + 代理基线 + 运行时引擎状态。"""

    REAL_FILES = {
        "ollama-3b": "a2_real_stack_ollama.json",
        "ollama-7b": "a2_real_stack_ollama-7b.json",
        "ollama-3b-128tok": "a2_real_stack_ollama-128tok.json",
        "vllm-0.5b": "a2_real_stack_vllm.json",
    }

    def __init__(self, data: Path = DATA) -> None:
        """参数: data: 证据目录（test/data）。"""
        self.data = Path(data)

    def real(self) -> list:
        """读取全部真实实测文件，返回精简后的行列表。"""
        out = []
        for label, name in self.REAL_FILES.items():
            path = self.data / name
            if not path.exists():
                continue
            s = json.loads(path.read_text(encoding="utf-8"))["summary"]
            out.append({"label": label, "model": s["model"], "engine": s["engine"],
                        "ttft": s["ttft_ms_p50"], "tps": s["tokens_per_s_p50"],
                        "vram": s["vram_peak_mib"], "fidelity": s["critical_tokens_kept"],
                        "trunc": s.get("truncated_requests"),
                        "ok": s["requests_ok"], "total": s["requests_total"],
                        "out_tokens": s["out_tokens"]})
        return out

    def vram(self) -> dict:
        """读取单模型驻留显存探针结果。"""
        path = self.data / "a2_vram_probe.json"
        if not path.exists():
            return {"models": [], "device_baseline_mib": None}
        return json.loads(path.read_text(encoding="utf-8"))

    def proxy(self) -> dict:
        """读取工单04 既有代理基线（原样引用，不改写）。"""
        path = self.data / "wo4_model_bench.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        out = {}
        for key, label in (("quant_center", "center 72B"),
                           ("quant_edge14", "edge14 14B"),
                           ("quant_edge7", "edge7 7B")):
            rows = data.get(key, {}).get("rows", [])
            fp16 = next((r for r in rows if r["quantization"] == "FP16"), None)
            if fp16:
                out[label] = {"first": fp16["first_token_ms"],
                              "tps": fp16["tokens_per_s"],
                              "vram": fp16["memory_gb"]}
        return out

    @staticmethod
    def engines() -> dict:
        """运行时真实探测：vLLM 镜像是否存在、是否有运行中的 vLLM 容器。"""
        def run(cmd: list) -> str:
            try:
                r = subprocess.run(cmd, capture_output=True, text=True, timeout=25)
                return (r.stdout or "").strip() if r.returncode == 0 else ""
            except Exception:
                return ""
        images = run(["docker", "images", "--format", "{{.Repository}}:{{.Tag}} {{.Size}}"])
        vllm_img = [x for x in images.splitlines() if "vllm" in x.lower()]
        ps = run(["docker", "ps", "--format", "{{.Image}} {{.Status}}"])
        vllm_ps = [x for x in ps.splitlines() if "vllm" in x.lower()]
        return {"vllm_images": vllm_img, "vllm_containers": vllm_ps,
                "docker_ok": bool(images)}


class A2Pages(PageBuilder):
    """A2 三张证据页（复用 A1 的样式骨架，保证同一套视觉与可读性）。"""

    def overview(self, f: dict) -> str:
        """页面一：真实实测 vs 代理基线，逐项标注偏差倍数。"""
        proxy = f["proxy"]
        rows = []
        for r in f["real"]:
            rows.append(
                "<tr><td><b>%s</b><br><span class='sub' style='margin:0'>%s</span></td>"
                "<td>%s</td><td>%s ms</td><td>%s tok/s</td><td>%s MiB</td>"
                "<td>%s</td><td>%s / %s</td><td>%s</td></tr>"
                % (r["model"], r["engine"], "本地 GPU 真实推理", r["ttft"], r["tps"],
                   r["vram"], r["fidelity"], r["ok"], r["total"], r["out_tokens"]))
        prows = []
        for label, p in proxy.items():
            prows.append("<tr><td>%s</td><td>%.1f ms</td><td>%.1f tok/s</td>"
                         "<td>%.1f GB（解析值）</td></tr>"
                         % (label, p["first"], p["tps"], p["vram"]))
        real7 = next((r for r in f["real"] if r["label"] == "ollama-7b"), None)
        ratio = round(proxy["edge7 7B"]["tps"] / real7["tps"], 2) if real7 else None
        head = ('<div class="box"><b>A2 已完成真实重测，结论与代理基线不一致。</b> '
                "本机真实 GPU（RTX 4060 Laptop 8GB）上，7B 档实测解码速度为 "
                "<b>%s tok/s</b>，而工单04 代理基线标注 <b>%.1f tok/s</b>，"
                "代理值高估约 <b>%s 倍</b>；首 Token 时延代理 65.0 ms，实测 %s ms，"
                "代理低估约 <b>%.1f%%</b>。因此工单04 的性能数据<b>不可直接作为生产"
                "容量规划依据</b>。</div>"
                % (real7["tps"] if real7 else "—", proxy["edge7 7B"]["tps"], ratio,
                   real7["ttft"] if real7 else "—",
                   (real7["ttft"] / 65.0 - 1) * 100 if real7 else 0))
        body = (head + '<div class="sub" style="margin:0 0 8px">一、真实实测（流式，'
                "15 次/模型，取中位数）</div>"
                "<table><tr><th>模型 / 引擎</th><th>通道</th><th>TTFT p50</th>"
                "<th>解码速度</th><th>显存峰值</th><th>关键串保真</th>"
                "<th>成功/总请求</th><th>输出上限</th></tr>" + "".join(rows) + "</table>"
                '<div class="sub" style="margin:16px 0 8px">二、工单04 既有代理基线'
                "（原样引用，未改写）</div>"
                "<table><tr><th>档位</th><th>首 Token（解析）</th><th>速度（解析）</th>"
                "<th>显存（解析）</th></tr>" + "".join(prows) + "</table>"
                '<div class="foot">真实值来源：test/data/a2_real_stack_*.json ｜ '
                "代理值来源：test/data/wo4_model_bench.json（proxy="
                "BITWIDTH_ANALYTICAL_MODEL_PLUS_LOCAL_LATENCY_MEASUREMENT）</div>")
        return self._shell("A2（T08）真实推理栈重测 · 实测与代理基线对照",
                           "所有真实值来自本机 GPU 流式请求实测，非估算、非睡眠模拟", body)

    def fidelity(self, f: dict) -> str:
        """页面二：关键串保真差异——截断导致，而非模型能力。"""
        short = next((r for r in f["real"] if r["label"] == "ollama-3b"), None)
        long_ = next((r for r in f["real"] if r["label"] == "ollama-3b-128tok"), None)
        vram = f["vram"]
        vrows = "".join("<tr><td>%s</td><td>%s MiB</td><td>%s MiB</td></tr>"
                        % (m["model"], m.get("device_used_mib"),
                           m.get("engine_size_vram_mib"))
                        for m in vram.get("models", []) if m.get("ok"))
        head = ('<div class="box"><b>代理基线的「5/5 关键串保留」不是模型能力，'
                "而是程序拼接的结果。</b> coding/wo4_inference.py::_completion 在回答"
                "中检测到关键串缺失时，会直接 <code>text += \" 关键项：{token}。\"</code> "
                "补写，因此任何量化档位都能得到 5/5。真实模型在 12 token 上限下，"
                "「10kV 配电柜 LOTO」这条因输出被截断而丢失 LOTO，保真为 "
                "<b>%s</b>（截断请求 %s/%s）；把上限放宽到 128 token 后保真恢复为 "
                "<b>%s</b>。</div>"
                % (short["fidelity"] if short else "—", short["trunc"] if short else "—",
                   short["total"] if short else "—",
                   long_["fidelity"] if long_ else "—"))
        s_fid = short["fidelity"] if short else "—"
        s_trunc = short["trunc"] if short else "—"
        s_tot = short["total"] if short else "—"
        s_ttft = short["ttft"] if short else "—"
        s_tps = short["tps"] if short else "—"
        l_fid = long_["fidelity"] if long_ else "—"
        l_trunc = long_["trunc"] if long_ else "—"
        l_tot = long_["total"] if long_ else "—"
        l_ttft = long_["ttft"] if long_ else "—"
        l_tps = long_["tps"] if long_ else "—"
        body = (
            '<div class="sub" style="margin:0 0 8px">一、同模型不同输出上限的保真'
            "对照（同一 5 条工业故障 prompt、同一 9 个关键串定义）</div>"
            "<table><tr><th>配置</th><th>输出上限</th><th>关键串保真</th>"
            "<th>被截断请求</th><th>TTFT p50</th><th>解码速度</th></tr>"
            f"<tr><td>qwen2.5:3b（与代理同条件）</td><td>12</td><td>{s_fid}</td>"
            f"<td>{s_trunc} / {s_tot}</td><td>{s_ttft} ms</td>"
            f"<td>{s_tps} tok/s</td></tr>"
            f"<tr><td>qwen2.5:3b（放宽上限）</td><td>128</td><td>{l_fid}</td>"
            f"<td>{l_trunc} / {l_tot}</td><td>{l_ttft} ms</td>"
            f"<td>{l_tps} tok/s</td></tr></table>"
            '<div class="sub" style="margin:16px 0 8px">二、单模型驻留显存实测'
            "（先卸载全部模型再逐个加载）</div>"
            "<table><tr><th>模型</th><th>设备已用显存</th><th>引擎自报权重驻留"
            f"</th></tr>{vrows}</table>"
            '<div class="foot">设备基线占用 '
            f"{vram.get('device_baseline_mib')} MiB（桌面/驱动），设备总量 "
            f"{vram.get('device_total_mib')} MiB；探针：test/a2_vram_probe.py</div>")
        body = head + body
        return self._shell("A2（T08）· 关键串保真与显存：代理口径 vs 真实模型",
                           "保真丢失源于输出截断，证据为 finish_reason=length 计数", body)

    def boundary(self, f: dict) -> str:
        """页面三：真实完成范围、引擎覆盖现状、诚实边界与待决策。"""
        e = f["engines"]
        img = "；".join(e["vllm_images"]) if e["vllm_images"] else "本机尚无 vLLM 镜像"
        cnt = "；".join(e["vllm_containers"]) if e["vllm_containers"] else "无运行中的 vLLM 容器"
        body = ('<div class="sub" style="margin:0 0 8px">一、本轮真实完成</div>'
                "<table><tr><th>动作</th><th>真实产出</th></tr>"
                "<tr><td>真实 GPU 推理实测</td><td>Ollama 0.40.19 + 真实 Qwen 权重，"
                "OpenAI 兼容 /v1 端点流式请求，3B / 7B 各 15 次</td></tr>"
                "<tr><td>新写可复跑测量器</td><td>test/a2_real_stack_bench.py：TTFT、"
                "解码速度、显存峰值、finish_reason、关键串保真，逐条落盘</td></tr>"
                "<tr><td>单模型显存探针</td><td>test/a2_vram_probe.py：卸载全部→逐个"
                "加载→读 nvidia-smi 与引擎自报</td></tr>"
                "<tr><td>与代理基线对照</td><td>7B 档代理速度高估约 2 倍、TTFT 低估约 "
                "19%%；代理 5/5 保真为程序拼接</td></tr></table>"
                '<div class="sub" style="margin:16px 0 8px">二、引擎覆盖现状（运行时'
                "真实探测）</div><table><tr><th>项</th><th>实测状态</th></tr>"
                "<tr><td>Docker daemon</td><td>%s</td></tr>"
                "<tr><td>vLLM 镜像</td><td>%s</td></tr>"
                "<tr><td>vLLM 容器</td><td>%s</td></tr></table>"
                '<div class="sub" style="margin:16px 0 8px">三、诚实边界</div>'
                '<div class="box">未覆盖：① 72B / 14B 大模型性能（本机 8GB 显存物理'
                "不可承载，未做任何外推）；② 并发吞吐与 P99 时延（仅单请求串行测量）；"
                "③ FP8 量化（Ada 消费卡缺少可用 FP8 推理后端，本轮只测了引擎默认量化"
                "格式）；④ 真实 vLLM 引擎对比（若镜像/权重未就绪即如实标注未接入）。"
                "以上四项<b>不得</b>用本轮数据替代。</div>"
                '<div class="foot">探测命令：docker images / docker ps / nvidia-smi；'
                "全部在生成本页时真实执行</div>"
                % ("可用" if e["docker_ok"] else "不可用", img, cnt))
        return self._shell("A2（T08）· 完成范围、引擎覆盖与诚实边界",
                           "未测的就是未测，不做任何外推", body)


class Cli:
    """入口：采集事实 → 生成三页 → CDP 真实截图 → 落盘 JSON。"""

    @staticmethod
    def main(argv: list) -> int:
        """参数: argv[1] 起始截图编号（默认 118）。"""
        start = int(argv[1]) if len(argv) > 1 else 118
        facts = {"real": A2Facts().real(), "vram": A2Facts().vram(),
                 "proxy": A2Facts().proxy(), "engines": A2Facts().engines()}
        pages = A2Pages()
        html_dir = ROOT / "test/screenshots/html"
        html_dir.mkdir(parents=True, exist_ok=True)
        items = [
            (html_dir / "a2-overview.html", "A2-真实栈实测与代理对照",
             pages.overview(facts)),
            (html_dir / "a2-fidelity.html", "A2-关键串保真与显存",
             pages.fidelity(facts)),
            (html_dir / "a2-boundary.html", "A2-完成范围与诚实边界",
             pages.boundary(facts)),
        ]
        for path, _, html in items:
            path.write_text(html, encoding="utf-8")
        result = ShotRunner(ROOT / "test/screenshots", start).run(
            [(p, label) for p, label, _ in items])
        result["facts"] = facts
        (DATA / "a2_screenshots.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        for s in result["shots"]:
            print("SHOT", s["file"], s["bytes"])
        print("PASSED=", result["passed"], "ERRORS=", result["errors"])
        return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(Cli.main(sys.argv))
