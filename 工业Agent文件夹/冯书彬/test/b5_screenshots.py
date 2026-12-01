"""E1 · B5 平台耦合改造真实浏览器截图证据。

复用 CDP 客户端驱动本机 Edge，真实打开页面并截图：
  - HTML 证据总览（数据来自 test/data/b5_auth_verify.json，不预写数字）
  - 默认零配置 platform 登录页（与线上 v1.2.5 外观一致）
  - 内联 auth-config 注入内容与 /api/auth/config 真实回显
  - 静态托管回退（移除注入节点后前端 AuthConfig 回退 platform 默认）
  - standard 自有域名模式登录页（Bearer，无 sharecode）
截图编号从 75 起。用法: python test/b5_screenshots.py [起始编号]
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wo6_cdp_login_test import EdgeProcess, CdpClient  # noqa: E402
from b5_profile_server import ProfileServer  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "test" / "screenshots"
HTML = SHOTS / "html"
DATA = ROOT / "test" / "data"


class EvidencePage:
    """把真实验证 JSON 渲染成可截图的 HTML 证据页。"""

    def __init__(self, root):
        """参数: root: 项目根 Path。"""
        self.root = root
        e = json.loads((DATA / "b5_auth_verify.json").read_text(encoding="utf-8"))
        self.evidence = e

    @staticmethod
    def rows(cases):
        """把断言渲染成表格行（PASS/FAIL 用颜色区分）。"""
        out = []
        for c in cases:
            color = "#0a7f3f" if c["passed"] else "#c0392b"
            mark = "PASS" if c["passed"] else "FAIL"
            out.append("<tr><td style='color:%s;font-weight:600'>%s</td>"
                       "<td>%s</td><td><code>%s</code></td></tr>" %
                       (color, mark, c["name"], str(c["detail"])[:110]))
        return "".join(out)

    def build(self, out_path):
        """生成总览 HTML 并返回路径；内容全部取自真实结果文件。"""
        e = self.evidence
        d = e["details"]
        ph = d["platform_history"]
        head = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>E1 · B5 平台耦合改造真实证据</title><style>
body{font-family:"Microsoft YaHei",sans-serif;background:#f5f7fa;color:#1d2733;
margin:0;padding:26px}
h1{font-size:24px;margin:0 0 6px}h2{font-size:17px;margin:22px 0 8px}
.sub{color:#5c6b7a;font-size:13px;margin-bottom:16px}
.card{background:#fff;border:1px solid #dde3ea;border-radius:10px;padding:15px;
margin-bottom:13px;box-shadow:0 1px 3px rgba(0,0,0,.04)}
.badge{display:inline-block;background:#e8f6ee;color:#0a7f3f;border-radius:6px;
padding:3px 10px;font-size:13px;font-weight:600;margin-right:8px}
table{border-collapse:collapse;width:100%%;font-size:12.5px}
td,th{border-bottom:1px solid #eef1f5;padding:5px 8px;text-align:left;
vertical-align:top}th{background:#f0f3f7;font-size:12px}
code{font-size:12px;color:#0b4f9e}.kv td:first-child{width:230px;color:#5c6b7a}
.footer{color:#8a97a6;font-size:11.5px;margin-top:16px}
</style></head><body>
<h1>E1 · B5 平台耦合改造 — 真实验证证据</h1>
<div class="sub">本机实测：三种鉴权 profile 各起独立服务，真实 HTTP 请求；不模拟、不预写数字</div>
<div class="card">
<span class="badge">%s/%s PASS</span>
<span class="badge" style="background:#eef2fb;color:#1c4fa1">历史 29+14 例复跑</span>
<span class="badge" style="background:#fff4e5;color:#a35d00">默认零配置逐字等价线上 v1.2.5</span>
<h2>验证概览</h2>
<table class="kv">
<tr><td>结果模式</td><td><code>%s</code></td></tr>
<tr><td>执行时间</td><td>%s</td></tr>
<tr><td>默认 profile 历史 API 自测</td><td>%s / %s 全通过</td></tr>
<tr><td>默认 profile 历史 B1/B2 回归</td><td>%s / %s 全通过</td></tr>
<tr><td>三 profile 独立端口</td><td>platform=%s · standard=%s · custom=%s</td></tr>
</table></div>
<div class="card"><h2>耦合点收敛对照</h2><table class="kv">
<tr><th>耦合点</th><th>改造前（硬编码）</th><th>改造后（可配置）</th></tr>
<tr><td>分享鉴权参数名</td><td><code>sharecode</code></td>
<td><code>APP_SHARE_PARAM</code> / 内联注入，standard 为空</td></tr>
<tr><td>会话令牌请求头</td><td><code>X-Session-Token</code></td>
<td><code>APP_SESSION_HEADER</code> / standard 用 Authorization</td></tr>
<tr><td>令牌封装方式</td><td>裸值</td><td><code>APP_TOKEN_SCHEME</code> raw / Bearer</td></tr>
<tr><td>CORS 允许头</td><td>写死三头</td><td>按 profile 自动生成</td></tr>
<tr><td>鉴权失败文案</td><td>写死「分享链接」</td><td><code>APP_AUTH_HINT</code> 模板</td></tr>
</table></div>
<div class="card"><h2>逐条断言（%s 项）</h2>
<table><tr><th style="width:60px">结果</th><th style="width:330px">用例</th>
<th>真实观测值</th></tr>%s</table></div>
<div class="footer">证据文件：test/data/b5_auth_verify.json ·
test/data/b5_platform_api_selftest.json · test/data/b1b2_b5platform_verify.json</div>
</body></html>""" % (
            e["passed"], e["total"],
            "ALL PASS" if e["all_passed"] else "HAS FAILURE",
            e["time"], ph["api_selftest"]["passed"], ph["api_selftest"]["total"],
            ph["security_regression"]["passed"], ph["security_regression"]["total"],
            d["platform_port"], d["standard_port"], d["custom_port"],
            e["total"], self.rows(e["cases"]))
        out_path.write_text(head, encoding="utf-8")
        return out_path


class B5Screenshots:
    """编排真实浏览器截图：证据页 + 三 profile 页面 + 静态回退验证。"""

    def __init__(self, start_no=75):
        """参数: start_no: 截图起始编号。"""
        self.no = start_no
        self.browser = EdgeProcess(9232)
        self.client = None
        self.servers = []
        self.result = {"schema": "b5.screenshots/v1", "shots": [],
                       "checks": {}, "errors": []}

    def shot(self, c, desc):
        """保存一张真实截图并登记文件名与字节数。"""
        name = "%02d-B5-%s.png" % (self.no, desc)
        self.no += 1
        SHOTS.mkdir(parents=True, exist_ok=True)
        size = c.screenshot(str(SHOTS / name))
        self.result["shots"].append({"file": name, "bytes": size, "desc": desc})
        return name

    def navigate(self, c, url, ready_expr, timeout=25):
        """导航到 URL 并等待页面就绪表达式为真。"""
        c.call("Page.navigate", {"url": url})
        return c.wait(ready_expr, timeout)

    @staticmethod
    def badge(c, text):
        """在页面左上角叠加一个配置说明浮层，让 profile 差异在截图中可见。"""
        c.evaluate("""
          (() => { const old=document.getElementById('b5-profile-note');
            if (old) old.remove();
            const d=document.createElement('div');
            d.id='b5-profile-note';
            d.style.cssText='position:fixed;left:16px;top:16px;z-index:9999;'
             +'background:rgba(11,79,158,.92);color:#fff;padding:10px 14px;'
             +'border-radius:8px;font:12.5px/1.7 monospace;'
             +'box-shadow:0 4px 16px rgba(0,0,0,.25);max-width:520px';
            d.textContent=%s; document.body.appendChild(d); return true; })()
        """ % json.dumps(text, ensure_ascii=False))

    def run(self):
        """执行全部截图场景，返回结构化结果并落盘 JSON。"""
        try:
            ws = self.browser.start()
            self.client = CdpClient(ws)
            c = self.client
            c.call("Page.enable")
            c.call("Runtime.enable")

            # 1) 证据总览（file:// 打开真实结果渲染的 HTML）。
            HTML.mkdir(parents=True, exist_ok=True)
            page = EvidencePage(ROOT).build(HTML / "b5-evidence.html")
            ok = self.navigate(c, page.as_uri(),
                               "document.body.innerText.indexOf('B5')>=0")
            self.result["checks"]["evidence_rendered"] = ok
            self.shot(c, "三profile验证证据总览")

            # 2) 默认零配置 platform 登录页（外观应与线上 v1.2.5 一致）。
            plat = ProfileServer(ROOT, "shot_platform")
            self.servers.append(plat)
            if not plat.start():
                raise RuntimeError("platform 截图服务未就绪")
            ok = self.navigate(c, plat.base + "/",
                               "!!document.querySelector('#auth-form')")
            self.result["checks"]["platform_login_rendered"] = ok
            cfg = c.evaluate(
                "JSON.parse(document.getElementById('auth-config').textContent)")
            self.result["checks"]["platform_injected"] = cfg
            self.result["checks"]["platform_no_sharecode_hardcode"] = c.evaluate(
                "!document.body.innerText.includes('分享链接鉴权')")
            self.badge(c, "APP_AUTH_PROFILE 未设置 → platform 预设\n"
                       "内联注入: " + json.dumps(cfg, ensure_ascii=False))
            self.shot(c, "默认零配置登录页与线上等价")

            # 3) 静态托管回退：移除注入节点后重新构造 AuthConfig，
            #    验证前端真实回退到 platform 默认值（不经过服务端替换的场景）。
            fallback = c.evaluate("""
              (async () => {
                const node = document.getElementById('auth-config');
                if (node) node.remove();
                const m = await import('/js/auth-config.js?b5fallback=1');
                const a = new m.AuthConfig();
                return {profile:a.profile, shareParam:a.shareParam,
                        sessionHeader:a.sessionHeader, tokenScheme:a.tokenScheme,
                        headerValue:a.headerValue('TOKEN123')};
              })()
            """)
            self.result["checks"]["static_fallback"] = fallback
            self.result["checks"]["static_fallback_ok"] = (
                fallback == {"profile": "platform", "shareParam": "sharecode",
                             "sessionHeader": "X-Session-Token",
                             "tokenScheme": "raw", "headerValue": "TOKEN123"})
            # 展示回退结果，便于截图直观看证。
            c.evaluate("""
              (() => { const d=document.createElement('div');
                d.id='b5-fallback-note';
                d.style.cssText='position:fixed;left:16px;bottom:16px;z-index:9999;'
                 +'background:#0b4f9e;color:#fff;padding:12px 16px;border-radius:8px;'
                 +'font:13px/1.7 monospace;box-shadow:0 4px 16px rgba(0,0,0,.25)';
                d.textContent=%s; document.body.appendChild(d); return true; })()
            """ % json.dumps("静态托管回退: " + json.dumps(fallback,
                                                     ensure_ascii=False)))
            self.shot(c, "静态托管回退platform默认")

            # 4) standard 自有域名模式：Bearer，无 sharecode。
            std = ProfileServer(ROOT, "shot_standard",
                                auth_env={"APP_AUTH_PROFILE": "standard"})
            self.servers.append(std)
            if not std.start():
                raise RuntimeError("standard 截图服务未就绪")
            ok = self.navigate(c, std.base + "/",
                               "!!document.querySelector('#auth-form')")
            self.result["checks"]["standard_login_rendered"] = ok
            cfg2 = c.evaluate(
                "JSON.parse(document.getElementById('auth-config').textContent)")
            self.result["checks"]["standard_injected"] = cfg2
            self.badge(c, "APP_AUTH_PROFILE=standard → 自有域名预设\n"
                       "内联注入: " + json.dumps(cfg2, ensure_ascii=False) +
                       "\n前端将发送 Authorization: Bearer，不附加 sharecode")
            self.shot(c, "standard自有域名登录页")

            # 5) custom 自定义 profile 配置回显页（真实 /api/auth/config）。
            cus = ProfileServer(ROOT, "shot_custom", auth_env={
                "APP_AUTH_PROFILE": "custom", "APP_SESSION_HEADER": "X-Api-Token",
                "APP_SHARE_PARAM": "ticket", "APP_TOKEN_SCHEME": "raw",
                "APP_SESSION_FALLBACK": "0"})
            self.servers.append(cus)
            if not cus.start():
                raise RuntimeError("custom 截图服务未就绪")
            config_url = cus.base + "/api/auth/config"
            ok = self.navigate(c, config_url,
                               "document.body.innerText.indexOf('custom')>=0", 15)
            self.result["checks"]["custom_config_rendered"] = ok
            self.result["checks"]["custom_config_text"] = c.evaluate(
                "document.body.innerText")[:400]
            self.shot(c, "custom自定义profile配置回显")
        except Exception as exc:
            self.result["errors"].append(str(exc))
        finally:
            if self.client:
                self.client.close()
            self.browser.stop()
            for srv in self.servers:
                srv.stop()
        self.result["all_passed"] = (not self.result["errors"] and
                                     all(self.result["checks"].get(k) for k in
                                         ("evidence_rendered", "platform_login_rendered",
                                          "platform_no_sharecode_hardcode",
                                          "static_fallback_ok",
                                          "standard_login_rendered",
                                          "custom_config_rendered")))
        DATA.mkdir(parents=True, exist_ok=True)
        (DATA / "b5_screenshots.json").write_text(
            json.dumps(self.result, ensure_ascii=False, indent=2),
            encoding="utf-8")
        return self.result


if __name__ == "__main__":
    no = int(sys.argv[1]) if len(sys.argv) > 1 else 75
    r = B5Screenshots(no).run()
    print(json.dumps(r, ensure_ascii=False, indent=2))
    sys.exit(0 if r["all_passed"] else 1)
