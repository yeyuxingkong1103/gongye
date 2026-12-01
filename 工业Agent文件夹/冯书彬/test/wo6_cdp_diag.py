"""工单06 线上登录故障浏览器内诊断工具（v1.2.1 历史排障脚本）。

复用 CDP 客户端，在真实页面上下文中收集 URL / cookie / localStorage，
并逐个实测 /api/* 请求的状态码与响应体，用于定位网关 403 的具体位置。
v1.2.4 B1/B2 修复后说明：LEGACY_DEMO_* 为已下线的历史公开演示账号，
login 探针预期 401；debug_session 探针预期 404。脚本保留作历史证据，
不再作为线上可用性验证入口（改用 b1b2_online_verify.py）。
用法: python wo6_cdp_diag.py <URL> [端口]
"""
import json
import sys
import time
from pathlib import Path

from wo6_cdp_login_test import EdgeProcess, CdpClient, LEGACY_DEMO_USER, LEGACY_DEMO_PASS


class DiagnoseRunner:
    """在真实浏览器里采集环境与接口返回，输出结构化诊断结果。"""

    def __init__(self, url, port=9224):
        """参数: url: 分享链接；port: CDP 调试端口。"""
        self.url = url
        self.browser = EdgeProcess(port)
        self.client = None
        self.report = {"url": url, "page": {}, "probes": {}, "after_login": {}}

    def probe(self, name, expression):
        """执行一段返回 Promise 的 JS 探针，异常时记录错误文本。"""
        try:
            self.report["probes"][name] = self.client.evaluate(expression)
        except Exception as exc:
            self.report["probes"][name] = "PROBE_ERROR: " + repr(exc)

    def run(self):
        """执行诊断全流程，返回报告 dict。"""
        try:
            self.client = CdpClient(self.browser.start())
            c = self.client
            c.call("Page.enable")
            c.call("Runtime.enable")
            c.call("Page.navigate", {"url": self.url})
            c.wait("document.readyState === 'complete'", 25)
            time.sleep(1.5)
            self.report["page"] = {
                "href": c.evaluate("location.href"),
                "search": c.evaluate("location.search"),
                "referrer": c.evaluate("document.referrer"),
                "cookie": c.evaluate("document.cookie"),
                "stored_sharecode": c.evaluate(
                    "localStorage.getItem('industrial_agent_sharecode')"),
                "stored_session": c.evaluate(
                    "localStorage.getItem('industrial_agent_session')"),
            }
            # 逐个探测：同一浏览器上下文里带/不带 sharecode 的差异。
            code = "NOFAOCCA4S"
            self.probe("health_no_code", """
                (async () => { const r = await fetch('/api/health');
                  return {status:r.status, body:(await r.text()).slice(0,120)}; })()""")
            self.probe("health_with_code", """
                (async () => { const r = await fetch('/api/health?sharecode=%s');
                  return {status:r.status, body:(await r.text()).slice(0,120)}; })()""" % code)
            self.probe("login_no_code", """
                (async () => { const r = await fetch('/api/auth/login',
                  {method:'POST',headers:{'Content-Type':'application/json'},
                   body:JSON.stringify({username:%s,password:%s})});
                  return {status:r.status, body:(await r.text()).slice(0,160)}; })()
            """ % (json.dumps(LEGACY_DEMO_USER), json.dumps(LEGACY_DEMO_PASS)))
            self.probe("login_with_code", """
                (async () => { const r = await fetch('/api/auth/login?sharecode=%s',
                  {method:'POST',headers:{'Content-Type':'application/json'},
                   body:JSON.stringify({username:%s,password:%s})});
                  const d = await r.json();
                  window.__tk = d.data && d.data.token;
                  return {status:r.status, ok:d.ok, has_token:!!window.__tk}; })()
            """ % (code, json.dumps(LEGACY_DEMO_USER), json.dumps(LEGACY_DEMO_PASS)))
            # 完全模拟 ApiClient 的 GET：带 Content-Type 与 Authorization。
            self.probe("me_real_client", """
                (async () => { const r = await fetch('/api/auth/me?sharecode=%s',
                  {headers:{'Content-Type':'application/json',
                            'Authorization':'Bearer '+window.__tk}});
                  return {status:r.status, body:(await r.text()).slice(0,160)}; })()
            """ % code)
            self.probe("me_plain_no_header", """
                (async () => { const r = await fetch('/api/auth/me?sharecode=%s');
                  return {status:r.status, body:(await r.text()).slice(0,160)}; })()
            """ % code)
            self.probe("me_custom_header", """
                (async () => { const r = await fetch('/api/auth/me?sharecode=%s',
                  {headers:{'X-Session-Token':window.__tk}});
                  return {status:r.status, body:(await r.text()).slice(0,160)}; })()
            """ % code)
            self.probe("me_auth_no_code", """
                (async () => { const r = await fetch('/api/auth/me',
                  {headers:{'Authorization':'Bearer '+window.__tk}});
                  return {status:r.status, body:(await r.text()).slice(0,160)}; })()
            """)
            # 历史只读诊断端点：B2 修复后默认下线，预期 404（无信息泄露）。
            self.probe("debug_session", """
                (async () => { const r = await fetch(
                  '/api/debug/session?sharecode=%s&token='+encodeURIComponent(window.__tk));
                  return await r.json(); })()
            """ % code)
            # 真实点击登录，随后抓取 toast 与会话状态。
            c.evaluate("""
                (() => { const f = document.querySelector('#auth-form');
                  if (!f) return false;
                  f.username.value = %s; f.password.value = %s;
                  f.querySelector('#submit-btn').click(); return true; })()
            """ % (json.dumps(LEGACY_DEMO_USER), json.dumps(LEGACY_DEMO_PASS)))
            time.sleep(2.5)
            self.report["after_login"] = {
                "shell": c.evaluate("!!document.querySelector('.layout')"),
                "toast": c.evaluate(
                    "(document.querySelector('.toast')||{}).textContent || ''"),
                "session": c.evaluate(
                    "localStorage.getItem('industrial_agent_session')"),
                "body_tail": c.evaluate("document.body.innerText.slice(-220)"),
            }
        except Exception as exc:
            self.report["error"] = repr(exc)
        finally:
            if self.client:
                self.client.close()
            self.browser.stop()
        return self.report


class Cli:
    """命令行封装：执行诊断并把报告写入 test/data。"""

    @staticmethod
    def main(argv):
        """参数: argv: [脚本, URL, 可选端口]；返回退出码。"""
        report = DiagnoseRunner(argv[1], int(argv[2]) if len(argv) > 2 else 9224).run()
        out = Path(argv[0]).parent / "data" / "wo6_cdp_diag.json"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(report, ensure_ascii=False, indent=2),
                       encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False))
        return 0


if __name__ == "__main__":
    sys.exit(Cli.main(sys.argv))
