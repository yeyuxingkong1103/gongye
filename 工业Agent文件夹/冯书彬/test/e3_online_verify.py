"""E3 线上验证：v1.2.9 发布后，toast 竞态修复在真实线上环境是否生效。

复用本地复现脚本 e3_reproduce.py 的注入器与判定口径（同一堆栈收集器、
同一 toast 观察器、同一竞态构造），把目标环境从本地 B6Server 换成线上
分享链接：真实点击注册登录 → 构造竞态（/api/meta 延迟 650ms + await
期间真实切换 hash）→ 断言目标错误 toast 归零；同时记录自然刷新表现。

线上环境不可注入本地服务参数，本脚本全程真实浏览器真实请求，不伪造。
用法: python test/e3_online_verify.py <URL带sharecode> [起始截图编号]
"""
import json
import secrets
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wo6_cdp_login_test import EdgeProcess, CdpClient  # noqa: E402
from e3_reproduce import INJECT, TARGET  # noqa: E402  复用同一注入器与判定口径

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "test" / "data"
SHOTS = ROOT / "test" / "screenshots"


class OnlineProbe:
    """封装一次线上 CDP 会话：注入、真实登录、场景执行与证据读取。"""

    def __init__(self, url, port, shot_no):
        """参数: url: 线上首页地址（带 sharecode）；port: CDP 端口；
        shot_no: 截图起始编号。"""
        self.url = url
        self.port = port
        self.shot_no = shot_no
        self.user = "e3on_" + secrets.token_hex(4)
        self.password = "E3on@" + secrets.token_hex(5)
        self.browser = EdgeProcess(port)
        self.c = None
        self.shots = []

    def start(self):
        """启动 Edge 与 CDP，注册新文档注入脚本。"""
        self.c = CdpClient(self.browser.start())
        self.c.call("Page.enable")
        self.c.call("Runtime.enable")
        self.c.call("Page.addScriptToEvaluateOnNewDocument",
                    {"source": INJECT})
        return self

    def stop(self):
        """关闭 CDP 与浏览器（幂等）。"""
        if self.c:
            self.c.close()
        self.browser.stop()

    def read(self):
        """读取当前文档收集器内容，返回 dict。"""
        raw = self.c.evaluate("JSON.stringify(window.__e3 || {})")
        return json.loads(raw) if raw else {}

    def shot(self, desc):
        """保存一张真实视口截图，返回 (文件名, 字节数)。"""
        name = "%02d-E3-online-%s.png" % (self.shot_no, desc)
        self.shot_no += 1
        size = self.c.screenshot(str(SHOTS / name))
        self.shots.append({"file": name, "bytes": size, "desc": desc})
        return name, size

    def login(self):
        """线上真实点击注册 Tab + 填表提交（不直接调 API）。"""
        self.c.call("Page.navigate", {"url": self.url})
        if not self.c.wait("!!document.querySelector('#auth-form')", 30):
            return False
        self.c.evaluate("""
            (() => { document.querySelector(
              '.tabs button[data-mode="register"]').click(); return true; })()""")
        self.c.wait("!document.querySelector('#extra').classList"
                    ".contains('hidden')", 10)
        self.c.evaluate("""
            (() => { const f = document.querySelector('#auth-form');
              f.username.value = %s; f.password.value = %s;
              f.display_name.value = %s;
              f.querySelector('#submit-btn').click(); return true; })()
        """ % (json.dumps(self.user), json.dumps(self.password),
               json.dumps("E3线上回归账号")))
        return self.c.wait("!!document.querySelector('.layout')", 30)

    def scenario_natural_reload(self):
        """场景 N：监控看板自然刷新，如实记录是否出现目标 toast。"""
        self.c.call("Page.reload", {"ignoreCache": False})
        self.c.wait("!!document.querySelector('.content .metric, #auth-form')",
                    30)
        import time
        time.sleep(1.5)
        return {"name": "natural_reload", "e3": self.read()}

    def scenario_race(self):
        """场景 R：与本地复现同一竞态构造，线上确定性触发/归零判定。"""
        self.c.evaluate("sessionStorage.setItem('e3_delay_meta','1')")
        # 不带 hash 的导航：route() 回退 #/diagnosis，先渲染诊断视图；
        # 线上必须带 sharecode，否则网关 403。
        self.c.call("Page.navigate", {"url": self.url})
        if not self.c.wait("!!document.querySelector('#engine-tag')", 30):
            return {"name": "constructed_race", "e3": self.read(),
                    "error": "诊断视图未渲染"}
        self.c.evaluate("location.hash = '#/monitor'")
        import time
        time.sleep(2.0)
        return {"name": "constructed_race", "e3": self.read()}


class OnlineRun:
    """编排：线上注入 → 真实登录 → 两场景 → 截图 → 证据落盘。"""

    def __init__(self, url, shot_no):
        """参数: url: 线上首页；shot_no: 截图起始编号。"""
        self.url = url
        self.shot_no = shot_no
        self.probe = None
        self.result = {"url": url, "scenarios": [], "shots": [],
                       "checks": {}, "errors": []}

    @staticmethod
    def _err_toasts(e3):
        """从真实 toast 列表筛出目标异常文本。"""
        return [t for t in e3.get("toasts", [])
                if TARGET in (t.get("text") or "")]

    def run(self):
        """执行全流程，返回结构化结果 dict。"""
        try:
            self.probe = OnlineProbe(self.url, 9238, self.shot_no)
            self.probe.start()
            self.result["checks"]["login"] = self.probe.login()
            if not self.result["checks"]["login"]:
                raise RuntimeError("线上真实注册登录未进入主框架")
            n = self.probe.scenario_natural_reload()
            self.result["scenarios"].append(n)
            self.result["checks"]["natural_reload_error_toasts"] = \
                len(self._err_toasts(n["e3"]))
            name, size = self.probe.shot("自然刷新监控看板")
            self.result["shots"].append({"file": name, "bytes": size,
                                         "scene": "natural_reload"})
            r = self.probe.scenario_race()
            self.result["scenarios"].append(r)
            self.result["checks"]["race_error_toasts"] = \
                len(self._err_toasts(r["e3"]))
            self.result["checks"]["race_toasts_total"] = \
                len(r["e3"].get("toasts", []))
            self.result["race_null_writes"] = [
                x for x in r["e3"].get("nullQ", [])
                if "views-" in x.get("stack", "") or "app.js" in x.get("stack", "")]
            name, size = self.probe.shot("竞态场景监控看板")
            self.result["shots"].append({"file": name, "bytes": size,
                                         "scene": "constructed_race"})
        except Exception as exc:
            self.result["errors"].append(repr(exc))
        finally:
            if self.probe:
                self.probe.stop()
        self.result["passed"] = (not self.result["errors"] and
                                 self.result["checks"].get("login", False) and
                                 self.result["checks"].get(
                                     "race_error_toasts", 99) == 0 and
                                 self.result["checks"].get(
                                     "natural_reload_error_toasts", 99) == 0)
        DATA.mkdir(parents=True, exist_ok=True)
        path = DATA / "e3_online_verify.json"
        path.write_text(json.dumps(self.result, ensure_ascii=False, indent=2),
                        encoding="utf-8")
        self.result["evidence"] = str(path)
        return self.result


class Cli:
    """命令行入口：解析 URL 与截图编号，打印精简结论。"""

    @staticmethod
    def main(argv):
        """参数: argv: [脚本, 线上URL, 起始编号?]。"""
        url = argv[1] if len(argv) > 1 else ""
        shot_no = int(argv[2]) if len(argv) > 2 else 97
        res = OnlineRun(url, shot_no).run()
        print(json.dumps({
            "passed": res["passed"], "errors": res["errors"],
            "checks": res["checks"],
            "race_null_writes": res.get("race_null_writes", []),
            "shots": res["shots"], "evidence": res["evidence"]},
            ensure_ascii=False, indent=2))
        return 0 if res["passed"] else 1


if __name__ == "__main__":
    sys.exit(Cli.main(sys.argv))
