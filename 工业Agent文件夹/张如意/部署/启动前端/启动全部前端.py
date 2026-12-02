"""一键启动全部前端：统一平台(8000) + 工单02白盒(8501) + 工单04多端(8001)。

代码根目录：<项目根>/研发/系统代码
已运行的服务自动跳过；启动完成后打开总入口页。
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
CODE = ROOT / "研发" / "系统代码"
PY = sys.executable
LOG = HERE / "日志"
LOG.mkdir(exist_ok=True)
PORTAL = HERE / "总入口.html"

SERVICES = [
    ("统一平台", 8000, [PY, "server/app.py"], "http://localhost:8000/api/health"),
    ("工单02白盒", 8501,
     [PY, "-m", "streamlit", "run", "app_mvp_debugger.py", "--server.port", "8501",
      "--server.headless", "true", "--browser.gatherUsageStats", "false"],
     "http://localhost:8501/_stcore/health"),
    ("工单04多端", 8001,
     [PY, "-m", "http.server", "8001", "--directory", "wo04/web"],
     "http://localhost:8001/"),
]


def port_open(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.6)
        return s.connect_ex(("127.0.0.1", port)) == 0


def wait_health(url: str, timeout: int = 120) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            with urllib.request.urlopen(url, timeout=3) as r:
                if r.status < 500:
                    return True
        except Exception:  # noqa: BLE001
            time.sleep(1.5)
    return False


def main() -> int:
    if not (CODE / "server" / "app.py").exists():
        print(f"[错误] 未找到可运行代码：{CODE}")
        print("请确认 研发/系统代码/server/app.py 存在。")
        return 1
    print("=" * 64)
    print("工业设备故障智能诊断与工单管理 Agent · 启动全部前端")
    print(f"项目根目录：{ROOT}")
    print(f"代码根目录：{CODE}")
    print("=" * 64)
    started = []
    for name, port, cmd, health in SERVICES:
        if port_open(port):
            print(f"[跳过] {name} 已在运行：http://localhost:{port}/")
            continue
        log_path = LOG / f"{name}-{port}.log"
        log = open(log_path, "ab")
        flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        proc = subprocess.Popen(cmd, cwd=CODE, stdout=log, stderr=subprocess.STDOUT,
                                creationflags=flags)
        print(f"[启动] {name}（PID {proc.pid}）→ http://localhost:{port}/  日志：{log_path}")
        started.append((name, port, health))
    if started:
        print("\n等待服务就绪（工单02 白盒首次加载 bge-large 约 15~30 秒）…")
        for name, port, health in started:
            ok = wait_health(health, timeout=150)
            print(f"[{'就绪' if ok else '超时'}] {name} → http://localhost:{port}/")
    print("\n前端地址：")
    print("  统一平台        http://localhost:8000/")
    print("  工单02 白盒      http://localhost:8501/")
    print("  工单04 多端      http://localhost:8001/")
    print(f"\n总入口页：{PORTAL}")
    print("关闭服务：双击 部署/启动前端/停止全部前端.bat")
    try:
        webbrowser.open(PORTAL.as_uri())
    except Exception:  # noqa: BLE001
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
