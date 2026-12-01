"""工单03–05 前端「一问一答」整页截图编排器（真实 Edge + CDP）。

流程：真实浏览器打开本机 Web 应用 → 真实填表登录 → 进入诊断工作台 →
按 76 个用例逐轮「填入问题 → 点击开始诊断 → 等待真实回答」→
用 Page.captureScreenshot(captureBeyondViewport + clip) 抓取整页 PNG
（非视口截图）→ 记录每轮真实 DOM 证据到 test/data/wo3_05_frontend_qa.json。

诚实边界：回答由运行中的 Web 服务真实产生；截图为真实浏览器渲染；
本脚本不调用 /api/diagnosis 伪造结果，不修改页面业务数据。
用法: python test/wo3_05_frontend_qa.py [CDP端口] [截图起始编号]
"""
import base64
import json
import math
import re
import struct
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "test"))

from wo6_cdp_login_test import CdpClient, EdgeProcess  # noqa: E402
from wo3_05_qa_cases import QaCaseBook  # noqa: E402
SHOTS = ROOT / "test" / "screenshots"
EVIDENCE = ROOT / "test" / "data" / "wo3_05_frontend_qa.json"
BASE = "http://127.0.0.1:8899"
USER = "rt_smoke_180529"
PASSWORD = "Smoke@2026"
VIEW_W, VIEW_H = 1440, 900


def png_size(raw):
    """读取 PNG IHDR 得到 (宽, 高)。参数: raw: PNG 字节串。返回: (int, int)。"""
    return struct.unpack(">II", raw[16:24])


def js_str(value):
    """把 Python 字符串转成安全的 JS 字符串字面量（中文不转义）。"""
    return json.dumps(value, ensure_ascii=False)


class FullPageShot:
    """整页截图：按文档完整尺寸抓取，返回尺寸证据用于证明非视口截图。"""

    def __init__(self, client):
        """参数: client: CdpClient 实例。"""
        self.client = client

    def capture(self, path):
        """抓取整页 PNG 写入 path。返回 dict（文件/字节数/PNG 尺寸/文档尺寸）。"""
        metrics = self.client.call("Page.getLayoutMetrics")
        size = metrics.get("cssContentSize") or metrics.get("contentSize")
        w = min(max(int(math.ceil(size["width"])), 1), 4096)
        h = min(max(int(math.ceil(size["height"])), 1), 16000)
        params = {"format": "png", "captureBeyondViewport": True,
                  "clip": {"x": 0, "y": 0, "width": w, "height": h, "scale": 1}}
        try:
            data = self.client.call("Page.captureScreenshot", params)["data"]
        except RuntimeError:
            # 兜底：个别 Chromium 版本不接受超视口 clip，临时加高视口再截。
            self.client.call("Emulation.setDeviceMetricsOverride", {
                "width": w, "height": h, "deviceScaleFactor": 1, "mobile": False})
            time.sleep(0.3)
            data = self.client.call("Page.captureScreenshot", {"format": "png"})["data"]
            self.client.call("Emulation.setDeviceMetricsOverride", {
                "width": VIEW_W, "height": VIEW_H,
                "deviceScaleFactor": 1, "mobile": False})
        raw = base64.b64decode(data)
        Path(path).write_bytes(raw)
        pw, ph = png_size(raw)
        # PNG 高度等于文档完整高度即证明按整页 clip 抓取（视口截图恒为 900）。
        return {"file": Path(path).name, "bytes": len(raw),
                "png_width": pw, "png_height": ph,
                "doc_width": w, "doc_height": h,
                "full_page": ph >= h - 2}


class FrontendQaRunner:
    """驱动真实浏览器逐轮一问一答，抓取整页截图并落地结构化证据。"""

    def __init__(self, port=9253, start_no=292):
        """参数: port: CDP 调试端口；start_no: 截图起始编号（历史已占 1-291）。"""
        self.port = port
        self.no = start_no
        self.browser = EdgeProcess(port)
        self.client = None
        self.shooter = None
        self.cases = QaCaseBook().build()
        self.result = {"base": BASE, "account": USER,
                       "viewport": [VIEW_W, VIEW_H], "capture": "full-page",
                       "login": {}, "pre_shots": [], "rounds": [], "errors": []}

    def _js(self, expression):
        """在页面上下文执行 JS 并返回按值结果。参数: expression: JS 表达式。"""
        return self.client.evaluate(expression)

    def _open(self, url):
        """导航到 url 并等待文档就绪。参数: url: 目标地址。"""
        self.client.call("Page.navigate", {"url": url})
        self.client.wait("document.readyState === 'complete'", 25)

    def _next_name(self, desc):
        """生成「编号-描述.png」完整路径并递增编号。参数: desc: 描述文字。"""
        path = SHOTS / ("%d-%s.png" % (self.no, desc))
        self.no += 1
        return path

    def _login(self):
        """真实填写登录表单并提交，等待主框架与诊断工作台渲染。"""
        self._open(BASE)
        page_ok = self.client.wait("!!document.querySelector('#auth-form')", 25)
        if not page_ok:
            raise RuntimeError("登录页未渲染")
        pre = self._next_name("前端一问一答-真实登录页")
        self.result["pre_shots"].append(self.shooter.capture(pre))
        self._js("""(() => { const f = document.querySelector('#auth-form');
            f.username.value = %s; f.password.value = %s;
            f.querySelector('#submit-btn').click(); return true; })()"""
                 % (js_str(USER), js_str(PASSWORD)))
        shell = self.client.wait("!!document.querySelector('.layout')", 25)
        diag = self.client.wait("!!document.querySelector('#q')", 25)
        # 等 loadMeta/loadLatest 异步回显结束，避免历史诊断覆盖第一轮问答。
        self.client.wait("!!document.querySelector('#quick button')", 15)
        time.sleep(1.2)
        self.result["login"] = {"login_page": page_ok, "shell": shell,
                               "diagnosis_view": diag,
                               "engine": self._js(
                                   "(document.querySelector('#engine-chip')||{})"
                                   ".textContent || ''")}
        if not (shell and diag):
            raise RuntimeError("登录后未进入诊断工作台")
        pre = self._next_name("前端一问一答-登录后诊断工作台初始态")
        self.result["pre_shots"].append(self.shooter.capture(pre))

    def _dom_evidence(self):
        """从真实页面 DOM 提取本轮回答证据（不调用后端 API 伪造数据）。"""
        return self._js("""(() => {
            const box = document.querySelector('#diag-result');
            const head = box.querySelector('.result-head');
            const hint = head ? ((head.querySelector('.hint')||{}).innerText||'') : '';
            const conf = head ? ((head.querySelector('.conf')||{}).innerText||'') : '';
            const note = box.querySelector('.note');
            return {
              has_result: !!head,
              hint: hint,
              confidence_text: conf,
              blocked_note: note ? (note.innerText||'').trim() : '',
              top_cases: Array.from(box.querySelectorAll('.case h3'))
                .slice(0,3).map(e => (e.innerText||'').trim()),
              trace_nodes: box.querySelectorAll('.timeline .node').length,
              answer_text: (box.innerText||'').slice(0, 700)
            }; })()""")

    def _round(self, case, index):
        """执行一轮问答：填问题 → 真实点击 → 等待新回答 → 整页截图 → 取证据。"""
        old = self._js("document.querySelector('#diag-result').innerText")
        self._js("""(() => { const q = document.querySelector('#q');
            q.value = %s; q.dispatchEvent(new Event('input', {bubbles:true}));
            document.querySelector('#btn-ask').click(); return true; })()"""
                 % js_str(case.question))
        ready = self.client.wait(
            "(document.querySelector('#btn-ask').textContent === '开始诊断')"
            " && (document.querySelector('#diag-result').innerText !== %s)"
            " && (document.querySelector('#diag-result').innerText.length > 10)"
            % js_str(old), 25)
        dom = self._dom_evidence()
        shot = self.shooter.capture(self._next_name(
            "%s-%s-一问一答" % (case.wo, case.id)))
        hint = dom.get("hint") or ""
        trace = re.search(r"Trace\s+([0-9a-f]{8,})", hint)
        code = re.search(r"故障码\s*(\S+)", hint)
        pct = re.search(r"([\d.]+)%", dom.get("confidence_text") or "")
        rec = case.as_dict()
        rec.update({
            "index": index + 1,
            "ready": bool(ready),
            "trace_id": trace.group(1) if trace else "",
            "fault_code": code.group(1) if code else "",
            "confidence": float(pct.group(1)) / 100 if pct else None,
            "need_human_review": "需人工复核" in (dom.get("answer_text") or ""),
            "has_result": bool(dom.get("has_result")),
            "blocked_note": dom.get("blocked_note", ""),
            "top_cases": dom.get("top_cases", []),
            "trace_nodes": dom.get("trace_nodes", 0),
            "answer_text": dom.get("answer_text", ""),
            "shot": shot,
        })
        ok_shot = shot["bytes"] > 8000 and shot["full_page"]
        # 回答形态：正常诊断结论（含 Trace）或明确的安全拦截提示，均属
        # 「一问一答」的有效回答；越权类提问被拦截是安全门禁的正确行为。
        if rec["has_result"] and rec["trace_id"]:
            answer_kind = "diagnosis"
        elif rec["blocked_note"]:
            answer_kind = "injection_blocked"
        else:
            answer_kind = "invalid"
        if case.kind == "injection":
            ok_answer = answer_kind == "injection_blocked"
        elif case.kind == "low_conf":
            ok_answer = rec["has_result"] and rec["need_human_review"]
        else:
            ok_answer = answer_kind in ("diagnosis", "injection_blocked")
        rec["answer_kind"] = answer_kind
        rec["passed"] = bool(ready and ok_shot and ok_answer)
        print("[%02d/76] %s | %s | conf=%s | 拦截=%s | 整页=%dx%d | %s" % (
            index + 1, case.id, "PASS" if rec["passed"] else "FAIL",
            rec["confidence"], bool(rec["blocked_note"]),
            shot["png_width"], shot["png_height"], shot["file"]),
            flush=True)
        return rec

    def run(self, limit=None):
        """执行问答并写证据文件。参数: limit: 仅跑前 N 轮（冒烟用），None 为全量。
        返回: 结构化结果 dict。"""
        SHOTS.mkdir(parents=True, exist_ok=True)
        try:
            self.client = CdpClient(self.browser.start())
            self.client.call("Page.enable")
            self.client.call("Runtime.enable")
            self.client.call("Emulation.setDeviceMetricsOverride", {
                "width": VIEW_W, "height": VIEW_H,
                "deviceScaleFactor": 1, "mobile": False})
            self.shooter = FullPageShot(self.client)
            self._login()
            cases = self.cases[:limit] if limit else self.cases
            for i, case in enumerate(cases):
                self.result["rounds"].append(self._round(case, i))
        except Exception as exc:
            self.result["errors"].append(repr(exc))
        finally:
            if self.client:
                self.client.close()
            self.browser.stop()
        rounds = self.result["rounds"]
        passed = sum(1 for r in rounds if r["passed"])
        full = sum(1 for r in rounds if r["shot"]["full_page"])
        self.result["summary"] = {
            "cases": len(self.cases), "rounds": len(rounds),
            "passed": passed, "failed": len(rounds) - passed,
            "full_page_shots": full,
            "pre_shots": len(self.result["pre_shots"]),
            "errors": self.result["errors"],
        }
        EVIDENCE.parent.mkdir(parents=True, exist_ok=True)
        EVIDENCE.write_text(json.dumps(self.result, ensure_ascii=False, indent=2),
                            encoding="utf-8")
        return self.result


class Cli:
    """命令行入口：执行编排并打印汇总。"""

    @staticmethod
    def main(argv):
        """参数: argv: [脚本, CDP端口?, 起始编号?]。返回: 进程退出码。"""
        port = int(argv[1]) if len(argv) > 1 else 9253
        start_no = int(argv[2]) if len(argv) > 2 else 292
        limit = int(argv[3]) if len(argv) > 3 else None
        result = FrontendQaRunner(port, start_no).run(limit)
        print(json.dumps({"evidence": str(EVIDENCE),
                          "summary": result["summary"]},
                         ensure_ascii=False, indent=2))
        expected = limit or 76
        ok = (not result["summary"]["errors"]
              and result["summary"]["rounds"] == expected
              and result["summary"]["passed"] == expected)
        return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(Cli.main(sys.argv))
