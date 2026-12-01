"""工业故障诊断服务启动入口：python run.py --host 127.0.0.1 --port 8000。"""
from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
from pathlib import Path

# 允许从任意工作目录执行脚本，同时不污染系统级 Python 包。
sys.path.insert(0, str(Path(__file__).resolve().parent))
from industrial_core.server import create_server


class ServiceRunner:
    """服务生命周期封装：解析参数、启动、接收 SIGTERM/SIGINT 并优雅退出。"""

    def __init__(self) -> None:
        self.server = None

    def run(self) -> None:
        """启动 TCP 服务并输出真实监听地址；外部系统仍保持 NOT_RUN 标记。"""
        parser = argparse.ArgumentParser(description="工业故障智能诊断平台")
        parser.add_argument("--host", default=os.getenv("IND_HOST", "127.0.0.1"))
        parser.add_argument("--port", type=int, default=int(os.getenv("IND_PORT", "8000")))
        args = parser.parse_args()
        logging.basicConfig(level=os.getenv("IND_LOG_LEVEL", "INFO"), format="%(asctime)s %(levelname)s %(message)s")
        self.server = create_server(args.host, args.port)
        for signal_number in (signal.SIGINT, signal.SIGTERM):
            signal.signal(signal_number, self.stop)
        host, port = self.server.server_address
        print(f"工业故障智能诊断平台已启动：http://{host}:{port}", flush=True)
        print("运行模式：", os.getenv("IND_MODE", "MOCK"), "；SCADA/ERP/EAM 实盘：NOT_RUN", flush=True)
        try:
            self.server.serve_forever(poll_interval=0.5)
        finally:
            self.server.server_close()

    def stop(self, signum, frame) -> None:
        """信号处理器只设置关闭动作，不执行复杂数据库逻辑。"""
        logging.info("收到停止信号%s，正在优雅退出", signum)
        if self.server:
            # shutdown 必须在非 serve_forever 当前线程执行，避免标准库死锁。
            import threading
            threading.Thread(target=self.server.shutdown, daemon=True).start()


if __name__ == "__main__":
    ServiceRunner().run()
