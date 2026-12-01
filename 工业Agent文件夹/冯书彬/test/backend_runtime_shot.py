"""后台运行截图：真实登录 → 触发一次诊断 → CDP 渲染监控看板 → 截图。

职责：
    1) 通过真实 API 登录本机 Web 应用，取得会话 token；
    2) 提交一次真实诊断请求，让监控看板的「最近请求日志」出现本轮记录；
    3) 用本机 Edge + CDP 打开运行中的后台「全链路监控看板」，等待真实数据
       渲染完成后抓取视口截图（非伪造图片、非静态 HTML 摆拍）。
用法: python test/backend_runtime_shot.py [截图编号]
输出: test/screenshots/<编号>-后台运行-全链路监控看板.png
边界: demo_token 仅 127.0.0.1 生效；线上域名不适用。
"""
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "test"))

from wo6_cdp_login_test import CdpClient, EdgeProcess  # noqa: E402

BASE = "http://127.0.0.1:8899"
SHOTS = ROOT / "test" / "screenshots"
NAME = "后台运行-全链路监控看板"


class Api:
    """最小 HTTP 客户端：登录并制造一条新鲜的真实请求日志。"""

    def __init__(self, base: str = BASE) -> None:
        """参数: base: Web 应用根地址。"""
        self.base = base

    def _post(self, path: str, body: dict, token: str = "") -> dict:
        """发送 JSON POST，返回响应体 dict。参数: path/body/token。"""
        headers = {"Content-Type": "application/json"}
        if token:
            headers["X-Session-Token"] = token
        req = urllib.request.Request(
            self.base + path, data=json.dumps(body).encode("utf-8"),
            headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return json.loads(exc.read().decode("utf-8"))

    def token(self) -> str:
        """登录已有运行时冒烟账号；不可用时自助注册一个，返回 token。"""
        cred = {"username": "rt_smoke_180529", "password": "Smoke@2026"}
        data = (self._post("/api/auth/login", cred).get("data") or {})
        if not data.get("token"):
            self._post("/api/auth/register", dict(
                cred, display_name="后台截图"))
            data = (self._post("/api/auth/login", cred).get("data") or {})
        return data.get("token", "")

    def warm(self, token: str) -> dict:
        """提交一次真实诊断，返回精简结果（用于证明数据在跑）。"""
        r = self._post("/api/diagnosis", {
            "question": "SF/ERR 电机启动即跳闸是怎么回事？现场如何排查？"},
            token)
        d = r.get("data") or {}
        return {"ok": r.get("ok", False),
                "trace_id": d.get("trace_id", ""),
                "confidence": d.get("confidence")}


class BackendShot:
    """CDP 真实渲染后台监控看板并抓取单张截图。"""

    def __init__(self, out_dir: Path = SHOTS, port: int = 9251,
                 number: int = 139) -> None:
        """参数: out_dir: 截图目录；port: CDP 端口；number: 截图编号。"""
        self.out_dir = Path(out_dir)
        self.port = port
        self.number = number

    def run(self, url: str) -> dict:
        """导航到后台页面、等待真实数据渲染、截图。返回证据 dict。"""
        self.out_dir.mkdir(parents=True, exist_ok=True)
        browser, client = EdgeProcess(self.port), None
        result = {"url": url, "wait_ok": False, "bytes": 0, "errors": []}
        try:
            client = CdpClient(browser.start())
            client.call("Page.enable")
            client.call("Runtime.enable")
            # 加高视口，尽量把监控看板的指标卡、库表计数、请求日志一屏收全。
            client.call("Emulation.setDeviceMetricsOverride", {
                "width": 1440, "height": 1560,
                "deviceScaleFactor": 1, "mobile": False})
            client.call("Page.navigate", {"url": url})
            client.wait("document.readyState === 'complete'", 25)
            result["wait_ok"] = client.wait(
                "document.body.innerText.includes('实时请求数') && "
                "document.body.innerText.includes('数据规模')", 25)
            result["title"] = client.evaluate("document.title")
            result["nav"] = client.evaluate(
                "document.querySelector('#nav') ? "
                "document.querySelector('#nav').innerText.replace(/\\n/g,'|') : ''")
            path = self.out_dir / ("%d-%s.png" % (self.number, NAME))
            result["bytes"] = client.screenshot(str(path))
            result["file"] = str(path)
        except Exception as exc:
            result["errors"].append(repr(exc))
        finally:
            if client:
                client.close()
            browser.stop()
        result["passed"] = (not result["errors"] and result["wait_ok"]
                            and result["bytes"] > 8000)
        return result


class Cli:
    """命令行入口：串起登录、预热请求与真实截图。"""

    @staticmethod
    def main(argv: list) -> int:
        """参数: argv: [脚本, 截图编号?]。返回进程退出码。"""
        number = int(argv[1]) if len(argv) > 1 else 139
        api = Api()
        token = api.token()
        if not token:
            print(json.dumps({"passed": False, "error": "无法取得会话 token"},
                             ensure_ascii=False))
            return 1
        warm = api.warm(token)
        shot = BackendShot(number=number).run(
            BASE + "/?demo_token=" + token + "#/monitor")
        evidence = {"token_obtained": bool(token), "warm_diagnosis": warm,
                    **shot}
        print(json.dumps(evidence, ensure_ascii=False, indent=2))
        return 0 if shot["passed"] else 1


if __name__ == "__main__":
    sys.exit(Cli.main(sys.argv))
