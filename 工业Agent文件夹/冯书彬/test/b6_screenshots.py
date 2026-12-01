"""E2 · B6 真实浏览器截图证据（CDP 驱动本机 Edge，不预写数字）。

证据页生成拆至 b6_evidence_pages.py 以保证单文件 ≤300 行。
截图编号从 80 起。用法: python test/b6_screenshots.py [起始编号]
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wo6_cdp_login_test import EdgeProcess, CdpClient  # noqa: E402
from b6_security_server import B6Server  # noqa: E402
from b6_evidence_pages import EvidencePage  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "test" / "screenshots"
DATA = ROOT / "test" / "data"


class B6Screenshots:
    """编排真实浏览器截图：4 张证据页 + 1 张真实应用登录页。"""

    def __init__(self, start_no=80):
        """参数: start_no: 截图起始编号。"""
        self.no = start_no
        self.browser = EdgeProcess(9233)
        self.client = None
        self.servers = []
        self.result = {"schema": "b6.screenshots/v1", "shots": [],
                       "checks": {}, "errors": []}

    def shot(self, c, desc):
        """保存一张真实截图并登记文件名与字节数。"""
        name = "%02d-B6-%s.png" % (self.no, desc)
        self.no += 1
        SHOTS.mkdir(parents=True, exist_ok=True)
        size = c.screenshot(str(SHOTS / name))
        self.result["shots"].append({"file": name, "bytes": size, "desc": desc})
        return name

    def navigate(self, c, url, ready_expr, timeout=25):
        """导航到 URL 并等待页面就绪表达式为真。"""
        c.call("Page.navigate", {"url": url})
        return c.wait(ready_expr, timeout)

    def run(self):
        """执行全部截图场景，返回结构化结果并落盘 JSON。"""
        try:
            ws = self.browser.start()
            self.client = CdpClient(ws)
            c = self.client
            c.call("Page.enable")
            c.call("Runtime.enable")
            ep = EvidencePage()

            pages = [
                ("page_overview", "验证证据总览", "b6-overview", "E2"),
                ("page_redaction", "日志脱敏前后对照", "b6-redaction", "改造前"),
                ("page_audit", "结构化安全审计", "b6-audit", "audit_events"),
                ("page_boundary", "密钥注入与平台边界", "b6-boundary", "Vault"),
            ]
            for method, desc, key, needle in pages:
                page = getattr(ep, method)()
                ok = self.navigate(c, page.as_uri(),
                                   "document.body.innerText.indexOf('%s')>=0"
                                   % needle)
                self.result["checks"][key + "_rendered"] = ok
                self.shot(c, desc)

            # 第五张：真实应用登录页（B6 改造后前端功能未受影响）
            srv = B6Server(ROOT, "shot")
            self.servers.append(srv)
            if not srv.start():
                raise RuntimeError("B6 截图服务未就绪")
            ok = self.navigate(c, srv.base + "/",
                               "!!document.querySelector('#auth-form')")
            self.result["checks"]["app_login_rendered"] = ok
            self.result["checks"]["app_config_injected"] = c.evaluate(
                "JSON.parse(document.getElementById('auth-config').textContent)")
            self.shot(c, "应用登录页功能未受影响")
        except Exception as exc:
            self.result["errors"].append(str(exc))
        finally:
            if self.client:
                self.client.close()
            self.browser.stop()
            for srv in self.servers:
                srv.stop()
        keys = ("b6-overview_rendered", "b6-redaction_rendered",
                "b6-audit_rendered", "b6-boundary_rendered",
                "app_login_rendered")
        self.result["all_passed"] = (not self.result["errors"] and
                                     all(self.result["checks"].get(k) for k in keys)
                                     and len(self.result["shots"]) == 5)
        DATA.mkdir(parents=True, exist_ok=True)
        (DATA / "b6_screenshots.json").write_text(
            json.dumps(self.result, ensure_ascii=False, indent=2),
            encoding="utf-8")
        return self.result


if __name__ == "__main__":
    no = int(sys.argv[1]) if len(sys.argv) > 1 else 80
    r = B6Screenshots(no).run()
    print(json.dumps(r, ensure_ascii=False, indent=2))
    sys.exit(0 if r["all_passed"] else 1)