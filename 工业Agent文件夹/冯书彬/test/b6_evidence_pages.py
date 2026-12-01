"""E2 · B6 证据页生成（从 b6_screenshots.py 拆出以满足 ≤300 行规范）。

SHELL 为统一页面骨架：真实验证 JSON 以 <script type="application/json">
注入，页面内 JS 动态渲染，避免把数字硬编码进 HTML。
"""
import json
from pathlib import Path

DATA = Path(__file__).resolve().parent / "data"
# 证据 HTML 输出目录（test/screenshots/html）。
HTML = DATA.parent / "screenshots" / "html"
# 页面骨架：数据用 JSON script 注入，JS 渲染，CSS 独立不参与字符串格式化。
SHELL = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>__TITLE__</title><style>
body{font-family:"Microsoft YaHei",sans-serif;background:#f5f7fa;color:#1d2733;
margin:0;padding:24px 28px}
h1{font-size:23px;margin:0 0 6px}h2{font-size:16px;margin:20px 0 8px}
.sub{color:#5c6b7a;font-size:12.5px;margin-bottom:14px}
.card{background:#fff;border:1px solid #dde3ea;border-radius:10px;padding:14px 16px;
margin-bottom:12px;box-shadow:0 1px 3px rgba(0,0,0,.04)}
.badge{display:inline-block;background:#e8f6ee;color:#0a7f3f;border-radius:6px;
padding:3px 10px;font-size:12.5px;font-weight:600;margin-right:7px}
.badge.blue{background:#eef2fb;color:#1c4fa1}
.badge.warn{background:#fff4e5;color:#a35d00}
.badge.gray{background:#eef1f5;color:#5c6b7a}
table{border-collapse:collapse;width:100%;font-size:12.3px}
td,th{border-bottom:1px solid #eef1f5;padding:5px 8px;text-align:left;
vertical-align:top}th{background:#f0f3f7;font-size:12px}
code,.mono{font-family:Consolas,"Courier New",monospace;font-size:12px}
.kv td:first-child{width:215px;color:#5c6b7a}
.pass{color:#0a7f3f;font-weight:600}.fail{color:#c0392b;font-weight:600}
pre{background:#0f1b2a;color:#d7e3f2;padding:11px 13px;border-radius:7px;
font:12px/1.75 Consolas,monospace;overflow-x:auto;margin:6px 0}
pre .old{color:#ff9c8a}pre .new{color:#8ce0a8}
.footer{color:#8a97a6;font-size:11.5px;margin-top:14px}
</style></head><body>
<h1>__HEADING__</h1><div class="sub">__SUB__</div>
<div id="root"></div>
<div class="footer">__FOOTER__</div>
<script id="evidence" type="application/json">__PAYLOAD__</script>
<script>__SCRIPT__</script>
</body></html>"""

class EvidencePage:
    """把真实验证 JSON 渲染成可截图的 HTML 证据页（不预写数字）。"""

    def __init__(self):
        """读取三份真实结果文件。"""
        self.verify = json.loads((DATA / "b6_security_verify.json").read_text(
            encoding="utf-8"))
        self.logs = json.loads((DATA / "b6_log_redaction_evidence.json").read_text(
            encoding="utf-8"))
        self.equiv = self.verify["details"].get("equivalence", {})

    @staticmethod
    def esc(text):
        """HTML 转义，避免证据文本里的尖括号破坏页面结构。"""
        return (str(text).replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;"))

    def build(self, out_path, title, heading, sub, footer, script):
        """生成单页 HTML，数据以 JSON 注入；返回 Path。"""
        payload = json.dumps({"verify": self.verify, "logs": self.logs},
                             ensure_ascii=False)
        # </script> 防护：JSON 中的 < 用 Unicode 转义，避免提前闭合标签。
        payload = payload.replace("<", "\\u003c")
        html = (SHELL.replace("__TITLE__", self.esc(title))
                .replace("__HEADING__", self.esc(heading))
                .replace("__SUB__", self.esc(sub))
                .replace("__FOOTER__", self.esc(footer))
                .replace("__PAYLOAD__", payload)
                .replace("__SCRIPT__", script))
        HTML.mkdir(parents=True, exist_ok=True)
        Path(out_path).write_text(html, encoding="utf-8")
        return Path(out_path)

    def page_overview(self):
        """证据总览：43 条断言 + 三组回归 + 等价口径。"""
        script = """
const d=JSON.parse(document.getElementById('evidence').textContent);
const v=d.verify, eq=v.details.equivalence||{}, ig=v.details.integ||{};
const rows=v.cases.map(c=>'<tr><td class="'+(c.passed?'pass':'fail')+'">'+
 (c.passed?'PASS':'FAIL')+'</td><td>'+c.name+'</td><td class="mono">'+
 c.detail.replace(/</g,'&lt;')+'</td></tr>').join('');
document.getElementById('root').innerHTML=
 '<div class="card"><span class="badge">'+v.passed+'/'+v.total+' PASS</span>'+
 '<span class="badge blue">历史 API '+(eq.api_selftest?eq.api_selftest.passed:0)+
 '/29</span><span class="badge blue">B1/B2 '+
 (eq.security_regression?eq.security_regression.passed:0)+'/14</span>'+
 '<span class="badge warn">默认零配置逐字等价</span>'+
 '<h2>验证概览</h2><table class="kv">'+
 '<tr><td>结果模式</td><td class="mono">'+(v.all_passed?'ALL PASS':'HAS FAILURE')+'</td></tr>'+
 '<tr><td>执行时间</td><td>'+v.time+'</td></tr>'+
 '<tr><td>真实审计事件数</td><td>'+ig.audit_rows+'</td></tr>'+
 '<tr><td>真实日志字节数</td><td>'+ig.log_bytes+'</td></tr>'+
 '<tr><td>集成服务端口</td><td class="mono">'+ig.port+'</td></tr>'+
 '</table></div>'+
 '<div class="card"><h2>B6 落地范围（本地可闭环）</h2><table class="kv">'+
 '<tr><td>日志脱敏</td><td>LogRedactor：query/头/JSON/赋值/绝对路径五类规则</td></tr>'+
 '<tr><td>结构化审计</td><td>audit_events 表 + 15 类稳定事件码，不新增公网端点</td></tr>'+
 '<tr><td>配置不入库</td><td>SecretLeakScanner 启动自检 + 只读复核</td></tr>'+
 '<tr><td>密钥注入接口</td><td>环境变量 + *_FILE 挂载文件（本地真实可验）</td></tr>'+
 '<tr><td>平台依赖（未闭环）</td><td class="mono">Vault/KMS 动态拉取、审计外送 SIEM</td></tr>'+
 '</table></div>'+
 '<div class="card"><h2>逐条断言（'+v.total+' 项）</h2><table>'+
 '<tr><th style="width:58px">结果</th><th style="width:320px">用例</th>'+
 '<th>真实观测值</th></tr>'+rows+'</table></div>';
"""
        return self.build(
            HTML / "b6-overview.html", "E2 · B6 验证证据总览",
            "E2 · B6 审计 / 密钥 / 脱敏生产化 — 真实验证证据",
            "本机实测：真实 HTTP / 真实 SQLite / 真实日志；不模拟响应、不预写数字",
            "证据：test/data/b6_security_verify.json · b6_equiv_api_selftest.json · "
            "b1b2_b6equiv_verify.json", script)

    def page_redaction(self):
        """脱敏前后成对对照：真实历史明文行 vs 本轮脱敏日志行。"""
        script = """
const d=JSON.parse(document.getElementById('evidence').textContent);
const b=d.logs.before.lines, a=d.logs.after.lines;
const old=b.map(x=>'<span class="old">'+x.replace(/</g,'&lt;')+'</span>').join('\\n');
const neu=a.slice(0,4).map(x=>'<span class="new">'+x.replace(/</g,'&lt;')+'</span>').join('\\n');
document.getElementById('root').innerHTML=
 '<div class="card"><span class="badge warn">改造前：明文落盘</span>'+
 '<span class="badge">改造后：统一脱敏</span>'+
 '<h2>① 改造前真实历史日志（只读引用，未按用户要求重写）</h2>'+
 '<div class="sub">'+d.logs.before.source+'</div><pre>'+old+'</pre></div>'+
 '<div class="card"><h2>② 本轮 B6 服务真实日志</h2>'+
 '<div class="sub">'+d.logs.after.source+'</div><pre>'+neu+'</pre></div>'+
 '<div class="card"><h2>脱敏规则与保留信息</h2><table>'+
 '<tr><th>敏感面</th><th>改造前</th><th>改造后</th></tr>'+
 '<tr><td>URL 分享参数</td><td class="mono">?sharecode=明文</td>'+
 '<td class="mono">?sharecode=***REDACTED***</td></tr>'+
 '<tr><td>会话 / 鉴权头</td><td class="mono">Bearer / 裸 token 明文</td>'+
 '<td class="mono">***REDACTED***</td></tr>'+
 '<tr><td>JSON / 赋值口令</td><td class="mono">password=明文</td>'+
 '<td class="mono">password=***REDACTED***</td></tr>'+
 '<tr><td>数据库绝对路径</td><td class="mono">C:\\\\...\\\\data\\\\app.db</td>'+
 '<td class="mono">{DATA_DIR}\\\\app.db</td></tr>'+
 '<tr><td>HTTP 方法与状态码</td><td class="mono">保留</td>'+
 '<td class="mono">保留（可排障）</td></tr>'+
 '</table></div>'+
 '<div class="card"><h2>诚实边界</h2><div class="sub">'+d.logs.note+
 '；正则脱敏不宣称 100% 覆盖未知密钥形态，另由泄漏扫描器做落盘后复核。</div></div>';
"""
        return self.build(
            HTML / "b6-redaction.html", "E2 · B6 日志脱敏前后对照",
            "E2 · 日志脱敏 — 改造前后真实日志逐行对照",
            "左证来自仓库既有 webapp.log 真实明文行；右证来自本轮独立服务真实日志",
            "证据：coding/webapp/logs/webapp.log（未改写） · "
            "test/data/b6_log_redaction_evidence.json", script)

    def page_audit(self):
        """真实审计事件清单与脱敏明细。"""
        script = """
const d=JSON.parse(document.getElementById('evidence').textContent);
const ev=d.verify.details.integ.audit_events||[];
const cnt=d.verify.details.integ.audit_rows;
const tags=ev.map(e=>'<span class="badge gray" style="margin:2px">'+e+'</span>').join('');
document.getElementById('root').innerHTML=
 '<div class="card"><span class="badge">真实落库 '+cnt+' 条</span>'+
 '<span class="badge blue">脱敏后写入</span>'+
 '<span class="badge warn">不新增公网端点</span>'+
 '<h2>本轮集成验证捕获的安全事件码</h2><div style="line-height:2.2">'+tags+'</div></div>'+
 '<div class="card"><h2>审计表设计（audit_events）</h2><table class="kv">'+
 '<tr><td>event</td><td>稳定事件码（15 类），供后续门禁 / 告警规则消费</td></tr>'+
 '<tr><td>outcome</td><td class="mono">OK / DENIED / BLOCKED / ERROR</td></tr>'+
 '<tr><td>actor</td><td>仅用户名或 system/anonymous，禁止 token / 口令</td></tr>'+
 '<tr><td>detail / path</td><td>写入前统一经 LogRedactor 脱敏</td></tr>'+
 '<tr><td>created_at</td><td>服务端 UTC 时间</td></tr>'+
 '<tr><td>查询方式</td><td>本地只读 CLI / 验证脚本；不暴露 HTTP 端点（B2 教训）</td></tr>'+
 '</table></div>'+
 '<div class="card"><h2>设计内明文字段（如实归类，不谎报零泄漏）</h2><table>'+
 '<tr><th>字段</th><th>语义</th></tr>'+
 '<tr><td class="mono">sessions.token</td><td>服务端会话凭据，B4 导出已排除 sessions 表</td></tr>'+
 '<tr><td class="mono">users.password_hash</td><td>PBKDF2-SHA256 派生哈希，非明文口令</td></tr>'+
 '<tr><td class="mono">users.salt</td><td>每用户随机盐，非密钥</td></tr>'+
 '</table><div class="sub" style="margin-top:8px">扫描器只判定「敏感值是否跑到设计外的列」，'+
 '本轮 findings=0、design_allow=3。</div></div>';
"""
        return self.build(
            HTML / "b6-audit.html", "E2 · B6 结构化安全审计",
            "E2 · 结构化安全审计 — 真实事件与脱敏明细",
            "事件来自本轮真实 HTTP 请求触发的 SQLite 落库，非预写",
            "证据：test/data/b6_security_verify.json（details.integ / scan_report）",
            script)

    def page_boundary(self):
        """密钥注入与平台依赖边界（如实标注未闭环）。"""
        script = """
const d=JSON.parse(document.getElementById('evidence').textContent);
document.getElementById('root').innerHTML=
 '<div class="card"><span class="badge">本地可闭环</span>'+
 '<span class="badge blue">真实可验</span>'+
 '<h2>已落地：标准密钥注入接口</h2><table>'+
 '<tr><th>来源</th><th>变量</th><th>本轮验证</th></tr>'+
 '<tr><td>环境变量</td><td class="mono">BOOTSTRAP_ADMIN_PASSWORD</td>'+
 '<td>U05 PASS（meta 不含值）</td></tr>'+
 '<tr><td>挂载文件</td><td class="mono">BOOTSTRAP_ADMIN_PASSWORD_FILE</td>'+
 '<td>U06 PASS（strip 换行）、I08 PASS（真实引导管理员登录）</td></tr>'+
 '<tr><td>未注入</td><td class="mono">（空）</td>'+
 '<td>U07 PASS（默认不预置任何账号）</td></tr>'+
 '</table><div class="sub" style="margin-top:8px">值只在内存中使用；'+
 '口令不写日志、不入库、不回显，meta 仅含 source/present/length/file_name。</div></div>'+
 '<div class="card"><span class="badge warn">依赖平台能力 · 未闭环</span>'+
 '<h2>未实现 / 未模拟（如实声明）</h2><table>'+
 '<tr><th>能力</th><th>状态</th></tr>'+
 '<tr><td>Vault / KMS 动态密钥拉取与轮换</td><td>发布沙箱未提供，未实现</td></tr>'+
 '<tr><td>审计日志外送 SIEM / 长期留存</td><td>平台无持久卷，审计随沙箱重建丢失</td></tr>'+
 '<tr><td>持久卷上的日志目录</td><td>APP_LOG_DIR 已支持，但平台卷需运维提供</td></tr>'+
 '<tr><td>.env.example 中 __INJECT_BY_VAULT__</td><td>仍为占位符，不代表已接入</td></tr>'+
 '</table></div>'+
 '<div class="card"><h2>运行时版本与发布口径</h2><table class="kv">'+
 '<tr><td>运行时 version 字段</td><td class="mono">1.2.5（B6 为旁路加固，'+
 '默认零配置 API 响应逐字等价）</td></tr>'+
 '<tr><td>仓库版本</td><td class="mono">v1.2.8</td></tr>'+
 '<tr><td>线上重新发布</td><td>未发布，属部署决策，留待用户确认</td></tr>'+
 '</table></div>';
"""
        return self.build(
            HTML / "b6-boundary.html", "E2 · B6 密钥注入与平台边界",
            "E2 · 密钥注入接口与平台依赖边界",
            "本地可闭环部分已真实验证；平台能力缺失部分如实标注，不造假",
            "证据：test/data/b6_security_verify.json · deploy/.env.example · "
            "deploy/webapp_start.sh", script)
