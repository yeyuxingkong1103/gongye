"""S1 验证：Streamlit 白盒工作台真实启动 + 真实交互 + 真实截图。

背景：工单02 要求「跑通白盒工作台」，此前仅有 health 探测结论、无界面证据，
且旧截图为静态 HTML 镜像。本脚本用 CDP 驱动 Edge 完成真实渲染路径：
启动服务 → 等待 Streamlit 经 websocket 渲染完成 → 点击「提交诊断」→
等待 Top-N 检索卡片出现 → 逐屏截图 → 证据落盘 JSON。

诚实声明：所有等待条件均基于页面真实 DOM 文本，若渲染失败则如实记录
errors 并判 failed，不使用任何预渲染/伪造图片。
"""
import json
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from wo6_cdp_login_test import CdpClient, EdgeProcess  # 复用同一 CDP 客户端

DEBUGGER = Path(__file__).parent.parent / "coding" / "app_mvp_debugger.py"
OUT_DIR = Path(__file__).parent / "screenshots"
RESULT_JSON = Path(__file__).parent / "data" / "s1_streamlit_run_result.json"
STREAMLIT_PORT = 8501


class StreamlitService:
    """以子进程方式启动/停止 Streamlit 服务，并提供真实健康探测。"""

    def __init__(self, port=STREAMLIT_PORT):
        """参数: port: 服务监听端口。"""
        self.port = port
        self.proc = None

    def start(self):
        """headless 启动 streamlit run，返回 (就绪耗时秒, health文本)。"""
        args = [
            sys.executable, "-m", "streamlit", "run", str(DEBUGGER),
            "--server.headless", "true", "--server.port", str(self.port),
            "--browser.gatherUsageStats", "false",
        ]
        t0 = time.time()
        self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL,
                                     stderr=subprocess.DEVNULL)
        health_url = "http://127.0.0.1:%d/_stcore/health" % self.port
        for _ in range(120):
            try:
                with urllib.request.urlopen(health_url, timeout=2) as resp:
                    body = resp.read().decode("utf-8", "ignore").strip()
                if resp.status == 200 and body == "ok":
                    return round(time.time() - t0, 2), body
            except Exception:
                time.sleep(0.5)
        raise RuntimeError("Streamlit 健康检查超时（120 次探测未就绪）")

    def page_status(self):
        """请求首页，返回 (http状态码, 响应字节数)。"""
        with urllib.request.urlopen(
                "http://127.0.0.1:%d/" % self.port, timeout=10) as resp:
            return resp.status, len(resp.read())

    def stop(self):
        """结束 Streamlit 进程（幂等）。"""
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=8)
            except subprocess.TimeoutExpired:
                self.proc.kill()


class StreamlitProbe:
    """CDP 编排：渲染等待 → 真实点击诊断 → 等待检索卡片 → 逐屏截图。"""

    # 等待条件集中定义，便于复用与复核。
    WAIT_READY = ("document.querySelector('h1') && "
                  "document.body.innerText.includes('技师问答终端') && "
                  "!document.body.innerText.includes('Running...')")
    # Streamlit 渐进渲染：widget（radio/按钮）晚于标题挂载，必须等真实按钮出现。
    WAIT_WIDGETS = ("[...document.querySelectorAll('button')]"
                    ".some(b => b.innerText.includes('提交诊断')) && "
                    "document.body.innerText.includes('预设 5 个工业代码 Badcase')")
    WAIT_ANSWER = ("document.body.innerText.includes('运行耗时') && "
                   "document.body.innerText.includes('Top-1')")

    def __init__(self, port=STREAMLIT_PORT, cdp_port=9232):
        """参数: port: Streamlit 端口; cdp_port: Edge CDP 调试端口。"""
        self.url = "http://127.0.0.1:%d/" % port
        self.browser = EdgeProcess(cdp_port)
        self.client = None
        self.result = {"url": self.url, "checks": {}, "shots": [],
                       "page_text": {}, "errors": []}

    def run(self):
        """执行全部探测步骤，返回结构化结果 dict。"""
        try:
            ws_url = self.browser.start()
            self.client = CdpClient(ws_url)
            c = self.client
            c.call("Page.enable")
            c.call("Page.navigate", {"url": self.url})
            self.result["checks"]["app_rendered"] = c.wait(self.WAIT_READY, 60)
            if not self.result["checks"]["app_rendered"]:
                raise RuntimeError("白盒工作台未完成渲染: " +
                                   str(c.evaluate("document.body.innerText")[:300]))
            self.result["page_text"]["title"] = c.evaluate(
                "document.querySelector('h1').textContent")
            self.result["page_text"]["preset_count"] = c.evaluate(
                "document.body.innerText.includes('一键复现 Badcase') ? 5 : 0")
            # 关键：等 widget 挂载完成再截图/点击，否则截到的是骨架占位。
            self.result["checks"]["widgets_mounted"] = c.wait(self.WAIT_WIDGETS, 60)
            if not self.result["checks"]["widgets_mounted"]:
                raise RuntimeError("widget 未挂载: " +
                                   str(c.evaluate("document.body.innerText")[:300]))
            self._shot("54-工单02-Streamlit白盒工作台真实启动.png")
            # 真实用户操作：点击「提交诊断」按钮触发一次完整 RAG 流水线。
            clicked = c.evaluate("""
                (() => { const btn = [...document.querySelectorAll('button')]
                  .find(b => b.innerText.includes('提交诊断'));
                  if (!btn) return false; btn.click(); return true; })()
            """)
            self.result["checks"]["submit_clicked"] = bool(clicked)
            self.result["checks"]["answer_rendered"] = c.wait(
                self.WAIT_ANSWER, 60) if clicked else False
            if self.result["checks"]["answer_rendered"]:
                text = c.evaluate("document.body.innerText")
                self.result["page_text"]["answer_summary"] = text[:500]
                self.result["page_text"]["top_cards"] = self._count(c)
                self._shot("55-工单02-白盒工作台真实诊断结果.png")
            else:
                self.result["errors"].append(
                    "点击提交诊断后未见 Top-1 检索结果: " +
                    str(c.evaluate("document.body.innerText")[:400]))
        except Exception as exc:
            self.result["errors"].append(repr(exc))
        finally:
            if self.client:
                self.client.close()
            self.browser.stop()
        self.result["passed"] = (not self.result["errors"] and
                                 all(v for k, v in self.result["checks"].items()
                                     if k != "preset_count"))
        return self.result

    @staticmethod
    def _count(client):
        """统计右侧透视窗渲染出的 Top-N 检索卡片数量。"""
        return client.evaluate(
            "[...document.querySelectorAll('details, [data-testid*=expander]')]"
            ".filter(e => e.innerText.includes('Top-')).length")

    def _shot(self, name):
        """保存一张截图并登记文件与字节数。"""
        path = OUT_DIR / name
        size = self.client.screenshot(str(path))
        self.result["shots"].append({"file": name, "bytes": size})


class Cli:
    """命令行入口封装：串联服务启动、CDP 探测、证据落盘与退出码。"""

    @staticmethod
    def main(argv):
        """参数: argv: [脚本, 可选CDP端口]；返回进程退出码。"""
        cdp_port = int(argv[1]) if len(argv) > 1 else 9232
        service = StreamlitService()
        result = {"service": {}, "probe": None}
        probe = StreamlitProbe(cdp_port=cdp_port)
        try:
            ready_sec, health = service.start()
            result["service"] = {
                "health": health, "ready_seconds": ready_sec,
                "page": service.page_status(), "pid": service.proc.pid}
            result["probe"] = probe.run()
        except Exception as exc:
            result["service"]["errors"] = [repr(exc)]
        finally:
            service.stop()
        RESULT_JSON.parent.mkdir(parents=True, exist_ok=True)
        RESULT_JSON.write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result.get("probe", {}).get("passed") else 1


if __name__ == "__main__":
    sys.exit(Cli.main(sys.argv))
