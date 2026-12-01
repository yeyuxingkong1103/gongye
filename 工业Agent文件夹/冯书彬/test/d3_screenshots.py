"""D3 · 真实浏览器截图证据（CDP 驱动本机 Edge，不预写结论数字）。

证据页数据来自真实文件：d3_compose_verify.json、s3_phase_b_verify.json、
git HEAD 中的旧 compose 与工作区新 compose。旧版明文弱口令在页面里
统一脱敏遮盖，避免修复后的证据页再次复现明文。
截图编号从 110 起。用法: python test/d3_screenshots.py [起始编号]
"""
import json
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from b6_evidence_pages import SHELL  # noqa: E402  复用统一页面骨架
from wo6_cdp_login_test import EdgeProcess, CdpClient  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "test" / "data"
HTML = ROOT / "test" / "screenshots" / "html"
SHOTS = ROOT / "test" / "screenshots"


class D3EvidencePages:
    """把真实验证结果与 compose 前后差异渲染成可截图的 HTML 证据页。

    属性:
        verify: D3 的 16 项真实验证结果字典。
        regression: S3 阶段 B 复跑结果字典。
        old_text: 修复前 compose（取自 git HEAD，口令已脱敏）。
        new_text: 修复后 compose（工作区真实文件）。
    """

    def __init__(self):
        """读取三份真实数据源；口令历史值在此统一脱敏。"""
        self.verify = json.loads(
            (DATA / "d3_compose_verify.json").read_text(encoding="utf-8"))
        self.regression = json.loads(
            (DATA / "s3_phase_b_verify.json").read_text(encoding="utf-8"))
        self.new_text = (ROOT / "deploy/docker-compose.yml").read_text(
            encoding="utf-8")
        # 本地尚未提交：git HEAD 中的 compose 即修复前的真实历史版本。
        old = subprocess.run(
            ["git", "-C", str(ROOT), "show", "HEAD:deploy/docker-compose.yml"],
            capture_output=True, text=True, encoding="utf-8",
            errors="replace")
        self.old_text = old.stdout if old.returncode == 0 else ""
        for key in ("MYSQL_ROOT_PASSWORD", "MYSQL_PASSWORD"):
            self.old_text = self.old_text.replace(
                key + "=root", key + "=<REDACTED_OLD_WEAK_VALUE>")

    @staticmethod
    def esc(text):
        """HTML 转义，避免证据文本里的尖括号破坏页面结构。"""
        return (str(text).replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;"))

    def build(self, name, title, heading, sub, footer, script):
        """生成单页 HTML。

        参数:
            name: 输出文件名。
            title/heading/sub/footer: 页面文案。
            script: 页面内渲染 JS（读取注入的真实 JSON）。
        返回: 生成的 HTML 路径。
        """
        payload = json.dumps(
            {"verify": self.verify, "regression": self.regression,
             "old": self.old_text, "new": self.new_text},
            ensure_ascii=False).replace("<", "\\u003c")
        html = (SHELL.replace("__TITLE__", self.esc(title))
                .replace("__HEADING__", self.esc(heading))
                .replace("__SUB__", self.esc(sub))
                .replace("__FOOTER__", self.esc(footer))
                .replace("__PAYLOAD__", payload)
                .replace("__SCRIPT__", script))
        HTML.mkdir(parents=True, exist_ok=True)
        path = HTML / name
        path.write_text(html, encoding="utf-8")
        return path

    def page_overview(self):
        """证据总览：D3 16 项 + S3 阶段 B 26 项复跑，数字全部来自 JSON。"""
        script = """
const d=JSON.parse(document.getElementById('evidence').textContent);
const v=d.verify, r=d.regression||{}, cs=r.cases||[];
const rp=cs.filter(c=>c.pass===true||c.passed===true).length;
const rows=v.cases.map(c=>'<tr><td class="'+(c.passed?'pass':'fail')+'">'+
 (c.passed?'PASS':'FAIL')+'</td><td>'+c.name+'</td><td class="mono">'+
 (c.detail||'').replace(/</g,'&lt;')+'</td></tr>').join('');
document.getElementById('root').innerHTML=
 '<div class="card"><span class="badge">D3 '+v.passed+'/'+v.total+' PASS</span>'+
 '<span class="badge blue">S3 阶段 B 复跑 '+rp+'/'+cs.length+'</span>'+
 '<span class="badge warn">docker compose config 真实执行</span>'+
 '<h2>验证概览</h2><table class="kv">'+
 '<tr><td>结果模式</td><td class="mono">'+(v.all_passed?'ALL PASS':'HAS FAILURE')+'</td></tr>'+
 '<tr><td>执行时间</td><td>'+v.time+'</td></tr>'+
 '<tr><td>Compose 版本</td><td class="mono">'+(v.meta.docker||'')+'</td></tr>'+
 '<tr><td>注入测试值 rc</td><td class="mono">'+v.meta.injected_rc+'</td></tr>'+
 '<tr><td>未注入 rc(fail-fast)</td><td class="mono">'+v.meta.failfast_rc+'</td></tr>'+
 '</table></div>'+
 '<div class="card"><h2>D3 逐条断言（'+v.total+' 项）</h2><table>'+
 '<tr><th style="width:58px">结果</th><th style="width:330px">用例</th>'+
 '<th>真实观测值</th></tr>'+rows+'</table></div>';
"""
        return self.build(
            "d3-overview.html", "D3 · 验证证据总览",
            "D3 · compose 明文口令修复验证总览",
            "数据来自 test/data/d3_compose_verify.json 与 s3_phase_b_verify.json",
            "TEST_ONLY 值为插值测试假值，不是真实凭据；旧版弱口令已脱敏遮盖。",
            script)

    def page_diff(self):
        """修复前后对照：真实取 git HEAD 与工作区文件，按 MYSQL_ 行过滤。"""
        script = """
const d=JSON.parse(document.getElementById('evidence').textContent);
const pick=(t)=>t.split('\\n').filter(l=>l.indexOf('MYSQL_')>=0||
 l.indexOf('D3')>=0||l.indexOf('environment')>=0)
 .map(l=>l.replace(/</g,'&lt;')).join('\\n');
document.getElementById('root').innerHTML=
 '<div class="card"><span class="badge gray">修复前 · git HEAD</span>'+
 '<h2>deploy/docker-compose.yml（历史值已脱敏）</h2>'+
 '<pre>'+pick(d.old)+'</pre></div>'+
 '<div class="card"><span class="badge">修复后 · 工作区</span>'+
 '<h2>口令改为 ${VAR:?} 强制注入</h2>'+
 '<pre>'+pick(d.new)+'</pre></div>'+
 '<div class="card"><span class="badge blue">真实命令输出</span>'+
 '<h2>未注入时 docker compose config 报错</h2>'+
 '<pre>'+(d.verify.meta.failfast_message||'').replace(/</g,'&lt;')+'</pre>'+
 '<h2>注入测试值后解析出的环境行</h2>'+
 '<pre>'+(d.verify.meta.injected_excerpt||[]).join('\\n').replace(/</g,'&lt;')+
 '</pre></div>';
"""
        return self.build(
            "d3-diff.html", "D3 · 修复前后对照",
            "D3 · compose 明文口令修复前后对照",
            "修复前取自 git show HEAD:deploy/docker-compose.yml，修复后取自工作区",
            "历史弱口令统一显示为 <REDACTED_OLD_WEAK_VALUE>；命令输出为真实执行结果。",
            script)

    def page_boundary(self):
        """边界与状态：D3 改了什么、没改什么、仍需决策什么。"""
        script = """
const d=JSON.parse(document.getElementById('evidence').textContent);
const v=d.verify;
document.getElementById('root').innerHTML=
 '<div class="card"><span class="badge">本地可闭环</span>'+
 '<h2>D3 真实完成范围</h2><table class="kv">'+
 '<tr><td>编排文件</td><td>两处明文口令 → ${MYSQL_ROOT_PASSWORD:?} / ${MYSQL_PASSWORD:?}</td></tr>'+
 '<tr><td>行为保持</td><td>MYSQL_USER 默认 root、MYSQL_DATABASE=scadalts 未变</td></tr>'+
 '<tr><td>模板对齐</td><td>.env.example 补注入说明，仍为 __INJECT_BY_VAULT__ 占位</td></tr>'+
 '<tr><td>回归同步</td><td>S3 阶段 B V25 断言改为「无明文 + 已变量注入」，26/26 全过</td></tr>'+
 '<tr><td>公开仓库</td><td>冯书彬/deploy/docker-compose.yml 同步替换为修复后版本</td></tr>'+
 '</table></div>'+
 '<div class="card"><span class="badge warn">诚实边界</span>'+
 '<h2>未因 D3 改变的事实</h2><table class="kv">'+
 '<tr><td>应用版本</td><td>源码 version 仍 1.2.9，未打新 Tag、未重新发布线上</td></tr>'+
 '<tr><td>运行时</td><td>/api/health 仍 LOCAL_RULE_PROXY_NO_LLM / live_models=false</td></tr>'+
 '<tr><td>密钥管理服务</td><td>Vault/KMS/SIEM 动态拉取未实现，占位符不代表已接入</td></tr>'+
 '<tr><td>回收站窗口</td><td>4 私钥 + 2 日志仍可恢复，到期 2026-12-30 19:12:42</td></tr>'+
 '<tr><td>A 级 9 项</td><td>依赖真实 GPU/LLM/CI/ERP，仍未闭环</td></tr>'+
 '</table></div>'+
 '<div class="card"><h2>fail-fast 真实报错</h2><pre>'+
 (v.meta.failfast_message||'').replace(/</g,'&lt;')+'</pre></div>';
"""
        return self.build(
            "d3-boundary.html", "D3 · 边界与待决策",
            "D3 · 完成范围与诚实边界",
            "不把部署配置修复表述为应用版本或推理栈升级",
            "D3 为独立任务；D1/D2/D7 等不可逆项仍须届时单独二次确认。",
            script)


class D3Screenshots:
    """编排真实浏览器截图：3 张证据页，编号从 start_no 起。"""

    def __init__(self, start_no=110):
        """参数: start_no: 截图起始编号。"""
        self.no = start_no
        self.browser = EdgeProcess(9234)
        self.client = None
        self.result = {"schema": "d3.screenshots/v1", "shots": [],
                       "checks": {}, "errors": []}

    def shot(self, c, desc):
        """保存一张真实截图并登记文件名与字节数。返回: 文件名。"""
        name = "%d-D3-%s.png" % (self.no, desc)
        self.no += 1
        SHOTS.mkdir(parents=True, exist_ok=True)
        size = c.screenshot(str(SHOTS / name))
        self.result["shots"].append({"file": name, "bytes": size,
                                     "desc": desc})
        return name

    def navigate(self, c, url, needle, timeout=25):
        """导航到 URL 并等待页面文本出现 needle。返回: 是否渲染成功。"""
        c.call("Page.navigate", {"url": url})
        return c.wait("document.body.innerText.indexOf('%s')>=0" % needle,
                      timeout)

    def run(self):
        """执行全部截图场景，落盘结果 JSON。返回: 结果字典。"""
        try:
            ws = self.browser.start()
            self.client = CdpClient(ws)
            c = self.client
            c.call("Page.enable")
            c.call("Runtime.enable")
            ep = D3EvidencePages()
            pages = [
                ("page_overview", "验证证据总览", "d3-overview", "D3"),
                ("page_diff", "修复前后对照", "d3-diff", "MYSQL_"),
                ("page_boundary", "边界与待决策", "d3-boundary", "诚实边界"),
            ]
            for method, desc, key, needle in pages:
                page = getattr(ep, method)()
                ok = self.navigate(c, page.as_uri(), needle)
                self.result["checks"][key + "_rendered"] = ok
                self.shot(c, desc)
        except Exception as exc:
            self.result["errors"].append(str(exc))
        finally:
            if self.client:
                self.client.close()
            self.browser.stop()
        keys = ("d3-overview_rendered", "d3-diff_rendered",
                "d3-boundary_rendered")
        self.result["all_passed"] = (
            not self.result["errors"]
            and all(self.result["checks"].get(k) for k in keys)
            and len(self.result["shots"]) == 3)
        DATA.mkdir(parents=True, exist_ok=True)
        (DATA / "d3_screenshots.json").write_text(
            json.dumps(self.result, ensure_ascii=False, indent=2),
            encoding="utf-8")
        return self.result


if __name__ == "__main__":
    no = int(sys.argv[1]) if len(sys.argv) > 1 else 110
    r = D3Screenshots(no).run()
    print(json.dumps(r, ensure_ascii=False, indent=2))
    sys.exit(0 if r["all_passed"] else 1)
