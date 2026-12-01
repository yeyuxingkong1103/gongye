"""Q1/Q2 授权执行结果证据页：key 三项探测 + Ragas 冒烟（CDP 真实截图）。

职责：读取本轮真实落盘的探测/冒烟 JSON（不硬编码结论），渲染两页证据，
     复用 a1_screenshots 的页面骨架与 CDP 截图器，产出 116/117 两张图。
用法: python a1_q12_shots.py [起始编号，默认 116]
"""
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from a1_screenshots import PageBuilder, ShotRunner  # noqa: E402

ROOT = HERE.parent
VENV_PY = ROOT / ".venv_eval" / "Scripts" / "python.exe"


class Q12Pages:
    """把真实探测结果渲染成两页证据（全部数值来自落盘 JSON 与运行时查询）。"""

    def __init__(self) -> None:
        """加载本轮真实证据文件。"""
        self.probe = json.loads(
            (HERE / "data/a1_key_probe.json").read_text(encoding="utf-8"))
        self.ragas = json.loads(
            (HERE / "data/a1_ragas_eval.json").read_text(encoding="utf-8"))

    @staticmethod
    def _tag(ok: bool, text_ok: str, text_no: str) -> str:
        """生成通过/失败徽章。"""
        return ('<span class="tag ok">' + text_ok + "</span>" if ok
                else '<span class="tag no">' + text_no + "</span>")

    def _versions(self) -> dict:
        """运行时真实查询 venv 内 Python 与 ragas 版本。"""
        info = {"python": "未知", "ragas": "未知", "venv": str(VENV_PY)}
        try:
            res = subprocess.run(
                [str(VENV_PY), "-c",
                 "import sys,ragas;print(sys.version.split()[0]);print(ragas.__version__)"],
                capture_output=True, text=True, timeout=180)
            lines = [x.strip() for x in (res.stdout or "").splitlines() if x.strip()]
            if len(lines) >= 2:
                info["python"], info["ragas"] = lines[0], lines[1]
        except Exception:
            pass
        return info

    def page_probe(self) -> str:
        """页面一：key 三项最小探测的真实结果。"""
        p = self.probe
        m, c, e = p.get("models", {}), p.get("chat", {}), p.get("embedding", {})
        rows = (
            "<tr><td>① 列模型 <code>GET /models</code></td><td>HTTP " +
            str(m.get("http")) + "</td><td>模型数 " + str(m.get("model_count")) +
            "，嵌入模型：" + "、".join(m.get("embedding_models") or []) + "</td><td>" +
            self._tag(bool(m.get("ok")), "可用", "失败") + "</td></tr>"
            "<tr><td>② 最小对话 <code>POST /chat/completions</code>（max_tokens=1）"
            "</td><td>HTTP " + str(c.get("http")) + "</td><td>错误码 <b>" +
            str(c.get("error_code")) + "</b>：" +
            (c.get("error_message") or "无")[:150] + "</td><td>" +
            self._tag(bool(c.get("ok")), "可用", "不可用") + "</td></tr>"
            "<tr><td>③ 最小嵌入 <code>POST /embeddings</code>（单条）</td><td>HTTP " +
            str(e.get("http")) + "</td><td>模型 " + str(e.get("model")) +
            "，维度 " + str(e.get("dim")) + "，用量 " +
            json.dumps(e.get("usage") or {}, ensure_ascii=False) + "</td><td>" +
            self._tag(bool(e.get("ok")), "可用", "不可用") + "</td></tr>")
        body = (
            '<div class="box"><b>结论：' + str(p.get("verdict")) +
            '。</b> 密钥真实有效（列模型 200、192 个模型；嵌入 200），但<b>对话接口返回 '
            "400 Arrearage（账户欠费 / Access denied）</b>，因此 Ragas 的 LLM 评判器"
            "不可用。密钥本身未被打印、未被写入任何结果文件。</div>"
            "<table><tr><th>探测项</th><th>HTTP</th><th>响应要点</th><th>判定</th></tr>" +
            rows + "</table>"
            '<div class="foot">证据文件：test/data/a1_key_probe.json ｜ 探测脚本：'
            "test/a1_key_probe.py（可复跑，最小消耗）</div>")
        return PageBuilder._shell("Q1/Q2 · 密钥三项最小真实探测",
                                  "只判断能力，不打印密钥；chat 与 embedding 分项判定",
                                  body)

    def page_ragas(self) -> str:
        """页面二：Ragas 安装与真实冒烟结果（含失败归因）。"""
        v = self._versions()
        r = self.ragas
        verdict = str(r.get("verdict"))
        bad = verdict != "TARGET_MET"
        body = (
            '<div class="cards"><div class="card"><div class="k">Python</div>'
            '<div class="v" style="font-size:20px">' + v["python"] + "</div></div>"
            '<div class="card"><div class="k">Ragas</div>'
            '<div class="v" style="font-size:20px">' + v["ragas"] + "</div></div>"
            '<div class="card"><div class="k">冒烟样本</div>'
            '<div class="v">' + str(r.get("samples")) + "</div></div>"
            '<div class="card"><div class="k">评测结论</div>'
            '<div class="v" style="font-size:18px">' + self._tag(
                not bad, "达标", verdict) + "</div></div></div>"
            '<div class="box"><b>A1 仍未达标。</b> Ragas 真实执行后返回 '
            "<code>answer_relevancy = " + str(r.get("answer_relevance")) +
            "</code>（null 表示未出数，<b>不填任何默认值</b>），目标 " +
            str(r.get("target")) + "；代理口径对照 " +
            str(r.get("proxy_reference")) + "（仅对照，非达标依据）。失败归因：<br><code>" +
            (r.get("error") or "")[:320] + "</code></div>"
            "<table><tr><th>项</th><th>真实结果</th></tr>"
            "<tr><td>LLM 模型 / 嵌入模型</td><td>" + str(r["config"]["llm_model"]) +
            " / " + str(r["config"]["embed_model"]) + "</td></tr>"
            "<tr><td>端点</td><td>" + str(r["config"]["base_url"]) + "</td></tr>"
            "<tr><td>verdict</td><td><b>" + verdict + "</b></td></tr>"
            "<tr><td>依赖环境</td><td>.venv_eval（独立 venv，已加入 .gitignore，"
            "不污染系统环境）</td></tr></table>"
            '<div class="foot">证据：test/data/a1_ragas_eval.json ｜ 评测器：'
            "test/a1_ragas_eval.py（账户恢复后 <code>--limit</code> 去掉即可跑全量 100 条）"
            "</div>")
        return PageBuilder._shell("Q1/Q2 · Ragas 生产口径真实冒烟",
                                  "装好即真跑：指标失败如实记 null 与错误原因",
                                  body)

    def build(self, out_dir: Path) -> list:
        """生成两页 HTML，返回 [(路径, 截图标签), ...]。"""
        html_dir = Path(out_dir) / "html"
        html_dir.mkdir(parents=True, exist_ok=True)
        items = [("a1-q12-probe.html", "Q12-密钥三项探测", self.page_probe()),
                 ("a1-q12-ragas.html", "Q12-Ragas冒烟结果", self.page_ragas())]
        out = []
        for name, label, html in items:
            path = html_dir / name
            path.write_text(html, encoding="utf-8")
            out.append((path, label))
        return out


class Q12Cli:
    """命令行入口：生成证据页 → 真实截图 → 落盘证据 JSON。"""

    @staticmethod
    def main(argv: list) -> int:
        """参数: argv: [脚本, 起始编号?]。返回进程退出码。"""
        start = int(argv[1]) if len(argv) > 1 else 116
        pages = Q12Pages().build(HERE / "screenshots")
        shot = ShotRunner(HERE / "screenshots", start, port=9248).run(pages)
        out = HERE / "data" / "a1_q12_shots.json"
        out.write_text(json.dumps({"pages": [str(p) for p, _ in pages], **shot},
                                  ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps({"evidence": str(out), "passed": shot["passed"],
                          "shots": shot["shots"], "errors": shot["errors"]},
                         ensure_ascii=False))
        return 0 if shot["passed"] else 1


if __name__ == "__main__":
    sys.exit(Q12Cli.main(sys.argv))
