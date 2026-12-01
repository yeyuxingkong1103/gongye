# -*- coding: utf-8 -*-
"""运行测试并生成终端风格截图（真实执行输出 → 测试/截图/*.png）。

为什么用 HTML 渲染而不是 Windows 截图：
  本机为无桌面交互会话，无法对真实控制台窗口抓图；
  因此把 **脚本的真实 stdout/stderr** 渲染成终端样式页面再截图，内容不做任何改写。
  截图内容 = 现场执行的命令 + 原样输出，可在 测试/测试报告.md 中逐条复核。

用法（在 研发/ 目录下执行）：
  python 测试/run_tests_and_capture.py
"""
import html
import io
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from config import CODE_DIR, TEST_SCREENSHOT_DIR  # noqa: E402

SHOTS = TEST_SCREENSHOT_DIR
TMPDIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_tmp")
PY = os.path.join(os.path.dirname(sys.executable), "python.exe")
if not os.path.exists(PY):
    PY = sys.executable

CASES = [
    # (编号, 截图文件名, 标题, 命令, 超时秒)；命令中的 --log 会被替换为临时目录下的日志路径
    ("T1", "T1_全量校验_validate_deliverables.png", "四项交付物红线全量校验",
     [PY, r"交付物校验\validate_deliverables.py", "--log"], 180),
    ("T2", "T2_接口契约离线验证_verify_local.png", "接口契约离线验证（Schema + ERP 缺件 + 6 要素路由）",
     [PY, r"接口验证\verify_interfaces.py", "--mode", "local", "--log"], 120),
    ("T3", "T3_SCADA真实联调_verify_scada.png", "Scada-LTS 真实联调（未启动容器时的降级行为）",
     [PY, r"接口验证\verify_interfaces.py", "--mode", "scada", "--log"], 90),
]

TEMPLATE = """<!doctype html><html><head><meta charset="utf-8"><style>
body{{margin:0;background:#0c0c0c;font-family:Consolas,'Microsoft YaHei',monospace;}}
.bar{{height:34px;background:#2d2d2d;display:flex;align-items:center;padding:0 12px;color:#ccc;
     font-size:13px;font-family:'Segoe UI','Microsoft YaHei';}}
.dot{{width:11px;height:11px;border-radius:50%;margin-right:7px;display:inline-block;}}
pre{{color:#d4d4d4;font-size:14px;line-height:1.55;padding:14px 16px;margin:0;white-space:pre-wrap;
    word-break:break-all;}}
.cmd{{color:#4ec9b0;}}
.hdr{{color:#e6c07b;}}
.ok{{color:#6a9955;}}.bad{{color:#f48771;}}.info{{color:#9cdcfe;}}
</style></head><body>
<div class="bar"><span class="dot" style="background:#ff5f56"></span>
<span class="dot" style="background:#ffbd2e"></span>
<span class="dot" style="background:#27c93f"></span>
<span style="margin-left:14px">{title} — {case}</span></div>
<pre>{body}</pre></body></html>"""


def colorize(line):
    esc = html.escape(line.rstrip("\n"))
    if line.startswith("PS ") or line.startswith("#"):
        return '<span class="cmd">%s</span>' % esc
    if line.startswith("=="):
        return '<span class="hdr">%s</span>' % esc
    if "[FAIL]" in line or "HAS FAILURES" in line or line.startswith("FAIL |"):
        return '<span class="bad">%s</span>' % esc
    if "[PASS]" in line or "PASS |" in line or "ALL PASS" in line or "[OK]" in line:
        return '<span class="ok">%s</span>' % esc
    if "[i]" in line or "[WARN]" in line:
        return '<span class="info">%s</span>' % esc
    return esc


def run_one(case, fname, title, argv, timeout):
    os.makedirs(TMPDIR, exist_ok=True)
    log_path = os.path.join(TMPDIR, "%s.out" % case)
    # 提交给被测脚本的命令（截图中的回显）：--log 指向临时目录，避免污染 测试/截图
    run_argv = [a if a != "--log" else "--log=" + log_path for a in argv]
    printable = "PS D:\\工单01\\研发> " + " ".join(
        [os.path.basename(run_argv[0])] + run_argv[1:])
    if os.path.exists(log_path):
        os.remove(log_path)
    env = dict(os.environ)

    # 说明：本环境（无桌面控制台会话）父进程无法读取子进程 stdout 管道，
    # 因此被测脚本用 --log 自行落盘；对不支持 --log 的命令（如 powershell），
    # 直接把 stdout/stderr 重定向到日志文件。
    has_log_opt = any(a.startswith("--log") for a in run_argv)
    stdout_target = subprocess.DEVNULL if has_log_opt else open(log_path, "wb")
    proc = subprocess.Popen(run_argv, cwd=CODE_DIR, env=env,
                            stdin=subprocess.DEVNULL, stdout=stdout_target,
                            stderr=subprocess.STDOUT if not has_log_opt else subprocess.DEVNULL)
    timed_out = False
    finished_by_log = False
    # 轮询日志：出现 RESULT 行即视为执行完成（本环境子进程句柄回收偶发挂起，不依赖其退出码）
    deadline = time.time() + timeout
    while time.time() < deadline:
        if proc.poll() is not None:
            break
        if os.path.exists(log_path):
            try:
                with io.open(log_path, "r", encoding="utf-8", errors="replace") as fh:
                    txt = fh.read()
                if "RESULT:" in txt:
                    finished_by_log = True
                    break
            except OSError:
                pass
        time.sleep(0.3)
    if finished_by_log:
        rc = 0 if "RESULT: ALL PASS" in txt else 1
        if proc.poll() is None:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
    else:
        try:
            rc = proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            timed_out = True
            rc = -1
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
    out = ""
    if not has_log_opt and stdout_target is not subprocess.DEVNULL:
        stdout_target.close()
    if os.path.exists(log_path):
        with io.open(log_path, "r", encoding="utf-8", errors="replace") as fh:
            out = fh.read()
    if timed_out:
        out += "\nTIMEOUT after %ds（进程已强制结束）\n" % timeout
    text = printable + "\n" + out.replace("\r\n", "\n")
    text += "\nEXITCODE = %d\n" % rc

    body = "\n".join(colorize(line) for line in text.splitlines())
    page = TEMPLATE.format(title=title, case=case, body=body)
    tmp = os.path.join(TMPDIR, "_%s.html" % case)
    with io.open(tmp, "w", encoding="utf-8") as fh:
        fh.write(page)

    from playwright.sync_api import sync_playwright
    png = os.path.join(SHOTS, fname)
    # 优先本机已装 Edge（无需额外下载浏览器），其次回退 Playwright Chromium
    edge_paths = [
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    edge = next((p for p in edge_paths if os.path.exists(p)), None)
    t0 = time.time()
    with sync_playwright() as p:
        if edge:
            browser = p.chromium.launch(channel="msedge", executable_path=edge)
        else:
            browser = p.chromium.launch()
        page_obj = browser.new_page(viewport={"width": 1180, "height": 760},
                                    device_scale_factor=2)
        page_obj.goto("file:///" + tmp.replace(os.sep, "/"))
        page_obj.screenshot(path=png, full_page=True)
        browser.close()
    if os.path.exists(tmp):
        os.remove(tmp)
    print("%-3s cmd_exit=%-3s shot=%-6s %.1fs -> %s" % (
        case, rc, "OK" if os.path.exists(png) else "MISS", time.time() - t0, os.path.basename(png)),
        flush=True)
    return rc


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="", help="只运行指定用例，如 T1 / T2 / T3；默认全部")
    args = ap.parse_args()
    os.makedirs(SHOTS, exist_ok=True)
    if not args.only:
        for f in os.listdir(SHOTS):
            if f.startswith("_"):
                os.remove(os.path.join(SHOTS, f))
        if os.path.isdir(TMPDIR):
            for f in os.listdir(TMPDIR):
                try:
                    os.remove(os.path.join(TMPDIR, f))
                except OSError:
                    pass
    codes = []
    for case, fname, title, argv, timeout in CASES:
        if args.only and case != args.only.upper():
            continue
        codes.append((case, run_one(case, fname, title, argv, timeout)))
    if codes:
        print("\nSUMMARY:", ", ".join("%s=%s" % (c, "PASS" if rc == 0 else "FAIL") for c, rc in codes))
