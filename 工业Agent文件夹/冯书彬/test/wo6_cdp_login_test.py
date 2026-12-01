"""工单06 真实浏览器注册/登录 E2E 测试（v1.2.4 B1 修复后）。

通过 CDP 驱动本机 Edge：打开目标地址 → 断言登录页不再含公开演示账号 →
切换「注册新账号」→ 真实填表并点击提交（先注册后登录）→ 断言主框架渲染
→ 切换监控看板 → 再用旧公开口令负向登录并截图。全程真实点击，不直接调 API。

依赖: python -m pip install websocket-client；本机需安装 Microsoft Edge。
用法: python wo6_cdp_login_test.py <URL> <截图目录> [端口] [标签] [起始编号]
"""
import base64
import json
import secrets
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

import websocket

EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
# 每次运行生成唯一账号，避免重复注册冲突；口令不写入结果文件。
E2E_USER = "e2e_" + secrets.token_hex(4)
E2E_PASS = "E2e@" + secrets.token_hex(4)
# B1 修复后仅用于负向验证的历史公开演示口令（服务端已无这些账号）。
LEGACY_DEMO_USER = "admin"
LEGACY_DEMO_PASS = "Admin@123"


class EdgeProcess:
    """管理一个带远程调试端口的独立 Edge 实例（独立 profile，互不污染）。"""

    def __init__(self, port):
        """参数: port: CDP 调试端口。"""
        self.port = port
        self.profile = tempfile.mkdtemp(prefix="wo6-cdp-")
        self.proc = None

    def start(self):
        """启动 Edge 并等待 CDP 端点可用，返回浏览器 WebSocket 地址。"""
        args = [
            EDGE, "--headless=new", "--disable-gpu", "--no-first-run",
            "--no-default-browser-check", "--remote-allow-origins=*",
            "--hide-scrollbars", "--window-size=1440,900",
            "--remote-debugging-port=%d" % self.port,
            "--user-data-dir=" + self.profile, "about:blank",
        ]
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL)
        version_url = "http://127.0.0.1:%d/json/version" % self.port
        for _ in range(60):
            try:
                with urllib.request.urlopen(version_url, timeout=1) as resp:
                    json.load(resp)
                break
            except Exception:
                time.sleep(0.25)
        else:
            raise RuntimeError("CDP 端点未就绪")
        with urllib.request.urlopen(
                "http://127.0.0.1:%d/json/list" % self.port, timeout=5) as resp:
            targets = json.load(resp)
        pages = [t for t in targets if t.get("type") == "page"]
        if not pages:
            raise RuntimeError("未找到可用的 page target")
        return pages[0]["webSocketDebuggerUrl"]

    def stop(self):
        """结束浏览器进程（幂等）。"""
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()


class CdpClient:
    """极简 CDP 客户端：同步调用、表达式求值、截图。"""

    def __init__(self, ws_url):
        """参数: ws_url: page target 的 WebSocket 调试地址。"""
        self.ws = websocket.create_connection(ws_url, timeout=25,
                                              suppress_origin=True)
        self.msg_id = 0

    def call(self, method, params=None):
        """发送一条 CDP 命令并等待同 id 响应；返回 result 字典。"""
        self.msg_id += 1
        mid = self.msg_id
        self.ws.send(json.dumps({"id": mid, "method": method,
                                 "params": params or {}}))
        while True:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == mid:
                if "error" in msg:
                    raise RuntimeError(method + " -> " + str(msg["error"]))
                return msg.get("result", {})

    def evaluate(self, expression):
        """在页面上下文执行 JS，返回按值序列化的结果。"""
        res = self.call("Runtime.evaluate", {
            "expression": expression, "returnByValue": True,
            "awaitPromise": True})
        if "exceptionDetails" in res:
            raise RuntimeError("JS 异常: " + str(res["exceptionDetails"]))
        return res.get("result", {}).get("value")

    def wait(self, expression, seconds=20):
        """轮询等待某 JS 表达式为真；超时返回 False。"""
        deadline = time.time() + seconds
        while time.time() < deadline:
            try:
                if self.evaluate(expression):
                    return True
            except Exception:
                pass
            time.sleep(0.3)
        return False

    def screenshot(self, path):
        """抓取当前视口截图并写入 path，返回文件字节数。"""
        data = self.call("Page.captureScreenshot", {"format": "png"})["data"]
        raw = base64.b64decode(data)
        Path(path).write_bytes(raw)
        return len(raw)

    def close(self):
        """关闭 WebSocket 连接。"""
        self.ws.close()


class LoginE2E:
    """端到端场景编排：注册登录 → 主框架 → 监控看板 → 旧口令负向验证。"""

    def __init__(self, url, out_dir, port=9222, tag="local", start_no=56):
        """参数: url: 首页地址；out_dir: 截图目录；tag: 证据标签；
        start_no: 截图起始编号，避免本地/线上证据互相覆盖。"""
        self.url = url
        self.out_dir = Path(out_dir)
        self.tag = tag
        self.shot_no = start_no
        self.browser = EdgeProcess(port)
        self.client = None
        self.result = {"url": url, "tag": tag, "account": E2E_USER,
                       "checks": {}, "shots": [], "errors": []}

    def _shot(self, desc):
        """按「编号-标签-描述」命名保存一张真实截图。"""
        name = "%02d-%s-%s.png" % (self.shot_no, self.tag, desc)
        self.shot_no += 1
        size = self.client.screenshot(str(self.out_dir / name))
        self.result["shots"].append({"file": name, "bytes": size})

    def _fill_and_submit(self, user, password, display):
        """在登录表单中真实填值并点击提交按钮（不直接调用 API）。"""
        self.client.evaluate("""
            (() => { const f = document.querySelector('#auth-form');
              f.username.value = %s; f.password.value = %s;
              if (f.display_name) f.display_name.value = %s;
              f.querySelector('#submit-btn').click(); return true; })()
        """ % (json.dumps(user), json.dumps(password), json.dumps(display)))

    def run(self):
        """执行全部步骤，返回结构化结果 dict。"""
        try:
            ws_url = self.browser.start()
            self.client = CdpClient(ws_url)
            c = self.client
            c.call("Page.enable")
            c.call("Runtime.enable")
            c.call("Page.navigate", {"url": self.url})
            self.result["checks"]["login_page_rendered"] = c.wait(
                "!!document.querySelector('#auth-form')", 25)
            if not self.result["checks"]["login_page_rendered"]:
                raise RuntimeError("登录页未渲染: " +
                                   str(c.evaluate("document.body.innerText")[:300]))
            body = str(c.evaluate("document.body.innerText") or "")
            # B1 视觉断言：页面不再出现任何明文演示口令或一键填充按钮。
            self.result["checks"]["no_plain_demo_password"] = all(
                p not in body for p in
                ("Admin@123", "Engineer@123", "Inspector@123"))
            self.result["checks"]["no_demo_fill_buttons"] = not bool(
                c.evaluate("!!document.querySelector('.demo button')"))
            self._shot("登录页已移除公开演示账号")
            # 真实点击注册 Tab，再真实填表提交（前端先注册后登录）。
            self.result["checks"]["register_tab_clicked"] = bool(c.evaluate("""
                (() => { const b = document.querySelector(
                  '.tabs button[data-mode="register"]');
                  if (!b) return false; b.click(); return true; })()"""))
            c.wait("!document.querySelector('#extra').classList.contains('hidden')", 10)
            self._fill_and_submit(E2E_USER, E2E_PASS, "B1回归账号")
            self.result["checks"]["register_submit_clicked"] = True
            self.result["checks"]["shell_rendered"] = c.wait(
                "!!document.querySelector('.layout')", 25)
            if not self.result["checks"]["shell_rendered"]:
                self.result["errors"].append(
                    "注册登录后未进入主框架: " +
                    str(c.evaluate("document.body.innerText")[:400]))
            else:
                self.result["checks"]["engine_chip"] = c.wait(
                    "document.querySelector('#engine-chip') && "
                    "!/加载中/.test(document.querySelector('#engine-chip').textContent)", 15)
                self.result["engine"] = c.evaluate(
                    "(document.querySelector('#engine-chip')||{}).textContent")
                self.result["role"] = c.evaluate(
                    "(JSON.parse(localStorage.getItem('industrial_agent_session')||'{}')"
                    ".user||{}).role")
                self._shot("自助注册并登录成功")
                c.evaluate("document.querySelector('#nav button[data-hash=\"#/monitor\"]').click()")
                self.result["checks"]["monitor_rendered"] = c.wait(
                    "!!document.querySelector('.content .card, .content .metric, "
                    ".content table')", 20)
                # 等待实时数据加载完成，避免截到「加载中…」骨架屏。
                self.result["checks"]["monitor_data_loaded"] = c.wait(
                    "!/加载中/.test(document.querySelector('.content').innerText)", 15)
                self._shot("监控看板API正常")
            # 负向验证：旧公开演示口令在浏览器里同样登不进去。
            c.evaluate("localStorage.removeItem('industrial_agent_session')")
            c.call("Page.navigate", {"url": self.url})
            c.wait("!!document.querySelector('#auth-form')", 25)
            self._fill_and_submit(LEGACY_DEMO_USER, LEGACY_DEMO_PASS, "")
            c.wait("!!document.querySelector('.toast.err')", 12)
            self.result["checks"]["legacy_login_rejected"] = not bool(
                c.evaluate("!!document.querySelector('.layout')"))
            self._shot("旧公开演示口令登录被拒")
        except Exception as exc:
            self.result["errors"].append(repr(exc))
        finally:
            if self.client:
                self.client.close()
            self.browser.stop()
        self.result["passed"] = (not self.result["errors"] and
                                 all(self.result["checks"].values()))
        return self.result

    def save(self, out_dir):
        """把结果写入 test/data/wo6_cdp_login_<tag>.json，返回路径。"""
        path = Path(out_dir).parent / "data" / ("wo6_cdp_login_%s.json" % self.tag)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.result, ensure_ascii=False, indent=2),
                        encoding="utf-8")
        return path


class Cli:
    """命令行入口封装：解析参数、执行 E2E、落盘证据并返回退出码。"""

    @staticmethod
    def main(argv):
        """参数: argv: [脚本, URL, 截图目录, 端口?, 标签?, 起始编号?]。"""
        url = argv[1]
        out_dir = argv[2]
        port = int(argv[3]) if len(argv) > 3 else 9222
        tag = argv[4] if len(argv) > 4 else "local"
        start_no = int(argv[5]) if len(argv) > 5 else 56
        runner = LoginE2E(url, out_dir, port, tag, start_no)
        result = runner.run()
        evidence = runner.save(out_dir)
        print(json.dumps({"evidence": str(evidence), **result},
                         ensure_ascii=False))
        return 0 if result["passed"] else 1


if __name__ == "__main__":
    sys.exit(Cli.main(sys.argv))
