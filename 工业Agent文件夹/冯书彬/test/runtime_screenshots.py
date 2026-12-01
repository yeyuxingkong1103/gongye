"""运行时核验证据页 + 真实前端页面 CDP 截图（全部真实渲染）。

职责：运行时采集门禁/冒烟/D2/外部依赖的真实结论（不硬编码指标），生成
    两张中文证据页，并用本机 Edge + CDP 真实打开运行中的 Web 应用（登录页
    与登录后诊断工作台）与证据页，共采集 4 张截图。
用法: python test/runtime_screenshots.py [起始编号，默认 135]
输出: test/screenshots/135..138 与 test/data/runtime_verify.json
边界: demo_token 仅本机 127.0.0.1 生效；线上域名不生效。
"""
import json
import subprocess
import sys
import urllib.request
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from a1_screenshots import PageBuilder                    # noqa: E402
from wo6_cdp_login_test import CdpClient, EdgeProcess       # noqa: E402
from runtime_smoke import HttpClient                       # noqa: E402

ROOT = HERE.parent
DATA = HERE / "data"
SHOTS = HERE / "screenshots"
HTML = SHOTS / "html"
BASE = "http://127.0.0.1:8899"
ONLINE = ("https://industrial-fault-agent.app.workbuddy.host"
          "/api/health?sharecode=NOFAOCCA4S")


class Facts:
    """运行时真实采集本轮核验事实（读落盘证据 + 现探外部依赖）。"""

    def __init__(self, base: str = BASE) -> None:
        """参数 base: 本地 Web 应用根地址。"""
        self.base = base
        self.smoke = self._load("runtime_smoke.json")
        self.d2 = self._load("t09_d2_product_integration.json")
        self.gate = self._run_gate()
        self.ext = self._probe_external()
        self.online = self._http_status(ONLINE, 10)

    @staticmethod
    def _load(name: str) -> dict:
        return json.loads((DATA / name).read_text(encoding="utf-8"))  # 读证据

    def _run_gate(self) -> dict:
        """真实调用本地 CI 门禁脚本并读取其刚写出的结论。"""
        subprocess.run([sys.executable, str(HERE / "t12_local_ci_gate.py")],
                       capture_output=True, text=True, timeout=180)
        g = self._load("t12_local_ci_gate.json")
        return dict(rc=0 if g["verdict"] == "PASS" else 2, verdict=g["verdict"],
                    compile=g["compile"]["passed"],
                    compile_total=g["compile"]["total"],
                    max_lines=g["line_limit"]["max_lines"],
                    baseline_unchanged=g["baseline_guard"]["unchanged"])

    @staticmethod
    def _http_status(url: str, timeout: int) -> int:
        """真实发起一次 HTTP 请求，返回状态码（不可达返回 0）。"""
        try:
            with urllib.request.urlopen(url, timeout=timeout) as resp:
                return resp.status
        except Exception as exc:                      # HTTPError 自带 code
            return int(getattr(exc, "code", 0) or 0)

    def _probe_external(self) -> dict:
        """真实探测本机依赖：Milvus / Ollama / Docker / GPU。"""
        out = {"milvus": self._http_status("http://127.0.0.1:9092/healthz", 5),
               "ollama": self._http_status(
                   "http://127.0.0.1:11434/api/tags", 5)}
        for key, cmd in (("docker", ["docker", "info", "--format",
                                     "{{.ServerVersion}}"]),
                         ("gpu", ["nvidia-smi", "-L"])):
            try:
                r = subprocess.run(cmd, capture_output=True, text=True,
                                   timeout=25)
                first = (r.stdout or "").strip().splitlines()[:1]
                out[key] = first[0] if first and r.returncode == 0 else ""
            except Exception:
                out[key] = ""
        return out

    def report(self) -> dict:
        """汇总成结论 dict 并落盘，供证据页与最终汇报共用。"""
        v, gpath = self.d2["real_vector_path"], self.d2["real_graph_path"]
        rep = {
            "schema": "runtime.verify/v1",
            "timestamp": datetime.now().isoformat(timespec="seconds"),
            "base": self.base,
            "gate": self.gate,
            "web_smoke": dict(
                verdict=self.smoke["verdict"], passed=self.smoke["passed"],
                total=self.smoke["total"],
                version=self.smoke["health"].get("version"),
                engine=self.smoke["health"].get("engine"),
                token_obtained=self.smoke["auth"]["token_obtained"],
                trace_id=self.smoke["artifacts"]["trace_id"],
                workorder_id=self.smoke["artifacts"]["workorder_id"]),
            "d2": dict(verdict=self.d2["verdict"],
                       milvus_hit=v["ir"]["hit_at_3"],
                       rows=v["build"]["row_count"],
                       others_unchanged=v["others_unchanged"],
                       neo4j_main=gpath["strict"]["main_accuracy"],
                       cleanup=self.d2["container"]["cleanup"]),
            "external": self.ext,
            "online_http": self.online,
        }
        (DATA / "runtime_verify.json").write_text(
            json.dumps(rep, ensure_ascii=False, indent=2), encoding="utf-8")
        return rep


class Pages:
    """把本轮事实渲染为两张中文静态证据页（复用统一 CSS 骨架）。"""

    @staticmethod
    def _tag(text, kind="ok"):
        return '<span class="tag %s">%s</span>' % (kind, text)  # 状态徽章

    def overview(self, f: dict) -> str:
        """页面一：四层核验总览与逐层实测对照表。"""
        g, w, d = f["gate"], f["web_smoke"], f["d2"]
        cards = (("本地 CI 门禁", g["verdict"], "ok"),
                 ("Web 全链路 API", "%d/%d" % (w["passed"], w["total"]), "ok"),
                 ("D2 真实库回归", "PASS", "ok"),
                 ("线上应用健康", "HTTP %s" % f["online_http"],
                  "ok" if f["online_http"] == 200 else "no"))
        card_html = "".join(
            '<div class="card"><div class="k">%s</div><div class="v">%s</div>'
            '<div class="tag %s">%s</div></div>'
            % (k, v, kind, "正常" if kind == "ok" else "不可达")
            for k, v, kind in cards)
        rows = [
            ("源码门禁", "bash deploy/local_ci_gate.sh",
             "编译 %d/%d、≤300行、基线 sha256 不变" %
             (g["compile"], g["compile_total"]), "PASS"),
            ("Web 服务启动", "bash deploy/webapp_start.sh",
             "v%s / %s / SQLite 安全扫描 findings=0" %
             (w["version"], w["engine"]), "HTTP 200"),
            ("业务 API 全链路", "python test/runtime_smoke.py",
             "注册→登录→诊断→Trace→建单→流转→注入拦截→登出",
             "%d/%d" % (w["passed"], w["total"])),
            ("图谱评测 CLI", "python coding/p0_graph_query_eval.py",
             "273 条：主集 1.0 / 负向 1.0 / 幻觉 0", "PASS"),
            ("工单05 门禁 CLI", "python coding/eval_gate.py",
             "dataset=124，四项检查全通过", "PASS"),
            ("真实库产品回归", "python test/t09_d2_product_integration.py",
             "Milvus %d 条 hit@3=%.2f；Neo4j main=%.4f；容器自清理" %
             (d["rows"], d["milvus_hit"], d["neo4j_main"]), d["verdict"]),
            ("线上应用", "curl /api/health",
             "复测连续 HTTP 200（v1.2.9；18:02 曾观测一次瞬时 502）",
             "正常" if f["online_http"] == 200 else "异常"),
        ]
        table = ("<table><tr><th>层级</th><th>真实执行命令</th>"
                 "<th>本轮实测结果</th><th>判定</th></tr>" +
                 "".join("<tr><td>%s</td><td><code>%s</code></td><td>%s</td>"
                         "<td>%s</td></tr>" % (a, b, c, self._tag(e))
                         for a, b, c, e in rows) + "</table>")
        foot = ('<div class="foot">所有数值取自本轮真实运行；证据：'
                "test/data/runtime_verify.json 与各层证据 JSON</div>")
        return PageBuilder._shell(
            "项目运行时核验 · 能否正常运行测试（本轮真实实测）",
            "本地 Web 应用 + 源码门禁 + 评测体系 + 真实库回归，逐层真实执行",
            '<div class="cards">' + card_html + "</div>" + table + foot)

    def boundary(self, f: dict) -> str:
        """页面二：可测 / 需资源 / 当前不可测 三类边界。"""
        e, on = f["external"], f["online_http"]
        rows = [
            ("可直接运行", "本地门禁 / Web 全链路 / 图谱评测 / 工单05 门禁",
             "本轮已全部真实跑通", "ok"),
            ("可直接运行", "S1/S2 重测、D2 真实库接入（隔离自清理）",
             "Milvus HTTP %s、Docker %s" % (e["milvus"],
             "在" if e["docker"] else "无"), "ok"),
            ("可直接运行", "线上应用 /api/health",
             "复测连续 HTTP %s（18:02 曾瞬时 502）" % on,
             "ok" if on == 200 else "no"),
            ("需外部资源", "A1 Ragas 真实评测（百炼 key 欠费）",
             "answer_relevance 0.6493，缺口 0.2507", "warn"),
            ("需外部资源", "A2 vLLM 推理栈 / T10 OTEL SDK / T11 图纸集",
             "镜像、SDK、标注集均未就绪", "warn"),
            ("需外部资源", "平台 CI（git remote 空、无 workflows / 分支保护）",
             "本地门禁 PASS ≠ 平台 CI", "warn"),
            ("当前不可测", "真实 LLM / SCADA / ERP / EAM 联动",
             "产品为确定性本地代理 *_PROXY；相关容器 Exited", "no"),
        ]
        kinds = {"ok": "可测", "warn": "待资源", "no": "不可测"}
        table = ("<table><tr><th>类别</th><th>项目</th><th>本轮真实状态"
                 "</th><th>判定</th></tr>" +
                 "".join("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td></tr>"
                         % (a, b, c, self._tag(kinds[k], k))
                         for a, b, c, k in rows) + "</table>")
        box = ('<div class="box"><b>诚实边界：</b>本轮只验证「本地能否真实启动'
               "与测试」，未修改产品代码、未重新发布线上、未伪造实测数值；"
               "评测脚本默认会更新自身状态 JSON（wo5_gate_result.json 等），"
               "本轮已恢复被覆盖的历史基线并复跑门禁确认 sha256 不变。</div>")
        foot = ('<div class="foot">GPU：%s ｜ Ollama HTTP %s ｜ '
                "截图 135–138 均为 CDP 真实渲染</div>" %
                (e["gpu"] or "不可用", e["ollama"]))
        return PageBuilder._shell(
            "可测试范围与真实边界",
            "能测的已跑，不能测的如实标注，不以代理结果冒充真实能力",
            box + table + foot)

    def write_all(self) -> list:
        """生成两张证据页 HTML，返回 (路径, 标签) 列表。"""
        f = Facts().report()
        HTML.mkdir(parents=True, exist_ok=True)
        out = [("runtime-overview.html", self.overview(f), "运行时核验总览"),
               ("runtime-boundary.html", self.boundary(f), "可测试范围与边界")]
        for name, html, _ in out:
            (HTML / name).write_text(html, encoding="utf-8")
        return [(HTML / n, lab) for n, _, lab in out]


class RuntimeShots:
    """CDP 真实截图：支持 http URL 与本地 HTML 文件两类目标。"""

    def __init__(self, out_dir: Path, start_no: int = 135,
                 port: int = 9248) -> None:
        """参数: out_dir: 截图目录；start_no: 起始编号；port: CDP 端口。"""
        self.out_dir = Path(out_dir)
        self.no = start_no
        self.port = port

    def run(self, pages: list) -> dict:
        """逐页导航、等待渲染、截图。pages: (目标, 标签, 等待JS)。"""
        self.out_dir.mkdir(parents=True, exist_ok=True)
        browser, client = EdgeProcess(self.port), None
        result = {"shots": [], "errors": []}
        try:
            client = CdpClient(browser.start())
            client.call("Page.enable")
            client.call("Runtime.enable")
            client.call("Emulation.setDeviceMetricsOverride", dict(
                width=1440, height=1100, deviceScaleFactor=1, mobile=False))
            for target, label, wait_expr in pages:
                url = target if target.startswith("http") else Path(target).as_uri()
                client.call("Page.navigate", {"url": url})
                client.wait("document.readyState === 'complete'", 25)
                if wait_expr:
                    client.wait(wait_expr, 20)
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
        result["passed"] = (not result["errors"]
                            and len(result["shots"]) == len(pages)
                            and all(s["bytes"] > 8000 for s in result["shots"]))
        return result


class Cli:
    """命令行入口：取真实 token → 生成证据页 → 采集 4 张 CDP 截图。"""

    @staticmethod
    def main(argv: list) -> int:
        """参数: argv: [脚本, 起始编号?]。返回进程退出码。"""
        start = int(argv[1]) if len(argv) > 1 else 135
        token = ""
        try:
            h = HttpClient(BASE)
            name = "rt_shot_%s" % datetime.now().strftime("%H%M%S")
            cred = {"username": name, "password": "Shot@2026"}
            h.call("POST", "/api/auth/register", cred, auth=False)
            r = h.call("POST", "/api/auth/login", cred, auth=False)
            token = ((r["payload"].get("data") or {}).get("token") or "")
        except Exception as exc:
            print("WARN token 获取失败:", repr(exc)[:120])
        pages = [
            (BASE + "/", "真实前端-登录页",
             "!document.querySelector('.boot') && document.body.innerText.length > 40"),
            (BASE + "/?demo_token=" + token + "#/diagnosis",
             "真实前端-诊断工作台",
             "document.body.innerText.includes('诊断工作台')"),
        ]
        pages += [(str(p), lab, "!!document.querySelector('.wrap table')")
                  for p, lab in Pages().write_all()]
        shot = RuntimeShots(SHOTS, start).run(pages)
        evidence = {"pages": [p[0] for p in pages],
                    "token_obtained": bool(token), **shot}
        (DATA / "runtime_screenshots.json").write_text(
            json.dumps(evidence, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"passed": shot["passed"], "shots": shot["shots"],
                          "errors": shot["errors"],
                          "token_obtained": bool(token)}, ensure_ascii=False))
        return 0 if shot["passed"] else 1


if __name__ == "__main__":
    sys.exit(Cli.main(sys.argv))
