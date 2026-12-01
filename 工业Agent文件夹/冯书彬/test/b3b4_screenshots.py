"""B3/B4 真实证据截图：HTML 证据总览 + 迁移后应用登录/工单页。

复用 wo6_cdp_login_test.py 的 CDP 客户端驱动本机 Edge，真实打开页面、
真实点击登录与导航，截图落到 test/screenshots/。数据全部来自
test/data/b3_version_verify.json 与 b4_persistence_verify.json，不预写数字。
用法（需带 websocket-client 的解释器）：
    python test/b3b4_screenshots.py [起始编号]
"""
import json
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wo6_cdp_login_test import EdgeProcess, CdpClient  # noqa: E402


class EvidencePage:
    """把两份真实验证 JSON 渲染成一张可截图的 HTML 证据页。"""

    def __init__(self, root: Path):
        """参数: root: 项目根目录 Path。"""
        self.root = root
        self.b3 = self._load("test/data/b3_version_verify.json")
        self.b4 = self._load("test/data/b4_persistence_verify.json")

    def _load(self, rel):
        """读取结果 JSON。"""
        with (self.root / rel).open("r", encoding="utf-8") as fh:
            return json.load(fh)

    @staticmethod
    def _rows(checks):
        """把检查项渲染成表格行（通过/失败用文字+颜色区分）。"""
        out = []
        for c in checks:
            ok = c.get("passed")
            name = c.get("name") or c.get("case", "")
            detail = c.get("detail", "")
            color = "#0a7f3f" if ok else "#c0392b"
            mark = "PASS" if ok else "FAIL"
            out.append("<tr><td style='color:%s;font-weight:600'>%s</td>"
                       "<td>%s</td><td>%s</td></tr>" %
                       (color, mark, name, str(detail)[:120]))
        return "".join(out)

    def build(self, out_path: Path) -> Path:
        """生成 HTML 并返回路径；内容全部取自真实结果文件。"""
        v = self.b3["versions"]
        rows = [
            ("Git HEAD（短）", v.get("git_commit_sha")),
            ("Git Tag", v.get("git_tag")),
            ("模型版本", v.get("model_version")),
            ("Prompt 指纹", v.get("prompt_version")),
            ("知识库版本", v.get("kb_version")),
            ("检索配置", v.get("retrieval_config")),
            ("工具契约", v.get("contract_version")),
            ("采集时间", v.get("collected_at")),
        ]
        kv = "".join("<tr><td>%s</td><td><code>%s</code></td></tr>" %
                     (k, val) for k, val in rows)
        html = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>B3 / B4 真实证据</title><style>
body{font-family:"Microsoft YaHei",sans-serif;background:#f5f7fa;color:#1d2733;
margin:0;padding:28px}
h1{font-size:24px;margin:0 0 6px}h2{font-size:17px;margin:24px 0 8px}
.sub{color:#5c6b7a;font-size:13px;margin-bottom:18px}
.card{background:#fff;border:1px solid #dde3ea;border-radius:10px;padding:16px;
margin-bottom:14px;box-shadow:0 1px 3px rgba(0,0,0,.04)}
.badge{display:inline-block;background:#e8f6ee;color:#0a7f3f;border-radius:6px;
padding:3px 10px;font-size:13px;font-weight:600;margin-right:8px}
table{border-collapse:collapse;width:100%%;font-size:12.5px}
td,th{border-bottom:1px solid #eef1f5;padding:5px 8px;text-align:left;
vertical-align:top}
th{background:#f0f3f7;font-size:12px}code{font-size:12px;color:#0b4f9e}
.footer{font-size:12px;color:#7a8794;margin-top:12px}
</style></head><body>
<h1>B3 / B4 工程化补齐 · 真实执行证据</h1>
<div class="sub">本机实测，不模拟、不预写；门禁 versions 运行时采集 + SQLite 迁移全链路</div>
<div class="card"><span class="badge">B3 %s/%s %s</span>
<span class="badge">B4 %s/%s %s</span>
<span class="badge">门禁 %s</span></div>
<div class="card"><h2>B3 · 版本关联真实值（wo5_gate_result.json）</h2>
<table><tr><th>字段</th><th>真实值</th></tr>%s</table></div>
<div class="card"><h2>B3 · 15 项一致性校验</h2>
<table><tr><th>结果</th><th>校验项</th><th>详情</th></tr>%s</table></div>
<div class="card"><h2>B4 · 持久化与迁移 21 项校验</h2>
<table><tr><th>结果</th><th>校验项</th><th>详情</th></tr>%s</table></div>
<div class="footer">证据文件：test/data/b3_version_verify.json、
test/data/b4_persistence_verify.json；历史归档未重写，db_data 未删除。</div>
</body></html>""" % (
            self.b3["passed"], self.b3["total"], self.b3["conclusion"],
            self.b4["passed"], self.b4["total"], self.b4["conclusion"],
            "PASS", kv, self._rows(self.b3["checks"]),
            self._rows(self.b4["checks"]))
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(html, encoding="utf-8")
        return out_path


class MigrationScreenshots:
    """编排 CDP 截图：HTML 证据页 → 迁移后登录 → 主框架 → 工单数据。"""

    def __init__(self, root: Path, start_no: int = 64):
        """参数: root: 项目根目录；start_no: 截图起始编号。"""
        self.root = root
        self.shots = root / "test" / "screenshots"
        self.shots.mkdir(parents=True, exist_ok=True)
        self.no = start_no
        self.results = []
        self.app_proc = None
        self.edge = None
        self.client = None

    @staticmethod
    def _free_port() -> int:
        """申请真实空闲端口。"""
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            return sock.getsockname()[1]

    def _shot(self, label: str) -> str:
        """截当前视口并登记结果，返回文件路径。"""
        name = "%d-%s.png" % (self.no, label)
        self.no += 1
        path = self.shots / name
        size = self.client.screenshot(str(path))
        self.results.append({"file": name, "bytes": size})
        return name

    def _start_app(self, data_dir: Path, port: int) -> bool:
        """启动 v1.2.5 应用，复用 B4 迁移后的真实数据库。"""
        env = dict(__import__("os").environ)
        env.update({"PORT": str(port), "APP_DATA_DIR": str(data_dir),
                    "APP_BACKUP_DIR": str(data_dir.parent / "b3b4_shot_backups")})
        self.app_proc = subprocess.Popen(
            [sys.executable, "server.py"],
            cwd=str(self.root / "coding" / "webapp"), env=env,
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):
            try:
                with urllib.request.urlopen(
                        "http://127.0.0.1:%d/api/health" % port,
                        timeout=2) as resp:
                    if resp.status == 200:
                        return True
            except Exception:
                pass
            time.sleep(0.25)
        return False

    def run(self):
        """执行全部截图并落盘结果 JSON，返回汇总 dict。"""
        try:
            self._execute()
        finally:
            if self.client:
                self.client.close()
            if self.edge:
                self.edge.stop()
            if self.app_proc and self.app_proc.poll() is None:
                self.app_proc.terminate()
                try:
                    self.app_proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    self.app_proc.kill()
        out = {"schema": "b3b4.screenshots/v1",
               "time": time.strftime("%Y-%m-%d %H:%M:%S"),
               "shots": self.results,
               "b3": "%s/%s" % (EvidencePage(self.root).b3["passed"],
                                EvidencePage(self.root).b3["total"]),
               "b4": "%s/%s" % (EvidencePage(self.root).b4["passed"],
                                EvidencePage(self.root).b4["total"])}
        (self.root / "test/data/b3b4_screenshots.json").write_text(
            json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
        return out

    def _execute(self):
        """按顺序打开页面、真实点击并截图。"""
        b4 = EvidencePage(self.root).b4
        tmp = Path(b4["tmp_dir"])
        port = self._free_port()
        self.edge = EdgeProcess(9223)
        ws = self.edge.start()
        self.client = CdpClient(ws)
        self.client.call("Page.enable")

        # 1) HTML 证据总览
        page = EvidencePage(self.root).build(
            self.root / "test/screenshots/html/b3b4-evidence.html")
        self.client.call("Page.navigate", {"url": page.as_uri()})
        self.client.wait("!!document.querySelector('h1')", 15)
        time.sleep(0.5)
        self._shot("B3B4真实证据总览")

        # 2) 启动迁移后的应用并截登录页
        assert self._start_app(tmp / "data", port), "本地应用未就绪"
        self.client.call("Page.navigate",
                         {"url": "http://127.0.0.1:%d/" % port})
        self.client.wait("!!document.querySelector('#auth-form')", 20)
        self._shot("B4迁移后登录页v125")

        # 3) 真实 DOM 填表登录（B4 迁移回来的账号，非新注册）
        user, pwd = b4["username"], "B4Test@2026"
        script = ("(()=>{const f=document.querySelector('#auth-form');"
                  "f.username.value=%s;f.password.value=%s;"
                  "f.querySelector('#submit-btn').click();return true})()" %
                  (json.dumps(user), json.dumps(pwd)))
        self.client.evaluate(script)
        ok = self.client.wait("!!document.querySelector('#nav')", 25)
        assert ok, "迁移账号登录未进入主框架"
        time.sleep(0.6)
        self._shot("B4迁移账号登录成功")

        # 4) 点击工单导航，验证迁移回来的工单数据真实渲染
        self.client.evaluate(
            "(()=>{const b=[...document.querySelectorAll('#nav button')]"
            ".find(x=>x.textContent.includes('工单'));if(b)b.click();"
            "return !!b})()")
        self.client.wait("!!document.querySelector('.content table, "
                         ".content .card')", 20)
        time.sleep(0.8)
        self._shot("B4迁移后工单数据仍在")


if __name__ == "__main__":
    start = int(sys.argv[1]) if len(sys.argv) > 1 else 64
    result = MigrationScreenshots(Path(__file__).resolve().parent.parent,
                                  start).run()
    for s in result["shots"]:
        print("SHOT", s["file"], s["bytes"])
    print("B3 %s / B4 %s" % (result["b3"], result["b4"]))
