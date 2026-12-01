"""E3 · T16 监控看板 toast 异常：真实浏览器复现 / 根因定位 / 修复前后对比。

不沿用旧判断、不伪造实测：用 CDP 驱动本机 Edge，在每个新文档注入
「空节点 querySelector 堆栈收集器 + toast 观察器」，在真实浏览器里执行
注册登录 → 监控看板 → 刷新 → 构造竞态，捕获真实 JS 异常与触发行号。

构造竞态说明（如实披露）：线上偶发的一次性 toast 难以稳定抓拍，故用
sessionStorage 标记让 /api/meta 延迟 650ms，并在其 await 期间真实切换
hash 导航，使「旧视图 await 返回后写入已清空容器」的时序确定发生。
这是真实浏览器里的真实异步执行与真实异常堆栈，不是模拟错误文本。

用法: python test/e3_reproduce.py <before|after> [起始截图编号]
"""
import json
import secrets
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from wo6_cdp_login_test import EdgeProcess, CdpClient  # noqa: E402
from b6_security_server import B6Server  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "test" / "data"
SHOTS = ROOT / "test" / "screenshots"

# 注入到每个新文档：只记录「#id 选择器返回空」的调用点（即期望必然存在的节点），
# 避免把 Ui.toast 首次查不到 .toast-box 之类的正常路径计入噪声。
INJECT = r"""
(function(){
  window.__e3 = { nullQ: [], errors: [], toasts: [] };
  function wrap(proto, name){
    var orig = proto[name];
    proto[name] = function(sel){
      var r = orig.apply(this, arguments);
      if (r == null && /^#[A-Za-z0-9_-]/.test(String(sel))) {
        window.__e3.nullQ.push({ sel: String(sel),
          stack: (new Error()).stack || '' });
      }
      return r;
    };
  }
  wrap(Element.prototype, 'querySelector');
  wrap(Document.prototype, 'querySelector');
  window.addEventListener('error', function(e){
    window.__e3.errors.push({ message: e.message,
      stack: (e.error && e.error.stack) || '' });
  });
  window.addEventListener('unhandledrejection', function(e){
    window.__e3.errors.push({ message: String(e.reason),
      stack: (e.reason && e.reason.stack) || '' });
  });
  // 构造竞态：仅在 sessionStorage 标记存在时延迟 /api/meta 响应。
  var origFetch = window.fetch;
  window.fetch = function(input, init){
    var u = String(input);
    if (u.indexOf('/api/meta') >= 0 && sessionStorage.getItem('e3_delay_meta')) {
      return origFetch.apply(this, arguments).then(function(r){
        return new Promise(function(res){
          setTimeout(function(){ res(r); }, 650);
        });
      });
    }
    return origFetch.apply(this, arguments);
  };
  document.addEventListener('DOMContentLoaded', function(){
    new MutationObserver(function(ms){
      ms.forEach(function(m){
        Array.prototype.forEach.call(m.addedNodes || [], function(n){
          if (n.nodeType === 1 && n.classList &&
              n.classList.contains('toast')) {
            window.__e3.toasts.push({ text: n.textContent,
              kind: n.className, at: Date.now(),
              stack: (new Error()).stack || '' });
          }
        });
      });
    }).observe(document.body, { childList: true, subtree: true });
  });
})();
"""

TARGET = "Cannot set properties of null"


class E3Probe:
    """封装一次 CDP 会话：注入、真实登录、场景执行与证据读取。"""

    def __init__(self, base, port, tag, shot_no):
        """参数: base: 服务根地址；port: CDP 端口；tag: before/after；
        shot_no: 截图起始编号。"""
        self.base = base.rstrip("/")
        self.port = port
        self.tag = tag
        self.shot_no = shot_no
        self.user = "e3_" + secrets.token_hex(4)
        self.password = "E3@" + secrets.token_hex(5)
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
        name = "%02d-E3-%s-%s.png" % (self.shot_no, self.tag, desc)
        self.shot_no += 1
        size = self.c.screenshot(str(SHOTS / name))
        self.shots.append({"file": name, "bytes": size, "desc": desc})
        return name, size

    def login(self):
        """真实点击注册 Tab + 填表提交（不直接调 API），返回是否进入主框架。"""
        self.c.call("Page.navigate", {"url": self.base + "/"})
        if not self.c.wait("!!document.querySelector('#auth-form')", 25):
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
               json.dumps("E3回归账号")))
        return self.c.wait("!!document.querySelector('.layout')", 25)

    def goto_monitor(self):
        """真实点击监控看板导航，等待实时数据渲染完成。"""
        self.c.evaluate("document.querySelector("
                        "'#nav button[data-hash=\"#/monitor\"]').click()")
        self.c.wait("!!document.querySelector('.content .metric')", 20)
        return self.c.wait("!/加载中/.test(document.querySelector"
                           "('.content').innerText)", 15)

    def scenario_natural_reload(self):
        """场景 N：监控看板自然刷新（不注入延迟），如实记录是否复现。"""
        self.c.call("Page.reload", {"ignoreCache": False})
        self.c.wait("!!document.querySelector('.content .metric, #auth-form')",
                    25)
        time.sleep(1.2)
        return {"name": "natural_reload", "e3": self.read()}

    def scenario_race(self):
        """场景 R：/api/meta 延迟期间真实切换 hash，确定性复现竞态。"""
        self.c.evaluate("sessionStorage.setItem('e3_delay_meta','1')")
        # 不带 hash 的导航：route() 回退 #/diagnosis，先渲染诊断视图。
        self.c.call("Page.navigate", {"url": self.base + "/"})
        if not self.c.wait("!!document.querySelector('#engine-tag')", 25):
            return {"name": "constructed_race", "e3": self.read(),
                    "error": "诊断视图未渲染"}
        # 在 loadMeta 的 await 期间真实切换导航，清空 content。
        self.c.evaluate("location.hash = '#/monitor'")
        time.sleep(1.8)
        return {"name": "constructed_race", "e3": self.read()}


class E3Run:
    """编排：独立服务 → 复现 → 截图 → 证据落盘 → 结论。"""

    def __init__(self, tag, shot_no):
        """参数: tag: before/after；shot_no: 截图起始编号。"""
        self.tag = tag
        self.shot_no = shot_no
        self.srv = B6Server(ROOT, "e3_" + tag)
        self.probe = None
        self.result = {"tag": tag, "scenarios": [], "shots": [],
                       "checks": {}, "errors": []}

    @staticmethod
    def _err_toasts(e3):
        """从真实 toast 列表筛出目标异常文本。"""
        return [t for t in e3.get("toasts", []) if TARGET in (t.get("text") or "")]

    def run(self):
        """执行全流程，返回结构化结果 dict。"""
        try:
            if not self.srv.start():
                raise RuntimeError("服务未就绪")
            self.probe = E3Probe(self.srv.base, 9232 + (0 if self.tag == "before" else 1),
                                 self.tag, self.shot_no)
            self.probe.start()
            self.result["checks"]["login"] = self.probe.login()
            if not self.result["checks"]["login"]:
                raise RuntimeError("真实注册登录未进入主框架")
            self.result["checks"]["monitor"] = self.probe.goto_monitor()
            # 场景 N：自然刷新
            n = self.probe.scenario_natural_reload()
            self.result["scenarios"].append(n)
            self.result["checks"]["natural_reload_error_toasts"] = \
                len(self._err_toasts(n["e3"]))
            name, size = self.probe.shot("自然刷新后监控看板")
            self.result["shots"].append({"file": name, "bytes": size,
                                         "scene": "natural_reload"})
            # 场景 R：构造竞态
            r = self.probe.scenario_race()
            self.result["scenarios"].append(r)
            errs = self._err_toasts(r["e3"])
            self.result["checks"]["race_error_toasts"] = len(errs)
            self.result["race_stacks"] = [
                x for x in r["e3"].get("nullQ", [])
                if "views-" in x.get("stack", "") or "app.js" in x.get("stack", "")]
            name, size = self.probe.shot("竞态场景结果")
            self.result["shots"].append({"file": name, "bytes": size,
                                         "scene": "constructed_race"})
            self.result["checks"]["monitor_after_race"] = bool(
                self.probe.c.evaluate("!!document.querySelector('.content .metric')"))
        except Exception as exc:
            self.result["errors"].append(repr(exc))
        finally:
            if self.probe:
                self.probe.stop()
            self.srv.stop()
        # before 期望复现（≥1 个错误 toast）；after 期望零错误 toast。
        want = 1 if self.tag == "before" else 0
        got = self.result["checks"].get("race_error_toasts", -1)
        self.result["passed"] = (not self.result["errors"] and
                                 self.result["checks"].get("login", False) and
                                 self.result["checks"].get("monitor", False) and
                                 (got >= want if want else got == 0))
        DATA.mkdir(parents=True, exist_ok=True)
        path = DATA / ("e3_reproduce_%s.json" % self.tag)
        path.write_text(json.dumps(self.result, ensure_ascii=False, indent=2),
                        encoding="utf-8")
        self.result["evidence"] = str(path)
        return self.result


class Cli:
    """命令行入口：解析 tag / 截图编号，打印精简结论。"""

    @staticmethod
    def main(argv):
        """参数: argv: [脚本, before|after, 起始编号?]。"""
        tag = argv[1] if len(argv) > 1 else "before"
        shot_no = int(argv[2]) if len(argv) > 2 else 85
        res = E3Run(tag, shot_no).run()
        print(json.dumps({
            "tag": tag, "passed": res["passed"],
            "errors": res["errors"], "checks": res["checks"],
            "race_stacks": res.get("race_stacks", [])[:4],
            "shots": res["shots"], "evidence": res["evidence"]},
            ensure_ascii=False, indent=2))
        return 0 if res["passed"] else 1


if __name__ == "__main__":
    sys.exit(Cli.main(sys.argv))
