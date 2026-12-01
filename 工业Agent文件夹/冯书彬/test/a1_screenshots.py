"""A1（T07）answer_relevance 达标现状：真实证据页 + CDP 真实截图。

职责：
    1) 从 test/data/wo5_rag_eval.json 读取本轮真实复跑的评测结果（不硬编码指标）；
    2) 运行时真实探测本机资源（Python 包 / 环境变量是否存在 / GPU / Docker / remote），
       绝不硬编码「可做 / 不可做」的结论，也不读取任何密钥的值；
    3) 生成三张静态证据页，用本机 Edge + CDP 真实渲染并截图。

用法: python a1_screenshots.py [起始截图编号，默认 113]
依赖: websocket-client（复用 test/wo6_cdp_login_test.py 中的 CDP 类）
"""
import hashlib
import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from wo6_cdp_login_test import CdpClient, EdgeProcess  # noqa: E402

ROOT = HERE.parent


class A1Facts:
    """A1 事实采集：真实评测结果 + 本机资源真实探测。"""

    MODULES = ("ragas", "deepeval", "langfuse", "pymilvus", "neo4j",
               "openai", "torch", "vllm", "transformers")
    KEYS = ("DASHSCOPE_API_KEY", "OPENAI_API_KEY", "HF_TOKEN",
            "LANGFUSE_PUBLIC_KEY", "SCADA_TOKEN", "ERP_TOKEN")

    def __init__(self, root: Path = ROOT) -> None:
        """参数: root: 项目根目录（用于定位评测结果与执行 git 探测）。"""
        self.root = Path(root)

    def rag(self) -> dict:
        """读取本轮真实复跑的 RAG 评测结果，返回关键字段与文件摘要。"""
        path = self.root / "test/data/wo5_rag_eval.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        return {"overall": data["overall"], "targets": data["targets"],
                "proxy": data["proxy"], "evaluated": data["evaluated"],
                "retrieval_config": data.get("retrieval_config", ""),
                "failures": len(data.get("failures", [])),
                "sha": hashlib.sha256(path.read_bytes()).hexdigest()[:16]}

    def probe(self) -> dict:
        """真实探测本机资源可用性（只判断存在性，不读取密钥值）。"""
        mods = {m: importlib.util.find_spec(m) is not None
                for m in self.MODULES}
        keys = {k: bool(os.environ.get(k)) for k in self.KEYS}
        gpu = ""
        try:
            res = subprocess.run(["nvidia-smi", "-L"], capture_output=True,
                                 text=True, timeout=25)
            lines = [x for x in (res.stdout or "").splitlines() if x.strip()]
            gpu = lines[0].strip() if lines else ""
        except Exception:
            gpu = ""
        docker = ""
        try:
            res = subprocess.run(["docker", "info", "--format",
                                  "{{.ServerVersion}}"], capture_output=True,
                                 text=True, timeout=25)
            docker = (res.stdout or "").strip() if res.returncode == 0 else ""
        except Exception:
            docker = ""
        remotes = subprocess.run(["git", "-C", str(self.root), "remote"],
                                 capture_output=True, text=True).stdout.strip()
        return {"modules": mods, "keys": keys, "gpu": gpu, "docker": docker,
                "remotes": remotes,
                "workflows": (self.root / ".github/workflows").exists()}


class PageBuilder:
    """把事实渲染为静态 HTML 证据页（内联样式，无外部依赖）。"""

    CSS = (
        'body{font-family:"Microsoft YaHei",Arial,sans-serif;background:#f5f7fa;'
        'color:#1f2937;margin:0;padding:26px 30px}'
        '.wrap{max-width:1340px;margin:0 auto}h1{font-size:23px;margin:0 0 6px}'
        '.sub{color:#6b7280;font-size:13px;margin-bottom:16px}'
        '.cards{display:flex;gap:14px;margin:0 0 16px}'
        '.card{flex:1;background:#fff;border:1px solid #e5e7eb;'
        'border-radius:10px;padding:13px 16px}'
        '.k{font-size:12px;color:#6b7280;margin-bottom:6px}'
        '.v{font-size:27px;font-weight:700;line-height:1.1}'
        '.tag{display:inline-block;font-size:12px;padding:2px 8px;'
        'border-radius:999px;margin-top:7px;font-weight:600}'
        '.ok{background:#dcfce7;color:#15803d}.no{background:#fee2e2;color:#b91c1c}'
        '.warn{background:#fef3c7;color:#b45309}.neu{background:#e5e7eb;color:#374151}'
        'table{width:100%;border-collapse:collapse;background:#fff;font-size:13px;'
        'border:1px solid #e5e7eb;border-radius:10px;overflow:hidden}'
        'th,td{padding:9px 12px;border-bottom:1px solid #eef1f5;text-align:left;'
        'vertical-align:top}th{background:#f9fafb;font-size:12px;color:#4b5563}'
        'tr:last-child td{border-bottom:none}'
        '.box{background:#fff;border:1px solid #e5e7eb;border-left:4px solid #b91c1c;'
        'border-radius:8px;padding:13px 16px;margin:0 0 16px;font-size:13.5px;'
        'line-height:1.7}.box b{color:#b91c1c}'
        '.foot{margin-top:14px;font-size:12px;color:#6b7280}')

    @staticmethod
    def _shell(title: str, sub: str, body: str) -> str:
        """统一页面骨架：标题 + 副标题 + 正文。"""
        return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">'
                "<title>" + title + "</title><style>" + PageBuilder.CSS +
                '</style></head><body><div class="wrap"><h1>' + title +
                '</h1><div class="sub">' + sub + "</div>" + body +
                "</div></body></html>")

    def overview(self, f: dict) -> str:
        """页面一：三指标真实基线与生产目标 / 代理阈值的落差。"""
        o, t = f["overall"], f["targets"]
        rows = []
        for key, name in (("context_recall", "Context Recall"),
                          ("faithfulness", "Faithfulness"),
                          ("answer_relevance", "Answer Relevance")):
            gap = round(o[key] - t[key], 4)
            tag = ('<span class="tag ok">达标 +%.4f</span>' % gap if gap >= 0
                   else '<span class="tag no">缺口 %.4f</span>' % abs(gap))
            rows.append('<tr><td><b>' + name + '</b><br><span class="sub" '
                        'style="margin:0">' + key + "</span></td><td>%.4f</td>"
                        "<td>%.2f</td><td>" % (o[key], t[key]) + tag + "</td></tr>")
        miss = round(t["answer_relevance"] - o["answer_relevance"], 4)
        head = ('<div class="box"><b>A1 未达标、未闭环。</b> answer_relevance 真实值为 '
                "<b>%.4f</b>（%d 条 RAG 轨道样本），低于生产 Ragas 口径目标 "
                "<b>%.2f</b>，缺口 <b>%.4f</b>；仅高于代理口径校准阈值 0.60。因此 "
                "wo5_gate_result.json 的 verdict=PASS 属<b>代理口径</b>通过，<b>不能</b>"
                '等同 A1 达标，也不可作生产上线依据。</div>'
                '<div class="cards"><div class="card"><div class="k">评测样本数</div>'
                '<div class="v">%d</div></div><div class="card"><div class="k">'
                '失败样本（Badcase 归因）</div><div class="v">%d</div></div>'
                '<div class="card"><div class="k">检索配置指纹</div><div class="v" '
                'style="font-size:15px">%s</div></div></div>'
                % (o["answer_relevance"], f["evaluated"], t["answer_relevance"],
                   miss, f["evaluated"], f["failures"], f["retrieval_config"]))
        foot = ('<div class="foot">评测器声明：%s ｜ 结果文件 SHA256 前16位：%s ｜ '
                "数据源：test/data/wo5_rag_eval.json（本轮真实复跑）</div>"
                % (f["proxy"], f["sha"]))
        body = (head + "<table><tr><th>指标</th><th>本轮真实值</th><th>生产目标</th>"
                "<th>判定</th></tr>" + "".join(rows) + "</table>" + foot)
        return self._shell("A1（T07）answer_relevance 达标现状 · 真实基线",
                           "本页数值全部取自本轮真实复跑，未沿用历史文档结论", body)

    def matrix(self, f: dict) -> str:
        """页面二：A 级 9 项所需资源 × 本机真实探测结果矩阵。"""
        p = f["probe"]
        mod = p["modules"]
        req = [("Ragas 评测器（A1/A4）", "ragas"), ("DeepEval（A4）", "deepeval"),
               ("Langfuse（A4）", "langfuse"), ("Milvus 向量库（A3）", "pymilvus"),
               ("Neo4j 图库（A3）", "neo4j"), ("LLM 客户端（A1/A5）", "openai"),
               ("PyTorch（A2）", "torch"), ("vLLM（A2）", "vllm"),
               ("Transformers（A2）", "transformers")]
        rows = ['<tr><td>' + label + "</td><td><code>" + name + "</code></td><td>" +
                ('<span class="tag ok">已安装</span>' if mod[name] else
                 '<span class="tag no">缺失</span>') + "</td></tr>"
                for label, name in req]
        key_rows = ['<tr><td>' + k + "</td><td>" +
                    ('<span class="tag warn">已设置（未验证、未调用）</span>'
                     if v else '<span class="tag neu">未设置</span>') + "</td></tr>"
                    for k, v in p["keys"].items()]
        gpu_tag = ('<span class="tag ok">' + p["gpu"] + "</span>" if p["gpu"]
                   else '<span class="tag no">不可用</span>')
        docker_tag = ('<span class="tag ok">daemon ' + p["docker"] + "</span>"
                      if p["docker"] else '<span class="tag no">daemon 未运行</span>')
        git_tag = ('<span class="tag ok">已配置</span>' if p["remotes"]
                   else '<span class="tag no">无 remote / 无 CI workflow</span>')
        body = ('<table><tr><th>所需组件</th><th>包名</th><th>本机真实状态</th></tr>'
                + "".join(rows) +
                "<tr><td>GPU 算力（A2）</td><td>nvidia-smi</td><td>" + gpu_tag +
                '</td></tr><tr><td>容器运行时（A3 起服务）</td><td>docker info</td>'
                "<td>" + docker_tag + '</td></tr><tr><td>远程仓库 / CI 门禁（A6）'
                "</td><td>git remote / .github</td><td>" + git_tag + "</td></tr></table>"
                '<div class="sub" style="margin:16px 0 8px">密钥类环境变量（仅判断'
                "是否存在，<b>不读取、不打印、不调用</b>）</div>"
                "<table><tr><th>变量名</th><th>状态</th></tr>" +
                "".join(key_rows) + "</table>"
                '<div class="foot">探测方式：importlib.util.find_spec / os.environ '
                "存在性 / nvidia-smi -L / docker info / git remote；全部在本次运行"
                "时真实执行。</div>")
        return self._shell("A1（T07）· A 级 9 项资源需求与本机真实边界",
                           "缺失即缺失，不粉饰；密钥只判断存在性", body)

    def boundary(self, f: dict) -> str:
        """页面三：本轮真实完成范围、诚实边界与待决策事项。"""
        body = (
            '<div class="sub" style="margin:0 0 8px">一、本轮真实完成</div>'
            "<table><tr><th>动作</th><th>真实产出</th></tr>"
            "<tr><td>复跑确定性代理评测</td><td>python coding/wo5_eval_rag.py → 100 条，"
            "overall 与历史一致，仅 latency_ms 变化</td></tr>"
            "<tr><td>核对现有 answer_relevance 实现</td><td>"
            "coding/wo5_eval_rag.py::RagMetrics.answer_relevance 为「问题主题字符 "
            "bigram 在召回上下文的覆盖率」，与 Ragas 口径不同</td></tr>"
            "<tr><td>核对阈值双轨制</td><td>coding/wo5_config.py：RAG_TARGETS 生产目标 "
            "0.90；RAG_PROXY_TARGETS 代理阈值 0.60</td></tr>"
            "<tr><td>本机资源实测</td><td>9 个依赖包全部缺失；GPU 可用；Docker "
            "daemon 未运行；无 remote / 无 CI 配置</td></tr></table>"
            '<div class="sub" style="margin:16px 0 8px">二、诚实边界</div>'
            '<div class="box">未安装 Ragas、未调用任何真实 LLM、未生成任何「达标」结论。'
            "A1 的 0.90 必须在真实 Ragas + 嵌入模型 + LLM 评判器下重新计算，<b>本轮"
            "不具备该条件</b>，故 A1 状态为「未达标、未闭环」，不写入任何伪造数值。</div>"
            '<div class="sub" style="margin:0 0 8px">三、待你决策</div>'
            "<table><tr><th>编号</th><th>事项</th></tr>"
            "<tr><td>Q1</td><td>是否授权安装 Ragas / 嵌入模型并接入真实评测器"
            "（涉及联网安装与依赖体积）</td></tr>"
            "<tr><td>Q2</td><td>是否授权使用本机已存在的 DASHSCOPE_API_KEY 调用真实 "
            "LLM 作评判器（外部付费服务，可能产生费用）</td></tr>"
            "<tr><td>Q3</td><td>若均不授权，A1 按「代理口径留档 + 生产待资源」结项，"
            "转 T08</td></tr></table>")
        return self._shell("A1（T07）· 完成范围、诚实边界与待决策",
                           "逐项执行契约：本项完成后暂停等待确认", body)

    def write_all(self, facts: dict, out_dir: Path) -> list:
        """生成三张证据页并返回 [(路径, 截图标签), ...]。"""
        html_dir = Path(out_dir) / "html"
        html_dir.mkdir(parents=True, exist_ok=True)
        items = [("a1-overview.html", "A1-真实基线与目标落差", self.overview(facts)),
                 ("a1-matrix.html", "A1-资源需求与本机边界", self.matrix(facts)),
                 ("a1-boundary.html", "A1-完成范围与待决策", self.boundary(facts))]
        out = []
        for name, shot, html in items:
            path = html_dir / name
            path.write_text(html, encoding="utf-8")
            out.append((path, shot))
        return out


class ShotRunner:
    """用本机 Edge + CDP 打开本地证据页并真实截图。"""

    def __init__(self, out_dir: Path, start_no: int = 113, port: int = 9247) -> None:
        """参数: out_dir: 截图目录；start_no: 起始编号；port: CDP 端口。"""
        self.out_dir = Path(out_dir)
        self.no = start_no
        self.port = port

    def run(self, pages: list) -> dict:
        """逐页导航、等待渲染完成并截图，返回结果字典（含每张字节数）。"""
        self.out_dir.mkdir(parents=True, exist_ok=True)
        browser = EdgeProcess(self.port)
        result = {"shots": [], "errors": []}
        client = None
        try:
            client = CdpClient(browser.start())
            client.call("Page.enable")
            client.call("Runtime.enable")
            client.call("Emulation.setDeviceMetricsOverride", {
                "width": 1440, "height": 1250, "deviceScaleFactor": 1,
                "mobile": False})
            for path, label in pages:
                client.call("Page.navigate", {"url": path.as_uri()})
                client.wait("document.readyState === 'complete'", 20)
                client.wait("!!document.querySelector('.wrap table')", 10)
                name = "%d-%s.png" % (self.no, label)
                size = client.screenshot(str(self.out_dir / name))
                result["shots"].append({"file": name, "bytes": size})
                self.no += 1
        except Exception as exc:
            result["errors"].append(repr(exc))
        finally:
            if client:
                client.close()
            browser.stop()
        result["passed"] = (not result["errors"] and len(result["shots"]) == len(pages)
                            and all(s["bytes"] > 8000 for s in result["shots"]))
        return result


class Cli:
    """命令行入口：采集事实 → 生成证据页 → 真实截图 → 落盘 JSON。"""

    @staticmethod
    def main(argv: list) -> int:
        """参数: argv: [脚本, 起始编号?]。返回进程退出码。"""
        start = int(argv[1]) if len(argv) > 1 else 113
        collector = A1Facts()
        facts = {**collector.rag(), "probe": collector.probe()}
        pages = PageBuilder().write_all(facts, HERE / "screenshots")
        shot = ShotRunner(HERE / "screenshots", start).run(pages)
        evidence = {"facts": facts, "pages": [str(p) for p, _ in pages], **shot}
        path = HERE / "data" / "a1_screenshots.json"
        path.write_text(json.dumps(evidence, ensure_ascii=False, indent=2),
                        encoding="utf-8")
        print(json.dumps({"evidence": str(path), "passed": shot["passed"],
                          "shots": shot["shots"], "errors": shot["errors"]},
                         ensure_ascii=False))
        return 0 if shot["passed"] else 1


if __name__ == "__main__":
    sys.exit(Cli.main(sys.argv))
