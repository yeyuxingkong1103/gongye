"""S3 阶段 B · CDP 真实浏览器截图证据（编号 105 起，逐张落盘）。

用法: python test/s3_phase_b_screenshots.py [起始编号]
证据页生成拆至 s3_phase_b_pages.py 以保证单文件 ≤300 行。
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wo6_cdp_login_test import EdgeProcess, CdpClient  # noqa: E402
from s3_phase_b_pages import PhaseBPage  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SHOTS = ROOT / "test" / "screenshots"
DATA = ROOT / "test" / "data"


class PhaseBScreenshots:
    """编排真实 Edge 打开 4 张证据页并逐张截图，另采 1 张线上应用页。"""

    def __init__(self, start_no=105):
        """参数: start_no: 截图起始编号。"""
        self.no = start_no
        self.browser = EdgeProcess(9238)
        self.result = {"schema": "s3.phase_b_screenshots/v1", "shots": [],
                       "checks": {}, "errors": []}

    def shot(self, c, desc):
        """保存一张真实截图并登记文件名与字节数。"""
        name = "%03d-S3B-%s.png" % (self.no, desc)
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
            c = CdpClient(ws)
            c.call("Page.enable")
            c.call("Runtime.enable")
            page = PhaseBPage()
            scenes = [
                ("overview", "处置结果总览", "26/26 PASS"),
                ("files", "逐文件处置清单", "ca-key.pem"),
                ("safety", "安全边界与可恢复性", "回收站"),
                ("retention", "保留期与后续决策", "2026-12-30"),
            ]
            for method, desc, needle in scenes:
                uri = getattr(page, method)().as_uri()
                ok = self.navigate(
                    c, uri,
                    "document.body.innerText.indexOf('%s')>=0" % needle)
                self.result["checks"][method + "_rendered"] = ok
                self.shot(c, desc)

            # 第五张：线上真实应用（证明 S3 阶段 B 未影响线上服务）
            url = ("https://industrial-fault-agent.app.workbuddy.host/"
                   "?sharecode=NOFAOCCA4S")
            ok = self.navigate(c, url,
                               "!!document.querySelector('#auth-form') "
                               "|| document.body.innerText.indexOf('IndustrialAgent')>=0",
                               timeout=35)
            self.result["checks"]["online_app_rendered"] = ok
            self.result["checks"]["online_version_text"] = c.evaluate(
                "document.body.innerText.slice(0,220)")
            self.shot(c, "线上应用未受影响")
        except Exception as e:
            self.result["errors"].append(repr(e))
        finally:
            self.browser.stop()

        self.result["all_passed"] = (
            not self.result["errors"]
            and all(self.result["checks"].values())
            and len(self.result["shots"]) == 5)
        DATA.mkdir(parents=True, exist_ok=True)
        (DATA / "s3_phase_b_screenshots.json").write_text(
            json.dumps(self.result, ensure_ascii=False, indent=2),
            encoding="utf-8")
        return self.result


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 105
    r = PhaseBScreenshots(n).run()
    for s in r["shots"]:
        print("SHOT", s["file"], s["bytes"], "bytes |", s["desc"])
    print("CHECKS", json.dumps(r["checks"], ensure_ascii=False)[:260])
    print("ERRORS", r["errors"])
    print("ALL_PASSED", r["all_passed"])
